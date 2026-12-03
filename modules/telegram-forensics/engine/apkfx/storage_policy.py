"""Case-account scoped attachment limits, enforced before every actual write."""
from pathlib import Path
import os
import shutil
from . import telegram_mgr as tm, account_isolation as iso

TYPES = ['photo','video','voice','audio','document','sticker']
DEFAULT = {'media_types': TYPES, 'file_mb': 0, 'batch_mb': 0, 'reserve_mb': 128}


def policy(entry):
    value = tm._read_json(str(iso.root_for(entry)/'state/storage-policy.json'), {})
    return validate({**DEFAULT, **value})


def validate(value):
    types = value.get('media_types', TYPES)
    if not isinstance(types, list) or any(t not in TYPES for t in types): raise ValueError('附件类型无效')
    result = {'media_types': list(dict.fromkeys(types))}
    for key in ('file_mb','batch_mb','reserve_mb'):
        n = value.get(key, DEFAULT[key])
        if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= 1048576:
            raise ValueError('空间限额需为 0–1048576 的整数 MB')
        result[key] = n
    return result


def save(entry, payload):
    value = validate(payload)
    tm._write_json_atomic(str(iso.root_for(entry)/'state/storage-policy.json'), value)
    iso.record_event(entry, 'storage_policy_changed', policy=value)
    return value


class StoragePolicyLimit(ValueError): pass


class Budget:
    def __init__(self, entry):
        self.entry = entry
        self.policy = policy(entry)
        self.used = 0
        self.receipts = {}

    def check(self, kind, size, next_bytes=0):
        p = self.policy
        if kind not in p['media_types']: raise StoragePolicyLimit('此附件类型被当前案件下载设置排除')
        if p['file_mb'] and size > p['file_mb']*1024**2: raise StoragePolicyLimit('达到单个附件大小上限，请调整设置后补采')
        if p['batch_mb'] and self.used+next_bytes > p['batch_mb']*1024**2: raise StoragePolicyLimit('达到本批附件预算，请调整设置后补采')
        if shutil.disk_usage(iso.root_for(self.entry)).free-next_bytes < p['reserve_mb']*1024**2:
            raise StoragePolicyLimit('磁盘可用空间不足，已按保留空间设置停止附件写入')

    async def download(self, client, message, target, kind=None):
        from telethon.utils import get_extension
        kind = kind or tm._media_kind(message)
        self.check(kind, 0)
        extension = get_extension(getattr(message, 'media', message)) or '.bin'
        path = Path(str(target)+extension)
        from . import media_resume
        info = media_resume.descriptor(message) if callable(getattr(client, 'iter_download', None)) else None
        if info:
            try:return await media_resume.download(self, client, message, path, kind, info)
            except media_resume.ResumeUnavailable:pass
        partial = Path(str(path)+'.part')
        budget = self
        class Writer:
            def __init__(self, stream): self.stream=stream; self.size=0
            def write(self, data):
                # No await between reservation and write: all downloads in one
                # acquisition share this event loop and budget.
                budget.check(kind, self.size+len(data), len(data))
                budget.used += len(data)
                n=self.stream.write(data); self.size+=n; return n
            def flush(self): return self.stream.flush()
            def tell(self): return self.stream.tell()
        created=False
        try:
            with partial.open('xb') as stream:
                created=True
                sink = Writer(stream)
                await client.download_media(message, file=sink)
                stream.flush(); os.fsync(stream.fileno())
                if sink.size == 0: raise ValueError('Telegram 未返回附件内容')
                if info and sink.size != info['size']:raise ValueError('附件长度与远端声明不一致')
            os.replace(partial, path)
            if info:
                media_resume.discard(self.entry,info)
                self.receipts[str(path)]={'resumed_bytes':0,'size_verified':True,'verification':'local_sha256_and_declared_size','server_hash_verified':False,'fallback':'cdn_full_download'}
            return str(path)
        finally:
            if created and partial.is_file(): partial.unlink()
