"""Fetch pinned upstream binaries. Runtime never downloads or updates tools."""
import hashlib
import json
from pathlib import Path
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'modules/mobile-forensics/tools'
CACHE = ROOT / '.tools/downloads'
SOURCES = [
    ('scrcpy-win64-v4.1.zip', 'https://github.com/Genymobile/scrcpy/releases/download/v4.1/scrcpy-win64-v4.1.zip',
     '5b12172b3264b2889f4583ee64752ce832e29bc8b1089dca81093459697165db',
     {'scrcpy-win64-v4.1/scrcpy-server': 'scrcpy-server', 'scrcpy-win64-v4.1/LICENSE.txt': 'SCRCPY-LICENSE.txt'}),
    ('platform-tools_r37.0.1-win.zip', 'https://dl.google.com/android/repository/platform-tools_r37.0.1-win.zip',
     '45f4d63113e895ebde0c90f194099a4676b6ac653bd28d54314a9e022bbc1a99',
     {f'platform-tools/{name}': name for name in ('adb.exe', 'AdbWinApi.dll', 'AdbWinUsbApi.dll', 'libwinpthread-1.dll', 'NOTICE.txt', 'source.properties')}),
]

def main():
    TOOLS.mkdir(parents=True, exist_ok=True); CACHE.mkdir(parents=True, exist_ok=True)
    records = []
    for name, url, checksum, members in SOURCES:
        archive = CACHE / name
        if not archive.exists():
            temp = archive.with_suffix('.download')
            urllib.request.urlretrieve(url, temp)
            if hashlib.sha256(temp.read_bytes()).hexdigest() != checksum: raise ValueError('Upstream checksum mismatch: ' + name)
            temp.replace(archive)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != checksum: raise ValueError('Cached checksum mismatch: ' + name)
        with zipfile.ZipFile(archive) as source:
            for member, filename in members.items(): (TOOLS / filename).write_bytes(source.read(member))
        records.append({'url': url, 'sha256': checksum, 'files': list(members.values())})
    records.append({'scrcpyVersion': '4.1', 'serverSha256': hashlib.sha256((TOOLS / 'scrcpy-server').read_bytes()).hexdigest()})
    (TOOLS / 'SOURCES.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
    print('Verified and prepared scrcpy 4.1 server and Android platform-tools 37.0.1.')

if __name__ == '__main__': main()
