"""Batch reconstruction from EXIF photos. No network, saved calibration or project constants."""
from pathlib import Path
import json,os,sys,subprocess,time,math
import numpy as np, pycolmap as col
from PIL import Image
LEVELS=json.loads(Path(__file__).with_name('levels.json').read_text())
def stage(msg):print('STAGE',msg,flush=True)
def inventory(src,limit,names=None):
 rows=[]
 for p in sorted(src.iterdir()):
  if names is not None and p.name not in names:continue
  if not p.is_file() or p.suffix.lower() not in ('.jpg','.jpeg'):continue
  with Image.open(p) as im:
   tags=im.getexif().get_ifd(34853)
   if not all(i in tags for i in (1,2,3,4,6)):raise ValueError(f'Missing GPS: {p.name}')
   def dec(k):return sum(float(a)/60**i for i,a in enumerate(tags[k]))*(-1 if tags[k-1] in ('S','W') else 1)
   rows.append((p,dec(2),dec(4),float(tags[6])*(-1 if tags.get(5) in (1,b'\x01') else 1),im.size))
 if len(rows)<8 or len(set(r[-1] for r in rows))!=1:raise ValueError('Need >=8 overlapping JPEGs from one camera with consistent dimensions')
 latitude,longitude=np.median([r[1:3] for r in rows],axis=0)
 epsg=(32600 if latitude>0 else 32700)+min(60,max(1,1+int((longitude+180)//6)))
 geo=''.join(f'{lat} {lon} {z}\n' for p,lat,lon,z,size in rows)
 result=subprocess.run(['cs2cs','EPSG:4326','EPSG:'+str(epsg),'-f','%.6f'],input=geo,text=True,capture_output=True,check=True)
 g=np.array([list(map(float,row.split())) for row in result.stdout.splitlines()])
 if g.shape!=(len(rows),3) or not np.isfinite(g).all():raise ValueError('Invalid GPS')
 subset=np.arange(len(rows))
 if limit:
  if limit<8:raise ValueError('limit must be at least 8')
  subset=np.sort(np.argsort(np.linalg.norm(g[:,:2]-np.median(g[:,:2],axis=0),axis=1))[:limit])
 rtc=np.r_[np.rint(np.median(g[subset,:2],axis=0)),0.]
 gps={};sources={};images=Path('images');images.mkdir(exist_ok=True)
 for i in subset:
  name=f'frame{i:05d}.jpg'
  link=images/name
  if link.is_symlink():
   if link.resolve()!=rows[i][0].resolve():raise ValueError('Input link changed')
  else:link.symlink_to(rows[i][0])
  gps[name]=g[i].tolist();sources[name]=rows[i][0].name
 Path('inventory.json').write_text(json.dumps(dict(gps=gps,source=sources,total=len(rows),rtc=rtc.tolist(),epsg=int(epsg)),indent=1,ensure_ascii=False))
 return images,gps,rtc
def write_poses(rec, output):
    """A compact, read-only projection index for the completed scene."""
    inventory=json.loads((output/'inventory.json').read_text())
    frames=[]
    for view in sorted(rec.images.values(),key=lambda im:im.name):
        cam=view.camera
        if cam.model.name!='RADIAL' or view.name not in inventory['source']:
            raise ValueError('Unexpected camera or frame')
        frames.append(dict(name=inventory['source'][view.name],width=cam.width,height=cam.height,
                           params=cam.params.tolist(),center=view.projection_center().tolist(),
                           rotation=view.cam_from_world().rotation.matrix().tolist()))
    payload=dict(rtc=inventory['rtc'],epsg=inventory['epsg'],frames=frames)
    temp=output/'review.json.part'
    temp.write_text(json.dumps(payload,ensure_ascii=False,allow_nan=False,separators=(',',':')))
    temp.replace(output/'review.json')


def index_existing(output):
    """Read a completed solution without re-running any reconstruction stage."""
    from job import digest
    progress=json.loads((output/'progress.json').read_text())
    if progress['status']!='done' or digest(output/'scene.glb')!=progress['sha256']:
        raise ValueError('Incomplete or changed model')
    for phase in ('verify','map'):
        stamp=json.loads((output/'stages'/(phase+'.json')).read_text())
        for name,sha in stamp['files'].items():
            if digest(output/name)!=sha:raise ValueError('Changed input '+name)
    rec=col.Reconstruction(output/'metric')
    if len(rec.images)!=progress['solve']['registered']:raise ValueError('Camera count changed')
    write_poses(rec,output)

def solve(images,threads,level,gps,rtc,only=None,db=Path('cpu.db')):
    start=time.perf_counter()
    files=sorted(p.name for p in images.glob('*.jpg'))
    assert len(files)>=8 and all(x in gps for x in files)
    size=LEVELS[level]['feature']
    count=[2400,3700,5100,6900,9500][level]
    if only in (None,'features'):
        stage('特征提取 · '+'CPU'+' · '+str(size))
        ext=col.FeatureExtractionOptions(num_threads=(1 if level==4 else min(2,threads) if level==3 else threads),max_image_size=size)
        ext.sift.max_num_features=count
        col.extract_features(db,images,camera_mode=col.CameraMode.SINGLE,reader_options=col.ImageReaderOptions(camera_model='RADIAL'),extraction_options=ext,device=col.Device.cpu)
        if only=='features':return
    mid=time.perf_counter()
    if only in (None,'match'):
        stage('航片匹配')
        pairs=set()
        g=np.array([gps[f] for f in files])
        for i,name in enumerate(files):
            for j in list(np.argsort(np.linalg.norm(g-g[i],axis=1))[1:([14,18,23,28,34][level]+1)])+list(range(i+1,min(i+6,len(files)))):
                if i!=j:pairs.add(' '.join(sorted([name,files[j]])))
        Path('pairs.txt').write_text('\n'.join(sorted(pairs))+'\n')
        col.match_image_pairs(db,matching_options=col.FeatureMatchingOptions(num_threads=threads),pairing_options=col.ImportedPairingOptions(match_list_path=Path('pairs.txt')),device=col.Device.cpu)
        if only=='match':return
    mark=time.perf_counter()
    if only=='map':pairs=Path('pairs.txt').read_text().splitlines()
    stage('增量空三与光束法平差')
    out=Path('sparse') if only is None else Path('sparse-'+os.urandom(5).hex());out.mkdir(exist_ok=True)
    opt=col.IncrementalPipelineOptions(num_threads=threads,random_seed=7,multiple_models=False,min_model_size=8)
    opt.ba_global_max_refinements=2;opt.ba_global_max_num_iterations=32;opt.ba_local_max_num_iterations=15
    sol=col.incremental_mapping(db,images,out,options=opt)
    if not sol:raise RuntimeError('no reconstruction')
    rec=max(sol.values(),key=lambda x:x.num_reg_images())
    reg=list(rec.images.values())
    if len(reg)<len(files)*.8:raise RuntimeError('under 80 percent registered')
    a=np.stack([im.projection_center() for im in reg]);b=np.array([gps[im.name] for im in reg])-rtc
    mask=np.ones(len(a),bool)
    for _ in range(3):
        x=a[mask];y=b[mask]
        u,s,v=np.linalg.svd((x-x.mean(0)).T@(y-y.mean(0)))
        sign=np.sign(np.linalg.det(u@v));rot=u@np.diag([1.,1.,sign])@v
        scale=(s[0]+s[1]+sign*s[2])/np.square(x-x.mean(0)).sum()
        tr=y.mean(0)-scale*x.mean(0)@rot
        err=np.linalg.norm(scale*a@rot+tr-b,axis=1)
        mask=err<max(1.,3*np.median(err))
    if np.median(err)>3 or mask.sum()<8:raise RuntimeError('poor GNSS alignment')
    rec.transform(col.Sim3d(scale,col.Rotation3d(rot.T),tr))
    Path('metric').mkdir(exist_ok=True);rec.write('metric')
    stats=dict(images=len(files),registered=len(reg),points=rec.num_points3D(),reprojection_px=rec.compute_mean_reprojection_error(),camera_fit_m=float(np.median(err)),feature_px=size,pairs=len(pairs),feature_s=mid-start,match_s=mark-mid,mapper_s=time.perf_counter()-mark,backend='CPU')
    if only=='map':
        write_poses(rec,Path('.'))
        elapsed=json.loads(Path('progress.json').read_text())['seconds']
        stats.update(feature_s=elapsed['features'],match_s=elapsed['match'])
    Path('solve.json').write_text(json.dumps(stats,indent=2))
    print(stats,flush=True)
    return rec
def calibrate(src,limit=0,level=1,threads=4):
 images,gps,rtc=inventory(src,limit)
 stage('Inputs '+str(len(gps)))
 solve(images,threads,level,gps,rtc)
def isolated_step(op,threads,level):
    # A partially updated SQLite database must never replace a completed phase.
    import sqlite3, tempfile
    snapshot={'features':None,'match':'features.db','map':'match.db'}[op]
    inv=json.loads(Path('inventory.json').read_text())
    with tempfile.TemporaryDirectory(prefix='stage-',dir='.') as work:
        db=Path(work)/'cpu.db'
        if snapshot:
            import shutil
            shutil.copyfile(snapshot,db)
        solve(Path('images'),threads,level,inv['gps'],np.array(inv['rtc']),op,db)
        if op!='map':
            with sqlite3.connect(db) as conn:
                if conn.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0]:raise RuntimeError('Database busy')
                if conn.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise RuntimeError('Database corrupt')
                table='keypoints' if op=='features' else 'two_view_geometries'
                if conn.execute('SELECT count(*) FROM '+table+' WHERE rows>0').fetchone()[0]<1:raise ValueError('Empty '+op)
            conn.close()
            db.replace(op+'.db')

if __name__=='__main__':
 if sys.argv[1]=='--phase':
  isolated_step(sys.argv[2],int(sys.argv[3]),int(sys.argv[4]))
  sys.exit(0)
 src=Path(sys.argv[1]).resolve()
 os.chdir(sys.argv[2])
 calibrate(src,int(sys.argv[3]),int(sys.argv[4]) if len(sys.argv)>4 else 1)
