'use strict';
// PackageTrace typed TLS adapters. Reads report actual bytes; writes are committed only on success.
const cap=2*1024*1024, installed=new Set(), depth=new Map();
const sockets=new Map();let connectionSequence=0;
// Resolve through the TLS library's public socket getter, never by pointer shape,
// thread timing or a process-wide "only connection" guess.
function native(m,name,result,args){const p=m.findExportByName(name);return p?new NativeFunction(p,result,args,{traps:'none'}):null}
function socketResolver(m,name){
  try{
    if(/^SSL_(read|write)/.test(name)){
      const symbol=name.startsWith('SSL_read')?'SSL_get_rfd':'SSL_get_wfd';
      const get=native(m,symbol,'int',['pointer'])||(name.startsWith('SSL_read')?native(m,'SSL_get_fd','int',['pointer']):null);
      if(get)return {get:ctx=>get(ctx),source:m.name+'!'+(m.findExportByName(symbol)?symbol:'SSL_get_fd')};
    }
    if(/^wolfSSL_/.test(name)){const symbol=name.endsWith('read')?'wolfSSL_get_fd':'wolfSSL_get_wfd';const get=native(m,symbol,'int',['pointer']);if(get)return {get:ctx=>get(ctx),source:m.name+'!'+symbol}}
    if(/^PR_/.test(name)){const get=native(m,'PR_FileDesc2NativeHandle','int',['pointer']);if(get)return {get:ctx=>get(ctx),source:m.name+'!PR_FileDesc2NativeHandle'}}
    if(/^gnutls_/.test(name)){const get=native(m,'gnutls_transport_get_int2','void',['pointer','pointer','pointer']);if(get)return {get:ctx=>{const a=Memory.alloc(4),b=Memory.alloc(4);a.writeS32(-1);b.writeS32(-1);get(ctx,a,b);return (name.endsWith('recv')?a:b).readS32()},source:m.name+'!gnutls_transport_get_int2'}}
  }catch(_){}
  return null;
}
function socketInfo(ctx,resolver,direction){
  if(!resolver)return {addressStatus:'unsupported',addressReason:'此接口尚无可靠套接字映射'};
  try{
    const fd=resolver.get(ctx);if(fd<0)return {addressStatus:'unavailable',addressSource:resolver.source,addressReason:'接口未返回网络套接字'};
    const local=Socket.localAddress(fd),remote=Socket.peerAddress(fd),protocol=Socket.type(fd);
    if(!local?.ip||!remote?.ip||!['tcp','tcp6','udp','udp6'].includes(protocol))return {addressStatus:'unavailable',addressSource:resolver.source,addressReason:'套接字尚未连接或已关闭'};
    const signature=JSON.stringify([local,remote,protocol]);let value=sockets.get(fd);
    if(!value||value.signature!==signature){value={signature,id:Process.id+':socket:'+fd+':'+(++connectionSequence)};sockets.set(fd,value)}
    const src=direction==='read'?remote:local,dst=direction==='read'?local:remote;
    return {addressStatus:'resolved',addressSource:resolver.source+' → Socket.localAddress/peerAddress',socket:fd,connectionId:value.id,protocol,localAddress:local.ip,localPort:local.port,remoteAddress:remote.ip,remotePort:remote.port,source:src.ip,sourcePort:src.port,destination:dst.ip,destinationPort:dst.port};
  }catch(_){return {addressStatus:'unavailable',addressSource:resolver.source,addressReason:'当前记录未读到有效套接字地址'}}
}
function socketLifecycle(m){for(const name of Process.platform==='windows'?['closesocket']:['close']){const p=m.findExportByName(name);if(!p||installed.has(p.toString()))continue;installed.add(p.toString());Interceptor.attach(p,{onEnter(a){this.fd=a[0].toInt32()},onLeave(r){if(r.toInt32()===0)sockets.delete(this.fd)}})}}
function payload(p,n){n=Math.min(Number(n),cap);if(n<=0)return null;try{return p.readByteArray(n)}catch(_){return null}}
function emit(ctx,body,direction,lib,fn,actual,address){if(!body)return;const generic=fn==='PR_Read'||fn==='PR_Write';send({type:generic?'stream-api':'tls',library:lib,function:fn,direction,context:ctx.toString(),pid:Process.id,time:Date.now(),length:body.byteLength,actualLength:actual||body.byteLength,truncated:actual>body.byteLength,plaintextTlsConfirmed:!generic,...(address||{addressStatus:'unsupported',addressReason:'此接口尚无可靠套接字映射'})},body)}
function word(p){return Process.pointerSize===8?Number(p.readU64()):p.readU32()}
function hookPair(m,read,write,style){
  for(const [name,dir] of [[read,'read'],[write,'write']]){
    const p=m.findExportByName(name);if(!p||installed.has(p.toString()))continue;
    installed.add(p.toString());
    const resolver=socketResolver(m,name);
    Interceptor.attach(p,{
      onEnter(args){this.ctx=args[0];this.buf=args[1];this.requested=args[2].toUInt32();this.max=Math.min(this.requested,cap);this.out=args[3];this.key=this.threadId+'/'+this.ctx+'/'+dir;this.nested=(depth.get(this.key)||0)>0;depth.set(this.key,(depth.get(this.key)||0)+1);this.copy=dir==='write'&&!this.nested?payload(this.buf,this.max):null;},
      onLeave(ret){try{
        const level=(depth.get(this.key)||1)-1;if(level)depth.set(this.key,level);else depth.delete(this.key);if(this.nested)return;
        let n=ret.toInt32();
        if(style==='openssl-ex')n=n===1?word(this.out):0;
        if(style==='securetransport')n=n===0?word(this.out):0;
        if(n<=0||n>this.requested)return;
        const b=dir==='read'?payload(this.buf,n):(this.copy?this.copy.slice(0,n):null);
        emit(this.ctx,b,dir,m.name,name,n,socketInfo(this.ctx,resolver,dir));
      }catch(err){send({type:'adapter-error',library:m.name,function:name,error:String(err)})}}
    });
    send({type:'hook-installed',library:m.name,function:name});
  }
}
function buffers(desc){let result=[];if(desc.isNull())return result;let count=desc.add(4).readU32(),ptr=desc.add(8).readPointer();if(count>64)return result;for(let i=0;i<count;i++){const b=ptr.add(i*(Process.pointerSize===8?16:12)),size=b.readU32(),type=b.add(4).readU32()&0x0fffffff;if(type===1){const data=payload(b.add(8).readPointer(),size);if(data)result.push(data)}}return result}
function schannel(m){for(const [name,dir] of [['DecryptMessage','read'],['EncryptMessage','write']]){const p=m.findExportByName(name);if(!p||installed.has(p.toString()))continue;installed.add(p.toString());Interceptor.attach(p,{onEnter(a){this.ctx=a[0];this.desc=a[dir==='read'?1:2];try{this.saved=dir==='write'?buffers(this.desc):[]}catch(_){this.saved=[]}},onLeave(ret){if(ret.toInt32()!==0)return;try{for(const data of dir==='read'?buffers(this.desc):this.saved)emit(this.ctx,data,dir,m.name,name)}catch(err){send({type:'adapter-error',library:m.name,function:name,error:String(err)})}}});send({type:'hook-installed',library:m.name,function:name})}}
function install(m){
  try{
    socketLifecycle(m);
    hookPair(m,'SSL_read','SSL_write','count');hookPair(m,'SSL_read_ex','SSL_write_ex','openssl-ex');
    hookPair(m,'PR_Read','PR_Write','count');hookPair(m,'gnutls_record_recv','gnutls_record_send','count');
    hookPair(m,'wolfSSL_read','wolfSSL_write','count');hookPair(m,'mbedtls_ssl_read','mbedtls_ssl_write','count');
    hookPair(m,'s2n_recv','s2n_send','count');hookPair(m,'SSLRead','SSLWrite','securetransport');
    if(/^(secur32|sspicli|schannel)\.dll$/i.test(m.name))schannel(m);
  }catch(err){send({type:'adapter-error',library:m.name,error:String(err)})}
}
Process.attachModuleObserver({onAdded:install});
send({type:'agent-ready',pid:Process.id,platform:Process.platform,limit:cap,unsupported:['Rustls ABI is not claimed without version-specific validation','App-layer encryption','TLS libraries with no supported exports']});
