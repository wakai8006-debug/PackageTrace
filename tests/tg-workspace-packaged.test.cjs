const {chromium}=require('playwright'),{spawn}=require('node:child_process'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),workerPath=path.resolve(process.argv[2]),data=path.join(root,'.test-data','tg-packaged-'+Date.now());
const accounts=path.join(data,'tg_accounts'),caseRoot=path.join(accounts,'cases','synthetic');fs.mkdirSync(path.join(caseRoot,'accounts','synthetic','private'),{recursive:true});
fs.writeFileSync(path.join(accounts,'registry.json'),JSON.stringify({synthetic:{name:'synthetic',account_id:'synthetic',case_id:'synthetic',status:'active',account_root:path.join(caseRoot,'accounts','synthetic'),acquisitions:[],meta:{name:'未授权合成账号'}}}));
fs.writeFileSync(path.join(accounts,'cases.json'),JSON.stringify({synthetic:{case_id:'synthetic',root:caseRoot,custom_save_path:true,title:'合成验证'}}));
const token='tg-packaged-test-'+'f'.repeat(40),worker=spawn(workerPath,[],{windowsHide:true,stdio:['pipe','pipe','pipe']});let stderr='';worker.stderr.on('data',b=>stderr+=b);
const ready=new Promise((resolve,reject)=>{let text='';const timeout=setTimeout(()=>reject(Error(stderr)),20000);worker.stdout.on('data',b=>{text+=b;if(text.includes('\n')){clearTimeout(timeout);resolve(JSON.parse(text.split('\n')[0]));}});worker.on('exit',code=>{clearTimeout(timeout);reject(Error(code+':'+stderr));});});
worker.stdin.write(JSON.stringify({token,dataRoot:data})+'\n');
(async()=>{let browser;try{
  const {origin}=await ready,headers={'X-PackageTrace-Token':token,'Content-Type':'application/json'};
  async function request(route,payload){const r=await fetch(origin+route,{headers,...(payload!==undefined?{method:'POST',body:JSON.stringify(payload)}:{})});return [r.status,await r.json()];}
  assert.equal((await request('/api/tg/sync/synthetic'))[1].state,'idle');
  assert.equal((await request('/api/tg/retention/synthetic'))[1].state,'idle');
  assert.equal((await request('/api/tg/index/synthetic'))[1].available,false);
  assert.equal((await request('/api/tg/index/synthetic',{rebuild:false}))[0],200);
  for(let i=0;i<60;i++){if((await request('/api/tg/index/synthetic'))[1].state==='done')break;await new Promise(r=>setTimeout(r,100));}
  assert.equal((await request('/api/tg/index/synthetic'))[1].available,true);
  assert.deepEqual((await request('/api/tg/index/synthetic/messages'))[1].items,[]);
  assert.equal((await request('/api/tg/retention/synthetic',{dialog_ids:[]}))[0],422);
  assert.equal((await request('/api/tg/retention/synthetic',{dialog_ids:[22]}))[0],200);
  for(let i=0;i<60;i++){if((await request('/api/tg/retention/synthetic'))[1].state==='error')break;await new Promise(r=>setTimeout(r,100));}
  assert.equal((await request('/api/tg/retention/synthetic'))[1].state,'error');
  assert.match((await request('/api/tg/retention/synthetic'))[1].error,/尚无可用登录凭据/);
  assert.equal((await request('/api/tg/sync/synthetic',{dialog_ids:[]}))[0],422);
  const live=await request('/api/tg/live/synthetic/dialogs');assert.equal(live[0],422);assert.match(live[1].detail,/尚无可用登录凭据/);
  assert.equal((await request('/api/tg/sync/synthetic',{dialog_ids:[22],continuous:true}))[0],200);
  let state;for(let i=0;i<30;i++){state=(await request('/api/tg/sync/synthetic'))[1];if(state.state==='error')break;await new Promise(r=>setTimeout(r,100));}
  assert.equal(state.state,'error');assert.match(state.error,/尚无可用登录凭据/);
  const tasks=(await request('/api/tg/task-center'))[1];assert.equal(tasks.scheduler.parallel,2);assert.equal(tasks.scheduler.items.length,0);assert(tasks.syncs.some(s=>s.account_id==='synthetic'&&s.state==='error'));
  const parallel=await fetch(origin+'/api/tg/task-center/config',{method:'PUT',headers,body:JSON.stringify({parallel:1})});assert.equal(parallel.status,200);
  assert.equal((await request('/api/tg/task-center'))[1].scheduler.parallel,1);
  assert.equal((await request('/api/tg/live/synthetic/save-selection',{token:'expired'}))[0],409);
  assert.equal((await request('/api/tg/live/synthetic/selection-preview',{dialog_id:22,message_ids:[1]}))[0],422);
  assert.equal((await fetch(origin+'/api/tg/sync/synthetic')).status,403);
  // Exercise native Windows DPAPI and account ownership in the actual EXE.
  const a=(await request('/api/tg/accounts',{case_id:'synthetic',display_name:'同名合成账号'}))[1];
  const b=(await request('/api/tg/accounts',{case_id:'synthetic',display_name:'同名合成账号'}))[1];
  assert.notEqual(a.account_id,b.account_id);
  const renamed=await fetch(origin+'/api/tg/accounts/'+a.account_id,{method:'PATCH',headers,body:JSON.stringify({display_name:'合成账号 A'})});assert.equal(renamed.status,200);
  const bVault=path.join(data,'credentials',b.account_id+'.dpapi'),bBefore=fs.readFileSync(bVault);
  const f=new FormData();f.set('name',a.account_id);f.set('case_id','synthetic');f.set('dc_id','2');f.set('auth_key','5a'.repeat(256));
  const imported=await fetch(origin+'/api/tg/import-key',{method:'POST',headers:{'X-PackageTrace-Token':token},body:f});assert.equal(imported.status,200,await imported.clone().text());
  assert(!fs.readFileSync(path.join(data,'credentials',a.account_id+'.dpapi')).includes(Buffer.alloc(32,0x5a)));
  assert(!fs.existsSync(path.join(a.account_root,'private','account.session')));
  for(const row of [a,b]){
    const ar=path.join(row.account_root,'acquisitions','sample-batch');fs.mkdirSync(path.join(ar,'media'),{recursive:true});
    fs.writeFileSync(path.join(ar,'result.json'),JSON.stringify({acquisition_id:'sample-batch',status:'done',account:{account_id:row.account_id,case_id:'synthetic'},stats:{dialogs:1,messages:1},dialogs:[{id:22,name:'合成聊天',messages:[{id:1,text:row.account_id}]}]}));
    fs.writeFileSync(path.join(ar,'media','sample.png'),'SYNTHETIC MEDIA');
  }
  const foreign=path.relative(accounts,path.join(b.account_root,'acquisitions','sample-batch','media','sample.png')).split(path.sep).join('/');
  assert.equal((await request('/api/tg/media?name='+a.account_id+'&p='+encodeURIComponent(foreign)))[0],403);
  assert.equal((await request('/api/tg/data/'+a.account_id))[1].dialogs[0].messages[0].text,a.account_id);
  const removed=await fetch(origin+'/api/tg/accounts/'+a.account_id,{method:'DELETE',headers});assert.equal(removed.status,200);
  assert(fs.existsSync(path.join(a.account_root,'acquisitions','sample-batch','result.json')));
  assert(!fs.existsSync(path.join(data,'credentials',a.account_id+'.dpapi')));assert.deepEqual(fs.readFileSync(bVault),bBefore);
  browser=await chromium.launch({headless:true});const page=await browser.newPage({viewport:{width:1250,height:900},extraHTTPHeaders:{'X-PackageTrace-Token':token}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto(origin+'/index.html#/telegram/library?name=synthetic');await page.getByText('索引可用',{exact:true}).waitFor();await page.getByRole('button',{name:'检索消息',exact:true}).click();await page.getByText('此范围内没有已索引的消息。',{exact:true}).waitFor();
  await page.goto(origin+'/index.html#/telegram/retention?name=synthetic');await page.getByText('需要处理',{exact:true}).waitFor();await page.getByRole('button',{name:'继续持续留存',exact:true}).waitFor();
  await page.goto(origin+'/index.html#/telegram/live');await page.getByRole('heading',{name:'实时浏览',exact:true}).waitFor();
  await page.getByLabel('实时浏览账号').selectOption('synthetic');await page.getByRole('button',{name:'开始实时浏览',exact:true}).click();
  await page.getByRole('alert').filter({hasText:'尚无可用登录凭据'}).waitFor();
  await page.goto(origin+'/index.html#/telegram/data?name=synthetic');await page.getByRole('heading',{name:'已下载数据 · 增量更新',exact:true}).waitFor();
  await page.goto(origin+'/index.html#/telegram/accounts');await page.getByRole('heading',{name:'合成账号 A',exact:true}).waitFor();
  assert.equal(await page.locator('.tg-account-card').count(),3);
  await page.getByRole('link',{name:'任务中心',exact:true}).click();await page.getByRole('heading',{name:'任务中心',exact:true}).waitFor();await page.getByLabel('任务状态筛选').selectOption('attention');await page.getByRole('button',{name:'继续此同步',exact:true}).waitFor();assert.equal(await page.getByLabel('后台并行上限').inputValue(),'1');
  assert.equal(fs.existsSync(path.join(caseRoot,'accounts','synthetic','private','account.session')),false);
  // Storage endpoints are exercised in the frozen worker, against this synthetic workspace only.
  await page.getByRole('link',{name:'存储管理',exact:true}).click();await page.getByRole('heading',{name:'存储与下载',exact:true}).waitFor();
  const storage=(await request('/api/local/storage'))[1];assert.equal(storage.cases[0].accounts.length,3);
  const saved=await fetch(origin+'/api/local/storage/policy/'+b.account_id,{method:'PUT',headers,body:JSON.stringify({media_types:['photo'],file_mb:1,batch_mb:2,reserve_mb:128})});assert.equal(saved.status,200,await saved.text());
  const target=data+'-migrated';const plan=await request('/api/local/storage/migrate/preview',{case_id:'synthetic',target});assert.equal(plan[0],200);assert(plan[1].enough_space);
  assert.equal((await request('/api/local/storage/migrate',{case_id:'synthetic',target,confirm:true}))[0],200);
  for(let i=0;i<100;i++){const op=(await request('/api/local/storage/operation'))[1];if(op.state==='done')break;if(op.state==='error')throw Error(op.message);await new Promise(r=>setTimeout(r,100))}
  assert.equal((await request('/api/local/storage/operation'))[1].state,'done');assert(fs.existsSync(caseRoot));assert(fs.existsSync(target));
  assert.equal((await request('/api/tg/data/'+b.account_id))[1].dialogs[0].messages[0].text,b.account_id);
  const post=(await request('/api/local/storage'))[1];assert.equal(post.cases[0].accounts.find(x=>x.account_id===b.account_id).policy.file_mb,1);
  assert.deepEqual(fs.readFileSync(bVault),bBefore);
  const legacy=path.join(accounts,'dumps','synthetic');fs.mkdirSync(legacy,{recursive:true});
  fs.writeFileSync(path.join(legacy,'dump_20261006_120000.json'),JSON.stringify({account:{account_id:'synthetic',case_id:'synthetic'},dialogs:[{id:22,name:'打包交付验证',messages:[{id:1,date:'2026-10-06T00:00:00Z',text:'SYNTHETIC DELIVERY'}]}]}));
  const dp=await request('/api/tg/delivery/synthetic/preview',{target:data+'-delivery',dialog_ids:[22],messages:[[22,1]],media:false});assert.equal(dp[0],200,JSON.stringify(dp));assert.equal(dp[1].messages,1);assert(dp[1].gaps>0);
  assert.equal((await request('/api/tg/delivery/synthetic',{token:dp[1].token}))[0],200);
  for(let i=0;i<100;i++){const status=(await request('/api/tg/delivery/synthetic'))[1];if(status.state==='done')break;if(status.state==='error')throw Error(status.message);await new Promise(r=>setTimeout(r,100))}
  assert.equal((await request('/api/tg/delivery/synthetic'))[1].state,'done');assert.equal((await request('/api/tg/delivery/synthetic/verify',{}))[1].valid,true);
  await page.goto(origin+'/index.html#/telegram/data?name=synthetic&view=delivery');await page.getByRole('heading',{name:'3 · 交付完成',exact:true}).waitFor();
  assert.equal((await request('/api/tg/task-center'))[1].deliveries[0].state,'done');
  console.log('PASS frozen folder delivery, unsigned legacy source marked, signing and file verification, parent coordinator and downloaded-data UI');
  console.log('PASS packaged storage page/API, isolated attachment policy, verified migration and historical data readback, credentials remain outside migrated case');
  assert.deepEqual(errors,[]);console.log('PASS packaged TG worker, account center, same labels, DPAPI session import, foreign media denial, credential removal preserves archives, authorization and missing-credential recovery; no Telegram network or user data');
}finally{if(browser)await browser.close();worker.stdin.end();await new Promise(resolve=>{const timer=setTimeout(()=>{worker.kill();resolve();},15000);worker.once('exit',()=>{clearTimeout(timer);resolve();});});}})().catch(e=>{console.error(e);process.exitCode=1;});
