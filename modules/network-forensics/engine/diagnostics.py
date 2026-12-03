"""CFNetwork HAR event assembly. Protocol facts: HAR category, JSON entries, incomplete marker.

No harlogger source is shipped or imported. Buffers are bounded and separated by
process/thread; ambiguous or incomplete messages remain in the original log.
"""
import asyncio,contextlib,fnmatch,json,time
from storage import utc
from devices import lockdown,plain,until_stopped
from capture import event

PROFILE_PAGE='https://developer.apple.com/feedback-assistant/profiles-and-logs/'

def find_profile(response):
    metadata=response.get('ProfileMetadata',{})
    if not isinstance(metadata,dict):raise ValueError('设备描述文件列表格式异常')
    for identifier,info in metadata.items():
        if not isinstance(info,dict):continue
        name=str(info.get('PayloadDisplayName',''))
        if name=='CFNetwork Diagnostics' or 'cfnetwork' in str(identifier).lower():
            return {'identifier':identifier,'name':name,'uuid':info.get('PayloadUUID','')}
    return None

async def profile_status(ld):
    from pymobiledevice3.services.mobile_config import MobileConfigService
    async with MobileConfigService(ld) as service:profile=find_profile(await service.get_profile_list())
    return {'profileInstalled':bool(profile),'profile':profile,'profileSource':PROFILE_PAGE,
            'httpChannelVerified':False,'notice':'描述文件检查不等于 HTTP 通道可用；开始抓包时还会实际连接 Instruments。'}

def selected_pids(config):
    values=config.get('diagnosticPids')
    if values is None:
        legacy=config.get('diagnosticPid',-1)
        values=[] if legacy in (-1,'-1',None,'') else [legacy]
    if not isinstance(values,list) or len(values)>5:raise ValueError('最多选择 5 个诊断进程')
    result=[]
    for value in values:
        if isinstance(value,bool) or not str(value).isdigit() or not 1<=int(value)<=2147483647:raise ValueError('诊断 PID 必须是正整数')
        if int(value) not in result:result.append(int(value))
    return result

def matches_pid(data,pids):
    return not pids or data.get('pid') in pids

def matches_http(value,config):
    request=value.get('har',{}).get('request',{})
    pattern=config.get('urlFilter','').strip();method=config.get('methodFilter','').strip().upper()
    return (not pattern or fnmatch.fnmatchcase(request.get('url',''),pattern)) and (not method or request.get('method','')==method)

class HarEvents:
    def __init__(self,emit):self.emit=emit;self.buffers={}
    def feed(self,data):
        label=data.get('label') or {}
        if label.get('category')!='HAR':return
        now=time.monotonic()
        for key,(at,value) in list(self.buffers.items()):
            if now-at>15:
                self.emit({'type':'gap','summary':'HAR 片段等待超时','pid':key[0],'bufferedCharacters':len(value)});del self.buffers[key]
        key=(data.get('pid'),data.get('thread_id'));msg=str(data.get('message',''));marker='<incomplete>'
        if msg.startswith(marker):msg=msg[len(marker):]
        previous=self.buffers.get(key,(now,''))[1]
        candidates=[msg] if not previous else [previous+msg,msg]
        for candidate in candidates:
            try:value=json.loads(candidate)
            except ValueError:continue
            self.buffers.pop(key,None)
            if not isinstance(value,dict) or not isinstance(value.get('request'),dict) or not isinstance(value.get('response'),dict):
                self.emit({'type':'diagnostic-parse','summary':'HAR 事件缺少请求 / 响应字段','pid':key[0]});return
            value['_devicePid']=key[0];value['_hostReceivedAt']=utc()
            self.emit({'type':'http','summary':str(value['request'].get('method',''))+' '+str(value['request'].get('url','')),'har':value,'source':'CFNetwork HAR event','pid':key[0]});return
        joined=previous+msg
        if len(joined)>4*1024*1024 or len(self.buffers)>128:
            self.buffers.pop(key,None);self.emit({'type':'gap','summary':'HAR 片段缓冲达到上限，原始日志保留','pid':key[0]})
        else:self.buffers[key]=(now,joined)
    def finish(self):
        for key,(_,value) in self.buffers.items():self.emit({'type':'gap','summary':'结束时仍有未组成完整 JSON 的 HAR 片段','pid':key[0],'bufferedCharacters':len(value)})
        self.buffers.clear()

async def capture_diagnostics(c):
    from pymobiledevice3.services.os_trace import OsTraceService
    from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider
    from pymobiledevice3.services.dvt.instruments.activity_trace_tap import ActivityTraceTap
    async with contextlib.AsyncExitStack() as stack:
        ld=await stack.enter_async_context(await lockdown(c.config['device'],c.store.root))
        preflight=await profile_status(ld)
        c.store.audit(c.key,'diagnostics.preflight',preflight)
        if not preflight['profileInstalled']:
            raise ValueError('缺少 CFNetwork Diagnostics 描述文件。请在本页检查 / 安装，完成手机端确认后重新开始。')
        if c.config.get('enableHar',False):
            # No fallback to ordinary logs while claiming instrumentation succeeded.
            from ios_setup import developer_provider
            provider,transport=await stack.enter_async_context(developer_provider(ld,c.config))
            c.store.audit(c.key,'diagnostics.transport_connected',transport)
            dvt=await stack.enter_async_context(DvtProvider(provider))
            tap=await stack.enter_async_context(ActivityTraceTap(dvt,enable_http_archive_logging=True))
            async def drain():
                while True:await tap.channel.receive_message()
            draining=asyncio.create_task(drain())
            async def finish_drain():draining.cancel();await asyncio.gather(draining,return_exceptions=True)
            stack.push_async_callback(finish_drain)
        else:raise ValueError('HTTPS 暴力抓包必须启用 HTTP archive 通道；不能以普通系统日志代替')
        service=await stack.enter_async_context(OsTraceService(ld))
        def emit(value):
            if value.get('type')!='http' or matches_http(value,c.config):c.append(value)
        parser=HarEvents(emit);pids=selected_pids(c.config)
        event('ready',connection={'device':c.config['device'],'format':'CFNetwork HAR / Instruments / os_trace_relay','pids':pids,'httpInstrumentation':True,'profile':preflight['profile']['identifier'],'httpBodyGuaranteed':False,'transport':transport})
        async def logs():
            with (c.folder/'originals'/'diagnostics.jsonl').open('w',encoding='utf-8',buffering=1) as out:
                async for item in service.syslog(pid=pids[0] if len(pids)==1 else -1):
                    if c.config.get('enableHar') and draining.done():await draining;raise ConnectionError('HTTP 诊断控制通道已结束')
                    data=plain(item)
                    if not matches_pid(data,pids):continue
                    out.write(json.dumps(data,ensure_ascii=False)+'\n')
                    c.append({'type':'diagnostic','summary':str(data.get('message',''))[:1000],'deviceEvent':data});parser.feed(data)
        async def monitor():
            log_task=asyncio.create_task(logs())
            try:
                done,_=await asyncio.wait([log_task,draining],return_when=asyncio.FIRST_COMPLETED)
                if draining in done:
                    await draining
                    raise ConnectionError('HTTP 诊断控制通道已结束')
                await log_task
            finally:
                log_task.cancel();await asyncio.gather(log_task,return_exceptions=True)
        try:await until_stopped(c,monitor())
        finally:parser.finish()
