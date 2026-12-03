"""Synthetic H.264 frames generated locally; no phone or downloaded media."""
from fractions import Fraction
import struct
import av
from PIL import Image


def packets(width=96, height=160, count=12, image_factory=None):
    codec=av.CodecContext.create('libx264','w')
    codec.width=width;codec.height=height;codec.pix_fmt='yuv420p';codec.time_base=Fraction(1,15)
    codec.options={'preset':'ultrafast','tune':'zerolatency','x264-params':'keyint=15:scenecut=0'}
    encoded=[]
    for index in range(count):
        image=image_factory(index) if image_factory else Image.new('RGB',(width,height),(20+index*3,100,160))
        frame=av.VideoFrame.from_image(image);frame.pts=index
        encoded.extend(codec.encode(frame))
    encoded.extend(codec.encode(None))
    first=bytes(encoded[0]);starts=[];i=0
    while i<len(first)-4:
        n=4 if first[i:i+4]==b'\0\0\0\1' else 3 if first[i:i+3]==b'\0\0\1' else 0
        if n:starts.append((i,i+n));i+=n
        else:i+=1
    config=b''.join(first[pos:starts[j+1][0] if j+1<len(starts) else len(first)] for j,(pos,nal) in enumerate(starts) if first[nal]&31 in (7,8))
    result=[struct.pack('>III',0x80000000,width,height),struct.pack('>QI',1<<62,len(config))+config]
    for index,packet in enumerate(encoded):
        raw=bytes(packet);flags=(1<<61 if packet.is_keyframe else 0)|int(index*1000000/15)
        result.append(struct.pack('>QI',flags,len(raw))+raw)
    return result
