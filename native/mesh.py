"""Multi-resolution textured GLBs. Simplify geometry before assigning photo seams."""
from dense import *
import struct,fast_simplification as fs
def surface(level,threads):
    col.poisson_meshing('dense.ply','surface.ply',col.PoissonMeshingOptions(depth=[8,9,9,10,10][level],trim=6.,num_threads=threads))
def project(cam,p):
    _,o,R,K,d,_=cam
    q=(p-o)@R.T
    uv=q[:,:2]/np.maximum(q[:,2:],1.)
    r=(uv*uv).sum(1)
    uv*= (1+r*(d[0]+d[1]*r))[:,None]
    return (uv*K[0,0]+K[:2,2])/dimensions,q[:,2]
def choose(views,p):
    sample=p[::max(1,len(p)//4000)]
    scores=[]
    for cam in views:
        uv,z=project(cam,sample)
        score=(np.abs(uv-.5).max(1)<.46)*np.clip(1.45-np.abs(uv-.5).sum(1),.01,2)*max(.1,-cam[2][2,2])**2/np.maximum(z,1)
        scores.append(score)
    gain=np.zeros(len(sample));keep=[]
    scores=np.array(scores)
    for i in range(min(16,len(views))):
        idx=np.argmax(np.maximum(scores-gain,0).sum(1))
        gain=np.maximum(gain,scores[idx]);scores[idx]=-1
        keep.append(views[idx])
    return keep
def atlas(images,selected,width):
    h=round(width*dimensions[1]/dimensions[0])
    mosaic=np.zeros((h*4,width*4,3),np.uint8)
    for k,cam in enumerate(selected):
        x,y=k%4*width,k//4*h
        mosaic[y:y+h,x:x+width]=read(images/cam[0],width)
    return cv.imencode('.jpg',mosaic,[cv.IMWRITE_JPEG_QUALITY,92])[1].tobytes()
def glb(path,x,t,selected,jpg,locked=None):
    centres=x[t].mean(1);norm=np.cross(x[t[:,1]]-x[t[:,0]],x[t[:,2]]-x[t[:,0]])
    norm/=np.maximum(np.linalg.norm(norm,axis=1,keepdims=True),1e-10)
    best=np.full(len(t),-np.inf);ids=np.zeros(len(t),int)
    for i,cam in enumerate(selected):
        uv,z=project(cam,x);edge=np.abs(uv-.5).max(1)[t].max(1)
        delta=cam[1]-centres
        s=(norm*delta).sum(1)/np.linalg.norm(delta,axis=1)
        score=(s+.6)*180/np.maximum(z[t[:,0]],5)-edge*.35-np.maximum(edge-.495,0)*1000
        ok=score>best;ids[ok]=i;best[ok]=score[ok]
    if locked is not None:
        mask,view=locked
        ids[mask]=view
    # Split vertices only at UV seams.
    unique,indices=np.unique((ids[:,None]*len(x)+t).ravel(),return_inverse=True)
    pos=x[unique%len(x)].astype('<f4')
    uv=np.empty((len(pos),2),'<f4')
    for i,cam in enumerate(selected):
        m=unique//len(x)==i
        uv[m]=(np.clip(project(cam,pos[m])[0],.002,.998)+[i%4,i//4])/4
    idx=indices.astype('<u4')
    views=[];buf=bytearray()
    for data in [pos.tobytes(),uv.tobytes(),idx.tobytes(),jpg]:
        views.append(dict(buffer=0,byteLength=len(data),byteOffset=len(buf)))
        buf.extend(data);buf.extend(b'\0'*(-len(buf)%4))
    meta=dict(asset={'version':'2.0','generator':'PhotoModel Native'},scene=0,scenes=[dict(nodes=[0])],nodes=[dict(mesh=0)],
        extensionsUsed=['CESIUM_RTC'],extensions={'CESIUM_RTC':dict(center=rtc.tolist())},
        meshes=[dict(primitives=[dict(attributes=dict(POSITION=0,TEXCOORD_0=1),indices=2,material=0)])],
        materials=[dict(doubleSided=True,pbrMetallicRoughness=dict(baseColorTexture=dict(index=0),metallicFactor=0,roughnessFactor=1))],
        textures=[dict(source=0)],images=[dict(bufferView=3,mimeType='image/jpeg')],
        accessors=[dict(bufferView=0,componentType=5126,count=len(pos),type='VEC3',min=pos.min(0).tolist(),max=pos.max(0).tolist()),
            dict(bufferView=1,componentType=5126,count=len(uv),type='VEC2'),dict(bufferView=2,componentType=5125,count=len(idx),type='SCALAR')],
        bufferViews=views,buffers=[dict(byteLength=len(buf))])
    if local:
        meta['extras'] = dict(epsg=local['epsg'],measurementVerified=False,
            site=dict(name='本机航测模型',origin=[0,0,0],axes=np.eye(3).tolist(),
                      texture=2048,subject=False))
    js=json.dumps(meta,separators=(',',':')).encode();js+=b' '*(-len(js)%4)
    with open(path,'wb') as out:
        out.write(struct.pack('<4sIII4s',b'glTF',2,28+len(js)+len(buf),len(js),b'JSON'))
        out.write(js);out.write(struct.pack('<I4s',len(buf),b'BIN\0'));out.write(buf)
def levels(images,level):
    base=PlyData.read('surface.ply',known_list_len={'face':{'vertex_indices':3}})
    p=np.stack([base['vertex'][k] for k in ('x','y','z')],1)
    t=np.ascontiguousarray(base['face']['vertex_indices'],dtype=np.int32)
    t=t[region(p)[t].all(1)]
    if len(t)<1000:raise ValueError('No usable triangles')
    rec=col.Reconstruction('metric');sel=choose(cams(rec),p)
    jpg=atlas(images,sel,512 if local else [720,1024,1200,1504,1920][level])
    if local:
        path=Path('out/100.glb')
        glb(path,p,t,sel,jpg)
        return {100:dict(faces=len(t),bytes=path.stat().st_size)}
    thumbs={100:jpg,75:jpg}
    pic=cv.imdecode(np.frombuffer(jpg,np.uint8),1)
    for ratio in [50,25,10]:
        scale={50:.75,25:.5,10:.33}[ratio]
        thumbs[ratio]=cv.imencode('.jpg',cv.resize(pic,None,fx=scale,fy=scale,interpolation=cv.INTER_AREA),[cv.IMWRITE_JPEG_QUALITY,90])[1].tobytes()
    del pic
    stats={}
    for ratio in (100,75,50,25,10):
        stage('贴图与网格 · %d%%'%ratio)
        x,f=(p,t) if ratio==100 else fs.simplify(p,t,target_count=int(len(t)*ratio/100),agg=7)
        path=Path('out/%d.glb'%ratio)
        glb(path,x,f,sel,thumbs[ratio])
        stats[ratio]=dict(faces=len(f),bytes=path.stat().st_size)
    return stats
if __name__=='__main__':
    Path('out').mkdir(exist_ok=True)
    t=time.perf_counter();s=levels(Path(sys.argv[1]),1);print(s,time.perf_counter()-t);Path('levels.json').write_text(json.dumps(s))
