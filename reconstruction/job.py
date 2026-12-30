"""One survey in an isolated directory. Resume only completed, intact stages."""
import hashlib,json,os,re,subprocess,sys,tempfile,time
from pathlib import Path

ENGINE=Path(__file__).resolve().parent
OUTPUTS={
    'verify':['inventory.json'],
    'features':['features.db'],
    'match':['match.db','pairs.txt'],
    'map':['solve.json','review.json','metric/cameras.bin','metric/images.bin','metric/points3D.bin'],
    'stereo':['points.ply','stereo_stats.json'],
    'subject':['subject.glb','control.json','envelope.json','parts.json','depth.json'],
    'texture':['terrain.jpg','facades.jpg','panels.json','buildings.json','ground.json','quality.json'],
    'export':['scene.glb','manifest.json','context.json']
}

def write(path,data):
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False,encoding='utf8') as file:
        json.dump(data,file,ensure_ascii=False,allow_nan=False,indent=2)
        file.flush()
        os.fsync(file.fileno())
    os.replace(file.name,path)

def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def signature(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()

def sources(cfg):
    rows={}
    root=Path(cfg['images'])
    for line in Path(cfg['hashes']).read_text().splitlines():
        sha,name=line.split(None,1)
        if (not re.fullmatch('[0-9a-f]{64}',sha) or Path(name).name!=name or
            name in rows or Path(name).suffix.lower() not in ('.jpeg','.jpg')):
            raise ValueError('Invalid source manifest')
        rows[name]=sha
    if len(rows)<8:raise ValueError('Insufficient photos')
    if not cfg.get('subset'):
        found={p.name for p in root.iterdir() if p.suffix.lower() in ('.jpg','.jpeg')}
        if set(rows)!=found:raise ValueError('Flight list changed')
    for name,sha in rows.items():
        p=root/name
        if p.is_symlink() or not p.is_file() or digest(p)!=sha:raise ValueError('Original changed')
    return rows

def identity(cfg,level,texture):
    deps=[Path(cfg[k]) for k in ('hashes','scene','marks','adapter') if cfg.get(k)]
    deps.extend(sorted(ENGINE.glob('*.py')))
    deps.extend([ENGINE/'levels.json',ENGINE/'requirements.txt',ENGINE.parent/'roof.py'])
    return signature([cfg,level,texture,[(p.name,digest(p)) for p in deps]])

def checkpoint(root,key,stats):
    cache=root/'stages'
    cache.mkdir(exist_ok=True)
    reusable=True
    def phase(name,fn,*args,outputs=None):
        nonlocal reusable
        stamp=cache/(name+'.json')
        paths=OUTPUTS.get(name) if outputs is None else outputs
        stats['stage']=name
        write(root/'progress.json',stats)
        if reusable and paths and stamp.is_file():
            try:
                record=json.loads(stamp.read_text())
                if record['key']==key and all(record['files'][k]==digest(root/k) for k in paths):
                    stats.update(record['metadata'])
                    stats['seconds'][name]=record['seconds']
                    stats['reused'].append(name)
                    stats['completed'].append(name)
                    write(root/'progress.json',stats)
                    return
            except (OSError,ValueError,KeyError,TypeError):
                pass
        if paths:
            # Invalidate descendants before running, including in the event of another interruption.
            reusable=False
            remaining=list(OUTPUTS)[list(OUTPUTS).index(name):]
            for stage in remaining:
                (cache/(stage+'.json')).unlink(missing_ok=True)
        t=time.monotonic()
        before=set(stats)
        fn(*args)
        stats['seconds'][name]=round(time.monotonic()-t,3)
        if paths:
            if not all((root/k).is_file() and (root/k).stat().st_size for k in paths):
                raise RuntimeError('Incomplete stage '+name)
            files={k:digest(root/k) for k in paths}
            write(stamp,dict(key=key,files=files,seconds=stats['seconds'][name],
                             metadata={k:stats[k] for k in set(stats)-before}))
        stats['completed'].append(name)
        write(root/'progress.json',stats)
    return phase

def main(config,dest,level,texture,threads=4):
    if level not in range(5) or texture not in (2048,4096,8192) or not 1<=threads<=4:
        raise ValueError('Invalid quality')
    cfg=json.loads(config.read_text())
    for k in ('images','hashes','scene','marks','adapter'):
        if k in cfg:cfg[k]=str((config.parent/cfg[k]).resolve())
    dest.mkdir(exist_ok=True,parents=True)
    os.chdir(dest)
    started=time.monotonic()
    stats=dict(level=level,texture=texture,flight=cfg.get('id'),threads=threads,status='running',
               stage='verify',start=time.time(),seconds={},completed=[],reused=[])
    write(dest/'progress.json',stats)
    try:
        rows=sources(cfg)
        stats.update(project=cfg.get('name'),timezone=cfg.get('timezone'),manifest_sha256=digest(Path(cfg['hashes'])),
                     originals=len(rows),input_check_s=round(time.monotonic()-started,3))
        key=identity(cfg,level,texture)
        phase=checkpoint(dest,key,stats)
        def verify():
            import flight
            flight.inventory(Path(cfg['images']),0,names=set(rows))
        phase('verify',verify)
        inv=json.loads(Path('inventory.json').read_text())
        if cfg.get('epsg',inv['epsg'])!=inv['epsg']:raise ValueError('Projection changed')
        if set(inv['source'].values())!=set(rows):raise ValueError('Source set changed')
        # Symbolic links are reconstructed only from verified names, never from client paths.
        for name,src in inv['source'].items():
            if not re.fullmatch(r'frame[0-9]+\.jpg',name):raise ValueError('Bad frame ID')
            link=Path('images')/name
            if not link.is_symlink() or link.resolve()!=(Path(cfg['images'])/src).resolve():
                raise ValueError('Flight link changed')
        if set(p.name for p in Path('images').iterdir())!=set(inv['source']):raise ValueError('Unexpected inputs')
        env=dict(os.environ,OMP_NUM_THREADS=str(threads))
        for step in ('features','match','map'):
            def process():
                subprocess.run([sys.executable,'-Bu',str(ENGINE/'flight.py'),'--phase',step,str(threads),str(level)],check=True,env=env)
            phase(step,process)
        stats['solve']=json.loads(Path('solve.json').read_text())
        def dense():
            subprocess.run([sys.executable,'-Bu',str(ENGINE/'stereo.py'),str(dest),str(level),str(threads)],check=True,env=env)
        phase('stereo',dense)
        from finish import build
        build(config,cfg,dest,level,texture,phase,stats)
        stats.update(status='done',stage='done')
    except Exception:
        stats.update(status='failed')
        raise
    finally:
        stats.update(elapsed=round(time.monotonic()-started,3),end=time.time())
        write(dest/'progress.json',stats)

if __name__=='__main__':
    main(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),*map(int,sys.argv[3:]))
