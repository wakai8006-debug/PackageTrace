"""Project saved Web Inspector events into requests, including redirect hops."""
import json

def network(store,key,offset=0,limit=100):
    store.get(key);items=[];active={}
    with store.db(key) as db:
        rows=db.execute("SELECT id,data FROM records WHERE type='inspector-event' AND json_extract(data,'$.event.method') GLOB 'Network.*' ORDER BY id")
        for row in rows:
            event=json.loads(row['data']).get('event') or {};p=event.get('params') or {};method=event.get('method');rid=str(p.get('requestId',''))
            if not rid:continue
            entry=active.get(rid)
            if method=='Network.requestWillBeSent':
                if p.get('redirectResponse') and entry:
                    entry['response']=p['redirectResponse'];entry['state']='redirect'
                entry={'requestId':rid,'recordId':row['id'],'request':p.get('request') or {},'response':{},'state':'pending','timestamp':p.get('timestamp'),'end':None}
                items.append(entry);active[rid]=entry
            elif method=='Network.responseReceived':
                if not entry:
                    entry={'requestId':rid,'recordId':row['id'],'request':{},'response':{},'state':'partial','timestamp':None,'end':None};items.append(entry);active[rid]=entry
                entry['response']=p.get('response') or {}
            elif entry and method in ('Network.loadingFinished','Network.loadingFailed'):
                entry['end']=p.get('timestamp');entry['state']='failed' if method.endswith('Failed') else 'finished'
                entry['error']=p.get('errorText','');entry['encodedSize']=p.get('encodedDataLength')
    items.reverse();offset=max(0,int(offset));limit=max(1,min(100,int(limit)))
    return {'items':items[offset:offset+limit],'total':len(items),'offset':offset,'limit':limit}
