import * as T from 'three'
import {polygon,save} from './tools.js'
import {enu,section,viewsFor} from './review-math.mjs'

const $=id=>document.getElementById(id)
const fmt=x=>x.toFixed(2)
const hints={
 point:'点选屋面，查看该点的模型坐标和原片。',
 line:'点选两个端点，计算空间距离、水平距离和高差。',
 area:'沿屋面边缘依次取点，至少三点。自动闭合，按所选顶点估算面积。',
 profile:'点选剖面两端，查看沿线最高表面。空白处为缺测。'
}
const limit={point:1,line:2,area:64,profile:2}

function profileChart(data){
 const canvas=$('rvProfile'),ctx=canvas.getContext('2d')
 const {width:w,height:h}=canvas
 ctx.clearRect(0,0,w,h)
 if(data.min===null)return
 const {min,max,samples}=data
 const span=Math.max(max-min,.1)
 ctx.fillStyle='#386156'
 ctx.font='22px system-ui'
 ctx.fillText(fmt(max)+' m',10,26)
 ctx.fillText(fmt(min)+' m',10,h-10)
 ctx.fillText(fmt(data.length)+' m',w-108,h-10)
 ctx.strokeStyle='#168260'
 ctx.lineWidth=3
 ctx.beginPath()
 samples.forEach((z,i)=>{
  if(z===null)return
  const x=18+i*(w-36)/(samples.length-1),y=h-44-(z-min)*(h-86)/span
  if(i&&samples[i-1]!==null)ctx.lineTo(x,y)
  else ctx.moveTo(x,y)
 })
 ctx.stroke()
}

export function createReview({scene,draw,camera,controls,canvas}){
 const panel=$('rvPanel'),toggle=$('rvToggle'),image=$('rvImage'),ctx=image.getContext('2d')
 const tools=[...$('rvTools').children],ray=new T.Raycaster()
 const marks=new T.Group()
 scene.add(marks)
 let info,meshes=[],mode='point',points=[],metrics,frames,views=[],view,bitmap,scale=1,manual,px,down
 let pending,session,serial=0,drafts={}
 const key=()=>info.id?'photo-model.roof.review.v1:'+info.id:null
 const data=()=>({points:points.map(enu),note:$('rvNote').value,manual})
 function store(){
  drafts[mode]=data()
  if(!key())return
  try{
   localStorage.setItem(key(),JSON.stringify(drafts))
   $('rvStorage').textContent='已保存在本浏览器 · 当前模型'
  }catch{$('rvStorage').textContent='浏览器存储不可用，请导出记录。'}
 }
 function clearMarks(){
  for(const m of marks.children){m.geometry.dispose();m.material.dispose()}
  marks.clear()
 }
 function renderMarks(){
  clearMarks()
  if(panel.hidden)return
  if(points.length>1){
   const path=mode==='area'&&points.length>2?[...points,points[0]]:points
   const geo=new T.BufferGeometry().setFromPoints(path)
   const line=new T.Line(geo,new T.LineBasicMaterial({color:0xffac27,depthTest:false,depthWrite:false}))
   line.renderOrder=10
   marks.add(line)
  }
  for(const point of points){
   const geometry=new T.SphereGeometry(1,12,8)
   const mark=new T.Mesh(geometry,new T.MeshBasicMaterial({color:0xffad25,depthTest:false,depthWrite:false}))
   mark.position.copy(point)
   mark.renderOrder=11
   marks.add(mark)
  }
  resizeMarks()
 }
 function resizeMarks(){
  if(panel.hidden)return
  for(const mark of marks.children){
   if(mark.isMesh)mark.scale.setScalar(Math.max(.01,camera.position.distanceTo(mark.position)*.006))
  }
 }
 controls.addEventListener('change',resizeMarks)
 function calculate(){
  metrics=null
  $('rvProfile').hidden=true
  const n=points.length
  if(!n)return ''
  const [a,b]=points
  if(mode==='point'){
   const [east,north,up]=enu(a)
   metrics={east,north,up}
   return '局部东 '+fmt(east)+' m　北 '+fmt(north)+' m\n高程 '+fmt(up)+' m'
  }
  if(n===1)return '已取 1 点'
  if(mode==='area'){
   if(n===2)return '已取 2 点'
   const result=polygon(points)
   if(!result)return '边界重叠或交叉，请撤回后重新选点。'
   metrics=result
   return '水平投影 '+fmt(result.xy)+' m²\n顶点拟合面积 '+fmt(result.surface)+' m²'
  }
  const horizontal=Math.hypot(b.x-a.x,b.z-a.z),rise=b.y-a.y
  if(mode==='line'){
   metrics={distance:a.distanceTo(b),horizontal,rise,slope:horizontal>.001?100*rise/horizontal:null}
   return '空间距离 '+fmt(metrics.distance)+' m\n水平 '+fmt(horizontal)+' m　高差 '+fmt(rise)+' m'+
    (metrics.slope===null?'':'\n坡度 '+fmt(metrics.slope)+'%')
  }
  metrics=section(meshes,a,b)
  if(!metrics)return '两点水平距离过小，请重新选点。'
  $('rvProfile').hidden=false
  profileChart(metrics)
  return '水平 '+fmt(horizontal)+' m　高差 '+fmt(rise)+' m\n采样 '+metrics.samples.length+' 点 · 缺测 '+metrics.missing+' 点'
 }
 function update(){
  $('rvHint').textContent=hints[mode]
  panel.scrollTop=0
  $('rvReadout').textContent=calculate()
  $('rvUndo').disabled=$('rvClear').disabled=$('rvFocus').disabled=!points.length
  $('rvExport').disabled=!metrics
  renderMarks()
  draw()
  showPhotos()
 }
 function setTool(name){
  mode=name
  const draft=drafts[mode]
  points=(draft?.points||[]).filter(p=>p.length===3&&p.every(Number.isFinite)).slice(0,limit[mode])
   .map(([x,y,z])=>new T.Vector3(x,z,-y))
  manual=draft?.manual
  $('rvNote').value=draft?.note||''
  for(const b of tools)b.setAttribute('aria-pressed',String(b.dataset.measure===mode))
  update()
 }
 function change(){
  manual=null
  store()
  update()
 }
 for(const b of tools)b.onclick=()=>setTool(b.dataset.measure)
 $('rvNote').oninput=store
 $('rvUndo').onclick=()=>{points.pop();change()}
 $('rvClear').onclick=()=>{points=[];change()}
 $('rvFocus').onclick=()=>{
  const box=new T.Box3().setFromPoints(points)
  const center=box.getCenter(new T.Vector3())
  const distance=Math.max(12,box.getSize(new T.Vector3()).length*1.8)
  camera.position.sub(controls.target).setLength(distance).add(center)
  controls.target.copy(center)
  controls.update();draw()
 }
 $('rvExport').onclick=()=>{
  if(!metrics)return
  const result={model:info.id,name:info.name,epsg:info.epsg,rtc:info.rtc,unit:'m',axes:'东、北、上',verified:false,
    mode, ...data(),metrics,photo:view?{name:view.frame.name,projectedPixels:view.pixels,manualOffsetPx:offset()}:null}
  save('roof-review-'+(info.id?.split('/').pop()||'local')+'-'+mode+'.json',JSON.stringify(result,null,2))
 }
 canvas.addEventListener('pointerdown',e=>{
  down=!panel.hidden&&e.button===0?[e.clientX,e.clientY]:null
 })
 canvas.addEventListener('pointerup',e=>{
  if(panel.hidden||!down||Math.hypot(e.clientX-down[0],e.clientY-down[1])>5)return
  down=null
  const r=canvas.getBoundingClientRect()
  ray.setFromCamera(new T.Vector2(2*(e.clientX-r.left)/r.width-1,1-2*(e.clientY-r.top)/r.height),camera)
  const hit=ray.intersectObjects(meshes.filter(o=>o.visible),false)[0]
  if(!hit){$('rvHint').textContent='没有选到表面，请在模型上重新取点。';return}
  if(points.length===limit[mode]){
   if(mode==='area')return
   points=[]
  }
  points.push(hit.point.clone())
  change()
 })

 async function request(path,signal){
  let response=await fetch(path,{signal})
  if(response.status===401){
   await fetch('/session',{signal})
   response=await fetch(path,{signal})
  }
  if(!response.ok)throw Error('无法读取航片')
  return response
 }
 function showPhotos(){
  pending?.abort()
  bitmap?.close();bitmap=null
  view=null
  $('rvGallery').hidden=true
  $('rvCount').textContent=''
  if(!info.url){$('rvStatus').textContent='此模型没有关联相机数据，可使用三维量测。';return}
  if(!frames){$('rvStatus').textContent='正在读取相机参数…';return}
  if(!frames.length){$('rvStatus').textContent='此成果缺少可用的相机参数或原片。';return}
  if(!points.length){$('rvStatus').textContent='在模型上点选屋面，自动匹配对应航片。';return}
  views=viewsFor(frames,points.map(enu))
  $('rvCount').textContent=views.length+' 张候选'
  if(!views.length){$('rvStatus').textContent='测点超出航片范围，请换一个位置。';return}
  $('rvStatus').textContent=''
  const chooser=$('rvSelect')
  chooser.replaceChildren(...views.map((v,i)=>new Option((i+1)+' · '+v.frame.name,String(i))))
  const saved=views.findIndex(v=>v.id===manual?.frame)
  choosePhoto(Math.max(0,saved))
 }
 async function loadFrames(){
  const ticket=++serial
  try{
   const idx=await (await request(info.url+'review.json',session.signal)).json()
   if(ticket!==serial)return
   frames=idx.epsg===info.epsg&&idx.rtc.every((x,i)=>x===info.rtc?.[i])?idx.frames:[]
  }catch{if(ticket!==serial)return;frames=[]}
  if(!panel.hidden)showPhotos()
 }
 async function choosePhoto(index){
  pending?.abort()
  const requestController=pending=new AbortController()
  bitmap?.close();bitmap=null
  view=views[index]
  if(!view)return
  const {id,frame}=view
  $('rvSelect').value=String(index)
  $('rvGallery').hidden=false
  $('rvPrev').disabled=index===0
  $('rvNext').disabled=index===views.length-1
  $('rvStatus').textContent='正在读取原片…'
  $('rvError').textContent=''
  $('rvClearMark').disabled=true
  ctx.clearRect(0,0,image.width,image.height)
  try{
   const response=await request(info.url+'photo-'+id+'.jpg',requestController.signal)
   const photo=await createImageBitmap(await response.blob(),{imageOrientation:'none'})
   if(requestController.signal.aborted){photo.close();return}
   if(photo.width!==frame.width||photo.height!==frame.height){photo.close();throw Error('照片尺寸不符')}
   bitmap=photo
   image.height=Math.round(image.width*frame.height/frame.width)
   $('rvStatus').textContent=view.count+' / '+points.length+' 个测点在画面内'
   scale=1
   paint()
  }catch{
   if(!requestController.signal.aborted)$('rvStatus').textContent='原片不可用或有变动，请切换照片。'
  }
 }
 function offset(){
  if(!view||manual?.frame!==view.id)return null
  const p=view.pixels[manual.index]
  return p?Math.hypot(p[0]-manual.x,p[1]-manual.y):null
 }
 function paint(){
  if(!bitmap)return
  const w=image.width,h=image.height
  const projected=view.pixels.filter(Boolean)
  const [x,y]=projected.reduce(([x,y],p)=>[x+p[0]/projected.length,y+p[1]/projected.length],[0,0])
  const width=bitmap.width/scale,height=bitmap.height/scale
  const left=Math.max(0,Math.min(bitmap.width-width,x-width/2))
  const top=Math.max(0,Math.min(bitmap.height-height,y-height/2))
  px={left,top,width,height}
  ctx.drawImage(bitmap,left,top,width,height,0,0,w,h)
  const point=([u,v])=>[(u-left)*w/width,(v-top)*h/height]
  ctx.lineWidth=4;ctx.strokeStyle='#eead24';ctx.beginPath()
  for(const [i,p] of view.pixels.entries()){
   if(!p)continue
   if(i>0&&view.pixels[i-1])ctx.lineTo(...point(p))
   else ctx.moveTo(...point(p))
  }
  if(mode==='area'&&view.count===points.length&&points.length>2)ctx.closePath()
  ctx.stroke()
  for(const [i,p] of view.pixels.entries()){
   if(!p)continue
   const [a,b]=point(p)
   ctx.fillStyle='#ffb522';ctx.strokeStyle='#102f28';ctx.lineWidth=2
   ctx.beginPath();ctx.arc(a,b,10,0,2*Math.PI);ctx.fill();ctx.stroke()
   ctx.font='bold 22px system-ui';ctx.fillStyle='#132c25'
   ctx.fillText(String(i+1),a+14,b-10)
  }
  const error=offset()
  $('rvClearMark').disabled=error===null
  $('rvError').textContent=error===null?'橙色为模型投影。点击原片对应位置，核对最近测点。':'测点 '+(manual.index+1)+' · 与人工标注相差 '+fmt(error)+' 原图像素'
  if(error!==null){
   const [a,b]=point([manual.x,manual.y])
   ctx.strokeStyle='#22ffdb';ctx.lineWidth=4;ctx.beginPath();ctx.arc(a,b,13,0,2*Math.PI);ctx.stroke()
  }
 }
 $('rvSelect').onchange=()=>choosePhoto(+$('rvSelect').value)
 $('rvPrev').onclick=()=>choosePhoto(+$('rvSelect').value-1)
 $('rvNext').onclick=()=>choosePhoto(+$('rvSelect').value+1)
 $('rvZoom').onclick=()=>{scale=Math.min(12,scale*2);paint()}
 $('rvReset').onclick=()=>{scale=1;paint()}
 $('rvClearMark').onclick=()=>{manual=null;store();paint()}
 image.onclick=e=>{
  if(!bitmap)return
  const rect=image.getBoundingClientRect()
  const x=px.left+px.width*(e.clientX-rect.left)/rect.width
  const y=px.top+px.height*(e.clientY-rect.top)/rect.height
  const distances=view.pixels.map(p=>p?Math.hypot(p[0]-x,p[1]-y):Infinity)
  manual={frame:view.id,index:distances.indexOf(Math.min(...distances)),x,y}
  store();paint()
 }
 function open(active){
  if(!info)return
  if(active&&!$('roofShadowPanel').hidden)$('roofShadowDismiss').click()
  panel.hidden=!active
  toggle.setAttribute('aria-pressed',String(active))
  if(active){
   setTool(mode)
   if(info.url&&!frames&&!session){session=new AbortController();loadFrames()}
  }else{
   pending?.abort()
   bitmap?.close();bitmap=null
   clearMarks();draw()
  }
 }
 toggle.onclick=()=>open(panel.hidden)
 $('rvClose').onclick=()=>open(false)
 $('roofShadowToggle').addEventListener('click',()=>{if(!panel.hidden)open(false)})
 return {
  attach(root,metadata){
   open(false)
   serial++;session?.abort();session=null
   frames=null;info=metadata;meshes=[]
   root.updateMatrixWorld(true)
   root.traverse(o=>{if(o.isMesh)meshes.push(o)})
   drafts={}
   if(key())try{drafts=JSON.parse(localStorage.getItem(key()))||{}}catch{}
   $('rvStorage').textContent=key()?'记录仅保存在本浏览器':'本地预览 · 请导出记录'
   mode='point'
   toggle.disabled=false
   if(new URLSearchParams(location.search).has('review'))open(true)
  },
  refresh(){if(!panel.hidden)update()}
 }
}
