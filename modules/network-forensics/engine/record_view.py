"""Read-only projections for the native workbench; original events are never rewritten."""
import base64
import json
from urllib.parse import urlsplit

def columns(data):
    har=data.get('har') or {};event=data.get('event') or {};params=event.get('params') or {}
    req=har.get('request') or params.get('request') or {}
    res=har.get('response') or params.get('response') or {}
    return {
        'method':req.get('method',''), 'status':res.get('status',''),
        'contentType':res.get('content',{}).get('mimeType',''),
        'requestTime':har.get('startedDateTime',''),
        'url':req.get('url') or res.get('url') or data.get('summary',''),
        'protocol':req.get('httpVersion') or res.get('protocol') or data.get('protocol',''),
        'size':data.get('bodyLength',data.get('length',res.get('content',{}).get('size',params.get('encodedDataLength',0)))),
        'duration':har.get('time'), 'pid':data.get('pid',data.get('deviceEvent',{}).get('pid','')),
        'direction':data.get('direction',('发送' if data.get('fromClient') else '接收') if 'fromClient' in data else ''),
        'context':str(data.get('context') or data.get('flowId') or params.get('requestId') or ''),
        'library':data.get('library',''), 'process':data.get('process',''),
        'source':data.get('source',''), 'destination':data.get('destination',''),
        'sourcePort':data.get('sourcePort',''), 'destinationPort':data.get('destinationPort',''),
        'remoteAddress':data.get('remoteAddress',''), 'remotePort':data.get('remotePort',''),
        'localAddress':data.get('localAddress',''), 'localPort':data.get('localPort',''),
        'connectionId':data.get('connectionId',''), 'addressStatus':data.get('addressStatus',''),
        'addressSource':data.get('addressSource',''),
        'event':event.get('method',''), 'requestId':params.get('requestId','')}

def body_bytes(data,side='response'):
    msg=(data.get('har') or {}).get(side) or {}
    if side=='request' and '_bodyBase64' in msg:
        return base64.b64decode(msg['_bodyBase64'],validate=True)
    content=msg.get('content' if side=='response' else 'postData') or {}
    text=content.get('text','') or ''
    return base64.b64decode(text,validate=True) if content.get('encoding')=='base64' else text.encode('utf-8')

def searchable(raw,query):
    """Include decoded HTTP bodies so a base64 HAR response remains searchable."""
    if query.casefold() in raw.casefold():return True
    try:
        data=json.loads(raw)
        return any(query.casefold() in body_bytes(data,side).decode('utf-8',errors='replace').casefold() for side in ('request','response'))
    except (ValueError,TypeError,AttributeError):return False

def source_group(raw):
    try:
        data=json.loads(raw);c=columns(data);url=c['url']
        return urlsplit(url).netloc if '://' in url else str(data.get('process') or data.get('library') or data.get('type',''))
    except (ValueError,TypeError):return ''

SORTS={
    'id':'id','time':'time','type':'type',
    'method':"coalesce(json_extract(data,'$.har.request.method'),json_extract(data,'$.event.params.request.method'),'')",
    'status':"coalesce(json_extract(data,'$.har.response.status'),json_extract(data,'$.event.params.response.status'),0)",
    'size':"coalesce(json_extract(data,'$.bodyLength'),json_extract(data,'$.length'),json_extract(data,'$.har.response.content.size'),0)",
    'url':"coalesce(json_extract(data,'$.har.request.url'),json_extract(data,'$.event.params.request.url'),summary)",
    'pid':"coalesce(json_extract(data,'$.pid'),json_extract(data,'$.deviceEvent.pid'),0)"}

def page(store,key,query='',offset=0,limit=100,include_excluded=False,**filters):
    store.get(key);limit=max(1,min(300,int(limit)));offset=max(0,int(offset))
    where=['1=1' if include_excluded else 'excluded=0'];args=[]
    if query:where.append('pt_contains(data,?)');args.append(str(query)[:1000])
    for field,expr in [('type','type'),('method',SORTS['method']),('pid',SORTS['pid']),('group','pt_group(data)')]:
        value=filters.get(field)
        if value not in (None,''):
            where.append(expr+'=?');args.append(int(value) if field=='pid' else str(value)[:500])
    code=filters.get('status')
    if code not in (None,''):
        value=str(code)
        if value in ('1xx','2xx','3xx','4xx','5xx'):
            where.append(SORTS['status']+' BETWEEN ? AND ?');args.extend([int(value[0])*100,int(value[0])*100+99])
        elif value.isdigit() and 100<=int(value)<=599:where.append(SORTS['status']+'=?');args.append(int(value))
        else:raise ValueError('状态码筛选无效')
    if filters.get('event'):
        where.append("json_extract(data,'$.event.method') GLOB ?");args.append(str(filters['event'])[:120])
    for field,expr in [('url',SORTS['url']),('contentType',"json_extract(data,'$.har.response.content.mimeType')"),('protocol',"json_extract(data,'$.protocol')"),('source',"json_extract(data,'$.source')"),('destination',"json_extract(data,'$.destination')"),('context',"coalesce(json_extract(data,'$.context'),json_extract(data,'$.flowId'),'')"),('flowDirection',"json_extract(data,'$.direction')")]:
        if filters.get(field):where.append(expr+' GLOB ?');args.append(str(filters[field])[:500])
    if filters.get('urlExact'):where.append(SORTS['url']+'=?');args.append(str(filters['urlExact'])[:8192])
    sort=filters.get('sort','id');direction=filters.get('direction','desc')
    if sort not in SORTS or direction not in ('asc','desc'):raise ValueError('排序字段或方向无效')
    clause=' AND '.join(where)
    predicate=None
    if filters.get('advanced'):
        from advanced_filter import DisplayFilter
        predicate=DisplayFilter(filters['advanced']);clause+=' AND pt_advanced(data)'
    with store.db(key) as db:
        db.create_function('pt_contains',2,searchable,deterministic=True)
        db.create_function('pt_group',1,source_group,deterministic=True)
        if predicate:db.create_function('pt_advanced',1,predicate,deterministic=True)
        try:
            total=db.execute('SELECT count(*) FROM records WHERE '+clause,args).fetchone()[0]
            result=[dict(r) for r in db.execute('SELECT * FROM records WHERE '+clause+' ORDER BY '+SORTS[sort]+' '+direction+', id '+direction+' LIMIT ? OFFSET ?',args+[limit,offset])]
        except Exception:
            if predicate and predicate.error:raise ValueError(predicate.error) from None
            raise
    for r in result:
        data=json.loads(r['data']);r['columns']=columns(data)
        if filters.get('compact'):del r['data']
        else:r['data']=data
    return {'items':result,'total':total,'offset':offset,'limit':limit}
