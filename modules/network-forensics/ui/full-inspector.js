'use strict';
let iosInspectorMode='full';
const inspectorFlowConfig=captureFlowConfig;
captureFlowConfig=function(){const config=inspectorFlowConfig();if(config.kind==='inspector'&&config.platform==='ios')config.inspectorMode=iosInspectorMode;return config};
const inspectorFlowSettings=openFlowSettings;
openFlowSettings=function(part){
 inspectorFlowSettings(part);
 if(kind==='inspector'&&$('device').selectedOptions[0]?.dataset.platform==='ios'){
  const label=node('label','检查器界面'),select=options([['full','完整 WebKit 检查器'],['simple','基础网络 / 页面检查']],iosInspectorMode,()=>{iosInspectorMode=select.value},'检查器界面');label.append(select);flowDialogBody.prepend(label);
 }
};
function fullInspector(w){
 if(w.fullInspector)return;
 const panel=node('section',undefined,'full-inspector'),head=node('div',undefined,'section-head');
 const info=node('span','正在连接完整 WebKit 检查器…','hint'),frame=node('iframe');
 frame.title='完整 WebKit 检查器';frame.src='/webkit/index.html?session='+encodeURIComponent(w.key)+'&version='+encodeURIComponent(w.item.connection?.systemVersion||'18.4');
 const bigger=button('展开检查器',()=>{const active=panel.classList.toggle('inspector-expanded');bigger.textContent=active?'退出展开':'展开检查器'});
 head.append(node('b','WebKit 完整检查器'),bigger);panel.append(head,info,frame);w.inspector.append(panel);w.fullInspector=panel;
 const receive=event=>{
  if(event.origin!==location.origin||event.source!==frame.contentWindow||event.data?.source!=='packagetrace-webkit'||event.data.session!==w.key)return;
  const data=event.data;
  if(data.type==='status'){info.textContent=data.text;info.className=data.error?'workbench-error':'hint'}
  if(data.type==='close'){panel.classList.remove('inspector-expanded');bigger.textContent='展开检查器'}
  if(data.type==='download'&&/^exports\/inspector-[a-f0-9]{32}\.[a-z]+$/.test(data.relative))download('/sessions/'+w.key+'/file/'+data.relative);
 };
 window.addEventListener('message',receive);
 const observer=new MutationObserver(()=>{if(!panel.isConnected){window.removeEventListener('message',receive);observer.disconnect()}});observer.observe(document.body,{childList:true,subtree:true});
}
const basicUpdateInspector=updateInspector;
updateInspector=async function(w){
 if(w.item.config?.inspectorMode==='full'&&w.item.config.platform==='ios'){
  if(w.item.state==='running'){fullInspector(w);return}
  if(w.fullInspector)return;
 }
 return basicUpdateInspector(w);
};
