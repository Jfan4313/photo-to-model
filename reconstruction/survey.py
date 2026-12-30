"""Metre-based scene extraction from georeferenced multi-view stereo."""
from pathlib import Path
import numpy as np,json,cv2 as cv,pycolmap as col
from functools import lru_cache
from scipy import ndimage as ndi
from scipy.interpolate import RegularGridInterpolator
from stereo import clouds
def grid(x,y,z,w,h,q=.5):
 k=y*w+x
 order=np.lexsort((z,k))
 ids,start,n=np.unique(k[order],return_index=True,return_counts=True)
 a=np.full((h,w),np.nan,dtype='f4')
 a.flat[ids]=z[order[start+(q*n).astype(int)]]
 return a
def fill(z):
 if not np.isfinite(z).any():raise ValueError('Point cloud does not cover this area')
 return z[tuple(ndi.distance_transform_edt(~np.isfinite(z),return_distances=False,return_indices=True))]
def clip_box(poly,w,h):
 # A rotated minimum-area rectangle can extend far beyond the survey tile.
 tile=np.array([[0,0],[w,0],[w,h],[0,h]],np.float32)
 area,clipped=cv.intersectConvexConvex(np.asarray(poly,np.float32),tile)
 if clipped is None or area<=0:return np.empty((0,2))
 return cv.approxPolyDP(clipped,.02,True)[:,0,:]
def rectfit(p,z):
 # The central ridge is accepted only when a two-slope fit improves over a single plane.
 c=p.mean(0);u=p[1]-p[0];u=u/np.linalg.norm(u)
 v=np.array([-u[1],u[0]])
 if (p[-1]-p[0])@v<0:v=-v
 def fit(M):
  w=np.ones(len(z))
  for _ in range(6):
   b=np.linalg.lstsq(M*w[:,None],z*w,rcond=None)[0]
   r=np.abs(z-M@b)
   w=np.sqrt(.25/np.maximum(.25,r))
  return float(np.median(r)),b
 return c,u,v,fit
def roof_profile(poly,points,mode):
 if mode=='flat' or len(poly)!=4 or len(points)<80:return None
 x,y,z=points.T
 c,u,v,fit=rectfit(poly,z)
 i,j=(points[:,:2]-c)@u,(points[:,:2]-c)@v
 M=np.stack([np.ones(len(i)),i,j],1)
 r0,b0=fit(M)
 opts=[]
 for axis,t in enumerate([i,j]):
  radius=np.max(abs((poly-c)@[u,v][axis]))
  for pivot in np.array([0,-.2,.2])*radius:
   r,b=fit(np.column_stack([M,abs(t-pivot)]))
   if -.65<b[-1]<-.023 and abs(b[axis+1])<.94*abs(b[-1]) and abs(b[2-axis])<.18:
    opts.append((r,axis,float(pivot),b))
 if opts:
  r,axis,pivot,b=min(opts,key=lambda a:a[0])
  if (mode=='gable' or r<.76*r0 and r0-r>.06) and r<.65:
   return dict(type='gable',axis=axis,pivot=pivot,coeff=b.tolist(),residual=r)
 if np.linalg.norm(b0[1:])<.32 and r0<.4 and np.linalg.norm(b0[1:])>.025:
  return dict(type='mono',coeff=b0.tolist(),residual=r0)
 return None
class Survey:
 def __init__(self,path,out):
  self.out=out;self.base=path.parent;self.cfg=c=json.loads(path.read_text())
  self.texture=c.get('texture',4096)
  self.images=path.parent/c['images'];self.origin=np.array(c.get('origin',[0]*3))
  self.rot=np.array(c.get('axes',np.eye(3)))
  if not np.allclose(self.rot@self.rot.T,np.eye(3)) or not np.allclose(self.rot[2],[0,0,1]):raise ValueError('Need horizontal orthonormal axes')
  self.rtc=np.array(c['rtc'])
  self.rec=col.Reconstruction(path.parent/c['metric'])
  self.views=sorted(self.rec.images.values(),key=lambda a:a.name)
  if any(v.camera.model.name!='RADIAL' for v in self.views):raise ValueError('Expected calibrated RADIAL camera(s)')
  self.cam=np.stack([self.local(v.projection_center()) for v in self.views])
  self.R=[v.cam_from_world().rotation.matrix()@self.rot.T for v in self.views]
  pts,rgb=clouds(path.parent/c['points']);pts=self.local(pts)
  l,h=np.percentile(pts[:,:2],[4,96],axis=0)
  center=(l+h)/2;span=np.clip((h-l)*.85,24,300)
  bounds=c.get('bounds',np.r_[center-span/2,center+span/2])
  self.x0,self.y0,self.x1,self.y1=np.round(bounds).astype(int).tolist()
  self.w=self.x1-self.x0;self.h=self.y1-self.y0
  if min(self.w,self.h)<8 or max(self.w,self.h)>650:raise ValueError('Use a local tile between 8 and 650 metres per side')
  x,y,z=pts.T;ok=(x>=self.x0)&(y>=self.y0)&(x<self.x1)&(y<self.y1)
  self.pts=pts[ok];self.rgb=rgb[ok]
  if len(self.pts)<2000:raise ValueError('Insufficient dense points within tile')
  self.prepare()
 def local(self,p):return (p-self.origin)@self.rot.T
 def world(self,p):return p@self.rot+self.origin
 def project(self,k,p):
  a=self.views[k].camera
  f,cx,cy,k1,k2=a.params
  t=(p-self.cam[k])@self.R[k].T
  u=t[...,:2]/np.maximum(1.e-6,t[...,2:])
  r=(u*u).sum(-1)
  return (u*(f*(1+r*(k1+r*k2)))[...,None]+[cx,cy])/[a.width,a.height]
 @lru_cache(3)
 def photo(self,k,scale):
  im=cv.imread(str(self.images/self.views[k].name),{1:1,2:cv.IMREAD_REDUCED_COLOR_2}[scale])
  if im is None:raise IOError(self.views[k].name)
  return im
 def sample(self,k,p,scale=2):
  im=self.photo(k,scale)
  return cv.remap(im,(self.project(k,p)*im.shape[1::-1]-.5).astype('f4'),None,cv.INTER_LINEAR,borderMode=cv.BORDER_REPLICATE)
 def prepare(self):
  x,y,z=self.pts.T
  self.start=np.array([self.x0,self.y0])
  m=self.m=2
  u,v=((self.pts[:,:2]-self.start)*m).astype(int).T
  self.raw=grid(u,v,z,self.w*m,self.h*m)
  self.surface=ndi.median_filter(fill(self.raw),3)
  # Lower envelope aggregated over a block; suppress low outliers and elevated roof-only cells.
  h,w=self.h,self.w
  a=fill(grid(u//2,v//2,z,w,h,.22))
  a=ndi.median_filter(a,5)
  g=ndi.percentile_filter(a,10,17)
  ref=np.percentile(g,23)
  near=(z>ref-4.5)&(z<ref+4.5)&(z<g[v//2,u//2]+1.1)
  q=grid(u[near]//2,v[near]//2,z[near],w,h,.42)
  g=ndi.gaussian_filter(ndi.median_filter(fill(q),7),2.8)
  self.anchor=self.cfg.get('anchor_shapes',[])
  self.mask=np.zeros(self.surface.shape,'u1')
  for a in self.anchor:cv.fillPoly(self.mask,[self.pixel(a['xy'])],1)
  if self.anchor and 'ground_anchor' in self.cfg:
   d=ndi.distance_transform_edt(1-self.mask)[1::2,1::2]/m
   blend=np.clip((d-1.1)/5,0,1)
   g=g*blend+(self.cfg['ground_anchor']-.025)*(1-blend)
  self.interp=RegularGridInterpolator((self.y0+.5+np.arange(h),self.x0+.5+np.arange(w)),g,bounds_error=False,fill_value=None)
  self.levels=cv.resize(g,self.raw.shape[::-1])
  self.blocks=[]
  for spec in self.cfg.get('blocks',[]):self.add(spec)
  if self.cfg.get('detect',True):self.detect()
  barrier=np.zeros_like(self.surface)
  for spec in sorted(self.blocks+self.anchor,key=lambda a:a['z']):cv.fillPoly(barrier,[self.pixel(spec['xy'])],float(spec['z']))
  self.obstacle=barrier
 def ground(self,x,y):return self.interp((y,x))
 def pixel(self,p):return np.rint((np.asarray(p)-self.start)*self.m).astype('i')
 def add(self,spec):
  p=np.asarray(spec['xy'],float)
  mask=np.zeros_like(self.mask)
  cv.fillPoly(mask,[self.pixel(p)],1)
  keep=cv.erode(mask,np.ones((3,3),'u1'))>0
  r,c=np.where(keep&np.isfinite(self.raw))
  z=self.raw[r,c]
  t=spec.get('level',np.median(z) if len(z) else None)
  if t is None:raise ValueError('No observations in footprint')
  usable=abs(z-t)<spec.get('band',max(1.15,min(4.,np.ptp(p,axis=0).min()*.12)))
  k=int(usable.sum())
  points=np.stack([self.x0+(c+.5)/self.m,self.y0+(r+.5)/self.m,z],1)[usable]
  h=float(np.median(z[usable])) if k>=25 else float(t)
  base=min(self.ground(*p.T))-.18
  if 'above' in spec:base=next(s['z'] for s in self.blocks if s['id']==spec['above'])-.025
  # Keep the measured roof axes when clipping turns a rectangle into a pentagon.
  frame=spec.get('fit_frame')
  roof=roof_profile(p if frame is None else np.asarray(frame),points,spec.get('roof','auto'))
  if frame is not None and roof:roof['frame']=frame
  if h-base<.6:return
  self.blocks.append(dict(id=spec['id'],xy=p.tolist(),z=h,base=float(base),support=k,fit=roof,method=spec.get('method','reviewed-outline')))
  self.mask|=mask
 def detect(self):
  dense=ndi.uniform_filter(np.isfinite(self.raw).astype('f4'),5)
  elevated=(self.surface-self.levels>self.cfg.get('min_height',3.4))&(dense>.32)&(self.mask==0)
  # Reject rough high vegetation. Keep broad low-gradient planes and both halves of a ridge.
  rough=ndi.maximum_filter(self.surface,3)-ndi.minimum_filter(self.surface,3)
  m=(elevated&(rough<1.45)).astype('u1')
  # Avoid bridging lanes and height discontinuities between adjoining roofs.
  gap=self.cfg.get('join_cells',1)
  if gap>1:m=cv.morphologyEx(m,cv.MORPH_CLOSE,np.ones((gap,gap),'u1'))
  m=cv.morphologyEx(m,cv.MORPH_OPEN,np.ones((5,5),'u1'))
  for contour in sorted(cv.findContours(m,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)[0],key=cv.contourArea,reverse=True):
   area=cv.contourArea(contour)/self.m**2
   if area<self.cfg.get('min_area',42):continue
   box=cv.minAreaRect(contour);width,length=box[1]
   if min(width,length)<self.m*3.5:continue
   frame=None
   if area*self.m**2/(width*length)>.74:
    rect=cv.boxPoints((box[0],(width+2,length+2),box[2]))
    frame=(rect/self.m+self.start).tolist()
    poly=clip_box(rect,self.w*self.m,self.h*self.m)
   else:poly=cv.approxPolyDP(contour,self.m*.85,True)[:,0,:]
   if len(poly)<3:continue
   mask=np.zeros_like(self.mask);cv.fillPoly(mask,[np.rint(poly).astype('i')],1)
   if (self.mask&mask).sum()>.025*mask.sum():continue
   self.add(dict(id='auto-%04d'%len(self.blocks),xy=(poly/self.m+self.start).tolist(),method='height-component',fit_frame=frame))
