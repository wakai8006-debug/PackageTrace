'use strict';
// USB delivery is the primary phone workflow. Export remains a fallback.
const phonePanel=node('section',undefined,'phone-onboarding');phonePanel.id='phoneOnboarding';
const phoneHeading=node('div',undefined,'section-head');phoneHeading.append(node('h3','手机快速接入'),node('span','USB 识别 · 直接传送证书','badge'));
const phoneRow=node('div',undefined,'row'),phoneLabel=node('label','连接的手机','grow'),phoneDevice=node('select');phoneDevice.id='phoneDevice';phoneDevice.setAttribute('aria-label','代理采集手机');phoneLabel.append(phoneDevice);
const phoneRefresh=button('重新识别',()=>refreshDevices());phoneRow.append(phoneLabel,phoneRefresh);
const phoneHint=node('p','用数据线连接并解锁手机；唯一设备会自动选中。','hint');phoneHint.id='phoneHint';
const phoneProgress=node('div',undefined,'phone-progress');phoneProgress.id='phoneProgress';
const phoneMessage=node('p');phoneMessage.id='phoneMessage';
const phoneButtons=node('div',undefined,'toolbar'),phoneInstall=button('一键准备证书',()=>phoneAction('install'),'primary'),phoneCheck=button('重新检查',()=>phoneAction('status'));
const phoneDriverHelp=button('打开 Apple 设备支持安装说明',()=>request('/open-help',{topic:'apple'}));phoneDriverHelp.hidden=true;
phoneInstall.id='phoneInstall';phoneCheck.id='phoneCheck';phoneButtons.append(phoneInstall,phoneCheck,phoneDriverHelp);
const phoneInfo=node('details');phoneInfo.append(node('summary','证书指纹与操作记录'));const phoneFingerprint=node('pre',undefined,'detail');phoneInfo.append(phoneFingerprint);
const phoneNext=node('div',undefined,'phone-next');phoneNext.id='phoneNext';const phoneAddress=node('select');phoneAddress.setAttribute('aria-label','手机代理服务器');
const phoneEndpoint=node('p',undefined,'proxy-endpoint');phoneNext.append(node('b','最后：连接采集代理'),node('p','手机与电脑连接同一网络，在手机 Wi-Fi 的手动代理中填写以下地址和端口，再开始抓包。','hint'),phoneAddress,phoneEndpoint);
const phoneSteps=node('div',undefined,'phone-steps'),phoneBody=node('div',undefined,'phone-body');phoneSteps.append(phoneProgress,phoneMessage,phoneButtons,phoneInfo);phoneBody.append(phoneSteps,phoneNext);
phonePanel.append(phoneHeading,phoneRow,phoneHint,phoneBody);
const proxyAdvanced=node('details');proxyAdvanced.append(node('summary','代理监听设置 / 电脑采集'),$('proxyFields').querySelector('.form-grid'));
$('caButton').textContent='导出 PEM';
const caFallback=node('details');caFallback.append(node('summary','备用：导出证书文件'),$('caButton'),button('导出 CER',()=>download('/certificate/cer')),button('导出 iPhone 描述文件',()=>download('/certificate/mobileconfig')),$('caInfo'));
$('proxyFields').replaceChildren(phonePanel,proxyAdvanced,caFallback);
let phoneBusy=false,phoneGeneration=0,phoneReport=null,deviceRefreshPending=null,lastPhoneCheck=0;
function phoneSelection(){const o=phoneDevice.selectedOptions[0];return o?.value?{device:o.dataset.device,platform:o.dataset.platform}:null}
function phoneSame(p){const s=phoneSelection();return !!s&&s.device===p.device&&s.platform===p.platform}
function phoneIsVisible(){return activePage==='capture'&&kind==='proxy'&&(!$('setup').hidden||!!$('flowDialog')?.open&&$('flowDialog').contains(phonePanel))}
function phoneLabels(report){
 phoneReport=report;phoneProgress.replaceChildren();
 for(const [text,passed] of [['识别手机',!!phoneSelection()],['传送证书',!!(report?.transferred||report?.submitted||report?.installed)],['手机确认',!!report?.trustVerified]])phoneProgress.append(node('span',(passed?'✓ ':'○ ')+text,passed?'passed':''));
 phoneMessage.textContent=report?.message||(phoneSelection()?'点击“一键准备证书”。电脑负责配对请求与证书传送，手机上只需完成系统要求的确认。':'先连接手机；识别后会展示对应的证书准备步骤。');
 phoneMessage.className=report?.state==='failed'?'workbench-error':'hint';
 phoneInfo.hidden=!report?.sha256;phoneFingerprint.textContent=report?.sha256?['证书：'+report.name,'SHA-256：'+report.sha256,report.platform==='ios'&&report.profileIdentifier&&'iPhone 描述文件：'+report.profileIdentifier,report.platform==='android'&&'手机文件：'+report.phonePath,report.action==='install'&&report.id&&'已保存操作编号：'+report.id,'安装状态：'+(report.installed===true?'已由手机描述文件列表确认':report.installed===false?'尚未确认安装':'未知'),'完全信任：尚未自动验证'].filter(Boolean).join('\n'):'';
 phoneInstall.disabled=phoneBusy||!phoneSelection();phoneCheck.disabled=phoneBusy||!phoneSelection();phoneDevice.disabled=phoneBusy;phoneRefresh.disabled=phoneBusy;
 phoneNext.hidden=!phoneSelection();
}
function updatePhoneEndpoint(){phoneEndpoint.textContent=phoneAddress.value?'服务器 '+phoneAddress.value+'    端口 '+$('port').value:'未取得可用局域网地址，请检查电脑网络连接。';}
async function phoneNetworkInfo(){try{const info=await request('/connection-info');selectOptions(phoneAddress,info.addresses.map(a=>({id:a.ip,label:a.ip+' · '+a.name})));updatePhoneEndpoint()}catch(e){phoneEndpoint.textContent=e.message}}
phoneAddress.onchange=updatePhoneEndpoint;$('port').addEventListener('input',updatePhoneEndpoint);
function fillPhoneDevices(){
 const old=phoneDevice.value,items=[...devices.ios.map(d=>({...d,platform:'ios'})),...devices.android.map(d=>({...d,platform:'android'}))];
 selectOptions(phoneDevice,items.map(d=>({id:d.platform+':'+d.id,label:d.name+' · '+(d.platform==='ios'?'iPhone / iPad':'Android / ADB 兼容鸿蒙')+' · '+d.id+(d.state==='unauthorized'?' · 待手机授权':d.state==='offline'?' · 离线':'')})),'连接手机后自动识别');
 for(const o of phoneDevice.options){const d=items.find(d=>d.platform+':'+d.id===o.value);if(d){o.dataset.platform=d.platform;o.dataset.device=d.id}}
 if(!old&&items.length===1)phoneDevice.value=items[0].platform+':'+items[0].id;
 const changed=phoneDevice.value!==old;
 if(changed){++phoneGeneration;phoneReport=null;if(phoneSelection())$('listenHost').value='0.0.0.0'}
 phoneHint.textContent=items.length?(items.length===1?'已自动选中唯一手机；电脑端不用另外导出或传送文件。':'检测到多部手机，请确认本次采集对象。'):'用数据线连接并解锁手机。iPhone 需信任电脑；Android 需允许 USB 调试。';
 phoneDriverHelp.hidden=!!items.length||devices.channels?.ios?.state!=='unavailable';
 if(!items.length&&devices.channels?.ios?.message)phoneHint.textContent+=' '+devices.channels.ios.message;
 if(!items.length&&devices.channels?.android?.message)phoneHint.textContent+=' '+devices.channels.android.message;
 phoneLabels(phoneReport);
 if(changed&&phoneSelection()&&phoneIsVisible())phoneAction('status').catch(e=>alert(e.message));
}
phoneDevice.onchange=()=>{++phoneGeneration;phoneReport=null;if(phoneSelection())$('listenHost').value='0.0.0.0';phoneLabels(null);if(phoneSelection())phoneAction('status').catch(e=>alert(e.message))};
async function phoneAction(action){
 const p=phoneSelection();if(!p||phoneBusy)return;const generation=++phoneGeneration;phoneBusy=true;phoneLabels(phoneReport);lastPhoneCheck=Date.now();
 phoneMessage.textContent=action==='install'?'正在连接所选手机并传送证书；请保持解锁，留意手机上的信任或安装提示…':'正在检查所选手机…';
 try{const report=await request('/mobile-certificate',{...p,action,...(action==='install'?{confirmation:p.device}:{})});if(generation===phoneGeneration&&phoneSame(p))phoneLabels(report)}
 catch(e){if(generation===phoneGeneration&&phoneSame(p))phoneLabels({state:'failed',message:'本次未完成：'+e.message+'。可在处理手机提示后重试；不会自动改为其他设备。'})}
 finally{phoneBusy=false;phoneLabels(phoneReport)}
}
const beforePhoneFill=fillDevices;fillDevices=function(){const previous=$('device').value;beforePhoneFill();for(const id of ['device','toolDevice']){const el=$(id),available=[...el.options].filter(o=>o.value&&!o.disabled);if(!el.value&&available.length===1)el.value=available[0].value}if(previous!==$('device').value)$('device').onchange();fillPhoneDevices()};
// Debounce parallel refresh callers; unchanged discovery must not reset the user's process/page selections.
refreshDevices=async function(){
 if(deviceRefreshPending)return deviceRefreshPending;
 deviceRefreshPending=(async()=>{const next=await request('/devices'),changed=JSON.stringify(next)!==JSON.stringify(devices);devices=next;if(changed)fillDevices();
 const channels=activePage==='device'?['ios']:kind==='tls'?['frida']:kind==='inspector'?['ios','android']:kind==='proxy'?[]:['ios'];
 const errors=devices.channels?channels.map(c=>devices.channels[c]?.message).filter(Boolean):(devices.errors||[]);
 if(channels.some(c=>devices[c]?.length))alert('');else if(channels.length&&errors.length)alert(errors.join('\n'));
 })();try{await deviceRefreshPending}finally{deviceRefreshPending=null}
};
$('refreshDevices').onclick=action(refreshDevices);$('refreshToolDevices').onclick=action(refreshDevices);
const beforePhoneChoose=choose;choose=function(value){beforePhoneChoose(value);if(value==='proxy'){phoneNetworkInfo();refreshDevices().catch(e=>alert(e.message));if(phoneSelection()&&!phoneReport)phoneAction('status')}};
phoneLabels(null);fillPhoneDevices();
async function phoneWatch(){try{
 if(!document.hidden&&activePage==='capture'&&!phoneBusy&&!(typeof activeFlow==='function'&&activeFlow())&&!$('start').disabled){
  await refreshDevices();
  if(phoneIsVisible()&&phoneSelection()&&phoneReport?.platform==='ios'&&phoneReport?.state==='awaiting_phone'&&Date.now()-lastPhoneCheck>8000)await phoneAction('status');
 }
}catch(_){}finally{setTimeout(phoneWatch,5000)}}setTimeout(phoneWatch,5000);
$('guideView').querySelector('details').innerHTML='<summary>手机证书与 HTTPS 代理</summary><p>进入 HTTPS代理抓包，插入并解锁手机，工具会自动识别；多设备时选择本次目标。点击“一键准备证书”，无需在电脑导出再传到手机。</p><p>iPhone：按手机提示信任电脑、安装包迹描述文件，然后核对“设置 → 通用 → 关于本机 → 证书信任设置”。USB 下发后可点“重新检查”，工具核对本工作空间的描述文件标识。</p><p>Android / ADB 兼容鸿蒙：开启 USB 调试并授权电脑。工具内置 ADB，自动复用已有连接；证书直接保存到手机 Download 并校验内容，随后请求打开安装相关设置。Android 11 及以后在“安全设置 → 安装证书 → CA 证书”选择 PackageTrace-CA 文件；厂商菜单名称可能不同。</p><p>手机和电脑连接同一网络，将手机 Wi-Fi 手动代理填写为页面列出的电脑地址和端口，点击开始抓包。连接成功、文件送达不等于所有 App 已信任证书。结束后还原手机代理并按流程移除本次 CA。电脑采集及文件导出放在下面的备用设置中。</p>';
