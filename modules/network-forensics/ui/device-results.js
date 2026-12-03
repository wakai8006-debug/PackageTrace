'use strict';
const deviceResults=node('section',undefined,'device-results');$('deviceResult').before(deviceResults);
function renderDeviceOperation(report){
 const op=report.operation,value=report.result;deviceResults.replaceChildren();
 $('deviceResult').textContent=JSON.stringify(report,null,2);
 const pick=(label,operation,target='',app='')=>button(label,()=>{$('deviceAction').value=operation;$('deviceTarget').value=target;bundle.value=app;toolFields();$('runDeviceAction').focus()});
 const table=node('table',undefined,'capture-table'),body=node('tbody');table.append(body);
 function row(title,id,actions){const tr=node('tr'),cell=node('td');cell.append(node('b',title),node('small',id,'hint'));const buttons=node('td',undefined,'toolbar');buttons.append(...actions);tr.append(cell,buttons);body.append(tr)}
 if(op==='apps'||op==='sandbox-apps'){
  const apps=Array.isArray(value)?value:Object.entries(value).map(([bundle,v])=>({bundle,name:v.CFBundleDisplayName||v.CFBundleName||bundle}));
  for(const app of apps)row(app.name,app.bundle,[pick('启动','app-launch','',app.bundle),pick('终止','app-kill','',app.bundle),pick('Documents','app-files','/Documents',app.bundle)]);
  deviceResults.append(node('p',op==='sandbox-apps'?'下列为根据设备返回信息筛出的候选 App；实际目录能否打开，以手机授权结果为准。':'选择 App 后，操作区会填入对应应用。','hint'),table);
 }else if(op==='crashes'||op==='crash-collect'){
  for(const path of (Array.isArray(value)?value:value.files||[]))row(path,'',[pick('查看报告','crash-view',path),pick('保存报告','crash-read',path),pick('删除','crash-remove',path)]);
  deviceResults.append(table);
 }else if(op==='files'||op==='app-files'){
  for(const file of value)row(file.name,file.path,[pick('打开目录',op,file.path,report.bundle),pick('读取文件',op==='files'?'file-read':'app-read',file.path,report.bundle),pick('删除',op==='files'?'file-remove':'app-remove',file.path,report.bundle)]);
  deviceResults.append(table);
 }else if(op==='profiles'){
  for(const [id,profile] of Object.entries(value.ProfileMetadata||{}))row(profile.PayloadDisplayName||id,id,[pick('移除描述文件','profile-remove',id)]);
  deviceResults.append(table);
 }
 if(op==='crash-view'&&value?.text!==undefined){deviceResults.append(node('h3','崩溃报告'),node('pre',value.text,'detail'));if(value.previewTruncated)deviceResults.append(node('p','预览显示前 1 MiB，原文件已完整保存。','hint'))}
 if(value?.download)deviceResults.append(button('保存读取的文件',()=>download(value.download.slice(api.length))));
}
