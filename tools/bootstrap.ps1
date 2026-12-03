param([string]$Python = 'py', [switch]$SkipNpm)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $projectRoot
try {
    foreach ($item in @(@('runtime', 'python-requirements.lock'), @('network-runtime', 'network-requirements.lock'))) {
        $venv = Join-Path $projectRoot ".tools/$($item[0])"
        $interpreter = Join-Path $venv 'Scripts/python.exe'
        if (-not (Test-Path -LiteralPath $interpreter)) {
            if ($Python -eq 'py') { & $Python -3.12 -m venv $venv } else { & $Python -m venv $venv }
            if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 x64 is required.' }
        }
        & $interpreter -c 'import sys; assert sys.version_info[:2] == (3,12), "Python 3.12 required"'
        if ($LASTEXITCODE -ne 0) { throw 'Unexpected Python version.' }
        & $interpreter -m pip install -r (Join-Path $PSScriptRoot $item[1])
        if ($LASTEXITCODE -ne 0) { throw "Dependency install failed: $($item[1])" }
        & $interpreter -m pip check
        if ($LASTEXITCODE -ne 0) { throw 'Python dependency conflicts found.' }
    }
    if (-not $SkipNpm) {
        Push-Location 'modules/telegram-forensics/frontend'
        try { npm ci --no-audit --no-fund; if ($LASTEXITCODE -ne 0) { throw 'Frontend install failed.' } } finally { Pop-Location }
    }
    & (Join-Path $projectRoot '.tools/runtime/Scripts/python.exe') -X utf8 tools/fetch-mobile-tools.py
    if ($LASTEXITCODE -ne 0) { throw 'Mobile tools preparation failed.' }
    & (Join-Path $projectRoot '.tools/runtime/Scripts/python.exe') -X utf8 tools/fetch-ocr-tools.py
    if ($LASTEXITCODE -ne 0) { throw 'OCR tools preparation failed.' }
    & (Join-Path $projectRoot '.tools/network-runtime/Scripts/python.exe') -X utf8 tools/fetch-webkit.py
    if ($LASTEXITCODE -ne 0) { throw 'Public WebKit preparation failed.' }
    & (Join-Path $PSScriptRoot 'build-network-go.ps1')
    if ($LASTEXITCODE -ne 0) { throw 'Go core preparation failed.' }
    Write-Output 'Dependencies prepared. Run tools/check.ps1, then tools/build.ps1.'
} finally { Pop-Location }
