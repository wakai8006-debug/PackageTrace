// UI routing fixtures only; real capture/recording paths are exercised by chat/window UI tests.
const {chromium}=require('playwright'),http=require('node:http'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),ui=path.join(root,'modules/mobile-forensics/ui'),output=path.join(root,'.test-data','journey-ui-'+Date.now());fs.mkdirSync(output,{recursive:true});
let rows=[],identityRequests=[],mutations=[];
const cap={preview:true,chat:true,screenshot:true,record:true,control:true,autoScroll:true,apps:true,displayPower:true};
const device=(serial,state='device')=>({serial,state,model:'Synthetic '+serial,sourceType:'scrcpy',platform:'android-adb',capabilities:cap});
const server=http.createServer((req,res)=>{
 const url=new URL(req.url,'http://fixture');
 if(url.pathname.startsWith('/api/mobile/')){
  if(req.method!=='GET')mutations.push(url.pathname);
  let result={};
  if(url.pathname.endsWith('/status'))result={settings:{},adbPath:'synthetic',dataRoot:'synthetic'};
  if(url.pathname.endsWith('/jobs')||url.pathname.endsWith('/chats'))result=[];
  if(url.pathname.endsWith('/devices'))result=rows;
  if(url.pathname.endsWith('/mirror'))result={session:null};
  if(url.pathname.endsWith('/device-identity')){const serial=url.searchParams.get('serial');identityRequests.push(serial);result={model:'Synthetic '+serial,manufacturer:'Fixture',systemLabel:'Android 12',identitySource:'adb'};}
  res.setHeader('Content-Type','application/json');res.end(JSON.stringify(result));return;
 }
 const file=path.join(ui,url.pathname==='/'?'index.html':path.basename(url.pathname));
 if(!fs.existsSync(file)){res.statusCode=404;res.end();return;}
 res.setHeader('Content-Type',file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html');res.end(fs.readFileSync(file));
});
(async()=>{let browser;
try{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));browser=await chromium.launch({headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto('http://127.0.0.1:'+server.address().port);
 assert(await page.locator('#journeyDevice').isVisible());assert(!(await page.locator('#chat').isVisible()));
 assert(await page.locator('#journeyUseDevice').isDisabled());assert(!(await page.locator('#settings').isVisible()));
 assert(!(await page.locator('#sourceSetup').isVisible()));
 await page.locator('[data-journey-step=review]').click();assert(await page.locator('#chatReview').isVisible());
 await page.locator('[data-journey-step=device]').click();
 rows=[device('A','unauthorized')];await page.locator('#refreshDevices').click();
 await page.waitForFunction(()=>document.querySelector('#journeyDeviceTitle').textContent.includes('等待手机授权'));assert.match(await page.locator('#journeyDeviceTitle').innerText(),/等待手机授权/);assert(await page.locator('#journeyUseDevice').isDisabled());assert.deepEqual(identityRequests,[]);
 rows=[device('A')];await page.locator('#refreshDevices').click();await page.waitForFunction(()=>document.querySelector('#journeyIdentity').textContent.includes('Fixture'));
 assert.equal(await page.locator('#device').inputValue(),'A');assert.deepEqual(identityRequests,['A']);
 await page.locator('#journeyUseDevice').click();assert(await page.locator('#mirrorPanel').isVisible());assert(!(await page.locator('#sourceWda').isVisible()));
 assert(await page.locator('#journeyContinue').isDisabled());assert(await page.locator('[data-journey-step=work]').isDisabled());
 await page.locator('#settingsToggle').click();assert(await page.locator('#settings').isVisible());
 await page.locator('#journeyBackDevice').click();
 rows=[device('B'),device('C')];await page.locator('#refreshDevices').click();await page.waitForFunction(()=>document.querySelector('#device option[value=B]'));assert.equal(await page.locator('#device').inputValue(),'');
 assert(await page.locator('#journeyUseDevice').isDisabled());await page.locator('#device').selectOption('C');
 await page.waitForFunction(()=>document.querySelector('#journeyIdentity').textContent.includes('Synthetic C'));
 assert(!(await page.locator('#settings').isVisible()));
 await page.locator('#sourceToggle').click();await page.locator('[data-device-path=ios]').click();
 assert(await page.locator('#sourceSetup').isVisible());assert.equal(await page.locator('#sourcePlatform').inputValue(),'ios');
 assert(!(await page.locator('#sourceWda').isVisible()));assert(!(await page.locator('#sourceHdc').isVisible()));assert(!(await page.locator('#settingsToggle').isVisible()));
 assert(await page.locator('#sourceFlowNext').isDisabled());assert(!(await page.locator('#chat').isVisible()));
 rows=[device('B')];await page.locator('#refreshDevices').click();await page.waitForFunction(()=>document.querySelector('#device').options.length===2);assert.equal(await page.locator('#device').inputValue(),'');assert(await page.locator('#sourceSetup').isVisible());
 await page.locator('[data-journey-step=device]').click();await page.locator('[data-device-path=harmony-next]').click();
 assert.equal(await page.locator('#sourceAutomation').inputValue(),'harmony-hdc');assert.match(await page.locator('#sourceSetup h2').first().innerText(),/纯鸿蒙/);
 // Returning to an ADB device removes every external-platform setup panel.
 await page.locator('[data-journey-step=device]').click();await page.locator('#device').selectOption('B');await page.locator('#journeyUseDevice').click();
 assert(!(await page.locator('#sourceSetup').isVisible()));assert(await page.locator('#mirrorPanel').isVisible());
 for(const width of [375,480,1024]){await page.setViewportSize({width,height:1000});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'overflow '+width);}
 await page.locator('#journeyBackDevice').click();await page.setViewportSize({width:1440,height:1000});await page.screenshot({path:path.join(output,'device-detected.png'),fullPage:true});
 assert.deepEqual(mutations,[],'Navigation/identity reads must not record, control or install');assert.deepEqual(errors,[]);
 console.log('PASS empty/unauthorized/multiple devices, automatic identity, platform-specific guidance, preview gate, advanced settings, offline history and responsive layout');console.log(output);
}finally{await browser?.close();await new Promise(r=>server.close(r));}
})().catch(e=>{console.error(e);process.exitCode=1;server.close();});
