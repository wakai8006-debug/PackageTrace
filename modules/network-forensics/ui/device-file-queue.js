'use strict';
(() => {
 const fileOps=new Set(['install','profile-install','file-write','app-write']);
 let queue=[],busy=false,context='';
 upload.multiple=true;
 uploadHint.after($('runDeviceAction'));
 const area=node('div',undefined,'file-drop'),description=node('p','可选择或拖入多个文件；确认后按顺序执行。写入多个文件时，目标填写手机目录。','hint'),list=node('div');
 area.id='deviceFileQueue';area.append(description,list);uploadLabel.append(area);
 function render(){list.replaceChildren();for(const item of queue){const row=node('div',undefined,'queue-row');row.append(node('span',item.file.name),node('small',item.message||'待执行'));if(item.state!=='done'&&!busy)row.append(button('移出队列',()=>{queue=queue.filter(x=>x!==item);render()}));list.append(row)}}
 function setFiles(files){if(busy)return;const next=[...files];if(next.length>32)throw Error('每批最多选择 32 个文件');if(next.some(f=>f.size>256*1024*1024))throw Error('单文件上限 256 MiB');if(next.reduce((n,f)=>n+f.size,0)>1024*1024*1024)throw Error('每批文件总大小上限 1 GiB');if(next.some(f=>/[\\/:\x00-\x1f]/.test(f.name)||f.name==='.'||f.name==='..'))throw Error('文件名含有不支持的字符');context='';queue=next.map(file=>({file,state:'pending'}));render()}
 upload.addEventListener('change',()=>{try{setFiles(upload.files)}catch(e){queue=[];upload.value='';render();alert(e.message)}});
 area.addEventListener('dragover',e=>{e.preventDefault();e.dataTransfer.dropEffect=busy?'none':'copy'});
 area.addEventListener('drop',e=>{e.preventDefault();try{setFiles(e.dataTransfer.files)}catch(err){alert(err.message)}});
 const previous=$('runDeviceAction').onclick;
 $('runDeviceAction').onclick=async function(e){
  const operation=$('deviceAction').value;
  if(!fileOps.has(operation))return previous.call(this,e);
  const execute=action(async()=>{
   const device=$('toolDevice').value,target=$('deviceTarget').value,appBundle=bundle.value;
   if(!device)throw Error('请选择 iPhone');if(busy)throw Error('请等待当前队列结束');
   const pending=queue.filter(x=>x.state!=='done');if(!pending.length)throw Error('请先选择待处理文件');
   const nextContext=JSON.stringify({device,operation,target,appBundle});if(context&&context!==nextContext)throw Error('本批次的设备、操作或路径已经变化，请重新选择文件');
   if(operation==='app-write'&&!appBundle.trim())throw Error('请填写应用 Bundle ID');
   if(pending.length>1&&['file-write','app-write'].includes(operation)&&(!target.startsWith('/')||target.includes('..')||target.includes('\\')))throw Error('批量写入时，请填写有效的手机目标目录，例如 /Documents');
   const confirmation=prompt('向所选手机执行“'+$('deviceAction').selectedOptions[0].textContent+'”，共 '+pending.length+' 个文件。请输入完整设备编号确认：\n'+device)||'';
   if(confirmation!==device)throw Error('操作已取消');
   context=nextContext;
   busy=true;upload.disabled=true;render();
   try{for(const item of pending){
    try{item.message='正在上传';render();const r=await fetch(api+'/upload',{method:'POST',body:item.file}),data=await r.json();if(!r.ok)throw Error(data.detail||'上传失败');
     item.message='正在执行';render();const path=queue.length>1&&['file-write','app-write'].includes(operation)?target.replace(/\/$/,'')+'/'+item.file.name:target;
     const result=await request('/device-operation',{device,operation,target:path,confirmation,upload:data.upload,bundle:appBundle});item.state='done';item.message='已完成 · '+result.id;renderDeviceOperation(result);render();
    }catch(err){item.state='failed';item.message='失败：'+err.message;render();throw Error(item.file.name+'：'+err.message+'。队列已暂停，已完成文件不会重复执行。')}
   }}finally{busy=false;upload.disabled=false;render()}
  });return execute(e);
 };
})();
