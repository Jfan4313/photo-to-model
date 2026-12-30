// Inverse WGS84 UTM. The RTC in a platform GLB is the point cloud's grid origin.
export function locationOf(epsg,rtc){
 const zone=epsg%100,hemisphere=Math.floor(epsg/100)
 if(![326,327].includes(hemisphere)||zone<1||zone>60||!rtc?.slice(0,2).every(Number.isFinite))return null
 const [east,north]=rtc
 if(east<100000||east>900000||north<0||north>1e7)return null
 const a=6378137,f=1/298.257223563,e=f*(2-f),ep=e/(1-e),k=.9996
 const m=(north-(hemisphere===327?1e7:0))/k
 const mu=m/(a*(1-e/4-3*e**2/64-5*e**3/256))
 const q=(1-Math.sqrt(1-e))/(1+Math.sqrt(1-e))
 const phi=mu+(1.5*q-27*q**3/32)*Math.sin(2*mu)+(21*q*q/16-55*q**4/32)*Math.sin(4*mu)
           +151*q**3/96*Math.sin(6*mu)+1097*q**4/512*Math.sin(8*mu)
 const t=Math.tan(phi)**2,c=ep*Math.cos(phi)**2
 const n=a/Math.sqrt(1-e*Math.sin(phi)**2),r=n*(1-e)/(1-e*Math.sin(phi)**2)
 const d=(east-500000)/(n*k),meridian=zone*6-183
 const lat=phi-n*Math.tan(phi)/r*(d*d/2-(5+3*t+10*c-4*c*c-9*ep)*d**4/24+
     (61+90*t+298*c+45*t*t-252*ep-3*c*c)*d**6/720)
 const lon=(d-(1+2*t+c)*d**3/6+(5-2*c+28*t-3*c*c+8*ep+24*t*t)*d**5/120)/Math.cos(phi)
 return {lat:lat*180/Math.PI,lon:meridian+lon*180/Math.PI,meridian}
}

// Count the topmost visible surface in a horizontal polygon using a grid
// aligned to the grid north of the scene. Empty pixels are kept separate.
export function footprint(points){
 const xs=points.map(p=>p[0]),ys=points.map(p=>p[1])
 const x=Math.min(...xs),y=Math.min(...ys)
 const step=Math.max(.25,Math.max(Math.max(...xs)-x,Math.max(...ys)-y)/1200)
 const width=Math.max(1,Math.ceil((Math.max(...xs)-x)/step))
 const height=Math.max(1,Math.ceil((Math.max(...ys)-y)/step))
 const indices=[]
 for(let row=0;row<height;row++){
  const v=y+(row+.5)*step
  const cuts=[]
  for(let i=0,j=points.length-1;i<points.length;j=i++){
   const [x0,y0]=points[i],[x1,y1]=points[j]
   if((y0>v)!==(y1>v))cuts.push(x0+(x1-x0)*(v-y0)/(y1-y0))
  }
  cuts.sort((a,b)=>a-b)
  for(let i=0;i<cuts.length;i+=2){
   const start=Math.max(0,Math.ceil((cuts[i]-x)/step-.5))
   const stop=Math.min(width,Math.ceil((cuts[i+1]-x)/step-.5))
   for(let col=start;col<stop;col++)indices.push(row*width+col)
  }
 }
 return {x,y,width,height,step,indices}
}
export function areaStats(grid,data){
 let lit=0,shade=0,missing=0
 for(const i of grid.indices){
  const p=i*4
  if(!data[p+3])missing++
  else if(data[p]>data[p+1])shade++
  else lit++
 }
 const cell=grid.step**2
 return {lit:lit*cell,shade:shade*cell,missing:missing*cell,pct:lit+shade?shade/(lit+shade)*100:null}
}
