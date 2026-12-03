'use strict';
// The original rule and script contracts are processed by NetworkCore (Go).
const compatRange=$('urlFilter').closest('details');
$('urlFilter').closest('label').classList.add('compat-legacy-field');$('methodFilter').closest('label').classList.add('compat-legacy-field');
const compatFields=node('div',undefined,'compat-fields'),compatMethods=node('div',undefined,'compat-methods');
const [ruleTypeLabel,ruleType]=field('URL 匹配方式');ruleType.replaceWith(options([['0','通配符'],['1','正则表达式']],'0',()=>{},'URL 匹配方式'));
const compatRuleType=ruleTypeLabel.querySelector('select');compatRuleType.id='captureRuleType';
const compatRuleLabel=node('label','URL 规则 · 每行一条，留空采集全部'),compatRules=node('textarea');compatRules.id='captureRules';compatRules.rows=4;compatRules.placeholder='*example.com/api/*\n*example.org/*';compatRuleLabel.append(compatRules);
const methodChecks=new Map();for(const method of ['GET','POST','PUT','DELETE','HEAD','PATCH','OPTIONS','TRACE','CONNECT']){const label=node('label',method),input=node('input');input.type='checkbox';input.value=method;input.setAttribute('aria-label','采集 '+method);label.prepend(input);methodChecks.set(method,input);compatMethods.append(label)}
const methodLabel=node('div','HTTP 方法 · 不选表示全部','hint');compatFields.append(ruleTypeLabel,compatRuleLabel,methodLabel,compatMethods,node('p','多条 URL 满足任一条即可；同时符合所选 HTTP 方法。规则影响实际采集，显示筛选在“搜索”中设置。','hint'));compatRange.querySelector('.form-grid').before(compatFields);
const scriptFlags=node('div',undefined,'toolbar'),scriptEnabled=node('input'),scriptEnabledLabel=node('label','启用修改脚本');scriptEnabled.type='checkbox';scriptEnabled.id='scriptEnabled';scriptEnabledLabel.prepend(scriptEnabled);
const scriptFormat=options([['sniffmaster','SniffMaster 兼容'],['packagetrace','包迹旧版脚本']],'sniffmaster',()=>{},'脚本接口格式');scriptFormat.id='scriptFormat';
scriptFlags.append(scriptEnabledLabel,scriptFormat,button('恢复默认脚本',async()=>{const template=await request('/script-template');$('script').value=template.script;scriptFormat.value=template.format;compatScriptMessage.textContent='已载入默认模板；点击保存后生效。'}));
$('scriptFields').querySelector('summary').after(scriptFlags);
$('scriptFields').querySelector('p.hint').textContent='SniffMaster 格式：URL、Header（字符串数组）、Body、IsBase64Body、StatusCode 和 filterUrl()。使用 Go/Goja 执行；修改前后及脚本日志分别保存。';
const compatRangeMessage=node('p',undefined,'hint'),compatScriptMessage=node('p',undefined,'hint');
let compatDraft={captureFilter:{method:[],rule:[],ruleType:0},script:'',scriptFormat:'sniffmaster',scriptEnabled:false,scriptUrlFilter:''},compatApplying=false;
function compatLoad(c){compatDraft={captureFilter:c.captureFilter||{method:c.methodFilter?[c.methodFilter]:[],rule:c.urlFilter?[c.urlFilter]:[],ruleType:0},script:c.script||'',scriptFormat:c.scriptFormat||'packagetrace',scriptEnabled:c.scriptEnabled??!!c.script,scriptUrlFilter:c.scriptUrlFilter||''};compatDraw()}
function compatDraw(){compatRuleType.value=String(compatDraft.captureFilter.ruleType);compatRules.value=compatDraft.captureFilter.rule.join('\n');for(const [method,input] of methodChecks)input.checked=compatDraft.captureFilter.method.includes(method);$('script').value=compatDraft.script;scriptFormat.value=compatDraft.scriptFormat;scriptEnabled.checked=compatDraft.scriptEnabled;$('scriptUrlFilter').value=compatDraft.scriptUrlFilter;compatRangeMessage.textContent='';compatScriptMessage.textContent=''}
function compatRead(part){return part==='filter'?{captureFilter:{method:[...methodChecks].filter(([,i])=>i.checked).map(([m])=>m),rule:compatRules.value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean),ruleType:Number(compatRuleType.value)}}:{script:$('script').value,scriptFormat:scriptFormat.value,scriptEnabled:scriptEnabled.checked,scriptUrlFilter:$('scriptUrlFilter').value.trim()}}
async function compatApply(part){
 const item=flowItem,key=item?.id,message=part==='filter'?compatRangeMessage:compatScriptMessage,proposal={...compatDraft,...compatRead(part)};
 compatApplying=true;syncFlow();message.textContent='正在检查并应用…';
 try{const live=item?.state==='running';const result=await request(live?recordPath(key,'/proxy-config'):'/proxy-config/validate',proposal);if(key!==flowItem?.id)throw Error('会话已切换，请重新打开设置');compatDraft=result.config;if(live){flowItem.config={...flowItem.config,...compatDraft};if(workbench?.key===key)workbench.item.config={...workbench.item.config,...compatDraft}}message.textContent=live?'已应用 · 规则版本 '+result.revision+'。采集范围用于随后新请求，已接收请求的响应继续保留。':'已保存，下次开始采集时生效。'}
 catch(e){message.textContent='未应用：'+e.message+'。请核对提示与当前采集状态。'}
 finally{compatApplying=false;syncFlow()}
}
const compatApplyFilter=button('保存过滤设置',()=>compatApply('filter'),'primary'),compatApplyScript=button('保存脚本设置',()=>compatApply('script'),'primary');compatApplyFilter.id='applyCaptureFilter';compatApplyScript.id='applyProxyScript';
compatRange.append(compatApplyFilter,compatRangeMessage);$('scriptFields').append(compatApplyScript,compatScriptMessage);
const compatBaseConfig=captureFlowConfig;captureFlowConfig=function(){return {...compatBaseConfig(),...(kind==='proxy'?compatDraft:{})}};
const compatBaseOpen=openFlowSettings;openFlowSettings=function(part){if(kind==='proxy')compatDraw();compatBaseOpen(part);syncFlow()};
const compatBaseEnter=enterSession;enterSession=async function(item){if(item.kind==='proxy')compatLoad(item.config||{});await compatBaseEnter(item)};
const compatBaseSync=syncFlow;syncFlow=function(item=flowItem){compatBaseSync(item);compatFields.hidden=kind!=='proxy';compatApplyFilter.hidden=kind!=='proxy';if(kind!=='proxy')return;const canEdit=!flowBusy&&!compatApplying&&(!activeFlow()||item?.state==='running');flowFilter.disabled=!canEdit;flowScripts.disabled=!canEdit;for(const el of [...compatFields.querySelectorAll('input,select,textarea'),...$('scriptFields').querySelectorAll('input,select,textarea,button')])el.disabled=!canEdit;for(const id of ['maxMiB','bodyLimitKiB'])$(id).disabled=!!activeFlow();compatApplyFilter.disabled=!canEdit;compatApplyScript.disabled=!canEdit;compatApplyFilter.textContent=item?.state==='running'?'应用到当前采集':'保存过滤设置';compatApplyScript.textContent=item?.state==='running'?'应用到当前采集':'保存脚本设置';if(compatApplying)$('start').disabled=true;};
recordTypes['script-log']='脚本日志';compatDraw();syncFlow();
