'use strict';
(() => {
  const el=id=>document.getElementById(id), activeStates=['starting','recording','waiting','stopping'];
  const stateNames={starting:'正在启动',recording:'录像中',waiting:'等待恢复',stopping:'正在保存',ended:'已结束',error:'需核对',interrupted:'上次中断'};
  let rows=[], active=null, selected=null, detail=null, pageNumber=1, polling=false, sessionSignature='', detailSignature='', folderOpening=false;
  let managing=null,manageBusy=false,listRevision=0;
  const mirror=el('mirrorPanel'), originalParent=mirror.parentElement;
  const region=document.createElement('div');region.id='chatRegion';region.setAttribute('aria-hidden','true');
  const regionLabel=document.createElement('span');regionLabel.textContent='自动翻页区域';region.append(regionLabel);el('mirrorStage').append(region);
  function paintRegion(){
    const top=Number(el('chatRegionTop').value),bottom=Number(el('chatRegionBottom').value);
    region.style.top=Math.max(0,Math.min(100,top))+'%';region.style.bottom=Math.max(0,Math.min(100,100-bottom))+'%';
    region.classList.toggle('show',document.querySelector('.chat-auto').open&&bottom>top);
  }
  document.querySelector('.chat-auto').ontoggle=paintRegion;
  el('chatRegionTop').oninput=el('chatRegionBottom').oninput=paintRegion;
  window.mobileChatTab=name=>{
    if(name==='chat')el('chatMirrorMount').append(mirror);
    else if(name==='capture')originalParent.append(mirror);
    document.body.classList.toggle('chat-view',name==='chat');
  };
  el('chatInputToggle').onclick=()=>{
    const open=document.body.classList.toggle('chat-input-open');
    el('chatInputToggle').textContent=open?'收起文字输入':'展开文字输入';el('chatInputToggle').setAttribute('aria-expanded',String(open));
  };
  const button=(text,handler)=>{const b=document.createElement('button');b.textContent=text;b.onclick=action(handler);return b;};
  const date=value=>value?new Date(value).toLocaleString():'';
  const mediaUrl=path=>'/api/mobile/chat-file/'+selected+'/'+path.split('/').map(encodeURIComponent).join('/');
  const command=(payload,key=active?.id)=>api(`chats/${key}/command`,payload);
  const live=()=>active?.state==='recording';
  const boundaryNames={observing:'正在观察',moving:'检测到内容移动',checking:'正在检查边界','suspected-boundary':'疑似到达边界 · 待核对',indeterminate:'无法判断边界',changed:'画面变化 · 边界未确定',limit:'达到安全上限 · 边界未确定',paused:'已手动暂停',trial:'试翻完成 · 尚未判断边界'};
  function paintMode(){
    const unknown=el('chatMode').value==='boundary';
    el('chatLimitLabel').textContent=unknown?'本轮安全上限（翻页次数）':'本轮翻页次数上限';
    el('chatModeHint').textContent=unknown?'无需填写总页数。无移动时等待加载；已观察到有效移动后，连续 3 次无移动才提示疑似边界。达到上限可再继续一轮。':'达到所填次数后暂停；无进展或画面异常时提前暂停，不代表已到顶或底。';
  }
  el('chatMode').onchange=paintMode;
  function paintCapture(record) {
    document.body.classList.toggle('chat-running',!!active);
    window.activeChatDevice=active?.serial||'';
    el('chatBanner').classList.toggle('hidden',!active);
    el('chatState').textContent=active?stateNames[active.state]:'待开始';
    el('chatStart').disabled=!!active;
    el('chatEnd').disabled=active?.state==='stopping';
    for(const id of ['chatCase','chatApp','chatTitle','chatPeer'])el(id).disabled=!!active;
    const canSave=live()&&!record?.auto&&!record?.turnBusy;
    el('chatPage').disabled=el('chatMark').disabled=!canSave;
    const scrollable=active?.device?.capabilities?.autoScroll!==false,needsCheck=!!active?.device?.capabilities?.requiresScrollCheck;
    const check={direction:el('chatDirection').value,top:Number(el('chatRegionTop').value),bottom:Number(el('chatRegionBottom').value)};
    const checked=record?.scrollCheck&&Object.keys(check).every(k=>record.scrollCheck[k]===check[k]);
    el('chatTestScroll').disabled=!canSave||!scrollable;
    el('chatAuto').disabled=!canSave||!scrollable||(needsCheck&&!checked);
    el('chatControlStatus').textContent=!active?'开始聊天采集后可试翻一页。':!scrollable?'只有画面，没有翻页控制；请结束本次采集后连接控制通道。':needsCheck&&!checked?'先试翻一页，检测当前聊天区域是否有变化。':checked?'试翻已检测到变化，请核对方向和衔接；现在可连续自动采集。':'可自动翻页，建议先试翻一页核对方向。';
    el('chatPause').disabled=!record?.auto&&!record?.turnBusy;
    for(const id of ['chatMode','chatDirection','chatSpeed','chatLimit','chatRegionTop','chatRegionBottom'])el(id).disabled=!!record?.auto||!!record?.turnBusy;
    const boundary=record?.scrollStatus;
    el('chatBoundary').dataset.state=boundary?.status||'';
    el('chatBoundaryTitle').textContent=boundaryNames[boundary?.status]||'尚未判断边界';
    el('chatBoundaryText').textContent=boundary?.reason||'开始翻页后，显示内容移动与边界检查结果。';
    window.mobileJourney?.update();
    if(!active){el('chatProgress').textContent='打开聊天后开始采集。会话资料可在记录中补填。';return;}
    if(el('chat').dataset.session!==active.id){
      el('chat').dataset.session=active.id;
      for(const [id,key] of [['Case','caseName'],['App','appName'],['Title','title'],['Peer','peer']])el('chat'+id).value=active[key]||'';
    }
    const seconds=Math.max(0,Math.floor((Date.now()-Date.parse(active.createdAt))/1000));
    const elapsed=`${Math.floor(seconds/60)}分${seconds%60}秒`;
    el('chatBannerTitle').textContent=`${active.title} · ${stateNames[active.state]}`;
    el('chatBannerText').textContent=`会话 ${elapsed} · 已保存 ${active.pageCount} 页 · 重点 ${active.markCount} 处 · ${active.message}`;
    // The boundary card already explains the decision; keep the footer useful.
    el('chatProgress').textContent=boundary?.reason&&active.message?.startsWith(boundary.reason)
      ?`已保存 ${active.pageCount} 页 · ${record?.auto?'自动翻页中 · ':''}${stateNames[active.state]}`
      :active.message+(record?.auto?' · 自动翻页中':'');
    const signature=JSON.stringify(record?.marks||[]);
    if(el('chatRecentMarks').dataset.signature!==signature){
      el('chatRecentMarks').dataset.signature=signature;el('chatRecentMarks').replaceChildren();
      (record?.marks||[]).slice(-4).reverse().forEach(m=>el('chatRecentMarks').append(button(`第 ${m.page} 页 · ${m.label}`,()=>openReview(active.id,m.page))));
    }
  }
  function paintSessions() {
    const signature=JSON.stringify(rows)+selected;if(signature===sessionSignature)return;sessionSignature=signature;
    el('chatSessions').replaceChildren();
    if(!rows.length){el('chatSessions').textContent='还没有聊天采集记录。';return;}
    rows.forEach(row=>{
      const item=document.createElement('div');item.className='chat-session-item';item.dataset.chatId=row.id;item.classList.toggle('selected',row.id===selected);
      const b=button('',()=>openReview(row.id));b.className='chat-session-select';b.dataset.sessionSelect=row.id;b.setAttribute('aria-pressed',String(row.id===selected));
      const title=document.createElement('strong'),meta=document.createElement('small');title.textContent=row.title;
      meta.textContent=`${date(row.createdAt)}\n${stateNames[row.state]} · ${row.pageCount} 页 · ${row.markCount} 处重点 · ${row.reviewCount} 项待核对`;
      const actions=document.createElement('div');actions.className='chat-session-actions';
      const rename=button('重命名',()=>openManage(row,'rename'));rename.dataset.sessionAction='rename';
      const remove=button('删除',()=>openManage(row,'delete'));remove.dataset.sessionAction='delete';remove.className='danger';
      remove.disabled=activeStates.includes(row.state);remove.title=remove.disabled?'请先结束采集并等待保存完成':'删除这条会话及其截图、录像';
      actions.append(rename,remove);b.append(title,meta);item.append(b,actions);el('chatSessions').append(item);
    });
  }
  function openManage(row,kind){
    if(manageBusy||el('chatManageDialog').open)return;
    managing={id:row.id,kind};
    el('chatManageTitle').textContent=kind==='delete'?'删除这条会话？':'重命名会话';
    el('chatManageTarget').textContent=`${row.title}\n${date(row.createdAt)} · ${row.pageCount} 页 · ${row.id.slice(0,8)}`;
    el('chatManageHint').textContent=kind==='delete'?'将永久删除本机这条会话的截图、录像、标记和记录，无法在工具中恢复。已导出或另行复制的文件不会删除。':'只修改会话显示名称，原始截图、录像和存储目录保持不变；修改会留在过程记录中。';
    el('chatRenameField').classList.toggle('hidden',kind==='delete');el('chatRenameInput').value=row.title;
    el('chatManageError').classList.add('hidden');el('chatManageSave').textContent=kind==='delete'?'确认永久删除':'保存名称';
    el('chatManageSave').className=kind==='delete'?'danger':'primary';
    el('chatManageDialog').showModal();
    if(kind==='rename'){el('chatRenameInput').focus();el('chatRenameInput').select();}else el('chatManageCancel').focus();
  }
  function releaseReviewMedia(){const video=el('chatReadVideo');video.pause();video.onloadedmetadata=null;video.removeAttribute('src');video.load();el('chatReadImage').removeAttribute('src');}
  function clearReview(){
    selected=null;detail=null;detailSignature='';releaseReviewMedia();el('chatReadTitle').textContent='选择一次采集';
    for(const id of ['chatReadMeta','chatPageInfo','chatPageIssues','chatVideoInfo','chatReadMarks','chatEvents'])el(id).replaceChildren();
    el('chatReviewNote').value='';el('chatFolderStatus').classList.add('hidden');el('chatReadImage').classList.add('hidden');el('chatPageSelect').replaceChildren();
    for(const id of ['chatEdit','chatOpenFolder','chatExport','chatPrev','chatNext','chatPageReviewed'])el(id).disabled=true;
  }
  async function saveManagement(){
    if(manageBusy||!managing)return;
    const target={...managing},name=el('chatRenameInput').value.trim();
    if(target.kind==='rename'&&!name){el('chatManageError').textContent='请填写会话名称。';el('chatManageError').classList.remove('hidden');el('chatRenameInput').focus();return;}
    manageBusy=true;listRevision++;el('chatManageSave').disabled=true;el('chatManageCancel').disabled=true;
    try{
      if(target.kind==='rename'){
        const result=await command({action:'metadata',title:name},target.id);
        rows=rows.map(r=>r.id===target.id?{...r,title:result.title,updatedAt:result.updatedAt}:r);
        listRevision++;detailSignature='';if(selected===target.id)await loadDetail().catch(error=>notice(error.message));
      }else{
        if(selected===target.id)releaseReviewMedia();
        await api(`chats/${target.id}/delete`,{confirmation:target.id});listRevision++;
        const index=rows.findIndex(r=>r.id===target.id);rows=rows.filter(r=>r.id!==target.id);
        if(selected===target.id){clearReview();const next=rows[Math.min(Math.max(0,index),rows.length-1)];if(next)await openReview(next.id).catch(error=>{clearReview();notice(error.message);});}
      }
      sessionSignature='';paintSessions();el('chatManageDialog').close();managing=null;await poll();
    }catch(error){
      el('chatManageError').textContent=error.message;el('chatManageError').classList.remove('hidden');
      if(target.kind==='delete'&&selected===target.id){detailSignature='';await loadDetail().catch(()=>{});}
    }finally{manageBusy=false;el('chatManageSave').disabled=false;el('chatManageCancel').disabled=false;}
  }
  async function openReview(id,number=1){selected=id;pageNumber=number;detailSignature='';el('chatOpenFolder').disabled=true;el('chatFolderStatus').classList.add('hidden');tab('chatReview');await loadDetail();paintSessions();}
  async function loadDetail(){if(!selected)return;const id=selected,revision=listRevision,result=await api(`chats/${id}`);if(selected!==id||revision!==listRevision)return;detail=result;paintDetail();}
  function paintDetail(){
    const signature=JSON.stringify(detail);if(signature===detailSignature)return;detailSignature=signature;
    el('chatReadTitle').textContent=detail.title;el('chatEdit').disabled=false;
    el('chatOpenFolder').disabled=folderOpening||detail.id!==selected;
    el('chatExport').disabled=activeStates.includes(detail.state);
    el('chatReadMeta').textContent=`${detail.caseName||'未填案件'} · ${detail.appName||'未填 App'} · ${detail.peer||'未填对方资料'} · ${detail.serial} · ${stateNames[detail.state]}（会话信息由操作者填写）${detail.device?.provenance?' · 来源：电脑投屏窗口；设备身份未自动验证':''}`;
    el('chatReadMarks').replaceChildren();
    detail.marks.forEach(m=>el('chatReadMarks').append(button(`第 ${m.page} 页 · ${m.label}\n${m.note}`,()=>{el('chatFold').checked=false;pageNumber=m.page;paintPages();})));
    el('chatEvents').replaceChildren();
    detail.events.forEach(e=>{const p=document.createElement('p');p.classList.toggle('gap',e.type==='gap');p.textContent=`${date(e.time)} · ${e.message}`;el('chatEvents').append(p);});
    paintPages();
  }
  function shownPages(){return (detail?.pages||[]).filter(p=>!el('chatFold').checked||!p.duplicateOf||detail.marks.some(m=>m.page===p.number));}
  function paintPages(){
    const pages=shownPages();
    if(!pages.some(p=>p.number===pageNumber))pageNumber=pages[0]?.number||1;
    el('chatPageSelect').replaceChildren(...pages.map(p=>new Option(`第 ${p.number} 页${p.duplicateOf?' · 疑似重复':''}`,String(p.number))));
    el('chatPageSelect').value=String(pageNumber);
    const index=pages.findIndex(p=>p.number===pageNumber),page=pages[index];
    el('chatPrev').disabled=index<=0;el('chatNext').disabled=index<0||index>=pages.length-1;
    el('chatPageReviewed').disabled=!page;
    el('chatReadImage').classList.toggle('hidden',!page);
    const video=el('chatReadVideo');
    if(!page){el('chatPageInfo').textContent='还没有保存的页面。';video.removeAttribute('src');video.load();return;}
    el('chatReadImage').src=mediaUrl(page.path);
    el('chatPageInfo').textContent=`第 ${page.number} 页 / 共 ${detail.pages.length} 页 · ${date(page.createdAt)} · ${page.width||'?'} × ${page.height||'?'}\nSHA-256：${page.sha256}`;
    const issues=[...(page.issues||[])];if(page.review)issues.push('已人工核对：'+page.review.note);
    el('chatPageIssues').textContent=issues.join('；');el('chatPageIssues').classList.toggle('hidden',!issues.length);
    el('chatReviewNote').value=page.review?.note||'';
    if(page.video){
      const url=mediaUrl(page.video.path),seek=()=>{video.currentTime=page.video.seconds;};
      if(video.getAttribute('src')!==url){video.onloadedmetadata=seek;video.src=url;}else if(video.readyState>=1)seek();
      el('chatVideoInfo').textContent=`${page.video.path.split('/').pop()} · ${page.video.seconds.toFixed(3)} 秒。点击播放核对前后过程。`;
    }else{
      video.onloadedmetadata=null;video.removeAttribute('src');video.load();
      el('chatVideoInfo').textContent=activeStates.includes(detail.state)?'录像正在写入；结束并保存后可定位。':'此页缺少可靠录像定位，请核对下方过程记录及导出包中的录像。';
    }
  }
  async function poll(){
    if(polling||manageBusy)return;polling=true;const revision=listRevision;
    try{
      const listed=await api('chats');if(revision!==listRevision)return;
      rows=listed;const prior=active;active=rows.find(r=>activeStates.includes(r.state))||null;
      const captureRecord=active?await api(`chats/${active.id}`):null;if(revision!==listRevision)return;paintCapture(captureRecord);paintSessions();
      if(prior&&!active&&prior.state==='stopping')await openReview(prior.id);
      else if(selected)await loadDetail();
    }catch(error){el('chatProgress').textContent='聊天采集服务：'+error.message;}
    finally{polling=false;}
  }
  el('chatStart').onclick=action(async()=>{
    const row=await api('chats',{serial:serial(),quality:Number(el('mirrorQuality').value),caseName:el('chatCase').value,appName:el('chatApp').value,title:el('chatTitle').value,peer:el('chatPeer').value});
    active={...row,pageCount:0,markCount:0};paintCapture(row);await poll();
  });
  el('chatPage').onclick=action(async()=>{await command({action:'page'});el('chatProgress').textContent='正在保存当前整屏…';});
  el('chatMark').onclick=action(async()=>{await command({action:'mark',label:el('chatMarkLabel').value,note:el('chatMarkNote').value});el('chatMarkNote').value='';el('chatProgress').textContent='正在保存整屏与重点标记…';});
  el('chatTestScroll').onclick=action(async()=>{await command({action:'test-scroll',direction:el('chatDirection').value,speed:el('chatSpeed').value,top:Number(el('chatRegionTop').value),bottom:Number(el('chatRegionBottom').value)});await poll();});
  el('chatAuto').onclick=action(async()=>{await command({action:'auto',mode:el('chatMode').value,direction:el('chatDirection').value,speed:el('chatSpeed').value,limit:Number(el('chatLimit').value),top:Number(el('chatRegionTop').value),bottom:Number(el('chatRegionBottom').value)});await poll();});
  el('chatPause').onclick=action(async()=>{await command({action:'pause'});await poll();});
  el('chatEnd').onclick=action(async()=>{await command({action:'stop'});active.state='stopping';await poll();});
  el('chatReturn').onclick=()=>tab('chat');
  el('chatRefresh').onclick=action(poll);
  el('chatFold').onchange=paintPages;
  el('chatPageSelect').onchange=()=>{pageNumber=Number(el('chatPageSelect').value);paintPages();};
  el('chatPrev').onclick=()=>{const pages=shownPages(),index=pages.findIndex(p=>p.number===pageNumber);if(index>0){pageNumber=pages[index-1].number;paintPages();}};
  el('chatNext').onclick=()=>{const pages=shownPages(),index=pages.findIndex(p=>p.number===pageNumber);if(index<pages.length-1){pageNumber=pages[index+1].number;paintPages();}};
  el('chatExport').onclick=action(()=>download(`chats/${selected}/export`));
  el('chatOpenFolder').onclick=async()=>{
    if(folderOpening||!selected||detail?.id!==selected)return;
    const id=selected,button=el('chatOpenFolder'),status=el('chatFolderStatus');
    folderOpening=true;button.disabled=true;status.textContent='正在打开存储文件夹…';status.classList.remove('hidden');
    try{
      const result=await api(`chats/${id}/open-folder`,{});
      if(selected===id)status.textContent='已请求打开：'+result.path+'（截图和录像位于 originals 子文件夹）';
    }catch(error){if(selected===id)status.textContent=error.message;}
    finally{folderOpening=false;button.disabled=!selected||detail?.id!==selected;}
  };
  el('chatPageReviewed').onclick=action(async()=>{await command({action:'review',page:pageNumber,note:el('chatReviewNote').value||'已人工核对此页'},selected);await loadDetail();});
  el('chatEdit').onclick=()=>{
    for(const [id,key] of [['Case','caseName'],['App','appName'],['Title','title'],['Peer','peer']])el('chatMeta'+id).value=detail[key];
    el('chatMetadata').showModal();
  };
  el('chatMetaCancel').onclick=()=>el('chatMetadata').close();
  el('chatManageCancel').onclick=()=>{if(!manageBusy){managing=null;el('chatManageDialog').close();}};
  el('chatManageDialog').addEventListener('cancel',event=>{if(manageBusy)event.preventDefault();else managing=null;});
  el('chatManageSave').onclick=saveManagement;
  el('chatRenameInput').onkeydown=event=>{if(event.key==='Enter'&&!event.isComposing){event.preventDefault();saveManagement();}};
  el('chatMetaSave').onclick=action(async()=>{
    await command({action:'metadata',caseName:el('chatMetaCase').value,appName:el('chatMetaApp').value,title:el('chatMetaTitle').value,peer:el('chatMetaPeer').value},selected);
    el('chatMetadata').close();await loadDetail();await poll();
  });
  tab('chat');poll();setInterval(poll,1500);
})();
