"""Reentrant thread + process lock, released by the OS after a crash."""
import os
from pathlib import Path
import threading
import time


class ProcessRLock:
    def __init__(self, path):
        self.path = path
        self.local = threading.RLock()
        self.depth = 0
        self.file = None

    def __enter__(self):
        self.local.acquire()
        try:
            if not self.depth:
                path = Path(self.path())
                path.parent.mkdir(parents=True, exist_ok=True)
                self.file = open(path, 'a+b')
                if not path.stat().st_size:
                    self.file.write(b'0'); self.file.flush()
                deadline = time.monotonic() + 30
                while True:
                    try:
                        self.file.seek(0)
                        if os.name == 'nt':
                            import msvcrt
                            msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError:
                        if time.monotonic() >= deadline: raise TimeoutError('共享目录正在使用，请稍后重试')
                        time.sleep(.025)
            self.depth += 1
            return self
        except BaseException:
            if self.file: self.file.close(); self.file = None
            self.local.release()
            raise

    def __exit__(self, *args):
        self.depth -= 1
        if not self.depth:
            self.file.close(); self.file = None
        self.local.release()


class ProcessMutex:
    """Non-reentrant identity lease, including between async clients and workers."""
    def __init__(self, path):
        self.path = Path(path)
        self.local = threading.Lock()
        self.file = None

    def acquire(self, blocking=True):
        if not self.local.acquire(blocking): return False
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.resolve() != self.path.absolute(): raise ValueError('连接锁路径不能重定向')
            handle = open(self.path, 'a+b')
            if not self.path.stat().st_size: handle.write(b'0'); handle.flush()
            deadline = time.monotonic() + 30
            while True:
                try:
                    handle.seek(0)
                    if os.name == 'nt':
                        import msvcrt
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.file = handle
                    return True
                except OSError:
                    if not blocking or time.monotonic() >= deadline:
                        handle.close(); self.local.release(); return False
                    time.sleep(.025)
        except BaseException:
            self.local.release()
            raise

    def release(self):
        if self.file: self.file.close(); self.file = None
        self.local.release()

    def locked(self):
        if not self.acquire(False): return True
        self.release(); return False
