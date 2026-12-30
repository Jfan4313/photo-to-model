import * as T from 'three'
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js'
import {OrbitControls} from 'three/addons/controls/OrbitControls.js'

import {createReview} from './review.mjs'
import {createSceneSun} from './shadow/scene.mjs'

const $=s=>document.querySelector(s)
const canvas=$('#sceneCanvas'),status=$('#status')
const scene=new T.Scene(), camera=new T.PerspectiveCamera(39,1,.1,5000)
const render=new T.WebGLRenderer({canvas,antialias:true,alpha:true})
render.setPixelRatio(Math.min(devicePixelRatio,2))
const draw=()=>render.render(scene,camera)

const controls=new OrbitControls(camera,canvas)
const review=createReview({scene,draw,camera,controls,canvas})
const sun=createSceneSun({scene,renderer:render,camera,canvas,draw})
controls.maxPolarAngle=Math.PI*.498
controls.addEventListener('change',draw)
controls.addEventListener('start',()=>{selected=null;mark()})
let selected=null, current=null, sequence=0
function mark(){
 for(const b of $('nav').children)b.setAttribute('aria-pressed',String(selected===b))
}
function resize(){
 camera.aspect=canvas.clientWidth/Math.max(canvas.clientHeight,1)
 camera.updateProjectionMatrix()
 render.setSize(canvas.clientWidth,canvas.clientHeight,false)
 if(selected)selected.click()
 else draw()
}
new ResizeObserver(resize).observe($('#sceneView'))
resize()

const layers={InferredWalls:'推定高差立面',Inferred:'推定棚下表面',CanopySupports:'棚架拉杆',Terrain:'地表',Boundary:'地表',Roofs:'屋面',Walls:'外墙',Median:'道路设施',Curb:'道路设施',Roadside:'道路设施',Parked:'车辆',Trees:'绿化'}
const triple=p=>Array.isArray(p)&&p.length===3&&p.every(Number.isFinite)
function present(gltf,filename,hd,jobURL){
 const preserve=current&&!filename&&!$('#quality').hidden
 const off=new Set(preserve?[...$('aside').children].filter(l=>!l.firstChild.checked).map(l=>l.textContent):[])
 const previous=selected?.textContent
 const meta=gltf.parser.json
 const site=meta.extras?.site||(meta.asset.generator==='PhotoModel Native'?{name:'三维网格',origin:[0,0,0],axes:[[1,0,0],[0,1,0],[0,0,1]]}:null)
 if(!site || !triple(site.origin)||site.axes?.length!==3||!site.axes.every(triple))throw Error('请打开本平台导出的周边场景 GLB')
 const root=gltf.scene
 root.rotation.x=-Math.PI/2
 const box=new T.Box3().setFromObject(root)
 if(box.isEmpty())throw Error('模型为空')
 const mid=box.getCenter(new T.Vector3()), size=box.getSize(new T.Vector3())
 const extent=Math.max(size.x,size.y,size.z)
 const groups=new Map()
 let count=0
 root.traverse(o=>{
  if(!o.isMesh)return
  const base=layers[o.name.replace(/_\d+$/,'')]
  const layer=site.subject&&['屋面','外墙'].includes(base)?'邻楼'+base:base||(site.subject?'主楼':'其他')
  if(!groups.has(layer))groups.set(layer,[])
  groups.get(layer).push(o)
  count+=(o.geometry.index||o.geometry.attributes.position).count/3
  const mat=o.material
  if(mat.map)mat.map.anisotropy=Math.min(8,render.capabilities.getMaxAnisotropy())
  o.material=new T.MeshBasicMaterial({map:mat.map,color:mat.color,side:T.DoubleSide})
  mat.dispose()
 })
 if(current){
  scene.remove(current)
  current.traverse(o=>{if(o.isMesh){o.geometry.dispose();o.material.map?.dispose();o.material.dispose()}})
 }
 current=root
 scene.add(root)
 controls.minDistance=.8
 controls.maxDistance=extent*8
 camera.far=extent*16
 camera.updateProjectionMatrix()
 $('aside').replaceChildren()
 for(const [name,objects] of groups){
  const label=document.createElement('label'), input=document.createElement('input')
  input.type='checkbox';input.checked=!off.has(name)
  input.onchange=()=>{objects.forEach(o=>o.visible=input.checked);review.refresh();sun.refresh();draw()}
  objects.forEach(o=>o.visible=input.checked)
  label.append(input,name)
  $('aside').append(label)
 }
 const world=p=>{
  const v=site.origin.map((n,i)=>n+p.reduce((s,x,j)=>s+x*site.axes[j][i],0))
  return new T.Vector3(v[0],v[2],-v[1])
 }
 $('nav').replaceChildren()
 function add(label,eye,target){
  const overview=!$('nav').childElementCount
  const b=document.createElement('button')
  b.textContent=label
  b.onclick=()=>{
   selected=b;mark()
   controls.target.copy(target)
   const offset=eye.clone().sub(target)
   if(overview&&site.bounds?.length===4){
    // Fit both ends of the site even when the camera is oblique or the screen is narrow.
    const z=offset.clone().normalize(),x=camera.up.clone().cross(z).normalize(),y=z.clone().cross(x)
    const slope=Math.tan(T.MathUtils.degToRad(camera.fov/2))*.93
    let distance=0
    const [x0,y0,x1,y1]=site.bounds
    for(const a of [x0,x1])for(const b of [y0,y1])for(const h of [box.min.y,box.max.y]){
     const pt=world([a,b,0]);pt.y=h;pt.sub(target)
     distance=Math.max(distance,z.dot(pt)+Math.max(Math.abs(pt.dot(x))/camera.aspect,Math.abs(pt.dot(y)))/slope)
    }
    offset.setLength(distance)
   }else offset.multiplyScalar(Math.max(1,1.39/camera.aspect))
   camera.position.copy(offset).add(target)
   controls.update();draw()
  }
  $('nav').append(b)
 }
 for(const v of site.presets||[])if(triple(v.eye)&&triple(v.target))add(v.label,world(v.eye),world(v.target))
 if(!$('nav').childElementCount){
  for(const [key,xyz] of [['总览',[.83,1.05,1.05]],['俯视',[0,1.56,.001]],['侧视',[-1.22,.38,.32]],['背面',[.11,.48,-1.28]]])
   add(key,new T.Vector3(...xyz).multiplyScalar(extent).add(mid),mid)
 }
 $('#title').textContent=site.name||filename||'周边场景'
 $('#quality').hidden=!!filename||!!jobURL
 $('#std').setAttribute('aria-pressed',String(!hd))
 $('#hd').setAttribute('aria-pressed',String(hd))
 $('#download').href=jobURL||(hd?'/device/scene-hd.glb':'/device/scene.glb')
 $('#download').download=hd?'scene-hd.glb':'scene.glb'
 $('#info').textContent=(filename?'本地预览 · ':'')+(site.texture?site.texture+' px · ':'')+count.toLocaleString('zh-CN')+' 个三角面'
 $('#download').hidden=!!filename;$('#back').hidden=!filename&&!jobURL
 if(preserve){
  selected=[...$('nav').children].find(b=>b.textContent===previous)
  mark();draw()
 }else $('nav').firstChild.click()
 const url=jobURL?.startsWith('/device/survey/')?jobURL.replace('scene.glb',''):null
 const rtc=meta.extensions?.CESIUM_RTC?.center
 const metadata={id:filename?null:jobURL||(hd?'scene-hd':'scene'),name:site.name,epsg:meta.extras?.epsg,rtc,url}
 review.attach(root,metadata)
 sun.attach(root,box,metadata,!filename&&!jobURL)
}
async function open(file,hd=false,jobURL=null){
 if(hd&&render.capabilities.maxTextureSize<8192){
  status.textContent='此设备支持的贴图尺寸小于 8192 像素，请选标准档'
  return
 }
 const id=++sequence
 status.textContent=hd?'正在加载高清贴图…':'正在读取场景…'
 $('#std').disabled=$('#hd').disabled=true
 try {
  let buf
  if(file)buf=await file.arrayBuffer()
  else{
   const response=await fetch(jobURL||(hd?'/device/scene-hd.glb':'/device/scene.glb'))
   if(response.status===404&&runMatch){
    const state=await (await fetch('/device/survey')).json()
    const next=state.revisions?.find(r=>r.flight===runMatch[1]&&r.supersedes===runMatch[2])
    if(next&&/^[a-f0-9]{16}$/.test(next.id)){
     history.replaceState(null,'',location.pathname+location.search+'#run-'+runMatch[1]+'-'+next.id)
     return open(null,false,'/device/survey/'+runMatch[1]+'/'+next.id+'/scene.glb')
    }
   }
   if(!response.ok)throw Error('请返回工作台查看最终模型')
   buf=await response.arrayBuffer()
  }
  const manager=new T.LoadingManager().setURLModifier(url=>{
   if(!url.startsWith('blob:'))throw Error('只接受内嵌纹理的 GLB')
   return url
  })
  const gltf=await new GLTFLoader(manager).parseAsync(buf,'')
  if(id!==sequence)return
  if(!file&&jobURL?.startsWith('/device/survey/')&&gltf.parser.json.extras?.site?.flight!==jobURL.split('/')[3])throw Error('航次不匹配')
  present(gltf,file?.name,hd,jobURL)

  if(!new URLSearchParams(location.search).has('sun')||!$('#sunToggle').disabled)status.textContent=''
 }catch(e){if(id===sequence)status.textContent='打开失败，请确认文件或尝试标准档。'+e.message.slice(0,60)}
 finally{if(id===sequence)$('#std').disabled=$('#hd').disabled=false}
}
$('#file').onchange=e=>{const file=e.target.files[0];if(file)open(file);e.target.value=''}
$('#std').onclick=()=>open(null,false)
$('#hd').onclick=()=>open(null,true)
const nativeMatch=/^#native-([a-f0-9]{24})$/.exec(location.hash)
const runMatch=/^#run-([a-z0-9_-]+)-([0-9a-f]{16})$/.exec(location.hash)
if(typeof LOCAL_PREVIEW!=='undefined' && LOCAL_PREVIEW){
 const id=location.hash.slice(1)
 if(/^[0-9a-f]{32}$/.test(id))open(null,false,'/results/'+id+'/100.glb')
 else status.textContent='请从本机任务页打开模型'
}else if(nativeMatch)open(null,false,'/device/'+nativeMatch[1]+'.glb')
else if(runMatch)open(null,false,'/device/survey/'+runMatch[1]+'/'+runMatch[2]+'/scene.glb')
else status.textContent='请选择本地 GLB 或从成果页打开模型'
