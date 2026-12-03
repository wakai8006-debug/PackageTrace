"""Exercise a packaged worker using only newly created synthetic session folders."""
import hashlib
import json
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import uuid


worker = Path(sys.argv[1]).resolve(strict=True)
with tempfile.TemporaryDirectory(prefix='packagetrace-management-smoke-') as temp:
    root = Path(temp)
    keys = [uuid.uuid4().hex, uuid.uuid4().hex]
    for key in keys:
        folder = root / 'chat-sessions' / key
        (folder / 'originals').mkdir(parents=True)
        (folder / 'originals' / 'synthetic.png').write_bytes(b'SYNTHETIC TEST ONLY')
        row = dict(id=key, title='合成测试会话', caseName='test', appName='test', peer='test',
                   serial='synthetic', state='ended', createdAt='2026-10-01T00:00:00Z',
                   updatedAt='2026-10-01T00:00:00Z', pages=[], segments=[], marks=[], events=[])
        (folder / 'session.json').write_text(json.dumps(row), encoding='utf8')
    (root / 'exports').mkdir()
    exported = root / 'exports' / 'previous-copy.zip'
    exported.write_bytes(b'PREVIOUS SYNTHETIC EXPORT')
    token = uuid.uuid4().hex
    proc = subprocess.Popen([str(worker)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding='utf8', errors='replace',
                            creationflags=0x08000000)
    ready = queue.Queue()
    errors = []
    threading.Thread(target=lambda: ready.put(proc.stdout.readline()), daemon=True).start()
    threading.Thread(target=lambda: errors.extend(proc.stderr), daemon=True).start()
    try:
        proc.stdin.write(json.dumps({'token': token, 'dataRoot': str(root)}) + '\n')
        proc.stdin.flush()
        origin = json.loads(ready.get(timeout=20))['origin']

        def request(path, payload=None, authorized=True):
            headers = {'X-PackageTrace-Token': token} if authorized else {}
            data = None
            if payload is not None:
                data = json.dumps(payload).encode()
                headers['Content-Type'] = 'application/json'
            req = Request(origin + '/api/mobile/' + path, data=data, headers=headers)
            try:
                with urlopen(req, timeout=10) as response:
                    return response.status, json.load(response)
            except HTTPError as exc:
                return exc.code, json.load(exc)

        key = keys[0]
        folder = root / 'chat-sessions' / key
        original = folder / 'originals' / 'synthetic.png'
        digest = hashlib.sha256(original.read_bytes()).hexdigest()
        assert request(f'chats/{key}/delete', {'confirmation': key}, authorized=False)[0] == 403
        assert request(f'chats/{key}/delete', {})[0] == 422
        assert folder.is_dir()
        status, result = request(f'chats/{key}/command', {'action': 'metadata', 'title': '重命名后的合成会话'})
        assert status == 200 and result['title'] == '重命名后的合成会话', (status, result)
        assert hashlib.sha256(original.read_bytes()).hexdigest() == digest
        assert '合成测试会话' in result['events'][-1]['message']
        assert json.loads((folder / 'manifest.json').read_text(encoding='utf8'))['session']['title'] == result['title']
        status, result = request(f'chats/{key}/delete', {'confirmation': key})
        assert status == 200 and result == {'deleted': True, 'id': key}, (status, result)
        assert not folder.exists()
        assert (root / 'chat-sessions' / keys[1] / 'originals' / 'synthetic.png').read_bytes() == b'SYNTHETIC TEST ONLY'
        assert exported.read_bytes() == b'PREVIOUS SYNTHETIC EXPORT'
        assert [r['id'] for r in request('chats')[1]] == [keys[1]]
        assert request(f'chats/{key}/delete', {'confirmation': key})[0] == 404
        print('PASS packaged worker: authorized rename, media hashes, audit, confirmation, isolated delete, retained sibling/export')
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if proc.returncode:
            raise RuntimeError('Packaged worker failed: ' + ''.join(errors)[-3000:])
    print('PASS packaged worker shutdown; only synthetic temporary data used')
