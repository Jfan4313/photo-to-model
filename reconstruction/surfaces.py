"""Ground mosaic, roof reconstruction and phototextured cladding."""
from survey import *
def site_texture(a):
 w,h=a.w,a.h;d=a.m
 j,i=np.indices(a.raw.shape,dtype='f4');x=i/d+a.x0;y=j/d+a.y0;z=a.levels
 p=np.stack([x,y,z],2)
 sel=np.zeros(x.shape,'i');score=np.full(x.shape,-1e6)
 keys=list(range(len(a.views)))
 if len(keys)>36:
  # Spatially thin the frame set while retaining coverage across flight strips.
  q=np.array([r[2,2] for r in a.R]);dist=np.ones(len(q))*1e6;take=[]
  for _ in range(36):
   k=int(np.argmax(dist-55*q));take.append(k)
   dist=np.minimum(dist,np.linalg.norm(a.cam[:,:2]-a.cam[k,:2],axis=1));dist[k]=-1e6
  keys=take
 for k in keys:
  ox,oy,oz=a.cam[k];e=np.abs(a.project(k,p)-.5).max(-1)
  value=-np.hypot(x-ox,y-oy)-np.maximum(0,e-.43)*550-4000*(e>.495)-(1+a.R[k][2,2])*45
  for f in [.02,.04,.07,.11,.16,.22,.3]:
   s=cv.remap(a.obstacle,(i+f*(ox-x)*d).astype('f4'),(j+f*(oy-y)*d).astype('f4'),cv.INTER_NEAREST)
   value-=(s>z+f*(oz-z)+.26)*90
  valid=value>score;sel[valid]=k;score[valid]=value[valid]
 rate=max(1,min(a.texture//400,int(a.texture/max(w*d,h*d))))
 target=(w*d*rate,h*d*rate)
 frame=np.full((target[1],target[0],3),[82,83,80],'u1')
 for k in np.unique(sel):
  rows,cols=np.where(sel==k);mask=cv.resize((sel==k).astype('u1'),target,interpolation=cv.INTER_NEAREST)
  tex=a.photo(k,1);lo,hi=int(min(cols))*rate,(int(max(cols))+1)*rate
  for start in range(int(min(rows))*rate,(int(max(rows))+1)*rate,100):
   r,c=np.where(mask[start:start+100,lo:hi]);r+=start;c+=lo
   if not len(r):continue
   vx=(c+.5)/(rate*d)+a.x0;vy=(r+.5)/(rate*d)+a.y0
   uv=a.project(k,np.stack([vx,vy,a.ground(vx,vy)],1))
   vis=(abs(uv-.5)<.5).all(1)
   frame[r[vis],c[vis]]=tex[(uv[vis,1]*tex.shape[0]).astype(int),(uv[vis,0]*tex.shape[1]).astype(int)]
 # Gentle contact darkening, restricted to the outside of building footprints.
 if a.mask.any():
  oc=ndi.distance_transform_edt(1-a.mask)/a.m
  shade=1-.24*np.exp(-oc/1.25)
  for r in range(0,len(frame),256):
   tile=frame[r:r+256];u=(np.arange(len(tile))+r)//rate
   tile[:]=(tile*shade.astype('f4')[u][:,np.arange(target[0])//rate,None]).astype('u1')
 if not cv.imwrite(str(a.out/'terrain.jpg'),frame,[1,95 if a.texture>4096 else 94]):raise IOError('Terrain texture write failed')
 return dict(valid=round(float((score>-3000).mean()),4),images=[a.views[k].name for k in np.unique(sel)],size=target)
def sample_occlusion(a,q):
 ij=np.rint((q[...,:2]-a.start)*a.m).astype(int)
 x,y=ij[...,0],ij[...,1]
 return a.obstacle[y.clip(0,a.obstacle.shape[0]-1),x.clip(0,a.obstacle.shape[1]-1)]*(x>=0)*(y>=0)*(x<a.obstacle.shape[1])*(y<a.obstacle.shape[0])
def rank(a,p,n):
 mid=p.mean(0);test=np.vstack([p,mid]);opts=[]
 for k,o in enumerate(a.cam):
  vec=o-mid;dist=np.linalg.norm(vec);angle=vec@n/dist
  if angle<.10:continue
  uv=a.project(k,test)
  edge=abs(uv-.5).max()
  if edge>.499:continue
  path=test+np.array([.03,.06,.1,.16,.22,.30])[:,None,None]*(o-test)
  hidden=(sample_occlusion(a,path)>path[...,2]+.28).any(0).mean()
  opts.append((angle*1.35-dist*.003-max(0,edge-.45)*4-hidden*1.4,k,hidden))
 return max(opts,default=(-1,None,1))
def split(p,axis,limit):
 sides=[[],[]]
 for u,v in zip(p,np.roll(p,-1,0)):
  i=u@axis-limit;j=v@axis-limit
  if i<=1e-6:sides[0].append(u)
  if i>=-1e-6:sides[1].append(u)
  if i*j<0 and min(abs(i),abs(j))>1e-6:
   for s in sides:s.append(u+(v-u)*i/(i-j))
 return [np.array(s) for s in sides if len(s)>2]
def polygons(a):
 for b in a.blocks:
  p=np.array(b['xy']);z=b['z'];base=b['base'];fit=b['fit']
  c=p.mean(0);sides=[p];perimeter=p
  def ht(q):return np.full(len(q),z)
  if fit:
   c,u,v,_=rectfit(np.asarray(fit.get('frame',p)),[])
   co=fit['coeff']
   if fit['type']=='gable':
    axis=(u,v)[fit['axis']];limit=c@axis+fit['pivot']
    sides=split(p,axis,limit)
    pts=[]
    for l,r in zip(p,np.roll(p,-1,0)):
     i=l@axis-limit;j=r@axis-limit;pts.append(l)
     if i*j<0 and min(abs(i),abs(j))>1e-6:pts.append(l+(r-l)*i/(i-j))
    perimeter=np.array(pts)
   def ht(q):
    h=co[0]+(q-c)@u*co[1]+(q-c)@v*co[2]
    if len(co)==4:h+=co[3]*abs(q@axis-limit)
    return np.maximum(base+.35,h)
  for j,s in enumerate(sides):
   roof=np.c_[s,ht(s)]
   norm=np.r_[-np.linalg.lstsq(s-s.mean(0),roof[:,2]-roof[:,2].mean(),rcond=None)[0],1.]
   yield b['id']+'.roof'+str(j),roof,norm/np.linalg.norm(norm)
  winding=np.sign(cv.contourArea(p.astype('f4'),oriented=True))
  for i,(l,r) in enumerate(zip(perimeter,np.roll(perimeter,-1,0))):
   # A tile edge is not evidence of an exterior wall.
   if b['method'].startswith('height') and any(np.max(abs(np.array([l,r])[:,d]-h))<1.1 for d,h in [(0,a.x0),(0,a.x1),(1,a.y0),(1,a.y1)]):continue
   h0,h1=ht(np.array([l,r]))
   d=r-l;normal=winding*np.array([d[1],-d[0],0])/np.linalg.norm(d)
   yield b['id']+'.wall'+str(i),np.array([[*l,base],[*r,base],[*r,h1],[*l,h0]]),normal
def atlas(a):
 tiles=[]
 for name,p,n in polygons(a):
  _,key,hid=rank(a,p,n)
  mid=p.mean(0);u=p[1]-p[0];u/=np.linalg.norm(u)
  v=np.cross(n,u);v/=np.linalg.norm(v)
  mn=np.stack([u,v]);ab=(p-mid)@mn.T
  low=ab.min(0);extent=np.ptp(ab,axis=0)
  if min(extent)<.02:continue
  tiles.append(dict(name=name,src=key,p=p,mid=mid,mn=mn,low=low,size=extent,uv=(ab-low)/extent,hidden=hid))
 res=a.texture/256.
 while tiles:
  x=y=row=0
  for t in sorted(tiles,key=lambda d:-d['size'][1]):
   w,h=np.maximum(6,np.ceil(t['size']*res)).astype(int)
   if x+w+8>a.texture:x=0;y+=row;row=0
   t.update(x=x+4,y=y+4,w=w,h=h)
   x+=w+8;row=max(row,h+8)
  if y+row<=a.texture and max(t['w'] for t in tiles)<=a.texture-8:break
  res*=.8
  if res<.75:raise ValueError('Split this large scene into smaller tiles')
 tex=np.full((a.texture,a.texture,3),110,'u1')
 for t in sorted(tiles,key=lambda d:d['src'] or 0):
  k=t['src'];w,h=t['w'],t['h'];x=t['x'];y=t['y']
  u,v=np.meshgrid((np.arange(w)+.5)/w,(np.arange(h)+.5)/h)
  plane=np.stack([u,v],-1)*t['size']+t['low']
  plane=plane.clip(t['low']+.08,t['low']+t['size']-.08)
  p=t['mid']+plane@t['mn']
  if k is not None:
   pic=a.sample(k,p,1 if a.texture>4096 else 2).astype('f4')
   if '.wall' in t['name']:
    test=p[::4,::4]
    blocked=np.zeros(test.shape[:2],bool)
    for f in [.04,.08,.13,.2,.27]:
     s=test+(a.cam[k]-test)*f
     blocked|=sample_occlusion(a,s)>s[...,2]+.4
    color=np.clip(pic[::4,::4][~blocked].mean(0) if not blocked.all() else [120,130,135],73,167)
    mask=cv.resize(blocked.astype('f4'),(w,h))[:,:,None]
    pic=(pic*(1-mask*.97)+color*mask*.97)*(.83+.17*v[...,None])
  else:pic=np.full((h,w,3),[118,124,129],float)
  tex[y-4:y+h+4,x-4:x+w+4]=cv.copyMakeBorder(pic.clip(0,255).astype('u1'),4,4,4,4,cv.BORDER_REPLICATE)
  t['uv']=(t['uv']*[w-1,h-1]+[x+.5,y+.5])/a.texture
 if not cv.imwrite(str(a.out/'facades.jpg'),tex,[1,95]):raise IOError('Facade texture write failed')
 return [dict(id=t['name'],src=a.views[t['src']].name if t['src'] is not None else None,occlusion=round(float(t['hidden']),2),xyz=t['p'].tolist(),uv=t['uv'].tolist()) for t in tiles]
def process(a):
 (a.out/'buildings.json').write_text(json.dumps(a.blocks,indent=1))
 data=atlas(a)
 (a.out/'panels.json').write_text(json.dumps(data,separators=(',',':')))
 print('Roof and wall surfaces',len(data),flush=True)
 (a.out/'ground.json').write_text(json.dumps(site_texture(a),indent=1))
if __name__=='__main__':
 import sys
 path=Path(sys.argv[1]).resolve();dest=Path(sys.argv[2]).resolve();dest.mkdir(exist_ok=True)
 process(Survey(path,dest))
