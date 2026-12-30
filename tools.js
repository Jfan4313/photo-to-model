import * as T from 'three'
import {solar,HeightMap,inside} from './solar.mjs'
const $=s=>document.getElementById(s),fmt=(n,d=2)=>n.toFixed(d)
const clock=m=>String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0')
const horizontal=(a,b)=>Math.hypot(a.x-b.x,a.z-b.z)
export function save(name,text){
 const a=document.createElement('a')
 a.href=URL.createObjectURL(new Blob([text],{type:'application/octet-stream'}))
 a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000)
}
function raster(root){
 const map=new HeightMap(),p=new T.Vector3()
 root.traverse(obj=>{
 if(!obj.isMesh)return
 const g=obj.geometry,attr=g.attributes.position,idx=g.index?.array
 const coords=new Float32Array(attr.count*3)
 for(let k=0;k<attr.count;k++){
 p.fromBufferAttribute(attr,k).applyMatrix4(obj.matrixWorld)
 coords[3*k]=p.x;coords[3*k+1]=-p.z;coords[3*k+2]=p.y
 }
 for(let k=0;k<(idx?.length??attr.count);k+=3){
 const a=3*(idx?idx[k]:k),b=3*(idx?idx[k+1]:k+1),c=3*(idx?idx[k+2]:k+2)
 map.triangle(coords[a],coords[a+1],coords[a+2],coords[b],coords[b+1],coords[b+2],coords[c],coords[c+1],coords[c+2])
 }
 })
 return map
}
export function polygon(points){
 const q=points.map(p=>new T.Vector2(p.x,-p.z)),n=q.length
 const orient=(a,b,c)=>b.clone().sub(a).cross(c.clone().sub(a))
 for(let i=0;i<n;i++){
 const a=q[i],b=q[(i+1)%n]
 if(a.distanceTo(b)<.001)return null
 for(let j=i+2;j<n;j++){
 if(!i&&j===n-1)continue
 const c=q[j],d=q[(j+1)%n]
 if(Math.min(a.x,b.x)>Math.max(c.x,d.x)||Math.min(c.x,d.x)>Math.max(a.x,b.x)||
 Math.min(a.y,b.y)>Math.max(c.y,d.y)||Math.min(c.y,d.y)>Math.max(a.y,b.y))continue
 if(orient(a,b,c)*orient(a,b,d)<=0&&orient(c,d,a)*orient(c,d,b)<=0)return null
 }
 }
 const xy=Math.abs(T.ShapeUtils.area(q)),tri=T.ShapeUtils.triangulateShape(q,[])
 if(xy<.001||tri.length!==n-2)return null
 return {xy,surface:tri.reduce((s,[a,b,c])=>s+new T.Triangle(points[a],points[b],points[c]).getArea(),0)}
}
function roofCells(map,refs){
 const {A,B,C,F}=refs
 const planes=[C,F].map(p=>new T.Plane().setFromCoplanarPoints(A,B,p))
 const contour=[...'ACMNDBELKJIHGF'].map(l=>[refs[l].x,-refs[l].z])
 const cells=[],{step,n,o}=map
 let missing=0,diff=0
 for(let i=0;i<n;i++)for(let j=0;j<n;j++){
 const x=(i-o)*step,y=(j-o)*step
 if(!inside(x,y,contour))continue
 const expect=Math.min(...planes.map(p=>(p.normal.z*y-p.normal.x*x-p.constant)/p.normal.y))
 const h=map.z[j*n+i]
 if(!Number.isFinite(h))missing++;else if(Math.abs(h-expect)>1)diff++
 cells.push({i,j,x,y,expect,h:Math.abs(h-expect)<=1?h:NaN})
 }
 return {cells,missing:missing*step*step,diff:diff*step*step}
}
function sampleRoof(map,cells,group){
 const {step}=map
 const tiles=new T.InstancedMesh(new T.PlaneGeometry(step,step).rotateX(-Math.PI/2),
 new T.MeshBasicMaterial({side:T.DoubleSide,transparent:true,opacity:.77,depthWrite:false,depthTest:false}),cells.length)
 tiles.renderOrder=8
 const m=new T.Matrix4(),palette=[0x22ceb3,0xff8128,0x8797ac].map(c=>new T.Color(c))
 cells.forEach(({x,y,h,expect},k)=>tiles.setMatrixAt(k,m.makeTranslation(x,(Number.isFinite(h)?h:expect)+.10,-y)))
 group.add(tiles)
 return (day,t,paint)=>{
 const s=solar(day,t),areas=[0,0,0]
 if(paint)tiles.visible=s.alt>0
 cells.forEach(({i,j,h},k)=>{
 const val=map.hit(i,j,h,s)
 areas[val]+=step*step
 if(paint)tiles.setColorAt(k,palette[val])
 })
 if(paint&&tiles.instanceColor)tiles.instanceColor.needsUpdate=true
 return {t,alt:s.alt,az:s.az,lit:areas[0],shade:areas[1],unknown:areas[2],rate:areas[1]/(cells.length*step*step)*100}
 }
}
const toolNames={line:'距离',area:'面积',profile:'剖面'}
const memory=new Map()
function validDraft(d,tool){
 return d && Array.isArray(d.points) && d.points.length>0 &&
  (!d.done||d.points.length>=(tool==='area'?3:2)) &&
  (tool!=='profile'||d.points.length===(d.done?2:1)) &&
  typeof d.done==='boolean' && typeof d.preset==='boolean' &&
  (!d.preset||(tool!=='area'&&d.points.length===2&&d.done)) &&
  d.points.every(p=>Array.isArray(p)&&p.length===3&&p.every(v=>Number.isFinite(v)&&Math.abs(v)<100000))
}
export function createTools({scene,camera,controls,canvas,draw,stop=()=>{},requestSite}){
 let quality,root,refs,site,label,mode,points=[],done=false,preset=false,down,map,simulate,series=[],metrics={}
 let context,storageKey,drafts={},lastTool,volatile=false,beforeSun
 const group=new T.Group(),ray=new T.Raycaster()
 scene.add(group)
 let playing,hover=-1
 function suspend(){
  if(playing)clearInterval(playing)
  playing=null
  $('sunPlay').textContent='播放'
  $('sunPlay').setAttribute('aria-pressed','false')
 }
 function highlight(i){
  if(i===hover)return
  for(const id of ['pins','pointRows']){
   const items=$(id).children
   items[hover]?.classList.remove('hot')
   items[i]?.classList.toggle('hot',true)
  }
  hover=i
 }
 function project(){
  if(!toolNames[mode]||!points.length)return
  const pins=$('pins').children
  const v=new T.Vector3()
  for(let i=0;i<points.length;i++){
   const pin=pins[i]
   v.copy(points[i]).project(camera)
   pin.hidden=Math.abs(v.z)>1||Math.abs(v.x)>1||Math.abs(v.y)>1
   pin.style.left=(v.x+1)*50+'%'
   pin.style.top=(1-v.y)*50+'%'
  }
 }
 function listPoints(){
  points.forEach((p,i)=>{
   const pin=document.createElement('span'),row=document.createElement('button')
   pin.textContent=i+1
   row.textContent=String(i+1).padStart(2,'0')+' '+[p.x,-p.z,p.y].map(v=>fmt(v,3).padStart(9)).join(' ')
   row.title='聚焦第 '+(i+1)+' 个测点'
   row.onmouseenter=row.onfocus=()=>highlight(i)
   row.onmouseleave=row.onblur=()=>highlight(-1)
   row.onclick=()=>{
    stop()
    camera.position.sub(controls.target).add(p)
    controls.target.copy(p);controls.update();draw()
   }
   $('pins').append(pin);$('pointRows').append(row)
  })
  $('coords').hidden=!points.length
 }
 function clear(){
 hover=-1
 $('pins').replaceChildren();$('pointRows').replaceChildren()
 for(const m of group.children){m.dispose?.();m.geometry.dispose();m.material.dispose()}
 group.clear()
 }
 function status(message=''){
  const count=Object.keys(drafts).length
  $('draftStatus').hidden=!message&&!count
  $('draftStatus').textContent=[message,count?context.name+' · '+Object.keys(drafts).map(t=>toolNames[t]+' '+drafts[t].points.length+' 点').join(' / '):'',
   volatile?'浏览器存储不可用，仅本页保留，请及时导出。':count?'草稿已保存在此浏览器':''].filter(Boolean).join('　')
 }
 function loadDrafts(info){
  context=info
  storageKey='photo-model.measure.v1:'+JSON.stringify([info.project,info.flight,info.model,info.version])
  drafts={};lastTool=undefined;volatile=false
  let data=memory.get(storageKey)
  if(data)volatile=true
  else try{
   const raw=localStorage.getItem(storageKey)
   if(raw)data=JSON.parse(raw)
  }catch{status('无法读取本地草稿，请检查浏览器存储。');return}
  if(!data)return status()
  if(data.basis!==info.basis||!data.tools||Array.isArray(data.tools)||typeof data.tools!=='object'||!Object.keys(data.tools).every(t=>Object.hasOwn(toolNames,t)&&validDraft(data.tools[t],t))){
   status('草稿基准不符或数据异常，未恢复测点。')
   return
  }
  drafts=data.tools
  lastTool=Object.hasOwn(drafts,data.last)?data.last:Object.keys(drafts)[0]
  status(lastTool?'已恢复本版本草稿':'')
 }
 function persist(){
  if(points.length){
   drafts[mode]={points:points.map(p=>p.toArray()),done,preset}
   lastTool=mode
  }else{
   delete drafts[mode]
   lastTool=Object.keys(drafts)[0]
  }
  const data={basis:context.basis,tools:drafts,last:lastTool}
  try{
   if(lastTool)localStorage.setItem(storageKey,JSON.stringify(data))
   else localStorage.removeItem(storageKey)
   memory.delete(storageKey);volatile=false
  }catch{memory.set(storageKey,data);volatile=true}
  status()
 }
 function leaveMessage(){
  if(!root||!lastTool)return ''
  return context.name+' 有量测草稿。'+(volatile?'仅本页保留，请先取消并导出测点。':'已在本浏览器保存，返回同一版本可恢复。')
 }
 function reset(){
 suspend()
 $('draftStatus').hidden=true
 beforeSun=null
 group.visible=true;quality=root=map=simulate=down=refs=null;series=[];points=[];mode='orbit';clear()
 for(const k of ['toolrow','sunBox','readout','quality'])$(k).hidden=true
 $('canvas').classList.remove('marking')
 }
 function attach(obj,reference,city,info,tool){
 root=obj;refs=reference;site=city;label=info.model;root.updateMatrixWorld(true)
 if(site){
 map=raster(root);quality=roofCells(map,refs)
 let faces=0
 root.traverse(m=>{if(m.isMesh)faces+=(m.geometry.index?.count??m.geometry.attributes.position.count)/3})
 $('faceCount').textContent=faces.toLocaleString('zh-CN')+' 个三角面'
 $('roofDelta').textContent='高差超过 1 m　'+fmt(quality.diff,1)+' m²'
 $('roofHoles').textContent='网格缺测　'+fmt(quality.missing,1)+' m²'
 $('quality').hidden=false
 }
 loadDrafts(info)
 $('toolrow').hidden=false;select(tool||lastTool||'orbit')
 }
 function select(next='orbit'){
 if(!root)return
 if(next===mode&&mode!=='orbit'){
  if($('reviewPanel').hidden)$('panelToggle').click()
  $('reviewPanel').scrollTop=0
  return
 }
 if(next==='sun'&&!site){requestSite();return}
 stop();suspend()
 if(beforeSun){
  camera.position.copy(beforeSun.eye);controls.target.copy(beforeSun.target);controls.update()
  beforeSun=null
 }
 const draft=drafts[next]
 group.visible=true;mode=next;simulate=down=null;clear()
 points=draft?draft.points.map(p=>new T.Vector3(...p)):[]
 done=!!draft?.done;preset=!!draft?.preset
 document.querySelectorAll('[data-tool]').forEach(el=>{
  el.classList.toggle('sel',el.dataset.tool===mode)
  el.setAttribute('aria-pressed',String(el.dataset.tool===mode))
 })
 const active=mode!=='orbit'&&mode!=='sun'
 $('canvas').classList.toggle('marking',active)
 $('readout').hidden=$('rulerUndo').hidden=$('rulerClear').hidden=!active
 $('sunBox').hidden=mode!=='sun'
 if(active||mode==='sun'){
  if($('reviewPanel').hidden)$('panelToggle').click()
  $('reviewPanel').scrollTop=0
 }
 if(active){
  $('measureTitle').textContent=toolNames[mode]+' · '+context.name.split(' · 版本 ')[0]
  measure(false)
 }
 if(mode==='sun'){
  beforeSun={eye:camera.position.clone(),target:controls.target.clone()}
  above();day()
 }
 draw()
 }
 function above(){
 stop()
 controls.target.set(0,0,0);camera.position.set(0,Math.max(184,182/camera.aspect),.001)
 controls.update();draw()
 }
 function section(a,b){
 map??=raster(root)
 const len=horizontal(a,b),n=Math.max(1,Math.ceil(len/map.step)),rows=[],zs=[]
 for(let k=0;k<=n;k++){
 const p=a.clone().lerp(b,k/n),h=map.at(p.x,-p.z)
 rows.push([len*k/n,h]);if(Number.isFinite(h))zs.push(h)
 }
 if(!zs.length)return '剖面无有效采样'
 const low=Math.min(...zs),high=Math.max(...zs)
 let path='',op='M'
 rows.forEach(([,h],k)=>{
 if(!Number.isFinite(h)){op='M';return}
 path+=op+fmt(15+550*k/n)+' '+fmt(77-62*(h-low)/Math.max(.1,high-low));op='L'
 })
 $('slice').removeAttribute('hidden')
 $('slice').innerHTML='<path stroke="#405475" d="M15 80H565"/><path fill="none" stroke="#68e2c4" stroke-width="2" d="'+path+'"/><g font-size="12" fill="#bed0e0"><text x="15" y="96">起点</text><text x="280" y="96">沿线跨度 '+fmt(len)+' m</text><text x="536" y="96">终点</text></g>'
 metrics.profile=rows
 return '沿线起伏 '+fmt(high-low)+' m　有效采样 '+zs.length+'/'+rows.length+'　·　0.4 m 表面网格，断线为缺测'
 }
 function measure(changed=true){
 if(changed)persist()
 clear();listPoints();metrics={};$('slice').setAttribute('hidden','')
 const n=points.length,area=mode==='area',profile=mode==='profile',can=n>=(area?3:2)
 let tip=area?'依次点选边界，自动闭合。斜面积按所选顶点三角化估算。':profile?'点选剖面起点和终点。':'单击模型连续取点，拖动可旋转。坡度按首尾计算。'
 if(preset)tip='取自独立拟合屋脊，非实景拾取。'+(profile?'曲线采样当前模型。':'')
 if(done)tip='量测已结束，点击「新建量测」重新取点。'+(preset?tip:'')
 $('tips').textContent=tip+'　模型尺寸待实测。'
 $('rulerUndo').disabled=$('rulerClear').disabled=!n
 $('newMeasure').disabled=!n
 $('ridge').hidden=area
 $('numbers').textContent=n?'已取 1 点，请继续':'等待选点'
 if(n){
 const path=area&&can?points.concat(points[0]):points
 const geom=new T.BufferGeometry().setFromPoints(path)
 const line=new T.Line(geom,new T.LineBasicMaterial({color:0xffff6a,depthTest:false}))
 const dots=new T.Points(geom.clone(),new T.PointsMaterial({size:9,sizeAttenuation:false,color:0xff8553,depthTest:false}))
 line.renderOrder=10;dots.renderOrder=11;group.add(line,dots)
 if(n>1){
 let span=0,length=0
 for(let i=1;i<path.length;i++){span+=horizontal(path[i-1],path[i]);length+=path[i-1].distanceTo(path[i])}
 metrics={length,span}
 let text=''
 if(area){
 const poly=can&&polygon(points)
 if(poly){Object.assign(metrics,poly);text='水平面积 '+fmt(poly.xy)+' m²　斜面积约 '+fmt(poly.surface)+' m²　空间周长 '+fmt(length)+' m'}
 else{text=can?'边界交叉、重合或共线，请撤回重选':'已取 2 点，请继续';metrics={}}
 }else{
 const a=points[0],b=points[n-1],delta=b.y-a.y,h=horizontal(a,b)
 Object.assign(metrics,{delta,grade:h>1e-6?100*delta/h:null,angle:Math.atan2(delta,h)*180/Math.PI})
 text=(n>2?'空间折线 ':'空间距离 ')+fmt(length)+' m　水平'+(n>2?'折线 ':'距离 ')+fmt(span)+' m　高差 '+fmt(delta)+' m　坡度 '+(metrics.grade===null?'竖直':fmt(metrics.grade,1)+'%')+'（'+fmt(metrics.angle,1)+'°）'
 if(profile)text+='\n'+section(a,b)
 }
 $('numbers').textContent=text.replace('　','\n')
 }
 }
 $('finish').disabled=done||!metrics.length
 $('saveMeasure').disabled=!metrics.length
 draw()
 }
 canvas.addEventListener('pointerdown',e=>{down=e.isPrimary&&e.button===0?e:null})
 canvas.addEventListener('pointermove',e=>{
  if(!toolNames[mode]||!points.length||down)return
  const rect=canvas.getBoundingClientRect()
  let nearest=-1,distance=14
  const v=new T.Vector3()
  points.forEach((p,i)=>{
   v.copy(p).project(camera)
   const d=Math.hypot((1+v.x)*rect.width/2+rect.left-e.clientX,(1-v.y)*rect.height/2+rect.top-e.clientY)
   if(Math.abs(v.z)<=1&&d<distance){nearest=i;distance=d}
  })
  highlight(nearest)
 })
 canvas.addEventListener('pointerleave',()=>highlight(-1))
 canvas.addEventListener('pointercancel',()=>{down=null})
 canvas.addEventListener('pointerup',e=>{
 const start=down;down=null
 if(!start||!root||done||start.pointerId!==e.pointerId||mode==='orbit'||mode==='sun'||Math.hypot(e.clientX-start.clientX,e.clientY-start.clientY)>5)return
 const b=canvas.getBoundingClientRect()
 ray.setFromCamera(new T.Vector2((e.clientX-b.left)/b.width*2-1,1-(e.clientY-b.top)/b.height*2),camera)
 const hit=ray.intersectObject(root,true)[0]
 if(!hit){$('tips').textContent='没有点到模型，请放大后重试。';return}
 if(points.length&&points.at(-1).distanceTo(hit.point)<.001)return
 points.push(hit.point)
 if(mode==='profile'&&points.length===2)done=true
 measure()
 })
 function replacePoints(action){
  if(points.length&&!confirm(action+'将替换当前'+toolNames[mode]+'草稿。需要保留时请先取消并导出测点。继续吗？'))return false
  points=[];preset=done=false
  return true
 }
 $('ridge').onclick=()=>{if(!replacePoints('取屋脊两端'))return;points=[refs.A,refs.B];done=preset=true;measure()}
 $('rulerUndo').onclick=()=>{if(preset)points=[];else points.pop();preset=done=false;measure()}
 $('rulerClear').onclick=$('newMeasure').onclick=e=>{if(replacePoints(e.currentTarget.textContent))measure()}
 $('finish').onclick=()=>{done=true;measure()}
 const exportName=()=>['示例项目',context.flight,label,context.version].join('-')
 $('saveMeasure').onclick=()=>save(exportName()+'-'+mode+'.json',JSON.stringify({project:context.project,flight:context.flight,version:context.version,model:label,mode,source:preset?'拟合屋脊':'当前模型拾取',unit:'m',axes:'模型局部东、北、上；剖面为水平距离和相对高程',points:points.map(p=>[p.x,-p.z,p.y]),metrics},null,2))
 canvas.tabIndex=0
 canvas.setAttribute('aria-label','三维复核视窗')
 canvas.addEventListener('pointerdown',()=>canvas.focus({preventScroll:true}))
 document.addEventListener('keydown',e=>{
  if(!root||$('review').hidden||$('review').inert||e.defaultPrevented||e.isComposing||e.altKey||e.shiftKey||e.repeat||
   e.target.closest('input,textarea,select,[contenteditable],dialog')||document.querySelector('dialog[open]'))return
  if(e.key==='Escape'&&mode!=='orbit'){e.preventDefault();select('orbit');canvas.focus({preventScroll:true});return}
  if(!toolNames[mode]||!points.length)return
  if(e.ctrlKey||e.metaKey){
   if(e.key.toLowerCase()==='z'){e.preventDefault();$('rulerUndo').click()}
   return
  }
  if(e.key==='Enter'&&!e.target.closest('button,a,summary')){e.preventDefault();$('finish').click()}
  if(e.key.toLowerCase()==='f'){
   e.preventDefault()
   stop()
   const box=new T.Box3().setFromPoints(points)
   const centre=box.getCenter(new T.Vector3()),size=box.getSize(new T.Vector3()).length()
   const distance=Math.max(controls.minDistance,0.6*size/Math.sin(camera.fov*Math.PI/360)/Math.min(camera.aspect,1))
   camera.position.sub(controls.target).setLength(distance).add(centre)
   controls.target.copy(centre);controls.update();draw()
  }
 })
 $('above').onclick=above
 for(const el of document.querySelectorAll('[data-tool]'))el.onclick=()=>select(el.dataset.tool)
 function update(){
 if(mode!=='sun'||!$('sunDay').value)return
 const t=+$('sunTime').value,r=simulate($('sunDay').value,t,true)
 $('sunClock').textContent=clock(t)
 $('sunNumbers').textContent='太阳高度 '+fmt(r.alt,1)+'°　方位 '+fmt(r.az,1)+'°　'+(r.alt<=0?'太阳在地平线下，暂停估算':'遮挡 '+fmt(r.shade,1)+' m²（占全屋面 '+fmt(r.rate,1)+'%）　日照 '+fmt(r.lit,1)+' m²　待核 '+fmt(r.unknown,1)+' m²')
 for(const el of $('daySeries').children)el.classList.toggle('sel',+el.value===t)
 draw()
 }
 function day(){
 suspend()
 const date=$('sunDay').value
 $('daySeries').replaceChildren()
 $('dayCurve').replaceChildren()
 $('sunPlay').disabled=$('dayCsv').disabled=!date
 if(!date){$('sunNumbers').textContent='请选择有效日期';group.visible=false;draw();return}
 group.visible=true
 if(!simulate){simulate=sampleRoof(map,quality.cells,group)}
 series=Array.from({length:7},(_,i)=>simulate(date,540+i*60,false))
 const maxRate=Math.max(1,...series.map(r=>r.rate))
 const curve=series.map((r,i)=>[23+i*45.6,54-r.rate/maxRate*44])
 $('dayCurve').innerHTML='<path d="M23 55h274" stroke="#c3d0ce"/><polyline fill="none" stroke="#ae6724" stroke-width="2" points="'+curve.map(p=>p.join(',')).join(' ')+'"/>'+curve.map(([x,y])=>'<circle cx="'+x+'" cy="'+y+'" r="3" fill="#ae6724"/>').join('')
 for(const r of series){
 const el=document.createElement('button');el.value=r.t
 el.innerHTML=clock(r.t)+'<i style="background:linear-gradient(90deg,#ff962d '+r.rate+'%,#22ceb3 '+r.rate+'% '+(100*r.lit/(r.shade+r.lit+r.unknown)+r.rate)+'%,#8797ac 0)"></i><b>'+fmt(r.rate,1)+'%</b>'
 el.title=clock(r.t)+'　遮挡 '+fmt(r.shade,1)+' m² · 待核 '+fmt(r.unknown,1)+' m²'
 el.onclick=()=>{suspend();$('sunTime').value=r.t;update()}
 $('daySeries').append(el)
 }
 update()
 }
 $('sunDay').oninput=()=>{suspend();$('dayCsv').disabled=true;$('sunPlay').disabled=true}
 $('sunDay').onchange=day
 $('sunTime').oninput=()=>{suspend();update()}
 $('sunPlay').onclick=()=>{
  if(playing)return suspend()
  const slider=$('sunTime')
  if(+slider.value>=+slider.max)slider.value=slider.min
  $('sunPlay').textContent='暂停'
  $('sunPlay').setAttribute('aria-pressed','true')
  update()
  playing=setInterval(()=>{
   if(document.hidden||$('review').hidden||$('sunBox').hidden||$('reviewPanel').hidden||mode!=='sun')return suspend()
   slider.value=Number(slider.value)+15
   update()
   if(+slider.value>=+slider.max)suspend()
  },560)
 }
 document.addEventListener('visibilitychange',()=>{if(document.hidden)suspend()})
 for(const [id,date] of [['june','2026-06-21'],['dec','2026-12-22']])$(id).onclick=()=>{$('sunDay').value=date;day()}
 $('dayCsv').onclick=()=>save(exportName()+'-'+$('sunDay').value+'.csv','\ufeff模型,日期,北京时间,高度角°,方位角°,日照m²,遮挡m²,待核m²,遮挡占总投影%\r\n'+series.map(r=>[label,$('sunDay').value,clock(r.t),...[r.alt,r.az,r.lit,r.shade,r.unknown,r.rate].map(x=>fmt(x,4))].join(',')).join('\r\n'))
 return {reset,attach,leaveMessage,select,project,suspend,browsing:()=>mode==='orbit'}
}
