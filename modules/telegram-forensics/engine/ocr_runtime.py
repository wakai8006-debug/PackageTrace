"""Bundled, offline OCR. Never resolve an executable or models through PATH."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import threading

DEFAULT_LANG = 'chi_sim+chi_tra+eng'
REQUIRED_LANGS = ('chi_sim', 'chi_tra', 'eng')
_cache = {}; _lock = threading.RLock()


def tool_root():
    module = Path(sys.executable).parent.parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent.parent
    return module / 'tools' / 'ocr'


def _run(root, args, timeout):
    env = dict(os.environ)
    env['TESSDATA_PREFIX'] = str(root/'tessdata')
    env['OMP_THREAD_LIMIT'] = '2'
    return subprocess.run([str(root/'tesseract.exe'), *args], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace',
        env=env, cwd=str(root), timeout=timeout, creationflags=0x08000000 if os.name=='nt' else 0)


def status():
    root=tool_root().resolve()
    failure={'available':False,'source':'bundled','languages':[],'defaultLanguage':DEFAULT_LANG}
    try:
        manifest=json.loads((root/'SOURCES.json').read_text(encoding='utf-8'))
        files=manifest['files']
        if not isinstance(files,dict):raise ValueError('OCR 组件清单格式错误')
        for required in ['tesseract.exe']+[f'tessdata/{lang}.traineddata' for lang in REQUIRED_LANGS]:
            if required not in files:raise ValueError('OCR 组件清单不完整')
        signature=[]
        for name,checksum in files.items():
            file=(root/name).resolve()
            if not file.is_relative_to(root) or not file.is_file():raise ValueError('内置 OCR 文件缺失')
            stat=file.stat();signature.append((name,stat.st_size,stat.st_mtime_ns,checksum))
        signature=(str(root),tuple(signature))
        with _lock:
            if _cache.get('signature')==signature:return dict(_cache['status'])
            for name,checksum in files.items():
                if hashlib.sha256((root/name).read_bytes()).hexdigest()!=checksum:raise ValueError('内置 OCR 文件校验失败')
            version=_run(root,['--version'],8)
            if version.returncode:raise ValueError('内置 OCR 引擎无法启动')
            languages=_run(root,['--list-langs','--tessdata-dir',str(root/'tessdata')],8)
            available=set(languages.stdout.splitlines())
            if languages.returncode or not all(lang in available for lang in REQUIRED_LANGS):raise ValueError('内置 OCR 语言模型无法读取')
            result={'available':True,'source':'bundled','engine':'tesseract','version':version.stdout.splitlines()[0],
                    'languages':list(REQUIRED_LANGS),'defaultLanguage':DEFAULT_LANG,'offline':True}
            _cache.update(signature=signature,status=result)
            return dict(result)
    except (OSError,ValueError,KeyError,TypeError,IndexError,subprocess.SubprocessError) as exc:
        return {**failure,'error':'内置 OCR 组件不完整或无法启动，请重新完整解压发行包。'+str(exc)[:120]}


def require(lang=''):
    current=status()
    if not current['available']:raise ValueError(current['error'])
    chosen=(lang or DEFAULT_LANG).strip()
    pieces=chosen.split('+')
    if not pieces or any(part not in REQUIRED_LANGS for part in pieces) or len(pieces)!=len(set(pieces)):
        raise ValueError('内置 OCR 支持简体中文、繁体中文和英文（chi_sim、chi_tra、eng）')
    return current,chosen


def recognize(file, lang='', timeout=60):
    _,chosen=require(lang)
    image=Path(file).resolve()
    if not image.is_file():raise ValueError('待识别图片不存在')
    try:
        output=_run(tool_root().resolve(),[str(image),'stdout','--tessdata-dir',str(tool_root().resolve()/'tessdata'),
                                         '-l',chosen,'--psm','6'],max(5,min(300,int(timeout or 60))))
    except subprocess.TimeoutExpired as exc:raise ValueError('单张图片 OCR 超时，可缩小图片或稍后重试') from exc
    except OSError as exc:raise ValueError('内置 OCR 引擎启动失败') from exc
    if output.returncode:raise ValueError('图片 OCR 失败：'+(output.stderr.strip() or '识别引擎未成功返回')[:300])
    return output.stdout.strip()
