"""Read-only Telegram Desktop HTML/JSON intake into isolated offline archives.

Messages are normalized for the existing analysis/index APIs. Exported source
documents are preserved; attachments may remain explicitly registered references.
No Telegram client, credentials, scripts or exported HTML are executed here.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from urllib.parse import unquote, urlsplit
import uuid

from fastapi import Body, HTTPException
from . import telegram_mgr as tm, account_isolation as iso

MAX_DOCUMENT_BYTES = 512 * 1024 * 1024
MAX_DOCUMENTS = 20000
MEDIA_DIRS = {'photos', 'video_files', 'voice_messages', 'round_video_messages',
              'files', 'stickers', 'animations', 'css', 'js', 'images', 'profile_pictures'}
NOTE = '仅包含所选官方导出文件已有内容；不证明远端聊天完整，也不恢复已删除或未导出的内容。'


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _peer(value):
    text = str(value or '')
    match = re.fullmatch(r'(user|chat|channel)?(-?\d+)', text)
    if not match:
        return 0
    kind, number = match.groups()
    number = int(number)
    return -1000000000000 - number if kind == 'channel' else -number if kind == 'chat' else number


def _date(value, unix=None):
    if unix not in (None, ''):
        try:
            return datetime.fromtimestamp(float(unix), timezone.utc).isoformat()
        except (ValueError, OverflowError, OSError):
            pass
    # Preserve exported wall-clock values when there is no known time zone.
    text = str(value or '').strip()
    if not text:
        return ''
    for fmt in ('%d.%m.%Y %H:%M:%S %Z%z', '%d.%m.%Y %H:%M:%S %z',
                '%d.%m.%Y %H:%M:%S', '%Y-%m-%dT%H:%M:%S'):
        try:
            return datetime.strptime(text, fmt).isoformat()
        except ValueError:
            pass
    return text


def _text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return ''.join(_text(item) for item in value)
    if isinstance(value, dict):
        return _text(value.get('text', ''))
    return ''


def _root(value):
    text = str(value or '').strip()
    if not text:
        raise ValueError('请选择官方导出文件夹')
    path = Path(text).expanduser().resolve(strict=True)
    if not path.is_dir():
        raise ValueError('请选择文件夹，而不是单个文件')
    return path


def _local(root, relative, parent=None):
    """Resolve exported relative references; never follow links outside the root."""
    text = unquote(str(relative or '')).replace('\\', '/')
    parts = urlsplit(text)
    if not text or parts.scheme or parts.netloc or text.startswith('/') or ':' in text or '\x00' in text:
        raise ValueError('附件路径不是导出目录内的相对路径')
    path = ((parent or root) / parts.path).resolve()
    if not path.is_relative_to(root):
        raise ValueError('附件路径超出所选导出目录')
    return path


def _discover(root):
    json_files, html_files = [], []
    for folder, dirs, files in os.walk(root, followlinks=False):
        current = Path(folder)
        dirs[:] = [d for d in dirs if d.lower() not in MEDIA_DIRS and not d.startswith('.')
                   and not (current / d).is_symlink()
                   and (current / d).resolve().is_relative_to(root)]
        for name in sorted(files):
            path = current / name
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                continue
            if name.lower().endswith('.json'):
                json_files.append(path)
            elif re.fullmatch(r'messages\d*\.html?', name, re.I):
                html_files.append(path)
            if len(json_files) + len(html_files) > MAX_DOCUMENTS:
                raise ValueError('目录内文档过多，请选择单个 Telegram 导出文件夹')
    return sorted(json_files), sorted(html_files, key=lambda p: (str(p.parent), _int(re.sub(r'\D', '', p.stem), 1)))


def _json(path):
    if path.stat().st_size > MAX_DOCUMENT_BYTES:
        raise ValueError(f'{path.name} 超过本版单文档 512 MiB 上限，请分会话导出后导入')
    try:
        with path.open('r', encoding='utf-8-sig') as fh:
            data = json.load(fh)
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise ValueError(f'JSON 文件无法解析：{path.name}，请检查导出是否完成') from exc
    return data


def _chats(data):
    if not isinstance(data, dict):
        return None
    if isinstance(data.get('messages'), list) and ('type' in data or 'name' in data):
        return [data]
    if isinstance(data.get('chats'), dict) and isinstance(data['chats'].get('list'), list):
        left = data.get('left_chats') or {}
        return data['chats']['list'] + (left.get('list', []) if isinstance(left, dict) else [])
    if isinstance(data.get('chats'), list):
        return data['chats']
    if 'personal_information' in data:
        return []
    return None


class Node:
    def __init__(self, tag='', attrs=None, parent=None):
        self.tag, self.attrs, self.parent, self.children = tag, dict(attrs or []), parent, []

    @property
    def classes(self):
        return set(self.attrs.get('class', '').split())

    def all(self, cls=None, tag=None):
        for child in self.children:
            if isinstance(child, Node):
                if (cls is None or cls in child.classes) and (tag is None or child.tag == tag):
                    yield child
                yield from child.all(cls, tag)

    def first(self, cls):
        return next(self.all(cls), None)

    def text(self):
        if self.tag in ('script', 'style'):
            return ''
        if self.tag == 'br':
            return '\n'
        return ''.join(c.text() if isinstance(c, Node) else c for c in self.children)


class ExportHTML(HTMLParser):
    VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = self.current = Node()

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs, self.current)
        self.current.children.append(node)
        if tag not in self.VOID:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        node = self.current
        while node.parent:
            if node.tag == tag:
                self.current = node.parent
                return
            node = node.parent

    def handle_data(self, data):
        self.current.children.append(data)


def _html(path):
    if path.stat().st_size > MAX_DOCUMENT_BYTES:
        raise ValueError(f'{path.name} 超过本版单文档 512 MiB 上限')
    parser = ExportHTML()
    with path.open(encoding='utf-8-sig') as fh:
        for chunk in iter(lambda: fh.read(65536), ''):
            parser.feed(chunk)
    parser.close()
    return parser.root


def inspect_directory(directory, format='auto'):
    if format not in ('auto', 'json', 'html'):
        raise ValueError('导出格式需为自动、JSON 或 HTML')
    root = _root(directory)
    json_files, html_files = _discover(root)
    docs, summaries, me, warnings = [], [], {}, []
    if format != 'html':
        for path in json_files:
            # Official documents are result.json or named export JSON files;
            # animation and arbitrary attachment JSON files are not intakes.
            try:
                data = _json(path)
            except ValueError:
                if path.name.lower() == 'result.json' or format == 'json':
                    raise
                continue
            chats = _chats(data)
            if chats is None:
                continue
            info = data.get('personal_information') or {}
            if info and not me:
                me = info
            docs.append(path)
            for chat in chats:
                if not isinstance(chat, dict) or not isinstance(chat.get('messages', []), list):
                    raise ValueError(f'{path.name} 的会话结构不完整')
                summaries.append({'name': str(chat.get('name') or '未命名会话'), 'messages': len(chat.get('messages') or []),
                                  'type': chat.get('type', 'unknown')})
    chosen = 'json' if docs else 'html'
    if not docs and format != 'json':
        titles = {}
        for path in html_files:
            dom = _html(path)
            header = dom.first('page_header')
            title = (header.text().strip() if header else '') or path.parent.name
            messages = [n for n in dom.all('message') if re.fullmatch(r'message\d+', n.attrs.get('id', ''))]
            # An empty, but recognizable, official chat is valid too.
            if not messages and not (dom.first('history') and header):
                continue
            docs.append(path)
            row = titles.setdefault(str(path.parent), {'name': title, 'messages': 0, 'type': 'html_unknown'})
            row['messages'] += len(messages)
        summaries.extend(titles.values())
    if not docs:
        raise ValueError('未找到官方导出数据。请选择包含 result.json、messages.html 或 chats 子目录的完整文件夹')
    if chosen == 'html':
        warnings.append('HTML 可能不含真实账号/发送者 ID；缺失字段会保留未知，连续消息按原页面继承显示姓名。')
    elif html_files and format == 'auto':
        warnings.append('目录同时包含 HTML，自动模式优先使用 JSON，避免重复导入同一批消息。')
    if sum(row['messages'] for row in summaries) == 0:
        warnings.append('此导出没有消息；可能仅导出了个人资料或会话列表。')
    sources = [{'file': p.relative_to(root).as_posix(), 'bytes': p.stat().st_size,
                'sha256': tm._sha256_file(str(p))} for p in docs]
    fingerprint = hashlib.sha256(json.dumps({'format': chosen, 'sources': sources}, sort_keys=True).encode()).hexdigest()
    return {'directory': str(root), 'format': chosen, 'fingerprint': fingerprint, 'sources': sources,
            'documents': len(docs), 'dialogs': len(summaries), 'messages': sum(r['messages'] for r in summaries),
            'dialog_preview': summaries[:30], 'profile': me, 'warnings': warnings, 'note': NOTE}


def _media_kind(value, path=''):
    kind = str(value or '').lower()
    if kind in ('photo', 'video', 'voice', 'audio', 'sticker', 'document'):
        return kind
    if 'voice' in kind:
        return 'voice'
    if 'video' in kind:
        return 'video'
    if 'audio' in kind:
        return 'audio'
    if 'sticker' in kind:
        return 'sticker'
    suffix = Path(str(path)).suffix.lower()
    return 'photo' if suffix in ('.jpg', '.jpeg', '.png', '.webp') else 'video' if suffix in ('.mp4', '.webm', '.mov') else 'audio' if suffix in ('.mp3', '.ogg', '.m4a', '.wav') else 'document'


class Normalizer:
    def __init__(self, source_root, acq_root, entry, copy_media, progress, cancelled):
        self.root, self.target, self.entry = source_root, acq_root, entry
        self.copy_media, self.progress, self.cancelled = copy_media, progress, cancelled
        self.media, self.warnings, self.dialogs = {}, [], {}
        self.previous_sender = {}
        self.processed = 0

    def check(self):
        if self.cancelled.is_set():
            raise InterruptedError('已取消导入，已有源文件保持原样')

    def attach(self, message, relative, parent, kind=None):
        if not relative:
            return
        message['media'] = _media_kind(kind, relative)
        try:
            file = _local(self.root, relative, parent)
            if not file.is_file():
                raise ValueError('导出时未包含该附件或附件文件不存在')
            rel = file.relative_to(self.root).as_posix()
            key = hashlib.sha256(rel.encode()).hexdigest()[:32]
            if key not in self.media:
                self.check()
                stat = file.stat()
                row = {'relative': rel, 'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns}
                if self.copy_media:
                    target = self.target / 'media' / (key + file.suffix[:16])
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with file.open('rb') as src, target.open('xb') as dst:
                        digest = hashlib.sha256()
                        for block in iter(lambda: src.read(1024 * 1024), b''):
                            self.check()
                            dst.write(block)
                            digest.update(block)
                    if stat.st_size != file.stat().st_size or stat.st_mtime_ns != file.stat().st_mtime_ns:
                        raise ValueError('复制期间附件发生变化，请重新导出后导入')
                    row.update(reference=tm._archive_relative(str(target)), sha256=digest.hexdigest(), storage='copied')
                else:
                    row.update(reference=f'official:{self.entry["account_id"]}/{self.target.name}/{key}', storage='referenced',
                               content_verification='not_hashed')
                self.media[key] = row
            row = self.media[key]
            message.update(media_file=row['reference'], media_size=row['size'], media_sha256=row.get('sha256', ''))
            if row.get('sha256'):
                message['media_sha256'] = row['sha256']
            message['media_metadata'] = {**message.get('media_metadata', {}), 'official_path': rel,
                                         'storage': row['storage'], 'content_verification': row.get('content_verification', 'sha256')}
        except (OSError, ValueError) as exc:
            message['media_error'] = str(exc)
            self.warnings.append({'kind': 'attachment_unavailable', 'path': str(relative), 'message': str(exc)})

    def dialog(self, did, title, kind):
        is_channel = 'channel' in kind
        is_group = 'group' in kind
        return self.dialogs.setdefault(did, {'id': did, 'name': title, 'is_group': is_group, 'is_channel': is_channel,
                                             'dialog_type': 'broadcast' if is_channel else 'supergroup' if 'supergroup' in kind else 'group' if is_group else 'private' if 'personal' in kind else 'unknown',
                                             'dialog_type_label': '频道' if is_channel else '群组' if is_group else '私聊' if 'personal' in kind else '类型未取得',
                                             'dialog_metadata': {'official_type': kind}, 'messages': [], '_seen': set()})

    def put(self, dialog, message):
        self.check()
        mid = message['id']
        if mid in dialog['_seen']:
            self.warnings.append({'kind': 'duplicate_message', 'dialog_id': dialog['id'], 'message_id': mid})
            return
        dialog['_seen'].add(mid)
        dialog['messages'].append(message)
        self.processed += 1
        if self.processed % 200 == 0:
            self.progress(messages_processed=self.processed, message='正在整理消息与附件引用')

    def json(self, source, snapshot, me):
        data = _json(snapshot)
        info = data.get('personal_information') or {}
        if info:
            me.update(id=_int(info.get('user_id')), first_name=str(info.get('first_name') or ''),
                      last_name=str(info.get('last_name') or ''), phone=str(info.get('phone_number') or ''),
                      username=str(info.get('username') or '').lstrip('@'))
            me['name'] = ' '.join(filter(None, [me['first_name'], me['last_name']]))
        for chat_no, chat in enumerate(_chats(data) or []):
            kind = str(chat.get('type') or 'unknown')
            did = _int(chat.get('id'))
            if not did:
                did = -2000000000000 - int(hashlib.sha256(f'{source}:{chat_no}'.encode()).hexdigest()[:10], 16)
            elif did > 0 and ('supergroup' in kind or 'channel' in kind):
                did = -1000000000000 - did
            elif did > 0 and 'group' in kind:
                did = -did
            dialog = self.dialog(did, str(chat.get('name') or '未命名会话'), kind)
            dialog['dialog_metadata']['official_id'] = chat.get('id')
            parent = (self.root / source).parent
            for no, raw in enumerate(chat.get('messages') or []):
                if not isinstance(raw, dict) or not _int(raw.get('id')):
                    raise ValueError(f'{source} 第 {no + 1} 条消息缺少有效编号，请核对原始导出')
                sid = _peer(raw.get('from_id') or raw.get('actor_id'))
                message = {'id': _int(raw['id']), 'date': _date(raw.get('date'), raw.get('date_unixtime')),
                           'out': bool(me.get('id') and sid == me['id']), 'sender_id': sid,
                           'direction_unknown': not bool(me.get('id')),
                           'sender_name': str(raw.get('from') or raw.get('actor') or ''), 'text': _text(raw.get('text')),
                           'entities': raw.get('text_entities') or ([x for x in raw['text'] if isinstance(x, dict)] if isinstance(raw.get('text'), list) else []),
                           'official_source': {'file': source, 'record': no + 1, 'format': 'json', 'message_id': raw['id']}}
                if raw.get('edited'):
                    message['edit_date'] = _date(raw['edited'], raw.get('edited_unixtime'))
                if raw.get('reply_to_message_id'):
                    message['reply_to_msg_id'] = _int(raw['reply_to_message_id'])
                if raw.get('forwarded_from') or raw.get('saved_from'):
                    message.update(forwarded=True, forward_info={'from_name': raw.get('forwarded_from'), 'saved_from': raw.get('saved_from')})
                if raw.get('type') == 'service':
                    message.update(service_action_type=str(raw.get('action') or 'unknown'), service_action=raw)
                for key in ('reactions', 'views', 'forwards', 'post_author', 'via_bot'):
                    if key in raw:
                        message[key] = raw[key]
                self.attach(message, raw.get('photo') or raw.get('file'), parent,
                            'photo' if raw.get('photo') else raw.get('media_type'))
                self.put(dialog, message)
        contacts = data.get('contacts') or {}
        return contacts.get('list', []) if isinstance(contacts, dict) else []

    def html(self, source, snapshot):
        dom = _html(snapshot)
        header = dom.first('page_header')
        title = (header.text().strip() if header else '') or Path(source).parent.name
        group = Path(source).parent.as_posix()
        did = -2000000000000 - int(hashlib.sha256(group.encode()).hexdigest()[:10], 16)
        dialog = self.dialog(did, title, 'html_unknown')
        dialog['dialog_metadata'].update(id_kind='local_synthetic', source_folder=group)
        for node in dom.all('message'):
            match = re.fullmatch(r'message(\d+)', node.attrs.get('id', ''))
            if not match:
                continue
            body = next((c for c in node.children if isinstance(c, Node) and c.tag == 'div' and 'body' in c.classes), node)
            author = next((c for c in body.children if isinstance(c, Node) and 'from_name' in c.classes), None)
            if author:
                self.previous_sender[group] = author.text().strip()
            date = next((n for n in body.all('date') if 'pull_right' in n.classes), None)
            text = next((c for c in body.children if isinstance(c, Node) and 'text' in c.classes), None)
            if text is None and 'service' in node.classes:
                text = body
            message = {'id': int(match.group(1)), 'date': _date(date.attrs.get('title', '') if date else ''),
                       'date_original': date.attrs.get('title', '') if date else '', 'out': False, 'direction_unknown': True,
                       'sender_id': 0, 'sender_name': self.previous_sender.get(group, ''),
                       'text': text.text().strip() if text else '',
                       'official_source': {'file': source, 'anchor': node.attrs['id'], 'format': 'html'},
                       'entities': []}
            if text:
                message['entities'] = [{'type': 'text_link', 'text': a.text(), 'url': a.attrs.get('href', '')} for a in text.all(tag='a')]
            reply = body.first('reply_to')
            if reply:
                a = next(reply.all(tag='a'), None)
                target = re.search(r'(?:message|go_to_message)(\d+)', a.attrs.get('href', '') if a else '')
                if target:
                    message['reply_to_msg_id'] = int(target.group(1))
            if 'service' in node.classes:
                message['service_action_type'] = 'official_html_service'
            forward = body.first('forwarded')
            if forward:
                message.update(forwarded=True, forward_info={'display': forward.text().strip()})
            media = body.first('media_wrap')
            if media:
                a = next((a for a in media.all(tag='a') if a.attrs.get('href') and not a.attrs['href'].startswith('#')), None)
                if a:
                    kind = 'photo' if 'photo_wrap' in a.classes else 'video' if 'video_file_wrap' in a.classes else 'voice' if 'voice_message' in a.classes else None
                    self.attach(message, a.attrs['href'], (self.root / source).parent, kind)
            self.put(dialog, message)


def resolve_media(reference, name=None):
    """Only exact registered attachment IDs are readable, scoped to their account."""
    match = re.fullmatch(r'official:([0-9a-f]{32})/([0-9a-f]{32})/([0-9a-f]{32})', str(reference))
    if not match:
        return ''
    aid, batch, key = match.groups()
    entry = iso.lookup(name or aid)
    if entry['account_id'] != aid or entry.get('source') != 'official_export':
        raise ValueError('附件不属于当前离线资料')
    root = iso.root_for(entry) / 'acquisitions' / batch
    index = iso.owned_file(entry, root / 'raw' / 'official-import.json')
    data = tm._read_json(str(index), {})
    row = data.get('attachments', {}).get(key)
    if not row or row.get('reference') != reference:
        return ''
    source_root = Path(data['directory']).resolve(strict=True)
    path = _local(source_root, row['relative'])
    if not path.is_file():
        return ''
    stat = path.stat()
    if stat.st_size != row['size'] or stat.st_mtime_ns != row['mtime_ns']:
        raise ValueError('源附件已变化，请核对原导出目录并重新导入')
    return str(path)


class Imports:
    def __init__(self, root):
        self.root = Path(root) / 'official-import-jobs'
        self.root.mkdir(parents=True, exist_ok=True)
        self.previews, self.runs = {}, {}
        self.lock = threading.RLock()
        # Interrupted tasks retain their status and derived archive for inspection.
        for file in self.root.glob('*.json'):
            row = tm._read_json(str(file), {})
            if row.get('state') in ('queued', 'importing'):
                row.update(state='interrupted', message='上次导入被中断，请重新检查目录后导入')
                tm._write_json_atomic(str(file), row)

    def preview(self, payload):
        result = inspect_directory(payload.get('directory'), str(payload.get('format') or 'auto'))
        pid = uuid.uuid4().hex
        with self.lock:
            now = time.monotonic()
            self.previews = {k: v for k, v in self.previews.items() if now - v[0] < 3600}
            if len(self.previews) >= 20:
                self.previews.pop(next(iter(self.previews)))
            self.previews[pid] = (now, result)
        return {**result, 'preview_id': pid}

    def status(self, job):
        if not re.fullmatch(r'[0-9a-f]{32}', job):
            raise ValueError('导入任务编号无效')
        row = tm._read_json(str(self.root / (job + '.json')), {})
        if not row:
            raise FileNotFoundError('导入任务不存在')
        return row

    def update(self, job, **values):
        with self.lock:
            row = self.status(job)
            row.update(values, updated_at=tm._now())
            tm._write_json_atomic(str(self.root / (job + '.json')), row)
            return row

    def start(self, payload):
        with self.lock:
            if any(r['thread'].is_alive() for r in self.runs.values()):
                raise ValueError('已有官方导出导入任务，请等待完成或取消')
            preview = self.previews.get(str(payload.get('preview_id') or ''))
            if not preview or time.monotonic() - preview[0] > 3600:
                raise ValueError('目录检查已失效，请重新检查导出文件夹')
            info = preview[1]
            case_id = str(payload.get('case_id') or 'unassigned')
            if case_id not in tm._case_registry():
                if case_id != 'unassigned':
                    raise ValueError('请先选择或创建案件')
                tm._case_entry_or_create(case_id)
            label = str(payload.get('label') or Path(info['directory']).name).strip()
            if not label or len(label) > 80:
                raise ValueError('资料名称需为 1–80 个字符')
            for entry in tm._registry().values():
                if (entry.get('source') == 'official_export' and entry.get('case_id') == case_id
                        and entry.get('import_fingerprint') == info['fingerprint']
                        and entry.get('import_directory') == info['directory']
                        and bool(entry.get('import_copy_media')) == bool(payload.get('copy_media'))
                        and tm.list_acquisitions(entry['name'])):
                    return {'state': 'done', 'duplicate': True, 'account_id': entry['account_id'], 'message': '该案件已导入同一批导出文件，已定位已有资料'}
            job = uuid.uuid4().hex
            row = {'job_id': job, 'state': 'queued', 'created_at': tm._now(), 'case_id': case_id,
                   'label': label, 'directory': info['directory'], 'format': info['format'],
                   'total_messages': info['messages'], 'messages_processed': 0, 'message': '准备导入',
                   'copy_media': bool(payload.get('copy_media')), 'note': NOTE}
            tm._write_json_atomic(str(self.root / (job + '.json')), row)
            cancel = threading.Event()
            thread = threading.Thread(target=self.run, args=(job, info, cancel), daemon=True)
            self.runs[job] = {'cancel': cancel, 'thread': thread}
            thread.start()
            return row

    def cancel(self, job):
        self.status(job)
        if job in self.runs:
            self.runs[job]['cancel'].set()
        return self.status(job)

    def run(self, job, info, cancel):
        try:
            row = self.update(job, state='importing', message='保存源文档快照')
            key = uuid.uuid4().hex
            entry = tm._default_account_entry(key, case_id=row['case_id'])
            entry.update(name=entry['account_id'], display_name=row['label'], source='official_export', status='offline',
                         verified=False, import_fingerprint=info['fingerprint'], import_directory=info['directory'],
                         import_format=info['format'], import_copy_media=row['copy_media'])
            tm._update_account(entry['name'], entry)
            aid = entry['account_id']
            batch = uuid.uuid4().hex
            acq = iso.root_for(entry) / 'acquisitions' / batch
            raw_dir = acq / 'raw'
            raw_dir.mkdir(parents=True)
            (acq / 'media').mkdir()
            self.update(job, account_id=aid, acquisition_id=batch)
            snapshots = []
            for n, source in enumerate(info['sources']):
                if cancel.is_set():
                    raise InterruptedError('导入已取消')
                path = _local(Path(info['directory']), source['file'])
                target = raw_dir / 'export' / source['file']
                target.parent.mkdir(parents=True, exist_ok=True)
                with path.open('rb') as src, target.open('xb') as dst:
                    digest = hashlib.sha256()
                    for block in iter(lambda: src.read(1024 * 1024), b''):
                        if cancel.is_set():
                            raise InterruptedError('导入已取消')
                        dst.write(block)
                        digest.update(block)
                if digest.hexdigest() != source['sha256']:
                    raise ValueError(f'检查后源文件发生变化：{source["file"]}，请重新检查目录')
                snapshots.append((source['file'], target))
                self.update(job, documents_processed=n + 1)
            normalizer = Normalizer(Path(info['directory']), acq, entry, row['copy_media'],
                                    lambda **values: self.update(job, **values), cancel)
            me, contacts = {}, []
            for source, snapshot in snapshots:
                normalizer.check()
                if info['format'] == 'json':
                    contacts.extend(normalizer.json(source, snapshot, me))
                else:
                    normalizer.html(source, snapshot)
            dialogs = list(normalizer.dialogs.values())
            for dialog in dialogs:
                dialog.pop('_seen')
                dialog['count'] = len(dialog['messages'])
                dialog['media'] = sum(bool(m.get('media_file')) for m in dialog['messages'])
            # The same official sender can occur before personal_information in a
            # multi-file import; calculate direction after the profile is known.
            if me.get('id'):
                for dialog in dialogs:
                    for message in dialog['messages']:
                        message['out'] = message['sender_id'] == me['id']
                        message['direction_unknown'] = False
            saved_contacts = [{'name': ' '.join(filter(None, [str(c.get('first_name') or ''), str(c.get('last_name') or '')])),
                               'phone': str(c.get('phone_number') or ''), 'source': 'official_export'} for c in contacts if isinstance(c, dict)]
            source_index = {**info, 'attachments': normalizer.media, 'warnings': info['warnings'] + normalizer.warnings,
                            'account_id': aid, 'acquisition_id': batch, 'copy_media': row['copy_media']}
            tm._write_json_atomic(str(raw_dir / 'official-import.json'), source_index)
            selection = {'include_messages': True, 'source_kind': 'official_export', 'format': info['format'],
                         'attachment_storage': 'copied' if row['copy_media'] else 'referenced', 'note': NOTE}
            now = tm._now()
            out = {'acquisition_id': batch, 'account': {'account_id': aid, 'case_id': entry['case_id'], 'name': entry['name']},
                   'created_at': row['created_at'], 'finished_at': now, 'status': 'done', 'selection': selection,
                   'me': me, 'dialogs': dialogs, 'saved_contacts': saved_contacts,
                   'errors': normalizer.warnings, 'official_import': {k: v for k, v in source_index.items() if k != 'attachments'}}
            request = {'account_id': aid, 'case_id': entry['case_id'], 'selection': selection, 'created_at': row['created_at']}
            paths = {'acq_root': str(acq), 'raw_dir': str(raw_dir), 'media_dir': str(acq / 'media'),
                     **{k: str(acq / f) for k, f in [('progress', 'progress.json'), ('request', 'request.json'), ('result', 'result.json'),
                                                   ('manifest', 'manifest.json'), ('view_md', 'view.md'), ('view_html', 'view.html')]}}
            normalizer.check()
            self.update(job, messages_processed=normalizer.processed, message='生成本地检索索引与导入清单')
            # Existing sealing records only local intake integrity, not Telegram
            # authenticity or completeness; source_kind remains explicit.
            tm._seal_acquisition(entry, request, out, paths, tm._now_stamp())
            from . import message_index
            try:
                message_index.ingest_file(entry, 'batch', batch, acq / 'result.json', create=True)
            except Exception:
                message_index.note_error(entry)
                normalizer.warnings.append({'kind': 'index_pending', 'message': '资料已保存，本地索引未建成，可在本地检索中重建'})
            entry.update(meta=me, phone=me.get('phone', ''), telegram_user_id=str(me.get('id') or ''), updated_at=tm._now())
            tm._update_account(entry['name'], entry)
            self.update(job, state='done', message='导入完成，可以浏览与检索', dialogs=len(dialogs),
                        messages_processed=normalizer.processed, attachments=len(normalizer.media),
                        warnings=info['warnings'] + normalizer.warnings[:100], warnings_total=len(info['warnings']) + len(normalizer.warnings))
        except InterruptedError as exc:
            self.update(job, state='cancelled', message=str(exc))
        except Exception as exc:
            self.update(job, state='error', message=f'导入失败：{exc}')

    def shutdown(self):
        for row in self.runs.values():
            row['cancel'].set()
        for row in self.runs.values():
            row['thread'].join(timeout=10)


def pick_directory():
    if os.name != 'nt':
        raise ValueError('此环境请直接填写本机导出目录的完整路径')
    script = """[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Windows.Forms
$taskPicker = New-Object System.Windows.Forms.FolderBrowserDialog
$taskPicker.Description = '选择 Telegram Desktop 官方导出文件夹'
$taskPicker.ShowNewFolderButton = $false
if ($taskPicker.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Write($taskPicker.SelectedPath) }
$taskPicker.Dispose()
"""
    result = subprocess.run(['powershell.exe', '-NoProfile', '-STA', '-EncodedCommand', base64.b64encode(script.encode('utf-16le')).decode()],
                            capture_output=True, timeout=300, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise ValueError('目录选择窗口无法打开，请手动填写目录路径')
    return {'directory': result.stdout.decode('utf-8-sig').strip()}


def install(app, root):
    manager = Imports(root)
    app.state.official_imports = manager

    @app.post('/api/tg/official-exports/pick-directory')
    def pick():
        return pick_directory()

    @app.post('/api/tg/official-exports/preview')
    def preview(payload: dict = Body(...)):
        try:
            return manager.preview(payload)
        except (OSError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post('/api/tg/official-exports/import')
    def start(payload: dict = Body(...)):
        return manager.start(payload)

    @app.get('/api/tg/official-exports/jobs/{import_id}')
    def status(import_id: str):
        try:
            return manager.status(import_id)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post('/api/tg/official-exports/jobs/{import_id}/cancel')
    def cancel(import_id: str):
        return manager.cancel(import_id)

    return manager
