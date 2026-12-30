"""DEMO north-up georeferenced products. Ground is an estimate, not terrain control."""
from mesh import *
from scipy import ndimage as ndi
from scipy.interpolate import LinearNDInterpolator
import contourpy,tifffile
out=Path('out')
step=.25
x0,y0=-125.,106.
n=816
def geo(name,img,res):
    keys=(1,1,0,3,1024,0,1,1,1025,0,1,1,3072,0,1,32649)
    tags=[(33550,'d',3,(res,res,0),False),(33922,'d',6,(0.,0.,0.,rtc[0]+x0,rtc[1]+y0,0.),False),(34735,'H',len(keys),keys,False)]
    if img.ndim==2:tags.append((42113,'s',0,'-9999',False))
    tifffile.imwrite(out/(name+'.tif'),img,metadata=None,compression='deflate',extratags=tags)
def surface_grids(p):
    j=((p[:,0]-x0)/step).astype(int);i=((y0-p[:,1])/step).astype(int)
    z=np.full((n,n),-9999,np.float32)
    np.maximum.at(z,(i,j),p[:,2])
    dist,ix=ndi.distance_transform_edt(z==-9999,return_indices=True)
    # Limit interpolation to 1 m. Keep large no-data zones explicit.
    filled=ndi.median_filter(z[tuple(ix)],size=5)
    dsm=filled.copy();dsm[dist>4]=-9999
    # Low envelopes at several scales reject structures. Estimate terrain only
    # near supported seeds and inside the flight's measured footprint.
    low=ndi.minimum_filter(filled,19)
    ground=ndi.grey_opening(low,size=(213,213))
    candidate=(filled-ground<1.8)&(filled-low<.65)&(dist<=1)&(filled>np.percentile(p[:,2],2)-1)
    seeds=[]
    for y in range(0,n,20):
        for x in range(0,n,20):
            pts=np.nonzero(candidate[y:y+20,x:x+20])
            if len(pts[0])<12:continue
            r,c=pts[0]+y,pts[1]+x
            seeds.append([c.mean(),r.mean(),np.median(filled[r,c])])
    if len(seeds)<4:raise ValueError('地面参考不足')
    seeds=np.asarray(seeds);Y,X=np.mgrid[:n,:n]
    dtm=LinearNDInterpolator(seeds[:,:2],seeds[:,2])(X,Y).astype('f4')
    near=cKDTree(seeds[:,:2]).query(np.c_[X.ravel(),Y.ravel()])[0].reshape(X.shape)
    dtm[(near>180)|~np.isfinite(dtm)|(dist>8)]=-9999
    return dsm,dtm,len(seeds)
def contours(dtm):
    # GeoJSON in WGS84 via local second-order inverse projected coordinates.
    poly=np.array(json.loads((home/'wgs.json').read_text()))
    def basis(x,y):return np.column_stack((x*0+1,x,y,x*x,x*y,y*y))
    coeff=np.linalg.lstsq(basis(poly[:,0]-rtc[0],poly[:,1]-rtc[1]),poly[:,2:],rcond=None)[0]
    assert np.max(abs(basis(poly[:,0]-rtc[0],poly[:,1]-rtc[1])@coeff-poly[:,2:]))<1e-7
    cg=contourpy.contour_generator(z=np.ma.masked_equal(dtm,-9999))
    features=[];lines=[]
    valid=dtm[dtm!=-9999]
    if len(valid):
        for z in np.arange(np.ceil(valid.min()*2)/2,valid.max(),.5):
            for pts in cg.lines(z):
                if len(pts)<12:continue
                q=cv.approxPolyDP(pts.astype('f4'),.65,False).reshape(-1,2)
                if len(q)<2:continue
                lines.append([z,q.round(2).tolist()])
                coords=basis(x0+(q[:,0]+.5)*step,y0-(q[:,1]+.5)*step)@coeff
                features.append(dict(type='Feature',properties=dict(elevation_m=z),geometry=dict(type='LineString',coordinates=coords.round(9).tolist())))
    (out/'contours.geojson').write_text(json.dumps(dict(type='FeatureCollection',features=features)))
    (out/'lines.json').write_text(json.dumps(lines))
    return len(lines)
def ortho(views,images,dsm,level):
    # Orthorectify at DSM height using the best available near-nadir frame.
    fac=2 if level<3 else 3
    dim=n*fac
    pic=np.zeros((dim,dim,3),np.uint8)
    sel=sorted(views,key=lambda c:c[2][2,2])[:min(16,len(views))]
    width=[1320,2112,2640,3168,3960][level]
    labels=np.full((n,n),-1,np.int16)
    r,c=np.nonzero(dsm!=-9999)
    p=np.stack([x0+(c+.5)*step,y0-(r+.5)*step,dsm[r,c]],1)
    best=np.full(len(p),-1.)
    for i,cam in enumerate(sel):
        uv,z=project(cam,p)
        s=np.where(np.abs(uv-.5).max(1)<.496,(-cam[2][2,2])**3*(1.3-np.linalg.norm(uv-.5,axis=1)), -1.)
        ok=s>best;labels[r[ok],c[ok]]=i;best[ok]=s[ok]
    for i,cam in enumerate(sel):
        rows,cols=np.nonzero(labels==i)
        if not len(rows):continue
        a=read(images/cam[0],width)
        for k in range(0,len(rows),40000):
            y,x=rows[k:k+40000],cols[k:k+40000]
            iy=(y[:,None]*fac+np.repeat(np.arange(fac),fac)).ravel()
            ix=(x[:,None]*fac+np.tile(np.arange(fac),fac)).ravel()
            pts=np.stack([x0+(ix+.5)*step/fac,y0-(iy+.5)*step/fac,dsm[iy//fac,ix//fac]],1)
            uv,_=project(cam,pts)
            u,v=(np.clip(uv,0,.99999)*[a.shape[1],a.shape[0]]).astype(int).T
            pic[iy,ix]=a[v,u]
    geo('dom',pic[:,:,::-1].copy(),step/fac)
    cv.imwrite(str(out/'dom.jpg'),pic,[cv.IMWRITE_JPEG_QUALITY,94])
    return step/fac
def maps(images,level):
    stage('数字表面、地形与等高线')
    p,_=clouds('dense.ply');dsm,dtm,seeds=surface_grids(p)
    result=dict(grid=n,step=step,left=rtc[0]+x0,top=rtc[1]+y0,ground_seeds=seeds)
    for label,z in [('dsm',dsm),('dtm',dtm)]:
        geo(label,z,step)
        ok=z!=-9999
        z.astype('<f4').tofile(out/(label+'.bin'))
        if not ok.any():raise ValueError('无有效高程')
        lo,hi=np.percentile(z[ok],[2,98]);result[label]=[float(lo),float(hi),round(float(ok.mean()),4)]
        cm=cv.applyColorMap(np.clip((z-lo)*255/max(hi-lo,.01),0,255).astype('u1'),cv.COLORMAP_TURBO)
        cm[~ok]=[32,25,17]
        cv.imwrite(str(out/(label+'.png')),cm)
    result['isolines']=contours(dtm)
    stage('正射校正')
    result['dom_step']=ortho(cams(col.Reconstruction('metric')),images,dsm,level)
    return result
if __name__=='__main__':
    start=time.perf_counter();s=maps(Path(sys.argv[1]),1);print(s,time.perf_counter()-start);Path('map.json').write_text(json.dumps(s))
