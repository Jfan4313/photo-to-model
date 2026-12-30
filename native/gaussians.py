"""Anisotropic surface Gaussians, fixed geometry and fitted degree-zero radiance.
A low-res visibility pass masks occlusions, then optimise splat colours from the photos.
"""
from mesh import *
from scipy.spatial.transform import Rotation
def train(images,level):
    stage('三维高斯 · 估计切平面和协方差')
    v=PlyData.read('dense.ply')['vertex']
    pts,rgb=clouds('dense.ply')
    # Spatial decimation before sorting or optimization.
    ids=np.unique(voxel(pts,[.63,.55,.48,.40,.34][level]),return_index=True)[1]
    if len(ids)>320000:ids=np.random.default_rng(47).choice(ids,320000,replace=False)
    p=pts[ids].copy();rgb=rgb[ids].astype('f4')/255
    normal=np.stack([v[k][ids] for k in ('nx','ny','nz')],1)
    d=cKDTree(p).query(p,k=7,workers=2)[0][:,5]
    scale=np.clip(d*.48,.08,.64).astype('f4')
    n=normal/np.maximum(1e-8,np.linalg.norm(normal,axis=1,keepdims=True))
    a=np.cross(n,np.where((abs(n[:,2])>.8)[:,None],[0.,1.,0.],[0.,0.,1.]))
    a/=np.maximum(1e-8,np.linalg.norm(a,axis=1,keepdims=True));b=np.cross(n,a)
    basis=np.stack([a,b,n],2)
    quat=Rotation.from_matrix(basis).as_quat()[:,[3,0,1,2]]
    sizes=scale[:,None]*np.array([[1,1,.24]],np.float32)
    alpha=np.full(len(p),.84,np.float32)
    rec=col.Reconstruction('metric');views=choose(cams(rec),p)
    initial=rgb.copy();loss=[]
    # Accumulate the adjoint of normalized Gaussian blending over 3x3 footprints.
    # Optimize RGB only. A depth gate rejects occluded samples.
    w,h=480,360
    for epoch in range(3):
        grad=(initial-rgb)*.12;weight=np.full((len(p),1),.12,np.float32)
        sq=0.;cnt=0
        for cam in views[:12]:
            uv,z=project(cam,p);uv=uv*[w,h]-.5
            idx=np.where((uv[:,0]>1)&(uv[:,0]<w-2)&(uv[:,1]>1)&(uv[:,1]<h-2)&(z>0))[0]
            if not len(idx):continue
            q=uv[idx];base=q.round().astype(int)
            sigma=np.clip(scale[idx]*(w*cam[3][0,0]/5280)/z[idx],.48,1.6)
            addr=base[:,1]*w+base[:,0]
            depth=np.full(w*h,np.inf);np.minimum.at(depth,addr,z[idx])
            depth=cv.erode(depth.reshape(h,w).astype('f4'),np.ones((3,3),np.uint8)).ravel()
            target=read(images/cam[0],w)
            target=cv.resize(target,(w,h))[:,:,::-1].reshape(-1,3)/255.
            delta=q-base;layers=[]
            total=np.zeros(w*h);image=np.zeros((w*h,3))
            for y in [-1,0,1]:
                for x in [-1,0,1]:
                    pix=addr+y*w+x
                    k=np.exp(-.5*((delta[:,0]-x)**2+(delta[:,1]-y)**2)/sigma**2)*alpha[idx]
                    k[z[idx]>depth[pix]+1.4]=0
                    layers.append((pix,k))
                    total+=np.bincount(pix,k,minlength=w*h)
                    for j in range(3):image[:,j]+=np.bincount(pix,k*rgb[idx,j],minlength=w*h)
            valid=total>.2
            res=target-image/np.maximum(.05,total[:,None])
            sq+=np.sum(res[valid]**2);cnt+=3*valid.sum()
            res=np.clip(res,-.20,.20);res[~valid]=0
            dc=np.zeros((len(idx),3));den=np.zeros(len(idx))
            for pix,k in layers:
                k=k/np.maximum(.05,total[pix])
                dc+=k[:,None]*res[pix];den+=k
            grad[idx]+=dc;weight[idx,0]+=den
        loss.append(float(np.sqrt(sq/max(cnt,1))))
        rgb=np.clip(rgb+.7*grad/weight,0,1)
        stage('高斯颜色优化 %d / 3'%(epoch+1))
    # Standard binary splat and SH0 Gaussian PLY, same ENU/RTC as the mesh.
    dst=Path('out')
    packed=np.empty((len(p),32),'u1')
    packed[:,:12]=np.ascontiguousarray(p,'<f4').view('u1')
    packed[:,12:24]=np.ascontiguousarray(sizes,'<f4').view('u1')
    packed[:,24:27]=np.round(rgb*255);packed[:,27]=alpha*255
    packed[:,28:]=np.clip(np.rint(quat*128+128),0,255)
    packed.tofile(dst/'scene.splat')
    names='x y z nx ny nz f_dc_0 f_dc_1 f_dc_2 opacity scale_0 scale_1 scale_2 rot_0 rot_1 rot_2 rot_3'.split()
    g=np.empty(len(p),dtype=[(k,'<f4') for k in names])
    for k,a in zip(names,[*p.T,*normal.T,*((rgb-.5)/.28209479177).T,np.log(alpha/(1-alpha)),*np.log(sizes).T,*quat.T]):g[k]=a
    PlyData([PlyElement.describe(g,'vertex')],byte_order='<').write(str(dst/'gaussian.ply'))
    pts[ids].astype('<f4').tofile(dst/'cloud.bin')
    with open(dst/'cloud.bin','ab') as f:np.round(initial*255).astype('u1').tofile(f)
    return dict(count=len(p),view_count=min(12,len(views)),training_rmse=loss)
if __name__=='__main__':
    t=time.perf_counter();s=train(Path(sys.argv[1]),1);print(s,time.perf_counter()-t);Path('gauss.json').write_text(json.dumps(s))
