'use strict';
// The workbench reads the module API directly. No foreign window or remote UI is used.
let workbench=null;
const recordTypes={http:'HTTP',websocket:'WebSocket',packet:'原始包',tls:'明文片段',diagnostic:'诊断日志',transformation:'脚本修改','script-error':'脚本错误','inspector-event':'网页事件','inspector-command':'网页操作',error:'连接错误',gap:'数据缺口'};
function options(values,value,onchange,label){const s=node('select');s.setAttribute('aria-label',label);for(const [v,text] of values){const o=node('option',text);o.value=v;s.append(o)}s.value=value;s.onchange=()=>onchange(s.value);return s}
function formattedJson(v){return JSON.stringify(v,null,2)}
async function copyText(text){if(!navigator.clipboard?.writeText)throw Error('当前环境不支持复制，请保存副本');await navigator.clipboard.writeText(text);alert('已复制')}
function recordPath(key,suffix=''){return '/sessions/'+key+suffix}
function listParams(w){const p=new URLSearchParams({q:query,offset:String(offset),limit:'100',compact:'true',sort:w.sort,direction:w.direction});for(const [k,v] of Object.entries(w.filters))if(v)p.set(k,v);return p}
function current(w){return workbench===w&&selected===w.key}
function refreshFor(w){if(current(w))return renderReview()}
function shell(item){
 const w={key:item.id,item,sort:'id',direction:'desc',filters:{},checked:new Set(),recordId:null,record:null,detailTab:'response',bodyMode:'text',bodyOffset:0,detailGeneration:0};
 const panel=$('review');panel.replaceChildren();const head=node('div',undefined,'section-head');w.title=node('h2',item.name);w.subtitle=node('small',item.case||'未填写案件 / 事项','hint');w.state=node('span',states[item.state]||item.state,'badge');const names=node('div');names.append(w.title,w.subtitle);head.append(names,w.state);
 w.actions=node('div',undefined,'toolbar');w.connection=node('p',undefined,'hint');w.error=node('p',undefined,'workbench-error');w.inspector=node('section',undefined,'inspector-workbench');w.inspector.hidden=item.kind!=='inspector';
 const filterBar=node('div',undefined,'filter-bar');w.search=node('input');w.search.placeholder='搜索 URL、记录或 HTTP 正文';w.search.setAttribute('aria-label','搜索记录');w.search.value=query;
 const find=()=>{query=w.search.value;offset=0;w.checked.clear();return refreshFor(w)};w.search.onkeydown=e=>{if(e.key==='Enter')action(find)(e)};
 filterBar.append(w.search,button('搜索',find),button('清除筛选',()=>{query='';offset=0;w.filters={};w.checked.clear();workbench=null;return renderReview()}));
 const filters=node('div',undefined,'filter-options');const change=(k,v)=>{w.filters[k]=v;offset=0;w.checked.clear();return refreshFor(w).catch(e=>alert(e.message))};
 filters.append(options([['','全部记录'],...Object.entries(recordTypes)],'',v=>change('type',v),'记录类型'));
 if(['proxy','diagnostics','inspector'].includes(item.kind)){
  filters.append(options([['','全部方法'],...['GET','POST','PUT','PATCH','DELETE','HEAD','OPTIONS'].map(x=>[x,x])],'',v=>change('method',v),'请求方法'),options([['','全部状态'],['2xx','2xx 成功'],['3xx','3xx 重定向'],['4xx','4xx 请求错误'],['5xx','5xx 服务错误']],'',v=>change('status',v),'状态码'));
 }
 w.groupSelect=options([['','全部来源']],'',v=>change('group',v),'来源分组');filters.append(w.groupSelect,button('读取来源分组',async()=>{const groups=await request(recordPath(w.key,'/groups'));if(!current(w))return;selectOptions(w.groupSelect,groups.map(g=>({id:g.group,label:g.group+' · '+g.count})),'全部来源');w.groupSelect.value=w.filters.group||''}));
 if(['tls','diagnostics','pcap'].includes(item.kind)){const p=node('input');p.placeholder='按 PID 筛选';p.type='number';p.min='1';p.setAttribute('aria-label','PID 筛选');p.onchange=()=>change('pid',p.value);filters.append(p)}
 w.count=node('span',undefined,'hint');w.selection=node('span',undefined,'hint');const selectionBar=node('div',undefined,'toolbar selection-bar');selectionBar.append(w.count,w.selection,button('筛除已选记录',async()=>{if(!w.checked.size)throw Error('请先勾选记录');await request(recordPath(w.key,'/exclude'),{ids:[...w.checked]});w.checked.clear();await refreshFor(w)}),button('恢复筛除',async()=>{await request(recordPath(w.key,'/restore-view'),{});await refreshFor(w)}));
 w.table=node('div',undefined,'table-scroll');w.paging=node('div',undefined,'paging');w.detail=node('section',undefined,'record-detail');w.detail.hidden=true;w.files=node('details',undefined,'session-files');
 panel.append(head,w.actions,w.connection,w.error,w.inspector,filterBar,filters,selectionBar,w.table,w.paging,w.detail,w.files);return w;
}
async function renderReview(){
 if(!selected||loading)return;loading=true;const key=selected;
 try{
  const item=await request(recordPath(key));if(selected!==key)return;
  if(!workbench||workbench.key!==key)workbench=shell(item);
  const w=workbench;w.item=item;w.title.textContent=item.name;w.state.textContent=states[item.state]||item.state;w.state.className='badge '+item.state;w.connection.textContent=item.connection?connectionText(item.connection):'采集过程中保留原始记录；切换页面不会停止任务。';w.error.textContent=item.error||'';w.error.hidden=!item.error;
  if(w.lastState!==item.state){renderSessionActions(w);w.lastState=item.state;await renderFiles(w)}
  const page=await request(recordPath(key,'/records?'+listParams(w)));if(!current(w))return;
  renderTable(w,page);if(item.kind==='inspector')await updateInspector(w);
 }finally{loading=false}
}
function renderSessionActions(w){
 const item=w.item,active=['starting','running','stopping'].includes(item.state);w.actions.replaceChildren();
 if(active)w.actions.append(button('结束采集并保存',async()=>{await request(recordPath(w.key,'/stop'),{});await refreshFor(w)},'primary'));
 w.actions.append(button('打开存储文件夹',()=>request(recordPath(w.key,'/open-folder'),{})),button('重命名',async()=>{const name=prompt('任务名称',w.item.name);if(name!==null){await request(recordPath(w.key,'/rename'),{name});await refreshFor(w);await loadHistory()}}));
 if(!active){if(['proxy','diagnostics'].includes(item.kind))w.actions.append(button('导出 HAR',()=>download(recordPath(w.key,'/export/har'))));w.actions.append(button('导出 JSONL',()=>download(recordPath(w.key,'/export/jsonl'))),button('校验清单',()=>download(recordPath(w.key,'/export/manifest'))));
  const more=node('details',undefined,'more-actions');more.append(node('summary','管理任务'),button('删除此任务',async()=>{const value=prompt('将删除原始数据与导出。请输入任务编号确认：\n'+w.key);if(value===w.key){await request(recordPath(w.key,'/delete'),{confirmation:w.key});selected=null;workbench=null;$('review').replaceChildren(node('p','任务已删除','hint'));await loadHistory()}},'danger'));w.actions.append(more);
 }
 if(item.kind==='proxy'&&item.state==='running'){
  w.actions.append(button('接入本机系统代理',async()=>{if(confirm('将此任务设置为 Windows 当前用户代理，结束时恢复。继续？')){await request('/system-proxy',{action:'apply',session:w.key});alert('系统代理已接入此采集任务')}}),button('恢复系统代理',async()=>{await request('/system-proxy',{action:'restore'});alert('已恢复系统代理')}));
 }
}
async function renderFiles(w){
 w.files.replaceChildren(node('summary','原始文件与导出'));const files=await request(recordPath(w.key,'/files'));if(!current(w))return;
 for(const f of files){const row=node('div',undefined,'file');row.append(node('span',f.path+' · '+formatSize(f.size)),button('保存副本',()=>download(recordPath(w.key,'/file/'+f.path.split('/').map(encodeURIComponent).join('/')))));w.files.append(row)}
 if(!files.length)w.files.append(node('p','尚无文件，数据进入后会保存在当前任务中。','hint'));
}
function renderTable(w,page){
 const table=node('table',undefined,'capture-table'),thead=node('thead'),head=node('tr');const chooseAll=node('input');chooseAll.type='checkbox';chooseAll.setAttribute('aria-label','选择当前页记录');chooseAll.checked=page.items.length>0&&page.items.every(r=>w.checked.has(r.id));chooseAll.onchange=()=>{for(const r of page.items){if(chooseAll.checked)w.checked.add(r.id);else w.checked.delete(r.id)}renderTable(w,page)};const h=node('th');h.append(chooseAll);head.append(h);
 const specs=w.item.kind==='pcap'?[['id','编号'],['pid','应用 / 进程'],[null,'源地址'],[null,'源端口'],[null,'目标地址'],[null,'目标端口'],['type','协议'],['size','长度']]:w.item.kind==='tls'?[['id','编号'],[null,'操作类型'],[null,'目标地址'],[null,'目标端口'],['pid','进程 ID'],[null,'进程名称'],[null,'会话 ID'],['size','大小'],['time','时间']]:[['id','编号'],['url','网址 / 事件'],['method','方法'],['status','状态'],['type','类型'],['size','大小'],['time','请求时间']];
 for(const [field,label] of specs){const th=node('th');if(field){const b=button(label+(w.sort===field?(w.direction==='asc'?' ↑':' ↓'):''),()=>{w.direction=w.sort===field&&w.direction==='desc'?'asc':'desc';w.sort=field;offset=0;return refreshFor(w)});b.setAttribute('aria-label','按'+label+'排序');th.append(b)}else th.textContent=label;head.append(th)}thead.append(head);table.append(thead);const tbody=node('tbody');
 for(const record of page.items){const c=record.columns,tr=node('tr');tr.tabIndex=0;tr.dataset.recordId=record.id;if(w.recordId===record.id)tr.classList.add('selected');tr.onclick=e=>{if(e.target.type!=='checkbox')openRecord(w,record.id).catch(e=>alert(e.message))};tr.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();openRecord(w,record.id).catch(e=>alert(e.message))}};const checkbox=node('input');checkbox.type='checkbox';checkbox.checked=w.checked.has(record.id);checkbox.setAttribute('aria-label','选择记录 '+record.id);checkbox.onchange=()=>{if(checkbox.checked)w.checked.add(record.id);else w.checked.delete(record.id);w.selection.textContent=w.checked.size?'已选 '+w.checked.size+' 条':''};const cell=node('td');cell.append(checkbox);tr.append(cell,node('td','#'+record.id));
  let cells;
  if(w.item.kind==='pcap')cells=[c.process||c.pid||'—',c.source||'—',c.sourcePort||'—',c.destination||'—',c.destinationPort||'—',c.protocol||recordTypes[record.type]||record.type,formatSize(c.size||0)];
  else if(w.item.kind==='tls')cells=[c.direction||record.type,c.addressStatus==='resolved'?c.remoteAddress:'未取得',c.addressStatus==='resolved'?c.remotePort:'—',c.pid||'—',c.process||'—',c.connectionId||c.context||'—',formatSize(c.size||0),record.time||'—'];
  else cells=[c.url||record.summary,c.method||recordTypes[record.type]||record.type,c.status||'—',c.contentType||record.type,formatSize(c.size||0),c.requestTime||record.time||'—'];
  cells.forEach((value,index)=>{const td=node('td',String(value??''));if(index===0&&!['pcap','tls'].includes(w.item.kind)){td.className='url-cell';td.title=String(value)}tr.append(td)});tbody.append(tr);
 }
 table.append(tbody);w.table.replaceChildren(table);if(!page.items.length)w.table.append(node('p',w.item.state==='running'?'等待符合当前范围的数据…':'没有匹配的记录','empty table-empty'));
 w.count.textContent=page.total+' 条记录';w.selection.textContent=w.checked.size?'已选 '+w.checked.size+' 条':'';w.paging.replaceChildren();
 const prev=button('上一页',()=>{offset=Math.max(0,offset-100);return refreshFor(w)});prev.disabled=offset===0;const next=button('下一页',()=>{offset+=100;return refreshFor(w)});next.disabled=offset+100>=page.total;
 w.paging.append(prev,node('span','第 '+(Math.floor(offset/100)+1)+' 页 · 每页 100 条','hint'),next);
}
async function openRecord(w,id){
 const generation=++w.detailGeneration;const record=await request(recordPath(w.key,'/records/'+id));if(!current(w)||generation!==w.detailGeneration)return;w.recordId=id;w.record=record;w.bodyOffset=0;
 for(const r of w.table.querySelectorAll('tbody tr'))r.classList.toggle('selected',r.dataset.recordId===String(id));
 w.detail.hidden=false;await renderDetail(w);w.detail.scrollIntoView({block:'nearest',behavior:'smooth'});
}
function pairs(title,values){const box=node('section');box.append(node('h3',title));if(!values?.length){box.append(node('p','无已记录内容','hint'));return box}const table=node('table',undefined,'key-values');for(const p of values){const tr=node('tr');tr.append(node('th',String(p.name)),node('td',String(p.value)));table.append(tr)}box.append(table);return box}
async function renderDetail(w){
 const record=w.record;if(!record)return;const generation=++w.detailGeneration;w.detail.replaceChildren();const h=node('div',undefined,'section-head');h.append(node('h3','记录 #'+record.id+' · '+(recordTypes[record.type]||record.type)),button('关闭详情',()=>{w.detail.hidden=true;w.record=null;w.recordId=null;++w.detailGeneration}));w.detail.append(h,node('p',record.summary,'detail-title'));
 if(record.data.addressStatus){const d=record.data;w.detail.append(pairs('网络连接',d.addressStatus==='resolved'?[{name:'本地',value:endpoint(d.localAddress,d.localPort)},{name:'远端',value:endpoint(d.remoteAddress,d.remotePort)},{name:'连接编号',value:d.connectionId},{name:'取值依据',value:d.addressSource}]:[{name:'地址状态',value:d.addressReason||'此记录未取得可靠套接字地址'}]));}
 const tabs=node('nav',undefined,'detail-tabs');const hasHttp=!!record.data.har;
 const choices=hasHttp?[['request','请求'],['response','响应'],['params','URL 参数'],['metadata','原始记录']]:[['body','正文 / 字节'],['metadata','原始记录']];
 if(!choices.some(([id])=>id===w.detailTab))w.detailTab=hasHttp?'response':'body';
 for(const [id,label] of choices)tabs.append(button(label,()=>{w.detailTab=id;w.bodyOffset=0;return renderDetail(w)},id===w.detailTab?'selected':''));w.detail.append(tabs);const content=node('div');w.detail.append(content);
 if(w.detailTab==='metadata'){content.append(node('pre',formattedJson(record.data),'detail'));return}
 if(w.detailTab==='params'){content.append(pairs('URL 查询参数',record.data.har.request.queryString));return}
 const side=w.detailTab==='request'?'request':'response';const message=record.data.har?.[side];if(message){content.append(pairs(side==='request'?'请求头':'响应头',message.headers));const meta=node('p',undefined,'hint');meta.textContent=side==='request'?message.method+' '+message.url:'状态 '+message.status+' · '+(message.content?.mimeType||'未提供内容类型');content.append(meta)}
 if(!hasHttp&&!record.data.bodyFile){content.append(node('pre',formattedJson(record.data.event||record.data),'detail'));return}
 const toolbar=node('div',undefined,'toolbar');toolbar.append(options([['text','文本'],['json','JSON'],['hex','十六进制']],w.bodyMode,v=>{w.bodyMode=v;renderDetail(w).catch(e=>alert(e.message))},'正文显示方式'),button('保存完整正文',()=>download(recordPath(w.key,'/body/'+record.id+'?side='+side))));content.append(toolbar);
 const body=await request(recordPath(w.key,'/body-view/'+record.id+'?side='+side+'&offset='+w.bodyOffset));if(!current(w)||generation!==w.detailGeneration)return;
 const bytes=Uint8Array.from(atob(body.base64),x=>x.charCodeAt(0));let displayed=new TextDecoder('utf-8').decode(bytes);const hint=node('p','显示字节 '+body.offset+'–'+(body.offset+body.length)+' / '+body.total+'；保存完整正文不受预览分页影响。','hint');
 if(w.bodyMode==='json'){try{displayed=JSON.stringify(JSON.parse(displayed),null,2)}catch(_){hint.textContent+=' 当前片段不是完整 JSON，显示原文。'}}
 if(w.bodyMode==='hex'){const lines=[];for(let i=0;i<bytes.length;i+=16){const part=bytes.slice(i,i+16);lines.push((body.offset+i).toString(16).padStart(8,'0')+'  '+[...part].map(x=>x.toString(16).padStart(2,'0')).join(' ').padEnd(47,' ')+'  '+[...part].map(x=>x>=32&&x<127?String.fromCharCode(x):'.').join(''))}displayed=lines.join('\n')}
 toolbar.append(button('复制当前片段',()=>copyText(displayed)));const paging=node('div',undefined,'paging');const prev=button('前一段',()=>{w.bodyOffset=Math.max(0,w.bodyOffset-65536);return renderDetail(w)});prev.disabled=w.bodyOffset===0;const next=button('后一段',()=>{w.bodyOffset+=body.length;return renderDetail(w)});next.disabled=!body.hasMore;paging.append(prev,next);
 content.append(hint,node('pre',displayed||'（正文为空）','detail body-preview'),paging);
}
