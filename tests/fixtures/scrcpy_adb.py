"""Test-only ADB stand-in for a synthetic scrcpy device. Never touches a phone.

Build as .test-data/fake-adb/adb.exe and place mirror-clips.json beside it.
The actual module is configured to this path only in an isolated test workspace.
"""
import json
from pathlib import Path
import socket
import struct
import sys
import threading
import time

root = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
args = sys.argv[1:]
if args[:1] == ['-L'] and args[2:] == ['server', 'nodaemon']:
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',int(args[1].split(':')[-1]))); listener.listen()
        while True:
            client,_ = listener.accept()
            with client:
                if client.recv(64) == b'000chost:version': client.sendall(b'OKAY00040029')
if args[:1] == ['-H']:
    if args[1] != '127.0.0.1' or args[2] != '-P' or args[3] == '5037': sys.exit(1)
    args = args[4:]
if args[:1] == ['-s']:
    if args[1] != 'MIRROR-FIXTURE': sys.exit(1)
    args = args[2:]

def log(data):
    with (root / 'received.jsonl').open('a', encoding='utf-8') as out: out.write(json.dumps(data,ensure_ascii=False)+'\n')

def exact(sock, n):
    data = bytearray()
    while len(data) < n:
        part = sock.recv(n-len(data))
        if not part: raise EOFError()
        data.extend(part)
    return bytes(data)

if args[:1] == ['devices']:
    print('List of devices attached\nMIRROR-FIXTURE\tdevice product:fixture model:Synthetic_Test_Device transport_id:1')
elif args[:2] == ['forward', 'tcp:0']:
    scid=args[2].split('_')[-1]
    with socket.socket() as sock: sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    (root/(scid+'.port')).write_text(str(port));print(port)
elif args[:1] == ['shell'] and 'com.genymobile.scrcpy.Server' in args:
    scid=next(a[5:] for a in args if a.startswith('scid='));port=int((root/(scid+'.port')).read_text())
    clips=json.loads((root/'mirror-clips.json').read_text());orientation=[0];stopped=threading.Event()
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',port));listener.listen(2);listener.settimeout(20)
        video,_=listener.accept()
        with video:
            video.sendall(b'\0');control,_=listener.accept()
            with control:
                def input_loop():
                    try:
                        while not stopped.is_set():
                            kind=exact(control,1)[0]
                            if kind==0:
                                action,key,repeat,meta=struct.unpack('>BIII',exact(control,13));log({'type':'key','action':action,'key':key})
                            elif kind==2:
                                fields=struct.unpack('>BQiiHHHII',exact(control,31));log({'type':'touch','action':fields[0],'x':fields[2],'y':fields[3],'width':fields[4],'height':fields[5]})
                            elif kind==3: log({'type':'scroll','bytes':exact(control,20).hex()})
                            elif kind==9:
                                seq,paste,length=struct.unpack('>QBI',exact(control,13));log({'type':'text','text':exact(control,length).decode()})
                            elif kind==10: log({'type':'displayPower','on':bool(exact(control,1)[0])})
                            elif kind==11: orientation[0]=1-orientation[0];log({'type':'rotate'})
                            else: raise ValueError('Unsupported fixture control type '+str(kind))
                    except (EOFError,OSError): pass
                    finally: stopped.set()
                threading.Thread(target=input_loop,daemon=True).start()
                video.sendall(b'Synthetic Test Device'.ljust(64,b'\0')+b'h264')
                current=-1;index=0
                try:
                    while not stopped.is_set():
                        clip=clips[orientation[0]]
                        if current!=orientation[0]:
                            current=orientation[0];index=0
                            video.sendall(struct.pack('>III',0x80000000,clip['width'],clip['height']))
                            config=bytes(clip['config']);video.sendall(struct.pack('>QI',1<<62,len(config))+config)
                        frame=clip['chunks'][index%len(clip['chunks'])];index+=1;data=bytes(frame['data'])
                        flags=(1<<61) if frame['type']=='key' else 0
                        video.sendall(struct.pack('>QI',flags|(index*66666),len(data))+data);stopped.wait(.07)
                except OSError: pass
                finally: stopped.set()
elif args[:1] == ['push'] or args[:2] == ['forward','--remove'] or args[:2] == ['shell','rm']:
    pass
elif args == ['version']: print('PackageTrace synthetic ADB fixture (no device access)')
else:
    print('Unsupported test operation',file=sys.stderr);sys.exit(1)
