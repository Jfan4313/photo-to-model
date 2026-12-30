"""Native COLMAP, fixed flight. All job output paths relative to working directory."""
import os,sys,json,time,subprocess
from pathlib import Path
import numpy as np,pycolmap as col
home=Path(__file__).resolve().parent
local = json.loads(Path('local.json').read_text()) if Path('local.json').is_file() else None
gps = local['gps'] if local else json.loads((home/'exif.json').read_text())
rtc = np.array(local['rtc'] if local else [574096.,2536870.,0.])
dimensions = local['dimensions'] if local else [5280,3956]
def stage(s):print('STAGE '+s,flush=True)
def cli(binary,*args):
    subprocess.run([str(binary),*map(str,args)],check=True)
def solve(images,threads,level,gpu=None):
    start=time.perf_counter()
    files=sorted(p.name for p in images.glob('*.JPG'))
    assert (8<=len(files)<=2000 if local else len(files) in (16,61)) and all(x in gps for x in files)
    db=Path('cuda.db' if gpu else 'cpu.db')
    size=[1280,1760,2200,2720,3400][level]
    count=[2400,3700,5100,6900,9500][level]
    stage('特征提取 · '+('CUDA' if gpu else 'CPU')+' · '+str(size))
    if gpu:
        cli(gpu,'feature_extractor','--database_path',db,'--image_path',images,'--ImageReader.single_camera',1,'--ImageReader.camera_model','RADIAL','--FeatureExtraction.use_gpu',1,'--FeatureExtraction.max_image_size',size,'--SiftExtraction.max_num_features',count,'--FeatureExtraction.num_threads',threads)
    else:
        ext=col.FeatureExtractionOptions(num_threads=threads,max_image_size=size)
        ext.sift.max_num_features=count
        col.extract_features(db,images,camera_mode=col.CameraMode.SINGLE,reader_options=col.ImageReaderOptions(camera_model='RADIAL'),extraction_options=ext,device=col.Device.cpu)
    mid=time.perf_counter()
    stage('航片匹配')
    pairs=set()
    g=np.array([gps[f] for f in files])
    for i,name in enumerate(files):
        for j in list(np.argsort(np.linalg.norm(g-g[i],axis=1))[1:([14,18,23,28,34][level]+1)])+list(range(i+1,min(i+6,len(files)))):
            if i!=j:pairs.add(' '.join(sorted([name,files[j]])))
    Path('pairs.txt').write_text('\n'.join(sorted(pairs))+'\n')
    if gpu:
        cli(gpu,'matches_importer','--database_path',db,'--match_list_path','pairs.txt','--match_type','pairs','--FeatureMatching.use_gpu',1,'--FeatureMatching.num_threads',threads)
    else:
        col.match_image_pairs(db,matching_options=col.FeatureMatchingOptions(num_threads=threads),pairing_options=col.ImportedPairingOptions(match_list_path=Path('pairs.txt')),device=col.Device.cpu)
    mark=time.perf_counter()
    stage('增量空三与光束法平差')
    out=Path('sparse-gpu' if gpu else 'sparse');out.mkdir(exist_ok=True)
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
    stats=dict(images=len(files),registered=len(reg),points=rec.num_points3D(),reprojection_px=rec.compute_mean_reprojection_error(),camera_fit_m=float(np.median(err)),feature_px=size,pairs=len(pairs),feature_s=mid-start,match_s=mark-mid,mapper_s=time.perf_counter()-mark,backend='CUDA requested' if gpu else 'CPU')
    Path('solve.json').write_text(json.dumps(stats,indent=2))
    print(stats,flush=True)
    return rec
if __name__=='__main__':solve(Path(sys.argv[1]),4,int(sys.argv[2]))
