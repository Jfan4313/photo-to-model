import test from 'node:test'
import assert from 'node:assert/strict'
import {project,viewsFor,section} from './review-math.mjs'
const frame={width:400,height:300,params:[200,200,150,-.1,0],center:[0,0,10],rotation:[[1,0,0],[0,-1,0],[0,0,-1]]}
test('projection uses camera orientation and radial distortion',()=>{
 assert.deepEqual(project(frame,[0,0,0]),[200,150])
 assert.deepEqual(project(frame,[5,0,0]),[297.5,150])
 assert.equal(project(frame,[0,0,15]),null)
 assert.equal(project(frame,[12,0,0]),null)
 assert.equal(project(frame,[31,0,0]),null)
 const views=viewsFor([{...frame,center:[-8,0,10]},frame],[[0,0,0],[5,0,0]])
 assert.deepEqual(views.map(v=>v.id),[1,0])
 assert.equal(views[0].count,2)
})
function surface(a,b,z){
 const points=[[a,z,-1],[b,z,-1],[a,z,1],[b,z,1]]
 const position={count:4,getX:i=>points[i][0],getY:i=>points[i][1],getZ:i=>points[i][2]}
 return {visible:true,matrixWorld:{elements:[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]},
  geometry:{attributes:{position},index:{array:[0,1,2,2,1,3]}}}
}
test('section retains gaps and takes only the visible upper surface',()=>{
 const a={x:0,z:0},b={x:10,z:0}
 const meshes=[surface(0,4,2),surface(6,10,6),surface(0,4,1),surface(0,10,100)]
 meshes[3].visible=false
 const result=section(meshes,a,b)
 assert.equal(result.samples[40],2)
 assert.equal(result.samples[50],null)
 assert.equal(result.samples[60],6)
 assert.equal(result.missing,19)
 assert.equal(result.max,6)
 assert.equal(section(meshes,a,a),null)
})
