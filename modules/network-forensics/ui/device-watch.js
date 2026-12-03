'use strict';
(() => {
 let revision=-1,stopped=false,started=false;
 const hint=node('span','设备连接变化会自动更新','hint');hint.id='deviceWatchState';$('refreshToolDevices').after(hint);
 function apply(snapshot){
  if(snapshot.revision===revision)return;
  revision=snapshot.revision;
  const before=$('device').value;
  let changed=false;
  for(const platform of ['ios','android']){
   if(!snapshot.channels[platform])continue;
   const next=snapshot[platform]||[];
   if(JSON.stringify(devices[platform])!==JSON.stringify(next)){devices[platform]=next;changed=true}
  }
  if(changed){fillDevices();if(before&&before!==$('device').value){selectOptions($('process'),[],'请重新读取进程');selectOptions($('target'),[],'请重新读取页面')}}
  const unavailable=Object.entries(snapshot.channels).filter(([,v])=>v.state==='unavailable');
  hint.textContent=unavailable.length?'部分连接服务不可用；仍会自动重连，可手动刷新':'正在监听 USB / ADB 设备变化';
  hint.title=unavailable.map(([k,v])=>k+'：'+v.message).join('\n');
 }
 async function poll(){while(!stopped){try{apply(await request('/device-watch?after='+revision));await new Promise(resolve=>setTimeout(resolve,250))}catch(e){hint.textContent='连接监听暂不可用：'+e.message;await new Promise(resolve=>setTimeout(resolve,5000))}}}
 const previous=refreshDevices;
 refreshDevices=async function(){await previous();if(!started){started=true;poll()}};
 $('refreshDevices').onclick=action(refreshDevices);$('refreshToolDevices').onclick=action(refreshDevices);
 addEventListener('pagehide',()=>{stopped=true},{once:true});
})();
