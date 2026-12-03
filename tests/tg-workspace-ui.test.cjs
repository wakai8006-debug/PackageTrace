const {chromium}=require('playwright');
const {spawn}=require('node:child_process'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),data=path.join(root,'.test-data','tg-workspace-ui-'+Date.now());fs.mkdirSync(data,{recursive:true});
const worker=spawn(path.join(root,'.tools/runtime/Scripts/python.exe'),['-X','utf8',path.join(root,'tests/fixtures/tg_workspace_host.py')],{cwd:root,windowsHide:true,stdio:['pipe','pipe','pipe']});
const token='synthetic-tg-workspace-'+'a'.repeat(40);let stderr='';worker.stderr.on('data',b=>stderr+=b);
const ready=new Promise((resolve,reject)=>{let text='';const timer=setTimeout(()=>reject(Error(stderr)),20000);worker.stdout.on('data',b=>{text+=b;if(text.includes('\n')){clearTimeout(timer);resolve(JSON.parse(text.split('\n')[0]));}});worker.once('exit',code=>{clearTimeout(timer);reject(Error(code+':'+stderr));});});
worker.stdin.write(JSON.stringify({token,dataRoot:data})+'\n');
async function waitFor(fn){for(let i=0;i<120;i++){if(await fn())return;await new Promise(r=>setTimeout(r,250));}throw Error('condition timeout');}
(async()=>{let browser;try{
  const {origin}=await ready;const headers={'X-PackageTrace-Token':token};
  async function get(p){const r=await fetch(origin+p,{headers});assert.equal(r.status,200);return r.json();}
  browser=await chromium.launch({headless:true});const context=await browser.newContext({viewport:{width:1350,height:1000},extraHTTPHeaders:headers});
  const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto(origin+'/index.html#/telegram/live');await page.getByLabel('实时浏览账号').selectOption((await get('/api/tg/accounts'))[0].account_id);
  await page.getByRole('button',{name:'开始实时浏览',exact:true}).waitFor();const before=await get('/fixture/files');
  await page.getByRole('button',{name:'开始实时浏览',exact:true}).click();await page.getByRole('button',{name:'合成聊天',exact:false}).click();
  await page.getByText('合成消息 205',{exact:true}).waitFor();assert.equal(await page.locator('.tg-live-messages article').count(),100);
  assert.equal(await page.locator('.tg-live-messages img,.tg-live-messages video').count(),0);
  assert.deepEqual(await get('/fixture/files'),before);
  await page.getByRole('button',{name:'查看更早 100 条'}).click();await page.getByText('合成消息 105',{exact:true}).waitFor();
  assert.equal(await page.locator('.tg-live-messages article').count(),100);assert(await page.getByLabel('每 5 秒刷新').isDisabled());
  await page.getByRole('button',{name:'返回最新 / 刷新'}).click();await page.getByText('合成消息 205',{exact:true}).waitFor();
  await fetch(origin+'/fixture/add',{method:'POST',headers});await page.getByText('合成消息 208',{exact:true}).waitFor({timeout:12000});
  await page.screenshot({path:path.join(data,'live-desktop.png')});
  await page.getByRole('link',{name:'下载此会话 / 设置同步'}).click();
  await page.getByRole('button',{name:'立即增量更新',exact:true}).click();
  await waitFor(async()=> (await get('/api/tg/sync/synthetic')).state==='done');
  await waitFor(async()=> (await get('/api/tg/data/synthetic')).stats.messages===208);
  await page.getByText('已下载数据 · 增量更新',{exact:true}).waitFor();
  const saved=await get('/fixture/files'),sealed=Object.fromEntries(Object.entries(saved).filter(([k])=>k.includes('acquisitions')));
  await fetch(origin+'/fixture/add',{method:'POST',headers});
  await page.getByRole('button',{name:'开启持续同步',exact:true}).click();
  await waitFor(async()=> (await get('/api/tg/sync/synthetic')).state==='waiting');
  await waitFor(async()=> (await get('/api/tg/data/synthetic')).stats.messages===211);
  const after=await get('/fixture/files');for(const [k,v] of Object.entries(sealed))assert.equal(after[k],v,k);
  await page.locator('.module-header').getByRole('link',{name:'实时浏览',exact:true}).click();assert.equal((await get('/api/tg/sync/synthetic')).state,'waiting');
  await page.goto(origin+'/index.html#/telegram/data?name=synthetic');await page.getByRole('button',{name:'暂停同步',exact:true}).click();
  await waitFor(async()=> (await get('/api/tg/sync/synthetic')).state==='paused');
  await page.getByRole('button',{name:'同步范围',exact:false}).click();await page.getByText('同时下载新增消息的附件',{exact:true}).waitFor();
  await page.screenshot({path:path.join(data,'downloaded-desktop.png'),fullPage:false});
  for(const width of [1024,480]){
    await page.setViewportSize({width,height:900});
    await page.goto(origin+'/index.html#/telegram/data?name=synthetic');await page.locator('.tg-sync-panel').waitFor();
    assert(await page.locator('.tg-sync-panel').evaluate(el=>el.getBoundingClientRect().right<=innerWidth),'sync controls fit');
    await page.goto(origin+'/index.html#/telegram/live');await page.getByLabel('实时浏览账号').waitFor();
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'live layout fits');
  }
  await page.screenshot({path:path.join(data,'live-narrow.png'),fullPage:true});
  assert.deepEqual(errors,[]);
  const denied=await fetch(origin+'/api/tg/live/synthetic/dialogs');assert.equal(denied.status,403);
  console.log('PASS memory-only online messages/history/polling; incremental batches; preserved seals; continuous sync across tabs; pause; responsive controls; authorization');
  console.log('Screenshots: '+data);
}finally{if(browser)await browser.close();worker.stdin.end();await new Promise(resolve=>{const timer=setTimeout(()=>{worker.kill();resolve();},15000);worker.once('exit',()=>{clearTimeout(timer);resolve();});});}})().catch(e=>{console.error(e);process.exitCode=1;});
