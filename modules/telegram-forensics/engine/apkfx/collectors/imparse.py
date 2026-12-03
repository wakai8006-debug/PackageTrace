"""Bounded Android backup reader for TG intake; no unrelated server collectors."""
import io
import os
import tarfile
import tempfile
import zlib


def unpack_ab(ab_path, dest):
    limit = 2 * 1024**3
    with open(ab_path, 'rb') as source, tempfile.TemporaryFile() as expanded:
        if source.readline(64) != b'ANDROID BACKUP\n': return None
        source.readline(16)
        compressed = source.readline(16).strip() == b'1'
        if source.readline(64).strip() != b'none':
            raise ValueError('此备份已加密，请先提供解密后的备份。')
        dec = zlib.decompressobj() if compressed else None
        total = 0
        while data := source.read(1024 * 1024):
            while data:
                chunk = dec.decompress(data, min(1024 * 1024, limit - total + 1)) if dec else data
                total += len(chunk)
                if total > limit: raise ValueError('备份展开内容超过 2 GB 上限')
                expanded.write(chunk)
                data = dec.unconsumed_tail if dec else b''
        if dec and not dec.eof: raise ValueError('备份压缩数据不完整')
        expanded.seek(0)
        with tarfile.open(fileobj=expanded) as archive:
            count = 0; size = 0
            for member in archive:
                count += 1; size += member.size
                if count > 50000 or size > limit: raise ValueError('备份条目超过上限')
                if not (member.isfile() or member.isdir()): raise ValueError('备份包含链接或特殊文件')
                archive.extract(member, dest, filter='data')
    return dest
