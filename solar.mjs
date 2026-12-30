// ENU sampling grid in metres. Time inputs are China Standard Time, UTC+8.
// NOAA fractional year convention, grid convergence for WGS84 UTM.
const rad=Math.PI/180
export function solar(day,minutes,lat=22.9380484,lon=111.7228899,centralMeridian=111){
 const epoch=Date.parse(day+'T00:00:00Z'),yr=new Date(epoch).getUTCFullYear()
 if(!Number.isFinite(epoch)||!Number.isFinite(minutes))throw Error('请选择有效日期和时间')
 const begin=Date.UTC(yr,0,1),N=(Date.UTC(yr+1,0,1)-begin)/86400000
 const f=2*Math.PI/N*((epoch-begin)/86400000+(minutes-720)/1440)
 const {cos:c,sin:s}=Math
 const eq=229.18*(.000075+.001868*c(f)-.032077*s(f)-.014615*c(2*f)-.040849*s(2*f))
 const d=.006918-.399912*c(f)+.070257*s(f)-.006758*c(2*f)+.000907*s(2*f)-.002697*c(3*f)+.00148*s(3*f)
 const h=((minutes+eq+4*lon-480)/4-180)*rad,l=lat*rad
 const alt=Math.asin(s(l)*s(d)+c(l)*c(d)*c(h))
 const az=Math.atan2(-c(d)*s(h),c(l)*s(d)-s(l)*c(d)*c(h))
 const grid=az-Math.atan(Math.tan((lon-centralMeridian)*rad)*s(l))
 return {e:s(grid),n:c(grid),tan:Math.tan(alt),alt:alt/rad,az:(az/rad+360)%360}
}
export function inside(x,y,p){
 let yes=false
 for(let i=0,k=p.length-1;i<p.length;k=i++){
 const a=p[i],b=p[k]
 if((a[1]>y)!=(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])yes=!yes
 }
 return yes
}
// A first-surface DSM, no inpainting. Holes remain NaN.
export class HeightMap{
 constructor(n=1200,step=.4){
 this.n=n;this.step=step;this.o=n/2;this.z=new Float32Array(n*n).fill(NaN);this.max=-Infinity
 }
 at(x,y){let i=Math.round(x/this.step)+this.o,j=Math.round(y/this.step)+this.o;return i<0||j<0||i>=this.n||j>=this.n?NaN:this.z[i+j*this.n]}
 triangle(ax,ay,az,bx,by,bz,cx,cy,cz){
 const {n,step,o,z}=this
 ax=ax/step+o;ay=ay/step+o;bx=bx/step+o;by=by/step+o;cx=cx/step+o;cy=cy/step+o
 const X=Math.max(0,Math.ceil(Math.min(ax,bx,cx))),Y=Math.max(0,Math.ceil(Math.min(ay,by,cy)))
 const R=Math.min(n-1,Math.floor(Math.max(ax,bx,cx))),B=Math.min(n-1,Math.floor(Math.max(ay,by,cy)))
 if(X>R||Y>B)return
 bx-=ax;by-=ay;cx-=ax;cy-=ay
 const det=bx*cy-by*cx
 if(Math.abs(det)<1e-10)return
 for(let j=Y;j<=B;j++)for(let i=X;i<=R;i++){
 const u=((i-ax)*cy-(j-ay)*cx)/det,v=((j-ay)*bx-(i-ax)*by)/det
 if(u< -1e-6||v< -1e-6||u+v>1.000001)continue
 const k=j*n+i,h=az+u*(bz-az)+v*(cz-az)
 if(!(z[k]>=h))z[k]=h
 if(h>this.max)this.max=h
 }
 }
 // Traverse cells along the sun ray. 0=lit, 1=blocked, 2=unknown. No external horizon assumed.
 hit(i,j,h,sun){
 if(!Number.isFinite(h)||sun.alt<=0)return 2
 const {n,step,z}=this,sx=Math.sign(sun.e),sy=Math.sign(sun.n)
 const dx=step/Math.abs(sun.e),dy=step/Math.abs(sun.n)
 let tx=dx/2,ty=dy/2,miss=false
 for(let k=0;k<2*n;k++){
 const t=Math.min(tx,ty)
 if(tx===t){i+=sx;tx+=dx}
 if(ty===t){j+=sy;ty+=dy}
 const height=h+.18+t*sun.tan
 if(height>this.max)return miss?2:0
 if(i<0||j<0||i>=n||j>=n)return 2
 const top=z[j*n+i]
 if(!Number.isFinite(top))miss=true
 else if(top>height)return 1
 }
 return 2
 }
}
