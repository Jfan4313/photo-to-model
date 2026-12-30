"""Conservative hole repair. Fit only local planes from measured cells, never use external models."""
from maps import *
def fit(r,c,z,missing,bounds,photos=None):
    # Coordinates local to the bounding box. 1.5–6 m collar, up to 2.75 m inside.
    x,y,w,h=bounds
    if x<24 or y<24 or x+w>=n-24 or y+h>=n-24:return None
    sl=np.s_[y-24:y+h+24,x-24:x+w+24]
    m=missing[sl];zz=z[sl]
    dist=ndi.distance_transform_edt(~m)
    depth=ndi.distance_transform_edt(m).max()*step
    if depth>2.75:return None
    collar=(dist<=24)&(dist>=6)
    ring=collar&(zz!=-9999)
    if ring.sum()<150 or ring.sum()<collar.sum()*.78:return None
    b,a=np.nonzero(ring);v=zz[ring].astype(float)
    A=np.stack([(a-24)*step,(b-24)*step,np.ones(len(a))],1)
    wt=np.ones(len(a))
    for _ in range(10):
        beta=np.linalg.lstsq(A*wt[:,None],v*wt,rcond=None)[0]
        error=np.abs(v-A@beta)
        wt=np.minimum(1,.23/np.maximum(.01,error))
    p50,p90=np.percentile(error,[50,90])
    # reject vertical steps, clutter and unobserved edges
    weak=p90>.55
    if p50>.19 or np.percentile(error,80)>.38 or np.linalg.norm(beta[:2])>.42:return None
    if np.mean(error>.55)>.21:return None
    # independent sectors must agree at the hole centre
    predictions=[]
    for g in [a<24+w/2,a>=24+w/2,b<24+h/2,b>=24+h/2]:
        if np.mean(error[g]<.50)<(.69 if weak else .76):return None
        g=g&(error<.50)
        if g.sum()<45:return None
        predictions.append(np.linalg.lstsq(A[g],v[g],rcond=None)[0]@[w*step/2,h*step/2,1])
    if np.ptp(predictions)>.35:return None
    pred=(c-x)*step*beta[0]+(r-y)*step*beta[1]+beta[2]
    normal=np.array([-beta[0],beta[1],1.])
    support=[]
    if weak:
        if photos is None or np.ptp(predictions)>.23 or p50>.16:return None
        # Surface support on the opposite sides can be contaminated by stereo outliers.
        # For this secondary candidate require three directly observed bright, continuous sheets.
        support=photos(r,c,pred)
        if len(support)<3:return None
    return pred,normal/np.linalg.norm(normal),dict(photo_support=support,area=len(r)*step**2,ring_median=float(p50),ring_p90=float(p90),max_depth=depth,spread=float(np.ptp(predictions)))
def photo_evidence(images):
    vs=cams(col.Reconstruction('metric'))
    @lru_cache(61)
    def photo(f):
        return cv.cvtColor(read(images/f,1320),cv.COLOR_BGR2GRAY)
    def evidence(r,c,pred):
        samples=np.c_[x0+(c+.5)*step,y0-(r+.5)*step,pred]
        candidates=[]
        for cam in vs:
            uv,_=project(cam,samples)
            if np.abs(uv-.5).max()>.435:continue
            candidates.append((float(np.linalg.norm(uv.mean(0)-.5)-.25*cam[2][2,2]),cam[0],uv))
        ok=[]
        for _,file,uv in sorted(candidates)[:5]:
            pic=photo(file);x,y=(uv*pic.shape[::-1]).astype(int).T
            v=pic[y,x];lo,avg,hi=np.percentile(v,[2,50,98])
            if avg>=150 and hi-lo<62 and np.mean(v<avg-42)<.013:ok.append(file.split('_')[2])
        return ok
    return evidence
def repair(z,photos):
    count,labels,stats,centers=cv.connectedComponentsWithStats((z==-9999).astype('u1'),8)
    patched=z.copy();added=[];accepted=[];check=[]
    for i in range(1,count):
        x,y,w,h,size=stats[i]
        if size<4 or size>520 or max(w,h)>48:continue
        r,c=np.nonzero(labels==i)
        data=fit(r,c,z,labels==i,(x,y,w,h),photos)
        if not data:continue
        pred,normal,m=data;patched[r,c]=pred
        added.append((np.c_[x0+(c+.5)*step,y0-(r+.5)*step,pred],np.tile(normal,(len(r),1))))
        m.update(pixel=centers[i].tolist())
        accepted.append(m)
    # Simulate 4x4 m holes at regular, observed locations. No withheld pixel enters the fit.
    for y in range(40,n-40,40):
        for x in range(40,n-40,40):
            if np.any(z[y:y+16,x:x+16]==-9999):continue
            mask=np.zeros_like(z,bool);mask[y:y+16,x:x+16]=True
            r,c=np.nonzero(mask)
            data=fit(r,c,z,mask,(x,y,16,16),photos)
            if data:check.extend(abs(data[0]-z[r,c]))
    return patched,added,dict(accepted=accepted,count=len(accepted),area=sum(q['area'] for q in accepted),tests=len(check)//256,holdout=np.percentile(check,[50,95]).tolist() if check else None)
def products(images,level,threads):
    stage('局部补面与遮盖验证')
    z=np.fromfile(out/'dsm.bin','<f4').reshape(n,n)
    patched,added,info=repair(z,photo_evidence(images))
    print('repair',info,flush=True)
    markup=cv.imread(str(out/'dom.jpg'))
    missing=(z==-9999)&(patched!=-9999)
    mask=cv.resize(missing.astype('u1'),(markup.shape[1],markup.shape[0]),interpolation=cv.INTER_NEAREST)>0
    markup[mask]=[28,157,255]
    cv.imwrite(str(out/'repair.jpg'),markup,[cv.IMWRITE_JPEG_QUALITY,93])
    geo('filled',patched,step)
    geo('mask',missing.astype('f4'),step)
    if not added:return info
    orig=PlyData.read('dense.ply')['vertex'];p,c=clouds('dense.ply')
    nn=np.stack([orig[k] for k in ['nx','ny','nz']],1)
    pos,norm=[np.concatenate(t) for t in zip(*added)]
    rgb=c[cKDTree(p).query(pos)[1]]
    savecloud('support.ply',np.vstack((p,pos)),np.vstack((c,rgb)),np.vstack((nn,norm)))
    col.poisson_meshing('support.ply','repaired.ply',col.PoissonMeshingOptions(depth=[8,9,9,10,10][level],trim=6.,num_threads=threads))
    data=PlyData.read('repaired.ply',known_list_len={'face':{'vertex_indices':3}})
    x=np.stack([data['vertex'][k] for k in ('x','y','z')],1)
    t=np.ascontiguousarray(data['face']['vertex_indices'],dtype=np.int32)
    t=t[region(x)[t].all(1)]
    views=choose(cams(col.Reconstruction('metric')),x)
    glb(out/'filled.glb',x,t,views,atlas(images,views,[720,1024,1200,1504,1920][level]))
    info['faces']=len(t)
    return info
if __name__=='__main__':
    t=time.perf_counter();s=products(Path(sys.argv[1]),1,4);print(time.perf_counter()-t);Path('repair.json').write_text(json.dumps(s))
