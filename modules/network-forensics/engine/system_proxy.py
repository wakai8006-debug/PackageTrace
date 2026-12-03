"""Current-user WinINet proxy changes, explicitly requested and reversibly journalled."""
import ctypes,json,os
from pathlib import Path
from storage import atomic_json,utc
KEY=r'Software\Microsoft\Windows\CurrentVersion\Internet Settings'
NAMES=['ProxyEnable','ProxyServer','ProxyOverride','AutoConfigURL']

def read():
    import winreg
    result={}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,KEY,0,winreg.KEY_READ) as k:
        for name in NAMES:
            try:value,kind=winreg.QueryValueEx(k,name);result[name]={'value':value,'kind':kind}
            except FileNotFoundError:result[name]=None
    return result

def write(values):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,KEY,0,winreg.KEY_SET_VALUE) as k:
        for name,value in values.items():
            if value is None:
                try:winreg.DeleteValue(k,name)
                except FileNotFoundError:pass
            else:winreg.SetValueEx(k,name,0,value['kind'],value['value'])
    notify=ctypes.windll.wininet.InternetSetOptionW;notify.argtypes=[ctypes.c_void_p,ctypes.c_uint32,ctypes.c_void_p,ctypes.c_uint32]
    notify(None,39,None,0);notify(None,37,None,0)

def status(root):
    path=Path(root)/'system-proxy.json'
    return json.loads(path.read_text('utf-8')) if path.exists() else {'active':False}

def apply(root,key,port):
    if status(root).get('active'):raise ValueError('请先恢复上一份系统代理设置')
    previous=read();desired={'ProxyEnable':{'value':1,'kind':4},'ProxyServer':{'value':f'127.0.0.1:{int(port)}','kind':1},'ProxyOverride':{'value':'<-loopback>','kind':1},'AutoConfigURL':None}
    report={'active':True,'session':key,'before':previous,'applied':desired,'time':utc()}
    atomic_json(Path(root)/'system-proxy.json',report)
    try:write(desired)
    except BaseException:
        write(previous);report['active']=False;atomic_json(Path(root)/'system-proxy.json',report);raise
    return report

def restore(root):
    report=status(root)
    if not report.get('active'):return report
    if read()!=report['applied']:
        report['conflict']=True;atomic_json(Path(root)/'system-proxy.json',report)
        raise ValueError('系统代理已被其它程序修改，未覆盖新设置。请在 Windows 网络代理设置中核对；原配置已保存在模块目录。')
    write(report['before']);report.update(active=False,restoredAt=utc(),conflict=False);atomic_json(Path(root)/'system-proxy.json',report);return report
