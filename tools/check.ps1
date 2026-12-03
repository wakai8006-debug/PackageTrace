param([string]$Python = '', [string]$NetworkPython = '')
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if (-not $Python) { $Python = Join-Path $projectRoot '.tools/runtime/Scripts/python.exe' }
if (-not $NetworkPython) { $NetworkPython = Join-Path $projectRoot '.tools/network-runtime/Scripts/python.exe' }
$previousPath = $env:PYTHONPATH
$previousData = $env:PACKAGETRACE_TG_DATA
$previousId = $env:TG_API_ID
$previousHash = $env:TG_API_HASH
Push-Location -LiteralPath $projectRoot
try {
    Push-Location 'modules/telegram-forensics/frontend'
    try { npm run build; if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' } } finally { Pop-Location }
    dotnet run --project tests/Desktop.Tests/Desktop.Tests.csproj -c Release
    if ($LASTEXITCODE -ne 0) { throw 'Desktop tests failed.' }
    dotnet run --project tests/PackageAcquire.Tests/PackageAcquire.Tests.csproj -c Release
    if ($LASTEXITCODE -ne 0) { throw 'Package module tests failed.' }
    node tests/auto-page.test.mjs
    if ($LASTEXITCODE -ne 0) { throw 'Automatic page tests failed.' }
    & $Python -X utf8 -m unittest discover -s tests -p 'test_*.py' -q
    if ($LASTEXITCODE -ne 0) { throw 'Mobile / local module tests failed.' }
    $env:PYTHONPATH = 'modules/telegram-forensics/engine;sdk/python_runtime;modules/telegram-forensics/tests'
    $env:PACKAGETRACE_TG_DATA = Join-Path $projectRoot '.test-data/tg-unit'
    $env:TG_API_ID = '12345'
    $env:TG_API_HASH = '00000000000000000000000000000000'
    & $Python -X utf8 -m unittest discover -s modules/telegram-forensics/tests -q
    if ($LASTEXITCODE -ne 0) { throw 'Telegram tests failed.' }
    $env:PYTHONPATH = 'modules/network-forensics/engine;sdk/python_runtime'
    & $NetworkPython -X utf8 -m unittest discover -s modules/network-forensics/tests -q
    if ($LASTEXITCODE -ne 0) { throw 'Network tests failed.' }
    Push-Location 'modules/network-forensics/engine-go'
    try { go test -mod=readonly ./...; if ($LASTEXITCODE -ne 0) { throw 'Go tests failed.' } } finally { Pop-Location }
} finally {
    $env:PYTHONPATH = $previousPath
    $env:PACKAGETRACE_TG_DATA = $previousData
    $env:TG_API_ID = $previousId
    $env:TG_API_HASH = $previousHash
    Pop-Location
}
