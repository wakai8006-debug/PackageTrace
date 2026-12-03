'use strict';
// Source-backed workflow parity: device → App/page → start/stop → save.
// Existing module APIs and evidence storage are reused; no foreign UI is loaded.
const flowBar=node('section',undefined,'flow-bar'),flowLeft=node('div',undefined,'flow-object'),flowActions=node('div',undefined,'flow-actions');
flowBar.id='captureToolbar';modeHead.after(flowBar);flowBar.append(flowLeft,flowActions);
const flowDeviceLabel=node('label','采集设备');flowDeviceLabel.append($('device'));flowLeft.append(flowDeviceLabel);
const flowLocalLabel=node('label','代理本机','flow-local'),flowLocal=node('input');flowLocal.type='checkbox';flowLocal.id='flowLocal';flowLocalLabel.prepend(flowLocal);flowLeft.append(flowLocalLabel);
const flowSummary=node('span','全部 App / 进程','flow-summary');flowSummary.id='flowSelection';
const flowApps=button('选择 App',()=>openFlowApps());flowApps.id='flowApps';
const flowRefresh=button('刷新设备',()=>refreshDevices());
const flowHelp=button('连接帮助',()=>openFlowHelp());flowHelp.id='flowHelp';
const flowSettings=button('设置',()=>openFlowSettings());flowSettings.id='flowSettings';
const flowSearch=button('搜索',()=>openFlowSearch());flowSearch.id='flowSearch';
const flowFilter=button('过滤',()=>openFlowSettings('filter'));flowFilter.id='flowFilter';
const flowScripts=button('拦截脚本',()=>openFlowSettings('script'));flowScripts.id='flowScripts';
const flowSave=button('保存',()=>saveFlow());flowSave.id='flowSave';
flowLeft.append(flowRefresh,flowApps,flowSummary);flowActions.append(flowHelp,flowSettings,flowSearch,flowFilter,flowScripts,flowSave,$('start'));
const flowNotice=node('section',undefined,'flow-notice');flowNotice.id='flowNotice';flowNotice.hidden=true;flowBar.after(flowNotice);
const flowPages=node('section',undefined,'flow-pages');flowPages.id='flowPages';flowNotice.after(flowPages);
const flowDialog=node('dialog',undefined,'flow-dialog');flowDialog.id='flowDialog';
const flowDialogHead=node('div',undefined,'section-head'),flowDialogTitle=node('h2');flowDialogTitle.id='flowDialogTitle';flowDialog.setAttribute('aria-labelledby',flowDialogTitle.id);
flowDialogHead.append(flowDialogTitle,button('关闭',()=>flowDialog.close()));const flowDialogBody=node('div',undefined,'flow-dialog-body');
flowDialog.append(flowDialogHead,flowDialogBody);document.body.append(flowDialog);
let flowMoved=[],flowEpoch=0,flowBusy=false,flowItem=null,flowContext='',flowTargetGeneration=0,flowTargetLoading=false,pendingLocalProxy=null,localProxyBusy=false;
const flowSelections=new Map();
const flowKey=()=>kind+'|'+($('device').selectedOptions[0]?.dataset.platform||'')+'|'+$('device').value;
function flowSelection(){return flowSelections.get(flowKey())||[]}
function closeFlowDialog(){if(flowDialog.open)flowDialog.close();restoreFlowParts()}
function restoreFlowParts(){for(const {el,marker,hidden} of flowMoved){marker.replaceWith(el);el.hidden=hidden}flowMoved=[];flowDialogBody.replaceChildren()}
flowDialog.addEventListener('close',()=>{if(!flowDialog.open)restoreFlowParts()});
function beginFlowDialog(title){closeFlowDialog();flowDialogTitle.textContent=title;flowDialog.showModal();return flowDialogBody}
function moveFlowPart(el){const marker=document.createComment('workflow slot');el.before(marker);flowMoved.push({el,marker,hidden:el.hidden});el.hidden=false;flowDialogBody.append(el);return el}
function activeFlow(){return flowItem&&['starting','running','stopping'].includes(flowItem.state)}
function syncFlow(item=flowItem){
 flowItem=item;const active=activeFlow();const pids=flowSelection();
 flowDeviceLabel.hidden=kind==='proxy';flowRefresh.hidden=kind==='proxy';flowApps.hidden=!['pcap','tls','diagnostics'].includes(kind);
 flowLocalLabel.hidden=kind!=='proxy';flowLocal.disabled=flowBusy||localProxyBusy||item?.state==='starting'||item?.state==='stopping';
 flowSummary.hidden=kind==='proxy'||kind==='inspector';flowApps.disabled=flowBusy||!$('device').value||(!!active&&kind!=='pcap');
 flowSummary.textContent=pids.length?pids.map(p=>p.name+' · '+p.pid).join('，'):(kind==='tls'?'尚未选择目标进程':'全部 App / 进程');
 $('device').disabled=flowBusy||!!active;flowRefresh.disabled=flowBusy||!!active;
 $('start').disabled=flowBusy||item?.state==='stopping';$('start').textContent=flowBusy?'正在准备…':active?'停止':kind==='inspector'?'打开检查器':'开始';
 flowSave.disabled=!item||!!active;flowSearch.disabled=!item;flowSettings.disabled=flowBusy||!!active;flowFilter.hidden=kind!=='proxy';flowScripts.hidden=kind!=='proxy';flowFilter.disabled=flowBusy||!!active;flowScripts.disabled=flowBusy||!!active;
 flowHelp.textContent=kind==='proxy'?'手机连接 / 证书':'连接帮助';flowHelp.disabled=flowBusy;
 flowPages.hidden=kind!=='inspector'||!!active;configButton.hidden=true;commandBar.hidden=true;
 for(const b of modeNav.children)b.classList.toggle('selected',b.dataset.kind===kind);
 if(item?.state==='running'&&pendingLocalProxy===item.id&&!localProxyBusy){pendingLocalProxy=null;applyFlowLocal(item,true).catch(e=>flowError('采集已启动，本机代理接入未完成：'+e.message))}
}
async function applyFlowLocal(item,enabled){localProxyBusy=true;syncFlow();try{await request('/system-proxy',enabled?{action:'apply',session:item.id}:{action:'restore'});flowLocal.checked=enabled}catch(e){flowLocal.checked=!enabled;throw e}finally{localProxyBusy=false;syncFlow()}}
flowLocal.onchange=action(async()=>{if(flowItem?.kind==='proxy'&&flowItem.state==='running')await applyFlowLocal(flowItem,flowLocal.checked)});
// Automatic probes are not an additional required wizard. Show a specific
// obstacle only when preparation/start or help actually needs it.
scheduleSetup=function(){clearTimeout(guideTimer);++guideGeneration;setupGuide.hidden=true};
function flowError(message){flowNotice.hidden=false;flowNotice.replaceChildren(node('p',message,'workbench-error'))}
function showPreparation(report){
 const step=report.checks.find(c=>c.id===report.next);flowNotice.hidden=false;flowNotice.replaceChildren(node('b',step?.title||'设备准备'),node('p',step?.message||'请完成手机提示后继续。'));
 const actions=node('div',undefined,'toolbar');actions.append(button('已完成，继续',()=>runFlow(),'primary'));
 if(step?.action==='profile')actions.append(button('导入 CFNetwork 描述文件',()=>importFlowProfile()),helpButton('打开 Apple 下载页','profile'));
 if(step?.action==='apple-help')actions.append(helpButton('打开 Apple 安装说明','apple'));
 if(step?.action==='targets')actions.append(button('重新读取页面',()=>discoverFlowPages(true)));
 actions.append(button('查看连接说明',()=>openFlowHelp()));flowNotice.append(actions);
}
async function importFlowProfile(){
 const body=beginFlowDialog('导入 CFNetwork Diagnostics');body.append(node('p','首次导入后由本模块保存；以后点击“开始”会检查手机、自动跳过已安装的文件，缺少时通过 USB 传送。','hint'));
 const input=node('input');input.type='file';input.accept='.mobileconfig';input.setAttribute('aria-label','导入诊断描述文件');const message=node('p',undefined,'hint');
 body.append(input,button('保存并继续',async()=>{const file=input.files[0];if(!file)throw Error('请选择 CFNetwork Diagnostics 文件');if(file.size>2*1024*1024)throw Error('文件上限 2 MiB');const res=await fetch(api+'/upload',{method:'POST',body:file});const uploaded=await res.json();if(!res.ok)throw Error(uploaded.detail||'导入失败');const meta=await request('/diagnostic-profile',{upload:uploaded.upload});message.textContent='已保存 · SHA-256 '+meta.sha256;flowDialog.close();await runFlow()},'primary'),message);
}
function captureFlowConfig(){
 const pids=flowSelection();const config={...extraConfig(),kind,name:$('name').value.trim(),case:$('case').value.trim(),listenHost:$('listenHost').value,port:Number($('port').value),device:$('device').value,pid:pids[0]?.pid||0,diagnosticPids:kind==='diagnostics'?pids.map(p=>p.pid):[],processFilter:kind==='pcap'?String(pids[0]?.pid||''):'',maxMiB:Number($('maxMiB').value),bodyLimitKiB:Number($('bodyLimitKiB').value),urlFilter:$('urlFilter').value.trim(),methodFilter:$('methodFilter').value,script:kind==='proxy'?$('script').value:'',platform:$('device').selectedOptions[0]?.dataset.platform};
 if(kind==='inspector')config.target=$('target').value?JSON.parse($('target').value):null;return config;
}
async function runFlow(){
 if(flowBusy)return;const epoch=flowEpoch,config=captureFlowConfig(),item=flowItem;
 if(!activeFlow()&&kind!=='proxy'&&!config.device){flowError('请连接并选择设备。单台设备会自动选中，多台设备请选择目标。');return}
 if(!activeFlow()&&kind==='tls'&&!config.pid){await openFlowApps();return}
 if(!activeFlow()&&kind==='inspector'&&!config.target){await discoverFlowPages(true);return}
 closeFlowDialog();flowBusy=true;syncFlow();flowNotice.hidden=true;
 try{
  if(item&&['starting','running','stopping'].includes(item.state)){await request(recordPath(item.id,'/stop'),{});if(epoch===flowEpoch)await renderReview();return}
  if(['pcap','diagnostics'].includes(config.kind)||(config.kind==='inspector'&&config.platform==='ios')){
   const report=await request('/prepare-capture',{device:config.device,kind:config.kind,rsdHost:config.rsdHost,rsdPort:config.rsdPort,confirmation:config.device});
   if(epoch!==flowEpoch)return;
   // WebInspector has no verifiable switch; finding a target is its readiness test.
   if(!report.ready&&!(config.kind==='inspector'&&report.next==='inspector'&&config.target)){showPreparation(report);return}
  }
  if(epoch!==flowEpoch)return;
  const task=await request('/sessions',config);if(epoch!==flowEpoch)return;
  if(config.kind==='proxy'&&flowLocal.checked)pendingLocalProxy=task.id;
  await enterSession(task);syncFlow(task);
 }catch(e){if(epoch===flowEpoch)flowError(e.message)}finally{flowBusy=false;syncFlow();}
}
$('start').onclick=()=>runFlow();
function saveFlow(){if(!flowItem||activeFlow())return;const ext={proxy:'har',pcap:'pcapng',tls:'json',diagnostics:'har',inspector:'jsonl'}[flowItem.kind];download(recordPath(flowItem.id,'/export/'+ext))}
function openFlowSettings(part){
 beginFlowDialog(part==='script'?'拦截脚本':part==='filter'?'采集过滤':'采集设置');
 if(part==='script'){const e=moveFlowPart($('scriptFields'));e.open=true;return}
 const filter=$('urlFilter').closest('details');
 if(part==='filter'){moveFlowPart(filter).open=true;return}
 if(kind==='proxy'){moveFlowPart(proxyAdvanced).open=true;moveFlowPart(caFallback)}
 moveFlowPart(taskDetails).open=true;moveFlowPart(filter);
 if(kind==='diagnostics')moveFlowPart(rsdDetails);
}
async function openFlowHelp(){
 beginFlowDialog(kind==='proxy'?'手机连接与证书':'连接帮助 · '+modeNames[kind]);
 if(kind==='proxy'){moveFlowPart($('proxyFields'));await refreshDevices();await phoneNetworkInfo();if(phoneSelection()&&!phoneReport)await phoneAction('status');return}
 if(kind==='tls'){flowDialogBody.append(node('p','本机：选择设备“Local System”，再选择目标进程。手机：先连接 USB、完成授权并运行兼容的 Frida 服务；识别后在设备列表选择对应手机。'),node('p','选择 App 会自动读取当前进程，点选后开始。目标结束或服务断开时显示错误并保留已保存内容。','hint'));return}
 if(kind==='inspector'&&$('device').selectedOptions[0]?.dataset.platform==='android'){flowDialogBody.append(node('p','USB 连接手机 → 开启 USB 调试 → 在手机上允许此电脑 → 打开目标 App / 页面。App 的 WebView 需要允许调试。'));return}
 moveFlowPart(setupGuide);await readSetup();
}
function openFlowSearch(){if(!workbench)return;beginFlowDialog('搜索记录');moveFlowPart($('review').querySelector('.display-filters')).open=true;workbench.search.focus()}
async function openFlowApps(){
 if(!$('device').value){flowError('请先选择设备');return}
 const key=flowKey(),captureKind=kind,device=$('device').value,epoch=flowEpoch,live=activeFlow()?flowItem:null;
 const body=beginFlowDialog('选择 App / 进程'),search=node('input'),list=node('div',undefined,'flow-picker-list'),info=node('p','正在读取设备进程…','hint'),footer=node('div',undefined,'toolbar');
 search.placeholder='搜索 App / 进程名称或 PID';search.setAttribute('aria-label','筛选 App / 进程');
 const choices=new Map(flowSelection().map(p=>[p.pid,p]));let available=[],loaded=false;
 const valid=()=>flowDialog.open&&body.contains(list)&&epoch===flowEpoch&&key===flowKey();
 function render(){list.replaceChildren();const visible=available.filter(p=>(p.name+' '+p.pid).toLowerCase().includes(search.value.toLowerCase()));for(const p of visible){const row=node('label',undefined,'flow-picker-row'),input=node('input');input.type=captureKind==='diagnostics'?'checkbox':'radio';input.name='capture-process';input.checked=choices.has(p.pid);input.onchange=()=>{if(input.checked){if(captureKind==='diagnostics'&&choices.size>=5&&!choices.has(p.pid)){input.checked=false;info.textContent='最多选择 5 个 App / 进程';return}if(captureKind!=='diagnostics')choices.clear();choices.set(p.pid,p)}else choices.delete(p.pid);info.textContent='已选择 '+choices.size+' 项';render()};row.append(input,node('span',p.name),node('small','PID '+p.pid,'hint'));list.append(row)}if(!visible.length)list.append(node('p',loaded?'没有匹配进程':'正在读取…','empty'))}
 async function load(){info.textContent='正在读取设备进程…';try{const rows=await request('/processes?device='+encodeURIComponent(device)+(captureKind==='tls'?'':'&platform=ios'));if(!valid())return;available=rows;loaded=true;info.textContent='已读取 '+rows.length+' 个进程';render()}catch(e){if(valid()){info.textContent='读取失败：'+e.message;list.replaceChildren(node('p','可点击“重新读取”重试。','empty'))}}}
 search.oninput=render;footer.append(button('重新读取',load));
 if(captureKind!=='tls')footer.append(button('全部 App / 进程',()=>{choices.clear();info.textContent='全部 App / 进程';render()}));
 footer.append(button('确认选择',async()=>{
  if(!valid())return;if(captureKind==='tls'&&choices.size!==1)throw Error('请选择一个明确的目标进程');
  if(!loaded&&choices.size)throw Error('请重新读取进程列表后选择');
  const chosen=[...choices.values()];if(chosen.some(p=>!available.some(x=>x.pid===p.pid)))throw Error('所选进程已结束，请重新选择');
  if(live&&captureKind==='pcap'){await request(recordPath(live.id,'/pcap-filter'),{process:String(chosen[0]?.pid||'')});if(!valid())return}
  flowSelections.set(key,chosen);flowDialog.close();syncFlow();
 },'primary'));body.append(search,info,list,footer);await load();
}
async function discoverFlowPages(force=false){
 if(kind!=='inspector'||!$('device').value||activeFlow())return;if(flowTargetLoading&&!force)return;
 const generation=++flowTargetGeneration,key=flowKey(),device=$('device').value,platform=$('device').selectedOptions[0]?.dataset.platform;flowTargetLoading=true;
 flowPages.hidden=false;flowPages.replaceChildren(node('p','正在发现设备上已打开的网页…','hint'));
 try{const pages=await request('/targets?device='+encodeURIComponent(device)+'&platform='+encodeURIComponent(platform));if(generation!==flowTargetGeneration||key!==flowKey())return;
  selectOptions($('target'),pages.map(t=>({id:JSON.stringify(t),label:t.title||t.url||t.id})),'请选择页面');
  flowPages.replaceChildren(node('h3','选择页面'));const items=node('div',undefined,'flow-page-list');
  for(const t of pages){const row=node('div',undefined,'flow-page');const text=node('div');text.append(node('b',t.title||'未命名页面'),node('p',t.url||t.id||'','hint'));row.append(text,button('打开检查器',async()=>{$('target').value=JSON.stringify(t);await runFlow()}));items.append(row)}
  if(!pages.length)items.append(node('p','尚未发现可检查页面。请在手机上打开目标网页，并开启网页检查器 / WebView 调试。','hint'));
  flowPages.append(items,button('刷新页面',()=>discoverFlowPages(true)));
 }catch(e){if(generation===flowTargetGeneration&&key===flowKey())flowPages.replaceChildren(node('p',e.message,'workbench-error'),button('重试页面发现',()=>discoverFlowPages(true)),button('连接帮助',()=>openFlowHelp()))}
 finally{if(generation===flowTargetGeneration)flowTargetLoading=false}
}
const flowBaseChoose=choose;choose=function(value){if(flowBusy){alert('正在准备当前设备，请等待完成后切换。');return}closeFlowDialog();++flowEpoch;++flowTargetGeneration;flowTargetLoading=false;flowItem=null;flowContext='';flowNotice.hidden=true;flowPages.replaceChildren();flowBaseChoose(value);$('setup').hidden=true;syncFlow(null);flowContext=flowKey();refreshDevices().then(()=>{if(kind==='inspector')discoverFlowPages()}).catch(e=>flowError(e.message));};
const flowBaseFill=fillDevices;fillDevices=function(){const before=flowKey();flowBaseFill();const after=flowKey();if(after!==flowContext){flowContext=after;selectOptions($('target'),[],'请选择页面');flowNotice.hidden=true;if(kind==='inspector')discoverFlowPages()}syncFlow();};
const flowBaseChange=$('device').onchange;$('device').onchange=()=>{flowBaseChange();flowContext=flowKey();flowNotice.hidden=true;syncFlow();if(kind==='inspector')discoverFlowPages(true)};
const flowBaseControls=setCaptureControls;setCaptureControls=function(item){flowBaseControls(item);syncFlow(item)};
const flowBaseEnter=enterSession;enterSession=async function(item){
 closeFlowDialog();const c=item.config||{};const ids=item.kind==='pcap'?(c.processFilter&&/^\d+$/.test(c.processFilter)?[Number(c.processFilter)]:[]):item.kind==='diagnostics'?(c.diagnosticPids||[]):item.kind==='tls'?[c.pid]:[];
 await flowBaseEnter(item);flowSelections.set(flowKey(),ids.filter(Boolean).map(pid=>({pid,name:'已选进程'})));flowContext=flowKey();syncFlow(item);
};
// Keep the full workspace state while filters temporarily live in a dialog.
const flowBaseShell=shell;shell=function(item){closeFlowDialog();const w=flowBaseShell(item);$('review').querySelector('.display-filters').open=false;return w};
// PCAP uses the same App selector before and during capture, not a second form.
const flowBaseActions=renderSessionActions;renderSessionActions=function(w){flowBaseActions(w);if(w.liveProcess)w.liveProcess.scope.hidden=true;};
// Return/help keep a running task intact, consistent with the host's module
// contract. Starting another round never silently stops an existing session.
modeHistory.classList.add('flow-history');modeHead.append(modeHistory);
syncFlow();
