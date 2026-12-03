// Local development harness only. Production EXE communicates through a current-user named pipe.
import http from 'node:http';
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {readFile,mkdir} from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const workerPath=path.join(root,'modules/package-acquire/engine/PackageAcquire.Worker/bin/Release/net8.0/PackageAcquire.Worker.exe');
const data=path.join(root,'.test-data','browser-'+Date.now());await mkdir(data,{recursive:true});
const worker=spawn(workerPath,['--stdio','--data',data],{windowsHide:true,stdio:['pipe','pipe','pipe']});
const waiting=new Map();let dead=false;
createInterface({input:worker.stdout}).on('line',line=>{try{const response=JSON.parse(line), pending=waiting.get(response.requestId);if(pending){waiting.delete(response.requestId);clearTimeout(pending.timer);pending.resolve(line);}}catch{}});
worker.stderr.on('data',data=>process.stderr.write(data));
worker.on('exit',()=>{dead=true;for(const pending of waiting.values()){clearTimeout(pending.timer);pending.reject(new Error('worker exited'));}waiting.clear();});
function command(body){if(dead)return Promise.reject(new Error('worker offline'));const message=JSON.parse(body);if(typeof message.requestId!=='string'||waiting.has(message.requestId))throw Error('request id');return new Promise((resolve,reject)=>{const timer=setTimeout(()=>{waiting.delete(message.requestId);reject(new Error('worker timeout'));},30000);waiting.set(message.requestId,{resolve,reject,timer});worker.stdin.write(JSON.stringify(message)+'\n');});}
const files={'/':'index.html','/index.html':'index.html','/app.js':'app.js','/theme.css':'theme.css','/app.css':'app.css','/journey.js':'journey.js','/journey.css':'journey.css','/assets/package-trail-hero.svg':'assets/package-trail-hero.svg'};
const server=http.createServer(async(req,res)=>{try{
 const origin='http://127.0.0.1:'+server.address().port;
 if(req.headers.host!==new URL(origin).host){res.writeHead(403).end();return;}
 const url=new URL(req.url,origin);
 if(url.pathname==='/api'){
  if(req.method!=='POST'||req.headers.origin!==origin||req.headers['x-packagetrace-preview']!=='1'){res.writeHead(403).end();return;}
  const chunks=[];let bytes=0;for await(const chunk of req){bytes+=chunk.length;if(bytes>65536){res.writeHead(413).end();return;}chunks.push(chunk);}
  const result=await command(Buffer.concat(chunks).toString('utf8'));res.writeHead(200,{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store'}).end(result);return;
 }
 if(req.method!=='GET'||!files[url.pathname]){res.writeHead(404).end();return;}
 const file=files[url.pathname],mime=file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':file.endsWith('.svg')?'image/svg+xml':'text/html';
 res.writeHead(200,{'Content-Type':mime+'; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Frame-Options':'SAMEORIGIN'}).end(await readFile(path.join(root,'modules/package-acquire/ui',file)));
 }catch{res.writeHead(500).end('{"ok":false,"error":{"message":"Development host error"}}');}});
server.listen(0,'127.0.0.1',()=>console.log('DEV_URL=http://127.0.0.1:'+server.address().port));
function stop(){worker.stdin.end();server.close();setTimeout(()=>worker.kill(),5000).unref();}process.on('SIGINT',stop);process.on('SIGTERM',stop);
