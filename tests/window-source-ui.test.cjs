// Explicit window selection through real UI/API/WGC; owned synthetic window only.
const {chromium}=require('playwright');
const {spawn}=require('node:child_process');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),suffix=String(Date.now()),python=path.join(root,'.tools/runtime/Scripts/python.exe');
const data=path.join(root,'.test-data','window-ui-'+suffix);fs.mkdirSync(data,{recursive:true});
const packaged=process.env.WINDOW_SOURCE_PACKAGED;
if(packaged)fs.writeFileSync(path.join(data,'settings.json'),JSON.stringify({adbPath:path.join(root,'.test-data/fake-adb-native/out/adb.exe')}));
const fixture=spawn(python,['tests/fixtures/mirror_window.py',suffix],{cwd:root,windowsHide:true,stdio:'pipe'});
const worker=spawn(packaged||python,packaged?[]:['-X','utf8','tests/fixtures/window_host.py'],{cwd:root,windowsHide:true,stdio:'pipe'});
const token='window-test-'+'x'.repeat(48);let stderr='';worker.stderr.on('data',b=>stderr+=b);
worker.stdin.write(JSON.stringify({token,dataRoot:data})+'\n');
const ready=new Promise((resolve,reject)=>{let output='';const timer=setTimeout(()=>reject(Error(stderr||'worker startup timeout')),20000);worker.stdout.on('data',b=>{output+=b;if(output.includes('\n')){clearTimeout(timer);resolve(JSON.parse(output.split('\n')[0]));}});worker.once('exit',()=>{clearTimeout(timer);reject(Error(stderr));});});
(async()=>{let browser;
 try{
  const {origin}=await ready;browser=await chromium.launch({headless:true});
  const context=await browser.newContext({viewport:{width:1440,height:1080},extraHTTPHeaders:{'X-PackageTrace-Token':token}});
  const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));await page.goto(origin+'/index.html');
  await page.locator('#sourceToggle').click();await page.locator('[data-device-path=ios]').click();await page.locator('#sourceRefresh').click();
  const value=await page.locator('#sourceWindow option').filter({hasText:'PackageTrace synthetic window '+suffix}).getAttribute('value');assert(value);
  await page.locator('#sourceWindow').selectOption(value);await page.locator('#sourcePreview').click();await page.locator('#sourceCropPanel').waitFor({state:'visible',timeout:12000}).catch(async e=>{throw Error(e.message+' | '+await page.locator('#notice').innerText()+' | '+await page.locator('#sourceMessage').innerText()+' | '+stderr)});
  await page.locator('#sourceModel').fill('Synthetic iPhone');await page.locator('#sourceSoftware').fill('Owned test fixture');
  for(const [id,v] of [['X',20],['Y',60],['W',280],['H',540]])await page.locator('#source'+id).fill(String(v));
  await page.locator('#sourceConfirm').check();await page.locator('#sourceFlowNext').click();await page.locator('#sourceAutomation').selectOption('none');await page.screenshot({path:path.join(data,'source-wizard.png'),fullPage:true});
  for(const width of [480,1024]){await page.setViewportSize({width,height:1000});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'wizard width '+width);}
  await page.setViewportSize({width:1440,height:1080});await page.locator('#sourceConnect').click();await page.locator('#sourceSetup').waitFor({state:'hidden'});
  const serial=await page.locator('#device').inputValue();assert.match(serial,/^window:/);
  assert(await page.locator('[data-tab="apps"]').isDisabled());await page.locator('#mirrorStart').click();await page.waitForFunction(()=>document.querySelector('#mirrorCanvas').width===280);
  assert(await page.locator('#mirrorControl').isDisabled());assert(await page.locator('#mirrorScreenOff').isDisabled());
  await page.waitForFunction(()=>!document.querySelector('#journeyContinue').disabled);await page.locator('#journeyContinue').click();await page.locator('.chat-setup summary').click();
  await page.locator('#chatTitle').fill('Synthetic iPhone evidence');await page.locator('#chatStart').click();await page.waitForFunction(()=>!document.querySelector('#chatPage').disabled);
  assert(await page.locator('#chatAuto').isDisabled());assert(!(await page.locator('.chat-auto').isVisible()));assert(!(await page.locator('[data-tab="apps"]').isVisible()));assert(!(await page.locator('#mirrorScreenOff').isVisible()));await page.locator('#chatMark').click();
  await page.waitForTimeout(500);await page.locator('#chatEnd').click();await page.waitForFunction(()=>document.querySelector('#chatBanner').classList.contains('hidden'));
  const rows=await (await context.request.get(origin+'/api/mobile/chats')).json();assert.equal(rows.length,1);
  const chat=await (await context.request.get(origin+'/api/mobile/chats/'+rows[0].id)).json();assert.equal(chat.device.platform,'ios');assert.equal(chat.state,'ended');assert(chat.pages.length>=2);
  assert(chat.pages.every(p=>p.width===280&&p.height===540&&p.video));assert(chat.segments.every(s=>s.source==='windows-mirror'&&!s.losslessRemux));
  const apps=await context.request.get(origin+'/api/mobile/apps?serial='+encodeURIComponent(serial));assert.equal(apps.status(),422);
  const mirror=(await (await context.request.get(origin+'/api/mobile/mirror')).json()).session;
  const mode=await context.request.post(origin+'/api/mobile/mirror/'+mirror.id+'/mode',{data:{readOnly:false}});assert.equal(mode.status(),422);
  await page.locator('[data-journey-step=work]').click();await page.locator('#mirrorStop').click();await page.waitForTimeout(600);
  const get=async name=>(await context.request.get(origin+'/api/mobile/'+name)).json();
  const post=async(name,data)=>{const r=await context.request.post(origin+'/api/mobile/'+name,{data});assert(r.ok(),await r.text());return r.json()};
  const windows=await get('sources/windows'),entry=windows.find(w=>w.title==='PackageTrace synthetic window '+suffix);
  const fresh=await post('sources/preview',{token:entry.token});
  const harmony=await post('sources/window',{receipt:fresh.receipt,platform:'harmony-next',model:'Synthetic Harmony NEXT',mirrorSoftware:'Owned fixture',crop:{x:20,y:60,width:280,height:540},confirmedFullScreen:true});
  const next=await post('chats',{serial:harmony.serial,title:'Synthetic NEXT disconnect'});
  let observed;
  for(let i=0;i<100;i++){observed=await get('chats/'+next.id);if(observed.state==='recording'&&observed.pages.length)break;await page.waitForTimeout(100)}
  assert.equal(observed.state,'recording');fixture.kill();
  for(let i=0;i<100;i++){observed=await get('chats/'+next.id);if(observed.state==='waiting'&&observed.segments.length&&observed.events.some(e=>e.type==='gap'))break;await page.waitForTimeout(100)}
  assert.equal(observed.state,'waiting');assert(observed.segments.length);assert(observed.events.some(e=>e.type==='gap'));
  await post('chats/'+next.id+'/command',{action:'stop'});
  for(let i=0;i<100;i++){observed=await get('chats/'+next.id);if(observed.state==='ended')break;await page.waitForTimeout(100)}
  assert.equal(observed.state,'ended');assert.equal(observed.device.platform,'harmony-next');
  console.log('PASS NEXT-labelled source disconnect preserves video and records gaps without switching windows');
  assert.deepEqual(errors,[]);console.log('PASS real Windows WGC wizard, crop ratio, iPhone-labelled chat evidence, PTS links, unsupported controls gated, responsive layout');console.log(data);
 }finally{await browser?.close();worker.stdin.end();fixture.kill();if(worker.exitCode===null)await Promise.race([new Promise(r=>worker.once('exit',r)),new Promise(r=>{const t=setTimeout(()=>{worker.kill();r()},15000);t.unref();})]);}
})().catch(e=>{console.error(e);console.error('WORKER EXIT',worker.exitCode,'STDERR',stderr.slice(-6000));process.exitCode=1;worker.stdin.end();fixture.kill();});
