const {chromium}=require('playwright');
const {spawn}=require('node:child_process'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),data=path.join(root,'.test-data','tg-retention-index-'+Date.now());fs.mkdirSync(data,{recursive:true});
const worker=spawn(path.join(root,'.tools/runtime/Scripts/python.exe'),['-X','utf8',path.join(root,'tests/fixtures/tg_workspace_host.py')],{cwd:root,windowsHide:true,stdio:['pipe','pipe','pipe']});
const token='synthetic-events-'+'b'.repeat(40);let stderr='';worker.stderr.on('data',b=>stderr+=b);
const ready=new Promise((resolve,reject)=>{let text='';const timer=setTimeout(()=>reject(Error(stderr)),20000);worker.stdout.on('data',b=>{text+=b;if(text.includes('\n')){clearTimeout(timer);resolve(JSON.parse(text.split('\n')[0]));}});worker.once('exit',code=>{clearTimeout(timer);reject(Error(code+':'+stderr));});});
worker.stdin.write(JSON.stringify({token,dataRoot:data})+'\n');
async function waitFor(fn){for(let i=0;i<160;i++){if(await fn())return;await new Promise(r=>setTimeout(r,100));}throw Error('condition timeout');}
(async()=>{let browser;try{
 const {origin}=await ready,headers={'X-PackageTrace-Token':token,'Content-Type':'application/json'};
 async function req(p,body,method){const r=await fetch(origin+p,{headers,method:method||(body===undefined?'GET':'POST'),...(body===undefined?{}:{body:JSON.stringify(body)})});assert.equal(r.status,200,await r.clone().text());return r.json();}
 const aid=(await req('/api/tg/accounts'))[0].account_id;
 browser=await chromium.launch({headless:true});const page=await browser.newPage({viewport:{width:1400,height:1000},extraHTTPHeaders:headers}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await req('/api/tg/sync/'+aid,{dialog_ids:[22],continuous:false});await waitFor(async()=> (await req('/api/tg/sync/'+aid)).state==='done');
 const originals=Object.fromEntries(Object.entries(await req('/fixture/files')).filter(([k])=>k.includes('acquisitions')));
 await page.goto(origin+'/index.html#/telegram/library?name='+aid);await page.getByRole('button',{name:'更新本地索引',exact:true}).click();
 await page.getByText('索引可用',{exact:true}).waitFor();await page.getByRole('button',{name:'检索消息',exact:true}).click();await page.locator('.tg-library-row').first().waitFor();assert.equal(await page.locator('.tg-library-row').count(),60);
 await page.getByRole('button',{name:'下一页消息',exact:true}).click();await page.getByText('第 2 页 · 60 条',{exact:true}).waitFor();assert.equal(await page.locator('.tg-library-row').first().getAttribute('data-message-id'),'145');
 await page.getByLabel('本地消息关键词').fill('合成消息 205');await page.getByRole('button',{name:'检索消息',exact:true}).click();await page.getByText('第 1 页 · 1 条',{exact:true}).waitFor();await page.locator('.tg-library-row').click();await page.getByRole('complementary',{name:'消息版本与来源'}).waitFor();
 await page.getByRole('link',{name:'查看对应封存批次 →',exact:true}).click();await page.getByText('合成消息 205',{exact:true}).waitFor();
 await page.goto(origin+'/index.html#/telegram/retention?name='+aid);await page.getByRole('button',{name:'读取会话列表',exact:true}).click();await page.locator('.tg-retention-dialogs input').first().check();
 assert.equal((await req('/api/tg/retention/'+aid)).state,'idle');await page.getByRole('button',{name:'开启持续留存',exact:true}).click();await waitFor(async()=> (await req('/api/tg/retention/'+aid)).state==='listening');await page.getByText('持续留存中',{exact:true}).waitFor();
 const other=await req('/api/tg/accounts',{case_id:'SYNTHETIC-CASE',display_name:'其他账号'});
 assert.equal((await fetch(origin+'/api/tg/retention/'+aid,{headers:{...headers,'X-TG-Account-ID':other.account_id}})).status,403);
 const editConnection=await fetch(origin+'/api/tg/accounts/'+aid+'/connection',{method:'PATCH',headers,body:JSON.stringify({proxy_url:''})});assert.equal(editConnection.status,409);
 for(const [kind,n] of [['new',1],['edit',2],['delete',3]]){await req('/fixture/retention-event?kind='+kind,{});await waitFor(async()=> {const s=await req('/api/tg/retention/'+aid);return s.events>=n&&s.state==='listening'});}
 const state=await req('/api/tg/retention/'+aid),detail=await req('/api/tg/index/'+aid+'/messages/22/206');assert(detail.deleted);assert.equal(detail.message.text,'编辑后的收款信息');assert.equal(detail.versions.length,3);
 const files=await req('/fixture/files');for(const [file,digest] of Object.entries(originals))assert.equal(files[file],digest);
 await page.screenshot({path:path.join(data,'retention-desktop.png'),fullPage:true});
 await page.goto(origin+`/index.html#/telegram/events?name=${aid}&batch=${state.last_batch_id}`);await page.getByRole('heading',{name:'删除事件',exact:true}).waitFor();await page.getByRole('link',{name:'查看本地消息与版本 →'}).click();await page.getByRole('complementary',{name:'消息版本与来源'}).waitFor();await page.getByText('编辑后的收款信息',{exact:true}).first().waitFor();
 await page.getByLabel('本地消息关键词').fill('收款信息');await page.getByRole('button',{name:'检索消息',exact:true}).click();await page.locator('.tg-library-row').first().waitFor();await page.locator('.tg-library-row').first().click();await page.getByRole('complementary',{name:'消息版本与来源'}).waitFor();
 await page.screenshot({path:path.join(data,'library-desktop.png'),fullPage:true});
 await page.goto(origin+'/index.html#/telegram/tasks?name='+aid);await page.getByRole('heading',{name:'消息变化持续留存',exact:true}).waitFor();await page.getByRole('button',{name:'暂停持续留存',exact:true}).click();await waitFor(async()=> (await req('/api/tg/retention/'+aid)).state==='paused');
 await page.goto(origin+'/index.html#/telegram/retention?name='+aid);await page.getByRole('button',{name:'继续持续留存',exact:true}).click();await waitFor(async()=> (await req('/api/tg/retention/'+aid)).state==='listening');await req('/fixture/retention-event?kind=gap',{});await waitFor(async()=> (await req('/api/tg/retention/'+aid)).needs_reset===true);
 await page.getByText('需要处理',{exact:true}).waitFor();assert(await page.getByRole('button',{name:'继续持续留存',exact:true}).isDisabled());
 for(const width of [1024,480]){
   await page.setViewportSize({width,height:900});await page.goto(origin+'/index.html#/telegram/retention?name='+aid);await page.getByRole('heading',{name:'持续留存消息变化',exact:true}).waitFor();assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'retention must fit');
   await page.screenshot({path:path.join(data,'retention-'+width+'.png'),fullPage:true});
   await page.goto(origin+`/index.html#/telegram/library?name=${aid}&dialog=22&message=206`);await page.getByRole('complementary',{name:'消息版本与来源'}).waitFor();assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'library must fit');
 }
 await page.screenshot({path:path.join(data,'library-narrow.png'),fullPage:true});assert.deepEqual(errors,[]);
 console.log('PASS scoped index build/search/keyset paging/source navigation, explicit retention, new/edit/delete provenance, signature view, identity-config guard, cross-scope denial, task-center pause, resume and visible gap, source immutability, desktop/narrow UI');console.log('Screenshots: '+data);
}finally{if(browser)await browser.close();worker.stdin.end();await new Promise(resolve=>{const timer=setTimeout(()=>{worker.kill();resolve()},15000);worker.once('exit',()=>{clearTimeout(timer);resolve()})})}})().catch(e=>{console.error(e);process.exitCode=1});
