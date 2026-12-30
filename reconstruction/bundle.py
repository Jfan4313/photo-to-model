"""Pack the locked subject as the first unchanged binary segment and append independent context layers."""
from survey import *
import struct,hashlib
def read_glb(src):
 with open(src,'rb') as f:
  magic,v,total,n,typ=struct.unpack('<4sIII4s',f.read(20))
  if magic!=b'glTF' or v!=2 or typ!=b'JSON' or total!=src.stat().st_size:raise ValueError('Invalid subject GLB')
  j=json.loads(f.read(n));nb,kind=struct.unpack('<I4s',f.read(8))
  b=f.read()
  if len(b)!=nb or kind!=b'BIN\0' or len(j['buffers'])!=1 or any('uri' in a for k in ('buffers','images') for a in j.get(k,[])):raise ValueError('Only self-contained GLBs supported')
  return j,bytearray(b)
class Scene:
 def __init__(self,a):
  self.a=a;self.layers={};self.info=[];self.subject=None
  if 'anchor' in a.cfg:
   src=a.base/a.cfg['anchor'];self.j,self.data=read_glb(src)
   if not np.allclose(self.j['extensions']['CESIUM_RTC']['center'],a.rtc,atol=1.e-5,rtol=0):raise ValueError('Mismatched subject origin')
   self.subject=dict(sha256=hashlib.sha256(src.read_bytes()).hexdigest(),bytes=len(self.data),binary=hashlib.sha256(self.data).hexdigest())
  else:
   self.j=dict(asset=dict(version='2.0',generator='PhotoModel Survey'),scene=0,scenes=[dict(nodes=[])],extensionsUsed=['CESIUM_RTC'],extensions=dict(CESIUM_RTC=dict(center=a.rtc.tolist())))
   self.data=bytearray()
  if self.subject and 'anchor_textures' in a.cfg:
   from textures import repaint
   repaint(self)
  self.j.setdefault('extras',{}).update(epsg=a.cfg.get('epsg'),measurementVerified=False,
    site=dict(flight=a.cfg.get('flight'),texture=a.texture,level=a.cfg.get('level'),axes=a.rot.tolist(),origin=a.origin.tolist(),bounds=[a.x0,a.y0,a.x1,a.y1],
              presets=a.cfg.get('views',[]),name=a.cfg.get('name',''),subject=bool(self.subject)))
  self.textures={}
  self.palette=np.zeros((512,512,3),'u1')
  self.colors={}
 def append(self,key,item):
  seq=self.j.setdefault(key,[])
  seq.append(item)
  return len(seq)-1
 def buffer(self,data):
  n=len(self.data);self.data.extend(data);self.data.extend(bytes(-len(self.data)%4))
  return self.append('bufferViews',dict(buffer=0,byteOffset=n,byteLength=len(data)))
 def material(self,name):
  if name not in self.textures:
   data=cv.imencode('.png',self.palette)[1].tobytes() if name=='colors' else (self.a.out/(name+'.jpg')).read_bytes()
   im=self.append('images',dict(bufferView=self.buffer(data),mimeType='image/png' if name=='colors' else 'image/jpeg'))
   tex=self.append('textures',dict(source=im))
   self.textures[name]=self.append('materials',dict(name=name,doubleSided=True,pbrMetallicRoughness=dict(baseColorTexture=dict(index=tex),metallicFactor=0,roughnessFactor=1)))
  return self.textures[name]
 def add(self,layer,p,uv,tri,tex):
  points=np.asarray(p).reshape(-1,3)
  if tex=='colors':
   color=tuple(np.clip(uv,0,255).astype(int))
   k=self.colors.setdefault(color,len(self.colors))
   if k>=1024:raise ValueError('palette exhausted')
   i=k//32;j=k%32
   self.palette[i*16:i*16+16,j*16:j*16+16]=color
   uv=np.broadcast_to([(j+.5)/32,(i+.5)/32],(len(points),2))
  parts=self.layers.setdefault((layer,tex),[[],[],[],0])
  parts[0].append(points);parts[1].append(np.asarray(uv).reshape(-1,2))
  parts[2].append(np.asarray(tri).reshape(-1,3)+parts[3]);parts[3]+=len(points)
 def surface(self,layer,p,uv,tex='colors'):
  h,w=p.shape[:2];n=np.arange(h*w).reshape(h,w)[:-1,:-1].ravel()
  t=np.vstack([np.stack([n,n+1,n+w+1],1),np.stack([n,n+w+1,n+w],1)])
  self.add(layer,p,uv,t,tex)
 def rect(self,layer,p,color):
  self.add(layer,p,color,[[0,1,2],[0,2,3]],'colors')
 def export(self):
  for (layer,tex),(p,uv,t,size) in self.layers.items():
   v=self.a.world(np.concatenate(p)).astype('<f4');u=np.concatenate(uv).astype('<f4')
   f=np.concatenate(t).astype('<u4')
   assert len(v)==len(u) and np.isfinite(v).all() and np.isfinite(u).all() and f.max()<len(v)
   cross=np.cross(v[f[:,1]]-v[f[:,0]],v[f[:,2]]-v[f[:,0]])
   f=f[(cross*cross).sum(1)>1e-14]
   if not len(f):continue
   i=self.append('accessors',dict(bufferView=self.buffer(v.tobytes()),componentType=5126,count=size,type='VEC3',min=v.min(0).tolist(),max=v.max(0).tolist()))
   j=self.append('accessors',dict(bufferView=self.buffer(u.tobytes()),componentType=5126,count=size,type='VEC2'))
   k=self.append('accessors',dict(bufferView=self.buffer(f.tobytes()),componentType=5125,count=f.size,type='SCALAR'))
   primitive=dict(attributes=dict(POSITION=i,TEXCOORD_0=j),indices=k,material=self.material(tex))
   m=self.append('meshes',dict(name=layer,primitives=[primitive]))
   node=self.append('nodes',dict(mesh=m,name=layer))
   self.j['scenes'][self.j['scene']]['nodes'].append(node)
   self.info.append(dict(layer=layer,node=node,faces=len(f),vertices=size))
  self.j['buffers']=[dict(byteLength=len(self.data))]
  meta=json.dumps(self.j,separators=(',',':')).encode();meta+=b' '*(-len(meta)%4)
  path=self.a.out/'scene.glb'
  with open(path.with_suffix('.part'),'wb') as f:
   f.write(struct.pack('<4sIII4s',b'glTF',2,28+len(meta)+len(self.data),len(meta),b'JSON'));f.write(meta)
   f.write(struct.pack('<I4s',len(self.data),b'BIN\0'));f.write(self.data)
  path.with_suffix('.part').replace(path)
  test,data=read_glb(path)
  if self.subject:assert hashlib.sha256(data[:self.subject['bytes']]).hexdigest()==self.subject['binary']
  report=dict(texture=self.a.texture,layers=self.info,subject=self.subject,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),bytes=path.stat().st_size,faces=sum(test['accessors'][s['indices']]['count']//3 for m in test['meshes'] for s in m['primitives']))
  (self.a.out/'manifest.json').write_text(json.dumps(report,indent=2))
  print(path,report['faces'],'faces',report['bytes'],'bytes',flush=True)
def triangulate(uv):
 # Ear clipping on planar footprints preserves courtyards and concave outlines.
 p=np.asarray(uv,float);p=(p-p.mean(0))*10000
 ids=list(range(len(p)));result=[]
 if cv.contourArea(p.astype('f4'),oriented=True)<0:ids.reverse()
 while len(ids)>3:
  for i in range(len(ids)):
   j,k,l=ids[i-1],ids[i],ids[(i+1)%len(ids)]
   a,b,c=p[[j,k,l]];u=b-a;v=c-a
   turn=u[0]*v[1]-u[1]*v[0]
   if abs(turn)<1.e-8:ids.pop(i);break
   if turn<0:continue
   q=p[[s for s in ids if s not in (j,k,l)]]-a
   x=q[:,0]*v[1]-q[:,1]*v[0];y=u[0]*q[:,1]-u[1]*q[:,0]
   if np.any((x>=0)&(y>=0)&(x+y<=turn)):continue
   result.append([j,k,l]);ids.pop(i);break
  else:raise ValueError('Non-simple footprint, split into adjacent shapes')
 result.append(ids)
 return result
def foundation(a,scene):
 # 0.5–1 m ground mesh with a perimeter skirt.
 m=2 if a.w*a.h<=50000 else 1
 x,y=np.meshgrid(np.linspace(a.x0,a.x1,a.w*m+1),np.linspace(a.y0,a.y1,a.h*m+1))
 z=a.ground(x,y)
 p=np.stack([x,y,z],2)
 scene.surface('Terrain',p,np.stack([(x-a.x0)/a.w,(y-a.y0)/a.h],2).clip(.0002,.9998),'terrain')
 low=z.min()-.75
 for side in (p[:,0],p[:,-1],p[0],p[-1]):
  b=side.copy();b[:,2]=low
  scene.surface('Boundary',np.stack([side,b]),[80,69,58])
 scene.rect('Boundary',[[a.x0,a.y0,low],[a.x1,a.y0,low],[a.x1,a.y1,low],[a.x0,a.y1,low]],[54,49,44])
 for pan in json.loads((a.out/'panels.json').read_text()):
  typ='Roofs' if '.roof' in pan['id'] else 'Walls'
  scene.add(typ,pan['xyz'],pan['uv'],triangulate(pan['uv']),'facades')
