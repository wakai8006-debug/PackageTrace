const {chromium}=require('playwright'),{spawn}=require('node:child_process'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),data=path.join(root,'.test-data','tg-accounts-ui-'+Date.now());fs.mkdirSync(data,{recursive:true});
const worker=spawn(path.join(root,'.tools/runtime/Scripts/python.exe'),['-X','utf8',path.join(root,'tests/fixtures/tg_accounts_host.py')],{cwd:root,windowsHide:true,stdio:['pipe','pipe','pipe']});
const token='tg-accounts-test-'+'f'.repeat(40);let stderr='';worker.stderr.on('data',b=>stderr+=b);
const ready=new Promise((resolve,reject)=>{let text='';const t=setTimeout(()=>reject(Error(stderr)),30000);worker.stdout.on('data',b=>{text+=b;if(text.includes('\n')){clearTimeout(t);resolve(JSON.parse(text.split('\n')[0]));}});worker.once('exit',code=>{clearTimeout(t);reject(Error(code+':'+stderr));});});
worker.stdin.write(JSON.stringify({token,dataRoot:data})+'\n');
(async()=>{let browser;try{
  const {origin}=await ready,headers={'X-PackageTrace-Token':token,'Content-Type':'application/json'};
  async function request(url,body,method){const r=await fetch(origin+url,{headers,method:method||(body?'POST':'GET'),...(body?{body:JSON.stringify(body)}:{})});assert.equal(r.status,200,await r.clone().text());return r.json();}
  const {a,b}=await request('/fixture/ids');
  browser=await chromium.launch({headless:true});const context=await browser.newContext({viewport:{width:1360,height:1000},extraHTTPHeaders:headers});const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto(origin+'/index.html#/telegram/accounts');await page.locator('.tg-account-card').nth(1).waitFor();
  assert.equal(await page.getByRole('heading',{name:'同名账号',exact:true}).count(),2);
  await page.getByLabel('筛选案件').selectOption('case-A');assert.equal(await page.locator('.tg-account-card').count(),1);
  await page.getByRole('button',{name:'重命名',exact:true}).click();await page.getByLabel('账号备注',{exact:true}).fill('重点账号 A');await page.getByRole('button',{name:'保存',exact:true}).click();await page.getByRole('heading',{name:'重点账号 A',exact:true}).waitFor();
  assert.equal((await request('/api/tg/data/'+a)).dialogs[0].messages[0].text,'A 专属记录 1');
  await page.getByLabel('筛选案件').selectOption('');await page.screenshot({path:path.join(data,'account-center.png'),fullPage:true});
  // A slow response arrives after changing to B; it must never repaint B's view.
  await request('/fixture/delay',{});
  await page.goto(origin+'/index.html#/telegram/data?name='+a);await page.getByLabel('切换当前账号').selectOption(b);
  await page.getByText('合成聊天',{exact:true}).first().click();
  await page.getByText('B 专属记录 1',{exact:true}).first().waitFor();await page.waitForTimeout(1600);
  assert.equal(await page.getByText('A 专属记录 1',{exact:true}).count(),0);
  assert.match(await page.locator('.tg-account-scope').innerText(),/case-B/);
  // Two subscriptions have distinct cursors; stopping A leaves B running.
  await request('/api/tg/sync/'+a,{dialog_ids:[22],continuous:true});await request('/api/tg/sync/'+b,{dialog_ids:[22],continuous:true});
  await request('/api/tg/sync/'+a+'/stop',{});await page.waitForTimeout(600);
  assert.equal((await request('/api/tg/sync/'+a)).state,'paused');assert.equal((await request('/api/tg/sync/'+b)).state,'waiting');
  await page.goto(origin+'/index.html#/telegram/accounts');const card=page.locator(`[data-account-id="${a}"]`);await card.getByText('连接与凭据',{exact:true}).click();await card.getByRole('button',{name:'移除本机凭据',exact:true}).click();
  await page.getByRole('dialog',{name:'移除本机凭据'}).waitFor();await page.getByRole('button',{name:'确认移除本机凭据'}).click();await card.getByText('凭据已移除',{exact:true}).waitFor();
  assert.equal((await request('/api/tg/data/'+a)).dialogs[0].messages[0].text,'A 专属记录 1');
  assert.equal((await request('/api/tg/sync/'+b)).state,'waiting');await request('/api/tg/sync/'+b+'/stop',{});
  for(const width of [1024,480]){await page.setViewportSize({width,height:900});await page.goto(origin+'/index.html#/telegram/accounts');await page.locator('.tg-account-card').nth(1).waitFor();assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'account center fits '+width);}
  await page.screenshot({path:path.join(data,'account-center-narrow.png'),fullPage:true});
  await page.getByRole('button',{name:'添加账号',exact:true}).click();await page.getByLabel('新账号所属案件').selectOption('case-A');await page.getByLabel('账号备注',{exact:true}).fill('同名账号');await page.getByRole('button',{name:'保存并授权'}).click();
  await page.waitForURL(/account=/);await page.getByText('QR 关联登录',{exact:true}).waitFor();
  const accounts=await request('/api/tg/accounts');assert.equal(accounts.length,3);assert.equal(new Set(accounts.map(a=>a.account_id)).size,3);
  assert.deepEqual(errors,[]);console.log('PASS account center, same labels, rename, late response isolation, concurrent sync and scoped pause, credential removal preserves archives, onboarding, responsive UI');console.log(data);
}finally{if(browser)await browser.close();worker.stdin.end();await new Promise(resolve=>{const t=setTimeout(()=>{worker.kill();resolve();},15000);worker.once('exit',()=>{clearTimeout(t);resolve();});});}})().catch(e=>{console.error(e);process.exitCode=1;});
