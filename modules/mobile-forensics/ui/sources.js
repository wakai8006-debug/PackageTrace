'use strict';
(() => {
  let preview=null, image=null, rect=null, anchor=null, busy=false;
  const canvas=$('sourceCanvas'),ctx=canvas.getContext('2d');
  const guides={ios:'iPhone：先通过 AirPlay 接收软件或已有投屏工具在电脑显示手机整屏。自动翻页需要另连接已签名 WDA 控制组件；单独的 AirPlay 画面没有控制能力。锁屏、受保护页面可能停止或遮蔽投屏。',
    'harmony-next':'纯鸿蒙：先使用当前型号支持的电脑投屏工具（如设备与电脑兼容的多屏协同）建立画面。HDC 不是 ADB。下面连接指定 HDC 设备后，本工具通过 UITest 自动滑动；画面仍来自所选投屏窗口。',
    'harmony-adb':'支持 ADB 的鸿蒙：优先在上方设备列表直接连接，可用现有 scrcpy 投屏与控制。无法使用 ADB 时，可选择已建立的电脑投屏窗口。',
    android:'Android：优先使用现有 ADB 通道；此处用于接入已有的其它投屏软件窗口。'};
  function message(text){$('sourceMessage').textContent=text;}
  function reset(){preview=image=rect=null;$('sourceCropPanel').classList.add('hidden');$('sourceConfirm').checked=false;window.mobileJourney?.sourceReset();}
  function ready(){if(busy)throw Error('正在读取，请稍候');if(window.activeMirrorDevice||window.activeChatDevice||window.activeCaptureDevice)throw Error('请先结束采集并断开预览，再配置来源');}
  const execute=fn=>action(async()=>{ready();busy=true;try{await fn()}finally{busy=false;}});
  function draw(){
    if(!image)return;ctx.clearRect(0,0,canvas.width,canvas.height);ctx.drawImage(image,0,0);
    if(rect){ctx.fillStyle='#19243799';ctx.fillRect(0,0,canvas.width,canvas.height);ctx.save();ctx.beginPath();ctx.rect(rect.x,rect.y,rect.width,rect.height);ctx.clip();ctx.drawImage(image,0,0);ctx.restore();ctx.strokeStyle='#50ded4';ctx.lineWidth=Math.max(2,canvas.width/300);ctx.strokeRect(rect.x,rect.y,rect.width,rect.height);}
    $('sourceSize').textContent=rect?`窗口 ${canvas.width} × ${canvas.height} → 保存 ${rect.width} × ${rect.height}`:'';
  }
  function fields(){if(!rect)return;['X','Y','W','H'].forEach((k,i)=>$('source'+k).value=rect[['x','y','width','height'][i]]);$('sourceConfirm').checked=false;draw();}
  function point(e){const r=canvas.getBoundingClientRect();return{x:Math.max(0,Math.min(canvas.width,Math.round((e.clientX-r.left)*canvas.width/r.width))),y:Math.max(0,Math.min(canvas.height,Math.round((e.clientY-r.top)*canvas.height/r.height)))}}
  canvas.onpointerdown=e=>{if(!preview||e.button!==0)return;anchor=point(e);canvas.setPointerCapture(e.pointerId);e.preventDefault();};
  canvas.onpointermove=e=>{if(!anchor)return;const p=point(e);rect={x:Math.min(p.x,anchor.x),y:Math.min(p.y,anchor.y),width:Math.abs(p.x-anchor.x),height:Math.abs(p.y-anchor.y)};rect.width-=rect.width%2;rect.height-=rect.height%2;fields();};
  canvas.onpointerup=canvas.onpointercancel=()=>{anchor=null;};
  ['X','Y','W','H'].forEach(k=>$('source'+k).oninput=()=>{rect={x:Number($('sourceX').value),y:Number($('sourceY').value),width:Number($('sourceW').value),height:Number($('sourceH').value)};$('sourceConfirm').checked=false;draw();});
  $('sourceWhole').onclick=()=>{rect={x:0,y:0,width:canvas.width,height:canvas.height};fields();message('已选整个窗口。若包含工具栏或黑边，请重新框选完整手机屏幕；奇数宽高需手动微调。');};
  window.mobileSourceReset=reset;
  $('sourceToggle').onclick=()=>{$('sourceSetup').classList.toggle('hidden');};
  function controlFields(){const kind=$('sourceAutomation').value;$('sourceWda').classList.toggle('hidden',kind!=='ios-wda');$('sourceHdc').classList.toggle('hidden',kind!=='harmony-hdc');$('sourceControlConfirmLabel').classList.toggle('hidden',kind==='none');$('sourceControlConfirm').checked=false;$('sourceConnect').textContent=kind==='none'?'仅接入画面':'连接画面与翻页控制';}
  $('sourceAutomation').onchange=controlFields;
  $('sourcePlatform').onchange=()=>{const platform=$('sourcePlatform').value;$('sourceGuide').textContent=guides[platform];$('sourceAutomation').value=platform==='ios'?'ios-wda':platform==='harmony-next'?'harmony-hdc':'none';for(const o of $('sourceAutomation').options)o.hidden=o.disabled=o.value==='ios-wda'&&platform!=='ios'||o.value==='harmony-hdc'&&platform!=='harmony-next';controlFields();};$('sourcePlatform').onchange();
  $('sourceWindow').onchange=reset;
  $('sourceRefresh').onclick=execute(async()=>{reset();message('正在读取可用窗口…');const rows=await api('sources/windows');$('sourceWindow').replaceChildren(new Option('请选择已经显示手机画面的窗口',''));rows.forEach(r=>{const o=new Option(`${r.title} · PID ${r.pid}${r.minimized?' · 已最小化':''}`,r.token);o.disabled=r.minimized;$('sourceWindow').add(o);});message('仅列出窗口。选择并预览后才会读取该窗口画面。');});
  $('sourcePreview').onclick=execute(async()=>{reset();if(!$('sourceWindow').value)throw Error('请选择投屏窗口');message('正在读取所选窗口…');preview=await api('sources/preview',{token:$('sourceWindow').value});image=new Image();image.src=preview.image;await image.decode();canvas.width=preview.width;canvas.height=preview.height;rect={x:0,y:0,width:canvas.width,height:canvas.height};fields();$('sourceCropPanel').classList.remove('hidden');message('请框选手机完整屏幕，并填写型号与投屏软件。预览仅在内存中保留。');window.mobileJourney?.sourcePreview();});
  $('sourceConnect').onclick=execute(async()=>{if(!preview||!rect)throw Error('请先预览并框选');const result=await api('sources/window',{receipt:preview.receipt,platform:$('sourcePlatform').value,model:$('sourceModel').value,osVersion:$('sourceVersion').value,deviceIdentifier:$('sourceIdentifier').value,mirrorSoftware:$('sourceSoftware').value,crop:rect,confirmedFullScreen:$('sourceConfirm').checked,automation:{kind:$('sourceAutomation').value,url:$('sourceWdaUrl').value.trim(),path:$('sourceHdcPath').value.trim(),target:$('sourceHdcTarget').value.trim(),width:Number($('sourceHdcWidth').value),height:Number($('sourceHdcHeight').value),sameDeviceConfirmed:$('sourceControlConfirm').checked}});await refreshDevices();$('device').value=result.serial;deviceChanged();reset();$('sourceSetup').classList.add('hidden');message('');window.mobileJourney?.sourceConnected();notice(result.capabilities.autoScroll?'画面与翻页控制已连接。开始聊天采集后，先“试翻一页”，再开始自动翻页。':'仅接入了画面，尚不能自动翻页。需在接入设置中连接控制通道。');});
})();
