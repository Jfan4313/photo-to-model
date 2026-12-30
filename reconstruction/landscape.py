"""Terrain-following streetscape and crown geometry. Positions come from the survey or explicit control layers."""
from survey import *
from bundle import Scene
def trunk(s,p,q,r,t,color,layer='Trees',sides=7):
 p=np.array(p);q=np.array(q)
 d=q-p;d/=np.linalg.norm(d)
 a=np.cross(d,[1,0,0] if abs(d[0])<.86 else [0,1,0]);a/=np.linalg.norm(a)
 b=np.cross(d,a)
 theta=np.linspace(0,2*np.pi,sides+1)[:,None]
 circle=a*np.cos(theta)+b*np.sin(theta)
 s.surface(layer,np.stack([p+r*circle,q+t*circle]),color)
def crowns(a):
 p=a.pts;c=a.rgb.astype(float)
 x,y,z=p.T
 h=z-a.levels[np.floor((y-a.y0)*a.m).astype(int),np.floor((x-a.x0)*a.m).astype(int)]
 ok=(h>1.65)&(h<18)&(c[:,1]>c[:,0]*1.035)&(c[:,1]>c[:,2]*1.095)&(c[:,1]>37)
 uv=((p[ok,:2]-a.start)*a.m).astype(int)
 m=np.zeros_like(a.surface);np.maximum.at(m,(uv[:,1],uv[:,0]),h[ok])
 m[a.mask>0]=0
 num=ndi.uniform_filter((m>0).astype('f4'),7)
 peaks=ndi.gaussian_filter(m,1.35)
 trees=[]
 for r,k in zip(*np.where((ndi.maximum_filter(peaks,9)==peaks)&(num>.11)&(peaks>.39))):
  x,y=a.start+(np.array([k,r])+.5)/a.m
  h0=m[max(0,r-4):r+5,max(k-4,0):k+5]
  if not np.any(h0>0):continue
  high=np.percentile(h0[h0>0],80);rad=float(np.clip(high*.31,.65,3.45))
  if any(np.hypot(x-u,y-v)<.82*max(rad,t) for u,v,_,t in trees):continue
  trees.append([float(x),float(y),round(float(high),2),round(rad,2)])
 return trees
def plant(s,trees,rng):
 a=s.a
 for j,(x,y,h,r) in enumerate(trees):
  z=float(a.ground(x,y));trunk(s,[x,y,z-.12],[x,y,z+h*.77],r*.08,r*.039,[46,62,77])
  # Intersecting ragged crown lobes. Vary the colour by exposure and position, with a dark underside.
  green=1 if h<5.5 else .83
  for i in range(7):
   theta=2*np.pi*i/6+rng.uniform(-.35,.35)
   rad=r*(.0 if i==6 else rng.uniform(.38,.69))
   off=np.array([x+rad*np.cos(theta),y+rad*np.sin(theta),z+h*(.84 if i==6 else rng.uniform(.58,.78))])
   if i<6 and h>4:trunk(s,[x,y,z+h*.4],off,r*.035,.028,[47,67,75],sides=4)
   b=r*(.78 if i==6 else rng.uniform(.44,.70))
   ang,phi=np.meshgrid(np.linspace(0,2*np.pi,10),np.linspace(-1.57,1.57,7))
   noise=rng.uniform(.79,1.21,ang.shape)
   noise[:,-1]=noise[:,0]
   shape=off+np.stack([b*np.cos(ang)*np.cos(phi),b*np.sin(ang)*np.cos(phi),np.minimum(h*.21,b*1.23)*np.sin(phi)],-1)*noise[...,None]
   for l in range(6):
    power=green*(.58+.49*l/5+rng.uniform(-.1,.1))
    col=(np.rint(np.array([41,105,81])*power/6)*6).astype(int)
    s.surface('Trees',shape[l:l+2],col)
def verge(s,pts,width,offset,layer,color=None):
 a=s.a;pts=np.asarray(pts,float)
 for p,q in zip(pts,pts[1:]):
  dx,dy=q-p;n=np.hypot(dx,dy);perp=np.array([-dy,dx])/n
  xy=np.linspace(p,q,int(n*2)+2)[:,None]+np.array([-width*.5,width*.5])[None,:,None]*perp
  zz=a.ground(xy[...,0],xy[...,1])
  top=np.concatenate([xy,(zz+offset)[...,None]],axis=-1)
  if color is None:s.surface(layer,top,(xy-a.start)/[a.w,a.h],'terrain')
  else:s.surface(layer,top,color)
  for e in [top[:,0],top[:,1],top[0],top[-1]]:
   s.surface(layer,np.stack([e,e-[0,0,offset+.09]]),[117,123,125])
def car(s,x,y,bearing,length=4.55,width=1.86,high=1.51):
 a=s.a;phi=np.deg2rad(bearing);axis=np.array([np.cos(phi),np.sin(phi)]);lat=np.array([-axis[1],axis[0]])
 def pt(u,v,z):
  xy=[x,y]+u*length*axis+v*width*lat
  return np.r_[xy,float(a.ground(*xy))+z*high]
 slices=[(-.5,.39,.52),(-.45,.49,.64),(-.3,.49,.66),(-.16,.41,.98),(.16,.41,1.),(.35,.47,.67),(.465,.455,.62),(.5,.395,.43)]
 p=np.array([[pt(u,v,h) for v in [-w,0,w]] for u,w,h in slices])
 uv=(p[:,:,:2]-a.start)/[a.w,a.h]
 s.surface('Parked',p,uv,'terrain')
 for i in [-1,1]:
  for (u,w,h),(b,r,t) in zip(slices,slices[1:]):
   s.rect('Parked',[pt(u,i*w,h),pt(b,i*r,t),pt(b,i*.48,.43),pt(u,i*.48,.43)],[47,48,44] if h>.8 or t>.8 else [80,77,74])
   s.rect('Parked',[pt(u,i*.48,.43),pt(b,i*.48,.43),pt(b,i*.46,.135),pt(u,i*.46,.135)],[73,72,70])
  s.rect('Parked',[pt(.5*i,-.395,.51),pt(.5*i,.395,.51),pt(.5*i,.46,.135),pt(.5*i,-.46,.135)],[58,55,50])
  for u in [-.31,.32]:
   hub=pt(u,.5*i,.2);t=np.linspace(0,2*np.pi,11)
   ring=hub+.315*np.stack([axis[0]*np.cos(t),axis[1]*np.cos(t),np.sin(t)],1)
   s.surface('Parked',np.stack([ring,np.tile(hub,(len(t),1))]),[28,26,24])
def detail(s):
 a=s.a;c=a.cfg
 trees=crowns(a) if c.get('vegetation',True) else []
 trees=[t for t in trees if not any(np.linalg.norm(np.subtract(t[:2],p[:2]))<max(t[3],p[3])*1.3 for p in c.get('trees',[]))]
 trees+=c.get('trees',[])
 plant(s,trees,np.random.default_rng(221))
 for obj in c.get('strips',[]):verge(s,**obj)
 for obj in c.get('parked',[]):car(s,*obj)
 for x,y,x2,y2,h in c.get('arms',[]):
  z=float(a.ground(x,y))
  trunk(s,[x,y,z-.08],[x,y,z+h+.2],.105,.062,[141,142,140],'Roadside')
  trunk(s,[x,y,z+h],[x2,y2,z+h],.07,.06,[150,148,138],'Roadside')
 (a.out/'context.json').write_text(json.dumps(dict(trees=trees,strips=len(c.get('strips',[])),vehicles=len(c.get('parked',[])),inferred=True),indent=1))
