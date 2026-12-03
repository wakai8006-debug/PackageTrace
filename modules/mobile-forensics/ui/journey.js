'use strict';
(() => {
  const el=id=>document.getElementById(id);
  let step='device', chosenPath='', activeTab='chat', sourcePhase='window', identityKey='', identity=null;
  let identityEpoch=0, restoredSession='', lastDevice='', confirmedDevice='';
  const platformNames={ios:'iPhone / iPad','harmony-next':'纯鸿蒙 / NEXT','harmony-adb':'兼容鸿蒙',android:'Android'};
  const isBusy=()=>!!(window.activeChatDevice||window.activeCaptureDevice);
  const locked=()=>isBusy()||!!window.activeMirrorDevice;
  const row=()=>window.mobileDeviceRow?.();
  const caps=()=>window.mobileCapabilities?.()||{};
  const show=(node,visible)=>node.classList.toggle('journey-hidden',!visible);
  const mirror=el('mirrorPanel'),captureMount=document.querySelector('#capture .capture-grid');
  const external=()=>row()?.sourceType==='windows-mirror';
  const ready=()=>row()?.state==='device';
  const currentPlatform=()=>external()?row().platform:chosenPath||'android';

  // Reuse the existing preview, crop and connection code. Only the relevant stage is visible.
  const source=el('sourceSetup'),fields=source.querySelector('.source-fields');
  fields.querySelector('label').classList.add('journey-hidden');
  const optional=document.createElement('details');optional.className='source-optional';
  const optionalTitle=document.createElement('summary');optionalTitle.textContent='补充设备信息（可选）';optional.append(optionalTitle);
  for(const id of ['sourceVersion','sourceIdentifier'])optional.append(el(id).closest('label'));
  fields.after(optional);
  const windowParts=[source.querySelector('.source-intro'),fields,optional,el('sourceGuide'),source.querySelector('.source-window-row'),el('sourceCropPanel')];
  source.querySelector('.source-steps').classList.add('journey-hidden');
  const connectionActions=el('sourceConnect').parentElement;source.append(connectionActions);
  const footer=document.createElement('div');footer.className='journey-actions source-flow-actions';
  footer.innerHTML='<button id="sourceFlowBack" type="button">上一步 · 选择画面</button><button id="sourceFlowNext" type="button" class="primary">画面已框好 · 下一步</button>';
  source.append(footer);
  function sourceStage(){
    const control=sourcePhase==='control';
    source.dataset.phase=sourcePhase;
    source.querySelector('h2').textContent=(platformNames[chosenPath]||'手机')+(control?' · 接入翻页控制':' · 选择投屏画面');
    windowParts.forEach(node=>show(node,!control));
    show(source.querySelector('.source-automation'),control);
    show(connectionActions,control);
    show(el('sourceFlowBack'),control);show(el('sourceFlowNext'),!control);
    el('sourceFlowNext').disabled=!el('sourceConfirm').checked;
  }
  el('sourceConfirm').addEventListener('change',sourceStage);
  el('sourceFlowNext').onclick=action(async()=>{
    if(!el('sourceConfirm').checked||el('sourceCropPanel').classList.contains('hidden'))throw Error('请先预览、框选完整手机画面，并勾选确认');
    if(!el('sourceModel').value.trim()||!el('sourceSoftware').value.trim())throw Error('请填写设备型号和投屏软件名称');
    sourcePhase='control';sourceStage();source.scrollIntoView({block:'start',behavior:'smooth'});
  });
  el('sourceFlowBack').onclick=()=>{sourcePhase='window';sourceStage();};

  // Keep fine tuning out of the normal chat capture path.
  const advanced=document.createElement('details');advanced.className='chat-advanced';
  advanced.innerHTML='<summary>调整等待时间、区域与运行上限</summary>';
  for(const id of ['chatSpeed','chatLimit','chatRegionTop','chatRegionBottom'])advanced.append(el(id).closest('label'));
  el('chatModeHint').after(advanced);
  const manualHint=document.createElement('p');manualHint.id='journeyManualHint';manualHint.className='journey-callout';
  manualHint.textContent='当前仅有手机画面，可手动保存页面和录制。需要自动翻页时，请结束采集后重新接入控制。';
  document.querySelector('.chat-auto').before(manualHint);
  const phoneKeys=document.createElement('details');phoneKeys.className='phone-control-more';
  phoneKeys.innerHTML='<summary>手机按键与熄屏</summary>';
  document.querySelector('.phone-keys').before(phoneKeys);phoneKeys.append(document.querySelector('.phone-keys'));

  async function readIdentity(selected){
    const key=selected?.state==='device'?selected.serial:'';
    if(identityKey===key)return;
    identityKey=key;identity=null;const epoch=++identityEpoch;
    if(!key)return;
    try{const result=await api('device-identity?serial='+encodeURIComponent(key));if(epoch===identityEpoch){identity=result;render();}}
    catch{if(epoch===identityEpoch){identity={model:selected.model,identityNote:'详细型号暂未读出，可继续确认画面'};render();}}
  }
  function render(){
    const selected=row(), available=ready(), capability=caps();
    const sourceEditing=step==='setup'&&!!chosenPath&&chosenPath!=='android'&&!available;
    document.body.dataset.journey=step;
    el('journeyDevice').classList.toggle('hidden',step!=='device');
    el('journeySetup').classList.toggle('hidden',step!=='setup'||sourceEditing);
    el('journeyWorkIntro').classList.toggle('hidden',step!=='work');
    source.classList.toggle('hidden',!sourceEditing);
    if(sourceEditing)sourceStage();
    document.querySelectorAll('[data-journey-step]').forEach(button=>{
      const next=button.dataset.journeyStep;
      button.setAttribute('aria-current',next===step?'step':'false');
      button.disabled=(next==='device'&&locked())||(next==='setup'&&isBusy())||(next==='work'&&(!available||confirmedDevice!==selected?.serial)&&!isBusy());
    });
    el('journeyUseDevice').disabled=!available;
    el('sourceToggle').disabled=locked();
    el('sourceToggle').classList.toggle('hidden',step!=='device');
    el('settingsToggle').classList.toggle('hidden',step!=='device'&&step!=='setup'||external()||sourceEditing);
    if(external()||sourceEditing||!['device','setup'].includes(step))el('settings').classList.add('hidden');
    const detected=window.mobileDeviceRows?.()||[];
    const unauthorized=detected.some(r=>r.state==='unauthorized');
    el('journeyDeviceTitle').textContent=available?'已找到可用设备':unauthorized?'发现手机，等待手机授权':detected.length?'选择要采集的设备':'先连接需要采集的手机';
    el('journeyDeviceHint').textContent=available?'设备已就绪。下一步核对画面，然后只显示此设备可用的功能。':unauthorized?'请在手机弹窗点击“允许 USB 调试”，授权后会自动更新。':detected.length?'上方列表可区分多台设备；请选择已授权的目标手机。':'插入数据线后自动检测。保持手机解锁；iPhone 或纯鸿蒙请在下方选择类型。';
    el('journeyIdentity').classList.toggle('hidden',!available);
    if(available){
      const name=[identity?.manufacturer,identity?.model||selected.model||selected.serial].filter(Boolean).join(' · ');
      const kind=external()?(platformNames[selected.platform]||'外部投屏')+' · 人工确认资料':identity?.systemLabel||'ADB 兼容设备';
      el('journeyIdentity').textContent=name+'\n'+kind+(identity?.identityNote?'\n'+identity.identityNote:'');
    }
    el('journeySetupTitle').textContent=available?(identity?.model||selected.model||'手机')+' · 确认实时画面':'先完成手机授权与连接';
    el('journeySetupHint').textContent=available?'点击“开始投屏”，核对电脑画面与目标手机一致。此步骤只预览，不保存证据。':'授权完成后会自动识别。若一直未发现，请查看此类手机的连接教程。';
    el('journeyContinue').disabled=!available||!window.mobileMirrorStatus?.rendered||window.mobileMirrorStatus?.state!=='live';
    el('journeyBackDevice').disabled=locked();
    el('journeyReconnect').disabled=isBusy();
    const helpPlatform=currentPlatform();
    for(const id of ['journeyDeviceHelp','journeyConnectionHelp','journeyGeneralHelp'])el(id).dataset.captureHelp=helpPlatform;
    el('journeyWorkHint').textContent=capability.autoScroll?'已接入翻页控制，可采集长聊天；也可选择截图与录屏。':'当前可保存画面与录像；自动翻页需另接入控制通道。';
    for(const b of document.querySelectorAll('[data-tab]')){
      const history=['chatReview','history'].includes(b.dataset.tab);
      show(b,(step==='review'?history:!history)&&(b.dataset.tab!=='apps'||!!capability.apps));
    }
    const chatting=!!window.activeChatDevice;
    show(el('chatStart'),!chatting);
    for(const node of [el('chatPage'),el('chatMarkLabel').closest('label'),el('chatMarkNote').closest('label'),el('chatMark'),el('chatRecentMarks')])show(node,chatting);
    show(document.querySelector('.chat-auto'),chatting&&!!capability.autoScroll);
    show(manualHint,available&&!capability.autoScroll);
    for(const node of document.querySelectorAll('[data-kind="scroll"],[data-kind="longshot"]'))show(node,!!capability.autoScroll&&!capability.requiresScrollCheck);
    for(const node of document.querySelectorAll('.phone-keys,.mirror-text,#chatInputToggle'))show(node,!!capability.control);
    show(phoneKeys,!!capability.control);
    show(el('mirrorControl').closest('label'),!!capability.control);
    show(el('mirrorPowerGroup'),!!capability.displayPower);
    show(el('mirrorScreenOff'),!!capability.displayPower);show(el('mirrorScreenOn'),!!capability.displayPower);
    show(el('mirrorQuality').closest('label'),!!capability.control);
    // No unavailable action is presented as a disabled feature list.
    el('chatStart').disabled=!!window.activeChatDevice||!available||!capability.chat;
    el('start').disabled=!available||isBusy();
    const mount=step==='setup'&&!sourceEditing?el('journeyMirrorMount'):step==='work'&&activeTab==='chat'?el('chatMirrorMount'):step==='work'&&activeTab==='capture'?captureMount:null;
    if(mount&&mirror.parentElement!==mount)mount.append(mirror);
  }
  function go(next){
    if(next==='device'&&locked()){notice('先结束采集并断开预览，再切换手机。');return;}
    if(next==='setup'&&isBusy()){notice('采集正在运行，可返回采集页面查看。');return;}
    if(next==='work'&&(!ready()||confirmedDevice!==row()?.serial)&&!isBusy()){notice('请先完成手机连接与画面确认。');return;}
    step=next;
    if(next==='work')tab(activeTab==='apps'&&!caps().apps?'chat':['chat','capture','apps'].includes(activeTab)?activeTab:'chat');
    if(next==='review')tab('chatReview');
    render();
  }
  document.querySelectorAll('[data-journey-step]').forEach(b=>b.onclick=()=>go(b.dataset.journeyStep));
  el('journeyUseDevice').onclick=()=>{chosenPath='';go('setup');};
  el('journeyContinue').onclick=()=>{confirmedDevice=row()?.serial||'';go('work');};
  el('journeyBackDevice').onclick=()=>{chosenPath='';go('device');};
  el('journeyReconnect').onclick=()=>go('setup');
  el('sourceToggle').onclick=()=>{el('journeyFallback').open=!el('journeyFallback').open;};
  document.querySelectorAll('[data-device-path]').forEach(button=>button.onclick=()=>{
    if(locked())return;
    chosenPath=button.dataset.devicePath;
    if(chosenPath==='android'){el('journeyFallback').open=false;go('setup');return;}
    el('device').value='';deviceChanged();
    el('sourcePlatform').value=chosenPath;el('sourcePlatform').onchange();
    window.mobileSourceReset?.();sourcePhase='window';go('setup');
  });
  window.mobileJourney={
    manualSource(){return step==='setup'&&['ios','harmony-next'].includes(chosenPath);},
    onTab(name){activeTab=name;step=['chatReview','history'].includes(name)?'review':'work';render();},
    update(){
      const selected=row();readIdentity(selected);
      if(selected?.state==='device'&&selected.sourceType!=='windows-mirror')chosenPath='';
      if(selected?.state==='device'&&lastDevice!==selected.serial)el('journeyFallback').open=false;
      if(lastDevice&&lastDevice!==selected?.serial&&!locked()){
        el('settings').classList.add('hidden');confirmedDevice='';
        if(!selected&&!chosenPath&&['setup','work'].includes(step))step='device';
      }
      lastDevice=selected?.serial||'';
      if(window.activeChatDevice&&restoredSession!==window.activeChatDevice){restoredSession=window.activeChatDevice;step='work';activeTab='chat';tab('chat');}
      if(!window.activeChatDevice)restoredSession='';
      render();
    },
    sourcePreview(){sourcePhase='window';sourceStage();},
    sourceConnected(){chosenPath='';step='setup';render();},
    sourceReset(){if(step==='setup')sourceStage();}
  };
  window.mobileJourney.update();
})();
