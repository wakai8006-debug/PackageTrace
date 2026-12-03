"""Windows DPAPI storage, scoped to the current Windows user."""
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import os
import uuid


class Blob(ctypes.Structure):
    _fields_=[('length',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]


def crypt(raw, decrypt=False):
    if os.name!='nt': raise RuntimeError('此凭据存储仅支持 Windows')
    buffer=ctypes.create_string_buffer(raw); source=Blob(len(raw),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)));target=Blob()
    library=ctypes.WinDLL('crypt32',use_last_error=True)
    fn=library.CryptUnprotectData if decrypt else library.CryptProtectData
    fn.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    fn.restype=wintypes.BOOL
    if not fn(ctypes.byref(source),None,None,None,None,1,ctypes.byref(target)): raise ctypes.WinError(ctypes.get_last_error())
    kernel=ctypes.WinDLL('kernel32');kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
    try:return ctypes.string_at(target.data,target.length)
    finally:kernel.LocalFree(target.data)


def read(path):
    path=Path(path)
    return json.loads(crypt(path.read_bytes(),True)) if path.exists() else {}


def write(path, value):
    path=Path(path);temp=path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
    temp.write_bytes(crypt(json.dumps(value).encode('utf-8')));os.replace(temp,path)
