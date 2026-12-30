import * as T from 'three'
// 32-byte .splat records, XYZ in local ENU. Project tangent ellipsoids with the perspective Jacobian.
export function gaussians(raw){
 if(raw.byteLength%32)throw Error('高斯文件长度有误')
 const count=raw.byteLength/32,bytes=new Uint8Array(raw),floats=new Float32Array(raw)
 const geom=new T.InstancedBufferGeometry()
 geom.setAttribute('position',new T.Float32BufferAttribute([-1,-1,0,1,-1,0,1,1,0,-1,1,0],3))
 geom.setIndex([0,1,2,0,2,3]);geom.instanceCount=count
 const fields=[['centre',3],['radius',3],['tint',4],['rotationQ',4]]
 for(const [k,n] of fields)geom.setAttribute(k,new T.InstancedBufferAttribute(new Float32Array(count*n),n))
 const m=new T.ShaderMaterial({transparent:true,depthTest:false,depthWrite:false,side:T.DoubleSide,
 vertexShader:`
 attribute vec3 centre,radius;
 attribute vec4 tint,rotationQ;
 varying vec2 uvG;
 varying vec4 colorG;
 void main(){
  vec4 v=modelViewMatrix*vec4(centre,1.);
  if(v.z>-.5){gl_Position=vec4(2.,2.,2.,1.);return;}
  vec4 q=normalize(rotationQ);float x=q.y,y=q.z,z=q.w,w=q.x;
  mat3 r=mat3(1.-2.*(y*y+z*z),2.*(x*y+z*w),2.*(x*z-y*w),
              2.*(x*y-z*w),1.-2.*(x*x+z*z),2.*(y*z+x*w),
              2.*(x*z+y*w),2.*(y*z-x*w),1.-2.*(x*x+y*y));
  mat3 B=mat3(modelViewMatrix)*r;
  vec3 a=vec3(B[0].x,B[1].x,B[2].x);
  vec3 b=vec3(B[0].y,B[1].y,B[2].y);
  vec3 d=vec3(B[0].z,B[1].z,B[2].z);
  a=(a-d*v.x/v.z)*radius;
  b=(b-d*v.y/v.z)*radius;
  float L=sqrt(dot(a,a)+.0006);
  float M=dot(a,b)/L;
  float N=sqrt(max(.0006,dot(b,b)+.0006-M*M));
  uvG=position.xy*2.75;
  v.xy+=vec2(L*uvG.x,M*uvG.x+N*uvG.y);
  gl_Position=projectionMatrix*v;colorG=tint;
 }`,fragmentShader:`
 varying vec2 uvG;
 varying vec4 colorG;
 void main(){
  float f=dot(uvG,uvG);
  if(f>7.56)discard;
  gl_FragColor=vec4(colorG.rgb,colorG.a*exp(-.5*f));
 }`})
 m.forceSinglePass=true
 const mesh=new T.Mesh(geom,m);mesh.frustumCulled=false
 let last=''
 const order=new Uint32Array(count),keys=new Uint16Array(count),buckets=new Int32Array(4096)
 mesh.onBeforeRender=(_r,_s,camera)=>{
 const mat=new T.Matrix4().multiplyMatrices(camera.matrixWorldInverse,mesh.matrixWorld).elements
 const sig=[mat[2],mat[6],mat[10]].map(x=>x.toFixed(3)).join()
 if(sig===last)return
 last=sig;buckets.fill(0)
 for(let i=0;i<count;i++){
  const j=i*8,z=mat[2]*floats[j]+mat[6]*floats[j+1]+mat[10]*floats[j+2]
  keys[i]=Math.min(4095,Math.max(0,Math.floor(2048+10*z)));buckets[keys[i]]++
 }
 for(let i=1;i<4096;i++)buckets[i]+=buckets[i-1]
 for(let i=0;i<count;i++)order[--buckets[keys[i]]]=i
 const {centre,radius,tint,rotationQ}=geom.attributes
 for(let i=0;i<count;i++){
 const k=order[i],j=k*8,b=k*32+24
 centre.setXYZ(i,floats[j],floats[j+1],floats[j+2])
 radius.setXYZ(i,floats[j+3],floats[j+4],floats[j+5])
 tint.setXYZW(i,bytes[b]/255,bytes[b+1]/255,bytes[b+2]/255,bytes[b+3]/255)
 rotationQ.setXYZW(i,bytes[b+4]-128,bytes[b+5]-128,bytes[b+6]-128,bytes[b+7]-128)
 }
 for(const [k] of fields)geom.attributes[k].needsUpdate=true
 }
 return mesh
}
