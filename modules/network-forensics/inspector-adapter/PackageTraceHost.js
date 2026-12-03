// PackageTrace transport adapter. WebKit resources retain their own notices.
'use strict';
(() => {
 const key=new URLSearchParams(location.search).get('session');
 if(!/^[a-f0-9]{32}$/.test(key||''))throw Error('缺少有效检查任务');
 const api='/api/network/sessions/'+key;
 let channel=null,cursor=0,closed=false,started=false,queue=[],sending=false;
 const notify=(type,value)=>parent.postMessage({source:'packagetrace-webkit',session:key,type,...value},location.origin);
 const status=(text,error=false)=>notify('status',{text,error});
 async function request(path,payload){const r=await fetch(api+path,{method:payload===undefined?'GET':'POST',headers:payload===undefined?{}:{'Content-Type':'application/json'},body:payload===undefined?undefined:JSON.stringify(payload)});const value=await r.json();if(!r.ok)throw Error(value.detail||'检查器请求失败');return value}
 function fail(error){if(closed)return;closed=true;status(error.message||String(error),true)}
 async function send(){
  if(sending||!channel||closed)return;sending=true;
  try{while(queue.length&&!closed){const message=queue.shift();await request('/inspector-wire',{action:'send',channel,message})}}
  catch(e){fail(e)}finally{sending=false}
 }
 async function poll(){
  while(!closed){
   try{const value=await request('/inspector-feed?channel='+channel+'&after='+cursor);
    for(const message of value.messages)InspectorBackend.dispatch(message);
    cursor=value.cursor;
    if(!['running','starting'].includes(value.state)){fail(Error(value.error||'采集已结束。完整检查器已断开，已保存的数据可在采集记录查看。'));break}
    await new Promise(resolve=>setTimeout(resolve,value.messages.length>=100?0:100));
   }catch(e){fail(e)}
  }
 }
 InspectorFrontendHost.connect=function(){
  if(started)return;started=true;
  request('/inspector-wire',{action:'attach'}).then(v=>{channel=v.channel;status('已连接 · iOS '+packageTraceProtocol.version+' / 协议 '+packageTraceProtocol.selected+(packageTraceProtocol.olderDefinition?' · 使用现有较早定义，新增命令可能不可用':''));send();poll()}).catch(fail);
 };
 InspectorFrontendHost.sendMessageToBackend=function(raw){
  if(closed)return;
  if(queue.length>=256){fail(Error('检查器发送队列已满，请结束任务并重新连接'));return}
  queue.push(typeof raw==='string'?JSON.parse(raw):raw);send();
 };
 InspectorFrontendHost.save=function(values){
  (async()=>{for(const value of values){const saved=await request('/inspector-export',value);notify('download',{relative:saved.file});status('已保存到任务目录：'+saved.file)}})().catch(e=>status(e.message,true));
 };
 InspectorFrontendHost.openURLExternally=function(url){status('页面链接：'+String(url)+'（可复制到浏览器打开）')};
 InspectorFrontendHost.closeWindow=function(){notify('close',{})};
 InspectorFrontendHost.isUnderTest=()=>false;
 window.addEventListener('pagehide',()=>{closed=true;queue=[]});
 // WebKit canvas API compatibility for Chromium/WebView2.
 if(!Document.prototype.getCSSCanvasContext)Document.prototype.getCSSCanvasContext=function(type,id,width,height){const canvas=document.createElement('canvas');canvas.width=width;canvas.height=height;return canvas.getContext(type)};
 if(!CSSStyleDeclaration.prototype.getPropertyCSSValue){window.CSSPrimitiveValue={CSS_PX:5};CSSStyleDeclaration.prototype.getPropertyCSSValue=function(name){return {getFloatValue:()=>parseFloat(this.getPropertyValue(name))||0}}}
})();
