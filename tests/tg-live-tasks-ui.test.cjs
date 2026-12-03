const {chromium}=require('playwright');
const {spawn}=require('node:child_process'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),data=path.join(root,'.test-data','tg-live-tasks-'+Date.now());fs.mkdirSync(data,{recursive:true});
const worker=spawn(path.join(root,'.tools/runtime/Scripts/python.exe'),['-X','utf8',path.join(root,'tests/fixtures/tg_workspace_host.py')],{cwd:root,windowsHide:true,stdio:['pipe','pipe','pipe']});
const token='synthetic-live-tasks-'+'a'.repeat(40);let stderr='';worker.stderr.on('data',b=>stderr+=b);
const ready=new Promise((resolve,reject)=>{let text='';const timer=setTimeout(()=>reject(Error(stderr)),20000);worker.stdout.on('data',b=>{text+=b;if(text.includes('\n')){clearTimeout(timer);resolve(JSON.parse(text.split('\n')[0]));}});worker.once('exit',code=>{clearTimeout(timer);reject(Error(code+':'+stderr));});});
worker.stdin.write(JSON.stringify({token,dataRoot:data})+'\n');
async function waitFor(fn){for(let i=0;i<120;i++){if(await fn())return;await new Promise(r=>setTimeout(r,100));}throw Error('condition timeout');}
(async()=>{let browser;try{
 const {origin}=await ready,headers={'X-PackageTrace-Token':token,'Content-Type':'application/json'};
 async function req(p,body,method){const r=await fetch(origin+p,{headers,method:method||(body===undefined?'GET':'POST'),...(body===undefined?{}:{body:JSON.stringify(body)})});assert.equal(r.status,200,await r.clone().text());return r.json();}
 const aid=(await req('/api/tg/accounts'))[0].account_id;
 browser=await chromium.launch({headless:true});const page=await browser.newPage({viewport:{width:1380,height:1000},extraHTTPHeaders:headers}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 async function openLive(){await page.goto(origin+'/index.html#/telegram/live?name='+aid);await page.getByRole('button',{name:'开始实时浏览',exact:true}).click();await page.getByRole('button',{name:'合成聊天',exact:false}).click();await page.getByText(/^(合成消息 205|最新消息已修改)$/).waitFor();}
 await openLive();await page.getByLabel('每 5 秒刷新').uncheck();const before=await req('/fixture/files');
 await page.getByLabel('选择消息 205',{exact:true}).check();await page.getByRole('button',{name:'预览保存范围',exact:true}).click();await page.getByRole('button',{name:'确认保存 4 条',exact:true}).waitFor();
 assert.deepEqual(await req('/fixture/files'),before,'preview must not persist chat content or advance cursors');
 const preview=await req('/api/tg/live/'+aid+'/selection-preview',{dialog_id:22,message_ids:[205],before:0,after:0});
 const other=await req('/api/tg/accounts',{case_id:'SYNTHETIC-CASE',display_name:'隔离测试'});
 const foreign=await fetch(origin+'/api/tg/live/'+other.account_id+'/save-selection',{method:'POST',headers,body:JSON.stringify({token:preview.token})});assert.equal(foreign.status,403);
 await req('/fixture/hold-identity',{});await page.getByRole('button',{name:'确认保存 4 条',exact:true}).click();
 await page.getByRole('link',{name:'查看任务进度 →'}).click();await page.getByText('等待此登录身份的连接释放',{exact:true}).waitFor();
 await page.getByLabel('后台并行上限').selectOption('1');await waitFor(async()=> (await req('/api/tg/task-center')).scheduler.parallel===1);
 let center=await req('/api/tg/task-center');const first=center.jobs[0].job_id;assert.equal(center.jobs[0].status,'queued');
 const wrong=await fetch(origin+'/api/tg/tasks/'+other.account_id+'/'+first+'/pause',{method:'POST',headers});assert.equal(wrong.status,403);
 await page.getByRole('button',{name:'暂停此任务',exact:true}).click();await waitFor(async()=> (await req('/api/tg/task-center')).jobs.find(j=>j.job_id===first).status==='cancelled');
 await req('/fixture/hold-identity?value=false',{});await page.getByRole('button',{name:'按原范围重试',exact:true}).click();
 await waitFor(async()=> (await req('/api/tg/task-center')).jobs.some(j=>j.retry_of===first&&j.status==='done'));
 center=await req('/api/tg/task-center');const saved=center.jobs.find(j=>j.retry_of===first),batch=saved.acquisition_id;
 assert.equal((await req('/api/tg/data/'+aid)).stats.messages,4);assert.deepEqual((await req('/api/tg/sync/'+aid)).checkpoints,{});
 await page.screenshot({path:path.join(data,'tasks-desktop.png')});
 await openLive();const message=page.locator('[data-message-id="205"]');await message.getByText('文字已保存 · 附件待下载',{exact:true}).waitFor();
 await message.locator('summary').click();await message.getByRole('link').first().click();await page.getByRole('heading',{name:'来源批次',exact:true}).waitFor();await page.getByText('合成消息 205',{exact:true}).waitFor();
 assert.equal(await page.getByLabel('核对批次').inputValue(),batch);
 await req('/fixture/edit-latest',{});await openLive();await page.locator('[data-message-id="205"]').getByText('线上与本地最新版本不同',{exact:true}).waitFor();
 await page.getByLabel('选择消息 205',{exact:true}).check();await page.getByLabel('上下文条数').selectOption('0');await page.getByRole('button',{name:'预览保存范围',exact:true}).click();await page.getByRole('button',{name:'确认保存 1 条',exact:true}).click();
 await waitFor(async()=> (await req('/api/tg/task-center')).jobs.filter(j=>j.status==='done').length===2);
 await page.goto(origin+`/index.html#/telegram/evidence?name=${aid}&batch=${batch}&dialog=22&message=205`);await page.getByText('合成消息 205',{exact:true}).waitFor();assert.equal(await page.getByText('最新消息已修改',{exact:true}).count(),0);
 await page.screenshot({path:path.join(data,'source-batch.png')});
 await req('/api/tg/sync/'+aid,{dialog_ids:[22],continuous:true,interval:10});await waitFor(async()=> (await req('/api/tg/sync/'+aid)).state==='waiting');
 await page.goto(origin+'/index.html#/telegram/tasks?name='+aid);await page.getByRole('button',{name:'暂停此同步',exact:true}).click();await waitFor(async()=> (await req('/api/tg/sync/'+aid)).state==='paused');
 await page.getByLabel('任务状态筛选').selectOption('attention');await page.getByRole('button',{name:'继续此同步',exact:true}).click();await waitFor(async()=> (await req('/api/tg/sync/'+aid)).state==='waiting');await req('/api/tg/sync/'+aid+'/stop',{});
 for(const width of [1024,480]){await page.setViewportSize({width,height:900});await page.goto(origin+'/index.html#/telegram/tasks?name='+aid);await page.getByLabel('任务状态筛选').selectOption('all');await page.locator('.tg-task-card').first().waitFor();assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'task center must fit');await openLive();await page.getByLabel('选择消息 205',{exact:true}).check();await page.getByRole('button',{name:'预览保存范围',exact:true}).click();await page.getByRole('region',{name:'确认保存范围'}).waitFor();assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'selection controls must fit');}
 await page.screenshot({path:path.join(data,'live-narrow.png'),fullPage:true});assert.deepEqual(errors,[]);
 console.log('PASS memory-only preview, explicit selection/context capture, cross-account token/job rejection, queued pause/retry, concurrency config, exact source batch after edit, sync pause/resume, desktop/narrow UI');console.log('Screenshots: '+data);
}finally{if(browser)await browser.close();worker.stdin.end();await new Promise(resolve=>{const timer=setTimeout(()=>{worker.kill();resolve()},15000);worker.once('exit',()=>{clearTimeout(timer);resolve()})})}})().catch(e=>{console.error(e);process.exitCode=1});
