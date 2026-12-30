"""Project-scoped pull workers. A paired client can fetch only one fixed flight, no shell RPC."""
from pathlib import Path
import hashlib,json,re,secrets,threading,time,struct,shutil,os
from queue_odm import registry
import products,worker_albums

from runs import RUNTIME as runtime
base=Path('/flight')
exe=Path(__file__).resolve().parent/'compute/PhotoModel-Worker.exe'
image=runtime/'odm-362.tar.gz'
lock=threading.RLock()
codes={}
nodes={}
errors={}
def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()
def pairs():
    try:return json.loads((runtime/'paired.json').read_text())
    except FileNotFoundError:return {}
def save_pairs(records):
    tmp=runtime/'paired.tmp'
    with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600),'w') as fp:
        json.dump(records,fp)
        fp.flush()
        os.fsync(fp.fileno())
    tmp.replace(runtime/'paired.json')
def reopen(key,ip):
    if not key:return False
    with lock:
        sid=digest(key)
        if pairs().get(sid,{}).get('ip')!=ip:return False
        for n in nodes.values():
            if n['sid']==sid:n['refresh']=True
        return True
def machine(data):
    info={k:str(data.get(k,''))[:160] for k in ('os','cpu','gpu','memory','disk','docker','threads','limit','cuda','auto','fast','detail','small','normal','ultra','auto16','fast16','normal16','detail16','ultra16','version','memoryBudget','build','totalMiB','availableMiB')}
    info['ready']=data.get('ready') is True
    return info
def active(n):
    return n.get('job',{}).get('phase') in ('waiting','busy','upload')
def clean(now):
    for k in list(codes):
        if codes[k][1]<now:del codes[k]
    for k in list(nodes):
        n=nodes[k]
        if now-n['seen']>3600 or now>n['expires']:del nodes[k]
def binary(h,path,mime):
    if not path.is_file():return h.reject(404)
    with path.open('rb') as f:
        h.send_response(200)
        h.send_header('Content-Type',mime)
        h.send_header('Content-Disposition','attachment; filename="'+path.name+'"')
        h.send_header('Content-Length',str(os.fstat(f.fileno()).st_size))
        h.send_header('Cache-Control','private, no-store')
        h.send_header('X-Content-Type-Options','nosniff')
        h.end_headers()
        shutil.copyfileobj(f,h.wfile,256*1024)
def user(h,p,post,data,sid):
    if not post and p.startswith('/device/products/'):return products.read(h,p,binary)
    if p=='/device/win' and not post and exe.is_file():return binary(h,exe,'application/octet-stream')
    if not post and re.fullmatch('/device/[a-f0-9]{24}\\.glb',p):
        return binary(h,runtime/p.split('/')[-1],'model/gltf-binary')
    now=time.time()
    sid=digest(sid)
    with lock:
        clean(now)
        records=pairs()
        ip=h.client_address[0]
        if sid in records and records[sid]['ip']!=ip:return h.reject(401)
        found=next((v for v in nodes.values() if v['sid']==sid and v['ip']==ip),None)
        if p=='/device/status' and not post:
            node=None if not found else dict(info=found['info'],online=now-found['seen']<22,job=found.get('job'))
            history=[]
            for path in sorted(runtime.glob('????????????????????????.json'),key=lambda x:x.stat().st_mtime,reverse=True)[:20]:
                if not re.fullmatch('[a-f0-9]{24}',path.stem) or not path.with_suffix('.glb').is_file():continue
                try:
                    info=json.loads(path.read_text())
                    if info.get('id')==path.stem and info.get('phase')=='done':
                        history.append({k:info.get(k) for k in ('id','finished','mode','bytes','strategy','config','accel','native','created')})
                except (KeyError,ValueError,OSError):continue
            history=[item for item in history if item['mode']=='full'][:1]
            return h.send(dict(node=node,remembered=sid in records,engine=all((runtime/n).is_file() for n in ['native.zip','cuda.zip']) if not found or found['info'].get('version')=='0.7' else image.is_file(),history=history))
        if not post:return h.reject(404)
        if p=='/device/forget':
            if found and active(found) and now-found['seen']<90:return h.reject(409)
            if records.pop(sid,None):save_pairs(records)
            invalidate_owner(sid,True)
            return h.send({'ok':True})
        if p=='/device/code':
            if found and active(found) and now-found['seen']<90:return h.reject(409)
            for c in list(codes):
                if codes[c][0]==sid:del codes[c]
            code=secrets.token_hex(6).upper()
            codes[code]=(sid,now+300,h.client_address[0])
            return h.send(dict(code=code))
        if p=='/device/start' and data.get('mode') in ('trial','full'):
            if not found or now-found['seen']>22 or active(found) or not found['info']['ready']:return h.reject(409)
            mode=data['mode']
            native=found['info'].get('version')=='0.7'
            if data.get('strategy','auto') not in (('auto','fast','detail','normal','ultra') if native else ('auto','fast','detail')):return h.reject(400)
            found['job']=dict(native=native,strategy=data.get('strategy','auto'),id=secrets.token_hex(12),mode=mode,phase='waiting',message='等待本机领取',created=int(now))
            return h.send(found['job'],202)
        h.reject(404)
def invalidate(sid):
    invalidate_owner(digest(sid))
def invalidate_owner(sid,force=False):
    with lock:
        for k in list(codes):
            if codes[k][0]==sid:del codes[k]
        for k in list(nodes):
            if nodes[k]['sid']==sid and (force or not active(nodes[k])):del nodes[k]
def worker(h,p,post):
    if h.headers.get('Origin') or h.headers.get('X-PhotoModel-Worker')!='1':return h.reject(403)
    data={}
    size=int(h.headers.get('Content-Length','0'))
    if post and p!='/worker/result' and not p.startswith('/worker/file/'):
        if not 0<size<=4096:return h.reject(400)
        data=json.loads(h.rfile.read(size))
        if not isinstance(data,dict):return h.reject(400)
    now=time.time()
    with lock:
        clean(now)
        if post and p in ('/worker/pair','/worker/resume'):
            ip=h.client_address[0]
            records=pairs()
            response={}
            if p.endswith('/pair'):
                failures=errors[ip]=[t for t in errors.get(ip,[]) if now-t<60]
                if len(failures)>7:return h.reject(429)
                c=str(data.get('code',''))
                if c not in codes or codes[c][2]!=ip:
                    failures.append(now);return h.reject(403)
                sid=codes[c][0]
            else:
                secret=digest(h.headers.get('Authorization','').removeprefix('Bearer '))
                sid=next((s for s,v in records.items() if v['ip']==ip and secrets.compare_digest(secret,v['peer'])),None)
                if not sid:return h.reject(401)
            for n in nodes.values():
                if n['sid']==sid and active(n) and now-n['seen']<90:return h.reject(409)
            if p.endswith('/pair'):
                old=records.pop(sid,None)
                if data.get('remember') is True and os.getenv('TWIN_PRIVATE_OPEN')=='1':
                    response['resume']=secrets.token_urlsafe(32)
                    records[sid]=dict(ip=ip,peer=digest(response['resume']))
                if old or sid in records:save_pairs(records)
            invalidate_owner(sid,True)
            key=secrets.token_urlsafe(32)
            nodes[key]=dict(sid=sid,info=machine(data),seen=now,expires=now+8*3600,ip=ip)
            return h.send(dict(token=key,**response))
        node=nodes.get(h.headers.get('Authorization','').removeprefix('Bearer '))
        if not node or node['ip']!=h.client_address[0]:return h.reject(401)
        node['seen']=now
        node['expires']=now+8*3600
        if p=='/worker/hardware' and post:
            node['info']=machine(data)
            return h.send({})
        if post and p in ('/worker/heartbeat','/worker/poll'):
            total,available=data.get('totalMiB'),data.get('availableMiB')
            if type(total) is int and type(available) is int and 0<=available<=total<=2**31:
                info=node['info']
                info.update(totalMiB=str(total),availableMiB=str(available),memoryBudget=str(available))
                if info['build']=='0.7.3':
                    disk=info['disk']
                    disk_ready=disk=='未读取' or (disk.endswith(' GiB') and disk[:-4].isdigit() and int(disk[:-4])>=8)
                    info['ready']=available>=4096 and disk_ready
                    info['docker']='原生 COLMAP 4.2.1' if info['ready'] else '内存需 4 GiB，用户盘需余 8 GiB'
        if post and p=='/worker/heartbeat':return h.send({})
        if not post and node['info'].get('build') in ('0.7.2','0.7.3'):
            if p in ('/worker/native','/worker/colmap'):
                return binary(h,runtime/('native.zip' if p.endswith('native') else 'cuda.zip'),'application/octet-stream')
            if p.startswith('/worker/albums'):
                return worker_albums.serve(h,p,base,binary)
        j=node.get('job',{})
        if p=='/worker/poll' and post:
            if not active(node) and node.pop('refresh',False):return h.send({'refresh':'1'})
            if j.get('phase')=='waiting' and not h.headers.get('X-Job'):
                j.update(phase='busy',message='工作站准备中')
                return h.send(dict(id=j['id'],mode=j['mode'],strategy=j['strategy']))
            return h.send({})
        if not j or h.headers.get('X-Job')!=j['id']:return h.reject(403)
        if p=='/worker/result' and post and j['phase']=='done':return h.send({'ok':True})
        if j['phase']!='busy':return h.reject(409)
        if post and p=='/worker/progress':
            j['message']=str(data['message'])[:120]
            for k in ['accel','config']:
                if k in data:j[k]=str(data[k])[:170]
            if data.get('failed') is True:j['phase']='failed'
            return h.send({})
        if post and p.startswith('/worker/file/') and j.get('native'):source=None
        elif not post and p in ('/worker/native','/worker/colmap') and j.get('native'):
            source=runtime/('native.zip' if p.endswith('native') else 'cuda.zip')
        elif not post and p=='/worker/gpu':source=runtime/'odm-362-gpu.tar'
        elif not post and p=='/worker/image':
            source=image
        elif not post and re.fullmatch('/worker/photo/[0-9]{1,2}',p):
            rows,_,_=registry(base,j['mode'])
            i=int(p.split('/')[-1])
            if i>=len(rows):return h.reject(404)
            source=base/'data/demo/images'/rows[i][0]
            if source.is_symlink():return h.reject(404)
        elif post and p=='/worker/result' and 128<=size<=256*1024**2:
            j.update(phase='upload',message='正在核验上传文件')
            source=None
        else:return h.reject(400)
    if source:return binary(h,source,'application/octet-stream')
    if p.startswith('/worker/file/'):return products.accept(h,j,p.removeprefix('/worker/file/'),size)
    tmp=runtime/(j['id']+'.part')
    try:
        sha=hashlib.sha256()
        with tmp.open('xb') as f:
            left=size
            while left:
                b=h.rfile.read(min(left,256*1024))
                if not b:raise ValueError('truncated')
                sha.update(b);f.write(b);left-=len(b)
        products.check_mesh(tmp)
        if j.get('native'):products.validate(runtime/j['id'],j['mode'])
        if sha.hexdigest()!=h.headers.get('X-SHA256'):raise ValueError('digest')
        tmp.replace(runtime/(j['id']+'.glb'))
        with lock:
            j.update(phase='done',message='已收回 GLB，文件校验通过，几何待复核',bytes=size,sha256=sha.hexdigest(),finished=int(time.time()))
            (runtime/(j['id']+'.json')).write_text(json.dumps(j,ensure_ascii=False))
        return h.send({'ok':True})
    finally:
        tmp.unlink(missing_ok=True)
        with lock:
            if j['phase']=='upload':j.update(phase='busy',message='回传未通过，等待重试')
