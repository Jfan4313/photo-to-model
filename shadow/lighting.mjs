import * as T from 'three'
import {areaStats} from './scene-math.mjs'

// The sun's depth image is independent of the viewer's camera. Use the same
// occlusion test on the displayed mesh and on the top-down measurement grid.
export function createLighting(renderer,scene){
 const light=new T.OrthographicCamera(),top=new T.OrthographicCamera()
 const depth=new T.MeshDepthMaterial({side:T.DoubleSide,colorWrite:false})
 const uniforms={
  sunDepth:{value:null},sunMatrix:{value:new T.Matrix4()},sunMode:{value:0},
  sunBias:{value:0},sunLift:{value:0},sunStrength:{value:.76},sunTexels:{value:0}
 }
 let target,center,radius,root
 function patch(shader){
  Object.assign(shader.uniforms,uniforms)
  shader.vertexShader='varying vec3 vScenePosition;\n'+shader.vertexShader.replace('#include <project_vertex>',
   '#include <project_vertex>\n vScenePosition = (modelMatrix*vec4(transformed,1.)).xyz;')
  shader.fragmentShader=`
    varying vec3 vScenePosition;
    uniform sampler2D sunDepth;
    uniform mat4 sunMatrix;
    uniform int sunMode;
    uniform float sunBias, sunLift, sunStrength, sunTexels;
    `+shader.fragmentShader.replace('#include <opaque_fragment>',`
    if(sunMode!=0){
      vec3 q=(sunMatrix*vec4(vScenePosition+vec3(0.,sunLift,0.),1.)).xyz*.5+.5;
      float shadow=0.;
      // Evaluate the receiver plane at the sampled texel centre. A fixed
      // depth bias alone misclassifies flat roofs at low sun elevations.
      vec3 plane=cross(dFdx(q),dFdy(q));
      if(all(greaterThanEqual(q,vec3(0.)))&&all(lessThanEqual(q,vec3(1.)))){
        vec2 uv=(floor(q.xy*sunTexels)+.5)/sunTexels;
        float z=texture2D(sunDepth,uv).r;
        float correction=0.;
        if(abs(plane.z)>1e-12)correction=dot(plane.xy,uv-q.xy)/plane.z;
        shadow=step(z+sunBias,q.z-clamp(correction,-.003,.003));
      }
      if(sunMode==3){
        gl_FragColor=vec4(shadow,1.-shadow,0.,1.);
        return;
      }
      if(sunMode==2)outgoingLight=mix(outgoingLight,vec3(1.,.18,.018),shadow*.72);
      else outgoingLight=mix(outgoingLight,vec3(.012,.022,.046),shadow*sunStrength);
    }
    #include <opaque_fragment>`)
 }
 function attach(model,box){
  target?.dispose();target=null
  uniforms.sunDepth.value=null
  uniforms.sunMode.value=0
  root=model
  const sphere=box.getBoundingSphere(new T.Sphere())
  center=sphere.center
  radius=Math.max(1,sphere.radius)*1.025
  root.traverse(mesh=>{
   if(!mesh.isMesh)return
   mesh.material.onBeforeCompile=patch
   // The initial preview may already have compiled the unlit material.
   mesh.material.needsUpdate=true
  })
 }
 function renderTo(buffer,camera,material){
  const old=renderer.getRenderTarget(),previous=scene.overrideMaterial
  try{
   scene.overrideMaterial=material
   renderer.setRenderTarget(buffer)
   renderer.clear()
   renderer.render(scene,camera)
  }finally{
   renderer.setRenderTarget(old)
   scene.overrideMaterial=previous
  }
 }
 function cast(sun,lift){
  if(!target){
   const size=Math.min(4096,renderer.capabilities.maxTextureSize)
   target=new T.WebGLRenderTarget(size,size,{depthTexture:new T.DepthTexture(size,size,T.UnsignedIntType)})
   uniforms.sunDepth.value=target.depthTexture
  }
  const dir=new T.Vector3(sun.e,sun.tan,-sun.n).normalize()
  const extent=radius+lift
  light.left=light.bottom=-extent
  light.right=light.top=extent
  light.near=.1;light.far=extent*4
  light.position.copy(center).addScaledVector(dir,extent*2)
  light.up.set(0,0,-1)
  light.lookAt(center)
  light.updateProjectionMatrix()
  light.updateMatrixWorld()
  uniforms.sunMatrix.value.multiplyMatrices(light.projectionMatrix,light.matrixWorldInverse)
  uniforms.sunTexels.value=target.width
  uniforms.sunBias.value=Math.max(.025,extent/target.width*.50)/(light.far-light.near)
  uniforms.sunLift.value=lift
  renderTo(target,light,depth)
 }
 function measure(grid){
  const {x,y,width,height,step}=grid
  top.left=top.bottom=0
  top.right=width*step;top.top=height*step
  top.near=.1;top.far=radius*4
  top.position.set(x,center.y+radius*2,-y)
  top.up.set(0,0,-1)
  top.lookAt(x,center.y,-y)
  top.updateProjectionMatrix()
  const scan=new T.WebGLRenderTarget(width,height)
  const pixels=new Uint8Array(width*height*4)
  const old=uniforms.sunMode.value
  uniforms.sunMode.value=3
  try{
   renderTo(scan,top,null)
   renderer.readRenderTargetPixels(scan,0,0,width,height,pixels)
  }finally{uniforms.sunMode.value=old;scan.dispose()}
  return areaStats(grid,pixels)
 }
 return {attach,cast,measure,style:mode=>{uniforms.sunMode.value=mode}}
}
