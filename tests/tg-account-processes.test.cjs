const {spawn}=require('node:child_process'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),data=path.join(root,'.test-data','tg-processes-'+Date.now());fs.mkdirSync(data,{recursive:true});
const packaged=process.argv[2],command=packaged?path.resolve(packaged):path.join(root,'.tools/runtime/Scripts/python.exe');
const worker=spawn(command,packaged?[]:['-X','utf8',path.join(root,'tests/fixtures/tg_process_host.py')],{cwd:root,windowsHide:true,stdio:['pipe','pipe','pipe']});
const token='tg-process-test-'+'e'.repeat(40);let stderr='';worker.stderr.on('data',b=>stderr+=b);
const ready=new Promise((resolve,reject)=>{let text='';const timer=setTimeout(()=>reject(Error(stderr||'startup timeout')),45000);worker.stdout.on('data',b=>{text+=b;if(text.includes('\n')){clearTimeout(timer);resolve(JSON.parse(text.split('\n')[0]));}});worker.once('exit',code=>{clearTimeout(timer);reject(Error(code+':'+stderr));});});
worker.stdin.write(JSON.stringify({token,dataRoot:data})+'\n');
(async()=>{let childPids=[];try{
 const {origin}=await ready,headers={'X-PackageTrace-Token':token};
 async function request(url,body,method='GET',expected=200){const r=await fetch(origin+url,{headers:{...headers,...(body&&!(body instanceof FormData)?{'Content-Type':'application/json'}:{})},method:body&&method==='GET'?'POST':method,...(body?{body:body instanceof FormData?body:JSON.stringify(body)}:{})});assert.equal(r.status,expected,await r.clone().text());return r.json()}
 const form=new FormData();form.set('case_id','process-case');form.set('title','独立进程合成案件');await request('/api/tg/cases',form);
 const a=await request('/api/tg/accounts',{case_id:'process-case',display_name:'账号 A'}),b=await request('/api/tg/accounts',{case_id:'process-case',display_name:'账号 B'});
 await Promise.all([a,b].map(x=>request('/api/tg/sync/'+x.account_id)));
 let center=await request('/api/tg/account-center');const row=id=>center.accounts.find(x=>x.account_id===id);
 const pidA=row(a.account_id).runtime.pid,pidB=row(b.account_id).runtime.pid;childPids=[pidA,pidB];
 assert(pidA&&pidB&&pidA!==pidB&&pidA!==worker.pid&&pidB!==worker.pid);
 await Promise.all([request('/api/tg/accounts/'+a.account_id,{display_name:'改名 A'},'PATCH'),request('/api/tg/accounts/'+b.account_id,{display_name:'改名 B'},'PATCH')]);
 center=await request('/api/tg/account-center');assert.equal(row(a.account_id).display_name,'改名 A');assert.equal(row(b.account_id).display_name,'改名 B');
 const invalidScope=await fetch(origin+'/api/tg/sync/'+a.account_id,{headers:{...headers,'X-TG-Account-ID':b.account_id}});assert.equal(invalidScope.status,403);
 // Only a spawned fixture child is killed; never locate/kill user processes.
 process.kill(pidA);await new Promise(r=>setTimeout(r,400));
 center=await request('/api/tg/account-center');assert.equal(row(a.account_id).runtime.state,'crashed');assert.equal(row(b.account_id).runtime.pid,pidB);
 assert.equal((await request('/api/tg/sync/'+b.account_id)).state,'idle');
 await request('/api/tg/accounts/'+a.account_id+'/restart-process',{confirm:false},'POST',422);
 const restarted=await request('/api/tg/accounts/'+a.account_id+'/restart-process',{confirm:true});assert(restarted.runtime.pid&&restarted.runtime.pid!==pidA);childPids.push(restarted.runtime.pid);
 center=await request('/api/tg/account-center');assert.equal(row(b.account_id).runtime.pid,pidB);
 // Auth-invalid online view must fail for its account without affecting B.
 await request('/api/tg/live/'+a.account_id+'/dialogs',null,'GET',422);
 assert.equal((await request('/api/tg/sync/'+b.account_id)).state,'idle');
 const globalJobs=await request('/api/tg/jobs');assert(Array.isArray(globalJobs));
 console.log('PASS independent PIDs, concurrent registry writes, cross-account scope rejection, A crash/restart keeps B, authorization error isolation, no Telegram traffic');
}finally{worker.stdin.end();await new Promise(resolve=>{const timer=setTimeout(()=>{worker.kill();resolve();},25000);worker.once('exit',()=>{clearTimeout(timer);resolve();});});for(const pid of childPids){let alive=false;try{process.kill(pid,0);alive=true}catch{}assert(!alive,'fixture account worker exits with supervisor: '+pid);}}})().catch(e=>{console.error(e);process.exitCode=1});
