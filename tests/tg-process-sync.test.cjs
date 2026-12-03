const {spawn}=require('node:child_process'),path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),data=path.join(root,'.test-data','tg-process-sync-'+Date.now());fs.mkdirSync(data,{recursive:true});
const worker=spawn(path.join(root,'.tools/runtime/Scripts/python.exe'),['-X','utf8',path.join(root,'tests/fixtures/tg_process_sync_host.py')],{cwd:root,windowsHide:true,stdio:['pipe','pipe','pipe']});
const token='synthetic-process-sync-'+'a'.repeat(40);let stderr='';worker.stderr.on('data',b=>stderr+=b);
const ready=new Promise((resolve,reject)=>{let text='';const t=setTimeout(()=>reject(Error(stderr)),30000);worker.stdout.on('data',b=>{text+=b;if(text.includes('\n')){clearTimeout(t);resolve(JSON.parse(text.split('\n')[0]))}});worker.once('exit',c=>{clearTimeout(t);reject(Error(c+':'+stderr))})});
worker.stdin.write(JSON.stringify({token,dataRoot:data})+'\n');
(async()=>{try{const {origin}=await ready,headers={'X-PackageTrace-Token':token};
 async function request(url,body){const r=await fetch(origin+url,{headers:{...headers,...(body&&!(body instanceof FormData)?{'Content-Type':'application/json'}:{})},...(body?{method:'POST',body:body instanceof FormData?body:JSON.stringify(body)}:{})});assert.equal(r.status,200,await r.clone().text());return r.json()}
 const form=new FormData();form.set('case_id','synthetic');await request('/api/tg/cases',form);
 const accounts=await Promise.all(['A','B'].map(display_name=>request('/api/tg/accounts',{display_name,case_id:'synthetic'}))),[a,b]=accounts;
 await Promise.all(accounts.map(row=>request('/api/tg/sync/'+row.account_id,{dialog_ids:[22],continuous:true,interval:10})));
 async function waiting(){for(let i=0;i<100;i++){const c=await request('/api/tg/account-center');if(c.accounts.every(r=>r.sync.state==='waiting'))return c;if(c.accounts.some(r=>r.sync.state==='error'))throw Error(JSON.stringify(c.accounts.map(r=>r.sync)));await new Promise(r=>setTimeout(r,100))}throw Error('sync timeout')}
 const center=await waiting(),pidA=center.accounts.find(r=>r.account_id===a.account_id).runtime.pid,pidB=center.accounts.find(r=>r.account_id===b.account_id).runtime.pid;
 assert.notEqual(pidA,pidB);process.kill(pidA);await new Promise(r=>setTimeout(r,400));
 const after=await request('/api/tg/account-center');assert.equal(after.accounts.find(r=>r.account_id===a.account_id).runtime.state,'crashed');assert.equal(after.accounts.find(r=>r.account_id===b.account_id).sync.state,'waiting');
 const bstate=await request('/api/tg/sync/'+b.account_id);assert.equal(bstate.checkpoints['22'],2);
 await request('/api/tg/accounts/'+a.account_id+'/restart-process',{confirm:true});
 const astate=await request('/api/tg/sync/'+a.account_id);assert.equal(astate.state,'paused');assert.equal(astate.checkpoints['22'],2);
 const stillB=await request('/api/tg/sync/'+b.account_id);assert.equal(stillB.state,'waiting');
 await request('/api/tg/sync/'+b.account_id+'/stop',{});
 // Extend the actual subprocess path with a shared login identity and migration.
 for(let i=0;i<100;i++){if((await request('/api/tg/sync/'+b.account_id)).state==='paused')break;await new Promise(r=>setTimeout(r,100))}
 const key=new FormData();key.set('name',a.account_id);key.set('dc_id','2');key.set('auth_key','41'.repeat(256));await request('/api/tg/import-key?name='+a.account_id,key);
 await request('/api/tg/accounts/'+a.account_id+'/verify',{});
 const extra=new FormData();extra.set('case_id','linked-case');await request('/api/tg/cases',extra);
 const linked=await request('/api/tg/accounts/'+a.account_id+'/associate',{case_id:'linked-case'});assert.notEqual(linked.account_id,a.account_id);assert.equal(linked.identity_id,a.account_id);
 await request('/api/tg/sync/'+linked.account_id,{dialog_ids:[22],continuous:false});
 for(let i=0;i<100;i++){const state=await request('/api/tg/sync/'+linked.account_id);if(state.state==='done')break;if(state.state==='error')throw Error(state.error);await new Promise(r=>setTimeout(r,100))}
 assert.equal((await request('/api/tg/sync/'+linked.account_id)).checkpoints['22'],2);
 const invalid=await fetch(origin+'/api/tg/data/'+linked.account_id,{headers:{...headers,'X-TG-Account-ID':a.account_id}});assert.equal(invalid.status,403);
 const unlink=await fetch(origin+'/api/tg/accounts/'+a.account_id+'/association',{method:'PATCH',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify({linked:false})});assert.equal(unlink.status,200,await unlink.text());
 const archive=await request('/api/tg/data/'+linked.account_id);assert.equal(archive.stats.messages,2);
 const target=data+'-moved';await request('/api/local/storage/migrate',{case_id:'linked-case',target,confirm:true});
 for(let i=0;i<200;i++){const op=await request('/api/local/storage/operation');if(op.state==='done')break;if(op.state==='error')throw Error(op.message);await new Promise(r=>setTimeout(r,100))}
 assert.equal((await request('/api/local/storage/operation')).state,'done');
 const resumed=await request('/api/tg/sync/'+linked.account_id);assert.equal(resumed.checkpoints['22'],2);assert.equal((await request('/api/tg/data/'+linked.account_id)).stats.messages,2);
 const removed=await fetch(origin+'/api/tg/accounts/'+linked.account_id,{method:'DELETE',headers});assert.equal(removed.status,200,await removed.text());
 assert.equal((await request('/api/tg/data/'+linked.account_id)).stats.messages,2);
 console.log('PASS actual child processes: shared identity association, separate checkpoints/archives, owner unlink, cross-scope rejection, directory migration and checkpoint reload, global credential removal keeps evidence');
 console.log('PASS two actual account processes synchronize synthetic messages concurrently; A crash/restart preserves A checkpoint and B active subscription; no real accounts/network');
}finally{worker.stdin.end();await new Promise(resolve=>{const t=setTimeout(()=>{worker.kill();resolve()},25000);worker.once('exit',()=>{clearTimeout(t);resolve()})})}})().catch(e=>{console.error(e);process.exitCode=1});
