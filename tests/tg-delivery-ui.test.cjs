const {chromium}=require('playwright');
const {spawn}=require('node:child_process'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),data=path.join(root,'.test-data','tg-delivery-'+Date.now()),output=data+'-output';fs.mkdirSync(data,{recursive:true});
const worker=spawn(path.join(root,'.tools/runtime/Scripts/python.exe'),['-X','utf8',path.join(root,'tests/fixtures/tg_workspace_host.py')],{cwd:root,windowsHide:true,stdio:['pipe','pipe','pipe']});
const token='synthetic-delivery-'+'c'.repeat(40);let stderr='';worker.stderr.on('data',b=>stderr+=b);
const ready=new Promise((resolve,reject)=>{let s='';const timer=setTimeout(()=>reject(Error(stderr)),20000);worker.stdout.on('data',b=>{s+=b;if(s.includes('\n')){clearTimeout(timer);resolve(JSON.parse(s.split('\n')[0]))}});worker.once('exit',code=>{clearTimeout(timer);reject(Error(code+': '+stderr))})});
worker.stdin.write(JSON.stringify({token,dataRoot:data})+'\n');
async function waitFor(fn){for(let i=0;i<160;i++){if(await fn())return;await new Promise(r=>setTimeout(r,100))}throw Error('condition timeout')}
(async()=>{let browser;try{
 const {origin}=await ready,headers={'X-PackageTrace-Token':token,'Content-Type':'application/json'};
 async function req(p,body){const r=await fetch(origin+p,{headers,method:body===undefined?'GET':'POST',...(body===undefined?{}:{body:JSON.stringify(body)})});assert.equal(r.status,200,await r.clone().text());return r.json()}
 const aid=(await req('/api/tg/accounts'))[0].account_id;
 await req('/api/tg/sync/'+aid,{dialog_ids:[22],continuous:false,media:true});await waitFor(async()=> (await req('/api/tg/sync/'+aid)).state==='done');
 const other=await req('/api/tg/accounts',{case_id:'SYNTHETIC-CASE',display_name:'其他账号'});
 assert.equal((await fetch(origin+'/api/tg/delivery/'+aid,{headers:{...headers,'X-TG-Account-ID':other.account_id}})).status,403);
 const originals=Object.fromEntries(Object.entries(await req('/fixture/files')).filter(([k])=>k.includes('acquisitions')));
 browser=await chromium.launch({headless:true});const page=await browser.newPage({viewport:{width:1400,height:1000},extraHTTPHeaders:headers}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(origin+'/index.html#/telegram/data?view=delivery&name='+aid);
 assert.equal(await page.locator('.module-header nav a').count(),6);
 await page.getByLabel('交付会话 ID',{exact:true}).fill('22');await page.getByLabel('交付消息编号',{exact:true}).fill('1,2,3');await page.getByLabel('交付文件夹路径',{exact:true}).fill(output);
 await page.getByRole('button',{name:'预览交付范围',exact:true}).click();await page.getByRole('heading',{name:'2 · 核对交付内容',exact:true}).waitFor();await page.getByText('3 条消息',{exact:true}).waitFor();assert.equal(fs.existsSync(output),false);
 await page.screenshot({path:path.join(data,'delivery-preview.png'),fullPage:true});
 await page.getByRole('button',{name:'确认生成文件夹',exact:true}).click();await page.getByRole('heading',{name:'3 · 交付完成',exact:true}).waitFor();
 await page.getByRole('button',{name:'校验交付文件',exact:true}).click();await page.getByRole('status').filter({hasText:'校验通过'}).waitFor();
 const status=await req('/api/tg/delivery/'+aid);assert.equal(status.state,'done');assert(fs.existsSync(path.join(output,'index.html')));assert(!fs.existsSync(path.join(output,'INCOMPLETE.txt')));
 assert.equal(fs.readFileSync(path.join(output,'messages.jsonl'),'utf8').trim().split('\n').length,3);
 for(const [file,digest] of Object.entries(originals))assert.equal((await req('/fixture/files'))[file],digest);
 const offline=await browser.newPage();await offline.goto('file:///'+path.join(output,'index.html').replaceAll('\\','/'));await offline.getByRole('heading',{name:'TG 证据交付',exact:true}).waitFor();await offline.getByRole('link',{name:'消息 1–3',exact:true}).click();await offline.getByText('合成消息 1',{exact:true}).waitFor();assert.equal(await offline.locator('article').count(),3);await offline.close();
 for(const width of [1024,480]){await page.setViewportSize({width,height:900});await page.screenshot({path:path.join(data,'delivery-'+width+'.png'),fullPage:true});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'delivery fits viewport')}
 await page.getByRole('link',{name:'本地检索',exact:true}).click();await page.getByRole('heading',{name:'本地快速检索',exact:true}).waitFor();assert(page.url().includes('name='+aid));
 await page.getByRole('link',{name:'任务中心',exact:true}).click();await page.getByText('运行健康与恢复',{exact:true}).waitFor();await page.getByRole('link',{name:'查看交付进度 →'}).waitFor();
 assert.deepEqual(errors,[]);console.log('PASS folder preview/subset/media/versions, signatures and offline reader, cross-account denial, unchanged seals, six-tab workflow, health, 1024/480 layouts; screenshots '+data);
}finally{if(browser)await browser.close();worker.stdin.end();await new Promise(resolve=>{const timer=setTimeout(()=>{worker.kill();resolve()},15000);worker.once('exit',()=>{clearTimeout(timer);resolve()})})}})().catch(e=>{console.error(e);process.exitCode=1});
