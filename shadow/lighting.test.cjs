const {chromium}=require('playwright-core')
const {buildSync}=require('esbuild')
const assert=require('node:assert/strict')
const path=require('node:path')
const code=buildSync({absWorkingDir:path.resolve(__dirname,'..'),stdin:{contents:`
 import * as T from 'three'
 import {createLighting} from './shadow/lighting.mjs'
 import {footprint} from './shadow/scene-math.mjs'
 const renderer=new T.WebGLRenderer({antialias:true,alpha:true})
 const scene=new T.Scene()
 const root=new T.Group()
 scene.add(root)
 const make=(w,h,d,x,y,z)=>{
  const obj=new T.Mesh(new T.BoxGeometry(w,h,d),new T.MeshBasicMaterial({side:T.DoubleSide}))
  obj.position.set(x,y,z)
  root.add(obj)
  return obj
 }
 make(20,.1,20,0,-.05,0)
 const wall=make(.1,4,10,0,2,0)
 const light=createLighting(renderer,scene)
 const camera=new T.OrthographicCamera(-10,10,10,-10,.1,100)
 camera.position.set(0,20,0)
 camera.up.set(0,0,-1)
 camera.lookAt(0,0,0)
 renderer.setSize(240,240)
 // The viewer renders once before shadow analysis is activated.
 renderer.render(scene,camera)
 light.attach(root,new T.Box3().setFromObject(root))
 window.display=mode=>{
  light.cast({e:1,n:0,tan:1},0)
  light.style(mode)
  renderer.render(scene,camera)
  const gl=renderer.getContext(),pixel=new Uint8Array(4)
  gl.readPixels(96,120,1,1,gl.RGBA,gl.UNSIGNED_BYTE,pixel)
  return Array.from(pixel)
 }
 const grid=footprint([[-8,-4],[-1,-4],[-1,4],[-8,4]])
 window.test=(angle,lift,visible,dir)=>{
  wall.visible=visible
  light.cast({e:dir,n:0,tan:Math.tan(angle*Math.PI/180)},lift)
  return light.measure(grid)
 }
`,resolveDir:path.resolve(__dirname,'..')},bundle:true,write:false,nodePaths:require.resolve.paths('three')}).outputFiles[0].text
;(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||'/tmp/chromium',
  args:['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND','--use-angle=swiftshader','--enable-unsafe-swiftshader']})
 try{
  const p=await browser.newPage()
  const errors=[]
  p.on('pageerror',e=>errors.push(e.message))
  p.on('console',m=>{if(m.type()==='error')errors.push(m.text())})
  await p.addScriptTag({content:code})
  const [plain,dark,orange,restored]=await p.evaluate(()=>[0,1,2,0].map(window.display))
  assert.ok(dark[0]<plain[0]&&dark[1]<plain[1]&&dark[2]<plain[2])
  assert.ok(orange[0]>orange[1]&&orange[1]>orange[2])
  assert.deepEqual(plain,restored)
  const results=await p.evaluate(()=>[[45,0,true,1],[45,2,true,1],[45,0,true,-1],[10,0,false,1],[10,0,true,1]].map(args=>window.test(...args)))
  console.log(results)
  assert.deepEqual(errors,[])
  assert.deepEqual(results.map(r=>r.shade),[24,8,0,0,56])
  assert(results.every(r=>r.missing===0))
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
