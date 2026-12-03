(function (platform, used) {
  const visible = e => { const r=e.getBoundingClientRect(),s=getComputedStyle(e); return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none'&&s.opacity!=='0'; };
  if ([...document.querySelectorAll('input[type=password],input[autocomplete="one-time-code"],iframe[src*="captcha"],iframe[title*="challenge"]')].some(visible)) return {state:'interaction'};
  const choices=[];
  for (const [index,e] of [...document.querySelectorAll('a,button,input[type=button],input[type=submit],[role=button]')].entries()) {
    if(!visible(e)||e.disabled||e.getAttribute('aria-disabled')==='true')continue;
    const label=(e.innerText||e.value||e.getAttribute('aria-label')||'').replace(/\s+/g,' ').trim().slice(0,160);
    const href=e.href||'',text=label+' '+href;
    if(/登录|登入|注册|支付|购买|充值|转账|去信任|授权|删除|卸载|验证|sign\s*in|log\s*in|sign\s*up|purchase|payment|checkout|delete|uninstall/i.test(label))continue;
    if(platform==='ios'&&/android|安卓|\.apk(?:[?#]|$)/i.test(text))continue;
    if(platform==='android'&&/iphone|ios|苹果|\.ipa(?:[?#]|$)|itms-services:/i.test(text))continue;
    const definite=/^itms-services:/i.test(href)||/\.(apk|ipa|plist)(?:[?#]|$)/i.test(href);
    if(!definite&&!/下载|安装|download|install/i.test(label))continue;
    if(e.closest('form')?.querySelector('input[type=password],input[type=email],input[type=tel],input[autocomplete="cc-number"]'))continue;
    let score=definite?100:60;
    if(/^(立即)?(下载|安装)(应用|软件|APP)?$|^(download|install)( app)?$/i.test(label))score+=20;
    if(platform==='ios'&&/iphone|ios|苹果/i.test(text)||platform==='android'&&/android|安卓/i.test(text))score+=30;
    const key=location.href+'|'+label+'|'+href+'|'+index;
    if(used.includes(key))continue;
    if(href&&choices.some(c=>c.href===href&&c.label===label))continue;
    choices.push({e,key,href,label,score});
  }
  choices.sort((a,b)=>b.score-a.score);
  if(!choices.length)return {state:'waiting'};
  if(choices.length>1&&choices[0].score-choices[1].score<20)return {state:'ambiguous'};
  const chosen=choices[0];chosen.e.click();return {state:'clicked',key:chosen.key};
})
