import * as T from 'three'
import {OrbitControls} from 'three/addons/controls/OrbitControls.js'
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js'
import {gaussians} from './splat.js'
const $=id=>document.getElementById(id),el=(tag,str)=>{const o=document.createElement(tag);o.textContent=str;return o}
const c=$('mapCanvas'),ctx=c.getContext('2d'),panel=$('productStage')
let focusIndex=-1;let runs=[],chosen,job,r,layer='dom',patch='mask',version=0,im,elev,lines,scale=1,pan=[0,0],drag,rect
let renderer,camera,control,model,scene,lod='',timer,loading=0
const url=k=>k==='100.glb'?'/device/'+job.id+'.glb':'/device/products/'+job.id+'/'+k
const file=k=>{$('currentFile').href=url(k);$('currentFile').download=k}
const get=async k=>{const res=await fetch(url(k));if(!res.ok)throw Error('成果读取失败');return res}
const binary=async k=>(await get(k)).arrayBuffer()
const count=x=>Number(x).toLocaleString('zh-CN')
const mapView=()=>['dom','dsm','dtm'].includes(layer)||layer==='repair'&&patch==='mask'
const fail=e=>{$('productTag').textContent='读取失败，请刷新或下载文件';console.error(e)}
function stats(rows){
 $('stats').replaceChildren()
 for(const [label,v] of rows){const a=el('div',label);a.append(el('b',v));$('stats').append(a)}
}
function showReport(){
 const g=r.geo,h=r.repair,summary=[['航片注册',r.registered+' / '+r.images],['平均重投影误差',r.reprojection_px.toFixed(2)+' px'],['稠密点数',count(r.cloud)],['完整三角面',count(r.levels['100'].faces)]]
 const names={dom:'正射地图',dsm:'数字表面模型',dtm:'数字地形模型',gauss:'三维高斯泼溅',cloud:'稠密点云',mesh:'三维网格',repair:'补面核对'}
 $('productName').textContent=names[layer]
 let note='坐标为 WGS 84 / UTM 49N。高程按航片定位恢复，未接入独立控制点。'
 if(mapView()&&layer!=='repair'){
 const z=layer==='dtm'?g.dtm:g.dsm
 summary.push(['像元',(layer==='dom'?g.dom_step:g.step).toFixed(3)+' m'],['高程栅格覆盖',(100*z[2]).toFixed(1)+'%'])
 note+=layer==='dtm'?' 建筑下方地形来自邻近低点插值，等高线按估算地面生成。':' 黑色或深色空白为缺测。等高线按估算地面生成。'
 }
 if(layer==='cloud')summary.push(['预览抽样',count(r.gaussian.count)+' 点'])
 if(layer==='gauss'){summary.push(['高斯数量',count(r.gaussian.count)],['拟色视角',r.gaussian.view_count+' 张']);note='用点云法线与邻域确定椭球，固定几何进行三轮多视角颜色优化。用于浏览，量测请打开完整网格。'}
 if(layer==='repair'){
 summary.push(['通过局部检查',h.count+' 处'],['推定投影面积',h.area.toFixed(3)+' m²'],['遮盖测试',h.tests+' 块'])
 const bright=h.accepted.filter(k=>k.photo_support?.length)
 if(bright.length)summary.push(['原片辅助推定',bright.reduce((s,k)=>s+k.area,0).toFixed(2)+' m²'])
 if(r.repair_refresh_seconds)summary.push(['单独复算',r.repair_refresh_seconds.toFixed(1)+' s'])
 if(h.holdout)summary.push(['中位 / P95 差值',h.holdout.map(v=>v.toFixed(2)).join(' / ')+' m'])
 note='橙色为推定范围，黑色保留缺测。补面版重新构网，周围也可能变化。遮盖测试与已有表面对比，不代表实测准确度。'
 if(bright.length)note+=' 最大缺口参考航片 '+bright[0].photo_support.join('、')+'。周边高差异常，需复测。'
 }
 if(layer==='mesh')note='自动模式按设备和视距切换面数。距离、坡度、剖面与阴影请用完整网格量测。'
 stats(summary);$('notice').textContent=note
 $('bench').replaceChildren();$('sumTime').textContent=(r.repair_refresh_seconds?'原流程 ':'')+r.total.toFixed(1)+' 秒'
 const stages={sfm:'空三',dense:'稠密重建',mesh:'网格',lod:'贴图与分级',maps:'地图',repair:'补面核对',gaussians:'高斯重建',gpu_attempt:'显卡重试'}
 for(const [k,t] of Object.entries(r.seconds)){
 const a=el('div',''),bar=el('div',''),i=el('i','')
 i.style.width=Math.max(1,t/r.total*100)+'%';bar.append(i)
 a.append(el('span',stages[k]||k),bar,el('b',Number(t).toFixed(1)+' s'));$('bench').append(a)
 }
 $('assets').replaceChildren()
 for(const [k,title] of Object.entries({'dom.tif':'DOM · TIFF','dsm.tif':'DSM · TIFF','dtm.tif':'DTM · TIFF','contours.geojson':'等高线 GeoJSON','dense.ply':'稠密点云 PLY','100.glb':'完整网格 GLB','gaussian.ply':'高斯 PLY','scene.splat':'高斯 SPLAT','filled.tif':'补面高程 TIFF','mask.tif':'推定掩膜 TIFF','filled.glb':'补面版 GLB','report.json':'质量报告 JSON'})){
 if(!h.count&&k==='filled.glb')continue
 const a=el('a',title);a.href=url(k);a.download=k;$('assets').append(a)
 }
}
function drawMap(){
 if(!im||!mapView()||!panel.clientWidth)return
 const W=panel.clientWidth,H=panel.clientHeight,d=Math.min(2,devicePixelRatio)
 c.width=W*d;c.height=H*d;ctx.setTransform(d,0,0,d,0,0)
 const size=Math.min(W,H)*scale,x=(W-size)/2+pan[0],y=(H-size)/2+pan[1]
 rect=[x,y,size];ctx.drawImage(im,x,y,size,size)
 const unit=size/r.geo.grid
 if($('isoline').checked&&layer!=='repair'&&lines){
 ctx.font='12px sans-serif';ctx.lineJoin='round'
 for(const [z,p] of lines){
 if(z%(+$('interval').value)!==0||!p.length)continue
 ctx.beginPath();for(const [i,j] of p)ctx.lineTo(x+(i+.5)*unit,y+(j+.5)*unit)
 ctx.strokeStyle='#192432cc';ctx.lineWidth=3.5;ctx.stroke()
 ctx.strokeStyle='#ffe998';ctx.lineWidth=1.4;ctx.stroke()
 if(p.length>25){const [i,j]=p[Math.floor(p.length/2)],a=x+i*unit,b=y+j*unit;ctx.strokeStyle='#101c29';ctx.lineWidth=3;ctx.strokeText(z+'m',a,b);ctx.fillStyle='#fff6c2';ctx.fillText(z+'m',a,b)}
 }
 }
 if(layer==='repair'){
 ctx.strokeStyle='#ffb357';ctx.lineWidth=1.7
 for(const part of r.repair.accepted){ctx.beginPath();ctx.arc(x+part.pixel[0]*unit,y+part.pixel[1]*unit,Math.max(7,unit*Math.sqrt(part.area)*2.4),0,Math.PI*2);ctx.stroke()}
 }
 const bar=scale>3?5:20;ctx.fillStyle='#0e1927cf';ctx.fillRect(9,H-47,bar/r.geo.step*unit+22,38)
 ctx.fillStyle='white';ctx.font='12px sans-serif';ctx.fillText(bar+' m',20,H-27);ctx.fillRect(20,H-19,bar/r.geo.step*unit,2)
 ctx.fillStyle='#0e1927cf';ctx.fillRect(W-44,12,30,51);ctx.fillStyle='white';ctx.fillText('N',W-33,30);ctx.beginPath();ctx.moveTo(W-29,34);ctx.lineTo(W-36,54);ctx.lineTo(W-29,50);ctx.lineTo(W-22,54);ctx.fill()
}
function zoom(f,x=panel.clientWidth/2,y=panel.clientHeight/2){
 if(mapView()){
 const old=scale;scale=Math.min(10,Math.max(.65,scale*f))
 pan=pan.map((v,i)=>v*scale/old+(1-scale/old)*([x,y][i]-[panel.clientWidth,panel.clientHeight][i]/2));drawMap()
 }else if(control){camera.position.sub(control.target).multiplyScalar(1/f).add(control.target);control.update()}
}
c.addEventListener('wheel',e=>{e.preventDefault();zoom(e.deltaY<0?1.17:1/1.17,e.offsetX,e.offsetY)},{passive:false})
c.onpointerdown=e=>{drag=[e.clientX,e.clientY];c.setPointerCapture(e.pointerId)}
c.onlostpointercapture=()=>drag=null
c.onpointermove=e=>{
 if(!rect||!elev)return
 if(drag){pan[0]+=e.clientX-drag[0];pan[1]+=e.clientY-drag[1];drag=[e.clientX,e.clientY];drawMap()}
 const [x,y,s]=rect,g=r.geo,i=Math.floor((e.offsetX-x)*g.grid/s),j=Math.floor((e.offsetY-y)*g.grid/s)
 if(i<0||j<0||i>=g.grid||j>=g.grid)return
 const v=elev[j*g.grid+i]
 $('cursor').textContent='E '+(g.left+(i+.5)*g.step).toFixed(2)+'　N '+(g.top-(j+.5)*g.step).toFixed(2)+'　'+(v===-9999?'缺测':(layer==='dtm'?'地面估计 ':'表面 ')+v.toFixed(2)+' m')
}
function render(){
 if(!renderer||mapView()||!model)return
 camera.updateMatrixWorld();model.updateMatrixWorld()
 if(layer==='gauss')model.onBeforeRender(null,null,camera)
 renderer.render(scene,camera)
}
function size(){
 if(!panel.clientWidth)return
 if(mapView()){drawMap();return}
 if(!renderer)return
 camera.aspect=panel.clientWidth/panel.clientHeight;camera.updateProjectionMatrix()
 renderer.setSize(panel.clientWidth,panel.clientHeight);render()
}
new ResizeObserver(size).observe(panel)
function setup(){
 if(renderer)return
 renderer=new T.WebGLRenderer({antialias:true,alpha:true,preserveDrawingBuffer:true})
 renderer.setPixelRatio(Math.min(devicePixelRatio,1.6));$('vol').append(renderer.domElement)
 camera=new T.PerspectiveCamera(42,1,.2,1200);scene=new T.Scene()
 control=new OrbitControls(camera,renderer.domElement);control.maxPolarAngle=1.54;control.minDistance=13;control.maxDistance=490
 control.addEventListener('change',()=>{
 render();clearTimeout(timer)
 if(layer==='mesh'&&$('percent').value==='auto')timer=setTimeout(()=>{if(layer==='mesh'&&model&&lod!==ratio())loadVolume(version).catch(fail)},320)
 })
}
function ratio(){
 const sel=$('percent').value
 if(sel!=='auto')return parseInt(sel)
 const light=innerWidth<700||navigator.hardwareConcurrency<5
 const d=control.getDistance()
 return d>270?(light?10:25):d>135?(light?25:50):d>75?(light?50:75):100
}
function dispose(obj){
 if(!obj)return
 obj.traverse(m=>{m.geometry?.dispose();m.material?.map?.dispose();m.material?.dispose()})
 scene.remove(obj)
}
async function loadVolume(v){
 const seq=++loading,part=layer,level=part==='repair'?patch==='filled'?'filled':100:ratio()
 let obj,k,label
 if(part==='mesh'||part==='repair'){
 k=level+'.glb'
 obj=(await new GLTFLoader().loadAsync(url(k))).scene
 obj.traverse(m=>{if(m.isMesh){const old=m.material;m.material=new T.MeshBasicMaterial({map:old.map,side:T.DoubleSide});old.dispose()}})
 label=level==='filled'?'补面候选 · 含推定':level+'%　'+count(r.levels[level].faces)+' 面'
 }else if(part==='cloud'){
 k='cloud.bin';const buf=await binary(k),n=buf.byteLength/15
 const geo=new T.BufferGeometry()
 geo.setAttribute('position',new T.BufferAttribute(new Float32Array(buf,0,3*n),3))
 const rgb=new Uint8Array(buf,n*12),lin=new Float32Array(n*3)
 for(let i=0;i<rgb.length;i++)lin[i]=(rgb[i]/255)**2.2
 geo.setAttribute('color',new T.BufferAttribute(lin,3))
 obj=new T.Points(geo,new T.PointsMaterial({size:.78,vertexColors:true}))
 label='点云预览 · '+count(n)+' 点'
 }else{k='scene.splat';obj=gaussians(await binary(k));label='各向异性高斯 · '+count(r.gaussian.count)}
 if(seq!==loading||v!==version){dispose(obj);return}
 dispose(model);model=obj;lod=level
 model.rotation.x=-Math.PI/2;model.position.set(23.40765,-19.48732,3.57147)
 scene.add(model);file(k)
 $('productTag').textContent=label
 $('cursor').textContent='拖动旋转 · 右键平移 · 滚轮缩放'
 render()
}
function focusGap(){
 if(layer!=='repair'||!r.repair.count)return
 const h=r.repair,parts=[...h.accepted].sort((a,b)=>b.area-a.area)
 if(focusIndex<0)focusIndex=0
 const part=parts[focusIndex%parts.length],g=r.geo
 $('productTag').textContent=({mask:'推定',filled:'补面后',raw:'补面前'})[patch]+' · '+(focusIndex%parts.length+1)+' / '+parts.length+' · '+part.area.toFixed(3)+' m²'
 if(mapView()){
 scale=6;const u=Math.min(panel.clientWidth,panel.clientHeight)*scale/g.grid
 pan=part.pixel.map(t=>(g.grid/2-t-.5)*u);drawMap()
 }else{
 const [i,j]=part.pixel
 const x=g.left-r.rtc[0]+(i+.5)*g.step+23.40765,z=-(g.top-r.rtc[1]-(j+.5)*g.step)+3.57147
 control.target.set(x,1,z);camera.position.copy(control.target).add(new T.Vector3(13,19,10));control.update();render()
 }
}
$('focusGap').onclick=()=>{focusIndex=(focusIndex+1)%Math.max(1,r.repair.count);focusGap()}
function reset(){
 if(mapView()){pan=[0,0];scale=1;drawMap()}
 else{control.target.set(0,0,0);camera.position.set(83,125,58);control.update();render()}
}
async function choose(next){
 if(layer!==next)focusIndex=-1
 layer=next;const v=++version;clearTimeout(timer)
 const flat=mapView()
 document.querySelectorAll('[data-layer]').forEach(b=>b.classList.toggle('sel',b.dataset.layer===layer))
 document.querySelectorAll('[data-patch]').forEach(b=>{b.classList.toggle('sel',b.dataset.patch===patch);b.disabled=b.dataset.patch==='filled'&&!r.repair.count})
 $('focusGap').disabled=!r.repair.count
 $('mapOpts').hidden=!flat||layer==='repair';$('meshOpts').hidden=layer!=='mesh';$('patchOpts').hidden=layer!=='repair'
 $('productTag').textContent='正在加载…';$('ramp').hidden=true
 c.hidden=!flat;$('vol').hidden=flat
 $('cursor').textContent='';dispose(model);model=null;im?.close();im=elev=null
 showReport()
 if(!flat){setup();size();reset();await loadVolume(v);if(v===version&&focusIndex>=0)focusGap();return}
 ctx.clearRect(0,0,c.width,c.height)
 const fname=layer==='repair'?'repair.jpg':layer==='dom'?'dom.jpg':layer+'.png'
 const height=layer==='dtm'?'dtm':'dsm'
 const [blob,buf,iso]=await Promise.all([get(fname).then(a=>a.blob()),binary(height+'.bin'),get('lines.json').then(a=>a.json())])
 const image=await createImageBitmap(blob)
 if(v!==version){image.close();return}
 elev=new Float32Array(buf);lines=iso;im=image
 $('productTag').textContent=layer==='repair'?'橙色 · 推定区域':'EPSG:32649　·　北向上'
 $('cursor').textContent='拖动平移 · 滚轮缩放 · 悬停读取高程'
 if(['dsm','dtm'].includes(layer)){
 const [lo,hi]=r.geo[layer];$('ramp').hidden=false;$('ramp').replaceChildren(lo.toFixed(1)+' m',el('b',''),hi.toFixed(1)+' m')
 }
 file(layer==='repair'?'filled.tif':layer+'.tif')
 reset();if(focusIndex>=0)focusGap()
}
async function open(){
 const id=$('runs').value;chosen=id;job=runs.find(k=>k.id===id);++version
 if(!job){$('productTag').textContent='请先完成一次原生建模';return}
 const data=await (await get('report.json')).json()
 if(chosen!==id)return
 r=data;patch='mask';focusIndex=-1;await choose(layer)
}
for(const b of document.querySelectorAll('[data-layer]'))b.onclick=()=>{if(r)choose(b.dataset.layer).catch(fail)}
for(const b of document.querySelectorAll('[data-patch]'))b.onclick=()=>{patch=b.dataset.patch;choose('repair').catch(fail)}
$('runs').onchange=()=>open().catch(fail)
$('percent').onchange=()=>loadVolume(version).catch(fail)
$('isoline').onchange=drawMap;$('interval').onchange=()=>{$('isoline').checked=true;drawMap()}
$('zi').onclick=()=>zoom(1.32);$('zo').onclick=()=>zoom(1/1.32);$('centreView').onclick=()=>{focusIndex=-1;reset();if(layer==='repair')$('productTag').textContent=({mask:'橙色 · 推定区域',filled:'补面后 · 含推定',raw:'补面前 · 原始网格'})[patch]}
window.products={pick(id){chosen=id},async start(api,go){
 try{
 runs=(await api('/device/status')).history.filter(j=>j.native)
 $('runs').replaceChildren()
 for(const j of runs){const opt=el('option',(j.mode==='full'?61:16)+' 张 · '+(j.config||'原生').split('·')[0]+' · '+j.id.slice(0,8));opt.value=j.id;$('runs').append(opt)}
 if(runs.some(j=>j.id===chosen))$('runs').value=chosen
 else if(runs.some(j=>j.mode==='full'))$('runs').value=runs.find(j=>j.mode==='full').id
 $('openFull').onclick=()=>{if(job)go(job)}
 await open()
 }catch(e){fail(e)}
}}
