"""Build a georeferenced scene from one new solution. Optional reviewed geometry belongs to the site."""
import json,sys,subprocess,time,hashlib
from pathlib import Path
from job import write

def build(config,cfg,dest,level,texture,phase,stats):
    engine=Path(__file__).resolve().parent
    if texture not in (2048,4096,8192):raise ValueError('Invalid texture size')
    stats['texture']=texture
    stats['stereo']=json.loads((dest/'stereo_stats.json').read_text())
    original=json.loads((dest/'inventory.json').read_text())
    scene={}
    if cfg.get('scene'):
        scene=json.loads((config.parent/cfg['scene']).read_text())
        # Coordinates, photos and subject are always generated for this run.
        for key in ['anchor','anchor_textures','origin','axes']:
            scene.pop(key,None)
    scene.update(name=cfg.get('name',scene.get('name','')),flight=cfg.get('id'),images='images',points='points.ply',metric='metric',epsg=original['epsg'],
                 rtc=original['rtc'],texture=texture,level=level)
    if cfg.get('adapter'):
        def subject():
            script=config.parent/cfg['adapter']
            subprocess.run([sys.executable,'-Bu',str(script),str(config),str(engine),str(level),str(texture)],cwd=dest,check=True)
            envelope=json.loads((dest/'envelope.json').read_text())
            stats['control']=json.loads((dest/'control.json').read_text())['check']
            stats['roof']=envelope
        phase('subject',subject)
        envelope=stats['roof']
        scene.update(anchor='subject.glb',origin=envelope['center'],axes=envelope['axes'])
    automatic = not cfg.get('scene') and not cfg.get('adapter') and texture==2048
    if automatic:
        from coverage import build as build_coverage
        scene['automatic']=True
        write(dest/'scene.json',scene)
        report=build_coverage(dest,dest,Path(cfg['images']),scene,phase)
        stats.update(cameras=report['originals'],points=report['points'],tile_points=report['points_in_extent'],
                     blocks=0,faces=report['faces'],bytes=report['bytes'],sha256=report['sha256'],
                     coverage={k:report[k] for k in ('bounds','resolution_m','vertical_breaks','canopy','missing_texels')})
    else:
        build_context(dest,scene,phase,stats)
    def verify():
        import bundle
        from PIL import Image
        from io import BytesIO
        j,b=bundle.read_glb(dest/'scene.glb')
        sizes=[]
        for im in j['images']:
            v=j['bufferViews'][im['bufferView']]
            i=v.get('byteOffset',0)
            with Image.open(BytesIO(b[i:i+v['byteLength']])) as pic:
                sizes.append(pic.size)
                pic.verify()
        if max(map(max,sizes))!=texture or j['extras']['site']['texture']!=texture:
            raise ValueError('Wrong atlas resolution')
        stats['image_sizes']=sizes
        if automatic:
            stats['review']=dict(panels=0,unsourced=0,flagged=int(report['canopy'] is not None),
                                 uncovered_texels=report['missing_texels'],field_verified=False)
        else:
            q=json.loads((dest/'quality.json').read_text())
            stats['review']=dict(panels=q['panels'],unsourced=q['unsourced'],
                             flagged=sum(bool(b['review']) for b in q['buildings']))
        stats['point_origin']=dict(epsg=original['epsg'],rtc=original['rtc'],units='m')
    phase('validate',verify)


def build_context(dest,scene,phase,stats):
    write(dest/'scene.json',scene)
    from survey import Survey,cv
    import surfaces,quality,landscape,bundle
    cv.setNumThreads(min(3,stats['threads']))
    def terrain():
        nonlocal a
        a=Survey(dest/'scene.json',dest)
        stats.update(cameras=len(a.views),tile_points=len(a.pts),blocks=len(a.blocks))
        from plyfile import PlyData
        stats['points']=PlyData.read(str(dest/'points.ply'))['vertex'].count
    a=None
    phase('terrain',terrain)
    def texture_stage():
        surfaces.process(a)
        quality.audit(a)
    phase('texture',texture_stage)
    def export():
        s=bundle.Scene(a)
        bundle.foundation(a,s)
        landscape.detail(s)
        s.export()
        result=json.loads((dest/'manifest.json').read_text())
        stats.update(faces=result['faces'],bytes=result['bytes'],sha256=result['sha256'])
    phase('export',export)
