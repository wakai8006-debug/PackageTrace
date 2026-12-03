// Actual local API + WGC + recording + native-control HTTP requests to our fixture.
const {chromium}=require('playwright'),{spawn}=require('node:child_process');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),suffix=String(Date.now()),python=path.join(root,'.tools/runtime/Scripts/python.exe');
const data=path.join(root,'.test-data','automation-ui-'+suffix);fs.mkdirSync(data,{recursive:true});
const fixture=spawn(python,['tests/fixtures/scroll_window.py',suffix,data],{cwd:root,windowsHide:true,stdio:'pipe'});
const executable=process.env.AUTOMATION_WORKER;
if(executable){
 const fakeAdb=path.join(root,'.test-data/fake-adb-native/out/adb.exe');
 assert(fs.existsSync(fakeAdb),'Build the owned fake-ADB fixture before packaged UI tests');
 fs.writeFileSync(path.join(data,'settings.json'),JSON.stringify({adbPath:fakeAdb}));
}
const worker=spawn(executable||python,executable?[]:['-X','utf8','tests/fixtures/window_host.py'],{cwd:root,windowsHide:true,stdio:'pipe'});
const token='scroll-test-'+'x'.repeat(48);let stderr='';worker.stderr.on('data',b=>stderr+=b);fixture.stderr.on('data',b=>stderr+=b);
worker.stdin.write(JSON.stringify({token,dataRoot:data})+'\n');
const ready=new Promise((resolve,reject)=>{let text='';const timer=setTimeout(()=>reject(Error(stderr||'startup timeout')),20000);worker.stdout.on('data',b=>{text+=b;if(text.includes('\n')){clearTimeout(timer);resolve(JSON.parse(text.split('\n')[0]));}});worker.once('exit',()=>{clearTimeout(timer);reject(Error(stderr));});});
(async()=>{let browser;
try{
 const {origin}=await ready;browser=await chromium.launch({headless:true});
 const context=await browser.newContext({viewport:{width:1440,height:1080},extraHTTPHeaders:{'X-PackageTrace-Token':token}});
 const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
 const get=async name=>(await context.request.get(origin+'/api/mobile/'+name)).json();
 const post=async(name,data)=>{const r=await context.request.post(origin+'/api/mobile/'+name,{data});assert(r.ok(),await r.text());return r.json()};
 async function until(check){for(let n=0;n<450;n++){const result=await check();if(result)return result;await page.waitForTimeout(100)}throw Error('Timed out: '+stderr)}
 await until(()=>fs.existsSync(path.join(data,'fixture.json')));
 const wda=JSON.parse(fs.readFileSync(path.join(data,'fixture.json'),'utf8')).wdaUrl;
 await page.goto(origin+'/index.html');await page.locator('#sourceToggle').click();await page.locator('[data-device-path=ios]').click();await page.locator('#sourceRefresh').click();
 const option=page.locator('#sourceWindow option').filter({hasText:'PackageTrace synthetic scroll '+suffix});
 await page.locator('#sourceWindow').selectOption(await option.getAttribute('value'));await page.locator('#sourcePreview').click();
 await page.locator('#sourceCropPanel').waitFor({state:'visible'});
 await page.locator('#sourceModel').fill('Synthetic iPhone');await page.locator('#sourceSoftware').fill('Owned generated window');
 await page.locator('#sourceConfirm').check();await page.locator('#sourceFlowNext').click();
 await page.locator('#sourceWdaUrl').fill(wda);await page.locator('#sourceControlConfirm').check();
 for(const width of [480,1024]){await page.setViewportSize({width,height:1000});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));}
 await page.setViewportSize({width:1440,height:1080});await page.locator('#sourceConnect').click();
 await page.locator('#sourceSetup').waitFor({state:'hidden'}).catch(async e=>{throw Error(e.message+' '+await page.locator('#notice').innerText())});
 await page.locator('#mirrorStart').click();await page.waitForFunction(()=>!document.querySelector('#journeyContinue').disabled);await page.locator('#journeyContinue').click();
 await page.locator('.chat-setup summary').click();await page.locator('#chatTitle').fill('Synthetic long conversation');await page.locator('#chatStart').click();
 await page.waitForFunction(()=>!document.querySelector('#chatPage').disabled);
 if(!(await page.locator('.chat-auto').evaluate(e=>e.open)))await page.locator('.chat-auto > summary').click();
 await page.waitForFunction(()=>document.querySelector('#chatAuto').disabled);
 await page.locator('#chatTestScroll').click();
 await page.waitForFunction(()=>!document.querySelector('#chatAuto').disabled,{},{timeout:18000});
 let active=(await get('chats'))[0],key=active.id;
 let row=await get('chats/'+key);assert(row.scrollCheck);assert.equal(row.pages.length,3);assert.equal(row.state,'recording');
 assert.equal(row.device.provenance.automation.kind,'ios-wda');
 await page.locator('#chatMode').selectOption('fixed');await page.locator('.chat-advanced summary').click();await page.locator('#chatLimit').fill('3');await page.locator('#chatAuto').click();
 row=await until(async()=>{const r=await get('chats/'+key);return !r.auto&&!r.turnBusy&&r.autoCount===3&&r});
 assert.equal(row.pages.length,7);assert(row.pages.every(p=>p.width===320&&p.height===640));
 assert.equal(row.state,'recording');
 // A failed control request pauses gestures without stopping the recorder or retrying.
 await context.request.post(wda+'/fixture',{data:{fail:true}});
 await page.locator('#chatAuto').click();row=await until(async()=>{const r=await get('chats/'+key);return r.events.some(e=>e.type==='control-error')&&!r.turnBusy&&r});
 assert.equal(row.state,'recording');assert.equal(row.scrollCheck,null);assert(!row.auto);
 const metrics=(await (await context.request.get(wda+'/fixture')).json()).value;assert.equal(metrics.gestures,5);
 await page.waitForFunction(()=>document.querySelector('#chatAuto').disabled);
 // An unknown-length conversation: real translated content, then stationary boundary.
 await context.request.post(wda+'/fixture',{data:{fail:false,continuous:true,page:5}});
 await page.waitForTimeout(300);
 await page.locator('#chatTestScroll').click();
 await page.waitForFunction(()=>!document.querySelector('#chatAuto').disabled,{},{timeout:18000});
 await page.locator('#chatMode').selectOption('boundary');await page.locator('#chatLimit').fill('20');
 await page.locator('#chatAuto').click();
 row=await until(async()=>{const r=await get('chats/'+key);return !r.auto&&!r.turnBusy&&r});
 assert.equal(row.scrollStatus.status,'suspected-boundary',JSON.stringify(row.scrollStatus));
 assert.equal(row.scrollStatus.stationaryChecks,3);assert.equal(row.autoCount,4);assert.equal(row.state,'recording');
 await page.waitForFunction(()=>document.querySelector('#chatBoundary').dataset.state==='suspected-boundary');
 assert.match(await page.locator('#chatBoundaryText').innerText(),/顶部/);
 assert.match(await page.locator('#chatProgress').innerText(),/已保存.*录像中/);
 assert(!(await page.locator('#chatProgress').innerText()).includes('疑似到达'),'do not repeat the boundary explanation below its card');
 for(const width of [480,1024]){await page.setViewportSize({width,height:1080});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));}
 await page.setViewportSize({width:1440,height:1080});
 await page.screenshot({path:path.join(data,'automatic-chat.png'),fullPage:false});
 await post('chats/'+key+'/command',{action:'stop'});row=await until(async()=>{const r=await get('chats/'+key);return r.state==='ended'&&r});
 assert(row.segments.length);assert(row.pages.every(p=>p.video));
 assert.deepEqual(errors,[]);console.log('PASS trial gate, fixed count, failed gesture without retry, unknown-length boundary after three checks, recording retained, frame/video links, responsive UI');console.log(data);
}finally{await browser?.close();worker.stdin.end();fixture.kill();if(worker.exitCode===null)await Promise.race([new Promise(r=>worker.once('exit',r)),new Promise(r=>{const t=setTimeout(()=>{worker.kill();r()},15000);t.unref();})]);}
})().catch(e=>{console.error(e);process.exitCode=1;worker.stdin.end();fixture.kill();});
