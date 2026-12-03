"""Build WebInspector from pinned public sources; never use extracted app assets."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / 'tools/webkit-sources.lock.json'
TARGET = ROOT / 'modules/network-forensics/ui/webkit'
ADAPTER = ROOT / 'modules/network-forensics/inspector-adapter'
MARKER = '.packagetrace-upstream.json'


def git(folder, *args):
    return subprocess.check_output(
        ['git', '-c', 'core.longpaths=true', '-C', str(folder), *args],
        text=True, encoding='utf-8', errors='replace').strip()


def checkout(name, record, supplied):
    folder = Path(supplied).resolve() if supplied else ROOT / '.tools/upstream' / name
    if supplied:
        if git(folder, 'rev-parse', 'HEAD') != record['commit']:
            raise ValueError(f'{name}: supplied checkout does not match pinned commit')
        if git(folder, 'status', '--porcelain', '--untracked-files=no'):
            raise ValueError(f'{name}: supplied checkout has tracked modifications')
        return folder
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / '.git').exists():
        if any(folder.iterdir()):
            raise ValueError(f'{name}: cache directory is not empty')
        git(folder, 'init')
        git(folder, 'remote', 'add', 'origin', record['url'])
    if git(folder, 'remote', 'get-url', 'origin') != record['url']:
        raise ValueError(f'{name}: unexpected upstream remote')
    try:
        current = git(folder, 'rev-parse', '--verify', 'HEAD')
    except subprocess.CalledProcessError:
        current = ''
    if current != record['commit']:
        if git(folder, 'status', '--porcelain', '--untracked-files=no'):
            raise ValueError(f'{name}: refusing to replace modified checkout')
        git(folder, 'sparse-checkout', 'init', '--cone')
        git(folder, 'sparse-checkout', 'set', record['path'])
        git(folder, 'fetch', '--depth', '1', '--filter=blob:none', 'origin', record['commit'])
        git(folder, 'checkout', '--detach', record['commit'])
    if git(folder, 'rev-parse', 'HEAD') != record['commit']:
        raise ValueError(f'{name}: commit verification failed')
    if git(folder, 'status', '--porcelain', '--untracked-files=no'):
        raise ValueError(f'{name}: refusing to use modified upstream sources')
    return folder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--webkit-checkout', help='Read-only, clean checkout at locked WebKit commit')
    parser.add_argument('--compat-checkout', help='Read-only, clean checkout at locked compatibility commit')
    args = parser.parse_args()
    records = json.loads(LOCK.read_text('utf-8'))
    webkit = checkout('WebKit', records['webkit'], args.webkit_checkout)
    compat = checkout('ios-safari-remote-debug-kit', records['chromiumCompatibility'], args.compat_checkout)
    source = webkit / records['webkit']['path']
    additional = compat / records['chromiumCompatibility']['path']
    expected = (ROOT / 'modules/network-forensics/ui/webkit').resolve()
    if TARGET.resolve() != expected or not expected.is_relative_to(ROOT.resolve()) or TARGET.is_symlink() or TARGET.is_junction():
        raise ValueError('Unexpected WebKit target path')
    if TARGET.exists() and not (TARGET / MARKER).is_file():
        raise ValueError('Existing WebKit directory is not managed by this script; move it aside first')
    build = ROOT / '.tools/build'
    build.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='public-webkit-', dir=build) as temp:
        stage = Path(temp) / 'webkit'
        shutil.copytree(source, stage, ignore=shutil.ignore_patterns('Test', '.DS_Store'))
        generator_path = 'Source/WebInspectorUI/Scripts/update-NativeFunctionParameters.py'
        generator = stage / 'update-NativeFunctionParameters.py'
        generator.write_text(git(webkit, 'show', records['webkit']['commit'] + ':' + generator_path), encoding='utf-8')
        # The upstream generator explicitly supports using the handwritten
        # overrides when WebCore build-generated IDL data is unavailable.
        generated = stage / 'NativeFunctionParameters-input.json'
        generated.write_text('{}', encoding='utf-8')
        subprocess.run([sys.executable, str(generator), '--json', str(generated),
                        '--overrides', str(stage / 'Models/NativeFunctionParameters-overrides.json'),
                        '--output', str(stage / 'Models/NativeFunctionParameters.js')], check=True)
        for name in ('AdditionalJavaScript.js', 'AdditionalStyle.css'):
            shutil.copy2(additional / name, stage / name)
        shutil.copy2(compat / 'LICENSE', stage / 'CHROMIUM-COMPATIBILITY-LICENSE')
        for item in ADAPTER.iterdir():
            if item.is_file():
                shutil.copy2(item, stage / item.name)
        versions = sorted(
            (p.name for p in (stage / 'Protocol/Legacy/iOS').iterdir() if re.fullmatch(r'\d+\.\d+', p.name)),
            key=lambda x: tuple(map(int, x.split('.'))))
        if not versions:
            raise ValueError('No upstream iOS protocol definitions found')
        (stage / 'PackageTraceVersions.js').write_text(
            'window.packageTraceVersions=' + json.dumps(versions) + ';\n', encoding='utf-8')
        html = (stage / 'Main.html').read_text('utf-8')
        # WebKitAdditions belongs to optional downstream port additions and is
        # absent from the public checkout; do not import a proprietary copy.
        html = html.replace('<link rel="stylesheet" href="WebKitAdditions/WebInspectorUI/WebInspectorUIAdditions.css">', '')
        html = html.replace('<script src="WebKitAdditions/WebInspectorUI/WebInspectorUIAdditions.js"></script>', '')
        anchor = '<script src="Base/BrowserInspectorFrontendHost.js"></script>'
        if html.count(anchor) != 1:
            raise ValueError('Upstream host anchor changed; review adapter before building')
        html = html.replace(anchor, anchor + '\n<script src="PackageTraceVersions.js"></script>\n<script src="PackageTraceProtocol.js"></script>')
        bootstrap = '<script>\n        WI.sharedApp = new WI.AppController;\n        WI.sharedApp.initialize();\n    </script>'
        if html.count(bootstrap) != 1:
            raise ValueError('Upstream bootstrap changed; review adapter before building')
        html = html.replace(bootstrap, '<script src="AdditionalJavaScript.js"></script>\n<link rel="stylesheet" href="AdditionalStyle.css">\n<script src="PackageTraceHost.js"></script>\n<link rel="stylesheet" href="PackageTrace.css">\n<script src="PackageTraceBootstrap.js"></script>')
        (stage / 'index.html').write_text(html, encoding='utf-8')
        inventory = {
            p.relative_to(stage).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in stage.rglob('*') if p.is_file()}
        (stage / MARKER).write_text(json.dumps({'sources': records, 'files': inventory}, indent=2), encoding='utf-8')
        if TARGET.exists():
            # Resolve and verify immediately before the only recursive deletion.
            if TARGET.resolve() != expected or not expected.is_relative_to(ROOT.resolve()) or TARGET.is_symlink() or TARGET.is_junction() or not (TARGET / MARKER).is_file():
                raise ValueError('Refusing to replace unrecognized WebKit directory')
            shutil.rmtree(TARGET)
        shutil.move(str(stage), str(TARGET))
    print(f'Prepared public WebKit {records["webkit"]["commit"]}; {len(inventory)} files; source and notices retained.')


if __name__ == '__main__':
    main()
