"""Single flight offline entry point. No network, no user-provided command line options."""
from gaussians import train
from repair import *
import shutil,traceback
def pipeline(images,threads,level,gpu):
    t0=time.perf_counter();times={}
    def run(name,f,*args):
        t=time.perf_counter();r=f(*args);times[name]=time.perf_counter()-t;return r
    out.mkdir(exist_ok=True)
    if gpu:
        os.environ['QT_PLUGIN_PATH']=str(gpu.parent.parent/'plugins')
        try:run('sfm',solve,images,threads,level,gpu)
        except Exception:
            traceback.print_exc();stage('显卡特征阶段失败，使用 CPU 重试')
            times['gpu_attempt']=time.perf_counter()-t0
            gpu=None
    if not gpu:run('sfm',solve,images,threads,level)
    info=json.loads(Path('solve.json').read_text())
    engine,num=run('dense',build,images,threads,level,gpu)
    stage('泊松网格')
    run('mesh',surface,level,threads)
    lod=run('lod',levels,images,level)
    geo=run('maps',maps,images,level)
    fixes=run('repair',products,images,level,threads)
    splat=run('gaussians',train,images,level)
    shutil.copyfile('dense.ply',out/'dense.ply')
    info.update(version='0.7',level=level,dense_backend=engine,cloud=num,levels=lod,geo=geo,repair=fixes,gaussian=splat,rtc=rtc.tolist(),seconds=times,total=time.perf_counter()-t0)
    (out/'report.json').write_text(json.dumps(info,indent=2,allow_nan=False))
    print('ENGINE '+info['backend']+' / '+engine,flush=True)
    print('TOTAL',info['total'],flush=True)
if __name__=='__main__':
    images=Path(sys.argv[1]);threads=int(sys.argv[2]);level=int(sys.argv[3])
    assert 1<=threads<=12 and 0<=level<=4
    pipeline(images,threads,level,Path(sys.argv[4]) if len(sys.argv)>4 else None)
