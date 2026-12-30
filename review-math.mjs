// Model coordinates are local east/north/up, metres. Three.js uses X/up/-north.
export const enu=p=>[p.x,-p.z,p.y]
export function project(frame,point){
 const d=point.map((n,i)=>n-frame.center[i])
 const [a,b,z]=frame.rotation.map(r=>r[0]*d[0]+r[1]*d[1]+r[2]*d[2])
 if(z<=0)return null
 const [f,cx,cy,k1,k2]=frame.params
 const x=a/z,y=b/z,r=x*x+y*y,scale=f*(1+r*(k1+k2*r))
 // Outside the calibrated field, a radial polynomial can fold a distant ray back into the image.
 if(scale<=0||1+3*k1*r+5*k2*r*r<=0)return null
 const u=x*scale+cx,v=y*scale+cy
 if(u<0||v<0||u>=frame.width||v>=frame.height)return null
 return [u,v]
}
export function viewsFor(frames,points){
 const result=[]
 for(const [id,frame] of frames.entries()){
  const pixels=points.map(p=>project(frame,p))
  const visible=pixels.filter(Boolean)
  if(!visible.length)continue
  const edge=Math.max(...visible.map(([u,v])=>Math.max(Math.abs(u/frame.width-.5),Math.abs(v/frame.height-.5))))
  const score=edge+.65*(1+frame.rotation[2][2])
  result.push({id,frame,pixels,count:visible.length,score})
 }
 return result.sort((a,b)=>b.count-a.count||a.score-b.score)
}

// Intersect the displayed triangles with the vertical section. The upper envelope
// leaves missing samples empty. A vertical wall has zero horizontal extent.
export function section(meshes,start,end){
 const dx=end.x-start.x,dz=end.z-start.z,length=Math.hypot(dx,dz)
 if(length<.01)return null
 const count=Math.min(1201,Math.max(101,Math.ceil(length/.25)+1))
 const samples=new Array(count).fill(null)
 const step=length/(count-1)
 for(const mesh of meshes){
  if(!mesh.visible)continue
  const {position}=mesh.geometry.attributes,idx=mesh.geometry.index?.array
  const m=mesh.matrixWorld.elements
  const u=new Float64Array(position.count),v=new Float64Array(position.count),h=new Float64Array(position.count)
  for(let i=0;i<position.count;i++){
   const x=position.getX(i),y=position.getY(i),z=position.getZ(i)
   const east=m[0]*x+m[4]*y+m[8]*z+m[12]-start.x
   const south=m[2]*x+m[6]*y+m[10]*z+m[14]-start.z
   u[i]=(east*dx+south*dz)/length
   v[i]=(east*dz-south*dx)/length
   h[i]=m[1]*x+m[5]*y+m[9]*z+m[13]
  }
  const size=idx?.length??position.count
  for(let k=0;k<size;k+=3){
   const a=idx?idx[k]:k,b=idx?idx[k+1]:k+1,c=idx?idx[k+2]:k+2
   if(Math.min(v[a],v[b],v[c])>1e-7||Math.max(v[a],v[b],v[c])< -1e-7)continue
   const du=u[b]-u[a],dv=v[b]-v[a],eu=u[c]-u[a],ev=v[c]-v[a]
   const det=du*ev-dv*eu
   if(Math.abs(det)<1e-8)continue
   const left=Math.max(0,Math.ceil((Math.min(u[a],u[b],u[c])-1e-7)/step))
   const right=Math.min(count-1,Math.floor((Math.max(u[a],u[b],u[c])+1e-7)/step))
   for(let j=left;j<=right;j++){
    const d=j*step-u[a],s=(d*ev+v[a]*eu)/det,t=(-d*dv-v[a]*du)/det
    if(s< -1e-6||t< -1e-6||s+t>1.000001)continue
    const y=h[a]+s*(h[b]-h[a])+t*(h[c]-h[a])
    if(samples[j]===null||y>samples[j])samples[j]=y
   }
  }
 }
 const values=samples.filter(x=>x!==null)
 return {length,step,samples,missing:count-values.length,min:values.length?Math.min(...values):null,max:values.length?Math.max(...values):null}
}
