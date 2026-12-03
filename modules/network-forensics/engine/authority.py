"""A unique authority per module workspace. Private material is DPAPI protected."""
import ctypes
from ctypes import wintypes
import datetime as dt
import os
from pathlib import Path
import uuid

def protect(data,decrypt=False):
    if os.name!='nt':raise RuntimeError('证书私钥保护需要 Windows 当前用户 DPAPI')
    class Blob(ctypes.Structure): _fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]
    buf=(ctypes.c_ubyte*len(data)).from_buffer_copy(data); source=Blob(len(data),buf);out=Blob()
    crypt=ctypes.windll.crypt32
    if decrypt:ok=crypt.CryptUnprotectData(ctypes.byref(source),None,None,None,None,1,ctypes.byref(out))
    else:ok=crypt.CryptProtectData(ctypes.byref(source),'PackageTrace Network CA',None,None,None,1,ctypes.byref(out))
    if not ok:raise ctypes.WinError()
    try:return ctypes.string_at(out.data,out.size)
    finally:
        ctypes.windll.kernel32.LocalFree.argtypes=[ctypes.c_void_p]
        ctypes.windll.kernel32.LocalFree(out.data)

def ensure(root):
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import serialization,hashes
    from cryptography.hazmat.primitives.asymmetric import rsa
    folder=Path(root)/'authority';folder.mkdir(exist_ok=True)
    secret=folder/'private.dpapi'; public=folder/'certificate.pem'
    if secret.exists() and public.exists():return public
    if secret.exists() or public.exists():raise ValueError('证书文件不完整，请备份并检查 authority 目录，不能自动覆盖现有私钥。')
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    now=dt.datetime.now(dt.timezone.utc)
    name=x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME,'PackageTrace'),x509.NameAttribute(NameOID.COMMON_NAME,'PackageTrace Capture '+uuid.uuid4().hex[:12])])
    cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now-dt.timedelta(minutes=5)).not_valid_after(now+dt.timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True)
        .add_extension(x509.KeyUsage(False,False,False,False,False,True,True,False,False),critical=True).sign(key,hashes.SHA256()))
    secret.write_bytes(protect(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())))
    public.write_bytes(cert.public_bytes(serialization.Encoding.PEM));return public

def activate(root,target):
    public=ensure(root); target=Path(target);target.mkdir(parents=True,exist_ok=True)
    file=target/'mitmproxy-ca.pem'
    file.write_bytes(protect((public.parent/'private.dpapi').read_bytes(),True)+public.read_bytes())
    return file
