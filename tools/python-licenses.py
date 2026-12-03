from pathlib import Path
import importlib.metadata as meta
import json
import shutil
import sys
target=Path(sys.argv[1]); inventory=[]
for dist in meta.distributions():
    name=dist.metadata['Name']; version=dist.version
    inventory.append({'name':name,'version':version,'license':dist.metadata.get('License-Expression') or dist.metadata.get('License') or ''})
    for file in dist.files or []:
        if any(word in str(file).lower() for word in ['license','copying','notice']) and ('.dist-info/' in str(file) or '.egg-info/' in str(file)):
            source=Path(dist.locate_file(file))
            if source.is_file():
                dest=target/f'{name}-{version}'/str(file); dest.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(source,dest)
    metadata=dist.read_text('METADATA')
    if metadata:
        dest=target/f'{name}-{version}'/'METADATA';dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(metadata,encoding='utf-8')
(target/'inventory.json').write_text(json.dumps(inventory,ensure_ascii=False,indent=2),encoding='utf-8')
license_path=Path(sys.base_prefix)/'LICENSE.txt'
if license_path.exists(): shutil.copyfile(license_path,target/'Python-LICENSE.txt')
