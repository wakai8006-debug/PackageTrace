param([string]$Python = '', [string]$Delivery = '')
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $projectRoot
try {
    & (Join-Path $PSScriptRoot 'build-network-go.ps1')
    if (-not $Python) { $Python = Join-Path $projectRoot '.tools/network-runtime/Scripts/python.exe' }
    if (-not (Test-Path -LiteralPath $Python)) { throw 'Create .tools/network-runtime using Python 3.12 and install tools/network-requirements.lock.' }
    & $Python -X utf8 tools/fetch-webkit.py
    if ($LASTEXITCODE -ne 0) { throw 'Public upstream WebKit preparation failed.' }
    & $Python -X utf8 -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'Network dependency validation failed.' }
    $tlsScript = (Join-Path $projectRoot 'modules/network-forensics/engine/tls_agent.js') + ';.'
    & $Python -X utf8 -m PyInstaller --noconfirm --clean --noupx --onedir --console --name NetworkForensics.Worker --paths sdk/python_runtime --paths modules/network-forensics/engine --collect-submodules uvicorn --collect-all mitmproxy --collect-all mitmproxy_rs --collect-all frida --collect-all pymobiledevice3 --add-data $tlsScript --copy-metadata mitmproxy --copy-metadata frida --copy-metadata pymobiledevice3 --distpath .tools/dist/network-forensics --workpath .tools/build/network-forensics --specpath .tools modules/network-forensics/engine/main.py
    if ($LASTEXITCODE -ne 0) { throw 'Network module packaging failed.' }
    $target = Join-Path $projectRoot 'modules/network-forensics/runtime'
    New-Item -ItemType Directory -Path $target -Force | Out-Null
    Copy-Item -Path '.tools/dist/network-forensics/NetworkForensics.Worker/*' -Destination $target -Recurse -Force
    $licenses = Join-Path $projectRoot 'modules/network-forensics/third-party-licenses/python'
    New-Item -ItemType Directory -Path $licenses -Force | Out-Null
    & $Python -X utf8 tools/python-licenses.py $licenses
    if ($LASTEXITCODE -ne 0) { throw 'Network dependency notices collection failed.' }
    if ($Delivery) {
        $resolved = (Resolve-Path -LiteralPath $Delivery).Path
        $artifacts = (Resolve-Path -LiteralPath (Join-Path $projectRoot 'artifacts')).Path
        if (-not $resolved.StartsWith($artifacts + [IO.Path]::DirectorySeparatorChar) -or -not (Test-Path -LiteralPath (Join-Path $resolved 'PackageTrace.exe'))) { throw 'Delivery must be an existing PackageTrace artifact directory.' }
        $dest = Join-Path $resolved 'modules/network-forensics'
        New-Item -ItemType Directory -Path $dest -Force | Out-Null
        foreach ($component in @('runtime','ui','tools','module.json','third-party-licenses','SOURCE.json','README.md')) {
            Copy-Item -LiteralPath (Join-Path $projectRoot "modules/network-forensics/$component") -Destination $dest -Recurse -Force
        }
        Write-Output "NETWORK_MODULE=$dest"
    }
} finally { Pop-Location }
