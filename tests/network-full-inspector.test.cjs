const {chromium}=require('playwright');
const {spawn,execFileSync}=require('node:child_process');
const {createInterface}=require('node:readline');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const root=path.resolve(__dirname,'..'),py=process.env.NETWORK_TEST_PYTHON||path.join(root,'.tools/network-runtime/Scripts/python.exe');
const data=path.join(root,'.test-data','network-full-inspector-'+Date.now());fs.mkdirSync(data,{recursive:true});
const seed="import sys;sys.path.insert(0,'modules/network-forensics/engine');from storage import Store;s=Store(sys.argv[1]);x=s.create('inspector',{'name':'完整检查器测试','platform':'ios','inspectorMode':'full','device':'TEST-PHONE','target':{'title':'Fixture'}});s.save(x['id'],state='stopped',connection={'systemVersion':'18.4'});print(x['id'])";
const key=execFileSync(py,['-X','utf8','-c',seed,data],{cwd:root,encoding:'utf8',windowsHide:true}).trim();
const token=crypto.randomBytes(32).toString('hex'),configured=process.env.NETWORK_TEST_EXE;
const worker=spawn(configured||py,configured?[]:['-X','utf8','modules/network-forensics/engine/main.py'],{cwd:root,env:{...process.env,PYTHONPATH:path.join(root,'sdk/python_runtime'),PYTHONUTF8:'1'},windowsHide:true,stdio:['pipe','pipe','pipe']});
let diagnostic='';const errors=[];worker.stderr.on('data',v=>diagnostic+=v);
const ready=new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error('timeout '+diagnostic)),30000);createInterface({input:worker.stdout}).once('line',line=>{clearTimeout(timer);resolve(JSON.parse(line))})});
worker.stdin.write(JSON.stringify({dataRoot:data,token})+'\n');
(async()=>{let browser;try{
 const {origin}=await ready;assert.equal((await fetch(origin+'/webkit/index.html?session='+key)).status,403);
 browser=await chromium.launch({headless:true});const context=await browser.newContext({extraHTTPHeaders:{'X-PackageTrace-Token':token},viewport:{width:1480,height:1050}}),page=await context.newPage();
 const messages=[],methods=[],downloads=[];let stopped=false,channelCount=0;
 page.on('response',async r=>{if(r.status()>=400)console.log('HTTP',r.url(),r.status(),await r.text().catch(()=>''))});
 page.on('pageerror',e=>errors.push(e.stack));page.on('console',m=>{if(m.type()==='error')errors.push(m.text())});
 await page.exposeFunction('captureDownload',async m=>{assert.equal(m.type,'module.download');assert(m.url.startsWith(origin+'/api/network/'));const r=await context.request.get(m.url);assert(r.ok());downloads.push(await r.text())});
 await page.addInitScript(()=>{window.chrome=window.chrome||{};window.chrome.webview={postMessage:m=>window.captureDownload(m)}});
 await page.route('**/api/network/targets?*',r=>r.fulfill({json:[]}));
 await page.route('**/api/network/devices',r=>r.fulfill({json:{ios:[{id:'TEST-PHONE',name:'Fixture iPhone'}],android:[],frida:[],errors:[]}}));
 await page.route('**/api/network/sessions/'+key,async route=>{const value=await (await route.fetch()).json();value.state='running';return route.fulfill({json:value})});
 // Only the phone boundary is simulated; static resources, CSP, exports, host UI are real.
 await page.route('**/inspector-wire',async route=>{
  const value=route.request().postDataJSON();
  if(value.action==='attach'){channelCount++;messages.push({method:'Target.targetCreated',params:{targetInfo:{targetId:'page1',type:'page',isProvisional:false,isPaused:false}}});return route.fulfill({json:{channel:'a'.repeat(32)}})}
  let command=value.message,outer=command.method==='Target.sendMessageToTarget'?command:null;if(outer)command=JSON.parse(outer.params.message);methods.push(command.method);
  const values={
   'Page.getResourceTree':{frameTree:{frame:{id:'frame',url:'https://fixture.invalid/',mimeType:'text/html',securityOrigin:'https://fixture.invalid'},resources:[]}},
   'DOM.getDocument':{root:{nodeId:1,nodeType:9,nodeName:'#document',localName:'',nodeValue:'',children:[]}},
   'CSS.getAllStyleSheets':{headers:[]},'Console.getLoggingChannels':{channels:[]},'CSS.getSupportedCSSProperties':{cssProperties:[{name:'display'}]},'CSS.getSupportedSystemFontFamilyNames':{fontFamilyNames:[]},'IndexedDB.requestDatabaseNames':{databaseNames:[]},
   'Runtime.evaluate':{result:{type:'string',value:'fixture-result'},wasThrown:false},
   'Heap.snapshot':{timestamp:1,snapshotData:JSON.stringify({version:3,type:'Inspector',nodes:[0,0,0,0,1,64,1,2],nodeClassNames:['Root','Object'],edges:[0,1,0,0],edgeTypes:['Internal'],edgeNames:[],roots:[],labels:[]})}
  };
  const response={id:command.id,result:values[command.method]||{}};
  const push=m=>messages.push(outer?{method:'Target.dispatchMessageFromTarget',params:{targetId:'page1',message:JSON.stringify(m)}}:m);
  push(response);if(outer)messages.push({id:outer.id,result:{}});
  if(command.method==='Timeline.start')push({method:'Timeline.recordingStarted',params:{startTime:1}});
  if(command.method==='Timeline.stop')push({method:'Timeline.recordingStopped',params:{endTime:2}});
  return route.fulfill({json:{sent:true}});
 });
 await page.route('**/inspector-feed?*',r=>r.fulfill({json:{messages:messages.splice(0),cursor:0,state:stopped?'failed':'running',error:stopped?'USB 已断开':''}}));
 await page.route('**/api/network/device-watch?*',r=>r.fulfill({json:{revision:0,channels:{}}}));
 await page.goto(origin);await page.waitForFunction(()=>typeof status!=='undefined'&&status?.providers);
 await page.locator('#historyTab').click();await page.locator('#sessions .session').filter({hasText:'完整检查器测试'}).click();
 const frameElement=page.locator('iframe[title="完整 WebKit 检查器"]');await frameElement.waitFor();const frame=await (await frameElement.elementHandle()).contentFrame();
 await frame.waitForFunction(()=>window.WI?.pageTarget&&document.querySelector('#tab-bar')?.textContent.includes('Timelines'));
 await frame.waitForTimeout(1800);assert.equal(channelCount,1);assert(!errors.length,errors.join('\n'));
 assert(await frame.locator('#tab-bar').isVisible());await frame.getByRole('tab',{name:'Console',exact:true}).click();
 const evaluation=await frame.evaluate(()=>WI.pageTarget.RuntimeAgent.evaluate.invoke({expression:'document.title',returnByValue:true}));assert.equal(evaluation.result.value,'fixture-result');
 await frame.getByRole('tab',{name:'Timelines',exact:true}).click();
 await frame.evaluate(()=>WI.pageTarget.TimelineAgent.start());await frame.evaluate(()=>WI.pageTarget.TimelineAgent.stop());
 const heap=await frame.evaluate(()=>WI.pageTarget.HeapAgent.snapshot());assert.equal(JSON.parse(heap.snapshotData).nodes[5],64);
 await frame.evaluate(()=>InspectorFrontendHost.save([{url:'web-inspector:///fixture.har',content:'{"log":{"entries":[]}}',base64Encoded:false}]));
 await page.waitForFunction(()=>document.querySelector('.full-inspector')?.textContent.includes('已保存到任务目录'));
 for(let i=0;i<60&&!downloads.length;i++)await page.waitForTimeout(50);assert.equal(downloads[0],'{"log":{"entries":[]}}');
 await page.getByRole('button',{name:'展开检查器',exact:true}).click();await page.screenshot({path:path.join(data,'full-inspector.png')});assert(await page.locator('.inspector-expanded').isVisible());
 stopped=true;await page.getByText('USB 已断开',{exact:true}).waitFor();assert(!errors.length,errors.join('\n'));
 await page.getByRole('button',{name:'退出展开',exact:true}).click();
 // Native result actions fill the exact selected app/path rather than mixing targets.
 await page.locator('#deviceTab').click();await page.locator('#refreshToolDevices').click();
 await page.route('**/device-operation',r=>{const p=r.request().postDataJSON();return r.fulfill({json:{id:'f'.repeat(32),operation:p.operation,state:'completed',result:[{bundle:'org.fixture.app',name:'Fixture App',access:'candidate'}]}})});
 await page.locator('#toolDevice').selectOption('TEST-PHONE');await page.locator('#deviceAction').selectOption('sandbox-apps');await page.locator('#runDeviceAction').click();await page.locator('.device-results').getByRole('button',{name:'Documents',exact:true}).click();assert.equal(await page.locator('#deviceAction').inputValue(),'app-files');assert.equal(await page.getByLabel('应用 Bundle ID',{exact:true}).inputValue(),'org.fixture.app');assert.equal(await page.locator('#deviceTarget').inputValue(),'/Documents');
 const security=await context.request.get(origin+'/webkit/index.html',{headers:{Origin:'https://not-authorized.invalid'}});assert.equal(security.status(),403);
 fs.writeFileSync(path.join(data,'protocol-methods.json'),JSON.stringify(methods,null,2));assert(methods.includes('Timeline.start')&&methods.includes('Heap.snapshot'));
 console.log('PASS full WebKit assets + native frame, versioned protocol, target envelopes, console/timeline/heap commands, archived export/download, disconnect, app selectors, auth boundary (phone simulated)');console.log('ARTIFACTS='+data);
 }catch(e){console.error(e);if(errors.length)console.error(errors.join('\n'));process.exitCode=1}finally{if(browser)await browser.close();worker.stdin.end();await new Promise(resolve=>{if(worker.exitCode!==null)return resolve();const timer=setTimeout(()=>{worker.kill();resolve()},18000);worker.once('exit',()=>{clearTimeout(timer);resolve()})})}})();
