param([string]$Python = '', [switch]$SkipFrontend)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $projectRoot
try {
    if (-not $Python) { $Python = Join-Path $projectRoot '.tools/runtime/Scripts/python.exe' }
    if (-not (Test-Path -LiteralPath $Python)) { throw 'Create a Python 3.12 venv at .tools/runtime and install tools/python-requirements.lock first.' }
    & $Python -X utf8 tools/fetch-mobile-tools.py
    if ($LASTEXITCODE -ne 0) { throw 'Mobile mirroring dependencies failed verification.' }
    & $Python -X utf8 tools/fetch-ocr-tools.py
    if ($LASTEXITCODE -ne 0) { throw 'Bundled OCR dependencies failed verification.' }
    if (-not $SkipFrontend) {
        Push-Location 'modules/telegram-forensics/frontend'
        try { npm ci --no-audit --no-fund; if ($LASTEXITCODE -ne 0) { throw 'npm ci failed' }; npm run build; if ($LASTEXITCODE -ne 0) { throw 'Telegram UI build failed' } } finally { Pop-Location }
    }
    node tools/frontend-licenses.mjs
    if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency notices collection failed.' }
    foreach ($item in @(@('mobile-forensics','MobileForensics.Worker'), @('telegram-forensics','TelegramForensics.Worker'))) {
        $folder = $item[0]; $name = $item[1]
        & $Python -X utf8 -m PyInstaller --noconfirm --clean --noupx --onedir --console --name $name --paths sdk/python_runtime --paths "modules/$folder/engine" --collect-submodules uvicorn --collect-submodules PIL --collect-submodules telethon --hidden-import socks --hidden-import qrcode --distpath ".tools/dist/$folder" --workpath ".tools/build/$folder" --specpath .tools "modules/$folder/engine/main.py"
        if ($LASTEXITCODE -ne 0) { throw "Module packaging failed: $folder" }
        $target = Join-Path $projectRoot "modules/$folder/runtime"
        New-Item -ItemType Directory -Path $target -Force | Out-Null
        Copy-Item -Path ".tools/dist/$folder/$name/*" -Destination $target -Recurse -Force
        $licenses = Join-Path $projectRoot "modules/$folder/third-party-licenses/python"
        New-Item -ItemType Directory -Path $licenses -Force | Out-Null
        & $Python -X utf8 tools/python-licenses.py $licenses
        if ($LASTEXITCODE -ne 0) { throw 'Dependency notices collection failed' }
    }
} finally { Pop-Location }
