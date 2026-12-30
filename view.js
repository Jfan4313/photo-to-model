import "./explorer.js"
import {createTools} from './tools.js'
let tools
import * as T from 'three'
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js'
import {OrbitControls} from 'three/addons/controls/OrbitControls.js'
import {DRACOLoader} from 'three/addons/loaders/DRACOLoader.js'
let grid,site=false,container,renderer,scene,camera,controls,roof,lines,token=0
function draw(){
 renderer.render(scene,camera)
 tools?.project?.()
}
let transition
function stop(){
 if(transition)cancelAnimationFrame(transition)
 transition=0
}
function moveTo(eye,target,smooth=true){
 stop()
 const origin=camera.position.clone(),centre=controls.target.clone()
 const animate=smooth&&typeof matchMedia==='function'&&!matchMedia('(prefers-reduced-motion: reduce)').matches
 const start=animate?performance.now():0
 // Travel around the target, never through the building on opposite presets.
 const from=new T.Spherical().setFromVector3(origin.sub(centre))
 const to=new T.Spherical().setFromVector3(eye.clone().sub(target))
 const delta=Math.atan2(Math.sin(to.theta-from.theta),Math.cos(to.theta-from.theta))
 function frame(now){
  const t=animate?Math.min(1,Math.max(0,(now-start)/480)):1
  const u=t*t*(3-2*t)
  controls.target.lerpVectors(centre,target,u)
  camera.position.setFromSphericalCoords(T.MathUtils.lerp(from.radius,to.radius,u),
   T.MathUtils.lerp(from.phi,to.phi,u),from.theta+delta*u).add(controls.target)
  controls.update()
  transition=t<1?requestAnimationFrame(frame):0
 }
 frame(start)
}

function start(){
 container=document.querySelector('#canvas')
 renderer=new T.WebGLRenderer({alpha:true,antialias:true,preserveDrawingBuffer:true})
 renderer.setPixelRatio(Math.min(devicePixelRatio,2))
 container.append(renderer.domElement)
 scene=new T.Scene()
 camera=new T.PerspectiveCamera(35,1,.1,900)
 controls=new OrbitControls(camera,renderer.domElement)
 controls.minDistance=12;controls.maxDistance=340;controls.maxPolarAngle=Math.PI*.496
 controls.addEventListener('change',draw)
 controls.addEventListener('start',stop)
 renderer.domElement.addEventListener('dblclick',e=>{
  if(!roof||!activeKey||!tools.browsing())return
  const b=renderer.domElement.getBoundingClientRect(),ray=new T.Raycaster()
  ray.setFromCamera(new T.Vector2(2*(e.clientX-b.left)/b.width-1,1-2*(e.clientY-b.top)/b.height),camera)
  const hit=ray.intersectObject(roof,true)[0]
  if(hit)moveTo(camera.position.clone().sub(controls.target).multiplyScalar(.56).add(hit.point),hit.point)
 })
 const sun=new T.DirectionalLight(0xffffff,1.75);sun.position.set(50,40,18)
 scene.add(sun,new T.HemisphereLight(0xeef8ff,0x63758b,1.65))
 grid=new T.GridHelper(150,30,0x3e5366,0x2d4051);grid.position.y=-5;scene.add(grid)
 tools=createTools({scene,camera,controls,canvas:renderer.domElement,draw,stop,requestSite:()=>document.querySelector('[data-open="sun"]').click()})
 new ResizeObserver(resize).observe(container)
}
function resize(){
 if(!container.clientHeight||!container.clientWidth)return
 camera.aspect=container.clientWidth/container.clientHeight
 renderer.setSize(container.clientWidth,container.clientHeight,false)
 camera.updateProjectionMatrix();draw()
}
let modelId
function facade(view,smooth=true){
 if(!roof||modelId!=='rebuilt')return
 const [x,y,z]=({rear:[-1,0,.19],front:[1,0,.22],north:[0,-1,.25],south:[0,1,.25],top:[.004,.012,1],overview:[.89,.37,.79]})[view]
 const target=new T.Vector3(15,-4,3)
 const scale=Math.max(1,1.25/camera.aspect)*(view==='top'?162:148)
 const eye=new T.Vector3(.84584*x-.53344*y,z,.53344*x+.84584*y).multiplyScalar(scale).add(target)
 moveTo(eye,target,smooth)
}
function home(smooth=true){
 if(modelId==='rebuilt')return facade('overview',smooth)
 const eye=site?new T.Vector3(115,109,71):new T.Vector3(55,75,-115).multiplyScalar(Math.max(1,1.43/camera.aspect))
 moveTo(eye,new T.Vector3(),smooth)
}
function clear(objects=[roof,lines]){
 for(let obj of objects)if(obj){
 scene.remove(obj);obj.traverse(m=>{m.geometry?.dispose();m.material?.map?.dispose();m.material?.dispose()})}
}
let activeKey
window.viewer={home,facade,suspend(){stop();tools?.suspend()},leaveMessage:()=>tools?.leaveMessage()||'',pause(){stop();++token;activeKey=null;tools?.reset()},toggle(v){if(lines)lines.visible=v;draw()},async show(index,d,show,city,tool,job,context){
 if(!renderer)start()
 const info={...context,basis:JSON.stringify([d.labels,d.models[city?1:index].xyz,city?d.alignment:null])}
 const identity=JSON.stringify(info)
 if(identity===activeKey){
  resize();lines.visible=show
  if(tool)tools.select(tool)
  draw();return true
 }
 stop();activeKey=null
 tools.reset();clear();roof=lines=null
 const key=++token
 resize()
 const loader=new GLTFLoader()
 const draco=new DRACOLoader().setDecoderPath('/').setDecoderConfig({type:'js'}).setWorkerLimit(1)
 if(city)loader.setDRACOLoader(draco)
 let model
 try{model=await loader.loadAsync(job?'/device/'+job.id+'.glb':city?'/preview.glb':'/roof-'+index+'.glb?t='+d.built)}catch(e){if(key!==token)return;throw e}finally{draco.dispose()}
 if(key!==token){clear([model.scene]);return}
 clear();modelId=job?.id;site=city;grid.visible=!site;roof=model.scene;scene.add(roof)
 const A=d.alignment
 const offset=new T.Vector3(...(site?A.center:model.parser.json.extras.offsetENU))
 if(site){roof.rotation.x=-Math.PI/2;roof.position.set(-offset.x,-offset.z,offset.y)
 if(job){
 const rtc=model.parser.json.extensions?.CESIUM_RTC?.center
 if(rtc?.length!==3||!rtc.every(Number.isFinite))throw Error('缺少模型坐标原点')
 const [x,y,z]=rtc.map((v,i)=>v-A.rtc[i])
 roof.position.add(new T.Vector3(x,z,-y))
 }
 roof.traverse(o=>{if(o.isMesh){o.material=new T.MeshBasicMaterial({map:o.material.map,side:T.DoubleSide})}})}
 const v=d.models[site?1:index].xyz.map(a=>{
 let q=site?A.offset.map((b,i)=>b+a.reduce((s,x,j)=>s+x*A.matrix[j][i],0)):a
 let p=new T.Vector3(...q).sub(offset);return new T.Vector3(p.x,p.z+.06,-p.y)})
 lines=new T.Group()
 for(const [path,color] of [['ACMNDBELKJIHGFA',site?0x00ffaf:0x006f65],['AB',0xff981d]]){
 let p=[...path].map(l=>v[d.labels.indexOf(l)])
 lines.add(new T.Line(new T.BufferGeometry().setFromPoints(p),new T.LineBasicMaterial({color,depthTest:!site})))}
 lines.visible=show;scene.add(lines);home(false);draw()
 const refs=Object.fromEntries(v.map((p,i)=>[d.labels[i],p.clone().add(new T.Vector3(0,-.06,0))]))
 tools.attach(roof,refs,site,info,tool)
 activeKey=identity
 return true
}}
