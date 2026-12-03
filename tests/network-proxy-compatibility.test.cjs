// Real Go core, real module API and owned HTTP server; no external target/phone.
const {chromium}=require('playwright');
const {spawn}=require('node:child_process'),{createInterface}=require('node:readline');
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),crypto=require('node:crypto'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),data=path.join(root,'.test-data','network-proxy-compatibility-'+Date.now());fs.mkdirSync(data,{recursive:true});
const python=path.join(root,'.tools/network-runtime/Scripts/python.exe'),exe=process.env.NETWORK_TEST_EXE;
const worker=spawn(exe||python,exe?[]:['-X','utf8','modules/network-forensics/engine/main.py'],{cwd:root,windowsHide:true,env:{...process.env,PYTHONPATH:path.join(root,'sdk/python_runtime')},stdio:['pipe','pipe','pipe']});
let diagnostic='';worker.stderr.on('data',v=>diagnostic+=v);const token=crypto.randomBytes(32).toString('hex');
const ready=new Promise((resolve,reject)=>{const timeout=setTimeout(()=>reject(Error(diagnostic)),30000);createInterface({input:worker.stdout}).once('line',line=>{clearTimeout(timeout);resolve(JSON.parse(line))});worker.once('error',reject)});
worker.stdin.write(JSON.stringify({dataRoot:data,token})+'\n');
const fixture=http.createServer((req,res)=>{res.setHeader('Content-Type','text/plain');res.end('owned fixture')});
function listen(server){return new Promise(r=>server.listen(0,'127.0.0.1',()=>r(server.address().port)))}
function fetchProxy(port,url){return new Promise((resolve,reject)=>{const req=http.get({host:'127.0.0.1',port,path:url,headers:{Host:new URL(url).host}},res=>{res.resume();res.on('end',()=>resolve({status:res.statusCode,headers:res.headers}))});req.on('error',reject)})}
(async()=>{let browser;try{
 const fixturePort=await listen(fixture),reserve=http.createServer(),proxyPort=await listen(reserve);await new Promise(r=>reserve.close(r));const {origin}=await ready;
 browser=await chromium.launch({headless:true});const context=await browser.newContext({viewport:{width:1360,height:980},extraHTTPHeaders:{'X-PackageTrace-Token':token}}),page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/api/network/devices',route=>route.fulfill({json:{ios:[],android:[],frida:[],errors:[]}}));await page.route('**/api/network/device-watch?*',r=>r.fulfill({json:{revision:0,channels:{}}}));
 await page.goto(origin);await page.locator('.mode').filter({hasText:'HTTPS代理抓包'}).click();
 const close=()=>page.locator('#flowDialog').getByRole('button',{name:'关闭',exact:true}).click();
 await page.locator('#flowSettings').click();await page.locator('#port').fill(String(proxyPort));await close();
 await page.locator('#flowFilter').click();await page.locator('#captureRules').fill('*/keep\n*/two');await page.getByLabel('采集 GET',{exact:true}).check();await page.getByLabel('采集 HEAD',{exact:true}).check();await page.locator('#applyCaptureFilter').click();await page.getByText('已保存，下次开始采集时生效。',{exact:true}).waitFor();await close();
 await page.locator('#start').click();await page.locator('#review .badge.running').waitFor();const base=`http://127.0.0.1:${fixturePort}`;
 assert.equal((await fetchProxy(proxyPort,base+'/keep')).status,200);assert.equal((await fetchProxy(proxyPort,base+'/drop')).status,200);
 await page.locator('#flowScripts').click();await page.getByRole('button',{name:'恢复默认脚本',exact:true}).click();await page.waitForFunction(()=>document.querySelector('#script').value.includes('filterUrl'));
 await page.locator('#script').fill('function filterUrl(){return ["*/keep"]} function handleResponse(r){r.StatusCode=201;r.Header["set-cookie"]=["a=1","b=2"];console.log("compat-log");return r}');await page.locator('#scriptEnabled').check();await page.locator('#applyProxyScript').click();await page.getByText(/已应用 · 规则版本 2/).waitFor();await close();
 const changed=await fetchProxy(proxyPort,base+'/keep');assert.equal(changed.status,201);assert.deepEqual(changed.headers['set-cookie'],['a=1','b=2']);assert.equal((await fetchProxy(proxyPort,base+'/two')).status,200);
 await page.locator('#flowFilter').click();await page.locator('#captureRuleType').selectOption('1');await page.locator('#captureRules').fill('[');await page.locator('#applyCaptureFilter').click();await page.getByText(/未应用：.*正则/).waitFor();assert.equal((await fetchProxy(proxyPort,base+'/keep')).status,201);
 await page.locator('#captureRules').fill('/(keep|two)$');await page.locator('#applyCaptureFilter').click();await page.getByText(/已应用 · 规则版本 3/).waitFor();await page.screenshot({path:path.join(data,'live-filter.png'),fullPage:true});await close();
 await page.locator('#flowScripts').click();await page.locator('#scriptEnabled').uncheck();await page.locator('#applyProxyScript').click();await page.getByText(/已应用 · 规则版本 4/).waitFor();await page.setViewportSize({width:780,height:900});await page.screenshot({path:path.join(data,'script-controls.png'),fullPage:true});await close();assert.equal((await fetchProxy(proxyPort,base+'/keep')).status,200);
 await page.locator('#start').click();await page.locator('#review .badge.stopped').waitFor();
 const sessions=await (await context.request.get(origin+'/api/network/sessions')).json();assert.equal(sessions.length,1);const id=sessions[0].id;const records=await (await context.request.get(origin+`/api/network/sessions/${id}/records?type=http&limit=100`)).json();assert.equal(records.total,5);assert(records.items.every(r=>!r.data.har.request.url.endsWith('/drop')));
 assert.equal(errors.length,0,errors.join('\n'));console.log('PASS real Go rules/scripts and live UI',data);
 }finally{if(browser)await browser.close();fixture.close();worker.stdin.end();await new Promise(resolve=>{const timer=setTimeout(()=>{worker.kill();resolve()},18000);worker.once('exit',()=>{clearTimeout(timer);resolve()})})}
})().catch(e=>{console.error(e);process.exitCode=1});
