"""Account-owned, hash-checked download checkpoints, outside sealed batches."""
import asyncio
import hashlib
import json
import os
from pathlib import Path

from telethon import errors, utils
from telethon.tl import types
from telethon.client.downloads import _CdnRedirect
from . import account_isolation as iso, telegram_mgr as tm
from .process_lock import ProcessMutex

CHUNK = 512 * 1024
class ResumeUnavailable(Exception): pass


def descriptor(message):
    media = getattr(message, 'media', message)
    obj = getattr(media, 'document', None) or getattr(media, 'photo', None) or media
    if isinstance(obj, types.Document):
        size = obj.size
    elif isinstance(obj, types.Photo) and obj.sizes and isinstance(obj.sizes[-1], (types.PhotoSize, types.PhotoSizeProgressive)):
        size = getattr(obj.sizes[-1], 'size', None) or max(obj.sizes[-1].sizes)
    else:
        return None  # Inline/cached photos and unusual media use Telethon's normal decoder.
    dc, location = utils.get_input_location(obj)
    identity = [type(location).__name__, obj.id, obj.access_hash, dc, location.thumb_size, size]
    return {'location': location, 'size': int(size), 'dc': dc,
            'identity': hashlib.sha256(json.dumps(identity).encode()).hexdigest()}


def root_for(entry):
    root = iso.owned_file(entry, iso.root_for(entry)/'state/media-resume')
    root.mkdir(parents=True, exist_ok=True)
    return root


async def download(budget, client, message, path, kind, info):
    entry = budget.entry
    root = root_for(entry)
    key = info['identity']
    partial = iso.owned_file(entry, root/(key+'.part'))
    checkpoint = iso.owned_file(entry, root/(key+'.json'))
    lease = ProcessMutex(root/(key+'.lock'))
    while not lease.acquire(False):
        await asyncio.sleep(.1)
    size = info['size']
    row = {'schema': 1, 'account_id': entry['account_id'], 'case_id': entry['case_id'],
           'identity': key, 'size': size, 'chunks': [], 'state': 'downloading'}
    offset = 0
    validated = False
    try:
        if path.exists(): raise ValueError('附件目标已存在，拒绝覆盖')
        previous = tm._read_json(str(checkpoint), {})
        if previous:
            if any(previous.get(k) != row[k] for k in ('schema','account_id','case_id','identity','size')):
                raise ValueError('附件续传记录归属或内容标识不一致')
            # Only a verified contiguous prefix is reusable; an uncommitted tail
            # or locally damaged chunk is fetched again, never silently accepted.
            with partial.open('rb') if partial.exists() else open(os.devnull,'rb') as stream:
                for chunk in previous.get('chunks', []):
                    length = chunk.get('bytes', 0)
                    if not isinstance(length, int) or length <= 0 or length > CHUNK or offset+length > size: break
                    if length != CHUNK and offset+length != size: break
                    data = stream.read(length)
                    if len(data) != length or hashlib.sha256(data).hexdigest() != chunk.get('sha256'): break
                    row['chunks'].append(chunk); offset += length
        validated = True
        budget.check(kind, size, offset)
        budget.used += offset
        resumed = offset
        with partial.open('r+b' if partial.exists() else 'x+b') as stream:
            stream.truncate(offset); stream.seek(offset)
            refreshes = 0
            while offset < size:
                iterator = client.iter_download(info['location'], offset=offset, request_size=CHUNK,
                    chunk_size=CHUNK, file_size=size, dc_id=info['dc'])
                try:
                    async for data in iterator:
                        if not data: break
                        length = len(data)
                        if offset+length > size or (length != CHUNK and offset+length != size):
                            raise ValueError('附件分块长度与远端声明不符')
                        budget.check(kind, offset+length, length)
                        budget.used += length
                        stream.write(data); stream.flush(); os.fsync(stream.fileno())
                        offset += length
                        row['chunks'].append({'bytes': length, 'sha256': hashlib.sha256(data).hexdigest()})
                        row.update(saved_bytes=offset, updated_at=tm._now(), state='downloading')
                        tm._write_json_atomic(str(checkpoint), row)
                    if offset != size: raise ConnectionError('附件流提前结束，已保留校验通过的分块')
                except (errors.FileReferenceExpiredError, errors.FileReferenceInvalidError, errors.FilerefUpgradeNeededError):
                    if refreshes >= 1 or not getattr(message,'id',None): raise
                    peer = getattr(message,'input_chat',None) or getattr(message,'peer_id',None)
                    if peer is None: raise
                    fresh = await client.get_messages(peer, ids=message.id)
                    fresh_info = descriptor(fresh) if fresh else None
                    if not fresh_info or fresh_info['identity'] != key:
                        raise ValueError('附件已变更或消息已不可访问，不能将旧分块拼入新文件')
                    info = fresh_info; refreshes += 1
                except _CdnRedirect as exc:
                    # CDN encryption is handled by Telethon.download_media.
                    # Do not mix raw CDN chunks into a verified plaintext prefix.
                    raise ResumeUnavailable('CDN 附件改用普通完整下载，本次不复用分块') from exc
                finally:
                    close = getattr(iterator,'close',None) or getattr(iterator,'aclose',None)
                    if close: await close()
        if size <= 0: raise ValueError('Telegram 未返回附件内容')
        # Same account filesystem: atomic move avoids a second full-size copy.
        os.replace(partial, path)
        checkpoint.unlink(missing_ok=True)
        budget.receipts[str(path)] = {'resumed_bytes': resumed, 'size_verified': True,
            'verification': 'local_chunk_sha256_and_declared_size', 'server_hash_verified': False}
        return str(path)
    except BaseException as exc:
        row.update(saved_bytes=offset, updated_at=tm._now(), state='paused', error=type(exc).__name__)
        try:
            if validated: tm._write_json_atomic(str(checkpoint), row)
        except OSError: pass  # Existing durable checkpoint remains usable on disk-full.
        raise
    finally:
        lease.release()


def summary(entry):
    root = iso.root_for(entry)/'state/media-resume'
    rows = []
    for path in root.glob('*.json'):
        row = tm._read_json(str(iso.owned_file(entry,path)), {})
        if row.get('account_id') == entry['account_id'] and row.get('case_id') == entry['case_id']:
            rows.append({k:row.get(k) for k in ('size','saved_bytes','state','updated_at','error')})
    return {'files':len(rows),'saved_bytes':sum(r.get('saved_bytes') or 0 for r in rows),
            'total_bytes':sum(r.get('size') or 0 for r in rows), 'items':rows[:30]}


def discard(entry, info):
    root=root_for(entry);key=info['identity'];lease=ProcessMutex(root/(key+'.lock'))
    if not lease.acquire(False):return
    try:
        for suffix in ('.json','.part'):iso.owned_file(entry,root/(key+suffix)).unlink(missing_ok=True)
    finally:lease.release()
