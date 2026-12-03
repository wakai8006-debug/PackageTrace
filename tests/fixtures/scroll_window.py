"""Owned synthetic chat and fake WDA; no device or real customer data."""
import json
from pathlib import Path
import sys
import threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import tkinter as tk
from PIL import Image, ImageDraw, ImageTk

folder=Path(sys.argv[2]);folder.mkdir(parents=True,exist_ok=True)
state={'page':0,'gestures':0,'fail':False};lock=threading.Lock()
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,value,code=200):
        self.send_response(code);self.end_headers();self.wfile.write(json.dumps({'sessionId':'fixture-scroll','value':value}).encode())
    def do_GET(self):
        if self.path=='/status':self.reply({'os':{'name':'iOS','version':'synthetic'},'ready':True})
        elif self.path.endswith('/window/size'):self.reply({'width':320,'height':640})
        elif self.path=='/fixture':self.reply(dict(state))
        else:self.reply({'error':'unknown command'},404)
    def do_POST(self):
        data=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))))
        with lock:
            if self.path=='/fixture':state.update(data);self.reply(dict(state))
            elif self.path=='/session/fixture-scroll/wda/dragfromtoforduration':
                state['gestures']+=1
                if state['fail']:self.reply({'error':'fixture control disconnected'},500)
                else:state['page']=min(7,state['page']+1);self.reply(None)
            else:self.reply({'error':'unknown command'},404)
server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
(folder/'fixture.json').write_text(json.dumps({'wdaUrl':f'http://127.0.0.1:{server.server_port}'}))
root=tk.Tk();root.title('PackageTrace synthetic scroll '+sys.argv[1]);root.geometry('320x640+90+90')
root.overrideredirect(True)
canvas=tk.Canvas(root,width=320,height=640,highlightthickness=0);canvas.pack(fill='both',expand=True)
long_chat=Image.new('RGB',(320,1600),'#e2eef6');drawing=ImageDraw.Draw(long_chat)
for number,y in enumerate(range(8,1550,64)):
    x=12 if number%2 else 80
    drawing.rounded_rectangle((x,y,x+220,y+55),radius=8,fill='#ffffff' if number%2 else '#b6d5f3')
    drawing.text((x+10,y+10),f'MESSAGE {number:03} / amount {number*1237}',fill='#203547')
    drawing.text((x+10,y+30),f'Owned test text {number*7519}',fill='#203547')
tick_count=0
def tick():
    global tick_count
    tick_count+=1;page=state['page'];canvas.delete('all');canvas.configure(background='#e2eef6')
    canvas.create_rectangle(0,0,320,42,fill='#526384',outline='')
    canvas.create_text(160,20,text='SYNTHETIC CHAT '+str(tick_count),fill='white')
    if state.get('continuous'):
        offset=(7-page)*120
        canvas.frame=ImageTk.PhotoImage(long_chat.crop((0,offset,320,offset+448)))
        canvas.create_image(0,96,image=canvas.frame,anchor='nw')
        root.after(80,tick);return
    for row in range(5):
        y=95+row*94;color=['#eeeeee','#999999','#555555','#dddddd','#777777','#bbbbbb','#444444','#aaaaaa'][page]
        canvas.create_rectangle(20,y,300,y+72,fill=color,outline='')
        canvas.create_text(160,y+24,text=f'PAGE {page} / MESSAGE {page*5+row}',font=('Arial',13))
        canvas.create_text(160,y+48,text='Generated evidence fixture',font=('Arial',10))
    root.after(80,tick)
root.after(10,tick);root.after(180000,root.destroy)
try:root.mainloop()
finally:server.shutdown();server.server_close()
