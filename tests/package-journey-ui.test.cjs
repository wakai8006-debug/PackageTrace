// Guided UI against the real packaged acquisition worker and locally owned APK/IPA fixtures.
const {chromium}=require('playwright');
const {spawn}=require('node:child_process');
const {createInterface}=require('node:readline');
const http=require('node:http'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..');
const release=process.env.PACKAGE_UI_RELEASE;
const ui=path.join(root,release||'','modules/package-acquire/ui');
const executable=path.join(root,release||'artifacts/PackageTrace-0.10.0-alpha.1-win-x64-standalone-20261001-114525','modules/package-acquire/runtime/PackageAcquire.Worker.exe');
const data=path.join(root,'.test-data','package-journey-'+Date.now());fs.mkdirSync(data,{recursive:true});
const worker=spawn(executable,['--stdio','--data',data],{windowsHide:true,stdio:['pipe','pipe','pipe']});
const fixture=spawn(path.join(root,'tests/PackageAcquire.Tests/bin/Release/net8.0/PackageAcquire.Tests.exe'),['--serve'],{windowsHide:true,stdio:['ignore','pipe','pipe']});
const pending=new Map(),calls=[];let diagnostic='';
for(const child of [worker,fixture])child.stderr.on('data',b=>diagnostic+=b);
createInterface({input:worker.stdout}).on('line',line=>{const response=JSON.parse(line),p=pending.get(response.requestId);if(p){clearTimeout(p.timer);pending.delete(response.requestId);p.resolve(response);}});
function request(message){calls.push(message);return new Promise((resolve,reject)=>{
 const timer=setTimeout(()=>{pending.delete(message.requestId);reject(Error('Worker timeout '+diagnostic));},20000);
 pending.set(message.requestId,{resolve,reject,timer});worker.stdin.write(JSON.stringify(message)+'\n');
});}
const fixtureReady=new Promise((resolve,reject)=>{
 const timer=setTimeout(()=>reject(Error('Fixture startup timeout '+diagnostic)),15000);
 createInterface({input:fixture.stdout}).on('line',line=>{if(line.startsWith('FIXTURE_URL=')){clearTimeout(timer);resolve(line.slice(12));}});
 fixture.on('error',e=>{clearTimeout(timer);reject(e);});fixture.on('exit',code=>{clearTimeout(timer);reject(Error('Fixture exited '+code+' '+diagnostic));});
});
const server=http.createServer(async(req,res)=>{try{
 const url=new URL(req.url,'http://fixture');
 if(url.pathname==='/api'){
  let text='';for await(const chunk of req)text+=chunk;
  const message=JSON.parse(text),result=message.type==='browser.open'?(calls.push(message),{ok:true,result:{}}):await request(message);
  res.setHeader('Content-Type','application/json');res.end(JSON.stringify(result));return;
 }
 const relative=url.pathname==='/'?'index.html':url.pathname.slice(1),file=path.resolve(ui,relative);
 if(!file.startsWith(path.resolve(ui)+path.sep)||!fs.existsSync(file)){res.writeHead(404).end();return;}
 res.setHeader('Content-Type',file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':file.endsWith('.png')?'image/png':'text/html');res.end(fs.readFileSync(file));
}catch(e){res.writeHead(500).end(e.message);}});
(async()=>{let browser;try{
 const fixtureUrl=await fixtureReady;await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({headless:true});const page=await browser.newPage({viewport:{width:1440,height:1050}}),errors=[];
 page.on('pageerror',e=>errors.push(e.message));const origin='http://127.0.0.1:'+server.address().port;
 const state=s=>page.waitForFunction(s=>document.body.dataset.acquireStep===s,s);
 const createCalls=()=>calls.filter(c=>c.type==='tasks.create');
 async function prepare(url){await page.locator('#anotherTask').click();await page.locator('#url').fill(url);await page.locator('#linkNext').click();await state('confirm');}
 await page.goto(origin+'/?embed=1');await page.waitForFunction(()=>document.querySelector('#connection').textContent==='本地引擎已连接');
 assert(await page.locator('#acquireInput').isVisible());assert(!await page.locator('#acquireTask').isVisible());assert(!await page.locator('#history').isVisible());
 await page.locator('#linkNext').click();assert(await page.locator('#inputError').isVisible());
 await page.locator('#url').fill('javascript:alert(1)');await page.locator('#url').press('Enter');await state('input');
 assert.equal(createCalls().length,0);
 await page.locator('#url').fill(fixtureUrl+'/ua?signature=a%2Bb&encoded=%252F');await page.locator('#url').press('Enter');await state('confirm');
 assert.equal(createCalls().length,0,'next/Enter must never start a network acquisition');
 assert(!await page.locator('#library').isVisible());assert(!await page.locator('#history').isVisible());
 await page.locator('#editLink').click();await state('input');
 await page.screenshot({path:path.join(data,'01-input.png'),fullPage:true});
 await page.locator('#linkNext').click();await page.screenshot({path:path.join(data,'02-confirm.png'),fullPage:true});
 await page.locator('#acquire').click();await state('result');
 assert.equal(createCalls()[0].payload.url,fixtureUrl+'/ua?signature=a%2Bb&encoded=%252F');
 assert.equal(await page.locator('[data-action=locate]').count(),2,'real APK and IPA committed');
 assert.match(await page.locator('#acquireStatusTitle').textContent(),/已保存 2/);
 await page.locator('[data-action=source]').first().click();assert(await page.locator('#panel-chain').isVisible());
 await page.locator('#report').click();await page.locator('#dialog[open]').waitFor();assert.match(await page.locator('#dialogTitle').textContent(),/已导出/);await page.locator('#closeDialog').click();
 await page.locator('#tab-packages').click();await page.locator('[data-action=locate]').first().click();await page.locator('#dialog[open]').waitFor();assert.match(await page.locator('#dialogBody').textContent(),/library/);await page.locator('#closeDialog').click();
 await page.screenshot({path:path.join(data,'04-result.png'),fullPage:true});
 console.log('PASS input validation, no early download, exact signed URL, dual APK/IPA acquisition, source, locate and report');
 await prepare(fixtureUrl+'/ambiguous');await page.locator('#platform').selectOption('android');await page.locator('#inspect').click();
 await page.waitForFunction(()=>document.querySelectorAll('[data-action=choose]').length===2);await state('progress');
 assert.match(await page.locator('#acquireStatusTitle').textContent(),/请确认/);
 await page.locator('[data-action=choose]').first().click();await state('result');
 await prepare(fixtureUrl+'/inspect.apk');await page.locator('#inspect').click();
 await page.waitForFunction(()=>document.querySelectorAll('[data-action=choose]').length===1);await state('progress');
 assert.match(await page.locator('[data-action=choose]').textContent(),/保存已接收/);
 await page.locator('[data-action=choose]').click();await state('result');
 assert.equal(createCalls().at(-1).payload.mode,'inspect');
 console.log('PASS inspect candidates, temporary-file confirmation and final save stay in the correct step');
 await prepare(fixtureUrl+'/slow');await page.locator('#acquire').click();await state('progress');
 const slowId=await page.evaluate(()=>current.id);
 await page.locator('#anotherTask').click();await page.locator('#url').fill('https://draft.example/new');
 await page.waitForTimeout(1200);await state('input');assert.equal(await page.locator('#url').inputValue(),'https://draft.example/new');
 await page.locator('#activeTask').click();await state('progress');
 await page.locator('#showHistory').click();await state('history');await page.waitForTimeout(1200);await state('history');
 await page.locator(`[data-task="${slowId}"]`).click();await state('progress');
 await page.locator('#cancelTask').click();await state('result');assert.match(await page.locator('#acquireStatusTitle').textContent(),/取消/);
 assert.equal(calls.filter(c=>c.type==='tasks.cancel').length,1,'navigation never cancels jobs');
 console.log('PASS background task survives new draft/history, resume and explicit cancellation');
 const ota='itms-services://?action=download-manifest&url='+encodeURIComponent(fixtureUrl+'/manifest.plist');
 await prepare(ota);await page.locator('#platform').selectOption('ios');await page.locator('#acquire').click();await state('result');
 assert.equal(createCalls().at(-1).payload.url,ota);assert.equal(await page.locator('[data-action=locate]').count(),1);
 const savedId=await page.evaluate(()=>current.id);
 await prepare(fixtureUrl+'/unknown');await page.locator('#acquire').click();await state('result');assert.match(await page.locator('#acquireStatusTitle').textContent(),/尚未/);
 await page.locator('[data-action=browser]').click();assert.match(await page.locator('#dialogTitle').textContent(),/桌面/);await page.locator('#closeDialog').click();
 console.log('PASS itms-services without hostname, iOS manifest, failed result and browser handoff guidance');
 for(const width of [1440,1024,780,480]){
  await page.setViewportSize({width,height:950});await prepare(fixtureUrl+'/artifact.apk');
  await page.locator('.acquire-options summary').click();
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'confirmation fits '+width);
  assert(await page.locator('label[for=platform]').isVisible(),'platform label visible '+width);
  await page.locator('#showHistory').click();assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'history fits '+width);
 }
 await page.setViewportSize({width:480,height:950});await page.screenshot({path:path.join(data,'history-narrow.png'),fullPage:true});
 // Only the native message bridge is simulated here; acquisition still uses the real worker.
 const native=await browser.newPage({viewport:{width:1440,height:1050}});native.on('pageerror',e=>errors.push(e.message));
 await native.addInitScript(()=>{
  window.fixtureListeners=[];window.chrome=window.chrome||{};window.chrome.webview={addEventListener:(type,fn)=>window.fixtureListeners.push(fn),postMessage:async m=>{
   const r=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(m)}).then(r=>r.json());
   for(const fn of window.fixtureListeners)fn({data:{...r,requestId:m.requestId}});
  }};
 });
 await native.goto(origin+'/?embed=1&desktop=1');await native.waitForFunction(()=>document.querySelector('#connection').textContent==='本地引擎已连接');
 const original=fixtureUrl+'/unknown?token=exact%2Bvalue&url=%252F';
 await native.locator('#url').fill(original);await native.locator('#linkNext').click();await native.locator('.acquire-options summary').click();await native.locator('#autoBrowser').uncheck();await native.locator('#acquire').click();
 await native.waitForFunction(()=>document.body.dataset.acquireStep==='result');await native.locator('[data-action=browser]').first().click();
 await native.waitForFunction(()=>requests.size===0);
 const handoff=calls.filter(c=>c.type==='browser.open').at(-1);
 assert(handoff,JSON.stringify(await native.evaluate(()=>({native:!!window.chrome?.webview,selected,current:current?.id,entries:[...taskEntries],dialog:$('dialogBody').textContent,toast:$('toast').textContent})))+' '+errors.join(';'));
 assert.equal(handoff.payload.url,original,'native handoff preserves original parameters');
 await native.evaluate(id=>{for(const fn of window.fixtureListeners)fn({data:{event:'browser.taskCreated',taskId:id}});},savedId);
 await native.waitForFunction(()=>document.body.dataset.acquireStep==='result'&&document.querySelector('[data-action=locate]'));
 assert.deepEqual(errors,[]);console.log('PASS responsive layouts, native bridge result handoff and original URL preservation; no page errors');
 console.log('SCREENSHOTS='+data);
}finally{
 await browser?.close();server.closeAllConnections();server.close();fixture.kill();worker.stdin.end();
 const timer=setTimeout(()=>worker.kill(),8000);timer.unref();await new Promise(r=>worker.exitCode!==null?r():worker.once('exit',r));clearTimeout(timer);
 for(const p of pending.values())clearTimeout(p.timer);
}})().catch(e=>{console.error(e);process.exitCode=1;});
