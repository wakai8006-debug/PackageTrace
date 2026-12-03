const {chromium}=require('playwright'),{spawn}=require('node:child_process'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),data=path.join(root,'.test-data','tg-cases-storage-'+Date.now()),target=data+'-migrated';fs.mkdirSync(data,{recursive:true});
const worker=spawn(path.join(root,'.tools/runtime/Scripts/python.exe'),['-X','utf8',path.join(root,'tests/fixtures/tg_accounts_host.py')],{cwd:root,windowsHide:true,stdio:['pipe','pipe','pipe']});
const token='synthetic-cases-storage-'+'a'.repeat(40);let stderr='';worker.stderr.on('data',b=>stderr+=b);
const ready=new Promise((resolve,reject)=>{let text='';const t=setTimeout(()=>reject(Error(stderr)),30000);worker.stdout.on('data',b=>{text+=b;if(text.includes('\n')){clearTimeout(t);resolve(JSON.parse(text.split('\n')[0]))}});worker.once('exit',c=>{clearTimeout(t);reject(Error(c+':'+stderr))})});
worker.stdin.write(JSON.stringify({token,dataRoot:data})+'\n');
(async()=>{let browser;try{
 const {origin}=await ready,headers={'X-PackageTrace-Token':token};
 async function request(url,body,method='GET',status=200){const r=await fetch(origin+url,{headers:{...headers,...(body?{'Content-Type':'application/json'}:{})},method:body&&method==='GET'?'POST':method,...(body?{body:JSON.stringify(body)}:{})});assert.equal(r.status,status,await r.clone().text());return r.json()}
 const ids=await request('/fixture/ids');browser=await chromium.launch({headless:true});const page=await browser.newPage({viewport:{width:1380,height:1000},extraHTTPHeaders:headers});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(origin+'/index.html#/telegram/accounts');const card=page.locator(`[data-account-id="${ids.a}"]`);await card.getByRole('button',{name:'关联其他案件',exact:true}).click();
 await page.getByLabel('关联目标案件',{exact:true}).selectOption('case-B');await page.getByRole('button',{name:'确认关联',exact:true}).click();
 await page.getByText('已关联目标案件：复用登录授权，采集范围和文件独立保存。',{exact:true}).waitFor();
 let accounts=(await request('/api/tg/account-center')).accounts;const linked=accounts.find(a=>a.identity_id===ids.a&&a.case_id==='case-B');assert(linked);assert.equal(linked.acquisitions.length,0);assert.notEqual(linked.account_id,ids.a);
 await card.getByRole('button',{name:'解除此案件关联',exact:true}).click();await page.getByRole('button',{name:'确认解除关联',exact:true}).click();await card.getByText('案件关联已解除',{exact:true}).waitFor();
 assert.equal((await request('/api/tg/live/'+linked.account_id+'/dialogs')).items.length,1);await request('/api/tg/sync/'+ids.a,{dialog_ids:[22]},'POST',422);
 assert.equal((await request('/api/tg/data/'+ids.a)).stats.messages,3);
 await card.getByRole('button',{name:'恢复案件关联',exact:true}).click();await card.getByText('身份已核验',{exact:true}).waitFor();
 await page.getByRole('link',{name:'存储管理',exact:true}).click();await page.getByLabel('存储案件',{exact:true}).selectOption('case-B');
 await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/local/storage/open')),page.getByRole('button',{name:'打开案件文件夹',exact:true}).click()]);assert.equal((await request('/fixture/opened')).length,1);
 const stores=page.locator('.tg-storage-accounts .tg-storage-card');const policyCard=stores.filter({has:page.getByText(linked.account_id,{exact:true})});await policyCard.getByRole('button',{name:'设置附件下载预算',exact:true}).click();
 await page.getByLabel('单个附件上限（MB）',{exact:true}).fill('20');await page.getByLabel('每批附件总预算（MB）',{exact:true}).fill('100');await page.getByLabel('视频',{exact:true}).uncheck();await page.getByRole('dialog').getByRole('button',{name:'保存设置',exact:true}).click();
 await page.getByText('仅当前案件账号的后续附件下载使用此设置；已有封存文件保持不变。',{exact:true}).waitFor();
 let usage=await request('/api/local/storage');const B=usage.cases.find(c=>c.case_id==='case-B');assert.equal(B.accounts.find(a=>a.account_id===linked.account_id).policy.file_mb,20);assert.equal(B.accounts.find(a=>a.account_id===ids.b).policy.file_mb,0);
 await page.getByLabel('存储案件',{exact:true}).selectOption('case-A');const original=usage.cases.find(c=>c.case_id==='case-A').root;
 await page.getByRole('button',{name:'迁移案件目录',exact:true}).click();await page.getByLabel('新案件目录',{exact:true}).fill(target);await page.getByRole('button',{name:'检查目标与空间',exact:true}).click();await page.getByText('空间足够，可以开始迁移。',{exact:true}).waitFor();await page.getByRole('button',{name:'确认开始迁移',exact:true}).click();
 await page.getByText('迁移校验完成，已切换到新目录。旧副本仍保留。',{exact:true}).waitFor({timeout:30000});assert(fs.existsSync(original));assert(fs.existsSync(target));
 const batches=await request('/api/tg/accounts/'+ids.a+'/acquisitions');const batch=Array.isArray(batches)?batches[0]:batches.items[0];assert((await request('/api/tg/accounts/'+ids.a+'/quality/'+batch.acquisition_id+'/verify',{})).valid);
 const messages=(await request('/api/tg/data/'+ids.a)).dialogs[0].messages;const media=await fetch(origin+'/api/tg/media?name='+ids.a+'&p='+encodeURIComponent(messages[0].media_file),{headers});assert.equal(media.status,200);assert((await media.text()).startsWith('SYNTHETIC MEDIA'));
 await page.screenshot({path:path.join(data,'storage-desktop.png'),fullPage:true});
 for(const width of [1024,480]){await page.setViewportSize({width,height:900});assert(await page.locator('.tg-storage').evaluate(e=>e.getBoundingClientRect().right<=innerWidth+1),'fits '+width)}
 await page.screenshot({path:path.join(data,'storage-narrow.png'),fullPage:true});await page.setViewportSize({width:1380,height:1000});
 await page.getByText('临时缓存与迁移旧副本',{exact:true}).click();await page.getByRole('button',{name:'校验并清理旧副本',exact:true}).click();await page.getByRole('dialog').getByRole('button',{name:'确认清理',exact:true}).click();await page.getByText('已校验并清理旧目录副本。',{exact:true}).waitFor();assert(!fs.existsSync(original));assert((await request('/api/tg/accounts/'+ids.a+'/quality/'+batch.acquisition_id+'/verify',{})).valid);
 assert.deepEqual(errors,[]);console.log('PASS association, unlink keeps other case and offline archives, shared identity distinct policies, open folder, migration preview/copy/verification/readback/explicit cleanup, responsive UI');console.log(data);
}finally{if(browser)await browser.close();worker.stdin.end();await new Promise(resolve=>{const t=setTimeout(()=>{worker.kill();resolve()},20000);worker.once('exit',()=>{clearTimeout(t);resolve()})})}})().catch(e=>{console.error(e);process.exitCode=1});
