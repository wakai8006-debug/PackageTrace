"""Prepare a portable OCR runtime from pinned upstream assets; never run installers."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import urllib.request
import pefile

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / '.tools/downloads'
TARGET = ROOT / 'modules/telegram-forensics/tools/ocr'
NOTICES = ROOT / 'modules/telegram-forensics/third-party-licenses/ocr'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    sources = json.loads((ROOT / 'tools/ocr-tools.lock.json').read_text(encoding='utf-8'))
    CACHE.mkdir(parents=True, exist_ok=True)
    for source in sources:
        asset = CACHE / source['name']
        if not asset.exists():
            pending = asset.with_suffix('.download')
            urllib.request.urlretrieve(source['url'], pending)
            if digest(pending) != source['sha256']:
                raise ValueError('OCR download checksum mismatch: ' + asset.name)
            pending.replace(asset)
        if digest(asset) != source['sha256']:
            raise ValueError('OCR cache checksum mismatch: ' + asset.name)
    unzip = ROOT / '.tools/extract-7zip-2603'
    extract = ROOT / '.tools/extract-tesseract-553'
    for command in (
        [CACHE/'7zr.exe', 'x', CACHE/'7z2603-x64.exe', '-o'+str(unzip), '-y'],
        [unzip/'7z.exe', 'x', CACHE/'tesseract-ocr-w64-setup-5.5.3.20260724.exe', '-o'+str(extract), '-y', '-bso0'],
    ):
        subprocess.run([str(x) for x in command], check=True, stdout=subprocess.DEVNULL,
                       creationflags=0x08000000)
    # Copy only the executable and its transitive DLL imports, not training/installer utilities.
    available = {p.name.lower(): p for p in extract.iterdir() if p.is_file()}
    pending = ['tesseract.exe']; selected = {}
    while pending:
        name = pending.pop().lower()
        if name in selected:
            continue
        file = available[name]; selected[name] = file
        with pefile.PE(str(file), fast_load=True) as pe:
            pe.parse_data_directories(directories=[1, 13])
            for entry in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', []) + getattr(pe, 'DIRECTORY_ENTRY_DELAY_IMPORT', []):
                imported = entry.dll.decode('ascii').lower()
                if imported in available:
                    pending.append(imported)
    (TARGET/'tessdata').mkdir(parents=True, exist_ok=True)
    files = {}
    for file in selected.values():
        shutil.copy2(file, TARGET/file.name)
        files[file.name] = digest(TARGET/file.name)
    for lang in ('chi_sim', 'chi_tra', 'eng'):
        file = f'tessdata/{lang}.traineddata'
        shutil.copy2(CACHE/f'{lang}.traineddata', TARGET/file)
        files[file] = digest(TARGET/file)
    manifest = {'version':'5.5.3.20260724', 'modelsCommit':'87416418657359cb625c412a48b6e1d6d41c29bd',
                'sources': sources, 'files':dict(sorted(files.items()))}
    (TARGET/'SOURCES.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    NOTICES.mkdir(parents=True, exist_ok=True)
    for name in ('LICENSE','AUTHORS','README.md'):
        shutil.copy2(extract/'doc'/name, NOTICES/('tesseract-'+name))
    # tessdata_fast is also Apache-2.0; retain the same complete license text.
    shutil.copy2(extract/'doc/LICENSE', NOTICES/'tessdata-fast-LICENSE')
    print(f'Prepared offline OCR: {len(files)} verified files; simplified/traditional Chinese and English.')


if __name__ == '__main__':
    main()
