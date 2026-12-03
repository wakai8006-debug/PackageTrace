'use strict';
async function inspectCommand(w,method,params={}){
 if(w.item.state!=='running')throw Error('此检查会话已结束，可查看已保存事件；实时操作需要重新采集');
 const response=await request(recordPath(w.key,'/inspector'),{method,params});
 // The worker returns the actual CDP / WebKit envelope; protocol errors are not success.
 if(response?.error)throw Error(response.error.message||String(response.error));
 const result=response?.result??response;if(result?.error)throw Error(result.error.message||String(result.error));return result;
}
async function updateInspector(w){
 if(!w.inspector.dataset.ready){
  w.inspector.dataset.ready='1';w.inspectorTab='network';w.inspectorNetworkOffset=0;
  const head=node('div',undefined,'section-head');head.append(node('h3','网页检查'),node('span',w.item.connection?.page||w.item.config?.target?.title||'当前页面','hint'));
  const tabs=node('nav',undefined,'detail-tabs');w.inspectorBody=node('div',undefined,'inspector-body');w.inspector.append(head,tabs,w.inspectorBody);
  for(const [id,title] of [['network','网络'],['console','控制台'],['dom','页面结构 / 样式'],['sources','源码 / 断点'],['protocol','协议操作']]){const b=button(title,async()=>{w.inspectorTab=id;for(const x of tabs.children)x.classList.toggle('selected',x===b);w.inspectorBody.replaceChildren();await drawInspector(w,true)});if(id==='network')b.classList.add('selected');tabs.append(b)}
  await drawInspector(w,true);
 }else if(['network','console'].includes(w.inspectorTab))await drawInspector(w,false);
}
async function drawInspector(w,fresh){
 if(!current(w))return;const root=w.inspectorBody,tab=w.inspectorTab;
 const valid=()=>current(w)&&w.inspectorTab===tab;
 if(tab==='network'){
  if(fresh){w.networkList=node('div',undefined,'table-scroll');w.networkDetail=node('section');w.networkPager=node('div',undefined,'paging');root.append(w.networkList,w.networkPager,w.networkDetail)}
  const page=await request(recordPath(w.key,'/inspector-network?offset='+w.inspectorNetworkOffset));if(!valid())return;
  const table=node('table',undefined,'capture-table');const head=node('tr');for(const t of ['方法','状态','URL','大小','阶段'])head.append(node('th',t));const thead=node('thead');thead.append(head);table.append(thead);
  const tbody=node('tbody');for(const entry of page.items){const row=node('tr'),req=entry.request,res=entry.response;row.tabIndex=0;row.append(node('td',req.method||'—'),node('td',String(res.status||'—')),node('td',req.url||res.url||entry.requestId,'url-cell'),node('td',entry.encodedSize===undefined?'—':formatSize(entry.encodedSize)),node('td',({pending:'等待',finished:'完成',failed:'失败',redirect:'重定向',partial:'中途接入'})[entry.state]));row.onclick=()=>inspectorRequest(w,entry).catch(e=>alert(e.message));row.onkeydown=e=>{if(e.key==='Enter')row.click()};tbody.append(row)}table.append(tbody);w.networkList.replaceChildren(table);if(!page.items.length)w.networkList.append(node('p','等待页面发起网络请求；打开检查器之前的请求不会补录。','hint'));
  const prev=button('上一页',()=>{w.inspectorNetworkOffset=Math.max(0,w.inspectorNetworkOffset-100);return drawInspector(w,false)});prev.disabled=w.inspectorNetworkOffset===0;const next=button('下一页',()=>{w.inspectorNetworkOffset+=100;return drawInspector(w,false)});next.disabled=w.inspectorNetworkOffset+100>=page.total;w.networkPager.replaceChildren(prev,node('span',page.total+' 个请求（含重定向）','hint'),next);return;
 }
 if(tab==='console'){
  if(fresh){const input=node('textarea');input.rows=3;input.placeholder='在所选页面执行表达式，例如 document.title';input.setAttribute('aria-label','控制台表达式');const output=node('pre',undefined,'detail');w.consoleEvents=node('div',undefined,'console-events');root.append(input,button('执行表达式',async()=>{output.textContent=formattedJson(await inspectCommand(w,'Runtime.evaluate',{expression:input.value,returnByValue:true}));}),output,w.consoleEvents)}
  const page=await request(recordPath(w.key,'/records?type=inspector-event&limit=100&q=console&direction=desc'));if(!valid())return;w.consoleEvents.replaceChildren(node('h3','最近控制台事件'));
  for(const r of page.items){const event=r.data.event||{},p=event.params||{};if(!['Console.messageAdded','Runtime.consoleAPICalled','Runtime.exceptionThrown'].includes(event.method))continue;const text=p.message?.text||p.args?.map(a=>a.value??a.description??a.type).join(' ')||formattedJson(p);w.consoleEvents.append(node('pre',new Date(r.time).toLocaleTimeString()+'  '+text,'console-line'))}return;
 }
 if(!fresh)return;
 if(tab==='dom'){
  const tools=node('div',undefined,'toolbar'),tree=node('div',undefined,'dom-tree'),detail=node('section');root.append(tools,node('p','点击节点查看属性、样式或外层 HTML；仅读取所选目标页面。','hint'),tree,detail);
  const draw=async()=>{const result=await inspectCommand(w,'DOM.getDocument',{depth:3});if(!valid())return;tree.replaceChildren();if(result.root)tree.append(domNode(w,result.root,detail));else tree.append(node('pre',formattedJson(result),'detail'))};
  tools.append(button('读取页面结构',draw));return;
 }
 if(tab==='sources'){
  const toolbar=node('div',undefined,'toolbar'),scripts=options([['','请读取脚本列表']],'',()=>{},'网页脚本'),source=node('textarea');source.rows=15;source.readOnly=true;source.setAttribute('aria-label','脚本源码');source.className='source-code';const out=node('pre',undefined,'detail');
  const load=async()=>{await inspectCommand(w,'Debugger.enable');const page=await request(recordPath(w.key,'/records?type=inspector-event&event=Debugger.scriptParsed&limit=300'));if(!valid())return;const seen=new Set(),list=[];for(const r of page.items){const p=r.data.event?.params;if(p?.scriptId&&!seen.has(p.scriptId)){seen.add(p.scriptId);list.push({id:p.scriptId,label:p.url||'匿名脚本 '+p.scriptId})}}selectOptions(scripts,list,'选择脚本');out.textContent='列出最近 '+list.length+' 个脚本；完整协议事件保存在采集记录中。'};
  scripts.onchange=action(async()=>{if(scripts.value){const v=await inspectCommand(w,'Debugger.getScriptSource',{scriptId:scripts.value});source.value=v.scriptSource||''}});
  toolbar.append(button('读取脚本',load),scripts);for(const [label,method] of [['暂停','pause'],['继续','resume'],['单步跳过','stepOver'],['单步进入','stepInto'],['单步跳出','stepOut']])toolbar.append(button(label,async()=>{out.textContent=formattedJson(await inspectCommand(w,'Debugger.'+method))}));
  const controls=node('div',undefined,'toolbar'),line=node('input');line.type='number';line.min='1';line.value='1';line.setAttribute('aria-label','断点行号');const breakpoints=node('div',undefined,'toolbar');controls.append(node('span','断点行号','hint'),line,button('添加断点',async()=>{if(!scripts.value||Number(line.value)<1)throw Error('请选择脚本并填写有效行号');const result=await inspectCommand(w,'Debugger.setBreakpoint',{location:{scriptId:scripts.value,lineNumber:Number(line.value)-1}});out.textContent=formattedJson(result);if(result.breakpointId){const b=button('移除断点 '+line.value,async()=>{await inspectCommand(w,'Debugger.removeBreakpoint',{breakpointId:result.breakpointId});b.remove()});breakpoints.append(b)}}),button('查看暂停位置',async()=>{const p=await request(recordPath(w.key,'/records?type=inspector-event&event=Debugger.paused&limit=1'));out.textContent=p.items.length?formattedJson(p.items[0].data.event.params):'尚未记录暂停事件'}));root.append(toolbar,controls,breakpoints,source,out);return;
 }
 const method=node('input');method.value='Page.getResourceTree';method.setAttribute('aria-label','协议命令');const params=node('textarea');params.value='{}';params.rows=4;params.setAttribute('aria-label','协议参数');const out=node('pre',undefined,'detail');root.append(node('p','高级操作直接发送给当前页面。设备不支持的命令会显示实际错误，操作与响应会留存。','hint'),method,params,button('发送命令',async()=>{out.textContent=formattedJson(await inspectCommand(w,method.value.trim(),JSON.parse(params.value)))}),out);
}
function domNode(w,value,detail){
 const wrap=node('details',undefined,'dom-node');wrap.open=value.nodeType===9;const summary=node('summary');const select=button(value.nodeName+(value.nodeValue?' '+value.nodeValue.slice(0,100):'')+(value.attributes?.length?' '+Array.from({length:Math.floor(value.attributes.length/2)},(_,i)=>value.attributes[i*2]+'="'+value.attributes[i*2+1]+'"').join(' '):''),async()=>{
  detail.replaceChildren(node('h3','节点 '+value.nodeId+' · '+value.nodeName));const attrs=[];for(let i=0;i<(value.attributes||[]).length;i+=2)attrs.push({name:value.attributes[i],value:value.attributes[i+1]});detail.append(pairs('属性',attrs));const toolbar=node('div',undefined,'toolbar'),out=node('pre',undefined,'detail');
  toolbar.append(button('外层 HTML',async()=>{const result=await inspectCommand(w,'DOM.getOuterHTML',{nodeId:value.nodeId});out.textContent=result.outerHTML||formattedJson(result)}),button('匹配样式',async()=>{await inspectCommand(w,'CSS.enable');out.textContent=formattedJson(await inspectCommand(w,'CSS.getMatchedStylesForNode',{nodeId:value.nodeId}))}),button('计算样式',async()=>{await inspectCommand(w,'CSS.enable');out.textContent=formattedJson(await inspectCommand(w,'CSS.getComputedStyleForNode',{nodeId:value.nodeId}))}));detail.append(toolbar,out);
 });summary.append(select);wrap.append(summary);for(const child of value.children||[])wrap.append(domNode(w,child,detail));return wrap;
}
async function inspectorRequest(w,entry){
 const root=w.networkDetail;root.replaceChildren(node('h3',entry.request.method+' '+(entry.request.url||entry.response.url||entry.requestId)));const toPairs=x=>Object.entries(x||{}).map(([name,value])=>({name,value}));root.append(pairs('请求头',toPairs(entry.request.headers)),pairs('响应头',toPairs(entry.response.headers)));if(entry.request.postData)root.append(node('pre',entry.request.postData,'detail'));if(entry.error)root.append(node('p',entry.error,'workbench-error'));
 const tools=node('div',undefined,'toolbar'),out=node('pre',undefined,'detail');tools.append(button('读取响应正文',async()=>{if(entry.state==='redirect')throw Error('此条是重定向中间跳转，协议 requestId 已被后续请求复用；不将后续正文归入这一条');const result=await inspectCommand(w,'Network.getResponseBody',{requestId:entry.requestId});const body=result.base64Encoded?new TextDecoder().decode(Uint8Array.from(atob(result.body||''),x=>x.charCodeAt(0))):result.body||'';out.textContent=body;tools.append(button('复制正文',()=>copyText(body)));}),button('查看来源事件',()=>openRecord(w,entry.recordId)));root.append(tools,out);
 root.append(node('p','正文由目标浏览器提供，可能被缓存回收；成功读取的协议响应会写入本任务记录，可随 JSONL 导出。','hint'));
}
