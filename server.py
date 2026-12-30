"""NAS-only first pilot. Optional direct access on the local and Tailscale listeners only."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from http.cookies import SimpleCookie
from pathlib import Path
import os, json, threading, secrets, time, mimetypes, re, requests
from queue_odm import registry,submit
from roof import build,export_glb
import devices,runs,photo_upload,nas_library

base=Path('/flight')
root=Path('/trial')
runtime=runs.RUNTIME
public=Path(__file__).resolve().parent/'public'
api=os.getenv('PHOTO_MODEL_WEBODM','http://127.0.0.1:8000/api/')
project=os.getenv('PHOTO_MODEL_PROJECT','示例项目')
hosts={'127.0.0.1:18488','localhost:18488'}
direct=os.getenv('TWIN_PRIVATE_OPEN','1')=='1'
service_lock=threading.Lock()
service_cache=(0,None)
sessions={}
attempts={}
guard=threading.Lock()
calc=threading.Lock()
posting=threading.Lock()
job={'status':''}
profiles={}

def solve():
    global bundle
    t=time.monotonic()
    data=build(root)
    data['alignment']=json.loads((root/'checks/alignment.json').read_text())
    data['sections']=json.loads((root/'checks/sections.json').read_text())
    models=[export_glb(root,data,k) for k in range(2)]
    data['total']=round(time.monotonic()-t,3)
    data['built']=int(time.time())
    for n in (0,1):
        p=runtime/f'roof-{n}.glb'
        p.with_suffix('.tmp').write_bytes(models[n])
        p.with_suffix('.tmp').replace(p)
    p=runtime/'report.json'
    p.with_suffix('.tmp').write_text(json.dumps(data,allow_nan=False))
    p.with_suffix('.tmp').replace(p)
    bundle=data,models
# A deployment must not rewrite the approved review or invalidate browser drafts.
def initialize():
    global bundle
    for path in (runtime/'scenes',runs.IMPORTS,nas_library.ROOT):
        path.mkdir(parents=True,exist_ok=True)
    if not (base/'checks/selected.sha256').is_file():
        bundle=({'empty':True},[])
        return
    profiles.update({m:registry(base,m)[2] for m in ['trial','full']})
    cached=[runtime/'report.json',runtime/'roof-0.glb',runtime/'roof-1.glb']
    if all(p.is_file() for p in cached):
        bundle=json.loads(cached[0].read_text()),[p.read_bytes() for p in cached[1:]]
    else:
        solve()  # Only for initial setup.

def client(token=None):
    s=requests.Session()
    s.trust_env=False
    if token:s.headers['Authorization']='JWT '+token
    return s

def tasks(token):
    with client(token) as s:
        r=s.get(api+'projects/1/tasks/',timeout=10)
        if r.status_code in (401,403):raise PermissionError()
        r.raise_for_status()
        return [{k:q.get(k) for k in ('name','id','images_count','status','processing_time','running_progress','available_assets')} for q in r.json()
                if q['name'] in profiles.values()]

def project_token():
    # Private pilot only. Never expose the NAS account or token to the browser.
    global service_cache
    with service_lock:
        until,token=service_cache
        if time.monotonic()<until:return token
        try:
            username=os.environ['WEBODM_USERNAME']
            password=os.environ['WEBODM_PASSWORD']
            with client() as s:
                r=s.post(api+'token-auth/',data={'username':username,'password':password},timeout=10,allow_redirects=False)
                r.raise_for_status()
                token=r.json()['token']
                s.headers['Authorization']='JWT '+token
                r=s.get(api+'projects/1/',timeout=10)
                if not r.ok or r.json().get('name')!=project:raise PermissionError()

            service_cache=(time.monotonic()+180,token)
            return token
        except Exception:
            raise ConnectionError('NAS project unavailable') from None

def enqueue(token,mode):
    def progress(x):job.update(status=x)
    try:
        with client(token) as s:
            submit(s,api,base,runtime,mode,progress)
        progress('已核对并关联远端任务')
    except Exception as e:
        print('queue',type(e).__name__)
        progress('提交待核对，请查看任务列表及节点状态')
    finally:posting.release()

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(18)
    def log_message(self,*a):pass
    def send(self,content,code=200,typ='application/json',cookie=None,embed=False):
        if not isinstance(content,bytes):content=json.dumps(content,ensure_ascii=False,allow_nan=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',typ)
        self.send_header('Content-Length',str(len(content)))
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Content-Type-Options','nosniff')
        ancestors="'self'" if embed else "'none'"
        self.send_header('Content-Security-Policy',f"default-src 'self'; img-src 'self' blob: data:; connect-src 'self' blob: data:; frame-ancestors {ancestors}; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; style-src 'self' 'unsafe-inline'")
        if cookie:self.send_header('Set-Cookie',cookie)
        self.end_headers()
        self.wfile.write(content)
    def reject(self,code=403):self.send({'error':code},code)
    def login(self,data):
        ip=self.client_address[0]
        now=time.monotonic()
        with guard:
            failures=attempts[ip]=[t for t in attempts.get(ip,[]) if now-t<90]
            if len(failures)>=8:return self.reject(429)
            failures.append(now)
        with client() as s:
            r=s.post(api+'token-auth/',data={k:str(data[k]) for k in ('username','password')},timeout=10)
            if not r.ok:return self.reject(401)
            token=r.json()['token']
            s.headers['Authorization']='JWT '+token
            r=s.get(api+'projects/1/',timeout=10)
            if not r.ok or r.json().get('name')!=project:return self.reject()
            if not profiles:return self.reject()
        key=secrets.token_urlsafe(32)
        with guard:
            for k in list(sessions):
                if sessions[k][0]<now:sessions.pop(k)
            sessions[key]=(now+3600,token)
            attempts.pop(ip,None)
        self.send({},cookie=f'ty_session={key}; HttpOnly; SameSite=Strict; Path=/; Max-Age=3600')
    def handle_api(self,post):
        host=self.headers.get('Host')
        if host not in hosts:return self.reject()
        p=self.path.partition('?')[0]
        library=p==nas_library.PREFIX or p.startswith(nas_library.PREFIX+'/')
        uploading = post and (p==photo_upload.PREFIX or p.startswith(photo_upload.PREFIX+'/'))
        if p.startswith('/worker/'):return devices.worker(self,p,post)
        if not post:
            if p=='/':p='/index.html'
            if p=='/environment':p='/environment.html'
            if p in ('/environment.html','/environment.bundle.js','/index.html','/ui.css','/ui.js','/survey.js','/survey.css','/view.bundle.js','/three-LICENSE.txt','/draco_decoder.js','/draco-LICENSE.txt'):
                return self.send((public/p[1:]).read_bytes(),typ=mimetypes.guess_type(p)[0],embed=p=='/environment.html')
            if p=='/health':return self.send({'ready':True})
        else:
            if self.headers.get('Origin')!='http://'+host or self.headers.get('Transfer-Encoding'):return self.reject()
            n=int(self.headers.get('Content-Length','0'))
            if uploading and photo_upload.ROUTE.fullmatch(p) and '/photos/' in p:
                if self.headers.get('Content-Type')!='application/octet-stream':return self.reject(415)
                if not 0<n<=photo_upload.MAX_FILE:return self.reject(413)
                data=None  # Authenticate before consuming the image stream.
            else:
                if self.headers.get('Content-Type')!='application/json':return self.reject(415)
                if not 0<n<=(65536 if library else 4096):return self.reject(400)
                data=json.loads(self.rfile.read(n))
                if not isinstance(data,dict):return self.reject(400)
                if p=='/login':return self.reject(404) if direct else self.login(data)
        now=time.monotonic()
        cookies=SimpleCookie(self.headers.get('Cookie',''))
        sid=cookies.get('ty_visit' if direct else 'ty_session')
        key=sid.value if sid else ''
        if direct:
            # Keep browser pairings isolated even when users share the same network.
            if p=='/session' and not post:
                with guard:
                    for stale in [k for k,v in sessions.items() if v[0]<now]:sessions.pop(stale)
                    ip=self.client_address[0]
                    if not devices.reopen(key,ip) and sessions.get(key,(0,None))[1]!=ip:key=secrets.token_urlsafe(32)
                    sessions[key]=(now+8*3600,ip)
                return self.send({'ok':True,'direct':True},cookie=f'ty_visit={key}; HttpOnly; SameSite=Strict; Path=/; Max-Age=31536000')
            review_data=p.startswith('/device/survey/') and (p.endswith(('/review.json','/cover.jpg')) or '/photo-' in p)
            if uploading or library or review_data or p in ('/device/survey/start','/device/survey/cancel','/device/survey/resume','/device/status','/device/start','/device/code','/device/forget'):
                with guard:valid=key in sessions and sessions[key][0]>now and sessions[key][1]==self.client_address[0]
                if not valid:return self.reject(401)
            token=None
        else:
            with guard:expiry,token=sessions.get(key,(0,None))
            if p=='/session' and not post:return self.send({'ok':now<expiry,'direct':False})
            if now>=expiry:return self.reject(401)
        if library:
            return nas_library.handle(self,runs.IMPORTS,p,post,data if post else {})
        if uploading:
            return photo_upload.handle(self,runs.IMPORTS,p,key,data)
        if p=='/device/survey' or p.startswith('/device/survey/'):
            return runs.api(self,runtime/'scenes',p,post,data if post else {},devices.binary)
        if bundle[0].get('empty') and p=='/device/start':return self.reject(404)
        if bundle[0].get('empty') and not p.startswith('/device/') and p!='/report':return self.reject(404)
        if p=='/device/scene-hd.glb' and not post:
            return devices.binary(self,root/'checks/v073/hd/scene.glb','model/gltf-binary')
        if p=='/device/scene.glb' and not post:
            return devices.binary(self,root/'checks/v073/build/scene.glb','model/gltf-binary')
        if p in ('/device/rebuilt.glb','/device/raw.glb') and not post:
            return devices.binary(self,root/'checks/v072'/p.split('/')[-1],'model/gltf-binary')
        if p=='/device/candidate.glb' and not post:return devices.binary(self,root/'checks/v071/candidate.glb','model/gltf-binary')
        if p.startswith('/device/'):return devices.user(self,p,post,data if post else {},key)
        if post:
            if p=='/logout' and not direct:
                devices.invalidate(key)
                with guard:sessions.pop(key,None)
                return self.send({},cookie='ty_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict')
            if p=='/solve':
                if not calc.acquire(False):return self.reject(409)
                try:solve()
                finally:calc.release()
                return self.send(bundle[0])
            if p=='/submit' and data.get('mode') in profiles:
                mode=data['mode']
                if direct:token=project_token()
                if not posting.acquire(False):return self.reject(409)
                job.update(status='核查远端任务')
                threading.Thread(target=enqueue,args=(token,mode),daemon=True).start()
                return self.send({},202)
        elif p in ('/preview.glb','/textured_model.glb'):return self.send((root/'checks'/p[1:]).read_bytes(),typ='model/gltf-binary')
        elif p=='/compare':return self.send((root/'checks/v072/report.html').read_bytes(),typ='text/html; charset=utf-8')
        elif p=='/compare-071':return self.send((root/'checks/v071/report.html').read_bytes(),typ='text/html; charset=utf-8')
        elif p=='/report':return self.send(bundle[0])
        elif p=='/tasks':return self.send(dict(tasks=tasks(project_token() if direct else token),job=job.copy(),profiles=profiles))
        elif p in ('/roof-0.glb','/roof-1.glb'):return self.send(bundle[1][int(p[6])],typ='model/gltf-binary')
        elif re.fullmatch('/photo/[0-9]{2}',p) and 1<=int(p[-2:])<=61:
            return self.send((root/'thumb'/(p[-2:]+'.jpg')).read_bytes(),typ='image/jpeg')
        self.reject(404)
    def serve(self,ispost):
        try:self.handle_api(ispost)
        except (KeyError,ValueError,TypeError):self.reject(400)
        except PermissionError:self.reject(503 if direct else 401)
        except (BrokenPipeError,ConnectionResetError):pass
        except Exception as e:
            print('service',type(e).__name__)
            self.reject(502)
    def do_GET(self):self.serve(False)
    def do_POST(self):self.serve(True)
if __name__=='__main__':
    initialize()
    ThreadingHTTPServer(('127.0.0.1',18488),Handler).serve_forever()
