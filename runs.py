"""A single NAS worker, per-flight histories and an explicit cancel / resume protocol."""
import contextlib,fcntl,hashlib,json,os,re,secrets,shutil,signal,subprocess,sys,time,traceback
from pathlib import Path
import catalog,nas_library,survey_progress
from reconstruction.job import write, digest

ENGINE=Path(__file__).resolve().parent/'reconstruction'
LEVELS=json.loads((ENGINE/'levels.json').read_text())
TEXTURE=2048
RUNTIME=Path(os.getenv('PHOTO_MODEL_DATA',ENGINE.parent/'data')).resolve()
IMPORTS=Path(os.getenv('TWIN_IMPORTS',RUNTIME/'imports'))
FILES={'scene.glb':'model/gltf-binary','points.ply':'application/octet-stream','progress.json':'application/json'}
ACTIVE={'queued','running','cancelling'}
RETRY={'failed','cancelled','interrupted'}
MIB=1024**2

def read(p):
    try:return json.loads(p.read_text())
    except FileNotFoundError:return {}

@contextlib.contextmanager
def locked(base):
    with (base/'.queue.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        yield

def valid(level):
    return type(level) is int and 0<=level<len(LEVELS)

def flights():
    return {item['id']:item for item in catalog.list_flights()+catalog.list_imports(IMPORTS)+nas_library.list_selections(IMPORTS)}

def memory():
    # Consult the worker cgroup, never the much smaller web server's cgroup.
    info=Path('/proc/meminfo').read_text()
    host_total=int(re.search(r'MemTotal:\s*(\d+)',info)[1])//1024
    host=int(re.search(r'MemAvailable:\s*(\d+)',info)[1])//1024
    limit=int(os.getenv('SURVEY_LIMIT_MB','5500'))
    used=0
    for root,total,current in [('/sys/fs/cgroup','memory.max','memory.current'),
                                ('/sys/fs/cgroup/memory','memory.limit_in_bytes','memory.usage_in_bytes')]:
        try:
            cap=(Path(root)/total).read_text().strip()
            if cap!='max':limit=min(limit,int(cap)//MIB)
            used=int((Path(root)/current).read_text())//MIB
            break
        except (OSError,ValueError):pass
    return dict(total=host_total,available=host,limit=limit,used=used,cpu=min(4,os.cpu_count() or 1))

HOST_RESERVE=640
CONTAINER_RESERVE=256

def budget(mem):
    # MiB planning estimates, intentionally not a claim about measured peak memory.
    space=max(0,min(mem['available']-HOST_RESERVE,mem['limit']-mem['used']-CONTAINER_RESERVE))
    plans=[]
    for level,per in enumerate([400,630,950,1600,3100]):
        cap=min(mem['cpu'],[4,4,4,2,1][level])
        floor=[1500,1800,2200,2700,3650][level]
        minimum=max(floor,550+per)
        threads=max(0,min(cap,(space-550)//per)) if space>=minimum else 0
        plans.append(dict(threads=threads,minMB=minimum,budgetMB=space,
                          hostMinMB=minimum+HOST_RESERVE,containerMinMB=minimum+CONTAINER_RESERVE))
    return plans

def heartbeat(base):
    write(base/'worker.json',dict(at=time.time(),**memory()))

def resources(base):
    m=read(base/'worker.json')
    if not m or time.time()-m['at']>20:return dict(online=False,plans=[])
    plans=budget(m)
    highest=max((i for i,p in enumerate(plans) if p['threads']),default=-1)
    return dict(online=True,memory=m,plans=plans,recommended=min(2,highest),highest=highest)

def requests(base):
    return sorted(base.glob('*/*.request'),key=lambda p:p.stat().st_mtime,reverse=True)

def detail(req):
    data=read(req)
    if data['status'] in ACTIVE:
        folder=req.with_suffix('')
        progress=read(folder/'progress.json')
        if progress.get('start',0)>=data['start']:
            for k in ('stage','completed','reused'):data[k]=progress.get(k,data.get(k))
        data['elapsed']=max(0,int(time.time()-data['start']))
        if data['status']=='running':
            work=survey_progress.counts(folder,data,progress)
            if work:
                data['work']=work
                data['detail']=str(work['count'])+'/'+str(work['total'])
            forecast=survey_progress.estimate(data,progress,work)
            if forecast:
                data['forecast']=forecast
    return data

def revision(folder,flight,ident):
    '''Only list validated derivatives of a successful job in the same flight.'''
    receipt=read(folder.with_suffix('.revision'))
    if receipt.get('id')!=ident or receipt.get('flight')!=flight or receipt.get('status')!='done':
        return {}
    source=receipt.get('source','')
    if not re.fullmatch('[0-9a-f]{16}',source):return {}
    original=read(folder.parent/(source+'.request'))
    if original.get('status')!='done' or original.get('flight')!=flight:return {}
    if not all((folder/name).is_file() for name in FILES):return {}
    if (folder/'scene.glb').stat().st_size!=receipt.get('bytes'):return {}
    return receipt


def revisions(base):
    items=[]
    for path in base.glob('*/*.revision'):
        item=revision(path.with_suffix(''),path.parent.name,path.stem)
        if item:items.append(item)
    return sorted(items,key=lambda item:item['start'],reverse=True)


def summary(base):
    jobs=[detail(r) for r in requests(base)]
    return dict(**resources(base),levels=LEVELS,texture=TEXTURE,flights=list(flights().values()),
                jobs=jobs,revisions=revisions(base),busy=any(j['status'] in ACTIVE for j in jobs))

def submit(base,data,action='start'):
    fields={'level','flight'} if action=='start' else {'id','flight'}
    wait=action in ('start','resume') and data.get('wait') is True
    if wait:fields.add('wait')
    if action not in ('start','cancel','resume') or set(data)!=fields:return 400,{}
    flight=data['flight']
    if not isinstance(flight,str) or flight not in flights():return 400,{}
    if action=='start' and not valid(data['level']):return 400,{}
    with locked(base):
        home=base/flight
        if action!='start':
            ident=data['id']
            if not isinstance(ident,str) or not re.fullmatch('[0-9a-f]{16}',ident):return 400,{}
            req=home/(ident+'.request')
            old=read(req)
            if not old or old['flight']!=flight:return 404,{}
            if action=='cancel':
                if old['status'] not in ACTIVE:return 409,{}
                status='cancelled' if old['status']=='queued' else 'cancelling'
                old.update(status=status,elapsed=round(time.time()-old['start'],2))
                write(req,old)
                return 202,old
            if old['status'] not in RETRY:return 409,{}
            level=old['level']
        else:
            ident=secrets.token_hex(8)
            level=data['level']
            old={}
        if not flights()[flight]['buildable']:return 409,dict(error='未登记可用的原片清单')
        if any(read(r)['status'] in ACTIVE for r in requests(base)):return 409,dict(error='已有任务，请等待或先取消')
        state=resources(base)
        if not state['online']:return 503,dict(error='NAS 计算端离线')
        plan=state['plans'][level]
        if not plan['threads'] and not wait:
            return 409,dict(error='内存不足，可选择「内存足够时启动」。')
        if wait and state['memory']['limit']<plan['containerMinMB']:
            return 409,dict(error='当前容器上限低于该档位要求，请选择可用档位。')
        if shutil.disk_usage(base).free<4*1024**3:return 507,dict(error='工作盘剩余空间不足 4 GiB')
        home.mkdir(exist_ok=True)
        req=home/(ident+'.request')
        if action=='start' and (req.exists() or req.with_suffix('').exists()):return 409,{}
        item=dict(id=ident,flight=flight,status='queued',stage='queued',start=time.time(),level=level,
                  texture=TEXTURE,threads=plan['threads'],attempt=old.get('attempt',0)+1,
                  completed=old.get('completed',[]),previous=old.get('previous',0)+old.get('elapsed',0))
        if wait:
            item['wait']=True
            if not plan['threads']:item['stage']='waiting_memory'
        write(req,item)
        return 202,item

def review_input(h, folder, state, flight, slot):
    """Resolve camera data and individual originals only within this completed flight."""
    source = folder.parent / state.get('source', folder.name)
    progress = read(source / 'progress.json')
    if progress.get('flight') != flight['id'] or progress.get('status') != 'done':
        return h.reject(404)
    index = read(source / 'review.json')
    frames = index.get('frames', [])
    if not frames or len(frames) != progress.get('solve',{}).get('registered'):
        return h.reject(404)
    if slot is None:
        return h.send(index)
    if int(slot) >= len(frames) or not flight['buildable']:
        return h.reject(404)
    try:
        if flight.get('nas'):
            cfg = nas_library.config(IMPORTS, flight['id'])
        elif flight.get('imported'):
            cfg = catalog.import_config(IMPORTS, flight['id'])
        else:
            cfg = catalog.worker_config(flight['id'])
            if flight['id'] == 'lt074':
                cfg.update(images='/flight/data/demo/images',hashes=str(catalog._BASE/'compute/flight.sha256'))
        raw = Path(cfg['hashes']).read_bytes()
        if hashlib.sha256(raw).hexdigest() != progress.get('manifest_sha256'):
            return h.reject(409)
        manifest = catalog._parse_manifest(raw,flight['count'])
        name = frames[int(slot)]['name']
        if name not in manifest:
            return h.reject(404)
        path = Path(cfg['images'])/name
        if path.is_symlink() or not path.is_file():
            return h.reject(404)
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != manifest[name]:
            return h.reject(409)
    except (OSError,ValueError,KeyError):
        return h.reject(404)
    return h.send(content,typ='image/jpeg')

def api(h,base,p,post,data,binary):
    if p=='/device/survey' and not post:return h.send(summary(base))
    cover=re.fullmatch(r'/device/survey/([a-z0-9_-]+)/cover\.jpg',p)
    if not post and cover:
        from worker_albums import album,thumbnail
        row=flights().get(cover[1])
        if not row or not row['buildable']:return h.reject(404)
        images,names,_=album(row['id'],row,Path('/flight'))
        path=images/names[len(names)//2]
        if not path.is_file() or path.is_symlink():return h.reject(404)
        return thumbnail(h,path)
    if post and p in ('/device/survey/start','/device/survey/cancel','/device/survey/resume'):
        code,body=submit(base,data,p.rsplit('/',1)[1])
        return h.send(body,code)
    m=re.fullmatch(r'/device/survey/([a-z0-9_-]+)/([0-9a-f]{16})/([a-z]+\.[a-z]+|photo-([0-9]{1,6})\.jpg)',p)
    if not post and m and (m[3] in FILES or m[3]=='review.json' or m[4] is not None):
        flight=flights().get(m[1])
        if not flight:return h.reject(404)
        folder=base/m[1]/m[2]
        state=read(folder.with_suffix('.request')) or revision(folder,m[1],m[2])
        if state.get('status')=='done' and state['flight']==m[1] and state.get('id')==m[2]:
            if m[3] in FILES:return binary(h,folder/m[3],FILES[m[3]])
            return review_input(h,folder,state,flight,m[4])
    return h.reject(404)

def command(folder,item):
    return [sys.executable,'-Bu',str(ENGINE/'job.py'),str(folder/'run.json'),str(folder),
            str(item['level']),str(TEXTURE),str(item['threads'])]

def stop_group(proc):
    for sig in (signal.SIGTERM,signal.SIGKILL):
        try:os.killpg(proc.pid,sig)
        except ProcessLookupError:break
        deadline=time.monotonic()+2
        while time.monotonic()<deadline:
            proc.poll()
            try:os.killpg(proc.pid,0)
            except ProcessLookupError:break
            time.sleep(.05)
        else:continue
        break
    proc.wait(timeout=5)

def recover(base):
    with locked(base):
        for req in requests(base):
            item=detail(req)
            if item['status'] in ('running','cancelling'):
                item['status']='cancelled' if item['status']=='cancelling' else 'interrupted'
                write(req,item)

def complete(folder,item,returncode):
    info=read(folder/'progress.json')
    if info.get('start',0)<item['start']:return False
    for key in ('stage','completed','reused','seconds','faces','bytes'):
        if key in info:item[key]=info[key]
    if returncode or info.get('status')!='done' or 'validate' not in info.get('completed',[]):return False
    if any(info.get(k)!=item[k] for k in ('flight','level','texture')):return False
    if not all((folder/k).is_file() and (folder/k).stat().st_size for k in FILES):return False
    return info.get('sha256')==digest(folder/'scene.glb')

def run_next(base,command_builder=command,interval=1):
    with locked(base):
        current=[(r,read(r)) for r in requests(base)]
        if any(i['status'] in ('running','cancelling') for _,i in current):return False
        pick=next(((r,i) for r,i in reversed(current) if i['status']=='queued'),None)
        if not pick:return False
        req,item=pick
        folder=req.with_suffix('')
        if item['attempt']==1 and folder.exists():
            write(req,dict(item,status='failed',reason='工作目录已存在，已保护原文件'))
            return True
        plan=budget(memory())[item['level']]
        if shutil.disk_usage(base).free<4*1024**3:
            write(req,dict(item,status='interrupted',reason='资源不足，等待手动续跑'))
            return True
        if not plan['threads']:
            if item.get('wait'):
                if item['stage']!='waiting_memory':
                    item.update(stage='waiting_memory',threads=0)
                    write(req,item)
                return False
            write(req,dict(item,status='interrupted',reason='内存不足，等待手动续跑'))
            return True
        if item.get('wait') and not item['threads']:
            item['threads']=plan['threads']
        item.update(status='running',start=time.time(),stage='verify',threads=min(item['threads'],plan['threads']))
        write(req,item)
    proc=None
    outcome='failed'
    try:
        folder.mkdir(exist_ok=True)
        ident=item['flight']
        flight=flights()[ident]
        if flight.get('nas'):
            inputs=nas_library.config(IMPORTS,ident)
        elif flight.get('imported'):
            inputs=catalog.import_config(IMPORTS,ident)
        else:
            inputs=catalog.worker_config(ident)
        config=dict(inputs,id=ident)
        config.update(name=flight['project']+' · '+flight['flight'],epsg=flight['epsg'],timezone=flight['timezone'])
        write(folder/'run.json',config)
        with (folder/('attempt-%d.log'%item['attempt'])).open('xb') as log:
            if read(req)['status']!='cancelling':
                proc=subprocess.Popen(command_builder(folder,item),env=dict(os.environ,OMP_NUM_THREADS=str(item['threads']),OPENCV_FOR_THREADS_NUM=str(item['threads'])),stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
                while proc.poll() is None:
                    heartbeat(base)
                    if read(req)['status']=='cancelling':
                        stop_group(proc)
                        break
                    time.sleep(interval)
                if complete(folder,item,proc.returncode):outcome='done'
                elif proc.returncode in (-9,137):item['reason']='计算进程被终止，请检查内存'
    except Exception:
        traceback.print_exc()
        item['reason']='执行失败，请检查输入和阶段日志'
    finally:
        if proc is not None and proc.poll() is None:stop_group(proc)
        with locked(base):
            if read(req)['status']=='cancelling':outcome='cancelled'
            item.update(status=outcome,elapsed=round(time.time()-item['start'],2))
            write(req,item)
    return True

def worker(base):
    with (base/'.worker.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        recover(base)
        while True:
            heartbeat(base)
            if not run_next(base):time.sleep(2)

if __name__=='__main__':
    (RUNTIME/'scenes').mkdir(parents=True,exist_ok=True)
    worker(RUNTIME/'scenes')
