'use strict';
// Progressive device preparation and display-only query builder.
const setupGuide=node('section',undefined,'ios-setup-guide');setupGuide.hidden=true;
const guideHead=node('div',undefined,'section-head'),guideState=node('span','尚未检查','badge'),guideBody=node('div');
guideHead.append(node('h3','iPhone 接入引导'),guideState);const guideTools=node('div',undefined,'toolbar');
let guideGeneration=0,guideTimer=null,guideReport=null;
const iosApplicable=()=>['pcap','diagnostics'].includes(kind)||(kind==='inspector'&&$('device').selectedOptions[0]?.dataset.platform!=='android');
const setupPayload=()=>({device:$('device').value,kind,rsdHost:kind==='diagnostics'?rsdHost.value.trim():'',rsdPort:Number(rsdPort.value)});
const guideVisible=()=>activePage==='capture'&&iosApplicable();
function guideCurrent(g,p){return g===guideGeneration&&guideVisible()&&p.device===$('device').value&&p.kind===kind}
async function readSetup(){
 const generation=++guideGeneration,payload=setupPayload();if(!guideVisible())return;
 guideState.textContent='正在检查';guideBody.replaceChildren(node('p','正在检查设备服务、手机授权及此采集方式所需设置…','hint'));
 try{const report=await request('/ios-setup',payload);if(!guideCurrent(generation,payload))return;guideReport=report;drawSetup(report)}
 catch(e){if(guideCurrent(generation,payload)){guideState.textContent='检查未完成';guideBody.replaceChildren(node('p',e.message,'workbench-error'))}}
}
function scheduleSetup(){clearTimeout(guideTimer);++guideGeneration;setupGuide.hidden=!guideVisible();if(!setupGuide.hidden){guideReport=null;guideState.textContent='等待检查';guideBody.replaceChildren();channelCheck.disabled=true;channelCheck.hidden=kind!=='diagnostics';iosProcessPanel.hidden=true;diagnostic.hidden=true;guideTimer=setTimeout(()=>{if(!selected||!workbench||!['starting','running','stopping'].includes(workbench.item.state))readSetup()},180)}}
function helpButton(text,topic){return button(text,()=>request('/open-help',{topic}))}
async function setupOperation(operation){
 const p=setupPayload(),label={pair:'请求手机信任',mount:'下载匹配镜像并挂载到手机','developer-reveal':'显示开发者模式开关'}[operation];
 if(operation!=='pair'&&!confirm('对 '+p.device+' 执行“'+label+'”？'+(operation==='mount'?'这会下载文件并挂载到选定手机。':'')))return;
 guideState.textContent='处理中';await request('/device-operation',{...p,operation,confirmation:p.device});if(p.device===$('device').value&&p.kind===kind)await readSetup();
}
function drawSetup(report){
 guideBody.replaceChildren();const done=report.checks.filter(x=>x.state==='passed');const next=report.checks.find(x=>x.id===report.next);
 guideState.textContent=report.ready?'准备项已检查':'还需完成设置';
 if(report.info)guideBody.append(node('p',report.info.name+' · iOS '+report.info.version+' · '+report.info.model,'hint'));
 if(done.length){const badges=node('div',undefined,'setup-passed');for(const c of done)badges.append(node('span','✓ '+c.title));guideBody.append(badges)}
 const item=next||report.checks.find(x=>x.id==='tunnel');
 if(item){const step=node('div',undefined,'setup-next');step.append(node('b',(next?'下一步：':'接下来：')+item.title),node('p',item.message));const actions=node('div',undefined,'toolbar');
  if(item.action==='apple-help')actions.append(helpButton('打开 Apple 安装说明','apple'));
  if(['pair','mount','developer-reveal'].includes(item.action))actions.append(button({pair:'请求配对',mount:'自动匹配并挂载','developer-reveal':'显示开发者模式'}[item.action],()=>setupOperation(item.action),'primary'));
  if(item.action==='profile')actions.append(helpButton('打开官方描述文件下载页','profile'),button('选择并安装描述文件',()=>{diagnostic.open=true;profileFile.scrollIntoView({block:'center'});profileFile.focus()}));
  if(item.action==='targets')actions.append(button('读取已打开的页面',()=>$('refreshTargets').click()));
  step.append(actions);guideBody.append(step);
 }
 const remaining=report.checks.filter(x=>x!==item&&x.state!=='passed');if(remaining.length){const details=node('details');details.append(node('summary','后续准备 · '+remaining.length+' 项'));for(const c of remaining)details.append(node('p',c.title+'：'+c.message,'hint'));guideBody.append(details)}
 if(report.services?.length)guideBody.append(node('p','电脑服务：'+report.services.map(s=>s.name+' · '+s.status).join('，'),'hint'));
 const paired=report.checks.some(x=>x.id==='trust'&&x.state==='passed');channelCheck.hidden=kind!=='diagnostics';channelCheck.disabled=!paired;iosProcessPanel.hidden=!paired||!['pcap','diagnostics'].includes(kind);diagnostic.hidden=!paired||kind!=='diagnostics';
}
const channelCheck=button('连接测试',async()=>{const generation=guideGeneration,p=setupPayload();guideState.textContent='正在连接';try{const result=await request('/ios-channel-check',p);if(guideCurrent(generation,p)){guideState.textContent='通道连接通过';guideBody.append(node('p',result.notice,'setup-success'))}}catch(e){if(guideCurrent(generation,p)){guideState.textContent='连接未完成';guideBody.append(node('p',e.message,'workbench-error'))}}});
guideTools.append(button('重新检查接入条件',readSetup),channelCheck);setupGuide.append(guideHead,guideBody,guideTools);iosProcessPanel.before(setupGuide);
diagnostic.open=false;rsdDetails.querySelector('summary').textContent='已有 RSD 隧道（高级 / 可选）';
const beforeGuideChoose=choose;choose=function(value){beforeGuideChoose(value);scheduleSetup()};
const beforeGuideFill=fillDevices;fillDevices=function(){const prev=$('device').value;beforeGuideFill();if([...$('device').options].some(o=>o.value===prev&&!o.disabled))$('device').value=prev;scheduleSetup()};
const beforeGuideChange=$('device').onchange;$('device').onchange=()=>{beforeGuideChange();scheduleSetup()};
const beforeGuideControls=setCaptureControls;setCaptureControls=function(item){beforeGuideControls(item);if(item&&['starting','running','stopping'].includes(item.state)){clearTimeout(guideTimer);++guideGeneration;setupGuide.hidden=true}};
rsdHost.addEventListener('change',scheduleSetup);rsdPort.addEventListener('change',scheduleSetup);

const ruleFields={url:'URL',method:'请求方法',status:'状态码',pid:'PID',type:'记录类型',summary:'记录摘要',contentType:'内容类型',requestBody:'HTTP 请求正文',responseBody:'HTTP 响应正文',body:'HTTP 双向正文',library:'TLS 库',context:'上下文指针',direction:'读写方向',remoteAddress:'远端 IP',remotePort:'远端端口',connectionId:'网络连接编号',source:'源地址',destination:'目标地址',sourcePort:'源端口',destinationPort:'目标端口',protocol:'协议'};
const ruleOps={contains:'包含',not_contains:'不包含',equals:'等于',not_equals:'不等于',glob:'通配符',regex:'正则匹配',not_regex:'正则不匹配',gt:'大于',gte:'大于等于',lt:'小于',lte:'小于等于'};
const beforeAdvancedShell=shell;shell=function(item){const w=beforeAdvancedShell(item),panel=node('details',undefined,'advanced-filters');panel.append(node('summary','高级组合筛选'));
 const mode=options([['all','全部满足（AND）'],['any','任一满足（OR）']],'all',()=>{},'组合条件关系'),rows=node('div'),message=node('p','组合条件与上方基础筛选同时生效；仅筛选显示，原始文件保持不变。','hint');
 const draft=[];
 function addRule(){if(draft.length>=12){message.textContent='最多添加 12 个条件';return}const row=node('div',undefined,'filter-rule'),field=options(Object.entries(ruleFields),'url',()=>{},'条件字段'),op=options(Object.entries(ruleOps),'contains',()=>{},'匹配方式'),value=node('input'),sensitive=node('input'),caseLabel=node('label','区分大小写');value.placeholder='输入条件值';value.setAttribute('aria-label','条件值');sensitive.type='checkbox';caseLabel.className='case-toggle';caseLabel.prepend(sensitive);const entry={row,field,op,value,sensitive};draft.push(entry);row.append(field,op,value,caseLabel,button('移除',()=>{draft.splice(draft.indexOf(entry),1);row.remove()}));rows.append(row)}
 const actions=node('div',undefined,'toolbar');actions.append(button('添加条件',addRule),button('应用组合筛选',async()=>{
  const spec={mode:mode.value,rules:draft.map(r=>({field:r.field.value,op:r.op.value,value:r.value.value,caseSensitive:r.sensitive.checked}))};
  const advanced=spec.rules.length?JSON.stringify(spec):'',params=listParams(w);params.set('advanced',advanced);params.set('offset','0');
  try{await request(recordPath(w.key,'/records?'+params));if(!current(w))return;w.filters.advanced=advanced;w.checked.clear();offset=0;message.textContent=spec.rules.length?'已应用 '+spec.rules.length+' 个组合条件 · '+(spec.mode==='all'?'全部满足':'任一满足'):'未启用组合条件';message.className='hint';await refreshFor(w)}
  catch(e){message.textContent='未应用：'+e.message+'。列表仍使用上次成功的条件。';message.className='workbench-error'}
 },'primary'),button('清空组合条件',async()=>{draft.length=0;rows.replaceChildren();delete w.filters.advanced;offset=0;message.textContent='组合条件已清空';message.className='hint';await refreshFor(w)}));
 panel.append(mode,rows,actions,message,node('p','正则上限 256 字符；不满足格式或计算超时会明确提示。正文条件适用于已保存的 HTTP 正文。','hint'));$('review').querySelector('.display-filters').append(panel);return w;};
function endpoint(ip,port){return ip?(ip.includes(':')?'['+ip+']':ip)+':'+port:'未取得'}
