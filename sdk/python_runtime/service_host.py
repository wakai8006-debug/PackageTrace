"""Local module host protocol v1. Capability token arrives via private stdin."""
import asyncio
import hmac
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time

import uvicorn
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles


def run(factory, module_id, ui):
    config = json.loads(sys.stdin.readline())
    token = str(config['token'])
    if len(token) < 32:
        raise ValueError('Missing host capability')
    root = Path(config['dataRoot']).resolve()
    root.mkdir(parents=True, exist_ok=True)
    # A byte-range lock works across processes, and is released after crashes.
    lock = open(root / 'worker.lock', 'a+b')
    if os.name == 'nt':
        import msvcrt
        lock.seek(0); lock.write(b'0'); lock.flush(); lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    app, shutdown = factory(root)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', 0)); sock.listen(128)
    origin = f'http://127.0.0.1:{sock.getsockname()[1]}'

    @app.middleware('http')
    async def boundary(request, call_next):
        if (request.headers.get('host') != origin[7:]
                or request.headers.get('origin', origin) != origin
                or not hmac.compare_digest(request.headers.get('x-packagetrace-token', ''), token)):
            return JSONResponse({'detail': 'Local host authorization required'}, status_code=403)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; frame-src 'none'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        if module_id == 'network.forensics':
            # Only bundled inspector documents may be framed by the module UI.
            response.headers['Content-Security-Policy'] = response.headers['Content-Security-Policy'].replace("frame-src 'none'", "frame-src 'self'")
            if request.url.path.startswith('/webkit/'):
                response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; frame-src 'none'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'"
            if request.url.path.startswith(('/api/network/sessions/', '/api/network/device-files/')) and ('/file/' in request.url.path or '/device-files/' in request.url.path):
                response.headers['Content-Security-Policy'] = "sandbox; default-src 'none'"
        # Archived content never receives the application script privileges.
        if request.url.path.startswith(('/api/tg/media', '/api/tg/dump-file', '/api/mobile/file/', '/api/mobile/chat-file/')):
            response.headers['Content-Security-Policy'] = "sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'"
        return response

    @app.get('/api/module')
    def module_info():
        return {'id': module_id, 'dataRoot': str(root), 'hostApi': 1, 'local': True}

    app.mount('/', StaticFiles(directory=ui, html=True), name='ui')
    server = uvicorn.Server(uvicorn.Config(app, log_level='error', access_log=False, timeout_graceful_shutdown=12))

    def monitor():
        # The parent closes stdin on exit; no remotely callable shutdown endpoint.
        for _ in sys.stdin:
            pass
        try:
            shutdown()
        finally:
            server.should_exit = True

    async def serve():
        task = asyncio.create_task(server.serve(sockets=[sock]))
        while not server.started and not task.done():
            await asyncio.sleep(.025)
        if server.started:
            print(json.dumps({'type': 'ready', 'moduleId': module_id, 'hostApi': 1, 'origin': origin}), flush=True)
            threading.Thread(target=monitor, daemon=True).start()
        await task
    try:
        asyncio.run(serve())
    finally:
        sock.close(); lock.close()
