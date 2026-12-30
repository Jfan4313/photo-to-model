"""Windows local job. Only the selected photos, GLB, PLY and report are involved."""
import sys
from pathlib import Path
import json
import time

from local_input import inventory


def run():
    images = Path('images')
    threads, level = map(int,sys.argv[1:3])
    gpu = Path(sys.argv[3]) if len(sys.argv)>3 else None
    print('STAGE 核验原片与定位',flush=True)
    source = inventory(images)
    Path('local.json').write_text(json.dumps(source))
    from mesh import solve, build, surface, levels, stage
    start = time.perf_counter()
    if gpu:
        try:
            solve(images,threads,level,gpu)
        except Exception as exc:
            print(exc,flush=True)
            stage('CUDA 特征或匹配失败，改用 CPU')
            gpu = None
    if not gpu:
        solve(images,threads,level)
    info = json.loads(Path('solve.json').read_text())
    backend, count = build(images,threads,level,gpu)
    stage('泊松网格')
    surface(level,threads)
    Path('out').mkdir()
    mesh = levels(images,level)
    info.update(dense_backend=backend,cloud=count,levels=mesh,level=level,
                rtc=source['rtc'],epsg=source['epsg'],dimensions=source['dimensions'],
                seconds=time.perf_counter()-start,field_verified=False)
    Path('out/report.json').write_text(json.dumps(info,indent=2,allow_nan=False))
    print('ENGINE '+info['backend']+' / '+backend,flush=True)


if __name__ == '__main__':
    try:
        run()
    except Exception as exc:
        print('ERROR '+str(exc),flush=True)
        raise
