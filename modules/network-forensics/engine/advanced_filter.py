"""Bounded display predicates. Never change the acquisition scope or evidence."""
import fnmatch
import json
import time
import regex

FIELDS = {'url','method','status','pid','type','summary','library','context','direction',
          'protocol','source','destination','sourcePort','destinationPort','remoteAddress',
          'remotePort','connectionId','requestBody','responseBody','body','contentType'}
NUMERIC = {'status','pid','sourcePort','destinationPort','remotePort'}
OPS = {'contains','not_contains','equals','not_equals','glob','regex','not_regex','gt','gte','lt','lte'}

class DisplayFilter:
    def __init__(self, spec):
        if isinstance(spec,str):
            if len(spec)>16384:raise ValueError('组合筛选过长')
            try:spec=json.loads(spec)
            except ValueError:raise ValueError('组合筛选格式无效')
        if not isinstance(spec,dict) or spec.get('mode','all') not in ('all','any'):
            raise ValueError('请选择全部满足或任一满足')
        rules=spec.get('rules',[])
        if not isinstance(rules,list) or len(rules)>12:raise ValueError('最多添加 12 个筛选条件')
        self.mode=spec.get('mode','all');self.rules=[];self.error='';self.deadline=time.monotonic()+4
        for rule in rules:
            if not isinstance(rule,dict):raise ValueError('筛选条件无效')
            field,op,value=rule.get('field'),rule.get('op'),rule.get('value')
            if field not in FIELDS or op not in OPS or not isinstance(value,str):raise ValueError('筛选字段或运算符无效')
            if not value or len(value)>500:raise ValueError('每个筛选值须为 1–500 个字符')
            case=rule.get('caseSensitive',False)
            if not isinstance(case,bool):raise ValueError('大小写选项无效')
            compiled=None
            if op in ('regex','not_regex'):
                if len(value)>256:raise ValueError('正则表达式上限 256 个字符')
                try:compiled=regex.compile(value,0 if case else regex.IGNORECASE)
                except regex.error as ex:raise ValueError('正则表达式无效：'+str(ex))
            if op in ('gt','gte','lt','lte'):
                if field not in NUMERIC or not value.isascii() or not value.isdigit():raise ValueError('大小比较仅支持 PID、状态码或端口的非负整数')
            self.rules.append((field,op,value,case,compiled))

    def __call__(self, raw):
        # SQLite wraps callback exceptions; retain the actionable cause for the API.
        try:return self.matches(raw)
        except Exception as ex:
            self.error='筛选耗时过长，请缩小范围或简化正则' if isinstance(ex,TimeoutError) else str(ex)
            raise

    def matches(self,raw):
        if time.monotonic()>self.deadline:raise TimeoutError()
        if not self.rules:return True
        from record_view import columns,body_bytes
        data=json.loads(raw);values=columns(data)
        values.update(type=data.get('type',''),summary=data.get('summary',''),contentType=(data.get('har') or {}).get('response',{}).get('content',{}).get('mimeType',''))
        def check(rule):
            field,op,expected,case,compiled=rule
            if field in ('requestBody','responseBody','body'):
                sides=('request','response') if field=='body' else ('request' if field=='requestBody' else 'response',)
                value='\n'.join(body_bytes(data,side).decode('utf-8',errors='replace') for side in sides)
            else:value=str(values.get(field,'') if values.get(field) is not None else '')
            if compiled:
                found=compiled.search(value,timeout=min(.025,max(.001,self.deadline-time.monotonic()))) is not None
                return not found if op=='not_regex' else found
            if op in ('gt','gte','lt','lte'):
                try:a,b=int(value),int(expected)
                except ValueError:return False
                return {'gt':a>b,'gte':a>=b,'lt':a<b,'lte':a<=b}[op]
            if not case:value,expected=value.casefold(),expected.casefold()
            if op=='contains':return expected in value
            if op=='not_contains':return expected not in value
            if op=='equals':return value==expected
            if op=='not_equals':return value!=expected
            return fnmatch.fnmatchcase(value,expected)
        return (all if self.mode=='all' else any)(check(rule) for rule in self.rules)
