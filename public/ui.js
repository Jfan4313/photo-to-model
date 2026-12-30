'use strict'
const $=id=>document.getElementById(id), all=q=>[...document.querySelectorAll(q)]
let direct=false
let archive=null,openTool
let D,key='45',version=1,three=false,site=false,show=true,tab='review'
const pt=n=>String(n).padStart(2,'0')
async function api(url,data,retry=true){
 const r=await fetch(url,data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{})
 if(r.status===401&&direct){
  if(retry&&url.startsWith('/device/')){await api('/session');return api(url,data,false)}
  throw Error('设备连接已过期，请刷新页面')
 }
 if(r.status===401&&url!='/login'){if(D)location.reload();throw Error('请登录')}
 if(!r.ok)throw Error(({401:'账号或密码不正确',403:'请确认项目权限',409:'已有任务运行中',429:'尝试频繁，请稍后登录',503:'NAS 任务服务暂不可用'})[r.status]||'暂时无法连接，请检查服务')
 return r.json()
}
function choose(id,attr,x){
 for(const el of all('#'+id+' button')){
  const selected=el.dataset[attr]==x
  el.classList.toggle('sel',selected)
  el.setAttribute('aria-pressed',String(selected))
 }
}
// This workbench stays on DEMO / 074. NAS task selection has its own scope.
function reviewContext(){
 const base={project:'DEMO',flight:'074'}
 if(archive){
  const fixed={rebuilt:['建筑专项','0.7.2'],candidate:['屋面试修','0.7.1'],raw:['原始网格','0.7.2']}[archive.id]
  return {...base,model:archive.id,version:fixed?.[1]||archive.finished||archive.id,
   name:fixed?fixed.join(' · '):'回传模型 · '+archive.id.slice(0,8)}
 }
 if(site)return {...base,model:'试建16张',version:'preview',name:'16 张试建 · 标线 61 张'}
 return {...base,model:'拟合-'+version,version:D.built,name:(version?'坡面约束':'逐点交会')+' · 版本 '+D.built}
}
function updateContext(){
 const name=tab==='review'?reviewContext().name:''
 $('modelContext').textContent=tab==='project'?'':tab==='jobs'?(win?'选择本机文件夹或平台航次':'选择项目或照片来源'):
  tab==='photos'?'原始航片库 · 074':tab==='products'?'重建成果 · '+(($('sceneLibrary')?.hidden===false?$('sceneChoice'):$('runs')).selectedOptions?.[0]?.textContent||'选择批次'):
  (three?'复核 · ':'航片 #'+key+' · ')+name
 $('deviceContext').hidden=tab!=='jobs'
 $('deviceContext').textContent='任务设备 · '+(win?'Windows 本机':'NAS 服务器')
}
new MutationObserver(()=>{if(tab==='products')updateContext()}).observe($('runs'),{childList:true})
$('runs').addEventListener('change',updateContext)
$('panelToggle').onclick=()=>{
 const panel=$('reviewPanel'),button=$('panelToggle')
 panel.hidden=!panel.hidden
 button.textContent=panel.hidden?'展开面板':'收起面板'
 button.setAttribute('aria-expanded',String(!panel.hidden))
}
let compareFit=false
$('compareToggle').onclick=()=>{
 compareFit=!compareFit
 if(compareFit){show=true;$('lines').textContent='隐藏标线'}
 photo()
}
$('splitFit').oninput=photo
$('filterPhotos').onclick=()=>{
 const filter=$('filterPhotos').getAttribute('aria-pressed')!=='true'
 $('filterPhotos').setAttribute('aria-pressed',String(filter))
 for(const b of $('library').children)b.hidden=filter&&!D.views[b.dataset.k]
}
for(const b of all('[data-model]'))b.onclick=()=>showFixed(b.dataset.model)
let focusedPanel
function focusView(on){
 $('main').classList.toggle('focused',on)
 for(const node of all('body > header, #main > .heading, #main > footer'))node.inert=on
 $('focusView').setAttribute('aria-pressed',String(on))
 $('focusView').textContent=on?'退出专注':'专注'
 if(on)focusedPanel=$('reviewPanel').hidden
 if($('reviewPanel').hidden!==(on||focusedPanel))$('panelToggle').click()
 if(on)window.scrollTo(0,0)
 else focusedPanel=undefined
}
$('focusView').onclick=()=>focusView(!$('main').classList.contains('focused'))
document.addEventListener('keydown',e=>{
 if(tab!=='review'||!D||$('review').inert||e.altKey||e.metaKey||e.ctrlKey||e.shiftKey||e.repeat||e.isComposing||
   e.target.closest('input,textarea,select,[contenteditable],dialog'))return
 if(e.key==='Escape'&&$('main').classList.contains('focused')){
  e.preventDefault();focusView(false);return
 }
 if(three&&e.key==='Home'){$('reset').click();e.preventDefault()}
 if(archive?.id==='rebuilt'&&!$('facadePresets').hidden&&/^[1-5]$/.test(e.key))all('[data-angle]')[Number(e.key)-1].click()
})
function canSwitch(){
 const note=window.viewer.leaveMessage()
 return !note||confirm(note+'\n切换后不会套用到其他模型。继续切换吗？')
}
function openArchive(j){
 if(archive?.id!==j.id&&!canSwitch())return
 archive=j;three=site=true;go('review');window.scrollTo(0,0)
}
for(const link of all('#project a, #taskInfo a, #review a[href="/environment"],#review a[href="/compare"],#products a[href="/compare"]')){
 link.addEventListener('click',e=>{if(!e.ctrlKey&&!e.metaKey&&!canSwitch())e.preventDefault()})
}
function go(next){
 if(next!==tab){
  if(focusedPanel!==undefined&&$('main').classList.contains('focused'))focusView(false)
  if(tab==='review')window.viewer.suspend?.()
  if(tab==='products')$('scenePreview').replaceChildren()
  window.scrollTo(0,0)
 }
 tab=next;choose('nav','tab',tab);for(const id of ['review','jobs','photos','products','project'])$(id).hidden=id!==tab
 for(const b of all('#nav [data-tab=review], #nav [data-tab=photos]'))b.hidden=!['review','photos'].includes(tab)
 $('taskHeading').hidden=tab!=='jobs'
 $('reviewNote').hidden=tab!=='review'
 if(tab==='project')window.openProjectOverview?.()
 if(tab==='products'){
  if(window.openProductLibrary)window.openProductLibrary()
  else window.products.start(api,openArchive)
 }
 if(tab==='jobs'){if(!D.empty)sync();devices();refreshSurvey();window.showTaskSetup?.()}
 if(tab==='photos'&&!$('library').children.length)for(let n=1;n<=61;n++)thumb('library',pt(n))
 if(tab==='review')render()
 else updateContext()
}
function thumb(id,k){
 const el=document.createElement('button');el.dataset.k=k
 el.innerHTML='<img loading="lazy" alt="航片 '+k+'" src="/photo/'+k+'"><span>　'+k+(D.views[k]?.check?' · 核对':'')+'</span>'
 el.onclick=()=>{if(three&&!canSwitch())return;archive=null;key=k;three=site=false;go('review');if(id==='library')window.scrollTo(0,0)}
 $(id).append(el)
}
function photo(){
 const v=D.views[key]
 if($('source').dataset.photo!==key){
  $('source').dataset.photo=key
  $('source').src='/photo/'+key
 }
 $('compareToggle').hidden=!v
 $('compareToggle').setAttribute('aria-pressed',String(compareFit&&show))
 $('compareToggle').textContent=compareFit&&show?'退出标线对比':'对比两版标线'
 $('compareFit').hidden=!v||!show||!compareFit
 $('tag').textContent='#'+key+'　'+(!v?'原始航片':v.check?'复核标注':'拟合样本')
 $('cue').textContent=v?'●　屋面轮廓':'未标注'
 $('other').textContent=v?'○　人工标注':''
 $('pose').textContent=v?'橙线为屋脊':'仅展示缩略图'
 $('lines').hidden=!v
 $('ink').replaceChildren()
 if(!v||!show)return
 const outline=i=>{
  const p=v.projected[i]
  const coords=s=>[...s].map(c=>p[D.labels.indexOf(c)].join(',')).join(' ')
  return '<polygon points="'+coords('ACMNDBELKJIHGF')+'" fill="#00907415" stroke="'+(compareFit&&!i?'#64c3ff':'#00e3ad')+'" stroke-width="2"/><polyline points="'+coords('AB')+'" fill="none" stroke="#ff951a" stroke-width="2.4"/>'
 }
 const x=6.6*Number($('splitFit').value)
 const layers=compareFit?'<defs><clipPath id="beforeFit"><rect width="'+x+'" height="495"/></clipPath><clipPath id="afterFit"><rect x="'+x+'" width="660" height="495"/></clipPath></defs><g clip-path="url(#beforeFit)">'+outline(0)+'</g><g clip-path="url(#afterFit)">'+outline(1)+'</g><path d="M'+x+' 0v495" stroke="white" stroke-width="1.5"/>':outline(version)
 $('ink').innerHTML=layers+v.manual.filter(Boolean).map(([x,y])=>'<circle cx="'+x+'" cy="'+y+'" r="3" stroke="#ffca5e" stroke-width="1.4" fill="#152130c0"/>').join('')
 if(compareFit)$('cue').textContent='左 · 逐点交会　右 · 坡面约束'
}
function render(){
 updateContext()
 $('reviewPanel').scrollTop=0
 choose('mode','m',archive?'archive':site?'site':three?'three':'photo');choose('version','v',version);choose('strip','k',key)
 $('quick').hidden=three
 $('compareFit').hidden=$('compareToggle').hidden=true
 $('archInfo').hidden=!archive
 for(const a of all('[data-angle]'))a.removeAttribute('aria-pressed')
 $('facadePresets').hidden=true
 $('remodel').hidden=archive?.id!=='rebuilt'
 if(archive){
 $('archTitle').textContent=archive.id==='rebuilt'?'建筑专项 · 0.7.2':archive.id==='raw'?'本轮原始网格':archive.id==='candidate'?'屋面试修 · 边缘待核':'本机回传模型'
 $('archName').textContent=(archive.mode==='trial'?16:61)+' 张　·　'+archive.id.slice(0,8)
 $('archGet').replaceChildren(downloadLink(archive.id))
 }
 $('siteInfo').hidden=$('cuts').hidden=!site||!!archive;$('roofInfo').hidden=site;$('strip').hidden=three
 if(site)cut(2)
 $('plate').hidden=three;$('canvas').hidden=!three;$('reset').hidden=!three
 const m=D.models[version]
 $('get').href='/roof-'+version+'.glb?t='+D.built;$('get').download='示例项目-074-屋面-'+(version?'约束':'交会')+'-'+D.built+'.glb'
 $('med').innerHTML=m.median.toFixed(2)+' <i>px</i>';$('p95').innerHTML=m.p95.toFixed(2)+' <i>px</i>'
 const z=m.xyz
 const slope=(a,b)=>Math.abs((z[a][2]-z[b][2])/Math.hypot(z[a][0]-z[b][0],z[a][1]-z[b][1]))*100
 const avg=(a,b)=>((slope(0,a)+slope(1,b))/2).toFixed(1)
 $('measure').textContent='估算坡度　前坡 '+avg(2,3)+'%　后坡 '+avg(5,4)+'%'
 $('recap').textContent='沿用相机与标注 · 拟合及导出 '+D.total.toFixed(2)+' 秒'
 $('lines').hidden=false
 if(!three){window.viewer.pause();return photo()}
 $('tag').textContent='双坡屋面　/　局部坐标'
 $('cue').textContent='●　边界';$('other').textContent='━　屋脊';$('pose').textContent='左键旋转 · 右键平移 · 滚轮缩放 · 双击聚焦'
 if(site){$('tag').textContent='试建实景 · 加载中…';$('cue').textContent='绿色 · 拟合边界';$('other').textContent='橙色 · 屋脊'}
 const job=archive,tool=openTool;openTool=undefined
 window.viewer.show(version,D,show,site,tool,job,reviewContext()).then(ok=>{if(!ok||!site)return
  $('facadePresets').hidden=job?.id!=='rebuilt'
  $('tag').textContent=job?.id==='rebuilt'?'61 张重建 · 含推定':job?.id==='raw'?'61 张 · 本轮原始网格':job?.id==='candidate'?'61 张试修 · 非实测':job?'本机回传 · '+job.id.slice(0,8)+' / 标线待核':'实景 · 16 张　/　标线 · 61 张'}).catch(e=>{console.error(e);$('tag').textContent='三维加载失败，请检查模型与坐标'})
}
for(const el of all('[data-open]'))el.onclick=()=>{
 if(three&&!site){
  const note=window.viewer.leaveMessage()
  if(!confirm((note?note+'\n':'')+'阴影初筛使用 16 张试建网格与 61 张拟合标线。切换到试建模型吗？'))return
 }
 three=site=true;openTool=el.dataset.open;render()
}
function init(d){
 D=d;$('nav').hidden=false;$('gate').hidden=true;$('main').hidden=false;$('logout').hidden=direct
 if(d.empty){
  $('main').classList.add('emptyProject')
  $('localPicker').textContent='打开本机选图 ↗'
  go(location.hash==='#results'?'products':location.hash==='#precision'?'jobs':'project')
  return
 }
 for(const k of ['45','09','39','61','02','56','20','14','08','06','13'])thumb('strip',k)
 const sum=k=>Object.values(D[k]).reduce((x,y)=>x+y,0)
 for(const k of ['prior','current']){
 $('perf').innerHTML+='<div>'+(k==='prior'?'上次':'本轮')+'<span><i style="width:'+100*sum(k)/sum('prior')+'%;background:'+(k==='prior'?'#6e819a':'#65e2c2')+'"></i></span>'+sum(k).toFixed(1)+' 秒</div>'}
 if(location.hash==='#results'){manualTarget=true;go('products')}
 else if(location.hash==='#precision'){manualTarget=true;target(false);go('jobs')}
 else if(['#rebuilt','#raw'].includes(location.hash))showFixed(location.hash.slice(1))
 else if(location.hash==='#candidate')showFixed()
  else go(location.hash==='#review'?'review':'project')
 if(direct)api('/device/status').then(d=>{
   if(!manualTarget&&d.remembered){target(true);drawPC(d.node,d.engine,true)}
 }).catch(()=>{})
}
function showFixed(id='candidate'){
 if(archive?.id!==id&&!canSwitch())return
 show=id!=='rebuilt';$('lines').textContent=show?'隐藏标线':'显示标线'
 archive={id,mode:'full'};three=site=true;go('review')
}
$('rebuilt').onclick=()=>showFixed('rebuilt')
for(const [index,b] of all('[data-angle]').entries()){
 b.title=b.textContent+' · 快捷键 '+(index+1)
 b.onclick=()=>{
 for(const a of all('[data-angle]'))a.setAttribute('aria-pressed',String(b===a))
 window.viewer.facade(b.dataset.angle)
 }
}
$('fixed').onclick=()=>showFixed()
$('taskReview').onclick=()=>go('review')
async function openProject(){
 try{
 const session=await api('/session')
 direct=!!session.direct
 if(session.ok){if(direct)$('authForm').remove();init(await api('/report'));return}
 $('opening').hidden=true
 $('gate').append($('authForm').content.cloneNode(true))
 $('login').onsubmit=async e=>{
 e.preventDefault();$('err').textContent='正在核验项目权限…'
 try{await api('/login',{username:$('user').value,password:$('pass').value});$('pass').value='';init(await api('/report'))}catch(ex){$('err').textContent=ex.message}
}
 }catch(e){
 const retry=document.createElement('button');retry.textContent='重新打开';retry.onclick=()=>location.reload()
 $('opening').replaceChildren('项目暂时无法打开　',retry)
 }
}
$('logout').onclick=async()=>{await api('/logout',{});location.reload()}
for(const b of all('#nav button'))b.onclick=()=>go(b.dataset.tab)
window.addEventListener('hashchange',()=>{
 if(!D)return
 if(location.hash==='#results'&&tab!=='products')go('products')
 else if(location.hash==='#precision'){manualTarget=true;target(false);go('jobs')}
 else if(location.hash==='#review')go('review')
 else if(!location.hash||location.hash==='#project')go('project')
})
for(const b of all('#mode button'))b.onclick=()=>{
 if(b.classList.contains('sel')){if(three&&$('toolrow').hidden)render();return}
 if(!canSwitch())return
 archive=null;site=b.dataset.m==='site';three=b.dataset.m!=='photo';render()
}
for(const b of all('#version button'))b.onclick=()=>{
 if(version===+b.dataset.v||!canSwitch())return
 version=+b.dataset.v;render()
}
$('lines').onclick=()=>{show=!show;$('lines').textContent=show?'隐藏标线':'显示标线';if(three)window.viewer.toggle(show);else photo()}
$('reset').onclick=()=>{for(const a of all('[data-angle]'))a.removeAttribute('aria-pressed');window.viewer.home()}
$('solve').onclick=async()=>{
 const el=$('solve')
 if(el.disabled)return
 const note=window.viewer.leaveMessage()
 if(!confirm('确认在 NAS 重新拟合示例项目 074 屋面？\n将用既有相机与标注更新逐点交会、坡面约束两版屋面 GLB 和报告。主楼与周边 0.7.3 保持不变。\n'+(note?note+'\n':'')+'新版本不沿用旧测点，重要量测请先取消并导出。'))return
 el.disabled=true;el.textContent='拟合中…'
 $('review').inert=true;$('nav').inert=true
 try{D=await api('/solve',{});render();$('recap').textContent='已更新 · '+$('recap').textContent}catch(e){$('recap').textContent=e.message}
 finally{$('review').inert=false;$('nav').inert=false;el.disabled=false;el.textContent='重新拟合';el.focus({preventScroll:true})}
}
let pending=false
async function sync(){
 if(pending)return;pending=true
 try{
 const r=await api('/tasks');$('queue').replaceChildren()
 for(const x of r.tasks){
 const el=document.createElement('div');el.className='job'
 const status=({10:'排队中',20:'计算中',30:'处理失败',40:'计算完成',50:'已取消'})[x.status]||'准备中'
 const pr=Math.round((x.running_progress||0)*100)
 const what=x.name===r.profiles.trial?'多视角试建':x.name===r.profiles.full?'全量重建':'原试建记录'
 const addr='http://'+location.hostname+':18486/3d/project/1/task/'+encodeURIComponent(x.id)+'/'
 el.innerHTML='<b>'+what+' · '+Number(x.images_count)+' 张</b><div class="sp"></div><small>'+(x.processing_time>0?Math.round(x.processing_time/1000)+' 秒':'导入成果')+'</small>'+status+(x.status===20?'<progress max="100" value="'+pr+'"></progress>'+pr+'%':'')+(x.status===40?'<a href="'+addr+'" target="_blank" rel="noopener">WebODM 后台 ↗</a>':'')
 $('queue').append(el)
 }
 $('state').textContent=r.job.status||'任务页每 10 秒更新一次。完成后请打开模型核验。'
 }catch(e){$('state').textContent=e.message}finally{pending=false}
}
$('sync').onclick=sync
setInterval(()=>{if(tab==='jobs'&&!D.empty&&!document.hidden)sync()},10000)
for(const mode of ['trial','full'])$(mode).onclick=async()=>{
 if(win||$(mode).disabled||!confirm('确认使用 NAS 上的 WebODM 原有中档流程，提交示例项目 074 的 '+(mode==='trial'?16:61)+' 张航片？\n独立于主楼与周边五档设置，相同任务将复用。'))return
 $('trial').disabled=$('full').disabled=true
 try{await api('/submit',{mode});await sync()}catch(e){$('state').textContent=e.message}
 finally{$('trial').disabled=$('full').disabled=false}
}
window.addEventListener('DOMContentLoaded',openProject,{once:true})
function cut(i){
 choose('cut','cut',i)
 let pts=D.sections[i].filter(p=>p[3]!==null).sort((a,b)=>dist(a)-dist(b))
 function dist(p){return p[0]==='back'?-p[1]:p[1]}
 const path=(idx,color)=>'<polyline points="'+pts.map(p=>[280+dist(p)*11,44-(p[idx]-20)*10].join(',')).join(' ')+'" fill="none" stroke="'+color+'" stroke-width="2.5"/>'
 const max=Math.max(...pts.map(p=>Math.abs(p[2]-p[3])))
 $('chart').innerHTML='<path d="M18 44H622M280 10V92" stroke="#425770"/>'+path(3,'#ebb767')+path(2,'#65e2c2')+'<g fill="#b2c2d3" font-size="13"><text x="28" y="103">后坡</text><text x="269" y="103">屋脊</text><text x="559" y="103">前坡</text></g>'
 $('diff').classList.toggle('flagged',max>1)
 $('diff').textContent='青色为拟合，金色为实景。此截面最大高差约 '+max.toFixed(1)+' m，仅表示两版差异。'
}
for(const el of all('#cut button'))el.onclick=()=>cut(+el.dataset.cut)
let manualTarget=false,win=false,checking=false,deadline=0,submitting=false
function browser(){
 const ua=navigator.userAgent, platform=/Windows/i.test(ua)?'Windows':/Android/.test(ua)?'Android':/iPad|iPhone/.test(ua)?'iOS':/Mac/.test(ua)?'macOS':/Linux/.test(ua)?'Linux':'未知系统'
 const flags=[platform]
 if(navigator.hardwareConcurrency)flags.push(navigator.hardwareConcurrency+' 个浏览器可用逻辑线程')
 if(navigator.deviceMemory)flags.push('内存估计 '+navigator.deviceMemory+' GiB')
 try{const gl=document.createElement('canvas').getContext('webgl'),ext=gl?.getExtension('WEBGL_debug_renderer_info')
 if(ext)flags.push('图形设备 '+gl.getParameter(ext.UNMASKED_RENDERER_WEBGL));gl?.getExtension('WEBGL_lose_context')?.loseContext()}catch{}
 $('browserHw').textContent='当前浏览器　'+flags.join('　·　')
}
browser()
function target(local){
 win=local;updateContext();$('surveySetup').hidden=win;if(!win)refreshSurvey();$('nasSubmit').hidden=win||D.empty;$('winSetup').hidden=!win
 window.showTaskSetup?.()
 $('toWin').setAttribute('aria-pressed',String(win));$('toNas').setAttribute('aria-pressed',String(!win))
 $('toWin').classList.toggle('sel',win);$('toNas').classList.toggle('sel',!win)
 devices()
}
$('toWin').onclick=()=>{manualTarget=true;target(true)}
$('toNas').onclick=()=>{manualTarget=true;target(false)}
$('forget').onclick=async()=>{
 if(!confirm('解除这台电脑的配对？再次连接需要新的配对码，已建模型会保留。'))return
 try{await api('/device/forget',{});deadline=0;$('pairBox').hidden=true;devices()}
 catch(e){$('hint').textContent=e.message}
}
$('pair').onclick=async()=>{
 try{
 const d=await api('/device/code',{})
 $('pairCode').textContent=d.code;deadline=Date.now()+300000
 $('pairBox').hidden=false;tick()
 }catch(e){$('hint').textContent=e.message}
}
function tick(){
 if(!deadline)return
 const sec=Math.ceil((deadline-Date.now())/1000)
 $('expires').textContent=sec>0?'一次有效 · 剩余 '+sec+' 秒':'已过期，请重新获取'
 if(sec<=0){$('pairCode').textContent='';deadline=0}
}
function downloadLink(id){
 const a=document.createElement('a');a.href='/device/'+id+'.glb';a.download='示例项目-'+id+'.glb';a.textContent='下载 GLB';return a
}
function showWindowsMemory(info,online){
 const panel=$('winMemory')
 if(!panel)return
 const values=panel.querySelectorAll('strong')
 const format=n=>Number(n).toLocaleString('zh-CN')+' MiB'
 const legacy=String(info?.memory||'').match(/(\d+) GiB(?: · 空闲 ([\d.]+) GiB)?/)
 const available=info?.availableMiB
 const total=info?.totalMiB
 values[0].textContent=!online?'等待连接':total?format(total):legacy?'约 '+legacy[1]+' GiB':'未读取'
 values[1].textContent=!online?'等待连接':available?format(available):legacy?.[2]?'约 '+legacy[2]+' GiB':'未读取'
 values[2].textContent=!online?'等待连接':info?.cuda||'未读取'
}
function drawPC(n,ready,remembered){
 const info=n?.info,j=n?.job,online=n?.online,busy=['waiting','busy','upload'].includes(j?.phase)
 showWindowsMemory(info,online)
 if(online&&remembered){deadline=0;$('pairBox').hidden=true;$('pairCode').textContent=''}
 $('hwBadge').textContent='Windows · '+(online?'已配对 · 在线':remembered?'已记住 · 离线':n?'计算端离线':'未配对')
 $('intro').hidden=!!remembered
 $('trusted').hidden=!remembered
 $('forget').disabled=!!(busy&&online)
 $('nodeInfo').hidden=!info
 $('facts').replaceChildren()
 if(info)for(const [label,value] of [['处理器',[info.cpu,info.threads&&info.threads+' 线程'].filter(Boolean).join(' · ')],['系统',info.os],['显卡',info.gpu],['工作盘剩余',info.disk],['计算环境',info.docker],['默认任务上限',info.limit]]){
 const box=document.createElement('div'),s=document.createElement('small')
 s.textContent=label;box.append(s,value||'待回传');$('facts').append(box)
 }
 $('hint').textContent=!ready?'离线引擎包未就绪':remembered&&!online?'已记住，请打开计算端并连接私网，程序会自动重连。':!n?'等待配对 · 打开计算端后输入配对码':!online?'计算端已离线，请核对本机窗口后重新配对':!info?.ready?'环境检查未通过，请检查内存和磁盘空间':busy?'任务正在执行':remembered?'本机已连接 · 提交任务时会复查显存和可用内存':'临时连接 · 下载 0.7.3 并首次配对可记住本机'
 if(online&&info?.build!=='0.7.3')$('hint').textContent='更新至 0.7.3 可实时查看本机内存。退出旧版后启动新版计算端。'
 lastDevice=info
 showProfile()
 $('pcJob').hidden=!j
 if(j){
 $('pcJob').textContent=(j.mode==='trial'?'16':'61')+' 张　·　'+j.message+'　'+[j.config?'实际参数 · '+j.config:'实际参数待回传',j.accel?'特征 / 稠密 • '+j.accel:''].filter(Boolean).join('　')
 if(j.phase==='done')$('pcJob').append(downloadLink(j.id))
 }
 for(const k of ['localTrial','localFull'])$(k).disabled=!!(submitting||busy||!online||!info?.ready||!ready)
}
async function devices(){
 if(checking||!D||tab!=='jobs')return
 checking=true
 try{
 const d=await api('/device/status')
 drawPC(d.node,d.engine,d.remembered)
 d.history=(d.history||[]).filter(j=>j.mode==='full').slice(0,1)
 if(d.history.length){
 const signature=JSON.stringify(d.history)
 if($('localArchive').dataset.history===signature)return
 $('localArchive').dataset.history=signature
 const a=document.createElement('article'),title=document.createElement('div');title.className='bar';title.textContent='本项目已回传模型';a.append(title)
 for(const j of d.history){
 const row=document.createElement('div');row.className='inner row'
 const s=document.createElement('span');s.textContent=(j.mode==='trial'?16:61)+' 张 · '+new Date(j.finished*1000).toLocaleString('zh-CN')+' · '+(j.bytes/1048576).toFixed(1)+' MiB'+(j.config?' · '+j.config:'')+(j.accel?' · '+j.accel:'')
 const open=document.createElement('button')
 open.textContent='打开分析'
 open.onclick=()=>openArchive(j)
 row.className='inner jobfile'
 if(j.native){open.textContent='查看全部成果';open.onclick=()=>{window.products.pick(j.id);go('products');window.openNativeResults?.();window.scrollTo(0,0)}}
 row.append(s,open,downloadLink(j.id));a.append(row)
 }
 $('localArchive').replaceChildren(a);$('localArchive').hidden=false
 }else{
  $('localArchive').hidden=true
  delete $('localArchive').dataset.history
 }
 }catch(e){showWindowsMemory(null,false);$('hwBadge').textContent='Windows · 状态获取失败';$('hint').textContent=e.message;$('localFull').disabled=$('localTrial').disabled=true}
 finally{checking=false}
}
async function local(mode){
 const trial=mode==='trial'
 const forecast=lastDevice?.[strategy+(trial?'16':'')]
 if(!win||submitting||$(trial?'localTrial':'localFull').disabled)return
 if(!confirm('确认在已配对的 Windows 电脑处理示例项目 074 的 '+(trial?16:61)+' 张照片并回传成果？\n请求策略 · '+requestedPlan()+'\n预计参数 · '+(forecast||'由计算端评估')+'\n资源不足时可能降档，实际以计算端回传为准。'))return
 submitting=true;$('localTrial').disabled=$('localFull').disabled=true
 try{await api('/device/start',{mode,strategy})}catch(e){$('hint').textContent=e.message}finally{submitting=false;devices()}
}
$('localTrial').onclick=()=>local('trial');$('localFull').onclick=()=>local('full')
setInterval(()=>{tick();if(tab==='jobs'&&!document.hidden&&(win||$('hwBadge').textContent.includes('在线')))devices()},2500)
$('exeHash').textContent='请核对本地构建时输出的 SHA-256'

let strategy='auto',lastDevice=null
function requestedPlan(){return document.querySelector('#strategy .sel').textContent}
function showProfile(){
 if(lastDevice?.ready&&lastDevice.version!=='0.7'){
 $('proposal').textContent='当前计算端仅支持旧参数。请下载 0.7 版重新配对后再启用智能匹配与显卡加速。'
 return
 }
 const forecast=lastDevice?.[strategy]
 $('proposal').textContent=['请求策略 · '+requestedPlan(),'61 张推荐 · '+(lastDevice?.auto||'等待计算端评估'),
  forecast?'61 张预计 · '+forecast:'',lastDevice?.[strategy+'16']?'16 张预计 · '+lastDevice[strategy+'16']:'',
  '资源不足时可能降档，实际参数以任务回传为准。'].filter(Boolean).join('\n')
}
for(const el of all('#strategy button'))el.onclick=()=>{strategy=el.dataset.plan;choose('strategy','plan',strategy);showProfile()}
