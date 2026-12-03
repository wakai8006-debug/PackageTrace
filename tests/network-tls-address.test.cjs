// ABI boundary fixtures, not execution of phone or additional TLS libraries.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const handlers=new Map(),ctx=vm.createContext({
 Process:{id:1234,platform:'windows',attachModuleObserver(){}},send(){},
 NativeFunction:function(fn){return fn},Interceptor:{attach:(p,h)=>handlers.set(p,h)},
 Socket:{type:()=> 'tcp6',localAddress:fd=>fd===7?{ip:'::1',port:12000}:null,peerAddress:fd=>fd===7?{ip:'::1',port:443}:null},
});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../modules/network-forensics/engine/tls_agent.js'),'utf8'),ctx);
const make=exports=>({name:'fixture',findExportByName:n=>exports[n]||null});
ctx.m=make({SSL_get_fd:()=>7,SSL_get_wfd:()=>8});
assert.equal(vm.runInContext("socketResolver(m,'SSL_read').get(null)",ctx),7);
assert.equal(vm.runInContext("socketResolver(m,'SSL_write').get(null)",ctx),8);
ctx.m=make({SSL_get_fd:()=>7});assert.equal(vm.runInContext("socketResolver(m,'SSL_write')",ctx),null,'never assign read descriptor to writes');
ctx.m=make({wolfSSL_get_fd:()=>7,wolfSSL_get_wfd:()=>8});assert.equal(vm.runInContext("socketResolver(m,'wolfSSL_write').get(null)",ctx),8);
const read=vm.runInContext("socketInfo(null,{get:()=>7,source:'getter'},'read')",ctx),write=vm.runInContext("socketInfo(null,{get:()=>7,source:'getter'},'write')",ctx);
assert.equal(read.sourcePort,443);assert.equal(write.destinationPort,443);assert.equal(read.connectionId,write.connectionId);
ctx.closePointer={toString:()=> 'close-export'};ctx.m=make({closesocket:ctx.closePointer});vm.runInContext('socketLifecycle(m)',ctx);
const closing=handlers.get(ctx.closePointer),state={};closing.onEnter.call(state,[{toInt32:()=>7}]);closing.onLeave.call(state,{toInt32:()=>0});
const reopened=vm.runInContext("socketInfo(null,{get:()=>7,source:'getter'},'write')",ctx);assert.notEqual(reopened.connectionId,write.connectionId,'reused socket gets a new identity');
assert.equal(vm.runInContext("socketInfo(null,{get:()=>-1,source:'getter'},'read').addressStatus",ctx),'unavailable');
assert.equal(vm.runInContext("socketInfo(null,null,'read').addressStatus",ctx),'unsupported');
console.log('PASS TLS socket getter directions, unavailable mapping and closed-handle reuse');
