import {inside,solar} from '../solar.mjs'

export const colors=['#83cfbc','#f2a157','#a99be8','#ef8cac','#a5b4bb','#6c88a1']
export const labels=['有效未检出','自身遮挡','周边遮挡','两者均命中','覆盖待核','夜间']

export function category(code,mode){
 if(!code)return -1
 if(code===16)return 5
 const own=code&2,env=code&4,pending=code&8
 if(mode==='own')return own?1:0
 if(mode==='env')return env?2:pending?4:0
 return own&&env?3:own?1:env?2:pending?4:0
}

export function polygonOK(points){
 if(points.length<3)return false
 const cross=(a,b,c)=>(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
 const on=(a,b,c)=>Math.min(a[0],b[0])-1e-8<=c[0]&&c[0]<=Math.max(a[0],b[0])+1e-8&&
                    Math.min(a[1],b[1])-1e-8<=c[1]&&c[1]<=Math.max(a[1],b[1])+1e-8
 const intersects=(a,b,c,d)=>{
  const x=cross(a,b,c),y=cross(a,b,d),z=cross(c,d,a),w=cross(c,d,b)
  if((x>0&&y<0||x<0&&y>0)&&(z>0&&w<0||z<0&&w>0))return true
  return Math.abs(x)<1e-8&&on(a,b,c)||Math.abs(y)<1e-8&&on(a,b,d)||
         Math.abs(z)<1e-8&&on(c,d,a)||Math.abs(w)<1e-8&&on(c,d,b)
 }
 let area=0
 for(let i=0;i<points.length;i++){
  const a=points[i],b=points[(i+1)%points.length]
  if(Math.hypot(a[0]-b[0],a[1]-b[1])<1e-4)return false
  area+=a[0]*b[1]-a[1]*b[0]
  for(let j=i+2;j<points.length;j++){
   if(i===0&&j===points.length-1)continue
   if(intersects(a,b,points[j],points[(j+1)%points.length]))return false
  }
 }
 return Math.abs(area)>1e-4
}

export function evaluate(engine,site,request,traceHorizon){
 const sun=solar(request.day,request.minutes,site.lat,site.lon)
 const [rows,cols]=site.shape,[left,, ,top]=site.roi,step=site.receiverStep
 const codes=new Uint8Array(rows*cols),heights=engine.roofs[request.roof]
 const norm=Math.hypot(1,sun.tan)
 const enu=[sun.e/norm,sun.n/norm,sun.tan/norm]
 const direction=site.axes.map(axis=>axis[0]*enu[0]+axis[1]*enu[1]+axis[2]*enu[2])
 const [x0,y0,x1,y1]=site.bounds
 for(let k=0;k<codes.length;k++){
  if(!Number.isFinite(heights[k]))continue
  const x=left+(k%cols+.5)*step,y=top-(Math.floor(k/cols)+.5)*step
  if(request.polygon&&!inside(x,y,request.polygon))continue
  if(sun.alt<=0){codes[k]=16;continue}
  const z=heights[k]+request.lift
  const a=Math.abs(direction[0])<1e-12?Infinity:((direction[0]>0?x1:x0)-x)/direction[0]
  const b=Math.abs(direction[1])<1e-12?Infinity:((direction[1]>0?y1:y0)-y)/direction[1]
  const tileExit=Math.min(a,b)
  const e=x*site.axes[0][0]+y*site.axes[1][0]+site.origin[0]+site.rtc[0]-site.dsmOrigin[0]
  const n=x*site.axes[0][1]+y*site.axes[1][1]+site.origin[1]+site.rtc[1]-site.dsmOrigin[1]
  const ext=traceHorizon(e,n,z,enu,tileExit,(site.maxZ-z)/enu[2],engine.dsm,site)
  const own=engine.own.hit(x,y,z,direction)
  const env=(ext&1)>0||engine.neighbors.hit(x,y,z,direction)
  codes[k]=1+(own?2:0)+(env?4:0)+((ext&2)?8:0)
 }
 return {codes,altitude:sun.alt,azimuth:sun.az}
}
