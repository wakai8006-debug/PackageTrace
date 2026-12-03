'use strict';
// Presentation only: task execution and polling continue when the operator changes steps.
(() => {
  let step='input', followed=null, activeId=null;
  const steps=['input','confirm','progress','result'];
  const running=task=>['queued','running','browser_queued','browser_running','awaiting_user'].includes(task?.state);
  const show=(id,visible)=>$(id).classList.toggle('hidden',!visible);
  function validLink(report=false){
    const value=$('url').value.trim(); let error='';
    try {
      const parsed=new URL(value);
      if(!['http:','https:','itms-services:'].includes(parsed.protocol)||(parsed.protocol!=='itms-services:'&&!parsed.hostname))error='请使用 http、https 或 itms-services 安装链接。';
      if(parsed.username||parsed.password)error='请使用不含用户名与密码的链接。';
      if(value.length>16384)error='链接过长，请检查是否粘贴了网页正文。';
    } catch { error=value?'链接格式不完整，请包含 https:// 等开头。':'请先粘贴下载链接。'; }
    if(report&&error){$('inputError').textContent=error;show('inputError',true);$('url').focus();}
    return !error;
  }
  function paint(){
    document.body.dataset.acquireStep=step;
    show('new-task',['input','confirm'].includes(step));
    show('acquireInput',step==='input');show('acquireConfirm',step==='confirm');
    show('acquireTask',['progress','result'].includes(step));
    show('history',step==='history');show('acquireFinished',step==='result');
    $('acquireContext').textContent=step==='history'?'历史任务 · 文件与来源留存':followed&&['progress','result'].includes(step)?'当前获取任务':'新建获取任务';
    for(const button of document.querySelectorAll('[data-acquire-step]')){
      if(button.tagName!=='BUTTON')continue;
      const target=button.dataset.acquireStep;
      button.setAttribute('aria-current',target===step?'step':'false');
      const taskReady=!!followed&&current?.id===followed;
      button.disabled=creating||(target==='confirm'&&!validLink())||
        (target==='progress'&&(!followed||(taskReady&&!running(current))))||
        (target==='result'&&(!taskReady||running(current)));
      button.classList.toggle('is-past',step!=='history'&&steps.indexOf(target)<steps.indexOf(step));
    }
    for(const id of ['linkNext','editLink','newTask','anotherTask','finishNewTask','showHistory','activeTask'])$(id).disabled=creating;
    show('activeTask',!!activeId&&!(followed===activeId&&step==='progress'));
    selectNav(step==='history'?'#history':'#new-task');
  }
  function navigate(next,{focus=false}={}){
    if(creating)return;
    step=next;
    if(step==='confirm')$('entrySummary').textContent=$('url').value.trim();
    paint();
    if(focus){
      const target=step==='input'?$('url'):step==='confirm'?$('platform'):step==='history'?$('refresh'):$('taskTitle');
      if(!['INPUT','SELECT','BUTTON'].includes(target.tagName))target.tabIndex=-1;
      target.focus({preventScroll:true});
      $('acquireContext').scrollIntoView({block:'start',behavior:'instant'});
    }
  }
  function next(){if(validLink(true)){show('inputError',false);navigate('confirm',{focus:true});}}
  function draft(){if(creating)return;followed=null;show('inputError',false);document.querySelectorAll('#acquireConfirm details').forEach(d=>d.open=false);navigate('input',{focus:true});$('url').select();}
  function update(task){
    const waiting=task.state==='awaiting_user';
    const browsing=task.branches.some(b=>['browser_queued','browser_running'].includes(b.state));
    const saved=task.branches.filter(b=>b.artifact).length;
    const needsBrowser=task.branches.some(b=>b.state==='needs_browser');
    $('acquireStatusTitle').textContent=waiting?'发现可用入口，请确认下一步':running(task)?browsing?'正在自动处理动态网页':'正在获取安装包':saved?`已保存 ${saved} 个安装包`:task.state==='cancelled'?'任务已取消':task.state==='interrupted'?'任务已中断':'本次尚未保存安装包';
    $('acquireStatusHint').textContent=waiting?'在下方选择要处理的入口；临时文件需要确认后才会归档。':running(task)?'可以查看来源链。切换页面不会取消任务。':needsBrowser?'此入口需要网页操作，可点击下方“在浏览器继续”。':task.state==='partial'?'部分平台未完成，请查看各平台的原因；已保存文件仍可打开。':saved?'安装包与来源记录已归档到本地。':task.state==='cancelled'?'已结束本次请求。可返回填写链接，重新开始。':'请查看下方具体原因与来源记录，核对入口后重试。';
    $('acquireStatusIcon').textContent=waiting?'?':running(task)?'…':saved?'✓':'!';
    document.querySelector('.acquire-status').dataset.state=running(task)?waiting?'waiting':'running':saved?'saved':'attention';
    $('acquireFinishHint').textContent=saved?'在安装包卡片中打开所在目录，或导出本次脱敏报告。':'本次结果已记录，可从任务记录重新查看。';
    if(followed===task.id&&['progress','result'].includes(step)){
      step=running(task)?'progress':'result';paint();
    }
  }
  window.packageJourney={
    opened(task){followed=task.id;step=running(task)?'progress':'result';update(task);paint();$('acquireContext').scrollIntoView({block:'start',behavior:'instant'});},
    loading(id){followed=id;step='progress';$('taskTitle').textContent='正在读取浏览器任务';$('taskSub').textContent='';$('report').disabled=true;show('cancelTask',false);$('panel-packages').textContent='正在读取任务…';$('panel-chain').textContent='';$('acquireStatusTitle').textContent='已接收到浏览器下载';$('acquireStatusHint').textContent='正在读取获取进度。';paint();},
    update, draft, busy:paint,
    history(list){activeId=list.find(running)?.id||null;paint();},
    next
  };
  $('linkNext').onclick=next;$('url').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();next();}};
  $('url').addEventListener('input',paint);
  $('editLink').onclick=()=>navigate('input',{focus:true});
  for(const id of ['newTask','anotherTask','finishNewTask'])$(id).onclick=draft;
  $('showHistory').onclick=()=>navigate('history',{focus:true});
  $('activeTask').onclick=()=>{if(activeId)openTask(activeId);};
  for(const button of document.querySelectorAll('.acquire-steps button'))button.onclick=()=>{
    if(button.disabled)return;
    if(button.dataset.acquireStep==='confirm')next();else navigate(button.dataset.acquireStep,{focus:true});
  };
  for(const link of document.querySelectorAll('.nav-item:not(#browserNav)'))link.onclick=e=>{
    e.preventDefault();link.hash==='#history'?navigate('history',{focus:true}):draft();
  };
  paint();
})();
