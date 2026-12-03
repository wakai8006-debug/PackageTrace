"""Real module API and conversation engine, entirely synthetic phone transport."""
from pathlib import Path
import asyncio
import queue
import struct
import sys
import threading
import time
import uuid
from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'modules/mobile-forensics/engine'),str(ROOT/'sdk/python_runtime'),str(ROOT/'tests')]
from mobile import Engine, now
from mirror import Mirror
from video_capture import VideoFrames, KEY, PTS_MASK
from video_fixture import packets
from service_host import run
import main


def picture(index):
    image=Image.new('RGB',(360,800),'#f3f4f8');d=ImageDraw.Draw(image)
    font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',16)
    small=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',12)
    d.rectangle((0,0,360,93),fill='white');d.text((15,16),'10:30    SYNTHETIC TEST',font=small,fill='#6e7789')
    d.text((20,53),'‹    测试客服 · 合成聊天',font=font,fill='#233451')
    d.text((96,118),'以下内容仅为测试数据',font=small,fill='#8893a5')
    for y,text,left,color in [(165,'如何查看之前的订单？',115,'#dde8fc'),(242,'这是测试消息，不是真实聊天。',15,'white'),
                              (335,'请提供订单编号。',15,'white'),(423,'测试编号：CASE-001',106,'#dde8fc'),(524,'这条重复消息也应保留。',15,'white'),(610,'这条重复消息也应保留。',15,'white')]:
        width=230 if left==15 else 235
        d.rounded_rectangle((left,y,left+width,y+56),radius=9,fill=color)
        d.text((left+10,y+18),text,font=small,fill='#354867')
    d.rectangle((0,740,360,800),fill='white');d.rounded_rectangle((16,755,305,786),radius=6,outline='#d3d9e5')
    d.text((320,761),'+',font=font,fill='#70809b')
    return image


CLIP=packets(360,800,count=12,image_factory=picture)

class Adb:
    binary='SYNTHETIC-NO-DEVICE'
    def require(self,serial):
        if serial!='CHAT-FIXTURE':raise ValueError('仅允许合成设备')
        return self.devices()[0]
    def devices(self,**kwargs):return [{'serial':'CHAT-FIXTURE','state':'device','model':'合成测试 · 非真实手机','connection':'private'}]
    def run(self,serial,*args,**kwargs):
        self.require(serial)
        if args==('shell','getprop'):return '[ro.product.model]: [Synthetic handset]\n[ro.product.manufacturer]: [Fixture vendor]\n[ro.build.version.release]: [12]\n'
        raise ValueError('仅允许合成型号读取')
    def close(self):pass


class Source:
    def __init__(self,options):
        self.id=uuid.uuid4().hex;self.serial='CHAT-FIXTURE';self.quality=options.get('quality',1280)
        self.read_only=options.get('readOnly',False);self.capture_users=0;self.claimed=False
        self.claim_lock=threading.Lock();self.stop_event=threading.Event();self.cleaned=threading.Event()
        self.video_frames=VideoFrames();self.started=now();self.thread=threading.Thread(target=self.produce,daemon=True);self.thread.start()
    def produce(self):
        self.video_frames.feed(CLIP[0]);self.video_frames.feed(CLIP[1]);index=0
        try:
            while not self.stop_event.wait(1/15):
                raw=CLIP[2+index%12];flags,size=struct.unpack('>QI',raw[:12])
                self.video_frames.feed(struct.pack('>QI',(flags & KEY)|int(index*1000000/15),size)+raw[12:]);index+=1
        finally:self.video_frames.close();self.cleaned.set()
    def info(self,blocked=False):
        return {'id':self.id,'serial':self.serial,'deviceName':'合成测试聊天','state':'stopped' if self.stop_event.is_set() else 'live',
                'width':360,'height':800,'quality':self.quality,'readOnly':self.read_only,'controlBlocked':blocked,
                'captureActive':self.capture_users>0,'startedAt':self.started,'message':'合成画面'}
    def claim(self):
        with self.claim_lock:
            if self.claimed:raise ValueError('已有播放器')
            self.claimed=True
    async def stream(self):
        subscriber=self.video_frames.subscribe()
        try:
            yield b'h264'
            while True:
                try:packet=subscriber.get(0)
                except queue.Empty:await asyncio.sleep(.015);continue
                if packet is None:return
                yield packet
        finally:
            self.video_frames.unsubscribe(subscriber)
            with self.claim_lock:
                self.claimed=False
                if not self.capture_users:self.stop()
    def stop(self):self.stop_event.set()
    def send(self,event):pass
    def release_touch(self):pass


class SyntheticMirror(Mirror):
    def start(self,options):
        with self.engine.lock:
            self.engine.adb.require(options.get('serial'))
            self.session=Source(options);return self.status()


def factory(root):
    engine=Engine(root,Adb());main.Engine=lambda root:engine;main.Mirror=SyntheticMirror
    opened_folders=[]
    main.os.startfile=lambda path,operation:opened_folders.append({'path':path,'operation':operation})
    app,shutdown=main.factory(root)
    @app.get('/fixture/opened-folders')
    def opened():return opened_folders
    @app.post('/fixture/disconnect')
    def disconnect():engine.capture.session.stop();return {'ok':True}
    return app,shutdown


if __name__=='__main__':run(factory,'mobile.forensics',str(ROOT/'modules/mobile-forensics/ui'))
