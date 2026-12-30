import * as T from 'three'
import {solar} from '../solar.mjs'
import {polygonOK} from './evaluate.mjs'
import {locationOf,footprint} from './scene-math.mjs'
import {createLighting} from './lighting.mjs'
import {save} from '../tools.js'

const $=id=>document.getElementById(id)
const clock=m=>String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0')
const fmt=n=>n.toFixed(1)
const today=()=>new Date(Date.now()+8*3600*1000).toISOString().slice(0,10)

export function createSceneSun({scene,renderer,camera,canvas,draw}){
 const panel=$('sunPanel'),toggle=$('sunToggle'),styles=[...$('sunStyles').children]
 const time=$('sunTime'),date=$('sunDate'),slider=$('sunSlider'),lift=$('sunLift')
 const light=createLighting(renderer,scene),ray=new T.Raycaster()
 const outline=new T.Group()
 scene.add(outline)
 let site,model,meshes=[],drawing=false,points=[],grid,mode=1,playing=false,timer,queued=null,down
 date.value=today().slice(0,4)+'-12-22'
 const coords=()=>points.map(p=>[p.x,-p.z])
 const sunAt=m=>solar(date.value,m,site.lat,site.lon,site.meridian)
 function stop(){
  clearTimeout(timer)
  playing=false
  $('sunPlay').textContent='播放'
 }
 function controls(){
  panel.toggleAttribute('data-drawing',drawing)
  $('sunDraw').disabled=drawing
  $('sunUndo').disabled=!drawing||!points.length
  $('sunFinish').disabled=!drawing||!polygonOK(coords())
  $('sunClear').disabled=!drawing&&!points.length
  $('sunCsv').hidden=!grid
  $('sunGuide').textContent=drawing?'依次点选边界，至少 3 点，完成后统计。已选 '+points.length+' 点。':
   grid?'水平投影 · '+grid.step.toFixed(2)+' m 网格 · 当前可见图层':'在模型上圈选屋面，查看日照与遮挡面积。'
 }
 function mark(){
  for(const o of outline.children){o.geometry.dispose();o.material.dispose()}
  outline.clear()
  if(!points.length)return
  const path=grid?[...points,points[0]]:points
  const line=new T.Line(new T.BufferGeometry().setFromPoints(path),
   new T.LineBasicMaterial({color:0x01e4bb,depthTest:false,depthWrite:false}))
  line.renderOrder=12;outline.add(line)
  const dots=new T.Points(new T.BufferGeometry().setFromPoints(points),
   new T.PointsMaterial({color:0x00f7b9,size:8,sizeAttenuation:false,depthTest:false,depthWrite:false}))
  dots.renderOrder=13;outline.add(dots)
 }
 function evaluate(minutes){
  const sun=sunAt(minutes)
  if(sun.alt<=0)return {sun}
  light.cast(sun,+lift.value)
  return {sun,stats:grid?light.measure(grid):null}
 }
 function update(){
  if(panel.hidden||!site)return
  queued=null
  const valid=date.value&&time.value&&lift.checkValidity()
  $('sunCsv').disabled=!valid
  $('sunStats').textContent=''
  if(!valid){
   light.style(0)
   $('sunPosition').textContent='请选择日期、时间和 0 至 50 米的抬高值。'
   stop();draw();return
  }
  outline.visible=false
  const {sun,stats}=evaluate(+slider.value)
  outline.visible=true
  light.style(sun.alt>0?mode:0)
  $('sunPosition').textContent=time.value+'　太阳高度 '+fmt(sun.alt)+'°　方位 '+fmt(sun.az)+'°'+(sun.alt<=0?'\n太阳在地平线下，无直射日光。':'')
  if(stats){
   $('sunStats').textContent=(stats.pct===null?'圈选范围内没有模型表面':'受影 '+fmt(stats.shade)+' m² · '+fmt(stats.pct)+'%\n日照 '+fmt(stats.lit)+' m²')+'\n缺测 '+fmt(stats.missing)+' m²'
  }
  draw()
 }
 function schedule(){
  if(queued===null)queued=requestAnimationFrame(update)
 }
 function setTime(m){
  slider.value=m
  time.value=clock(m)
  schedule()
 }
 time.oninput=()=>{
  stop()
  if(time.value){
   const [h,m]=time.value.split(':').map(Number)
   slider.value=h*60+m
  }
  schedule()
 }
 slider.oninput=()=>{stop();setTime(+slider.value)}
 date.onchange=lift.oninput=()=>{stop();schedule()}
 for(const [id,day] of [['sunWinter','12-22'],['sunSummer','06-21'],['sunToday',null]]){
  $(id).onclick=()=>{
   stop();date.value=day?(date.value||today()).slice(0,4)+'-'+day:today()
   schedule()
  }
 }
 function tick(){
  if(!playing)return
  const m=+slider.value
  setTime(m<360||m>=1140?360:Math.min(1140,m+15))
  timer=setTimeout(tick,500)
 }
 $('sunPlay').onclick=()=>{
  if(playing)return stop()
  if(!date.value||!lift.checkValidity())return
  playing=true;$('sunPlay').textContent='暂停';tick()
 }
 for(const b of styles)b.onclick=()=>{
  mode=+b.dataset.style
  for(const btn of styles)btn.setAttribute('aria-pressed',String(btn===b))
  schedule()
 }
 function reset(){
  points=[];drawing=false;grid=null
  mark();controls()
 }
 $('sunDraw').onclick=()=>{
  stop();reset();drawing=true;controls()
  $('sunStats').textContent=''
  draw()
 }
 $('sunUndo').onclick=()=>{points.pop();mark();controls();draw()}
 $('sunClear').onclick=()=>{reset();schedule()}
 $('sunFinish').onclick=()=>{
  if(!polygonOK(coords()))return
  const selection=footprint(coords())
  if(!selection.indices.length){$('sunGuide').textContent='区域过小，请扩大圈选范围。';return}
  grid=selection;drawing=false;mark();controls();schedule()
 }
 canvas.addEventListener('pointerdown',e=>{down=drawing&&!panel.hidden&&e.button===0?e:null})
 canvas.addEventListener('pointerup',e=>{
  const start=down;down=null
  if(panel.hidden||!drawing||!start||start.pointerId!==e.pointerId||Math.hypot(e.clientX-start.clientX,e.clientY-start.clientY)>5)return
  const rect=canvas.getBoundingClientRect()
  ray.setFromCamera(new T.Vector2((e.clientX-rect.left)*2/rect.width-1,1-(e.clientY-rect.top)*2/rect.height),camera)
  const result=ray.intersectObjects(meshes.filter(o=>o.visible),false)[0]
  if(!result){$('sunGuide').textContent='请在模型表面取点。';return}
  if(points.length>=64){$('sunGuide').textContent='已达到 64 个点，请完成圈选。';return}
  points.push(result.point)
  mark();controls();draw()
 })
 $('sunCsv').onclick=()=>{
  if(!grid||!date.value||!lift.checkValidity())return
  stop();outline.visible=false
  const rows=['日期,北京时间,高度角°,方位角°,抬高m,日照m²,遮挡m²,缺测m²,遮挡占有效面积%']
  for(let t=480;t<=1020;t+=60){
   const {sun,stats}=evaluate(t)
   rows.push([date.value,clock(t),fmt(sun.alt),fmt(sun.az),lift.value,
    ...[stats?.lit,stats?.shade,stats?.missing,stats?.pct].map(x=>x==null?'':x.toFixed(2))].join(','))
  }
  outline.visible=true;update()
  save('shadow-'+model+'-'+date.value+'.csv','\ufeff'+rows.join('\r\n'))
 }
 function open(active){
  stop()
  if(active){
   if(!site)return
   if(!$('rvPanel').hidden)$('rvClose').click()
   if(!$('roofShadowPanel').hidden)$('roofShadowDismiss').click()
  }
  panel.hidden=!active
  outline.visible=active
  toggle.setAttribute('aria-pressed',String(active))
  if(active){controls();schedule()}
  else{cancelAnimationFrame(queued);queued=null;light.style(0);draw()}
 }
 toggle.onclick=()=>open(panel.hidden)
 $('sunClose').onclick=()=>open(false)
 $('sunSpecial').onclick=()=>{open(false);$('roofShadowToggle').click()}
 $('rvToggle').addEventListener('click',()=>{if(!panel.hidden)open(false)})
 $('roofShadowToggle').addEventListener('click',()=>{if(!panel.hidden)open(false)})
 document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()})
 return {
  attach(root,box,meta,hasSpecial){
   open(false);reset()
   meshes=[]
   root.traverse(m=>{if(m.isMesh)meshes.push(m)})
   light.attach(root,box)
   site=locationOf(meta.epsg,meta.rtc)
   model=meta.id?.split('/').at(-1)?.replace('.glb','')||'scene'
   if(meta.url)model=meta.url.split('/').at(-2)
   toggle.disabled=!site
   toggle.title=site?'在当前模型上查看动态阴影':'缺少模型定位信息'
   $('sunSpecial').hidden=!hasSpecial
   $('sunBasis').textContent=site?'基于当前可见网格，场外遮挡未知。受影比例按有模型的面积计算。定位 '+site.lat.toFixed(5)+'°, '+site.lon.toFixed(5)+'°。':''
   if(new URLSearchParams(location.search).has('sun')){
    if(site)open(true)
    else $('status').textContent='模型缺少地理定位，无法计算太阳方向。'
   }
  },
  refresh(){if(!panel.hidden)schedule()},
  suspend:stop
 }
}
