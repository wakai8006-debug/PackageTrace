// Exercises the packaged worker and its real parser subprocess; no browser automation.
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {mkdtemp,readFile,access} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import assert from 'node:assert/strict';
const [directory,fixtureUrl]=process.argv.slice(2);
if(!directory||!fixtureUrl)throw Error('Usage: node tools/verify-delivery.mjs <release-directory> <fixture-url>');
const data=await mkdtemp(path.join(os.tmpdir(),'package-trace-delivery-'));
const executable=path.resolve(directory,'modules/package-acquire/runtime/PackageAcquire.Worker.exe');
let seq=0;
function launch(){
 const child=spawn(executable,['--stdio','--data',data],{windowsHide:true,stdio:['pipe','pipe','pipe']});
 const pending=new Map();
 const exited=new Promise((resolve,reject)=>{child.once('error',reject);child.once('exit',code=>resolve(code));});
 createInterface({input:child.stdout}).on('line',line=>{const r=JSON.parse(line);const p=pending.get(r.requestId);if(p){pending.delete(r.requestId);clearTimeout(p.timer);r.ok?p.resolve(r.result):p.reject(Error(JSON.stringify(r.error)));}});
 child.stderr.on('data',bytes=>process.stderr.write(bytes));
 return {async command(type,payload={}){const requestId=String(++seq);return new Promise((resolve,reject)=>{const timer=setTimeout(()=>{pending.delete(requestId);reject(Error('Worker timeout'));},20000);pending.set(requestId,{resolve,reject,timer});child.stdin.write(JSON.stringify({apiVersion:1,requestId,type,payload})+'\n');});},async stop(){child.stdin.end();const timer=setTimeout(()=>child.kill(),10000);const code=await exited;clearTimeout(timer);assert.equal(code,0,'graceful worker exit');}};
}
let worker=launch();let task;
try{
 const health=await worker.command('health');assert.equal(health.moduleId,'package.acquire');
 task=await worker.command('tasks.create',{url:fixtureUrl+'/ua',platform:'all',mode:'acquire',commandId:'delivery-check'});
 const until=Date.now()+20000;
 while(['queued','running'].includes(task.state)&&Date.now()<until){await new Promise(r=>setTimeout(r,150));task=await worker.command('tasks.get',{taskId:task.id});}
 assert.equal(task.state,'completed');
 assert.deepEqual(task.branches.map(b=>b.artifact.metadata.identifier),['com.example.fixture','org.example.fixture']);
 for(const branch of task.branches)await access(branch.artifact.path);
 const report=await worker.command('reports.export',{taskId:task.id});assert(!(await readFile(report.path,'utf8')).includes('topsecret'));
 console.log('PASS packaged worker, isolated APK/IPA parsing, file commit, report export');
}finally{await worker.stop();}
worker=launch();
try{const history=await worker.command('tasks.list');assert(history.some(t=>t.id===task.id&&t.state==='completed'));console.log('PASS packaged worker restart and persisted history');}finally{await worker.stop();}
console.log('DELIVERY_SMOKE_OK data='+data);
