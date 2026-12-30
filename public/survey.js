'use strict'
// Selection here is scoped to NAS jobs. It cannot change the model in the review tab.
const surveyKey='photo-model.survey.level.v1'
const flightSelect=document.createElement('select')
flightSelect.id='flightSelect'
flightSelect.setAttribute('aria-label','NAS 项目及航次')
const flightHead=document.createElement('div')
flightHead.className='flightHead'
const flightMeta=document.createElement('span')
const sourceLabel=document.createElement('label')
sourceLabel.htmlFor=flightSelect.id
sourceLabel.textContent='计算对象'
flightHead.append(sourceLabel,flightSelect,flightMeta)
const flightScope=document.createElement('p')
flightScope.id='flightScope'
const memoryLine=document.createElement('div')
memoryLine.id='surveyMemory'
const budgetLine=document.createElement('p')
budgetLine.id='surveyBudget'
$('surveyLevels').before(flightHead,flightScope)
$('surveySpec').after(memoryLine,budgetLine)
let surveyGeneration=0,surveyLevel=2,surveyState=null,surveyPending=false,surveyChecking=false,notice=''
const surveyLabels={waiting_memory:'等待内存释放',queued:'排队中',verify:'核验原片',features:'提取特征',match:'匹配照片',map:'相机解算',stereo:'生成点云',subject:'重建主楼',terrain:'地表和邻楼',texture:'生成贴图',export:'导出场景',validate:'校验成果',done:'完成'}
const runNames={queued:'排队中',running:'计算中',cancelling:'正在取消',cancelled:'已取消',failed:'未完成',interrupted:'已中断',done:'已完成'}
const selectedFlight=()=>surveyState?.flights.find(f=>f.id===flightSelect.value)
const levelKey=()=>flightSelect.value==='lt074'?surveyKey:surveyKey+'.'+flightSelect.value
function preferredLevel(){
 try{const n=localStorage.getItem(levelKey());if(n!==null&&/^[0-4]$/.test(n))return +n}catch{}
 return 2
}
function pickSurvey(i){
 if(!surveyState?.levels[i])return
 surveyLevel=i;notice=''
 try{localStorage.setItem(levelKey(),String(i))}catch{}
 showSurvey()
}
// The counter belongs to the current stage. Stage times vary substantially by flight.
const activeStates=['queued','running','cancelling']
const stageOrder=['verify','features','match','map','stereo','subject','terrain','texture','export','validate']
const progressPanel=document.createElement('section')
progressPanel.id='taskProgress'
progressPanel.hidden=true
progressPanel.setAttribute('aria-label','NAS 建模进度')
progressPanel.innerHTML=`<div class="taskProgressTitle"><b>建模进度</b><span id="taskClock"></span></div>
 <div id="taskProjectName"></div><div id="taskDescription"></div>
 <div id="overallMeter" hidden>
 <div class="taskProgressTitle"><span>整体进度估算</span><strong id="overallPercent"></strong></div>
 <progress id="overallBar" max="100" aria-label="整体建模进度估算"></progress>
 <div id="remainingTime"></div><small id="timeRange"></small>
 </div>
 <div id="stageMeter" hidden><div class="taskProgressTitle"><span id="stageCount"></span><strong id="stagePercent"></strong></div>
 <progress id="stageBar" aria-label="当前阶段进度"></progress></div>
 <ol id="taskSteps"></ol><button id="showTask" hidden>查看此任务</button>`
$('taskInfo').prepend(progressPanel)
const navProgress=document.createElement('span')
navProgress.id='navProgress'
navProgress.hidden=true
document.querySelector('#nav [data-tab="jobs"]').append(navProgress)
const durationText=seconds=>{
 const minutes=Math.max(1,Math.round(seconds/60))
 return minutes<60?minutes+' 分钟':Math.floor(minutes/60)+' 小时'+(minutes%60?' '+minutes%60+' 分':'')
}
const clockText=seconds=>{
 const n=Math.max(0,Math.floor(seconds))
 return (n>=3600?Math.floor(n/3600)+' 小时 ':'')+Math.floor(n/60)%60+' 分 '+n%60+' 秒'
}
function progressModel(item,flight){
 const steps=stageOrder.filter(key=>key!=='subject'||flight.id==='lt074')
 const completed=new Set(item.completed||[])
 const running=item.status==='running'&&!completed.has(item.stage)
 const match=running&&String(item.detail||'').match(/^(\d+)\s*\/\s*(\d+)$/)
 const count=match&&Number(match[1]),total=match&&Number(match[2])
 const measured=total>0&&count<=total&&['verify','features','stereo','match'].includes(item.stage)
 const title=item.status==='done'?'建模完成':item.status==='queued'&&item.stage==='waiting_memory'?'等待内存':
  running?surveyLabels[item.stage]:item.status==='running'?'正在切换阶段':runNames[item.status]
 return {steps,completed,running,measured,count,total,title}
}
function showProgress(){
 const state=surveyState
 const active=state.jobs.find(j=>activeStates.includes(j.status))
 const item=active||state.jobs.find(j=>j.flight===flightSelect.value)
 const flight=state.flights.find(f=>f.id===item?.flight)
 navProgress.hidden=!active
 progressPanel.hidden=!item||!flight||win
 if(!item||!flight)return
 const phase=progressModel(item,flight)
 const {steps,completed,running,measured,count,total,title}=phase
 const fresh=state.online||!active
 const percent=measured?Math.floor(100*count/total):null
 navProgress.textContent=!fresh?'连接中':item.forecast?'整体约 '+item.forecast.percent+'%':measured?title+' '+count+'/'+total:title
 const project=flight.project.replace(/^DJI_\d+_\d+_/,'')
 const profile=state.levels[item.level]
 $('taskProjectName').textContent=project+' · '+flight.count+' 张'
 $('taskClock').textContent=clockText((item.elapsed||0)+(item.previous||0))
 const currentStep=steps.indexOf(item.stage)+1
 const stepText=running&&currentStep?'第 '+currentStep+' / '+steps.length+' 步 · ':''
 $('taskDescription').textContent=stepText+(fresh?title:'连接中断 · 上次进度 '+title)+' · '+profile.name+(item.threads?' · '+item.threads+' 线程':'')
 if(running&&item.stage==='map'&&item.work?.count)$('taskDescription').textContent+=' · 已登记 '+item.work.count+' 张'
 const forecast=item.forecast
 const finished=item.status==='done'
 $('overallMeter').hidden=!forecast&&!finished
 if(forecast||finished){
  const percent=finished?100:forecast.percent
  $('overallBar').value=percent
  $('overallPercent').textContent=percent+'%'
  $('remainingTime').textContent=finished?'已完成':!fresh?'等待连接后更新':('预计剩余 '+durationText(forecast.seconds))
  $('timeRange').textContent=finished||!fresh?'':'约 '+durationText(forecast.low)+' 至 '+durationText(forecast.high)
 }
 $('stageMeter').hidden=!measured
 if(measured){
  const unit=item.work?.unit||(item.stage==='stereo'?'组':'张')
  $('stageCount').textContent=item.stage==='match'?'已匹配 '+count+' / '+total+' 批':'本阶段 '+count+' / '+total+' '+unit
  $('stagePercent').textContent=percent+'%'
  $('stageBar').max=total
  $('stageBar').value=count
 }
 const list=$('taskSteps')
 const key=JSON.stringify([item.status,item.stage,item.flight,item.completed])
 if(list.dataset.key!==key){
  list.dataset.key=key
  list.replaceChildren()
  for(const step of steps){
   const entry=document.createElement('li')
   const done=item.status==='done'||completed.has(step)
   const current=step===item.stage&&!done&&running
   entry.className=done?'done':current?'current':''
   entry.textContent=surveyLabels[step]
   if(current)entry.setAttribute('aria-current','step')
   const mark=document.createElement('small')
   mark.textContent=done?'已完成':current?'进行中':step===item.stage&&!active?runNames[item.status]:'待处理'
   entry.append(mark)
   list.append(entry)
  }
 }
 const jump=$('showTask')
 jump.hidden=flightSelect.value===item.flight
 jump.onclick=()=>{
  flightSelect.value=item.flight
  flightSelect.onchange()
  $('surveyHistory').scrollIntoView({block:'nearest'})
 }
}
const modelsPanel=document.createElement('section')
modelsPanel.id='modelsPanel'
modelsPanel.innerHTML=`<label for="modelChoice">最终模型</label>
 <select id="modelChoice" aria-label="选择已完成模型"></select>
 <div class="modelLinks"><a id="openModel" target="_blank" rel="noopener">打开模型 ↗</a><button id="modelSun">阴影分析</button><a id="downloadModel" download>下载 GLB</a></div>
 <details id="modelLocation"><summary>NAS 保存位置</summary><code id="modelFolder"></code><button id="copyFolder">复制文件夹路径</button></details>`
$('taskInfo').append(modelsPanel)
const projectFolder='data'
const jobFolder=item=>projectFolder+'/scenes/'+item.flight+'/'+item.id
function listSceneModels(state){
 // A new run supersedes older runs only after it has completed successfully.
 const latest=new Map()
 for(const job of state.jobs){
  const previous=latest.get(job.flight)
  if(job.status==='done'&&(!previous||previous.start<job.start))latest.set(job.flight,job)
 }
 const outputs=[...latest.values()].map(job=>{
  const variants=(state.revisions||[]).filter(r=>r.source===job.id&&r.flight===job.flight&&r.status==='done')
  return variants.sort((a,b)=>b.start-a.start)[0]||job
 })
 const models=outputs.sort((a,b)=>b.start-a.start).map(j=>{
  const flight=state.flights.find(f=>f.id===j.flight)
  const name=cleanProject(flight?.project||j.flight)
  const title=name+' · '+(flight?.flight||j.flight)+' · 最终模型'
  return {id:j.id,job:j,count:flight?.count,title,folder:jobFolder(j),
   url:'/environment#run-'+j.flight+'-'+j.id,file:'/device/survey/'+j.flight+'/'+j.id+'/scene.glb'}
 })
 if(!latest.has('lt074')&&state.flights.some(f=>f.id==='lt074')){
  models.push({id:'standard',title:'示例项目 · 074 · 最终模型',folder:projectFolder+'/checks/v073/build',url:'/environment',file:'/device/scene.glb'})
 }
 return models
}
function showModels(){
 const flight=selectedFlight()?.id
 const models=listSceneModels(surveyState).filter(m=>m.job?m.job.flight===flight:flight==='lt074')
 modelsPanel.hidden=!models.length
 const choice=$('modelChoice')
 const key=JSON.stringify(models)
 if(choice.dataset.options===key)return
 const previous=choice.value
 choice.dataset.options=key
 choice.replaceChildren(...models.map(m=>new Option(m.title,m.id)))
 if(!models.length)return
 if(previous&&models.some(m=>m.id===previous))choice.value=previous
 choice.onchange=()=>{
  const selected=models.find(m=>m.id===choice.value)
  $('openModel').href=selected.url
  $('modelSun').onclick=()=>{sceneSelection=selected.id;launchTool='sun';go('products')}
  $('openModel').onclick=event=>{
   if(event.ctrlKey||event.metaKey||event.shiftKey)return
   event.preventDefault()
   sceneSelection=selected.id
   go('products')
  }
  $('downloadModel').href=selected.file
  $('downloadModel').download=selected.title+'-scene.glb'
  $('modelFolder').textContent=selected.folder
  $('copyFolder').textContent='复制文件夹路径'
 }
 choice.onchange()
}
// Reuse the standalone scene viewer in the results tab. Keep the native report
// viewer available for Windows jobs, which have different artifacts and controls.
let sceneModels=[],sceneSelection='',libraryGeneration=0,launchTool=''
function selectScene(){
 const choice=$('sceneChoice')
 const model=sceneModels.find(m=>m.id===choice.value)
 if(!model)return
 sceneSelection=model.id
 $('sceneDownload').hidden=$('sceneFull').hidden=false
 $('sceneReview').hidden=$('sceneSun').hidden=false
 $('sceneAnnotated').hidden=!!model.job&&model.job.flight!=='lt074'
 $('sceneDownload').href=model.file
 $('sceneDownload').download=model.title+'-scene.glb'
 $('sceneFull').href=model.url
 for(const [id,file] of [['sceneCloud','points.ply'],['sceneReport','progress.json']]){
  const a=$(id)
  a.hidden=!model.job
  if(model.job){
   a.href=model.file.replace('scene.glb',file)
   a.download=model.title+'-'+file
  }
 }
 const frame=document.createElement('iframe')
 frame.title=model.title+' · 三维预览'
 frame.allow='fullscreen'
 frame.src=toolURL(model.url,launchTool)
 launchTool=''
 frame.onload=()=>{
  const doc=frame.contentDocument
  if(!doc)return
  doc.documentElement.classList.add('embedded')
  for(const [button,id] of [['sceneSun','sunToggle'],['sceneReview','rvToggle']]){
   const control=doc.getElementById(id)
   if(!control)continue
   const sync=()=>$(button).setAttribute('aria-pressed',control.getAttribute('aria-pressed'))
   new MutationObserver(sync).observe(control,{attributes:true,attributeFilter:['aria-pressed']})
   sync()
  }
 }
 $('scenePreview').replaceChildren(frame)
 updateContext()
}
$('sceneChoice').onchange=selectScene
$('sceneAnnotated').onclick=()=>go('review')
function toolURL(url,tool){
 return tool?url.replace('/environment','/environment?'+tool+'=1'):url
}
function activateTool(tool,id){
 const frame=$('scenePreview').querySelector('iframe')
 if(!frame)return
 const button=frame.contentDocument?.getElementById(id)
 if(button&&!button.disabled){
  if(button.getAttribute('aria-pressed')==='false')button.click()
 }else if(!frame.src.includes('?'+tool+'=1')){
  frame.src=toolURL(sceneModels.find(m=>m.id===sceneSelection).url,tool)
 }
}
$('sceneReview').onclick=()=>activateTool('review','rvToggle')
$('sceneSun').onclick=()=>activateTool('sun','sunToggle')
function nativeTool(tool){
 const id=$('runs').value
 if(/^[a-f0-9]{24}$/.test(id))window.open('/environment?'+tool+'=1#native-'+id,'_blank','noopener')
}
$('nativeReview').onclick=()=>nativeTool('review')
$('nativeSun').onclick=()=>nativeTool('sun')
function updateNativeTools(){
 $('nativeReview').hidden=$('nativeSun').hidden=!/^[a-f0-9]{24}$/.test($('runs').value)
}
$('runs').addEventListener('change',updateNativeTools)
window.openNativeResults=()=>{
 ++libraryGeneration
 $('legacyResults').hidden=false
 $('sceneLibrary').hidden=true
 $('returnScene').hidden=false
 window.products.start(api,openArchive).then(updateNativeTools)
 updateContext()
}
$('nativeResults').onclick=window.openNativeResults
$('returnScene').onclick=()=>window.openProductLibrary(true)
window.openProductLibrary=async(force=false)=>{
 const generation=++libraryGeneration
 $('legacyResults').hidden=true
 $('sceneLibrary').hidden=false
 $('sceneChoice').replaceChildren()
 $('sceneReview').hidden=$('sceneSun').hidden=$('sceneAnnotated').hidden=true
 $('scenePreview').textContent='正在读取已完成模型…'
 try{
  const state=await api('/device/survey')
  if(generation!==libraryGeneration||tab!=='products')return
  sceneModels=listSceneModels(state)
  if(!D.empty&&!force&&!state.jobs.some(j=>j.status==='done')&&!sceneSelection){
   window.openNativeResults()
   return
  }
  const choice=$('sceneChoice')
  choice.replaceChildren(...sceneModels.map(m=>new Option(m.title,m.id)))
  if(sceneSelection&&!sceneModels.some(m=>m.id===sceneSelection)){
   const flight=[...state.jobs,...(state.revisions||[])].find(j=>j.id===sceneSelection||j.supersedes===sceneSelection)?.flight
   sceneSelection=sceneModels.find(m=>m.job?.flight===flight)?.id||sceneSelection
  }
  if(!sceneModels.length||sceneSelection&&!sceneModels.some(m=>m.id===sceneSelection)){
   choice.selectedIndex=-1
   $('scenePreview').textContent=sceneModels.length?'该模型暂时不可用，请选择其他版本。':'暂无已完成模型，请先新建任务。'
   for(const id of ['sceneDownload','sceneCloud','sceneReport','sceneFull'])$(id).hidden=true
   return
  }
  if(sceneSelection)choice.value=sceneSelection
  selectScene()
 }catch{
  if(generation!==libraryGeneration)return
  $('scenePreview').textContent='成果列表读取失败，请重新打开重建成果。'
 }
}
$('copyFolder').onclick=async()=>{
 const code=$('modelFolder')
 try{
  if(navigator.clipboard?.writeText)await navigator.clipboard.writeText(code.textContent)
  else{
   const range=document.createRange()
   range.selectNodeContents(code)
   const selection=window.getSelection()
   selection.removeAllRanges();selection.addRange(range)
   if(!document.execCommand('copy'))throw Error('copy failed')
   selection.removeAllRanges()
  }
  $('copyFolder').textContent='已复制'
 }catch{
  const range=document.createRange()
  range.selectNodeContents(code)
  const selection=window.getSelection()
  selection.removeAllRanges();selection.addRange(range)
  $('copyFolder').textContent='路径已选中，请按复制快捷键'
 }
}
async function libraryRequest(path,body){
 const get=()=>fetch('/device/library'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})
 let response=await get()
 if(response.status===401&&direct){await api('/session');response=await get()}
 const result=await response.json()
 if(!response.ok)throw Error(result.error||'NAS 目录读取失败')
 return result
}
// One row per flight. Equal project names can still refer to independent photo sets.
const cleanProject=name=>name.replace(/^DJI_\d+_\d+_/,'')
const overviewSearch=$('projectSearch')
let overviewFolders=null,folderRequest=0,blankTask=false
function taskFor(id=''){
 if(surveyPending)return
 manualTarget=true
 blankTask=!id
 flightSelect.value=id
 flightSelect.onchange()
 target(false)
 go('jobs')
 flightSelect.focus({preventScroll:true})
}
$('newTask').onclick=()=>taskFor()
function overviewButton(label,action,primary=false){
 const button=document.createElement('button')
 button.textContent=label
 if(primary)button.className='openProject'
 button.onclick=action
 return button
}
function overviewRow(title,subtitle,count){
 const row=document.createElement('div')
 row.className='overviewRow'
 const name=document.createElement('div')
 name.className='overviewName'
 const heading=document.createElement('b')
 heading.textContent=title
 name.append(heading)
 if(subtitle){
  const sub=document.createElement('small')
  sub.textContent=subtitle
  sub.title=subtitle
  name.append(sub)
 }
 const size=document.createElement('span')
 size.className='overviewCount'
 size.textContent=count+' 张照片'
 row.append(name,size)
 return row
}
function showOverview(){
 if(tab!=='project')return
 const term=overviewSearch.value.trim().toLowerCase()
 const matches=fields=>fields.some(text=>text.toLowerCase().includes(term))
 const state=surveyState
 if(state){
  const models=listSceneModels(state)
  const rows=state.flights.filter(f=>matches([f.project,f.flight])).map(f=>{
   const model=models.find(m=>m.job?.flight===f.id||(f.id==='lt074'&&m.id==='standard'))
   const active=state.jobs.find(j=>j.flight===f.id&&activeStates.includes(j.status))
   const subtitle=f.nas||f.imported?f.flight:'航次 '+f.flight
   const row=overviewRow(cleanProject(f.project),subtitle,f.count)
   row.dataset.flight=f.id
   const cover=document.createElement('img')
   cover.className='projectCover';cover.alt='';cover.loading='lazy'
   if(f.buildable)cover.src=f.id==='lt074'?'/photo/09':'/device/survey/'+f.id+'/cover.jpg'
   cover.onerror=()=>cover.remove()
   row.prepend(cover)
   const status=document.createElement('span')
   status.className='overviewState'
   status.textContent=active?runNames[active.status]:model?'已有模型':f.buildable?'待建模':'待核验'
   row.dataset.state=active?'active':model?'ready':'pending'
   if(model||active)row.dataset.ready=''
   const actions=document.createElement('div')
   actions.className='overviewActions'
   if(model){
    const open=tool=>{
     sceneSelection=model.id
     launchTool=tool
     go('products')
    }
    actions.append(overviewButton('打开模型',()=>open(''),true),
     overviewButton('屋面复核',()=>open('review')),overviewButton('阴影分析',()=>open('sun')))
   }
   actions.append(overviewButton(active?'查看任务':model?'建模':'配置任务',()=>taskFor(f.id),!model))
   row.append(status,actions)
   return row
  })
  const filter=$('projectFilter').value
  const visible=rows.filter(row=>filter==='all'||row.dataset.state===filter)
  $('projectCount').textContent=visible.length+' 个航次'
  $('projectList').replaceChildren(...visible)
  $('projectStatus').hidden=visible.length>0
  $('projectStatus').textContent=term||filter!=='all'?'没有匹配的项目或航次':'暂无已登记航次，可新建任务选择照片。'
 }
 if(overviewFolders){
  const rows=overviewFolders.filter(f=>matches([f.name,f.project])).map(f=>{
   const parts=f.name.split('/')
   const title=cleanProject(parts[0])
   const flight=parts[0].match(/^DJI_\d+_(\d+)_/)
   const subtitle=parts.length>1?f.name:flight?'航次 '+flight[1]:''
   const row=overviewRow(title,subtitle,f.count)
   row.dataset.folder=f.id
   const actions=document.createElement('div')
   actions.className='overviewActions'
   actions.append(overviewButton('选择照片',()=>{
    taskFor()
    window.openNasFolder(f.id)
   },true))
   row.append(actions)
   return row
  })
  $('folderCount').textContent=rows.length+' 个文件夹'
  $('folderList').replaceChildren(...rows)
  $('folderStatus').hidden=rows.length>0
  $('folderStatus').textContent=term?'没有匹配的文件夹':'暂时没有可选的 NAS 照片文件夹。'
 }
}
function overviewError(id,action){
 const message=$(id)
 message.hidden=false
 message.replaceChildren('读取失败',overviewButton('重试',action))
}
async function loadOverviewFolders(){
 const request=++folderRequest
 try{
  const folders=await libraryRequest('')
  if(request!==folderRequest)return
  overviewFolders=folders
  showOverview()
 }catch{
  if(request===folderRequest&&!overviewFolders)overviewError('folderStatus',loadOverviewFolders)
 }
}
window.openProjectOverview=()=>{
 showOverview()
 refreshSurvey()
 loadOverviewFolders()
}
overviewSearch.oninput=showOverview
$('projectFilter').onchange=showOverview

window.showTaskSetup=()=>{
 const s=surveyState,f=selectedFlight()
 const empty=!f
 $('jobs').classList.toggle('otherFlight',!win&&f?.id!=='lt074')
 $('taskHeading').textContent=empty&&!win?'新建任务':'建模任务'
 $('taskSubject').textContent=f?cleanProject(f.project):'选择计算对象'
 $('taskSummary').textContent=f?f.flight+' · '+f.count+' 张照片':'选择已登记航次，或从 NAS 或本机选择照片。'
 for(const id of ['surveyLevels','surveySpec','surveyBudget','surveyHistory'])$(id).hidden=empty
 $('surveySetup').querySelector('.surveyActions').hidden=empty
 if(empty){
  $('surveyStart').disabled=true
  $('surveyHeading').textContent='照片来源'
  $('surveyBadge').textContent=s?s.online?'NAS · 就绪':'计算端离线':'检查计算服务…'
  $('surveyMessage').textContent='选好照片后设置精度，确认后才会开始建模。'
  flightScope.textContent=''
  flightMeta.textContent=''
  memoryLine.hidden=true
  if(tab==='jobs'&&!win)$('modelContext').textContent='选择项目或照片来源'
 }
 if(!s)return
 if(f)showSurvey()
 else{showProgress();showModels()}
}
function showSurvey(){
 const s=surveyState,f=selectedFlight()
 if(!f)return
 const spec=s.levels[surveyLevel],plan=s.plans?.[surveyLevel]
 const active=s.jobs.find(j=>activeStates.includes(j.status))
 const host=s.flights.find(x=>x.id===active?.flight)
 const waiting=s.online&&plan&&!plan.threads
 const canWait=waiting&&s.memory.limit>=plan.containerMinMB
 const blocked=!s.online||(!plan?.threads&&!canWait)||!f.buildable||s.busy||surveyPending
 flightMeta.textContent=f.count+' 张 · '+(f.version?'保留版本 '+f.version:'尚无已确认版本')+' · EPSG '+(f.epsg||'待定')
 flightScope.textContent=f.coverage
 for(const b of all('#surveyLevels button')){
  const n=+b.dataset.level
  b.setAttribute('aria-pressed',String(n===surveyLevel))
  b.classList.toggle('recommend',s.recommended===n)
  b.disabled=surveyPending
 }
 flightSelect.disabled=surveyPending
 $('surveySpec').textContent='已选 '+(surveyLevel+1)+' 档 · '+spec.name+'　特征 '+spec.feature+' px　立体匹配 '+spec.stereo+' px　点云体素 '+Math.round(spec.voxel*100)+' cm'
 const rec=s.levels[s.recommended]
 memoryLine.hidden=!s.online
 if(s.online){
  const m=s.memory
  const format=n=>Number.isFinite(n)?n.toLocaleString('zh-CN')+' MiB':'读取中'
  const fields=[['NAS 总内存',format(m.total)],['可用内存',format(m.available)],
                ['建模容器上限',format(m.limit)],['容器已用',format(m.used)]]
  if(!memoryLine.childElementCount){
   for(const [name] of fields){
    const group=document.createElement('span')
    const value=document.createElement('strong')
    group.append(name,value)
    memoryLine.append(group)
   }
  }
  fields.forEach((field,i)=>{memoryLine.children[i].lastElementChild.textContent=field[1]})
 }
 const readyText=rec?'建议 '+(s.recommended+1)+' 档 · '+rec.name:'当前五档均需等待'
 const need=waiting?' '+(surveyLevel+1)+' 档需可用内存 '+plan.hostMinMB+' MiB'+
  (s.memory.available<plan.hostMinMB?'，还差 '+(plan.hostMinMB-s.memory.available)+' MiB':'，等待容器释放内存'):''
 budgetLine.textContent=s.online&&plan?
  readyText+'　'+
  (plan.threads?'预计并发 '+plan.threads+' 线程':canWait?need:'当前容器上限不足，请选择其他档位'):'计算资源信息暂不可用'
 if(active&&s.online)budgetLine.textContent=active.stage==='waiting_memory'?'等待内存达到 '+s.plans[active.level].hostMinMB+' MiB 后自动启动。':'当前任务正在计算，建模进度见右侧。'
 budgetLine.classList.toggle('lowMemory',!!waiting&&!active)
 $('surveyBadge').textContent=!s.online?'计算端离线':active?'NAS · '+(active.stage==='waiting_memory'?'等待内存':runNames[active.status])+' · '+(host?.flight||''):waiting?'NAS · 内存不足':'NAS · 就绪'
 $('surveyStart').disabled=blocked
 $('surveyStart').textContent=active?(active.stage==='waiting_memory'?'等待内存':'建模中'):canWait?'内存足够时启动 · '+spec.name:'开始建模 · '+spec.name
 $('surveySetup').querySelector('.surveyActions span').textContent=f.count+' 张原片 · 2K 贴图'
 $('surveySetup').querySelector('.surveyActions a').hidden=f.id!=='lt074'
 $('surveyMessage').textContent=notice||(!s.online?'等待连接 NAS 计算端。':!f.buildable?'航次资料尚未核验，暂不可提交。':active?'计算设备正处理 '+host?.project+' '+host?.flight+'。选档仅影响下次任务。':canWait?'确认后按所选精度等待，内存达标时自动启动。可关闭网页或在任务记录中取消。':'仅记住偏好，点击开始并确认后才会计算。体素大小不代表测量误差。')
 for(const el of all('.importPick button'))el.disabled=surveyPending
 $('surveyHeading').textContent='照片来源'
 if(!win&&tab==='jobs')$('modelContext').textContent='计算对象 · '+f.project+' '+f.flight+' · '+(f.version?'保留 '+f.version:'尚无已确认版本')
 showProgress()
 showModels()
 surveyResults(s.jobs.filter(item=>item.flight===f.id))
}
function surveyResults(items){
 const rows=$('surveyHistory')
 // Keep focused buttons and native keyboard traversal stable across idle refreshes.
 const token=JSON.stringify([flightSelect.value,items,surveyState.busy,surveyState.online,surveyPending,surveyState.plans?.map(p=>p.threads)])
 if(rows.dataset.token===token)return
 const expanded=Array.from(rows.querySelectorAll('details[open]'),el=>el.dataset.id)
 const focus=rows.contains(document.activeElement)?document.activeElement.dataset.op:null
 rows.dataset.token=token;rows.replaceChildren()
 if(!items.length){
  const empty=document.createElement('p')
  empty.textContent='此航次暂无新任务'
  rows.append(empty)
 }
 for(const item of items){
  const line=document.createElement('div')
  line.className='surveyResult'
  const seconds=Math.floor((item.elapsed||0)+(item.previous||0))
  const name=document.createElement('b')
  name.textContent=item.stage==='waiting_memory'&&item.status==='queued'?'等待内存':runNames[item.status]||item.status
  const label=surveyState.levels[item.level]
  const text=document.createElement('span')
  text.textContent=new Date(item.start*1000).toLocaleString('zh-CN')+' · '+item.id.slice(0,8)+'　'+label.name+' · '+label.feature+' / '+label.stereo+' px · '+(item.threads?item.threads+' 线程':'启动时分配线程')+' · '+item.texture/1024+'K　累计 '+Math.floor(seconds/60)+' 分 '+seconds%60+' 秒'
  line.append(name,text)
  if(item.status==='running'){
   const location=document.createElement('details')
   location.dataset.id=item.id
   location.open=expanded.includes(item.id)
   const summary=document.createElement('summary')
   summary.textContent='预计保存位置'
   const path=document.createElement('code')
   path.textContent=jobFolder(item)
   location.append(summary,path)
   line.append(location)
  }
  if(item.status!=='done'){
   const progress=document.createElement('span')
   const requirement=surveyState.plans?.[item.level]?.hostMinMB
   const stage=item.stage==='waiting_memory'&&item.status==='queued'&&requirement?
    '可用内存达到 '+requirement+' MiB 后自动启动':surveyLabels[item.stage]
   progress.textContent=[stage,item.detail,item.reason,(item.completed?.length?'完成 '+item.completed.map(k=>surveyLabels[k]||k).join('、'):'')].filter(Boolean).join(' · ')
   line.append(progress)
   const retry=['cancelled','failed','interrupted'].includes(item.status)
   if(retry||['running','queued'].includes(item.status)){
    const b=document.createElement('button')
    b.textContent=retry?'续跑任务':'取消任务'
    b.dataset.op=item.id+(retry?'resume':'cancel')
    b.disabled=surveyPending||retry&&(!surveyState.online||surveyState.busy||!surveyState.plans[item.level]?.threads&&surveyState.memory.limit<surveyState.plans[item.level]?.containerMinMB)
    b.onclick=()=>surveyAction(retry?'resume':'cancel',item)
    line.append(b)
   }
  }
  rows.append(line)
 }
 if(focus)rows.querySelector('[data-op="'+focus+'"]')?.focus({preventScroll:true})
}
function overviewKey(state){
 return JSON.stringify([state?.flights,state?.jobs.map(j=>[j.id,j.status]),state?.revisions])
}
async function refreshSurvey(){
 if(surveyChecking||surveyPending||!D||(!['project','jobs'].includes(tab)&&!surveyState?.busy&&surveyState)||(win&&tab==='jobs'&&!surveyState?.busy))return
 surveyChecking=true
 const generation=surveyGeneration
 try{
  const state=await api('/device/survey')
  if(surveyPending||generation!==surveyGeneration)return
  const initial=!surveyState
  const old=surveyState
  surveyState=state
  syncFlightOptions(state.flights)
  if(initial){
   let recent
   try{recent=localStorage.getItem('photo-model.import.last')}catch{}
   const active=state.jobs.find(j=>activeStates.includes(j.status))
   if(blankTask)flightSelect.value=''
   else if(active&&state.flights.some(x=>x.id===active.flight))flightSelect.value=active.flight
   else if(state.flights.some(x=>x.imported&&x.id===recent))flightSelect.value=recent
   else if(tab!=='project'&&state.flights.some(x=>x.id==='lt074'))flightSelect.value='lt074'
   surveyLevel=preferredLevel()
   state.levels.forEach((profile,i)=>{
    const b=document.createElement('button'),num=document.createElement('span')
    b.type='button';b.dataset.level=i;num.textContent=(i+1)+' 档'
    b.append(num,profile.name);b.onclick=()=>pickSurvey(i)
    $('surveyLevels').append(b)
   })
  }
  if(tab==='project'&&overviewKey(state)!==overviewKey(old))showOverview()
  showTaskSetup()
 }catch{
  if(!surveyState)overviewError('projectStatus',refreshSurvey)
  if(surveyState){surveyState.online=false;showTaskSetup()}
  $('surveyBadge').textContent='暂时无法连接';$('surveyStart').disabled=true
 }finally{surveyChecking=false;if(generation!==surveyGeneration&&!surveyPending)refreshSurvey()}
}
function syncFlightOptions(flights){
 const before=flightSelect.value
 const key=JSON.stringify(flights.map(f=>[f.id,f.project,f.flight]))
 if(flightSelect.dataset.options===key)return
 flightSelect.dataset.options=key
 flightSelect.replaceChildren(new Option('请选择项目或航次',''),...flights.map(f=>new Option(f.project+' · '+f.flight,f.id)))
 if(flights.some(f=>f.id===before))flightSelect.value=before
 else if(before){surveyLevel=preferredLevel();notice='原航次不可用，启动前请重新核对计算对象。'}
}
flightSelect.onchange=()=>{
 blankTask=!flightSelect.value
 try{
  if(selectedFlight()?.imported)localStorage.setItem('photo-model.import.last',flightSelect.value)
  else if(flightSelect.value)localStorage.removeItem('photo-model.import.last')
 }catch{}
 surveyLevel=preferredLevel();notice='';showTaskSetup()
}
async function surveyAction(action,item){
 if(surveyPending)return
 const f=selectedFlight(),level=item?.level??surveyLevel
 if(!f||item&&item.flight!==f.id)return
 const title=f.project+' · '+f.flight+' · '+f.count+' 张'
 const plan=surveyState.plans?.[level]
 const wait=action!=='cancel'&&plan&&!plan.threads
 const question=action==='cancel'?'取消 '+title+' 的任务 '+item.id.slice(0,8)+'？已完成阶段会保留。':
  (wait?'内存足够时自动'+(action==='start'?'启动':'续跑')+' ':action==='start'?'开始计算 ':'从上次已核验的阶段续跑 ')+title+'？\n第 '+(level+1)+' 档（'+surveyState.levels[level].name+'） · 2K 贴图。现有成果将保留。'
 if(!confirm(question+(wait?'\nNAS 可用内存需达到 '+plan.hostMinMB+' MiB，等待期间可取消。':'')))return
 const data={flight:f.id,...(item?{id:item.id}:{level})}
 if(wait)data.wait=true
 surveyGeneration++;surveyPending=true;notice='正在提交…';showSurvey()
 try{
  const send=()=>fetch('/device/survey/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
  let r=await send()
  if(r.status===401&&direct){await api('/session');r=await send()}
  if(!r.ok)throw Error((await r.json()).error||'未提交，请检查任务状态')
  const submitted=await r.json()
  notice=action==='cancel'?'已请求取消，完成后可手动续跑。':submitted.stage==='waiting_memory'?'任务已提交，等待内存释放。':'任务已提交，进度自动更新。'
 }catch(e){notice=e.message}
 finally{surveyPending=false;showSurvey();await refreshSurvey()}
}
$('surveyStart').onclick=()=>surveyAction('start')
setInterval(()=>{if(!document.hidden)refreshSurvey()},3000)
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshSurvey()})

// Browser File instances and all relative paths stay local until explicit upload.
;(()=>{
 const source=document.createElement('div')
 source.className='importPick'
 source.innerHTML=`<button type="button" id="chooseNasFolder">NAS 文件夹</button>
 <button type="button" id="chooseFolder"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M3 20V5a1 1 0 0 1 1-1h6l2 3h8a1 1 0 0 1 1 1v3M3 20h16l3-10H6z"/></svg>本机文件夹</button>
 <button type="button" id="chooseFiles">选择照片</button>
 <input type="file" id="folderFiles" multiple webkitdirectory hidden>
 <input type="file" id="photoFiles" accept=".jpg,.jpeg,image/jpeg" multiple hidden>`
 flightHead.append(source)
 const switchToImport=document.createElement('button')
 switchToImport.id='switchToImport'
 switchToImport.textContent='切换到 NAS，导入本机照片'
 switchToImport.onclick=()=>{
  $('toNas').click()
  $('chooseFolder').focus()
 }
 $('winSetup').firstElementChild.after(switchToImport)
 const dialog=document.createElement('dialog')
 dialog.id='photoImport'
 dialog.setAttribute('aria-labelledby','importTitle')
 dialog.innerHTML=`<div class="importBody">
 <div class="importTop"><h2 id="importTitle">导入建模照片</h2><button id="closeImport" aria-label="关闭">×</button></div>
 <div id="nasLocation" hidden><label for="nasFolder">模型照片</label><select id="nasFolder" aria-label="NAS 照片文件夹"></select></div>
 <div class="importName"><label for="importProject">项目名称</label><input id="importProject" maxlength="60" placeholder="输入项目名称" autocomplete="off"><span>新建独立航次 · NAS</span></div>
 <div id="importGuide">请选同一相机、宽高一致、有重叠的 JPG 原片，需保留 GPS 经纬度与高度。上传不会启动建模。</div>
 <div class="importTools"><label><input type="checkbox" id="checkPhotos">全选当前列表</label>
 <button id="invertPhotos">反选</button><span id="foundPhotos"></span>
 <input type="search" id="filterPhotosByName" placeholder="搜索文件名或子文件夹" aria-label="搜索文件名或子文件夹"></div>
 <div id="photoGrid"></div>
 <div class="importPages"><button id="previousPhotos">上一页</button><span id="photoPage"></span><button id="nextPhotos">下一页</button></div>
 <progress id="uploadProgress" hidden></progress>
 <div id="photoNote" role="status"></div>
 <div class="importFoot"><strong id="photoTotal"></strong><button id="cancelPhotos">取消</button><button id="uploadPhotos">上传并导入</button></div>
 </div>`
 document.body.append(dialog)
 const project=$('importProject'),search=$('filterPhotosByName'),grid=$('photoGrid')
 const send=$('uploadPhotos'),cancel=$('cancelPhotos'),allBox=$('checkPhotos'),progress=$('uploadProgress')
 const pageSize=30
 const folder=$('nasFolder')
 let nas=false,folderVersion=0
 let photos=[],page=0,ignored=0,draft=null,busy=false,pause=false,previewBatch=0,previewWork=Promise.resolve()
 const selected=()=>photos.filter(p=>p.chosen)
 const filtered=()=>photos.filter(p=>p.path.toLowerCase().includes(search.value.trim().toLowerCase()))
 const size=n=>n<1048576?Math.ceil(n/1024)+' KB':n>=1073741824?(n/1073741824).toFixed(2)+' GB':(n/1048576).toFixed(1)+' MB'
 const note=(msg,problem=false)=>{$('photoNote').textContent=msg;$('photoNote').classList.toggle('bad',problem)}
 function controls(){
  const list=filtered(),n=list.filter(p=>p.chosen).length,picked=selected(),ok=picked.filter(p=>p.done).length
  const failed=picked.filter(p=>p.error).length
  const valid=picked.length>=8&&picked.length<=2000
  allBox.checked=!!n&&n===list.length
  allBox.indeterminate=!!n&&n<list.length
  for(const b of [allBox,$('invertPhotos')])b.disabled=!!draft||!list.length||busy
  project.disabled=!!draft||busy
  folder.disabled=busy
  $('foundPhotos').textContent=list.length+' 张'+(ignored?' · 已忽略 '+ignored+' 个非 JPEG 文件':'')
  $('photoTotal').textContent='已选 '+picked.length+' / '+photos.length+' 张 · '+size(picked.reduce((s,p)=>s+p.file.size,0))
  const complete=draft&&ok+failed===picked.length
  send.textContent=busy?'处理中…':nas?'使用所选照片':complete?(failed?'仅导入合格的 '+ok+' 张':'完成导入'):draft?'继续上传':'上传并导入'
  send.disabled=busy||!valid||!project.value.trim()||!!(complete&&ok<8)
  cancel.disabled=busy&&(pause||nas)
  cancel.textContent=busy?(pause?'正在暂停…':'暂停上传'):draft?'放弃导入':'取消'
  $('closeImport').disabled=busy
  if(!draft&&!busy)note(nas&&!folder.value?'请选择 NAS 文件夹。':!valid?'每批请选择 8 至 2000 张 JPEG 照片。':!project.value.trim()?'请填写项目名称。':nas?'直接读取 NAS 原片，选好后再确认精度。':'只上传勾选的照片，单张最大 64 MiB。',!valid&&(!nas||!!folder.value))
 }
 async function thumbnail(p,canvas,token){
  if(token!==previewBatch)return
  try{
   const photo=p.preview?await fetch(p.preview).then(r=>r.blob()):p.file
   if(token!==previewBatch)return
   const b=await createImageBitmap(photo,{resizeWidth:240,resizeQuality:'low'})
   if(token===previewBatch){
    const ratio=Math.max(canvas.width/b.width,canvas.height/b.height)
    const w=b.width*ratio,h=b.height*ratio
    canvas.getContext('2d').drawImage(b,(canvas.width-w)/2,(canvas.height-h)/2,w,h)
   }
   b.close()
  }catch{canvas.setAttribute('aria-label','预览不可用');canvas.getContext('2d').fillText('无预览',84,72)}
 }
 function draw(){
  const token=++previewBatch,list=filtered(),pages=Math.max(1,Math.ceil(list.length/pageSize))
  page=Math.max(0,Math.min(page,pages-1))
  grid.replaceChildren()
  const previews=[]
  for(const p of list.slice(page*pageSize,(page+1)*pageSize)){
   const card=document.createElement('label')
   card.className='photoCard'
   const box=document.createElement('input'),canvas=document.createElement('canvas')
   const name=document.createElement('span'),detail=document.createElement('small')
   box.type='checkbox';box.checked=p.chosen;box.disabled=!!draft||busy
   box.onchange=()=>{p.chosen=box.checked;controls()}
   name.textContent=p.file.name;card.title=p.path
   detail.textContent=p.error|| (p.done?'已校验':size(p.file.size)+(p.path.includes('/')?' · '+p.path.split('/').slice(0,-1).join('/'):''))
   if(p.error){card.classList.add('failed');card.title+=' · '+p.error}
   canvas.width=240;canvas.height=150
   card.append(canvas,box,name,detail);grid.append(card)
   previews.push([p,canvas])
  }
  // Keep large camera originals out of the DOM and decode at most one preview at a time.
  previewWork=previewWork.then(async()=>{for(const [p,c] of previews)await thumbnail(p,c,token)})
  if(!list.length)grid.textContent=photos.length?'没有匹配的照片':'未找到 JPG 或 JPEG 原片，请重新选择。'
  grid.scrollTop=0
  $('previousPhotos').disabled=page===0;$('nextPhotos').disabled=page===pages-1
  $('photoPage').textContent=(page+1)+' / '+pages
  dialog.querySelector('.importPages').hidden=pages===1
  controls()
 }
 function configure(library){
  nas=library
  $('nasLocation').hidden=!nas
  $('importTitle').textContent=nas?'从 NAS 选择建模照片':'导入建模照片'
  $('importGuide').textContent=nas?'请选择同一相机、宽高一致、有重叠的 JPG 原片，需保留 GPS 经纬度与高度。':'请选同一相机、宽高一致、有重叠的 JPG 原片，需保留 GPS 经纬度与高度。上传不会启动建模。'
  progress.hidden=true
  page=0;draft=null;search.value='';ignored=0
 }
 window.openNasFolder=async selectedFolder=>{
  configure(true)
  const version=++folderVersion
  photos=[];project.value=''
  folder.replaceChildren(new Option('选择 NAS 文件夹',''))
  dialog.showModal();draw()
  note('正在读取 NAS 目录…')
  try{
   const rows=selectedFolder&&overviewFolders?overviewFolders:await libraryRequest('')
   if(version!==folderVersion)return
   for(const row of rows){
    const option=new Option(row.name+' · '+row.count+' 张',row.id)
    option.dataset.project=row.project
    folder.add(option)
   }
   if(selectedFolder&&rows.some(row=>row.id===selectedFolder)){
    folder.value=selectedFolder
    await folder.onchange()
    return
   }
   note(rows.length?'请选择 NAS 文件夹。':'模型照片目录中没有可选的 JPEG 原片。')
   folder.focus()
  }catch(e){if(version===folderVersion)note(e.message,true)}
 }
 $('chooseNasFolder').onclick=()=>window.openNasFolder()
 folder.onchange=async()=>{
  const version=++folderVersion
  const key=folder.value
  photos=[];page=0;search.value=''
  project.value=folder.selectedOptions[0].dataset.project||''
  draw()
  if(!key)return
  note('正在读取照片列表…')
  try{
   const entries=await libraryRequest('/'+key)
   if(version!==folderVersion)return
   photos=entries.map(file=>({file,path:file.name,chosen:true,preview:'/device/library/'+key+'/'+file.id}))
   draw()
  }catch(e){if(version===folderVersion)note(e.message,true)}
 }
 function choose(input){
  const files=Array.from(input.files)
  input.value=''
  if(!files.length)return
  configure(false)
  photos=files.filter(f=>/\.jpe?g$/i.test(f.name)).map(file=>({file,path:file.webkitRelativePath||file.name,chosen:true}))
  photos.sort((a,b)=>a.path.localeCompare(b.path,'zh-CN',{numeric:true}))
  ignored=files.length-photos.length
  project.value=(files[0].webkitRelativePath?.split('/')[0]||'').slice(0,60)
  page=0;draft=null;search.value='';progress.hidden=true
  dialog.showModal();draw();project.focus()
 }
 $('chooseFolder').onclick=()=>$('folderFiles').click()
 $('chooseFiles').onclick=()=>$('photoFiles').click()
 for(const input of [$('folderFiles'),$('photoFiles')])input.onchange=()=>choose(input)
 project.oninput=controls
 search.oninput=()=>{page=0;draw()}
 allBox.onchange=()=>{for(const p of filtered())p.chosen=allBox.checked;draw()}
 $('invertPhotos').onclick=()=>{for(const p of filtered())p.chosen=!p.chosen;draw()}
 $('previousPhotos').onclick=()=>{page--;draw()}
 $('nextPhotos').onclick=()=>{page++;draw()}
 function close(){
  ++previewBatch;++folderVersion;dialog.close();photos=[];grid.replaceChildren();draft=null;busy=false
 }
 async function post(suffix,data,raw=false){
  const options=raw?{headers:{'Content-Type':'application/octet-stream','X-Photo-Name':encodeURIComponent(data.name)},body:data}:
    {headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}
  const request=()=>fetch('/device/imports'+suffix,{method:'POST',...options})
  let r=await request()
  if(r.status===401&&direct){await api('/session');r=await request()}
  const body=await r.json()
  if(!r.ok){
   const e=new Error(typeof body.error==='string'?body.error:'导入未完成，请重试（'+r.status+'）')
   e.code=r.status;throw e
  }
  return body
 }
 async function leave(){
  if(busy){if(!nas)pause=true;controls();return}
  if(draft){
   if(!confirm('放弃本次导入并清除已上传的临时照片？本机原片会保留。'))return
   busy=true;controls()
   try{await post('/'+draft.id+'/discard',{})}
   catch(e){notice='暂存照片未能立即清理，未完成的批次超过 24 小时后会在下次导入时清理。'}
   finally{busy=false}
  }
  close();showTaskSetup()
 }
 dialog.oncancel=e=>{e.preventDefault();leave()}
 $('closeImport').onclick=cancel.onclick=leave
 window.addEventListener('beforeunload',e=>{if(busy||draft){e.preventDefault();e.returnValue=''}})
 async function applySelection(f){
   close()
   ++surveyGeneration
   if(surveyState){
    surveyState.flights=[...surveyState.flights.filter(x=>x.id!==f.id),f]
    syncFlightOptions(surveyState.flights);flightSelect.value=f.id;flightSelect.onchange()
    notice=(f.nas?'已选择 NAS 原片 ':'已导入 ')+f.count+' 张。请核对航次和精度，再点击开始建模。'
    showSurvey();flightSelect.focus()
   }else{
    try{localStorage.setItem('photo-model.import.last',f.id)}catch{}
   }
   await refreshSurvey()
 }
 send.onclick=async()=>{
  if(busy||send.disabled)return
  const picked=selected(),failed=picked.filter(p=>p.error)
  if(nas){
   busy=true;controls()
   let failure=''
   for(const box of grid.querySelectorAll('input'))box.disabled=true
   note('正在核验 '+picked.length+' 张 NAS 原片并保存清单…')
   try{
    const f=await libraryRequest('/'+folder.value,{project:project.value.trim(),photos:picked.map(p=>p.file.id)})
    await applySelection(f)
   }catch(e){failure=e.message}
   finally{
    busy=false
    if(dialog.open){
     for(const box of grid.querySelectorAll('input'))box.disabled=false
     controls()
     if(failure)note(failure,true)
    }
   }
   return
  }
  const allowSkip=failed.length&&!picked.some(p=>!p.error&&!p.done)
  if(allowSkip&&
     !confirm('跳过 '+failed.length+' 张未通过校验的照片，只导入其余 '+(picked.length-failed.length)+' 张？'))return
  pause=false;busy=true;draw()
  try{
   progress.hidden=false;progress.max=picked.length
   progress.value=picked.filter(p=>p.done||p.error).length
   note('正在连接 NAS…')
   if(!draft)draft=await post('',{project:project.value.trim(),count:picked.length})
   const prefix='/'+draft.id
   for(const [i,p] of picked.entries()){
    if(p.done||p.error)continue
    if(pause){note('已暂停。保持此页打开，可继续上传。');return}
    note('上传并校验 '+(i+1)+' / '+picked.length+'　'+p.file.name)
    try{
     if(!p.file.size||p.file.size>64*1048576)p.error='文件为空或超过 64 MiB'
     else{await post(prefix+'/photos/'+i,p.file,true);p.done=true}
    }catch(e){
     if([422,413].includes(e.code))p.error=e.message
     else throw e
    }
    progress.value=i+1
   }
   const rejected=picked.filter(p=>p.error)
   if(rejected.length&&!allowSkip){
    search.value='';page=Math.floor(photos.indexOf(rejected[0])/pageSize)
    note(rejected.length+' 张未通过。'+rejected[0].file.name+' · '+rejected[0].error+
      (picked.length-rejected.length<8?'。合格照片不足 8 张，请重新选择。':'。可跳过异常照片后导入。'),true)
    return
   }
   const f=await post(prefix+'/finish',{count:picked.length-rejected.length})
   await applySelection(f)
  }catch(e){note(e instanceof TypeError?'网络连接中断，请保持页面并重试。':e.message,true)}
  finally{
   busy=false
   if(dialog.open){
    draw()
    grid.querySelector('.failed')?.scrollIntoView({block:'nearest'})
   }
  }
 }
})()
