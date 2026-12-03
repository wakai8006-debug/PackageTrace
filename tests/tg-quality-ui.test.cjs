const {chromium}=require('playwright'),{spawn}=require('node:child_process'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),data=path.join(root,'.test-data','tg-quality-ui-'+Date.now());fs.mkdirSync(data,{recursive:true});
const worker=spawn(path.join(root,'.tools/runtime/Scripts/python.exe'),['-X','utf8',path.join(root,'tests/fixtures/tg_workspace_host.py')],{cwd:root,windowsHide:true,stdio:['pipe','pipe','pipe']});
const token='tg-quality-test-'+'c'.repeat(40);let stderr='';worker.stderr.on('data',b=>stderr+=b);
const ready=new Promise((resolve,reject)=>{let text='';const t=setTimeout(()=>reject(Error(stderr)),30000);worker.stdout.on('data',b=>{text+=b;if(text.includes('\n')){clearTimeout(t);resolve(JSON.parse(text.split('\n')[0]));}});worker.once('exit',code=>{clearTimeout(t);reject(Error(code+':'+stderr));});});
worker.stdin.write(JSON.stringify({token,dataRoot:data})+'\n');
(async()=>{let browser;try{
 const {origin}=await ready,headers={'X-PackageTrace-Token':token};
 async function request(url,payload){const r=await fetch(origin+url,{headers:{...headers,...(payload?{'Content-Type':'application/json'}:{})},...(payload?{method:'POST',body:JSON.stringify(payload)}:{})});assert.equal(r.status,200,await r.clone().text());return r.json()}
 async function done(){for(let i=0;i<150;i++){const s=await request('/api/tg/sync/synthetic');if(s.state==='done')return s;if(s.state==='error')throw Error(s.error);await new Promise(r=>setTimeout(r,100));}throw Error('task timed out')}
 await request('/api/tg/sync/synthetic',{dialog_ids:[22]});const first=await done();
 const before=await request('/fixture/files'),sealed=Object.fromEntries(Object.entries(before).filter(([k])=>k.includes('acquisitions')));
 await request('/fixture/edit',{});
 browser=await chromium.launch({headless:true});const page=await browser.newPage({viewport:{width:1380,height:1000},extraHTTPHeaders:headers});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(origin+'/index.html#/telegram/data?name=synthetic');await page.locator('.tg-account-scope').getByText('合成测试账号',{exact:true}).waitFor();await page.locator('.tg-review-actions>summary').click();
 await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/tg/sync/synthetic')&&r.request().method()==='POST'),page.getByRole('button',{name:'复查所选会话历史',exact:true}).click()]);const latest=await done();assert.notEqual(latest.last_acquisition_id,first.last_acquisition_id);
 await page.locator('.tg-quality-panel>summary').click();
 await page.getByText('存在未取得项目',{exact:true}).waitFor();
 await page.getByText('内容版本变化 · 会话 22 / 消息 1',{exact:true}).click();await page.getByText('本次取得：历史内容已修改',{exact:true}).waitFor();
 await page.getByText('本次未返回 · 会话 22 / 消息 2',{exact:true}).waitFor();
 await page.getByRole('button',{name:'离线校验文件',exact:true}).click();await page.getByText('签名与文件校验通过',{exact:true}).waitFor();
 const after=await request('/fixture/files');for(const [k,v] of Object.entries(sealed))assert.equal(after[k],v,k);
 await page.screenshot({path:path.join(data,'quality-desktop.png'),fullPage:true});
 await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/tg/sync/synthetic')&&r.request().method()==='POST'),page.getByRole('button',{name:'补下载缺失附件',exact:true}).click()]);const media=await done();assert.notEqual(media.last_acquisition_id,latest.last_acquisition_id);
 const archive=await request('/api/tg/data/synthetic');assert.equal(archive.dialogs[0].messages.filter(m=>m.media_file).length,204);
 for(const width of [1024,480]){await page.setViewportSize({width,height:900});await page.locator('.tg-quality-panel').scrollIntoViewIfNeeded();assert(await page.locator('.tg-quality-panel').evaluate(el=>el.getBoundingClientRect().right<=innerWidth+1),'quality fits '+width)}
 await page.screenshot({path:path.join(data,'quality-narrow.png'),fullPage:true});
 assert.deepEqual(errors,[]);console.log('PASS historical review UI, preserved originals, changed/unreturned messages, independent media repair, offline verification and responsive report');console.log(data);
}finally{if(browser)await browser.close();worker.stdin.end();await new Promise(resolve=>{const t=setTimeout(()=>{worker.kill();resolve();},15000);worker.once('exit',()=>{clearTimeout(t);resolve()});});}})().catch(e=>{console.error(e);process.exitCode=1});
