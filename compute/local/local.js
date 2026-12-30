'use strict'
const node = id => document.getElementById(id)
const album = node('album'), grid = node('grid'), search = node('search')
let photos = [], page = 0, batch = 0, task = null, uploading = false, remote = ''
const selected = () => photos.filter(p=>p.checked)
const filtered = () => photos.filter(p=>p.label.toLowerCase().includes(search.value.trim().toLowerCase()))
async function request(path, body) {
 const headers = {'X-Local':'1'}
 if(task) headers['X-Task'] = task.ID
 const response = await fetch(path,{method:body?'POST':'GET',headers,body})
 const data = await response.json()
 if(!response.ok)throw Error(data.error || '计算端请求失败')
 return data
}
function update(){
 const list=filtered(), checked=list.filter(p=>p.checked).length, chosen=selected()
 node('all').checked=!!checked && checked===list.length
 node('all').indeterminate=!!checked && checked<list.length
 node('all').disabled=node('inverse').disabled=!list.length
 node('found').textContent=list.length+' 张'
 node('count').textContent='已选 '+chosen.length+' / '+photos.length+' 张'
 node('start').disabled=uploading || chosen.length<8 || chosen.length>2000 || !node('project').value.trim()
}
async function thumbnails(cards,token){
 for(const [photo,canvas] of cards){
  if(token!==batch)return
  const ctx=canvas.getContext('2d')
  try{
   const data=photo.file || await fetch('/albums/'+remote+'/'+photo.index+'/thumb',{headers:{'X-Local':'1'}}).then(r=>r.blob())
   const image=await createImageBitmap(data,{resizeWidth:240,resizeQuality:'low'})
   const scale=Math.min(canvas.width/image.width,canvas.height/image.height)
   const w=image.width*scale,h=image.height*scale
   ctx.drawImage(image,(canvas.width-w)/2,(canvas.height-h)/2,w,h)
   image.close()
  }catch{ctx.fillText('预览不可用',85,76)}
 }
}
function render(){
 const list=filtered(),pages=Math.max(1,Math.ceil(list.length/30))
 page=Math.min(Math.max(0,page),pages-1)
 grid.replaceChildren()
 const cards=[]
 for(const photo of list.slice(page*30,page*30+30)){
  const card=document.createElement('label'),box=document.createElement('input')
  const canvas=document.createElement('canvas'),name=document.createElement('span')
  canvas.width=240;canvas.height=150
  card.title=photo.label
  name.textContent=photo.label.split('/').at(-1)
  box.type='checkbox';box.checked=photo.checked
  box.onchange=()=>{photo.checked=box.checked;update()}
  card.append(canvas,box,name);grid.append(card)
  cards.push([photo,canvas])
 }
 if(!cards.length)grid.textContent='没有匹配的 JPG 或 JPEG 照片'
 node('pages').hidden=pages===1
 node('page').textContent=(page+1)+' / '+pages
 node('prev').disabled=page===0;node('next').disabled=page===pages-1
 grid.scrollTop=0
 update()
 thumbnails(cards,++batch)
}
function choose(items,name,source){
 remote=source
 photos=items
 node('project').value=name.slice(0,60)
 search.value='';page=0
 node('detail').textContent=source?'从平台下载选中原片 · 2K 贴图':'原片留在本机 · 2K 贴图'
 node('note').textContent=''
 render()
}
for(const [button,input] of [['folder','directory'],['files','individual']]){
 node(button).onclick=()=>node(input).click()
 node(input).onchange=()=>{
  const files=Array.from(node(input).files)
  node(input).value=''
  if(!files.length)return
  album.value=''
  const items=files.filter(f=>/\.jpe?g$/i.test(f.name)).map(file=>({file,label:file.webkitRelativePath||file.name,checked:true}))
  items.sort((a,b)=>a.label.localeCompare(b.label,'zh-CN',{numeric:true}))
  choose(items,files[0].webkitRelativePath?.split('/')[0]||'','')
  if(items.length<files.length)node('note').textContent='已忽略 '+(files.length-items.length)+' 个非 JPEG 文件'
 }
}
album.onchange=async()=>{
 const id=album.value
 if(!id){if(remote)choose([],'','');return}
 const name=album.selectedOptions[0].textContent.split(' · ')[0]
 try{
  const rows=await request('/albums/'+id)
  if(album.value!==id)return
  choose(rows.map((p,index)=>({label:p.name,index,checked:true})),name,id)
 }catch(e){node('note').textContent=e.message;album.value=remote}
}
node('all').onchange=()=>{for(const p of filtered())p.checked=node('all').checked;render()}
node('inverse').onclick=()=>{for(const p of filtered())p.checked=!p.checked;render()}
node('project').oninput=update
search.oninput=()=>{page=0;render()}
node('prev').onclick=()=>{page--;render()}
node('next').onclick=()=>{page++;render()}
function show(state){
 const done=state?.Phase==='done',failed=state?.Phase==='failed'
 node('picker').hidden=!!state;node('result').hidden=!state
 if(!state)return
 node('phase').textContent=done?'本机建模完成':failed?'本机建模失败':state.Phase==='receiving'?'读取本机照片':'本机建模中'
 node('progress').textContent=state.Phase==='receiving'?'已读取 '+state.Received+' / '+state.Count+' 张':state.Message
 node('return').hidden=!(done||failed)
 node('discard').hidden=uploading || state.Phase!=='receiving'
 node('downloads').hidden=!done
 if(done){
  const path='/results/'+state.ID+'/'
  node('view').href='/preview.html#'+state.ID
  for(const [id,file] of [['glb','100.glb'],['ply','dense.ply'],['report','report.json']])node(id).href=path+file
 }
}
node('start').onclick=async()=>{
 const items=selected(), name=node('project').value.trim()
 if(!confirm('使用本机计算 '+name+' 的 '+items.length+' 张照片？\n'+(remote?'将从平台下载所选照片。':'原片仅在本机读取。')+'\n将按显存和驱动选择 CUDA 或 CPU。'))return
 uploading=true;update();node('note').textContent=''
 try{
  const manifest={Name:name,Labels:items.map(p=>p.label),Album:remote,Slots:remote?items.map(p=>p.index):[],Strategy:node('strategy').value}
  task=await request('/begin',JSON.stringify(manifest))
  show(task)
  if(!remote){
   for(const photo of items){
    try{task=await request('/photo',photo.file)}
    catch(e){throw Error(photo.label+' · '+e.message)}
    show(task)
   }
  }
  task=await request('/start','{}')
  show(task)
 }catch(e){node('note').textContent=e.message}
 finally{uploading=false;show(task);update()}
}
async function history(){
 const rows=await request('/history')
 node('history').hidden=!rows?.length
 node('list').replaceChildren()
 for(const item of rows||[]){
  const link=document.createElement('a')
  link.textContent=item.Name+' · '+item.ID.slice(0,8)
  link.href='/preview.html#'+item.ID
  link.target='_blank';link.rel='noopener'
  node('list').append(link)
 }
}
node('return').onclick=()=>{task=null;show(null);update();history()}
node('discard').onclick=async()=>{
 try{await request('/discard','{}');task=null;show(null);update()}
 catch(e){node('note').textContent=e.message}
}
async function refresh(){
 if(uploading || !task)return
 try{task=await request('/status');show(task)}
 catch(e){node('note').textContent=e.message}
}
request('/status').then(state=>{if(state){task=state;show(task)}})
request('/albums').then(rows=>{
 for(const row of rows)album.add(new Option(row.project+' · '+row.flight+' · '+row.count+' 张',row.id))
}).catch(e=>{node('note').textContent=e.message})
history()
async function refreshMemory(){
 try{
  const data=await request('/memory')
  node('memory').textContent=data.totalMiB?'总内存 '+data.totalMiB.toLocaleString('zh-CN')+' MiB　可用 '+data.availableMiB.toLocaleString('zh-CN')+' MiB':'内存信息暂不可用'
 }catch{node('memory').textContent='内存信息暂不可用'}
}
refreshMemory()
setInterval(refreshMemory,4000)
setInterval(refresh,1800)
update()
