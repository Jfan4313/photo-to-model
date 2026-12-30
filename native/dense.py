"""Calibrated multi-pair stereo or native CUDA PatchMatch. Coordinates in metres."""
from sfm import *
import cv2 as cv
from functools import lru_cache
from scipy.spatial import cKDTree
from plyfile import PlyData,PlyElement
def clouds(path):
    p=PlyData.read(path)['vertex']
    return np.stack([p[k] for k in ('x','y','z')],1),np.stack([p[k] for k in ('red','green','blue')],1)
def savecloud(path,x,c,n):
    v=np.empty(len(x),dtype=[(k,'<f4') for k in 'x y z nx ny nz'.split()]+[(k,'u1') for k in 'red green blue'.split()])
    for k,d in zip(v.dtype.names,[*x.T,*n.T,*c.T]):v[k]=d
    PlyData([PlyElement.describe(v,'vertex')],byte_order='<').write(str(path))
def read(im,size):
    scale=4 if size<=1320 else 2 if size<=2640 else 1
    a=cv.imdecode(np.fromfile(im,np.uint8),{4:cv.IMREAD_REDUCED_COLOR_4,2:cv.IMREAD_REDUCED_COLOR_2,1:cv.IMREAD_COLOR}[scale])
    return cv.resize(a,(size,round(size*dimensions[1]/dimensions[0])),interpolation=cv.INTER_AREA)
def cams(rec):
    out=[]
    for a in sorted(rec.images.values(),key=lambda j:j.name):
        cam=a.camera
        ids={p.point3D_id for p in a.points2D if p.has_point3D()}
        f,cx,cy,k1,k2=cam.params
        out.append((a.name,a.projection_center(),a.cam_from_world().rotation.matrix(),cam.calibration_matrix(),np.array([k1,k2,0.,0.]),ids))
    return out
near, far = 69, 240
observer = np.array([-23,4,120])
bounds = None

def set_bounds(rec):
    global near,far,observer,bounds
    xyz = np.stack([p.xyz for p in rec.points3D.values()])
    observer = np.median([im.projection_center() for im in rec.images.values()],axis=0)
    low, high = np.percentile(xyz,[2,98],axis=0)
    altitude = observer[2]-np.percentile(xyz[:,2],18)
    if not 5<altitude<600:
        raise ValueError('需要有有效高度的航拍照片')
    low -= altitude*np.array([.06,.06,.1])
    high += altitude*np.array([.06,.06,.21])
    high[2] = min(high[2],observer[2]-.1*altitude)
    bounds = low,high
    near,far = altitude*.45,altitude*2.3

def pairs(views,level):
    use=set()
    for i,(_,o,r,_,_,ids) in enumerate(views):
        scores=[]
        for j,(_,b,q,_,_,other) in enumerate(views):
            if j==i:continue
            d=np.linalg.norm(o-b)
            par=r[2]@q[2]
            if not (near*.07<d<far*.27 and par>.72):continue
            scores.append((len(ids&other)*par**3/(1+abs(d-22)/25),j))
        for score,j in sorted(scores,reverse=True)[:1+(level>=1)+(level>=3)]:
            if score>=8:use.add(tuple(sorted((i,j))))
    return sorted(use)
def rectified(views,i,j,w,readim):
    _,a,r,*_=views[i];_,b,q,*_=views[j]
    span=np.linalg.norm(b-a);x=(b-a)/span
    y=np.cross(r[2]+q[2],x);y/=np.linalg.norm(y)
    R=np.stack([x,y,np.cross(x,y)])
    f=w*.57;h=round(w*.83)
    K=np.array([[f,0,w/2],[0,f,h/2],[0,0,1]])
    def rect(k):
        file,o,m,kk,d,_=views[k]
        pic=readim(file)
        ka=kk.copy();ka[:2]*=w/dimensions[0]
        u,v=cv.initUndistortRectifyMap(ka,d,R@m.T,K,(w,h),cv.CV_16SC2)
        return cv.remap(pic,u,v,cv.INTER_LINEAR)
    left,right=rect(i),rect(j)
    a0,b0=(cv.cvtColor(c,cv.COLOR_BGR2GRAY) for c in (left,right))
    lo=max(1,int(f*span/far))
    n=min(w//32*16,16*int(np.ceil((f*span/near-lo)/16)))
    matcher=cv.StereoSGBM_create(lo,n,5,8*25,32*25,1,31,10,90,2,cv.STEREO_SGBM_MODE_SGBM_3WAY)
    disp=matcher.compute(a0,b0).astype(np.float32)/16
    v,u=np.where((disp>=lo)&(a0>4))
    val=disp[v,u];ur=np.rint(u-val).astype(int)
    ok=(ur>2)&(b0[v,ur]>4)&(np.abs(b0[v,ur].astype(float)-a0[v,u])<37)
    u=u[ok];v=v[ok];z=f*span/val[ok]
    pts=np.stack([(u-w/2)*z/f,(v-h/2)*z/f,z],1)@R+a
    valid=region(pts)
    return pts[valid].astype('f4'),left[v[valid],u[valid],::-1]
def region(p):
    if bounds is not None:
        return ((p>=bounds[0]) & (p<=bounds[1])).all(axis=1)
    return (np.abs(p[:,0]+23)<102)&(np.abs(p[:,1]-4)<102)&(p[:,2]>-8)&(p[:,2]<69)
def voxel(p,step):
    a=np.floor((p+256)/step).astype(np.int64)
    if local:
        a-=a.min(axis=0)
        radix=int(a.max())+1
        return (a[:,0]*radix+a[:,1])*radix+a[:,2]
    return (a[:,0]*65536+a[:,1])*65536+a[:,2]
def stereo(rec,images,level):
    views=cams(rec);links=pairs(views,level);w=[800,1056,1320,1584,1980][level]
    @lru_cache(7)
    def cache(file):return read(images/file,w)
    stage('CPU 多视立体 · '+str(len(links))+' 组')
    chunk=[];ds=[.34,.24,.18,.15,.12][level]
    for count,(i,j) in enumerate(links):
        p,c=rectified(views,i,j,w,cache)
        k=np.unique(voxel(p,ds),return_index=True)[1]
        limit = min(110000,max(1,6400000//len(links))) if local else 110000
        if len(k)>limit:k=k[::int(np.ceil(len(k)/limit))]
        chunk.append((p[k],c[k],np.full(len(k),count,np.uint16)))
        if (count+1)%10==0:stage('多视立体 %d / %d'%(count+1,len(links)))
    cache.cache_clear()
    if not chunk:raise ValueError('No overlapping stereo views')
    p,c,index=(np.concatenate(l) for l in zip(*chunk));chunk.clear()
    # A voxel needs support from distinct stereo pairs. Quantize at staggered origins.
    ok=np.zeros(len(p),bool)
    for delta in [0,.31]:
        keys=voxel(p+delta,max(.62,ds*2.7))
        order=keys.argsort(kind='stable');key=keys[order]
        start=np.r_[0,np.flatnonzero(np.diff(key))+1];end=np.r_[start[1:]-1,len(key)-1]
        ok[order]|=np.repeat(index[order[start]]!=index[order[end]],end-start+1)
        del keys,order,key,start,end
    return p[ok],c[ok]
def cuda(gpu,images,w,threads,level):
    stage('CUDA · 去畸变与 PatchMatch')
    os.environ['QT_PLUGIN_PATH']=str(gpu.parent.parent/'plugins')
    cli(gpu,'image_undistorter','--image_path',images,'--input_path','metric','--output_path','mvs','--output_type','COLMAP','--max_image_size',w,'--num_patch_match_src_images',min(10,4+level*2))
    cli(gpu,'patch_match_stereo','--workspace_path','mvs','--PatchMatchStereo.gpu_index',0,'--PatchMatchStereo.max_image_size',w,'--PatchMatchStereo.geom_consistency',1,'--PatchMatchStereo.num_iterations',3+level,'--PatchMatchStereo.cache_size',2)
    stage('CUDA 深度图完成 · 融合')
    cli(gpu,'stereo_fusion','--workspace_path','mvs','--input_type','geometric','--output_path','cuda.ply','--StereoFusion.min_num_pixels',3,'--StereoFusion.num_threads',threads,'--StereoFusion.use_cache',1,'--StereoFusion.cache_size',2)
    p,c=clouds('cuda.ply');k=region(p)
    if k.sum()<12000:raise ValueError('Insufficient points')
    return p[k],c[k]
def fuse(p,c,level):
    stage('点云滤噪与法线估计')
    ds=[.39,.28,.21,.16,.12][level]
    ids,inverse,n=np.unique(voxel(p,ds),return_inverse=True,return_counts=True)
    x=np.stack([np.bincount(inverse,z)/n for z in p.T],1)
    rgb=np.stack([np.bincount(inverse,z)/n for z in c.T],1)
    if len(x)<3000:raise ValueError('Sparse point set')
    tree=cKDTree(x);normals=[];valid=[]
    for i in range(0,len(x),32000):
        dist,nb=tree.query(x[i:i+32000],k=16,workers=2)
        y=x[nb];y-=y.mean(1,keepdims=True)
        val,v=np.linalg.eigh(y.transpose(0,2,1)@y)
        nm=v[:,:,0].copy()
        toward=observer-x[i:i+len(nb)]
        nm[(nm*toward).sum(1)<0]*=-1
        normals.append(nm);valid.append((dist[:,-1]<max(ds*6,1.26))&(val[:,0]<.65*val[:,1]))
    keep=np.concatenate(valid)
    return x[keep].astype('f4'),rgb[keep].astype('u1'),np.concatenate(normals)[keep].astype('f4')
def build(images,threads,level,gpu=None):
    cv.setNumThreads(min(4,threads))
    rec=col.Reconstruction('metric')
    if local:
        set_bounds(rec)
    if gpu:
        try:
            p,c=cuda(gpu,images,[960,1320,1728,2200,2640][level],threads,level)
            backend='CUDA PatchMatch'
        except Exception as exc:
            print(exc,flush=True);stage('CUDA 未完成，改用 CPU');gpu=None
    if not gpu:p,c=stereo(rec,images,level);backend='CPU SGBM'
    x,c,n=fuse(p,c,level)
    if len(x)<5000:raise ValueError('insufficient dense points')
    savecloud('dense.ply',x,c,n)
    return backend,len(x)
if __name__=='__main__':
    t=time.perf_counter();print(build(Path(sys.argv[1]),4,1),time.perf_counter()-t)
