"""Multi-view roof fit in a fresh OpenSfM topocentric frame. 660 px annotation grid."""
import json,sys,time
from pathlib import Path
import numpy as np

class Camera:
    def __init__(self,meta,key):
        s=meta['shots'][key]
        c=meta['cameras'][s['camera']]
        assert c['projection_type']=='brown' and c['width']==5280 and c['height']==3956
        x,y,z=s['rotation']
        a=np.linalg.norm([x,y,z])
        K=np.array([[0,-z,y],[z,0,-x],[-y,x,0]])/a
        self.R=np.eye(3)+np.sin(a)*K+(1-np.cos(a))*K@K
        self.o=-self.R.T@np.array(s['translation'])
        scale=np.array([660,495*5280/3956])
        self.center=[330,247.5]+scale*[c['c_x'],c['c_y']]
        self.f=scale*[c['focal_x'],c['focal_y']]
        self.co=[c[k] for k in ('k1','k2','k3','p1','p2')]
    def distort(self,p):
        k,l,m,u,v=self.co
        x,y=p.T
        r=x*x+y*y
        f=1+r*(k+r*(l+r*m))
        return np.array([f*x+2*u*x*y+v*(r+2*x*x),f*y+2*v*x*y+u*(r+2*y*y)]).T
    def ray(self,p):
        q=(p-self.center)/self.f
        v=q.copy()
        for _ in range(12):v+=q-self.distort(v)
        d=np.r_[v,1]@self.R
        return d/np.linalg.norm(d)
    def project(self,X):
        q=(X-self.o)@self.R.T
        if np.any(q[:,2]<=0):raise ValueError('point behind camera')
        return self.center+self.f*self.distort(q[:,:2]/q[:,2:])

def intersect(obs):
    # Huber reweighting in the plane perpendicular to each observed ray.
    if len(obs)<2: raise ValueError('missing views')
    P=np.stack([np.eye(3)-np.outer(v,v) for o,v in obs])
    b=np.stack([p@o for p,(o,v) in zip(P,obs)])
    w=np.ones(len(obs))
    for _ in range(8):
        A=np.einsum('i,ijk->jk',w,P)
        if np.linalg.cond(A)>500: raise ValueError('insufficient parallax')
        x=np.linalg.solve(A,w@b)
        w=.28/np.maximum(.28,np.linalg.norm(P@x-b,axis=1))
    return x

def refine(X,fit,cams):
    # Recover a longitudinal frame from the ridge. Independent slope on each side.
    # Indices A B C D E F G H I J K L M N. Only observed corners are constrained.
    groups=[(0,2,5),(1,3,4),(6,7),(8,9),(10,11),(12,13)]
    sides=[(5,6,9,10),(7,8),(11,4),(2,12),(13,3)]
    def res(X):
        uv=X[:,:2]-X[0,:2]
        d=uv[1]/np.linalg.norm(uv[1])
        x=uv@d;y=uv@np.array([-d[1],d[0]])
        z=X[:,2]
        err=[]
        for k,pts in fit.items():
            pred=cams[k].project(X)
            err.extend((pred[i]-pt)/1.15 for i,pt in enumerate(pts[:14]) if pt)
        out=list(np.array(err).ravel())
        for axis,gs in ((x,groups),(y,sides)):
            for g in gs:
                out.extend((axis[list(g[1:])]-axis[g[0]])/.085)
        for idx in [[0,1,2,3,12,13],[0,1,4,5,6,7,8,9,10,11]]:
            U=np.c_[x[idx],y[idx],np.ones(len(idx))]
            out.extend((U@np.linalg.lstsq(U,z[idx],rcond=None)[0]-z[idx])/.055)
        return np.array(out)
    X=X.copy()
    for _ in range(9):
        r=res(X)
        J=np.stack([(res(X+h.reshape(X.shape))-r)*10000 for h in np.eye(X.size)*.0001],axis=1)
        w=np.sqrt(1.6/np.maximum(1.6,np.abs(r)))
        step=np.linalg.lstsq(J*w[:,None],-r*w,rcond=None)[0]
        X+=step.reshape(X.shape)
        if np.linalg.norm(step)<1e-5:break
    return X

def build(root,debug=False):
    t=time.monotonic()
    meta=json.loads((root/'cameras.json').read_text())
    marks=json.loads((root/'marks.json').read_text())
    keys=[*marks['fit'],*marks['check']]
    assert len(set(keys))==len(keys)
    cams={k:Camera(meta,k) for k in keys}
    X=np.array([intersect([(cams[k].o,cams[k].ray(p[i])) for k,p in marks['fit'].items() if len(p)>i and p[i]]) for i in range(14)])
    Y=refine(X,marks['fit'],cams)
    data={'labels':marks['order'][:14],'views':{},'current':meta['current'],'prior':meta['prior'],'shots':len(meta['shots']),'models':[]}
    for idx,Z in enumerate([X,Y]):
        errors=[]
        if debug:print(np.round(Z-Z[0],2))
        for k in keys:
            pts=marks['fit'].get(k) or marks['check'][k]
            pred=cams[k].project(Z)
            er=[round(float(np.linalg.norm(pred[i]-pt)),3) if pt else None for i,pt in enumerate(pts[:14])]
            if debug:print(k,' '.join(' - ' if e is None else '%3.1f'%e for e in er))
            if k in marks['check']:errors.extend(e for e in er if e is not None)
            v=data['views'].setdefault(k,{'check':k in marks['check'],'manual':pts[:14],'projected':[]})
            v['projected'].append(pred.round(3).tolist())
        data['models'].append({'xyz':Z.round(5).tolist(),'median':round(float(np.median(errors)),3),'p95':round(float(np.percentile(errors,95)),3),'n':len(errors)})
    assert np.isfinite(Y).all()
    data['seconds']=round(time.monotonic()-t,4)
    return data

if __name__=='__main__':
    root=Path(sys.argv[1])
    d=build(root,True)
    print([(z['median'],z['p95']) for z in d['models']],d['seconds'])
    (root/'checks/fit.json').write_text(json.dumps(d,allow_nan=False))

# Correspondence indices are fixed for this roof. Triangles retain the two projections and the recess.
FACES=[[(0,1,10),(1,4,10),(4,11,10),(0,10,9),(0,9,6),(0,6,5),(6,7,8),(6,8,9)],
       [(0,2,12),(0,12,13),(0,13,1),(1,13,3)]]
def export_glb(root,d,version=1):
    from io import BytesIO
    import struct
    from PIL import Image
    def u(*a):return struct.pack('<'+'I'*len(a),*a)
    X=np.array(d['models'][version]['xyz'])
    c=Camera(json.loads((root/'cameras.json').read_text()),'09')
    im=Image.open(root/'texture.jpg')
    with BytesIO() as s:
        im.crop((144,132,1504,1936)).save(s,'JPEG',quality=94)
        jpg=s.getvalue()
    O=X.mean(axis=0)
    # glTF +Y up. Roof is exported in a local frame. Retain the topocentric offset.
    gl={'asset':{'version':'2.0','generator':'PhotoModel'},'scene':0,'scenes':[{'nodes':[0,1]}],
        'nodes':[],'meshes':[],'materials':[{'pbrMetallicRoughness':{'baseColorTexture':{'index':0},'metallicFactor':0,'roughnessFactor':1},'doubleSided':True}],
        'images':[{'bufferView':0,'mimeType':'image/jpeg'}],'textures':[{'source':0}],
        'bufferViews':[],'accessors':[],'extras':{'offsetENU':O.tolist(),'measurementVerified':False}}
    buf=bytearray()
    def add(b):
        gl['bufferViews'].append({'buffer':0,'byteOffset':len(buf),'byteLength':len(b)})
        buf.extend(b);buf.extend(bytes(-len(buf)%4))
        return len(gl['bufferViews'])-1
    add(jpg)
    for i,faces in enumerate(FACES):
        arr=X[np.array(faces)]
        neg=np.cross(arr[:,1]-arr[:,0],arr[:,2]-arr[:,0])[:,2]<0
        arr[neg]=arr[neg,::-1]
        for _ in range(4):
            a,b,c1=arr.transpose(1,0,2)
            ab,bc,ac=(a+b)/2,(b+c1)/2,(a+c1)/2
            arr=np.vstack([np.stack(tri,1) for tri in ((a,ab,ac),(ab,b,bc),(ac,bc,c1),(ab,bc,ac))])
        v=arr.reshape(-1,3)
        uv=(c.project(v)*[4,1978/495]-[144,132])/[1360,1804]
        assert uv.min()>=0 and uv.max()<=1
        pos=(v-O)[:,[0,2,1]]*[1,1,-1]
        n=np.cross(pos[1::3]-pos[::3],pos[2::3]-pos[::3])
        if np.any(n[:,1]<=0): raise ValueError('folded triangles')
        n=np.repeat(n/np.linalg.norm(n,axis=1)[:,None],3,axis=0)
        attrs={}
        for key,L in [('POSITION',pos),('NORMAL',n),('TEXCOORD_0',uv)]:
            L=L.astype('<f4')
            attrs[key]=len(gl['accessors'])
            gl['accessors'].append(dict(bufferView=add(L.tobytes()),componentType=5126,type='VEC'+str(L.shape[1]),count=len(L),min=L.min(0).tolist(),max=L.max(0).tolist()))
        gl['nodes'].append(dict(mesh=i,name=['DEMO-back','DEMO-front'][i]))
        gl['meshes'].append({'primitives':[{'attributes':attrs,'material':0}]})
    gl['buffers']=[{'byteLength':len(buf)}]
    j=json.dumps(gl,allow_nan=False).encode()
    j+=b' '*(-len(j)%4)
    return b'glTF'+u(2,28+len(j)+len(buf))+u(len(j))+b'JSON'+j+u(len(buf))+b'BIN\0'+buf
