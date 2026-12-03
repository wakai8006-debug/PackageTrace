// Real worker/public CA endpoints, simulated phone boundary only. No changes to user devices.
const {chromium}=require('playwright');
const {spawn}=require('node:child_process'),{createInterface}=require('node:readline');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const root=path.resolve(__dirname,'..'),python=path.join(root,'.tools/network-runtime/Scripts/python.exe');
const data=path.join(root,'.test-data','network-flow-parity-'+Date.now());fs.mkdirSync(data,{recursive:true});
const configured=process.env.NETWORK_TEST_EXE;
const worker=spawn(configured||python,configured?[]:['-X','utf8','modules/network-forensics/engine/main.py'],{cwd:root,windowsHide:true,env:{...process.env,PYTHONPATH:path.join(root,'sdk/python_runtime'),PYTHONUTF8:'1'},stdio:['pipe','pipe','pipe']});
let diagnostic='';worker.stderr.on('data',v=>diagnostic+=v);const token=crypto.randomBytes(32).toString('hex');
const ready=new Promise((resolve,reject)=>{const timeout=setTimeout(()=>reject(Error('Worker timeout '+diagnostic)),30000);createInterface({input:worker.stdout}).once('line',line=>{clearTimeout(timeout);resolve(JSON.parse(line))});worker.once('error',reject)});worker.stdin.write(JSON.stringify({dataRoot:data,token})+'\n');
(async()=>{let browser,page;try{
 const {origin}=await ready;browser=await chromium.launch({headless:true});const context=await browser.newContext({viewport:{width:1360,height:930},extraHTTPHeaders:{'X-PackageTrace-Token':token}});page=await context.newPage();const errors=[],calls=[],downloads=[],sessions=[];
 // Exercise real new endpoints (including frozen-import inclusion); only phone
 // boundaries below are simulated. This profile contains fixture settings only.
 const xml='<?xml version="1.0"?><plist version="1.0"><dict><key>PayloadType</key><string>Configuration</string><key>PayloadIdentifier</key><string>fixture.cfnetwork</string><key>PayloadContent</key><array><dict><key>PayloadType</key><string>com.apple.defaults.managed</string></dict></array></dict></plist>';
 const upload=await (await context.request.post(origin+'/api/network/upload',{data:Buffer.from(xml)})).json();
 const cached=await context.request.post(origin+'/api/network/diagnostic-profile',{data:{upload:upload.upload}});assert(cached.ok(),await cached.text());assert.equal((await cached.json()).sha256,crypto.createHash('sha256').update(xml).digest('hex'));
 const rejected=await context.request.post(origin+'/api/network/prepare-capture',{data:{kind:'pcap',device:'FIXTURE-A',confirmation:'FIXTURE-B'}});assert.equal(rejected.status(),422);
 page.on('pageerror',e=>errors.push(e.message));await page.exposeFunction('flowDownload',m=>downloads.push(m));await page.addInitScript(()=>{window.chrome={webview:{postMessage:m=>window.flowDownload(m)}}});
 let found={ios:[{id:'PHONE-A',name:'iPhone A'}],android:[],frida:[{id:'local',name:'Local System'}],errors:[]},readyPhone=false;
 await page.route('**/api/network/devices',r=>r.fulfill({json:found}));
 await page.route('**/api/network/processes?*',r=>{calls.push(['processes',r.request().url()]);return r.fulfill({json:Array.from({length:6},(_,i)=>({pid:i+10,name:'App '+i}))})});
 await page.route('**/api/network/prepare-capture',async r=>{calls.push(['prepare',r.request().postDataJSON()]);await new Promise(ok=>setTimeout(ok,150));return r.fulfill({json:readyPhone?{ready:true,next:null,checks:[]}:{ready:false,next:'profile',checks:[{id:'profile',action:'profile',title:'安装诊断文件',message:'首次导入后自动复用',state:'blocked'}]}})});
 await page.route('**/api/network/targets?*',r=>{calls.push(['targets',r.request().url()]);return r.fulfill({json:[{id:'page1',title:'目标页面',url:'https://fixture.invalid/',socket:'fixture'}]})});
 await page.route('**/api/network/system-proxy',r=>{calls.push(['system-proxy',r.request().postDataJSON()]);return r.fulfill({json:{applied:true}})});
 await page.route('**/api/network/sessions**',async r=>{
  const url=new URL(r.request().url()),tail=url.pathname.split('/sessions')[1],body=r.request().method()==='POST'?r.request().postDataJSON():null;
  if(!tail){if(body){const s={id:String(sessions.length+1).padStart(32,'a'),name:body.name||'测试采集',kind:body.kind,config:body,state:'running',createdAt:new Date().toISOString()};sessions.push(s);calls.push(['start',body]);return r.fulfill({json:s})}return r.fulfill({json:sessions})}
  const [id,sub]=tail.slice(1).split('/');const item=sessions.find(s=>s.id===id);if(!sub)return r.fulfill({json:item});
  if(sub==='stop'){item.state='stopped';calls.push(['stop',id]);return r.fulfill({json:item})}
  if(sub==='pcap-filter'){item.config.processFilter=body.process;calls.push(['pcap-filter',body]);return r.fulfill({json:{processFilter:body.process}})}
  if(sub==='files')return r.fulfill({json:[]});if(sub==='records')return r.fulfill({json:{items:[],total:0,offset:0,limit:100}});
  if(sub==='inspector-network')return r.fulfill({json:{items:[],total:0}});return r.fulfill({json:{}});
 });
 await page.route('**/api/network/device-watch?*',r=>r.fulfill({json:{revision:0,channels:{}}}));
 await page.goto(origin);await page.locator('.mode').filter({hasText:'HTTPS暴力抓包'}).click();await page.waitForFunction(()=>document.querySelector('#device').value==='PHONE-A');
 assert(!(await page.locator('#setup').isVisible()));assert(!(await page.locator('.ios-setup-guide').isVisible()));assert(await page.locator('#flowSave').isDisabled());
 await page.locator('#flowApps').click();await page.locator('.flow-picker-row').nth(5).waitFor();
 for(let i=0;i<5;i++)await page.locator('.flow-picker-row input').nth(i).check();await page.locator('.flow-picker-row input').nth(5).click();assert(!(await page.locator('.flow-picker-row input').nth(5).isChecked()));await page.getByText('最多选择 5 个 App / 进程',{exact:true}).waitFor();
 await page.getByLabel('筛选 App / 进程').fill('App 0');assert(await page.locator('.flow-picker-row input').first().isChecked());await page.getByLabel('筛选 App / 进程').fill('');
 await page.getByRole('button',{name:'确认选择',exact:true}).click();assert.equal((await page.evaluate(()=>captureFlowConfig())).diagnosticPids.length,5);
 found.ios.push({id:'PHONE-B',name:'iPhone B'});await page.getByRole('button',{name:'刷新设备',exact:true}).click();await page.locator('#device').selectOption('PHONE-B');assert.deepEqual((await page.evaluate(()=>captureFlowConfig())).diagnosticPids,[]);
 await page.locator('#start').dblclick();await page.getByText('首次导入后自动复用',{exact:true}).waitFor();assert.equal(calls.filter(c=>c[0]==='prepare').length,1);assert.equal(sessions.length,0);
 await page.screenshot({path:path.join(data,'01-missing-profile.png'),fullPage:true});readyPhone=true;await page.getByRole('button',{name:'已完成，继续',exact:true}).click();await page.locator('#review .badge.running').waitFor();assert.equal(sessions[0].config.device,'PHONE-B');assert(await page.locator('#flowSave').isDisabled());
 await page.locator('#start').click();await page.locator('#review .badge.stopped').waitFor();await page.locator('#flowSave').click();await page.waitForFunction(()=>document.querySelector('#flowSave').disabled===false);assert.match(downloads[0].url,/export\/har$/);
 await page.locator('.mode-nav button').filter({hasText:'IOS数据流抓包'}).click();await page.locator('#device').selectOption('PHONE-A');await page.locator('#flowApps').click();await page.locator('.flow-picker-row').nth(2).click();await page.getByRole('button',{name:'确认选择',exact:true}).click();await page.locator('#start').click();await page.locator('#review .badge.running').waitFor();assert.equal(sessions[1].config.processFilter,'12');
 await page.locator('#flowApps').click();await page.getByRole('button',{name:'全部 App / 进程',exact:true}).click();await page.getByRole('button',{name:'确认选择',exact:true}).click();assert.deepEqual(calls.find(c=>c[0]==='pcap-filter')[1],{process:''});
 await page.locator('#start').click();await page.locator('#review .badge.stopped').waitFor();await page.locator('#flowSave').click();assert.match(downloads[1].url,/export\/pcapng$/);
 await page.locator('.mode-nav button').filter({hasText:'数据流暴力抓包'}).click();await page.waitForFunction(()=>document.querySelector('#device').value==='local');const before=sessions.length;
 await page.locator('#start').click();await page.locator('.flow-picker-row').first().waitFor();assert.equal(sessions.length,before);await page.locator('.flow-picker-row').first().click();await page.getByRole('button',{name:'确认选择',exact:true}).click();await page.locator('#start').click();await page.locator('#review .badge.running').waitFor();assert.equal(sessions[2].config.pid,10);
 await page.screenshot({path:path.join(data,'02-tls-toolbar.png'),fullPage:true});await page.locator('#start').click();await page.locator('#review .badge.stopped').waitFor();await page.locator('#flowSave').click();assert.match(downloads[2].url,/export\/json$/);
 found.android=[{id:'ANDROID-A',name:'Android A',state:'device'}];await page.locator('.mode-nav button').filter({hasText:'Webkit抓包'}).click();await page.waitForFunction(()=>!!document.querySelector('#device option[value="ANDROID-A"]'));await page.locator('#device').selectOption('ANDROID-A');await page.locator('#flowPages').getByText('目标页面',{exact:true}).waitFor();
 const prepCount=calls.filter(c=>c[0]==='prepare').length;await page.locator('#flowPages').getByRole('button',{name:'打开检查器',exact:true}).click();await page.locator('#review .badge.running').waitFor();assert.equal(sessions[3].config.platform,'android');assert.equal(sessions[3].config.target.id,'page1');assert.equal(calls.filter(c=>c[0]==='prepare').length,prepCount);
 await page.locator('#start').click();await page.locator('#review .badge.stopped').waitFor();
 await page.locator('.mode-nav button').filter({hasText:'HTTPS代理抓包'}).click();assert(await page.locator('#flowFilter').isVisible());assert.equal(await page.locator('.mode-nav .selected').getAttribute('data-kind'),'proxy');assert(await page.locator('#flowScripts').isVisible());await page.screenshot({path:path.join(data,'03-proxy-toolbar.png'),fullPage:true});
 await page.locator('#flowLocal').check();await page.locator('#start').click();await page.locator('#review .badge.running').waitFor();await page.waitForFunction(()=>!localProxyBusy);assert.equal(calls.filter(c=>c[0]==='system-proxy'&&c[1].action==='apply').length,1);assert.equal(calls.find(c=>c[0]==='system-proxy')[1].session,sessions[4].id);
 await page.locator('#flowLocal').uncheck();await page.waitForFunction(()=>!localProxyBusy);assert.equal(calls.filter(c=>c[0]==='system-proxy'&&c[1].action==='restore').length,1);await page.locator('#start').click();await page.locator('#review .badge.stopped').waitFor();
 await page.setViewportSize({width:720,height:950});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await page.screenshot({path:path.join(data,'04-narrow-toolbar.png'),fullPage:true});assert.deepEqual(errors,[]);
 console.log('PASS five source-matched flows: automatic discovery, App picker/search/5-process limit, cross-device isolation, prepare-before-start, duplicate-click guard, live PCAP switch, stop-before-save, format mapping, WebKit target opening, responsive layout. Phone boundary simulated.');console.log('ARTIFACTS='+data);
}catch(e){if(page){fs.writeFileSync(path.join(data,'failure.html'),await page.content());await page.screenshot({path:path.join(data,'failure.png'),fullPage:true})}console.error(e);process.exitCode=1}finally{if(browser)await browser.close();worker.stdin.end();await new Promise(resolve=>{if(worker.exitCode!==null)return resolve();const timer=setTimeout(()=>{worker.kill();resolve()},18000);worker.once('exit',()=>{clearTimeout(timer);resolve()})})}})();
