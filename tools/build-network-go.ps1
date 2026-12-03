param([string]$Go = 'go')
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$moduleRoot = Join-Path $projectRoot 'modules/network-forensics'
New-Item -ItemType Directory -Force -Path (Join-Path $moduleRoot 'tools') | Out-Null
Push-Location -LiteralPath (Join-Path $moduleRoot 'engine-go')
try {
    & $Go build -mod=readonly -trimpath '-ldflags=-s -w' -o '../tools/NetworkCore.exe' .
    if ($LASTEXITCODE -ne 0) { throw 'Go network core build failed.' }
    $items = & $Go list -mod=readonly -deps -f '{{with .Module}}{{.Dir}}|{{.Path}}|{{.Version}}{{end}}' . | Select-Object -Unique
    if ($LASTEXITCODE -ne 0) { throw 'Go dependency inventory failed.' }
    $noticeRoot = Join-Path $moduleRoot 'third-party-licenses/go'
    New-Item -ItemType Directory -Force -Path $noticeRoot | Out-Null
    $inventory = @()
    foreach ($item in $items) {
        $fields = $item.Split('|')
        if ($fields.Count -ne 3 -or -not $fields[0] -or -not $fields[2]) { continue }
        $inventory += @{ name=$fields[1]; version=$fields[2] }
        $target = Join-Path $noticeRoot ($fields[1].Replace('/','_') + '@' + $fields[2])
        New-Item -ItemType Directory -Force -Path $target | Out-Null
        Get-ChildItem -LiteralPath $fields[0] -File | Where-Object { $_.Name -match '^(LICENSE|COPYING|NOTICE|COPYRIGHT)' } | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $target -Force }
    }
    $inventory | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $noticeRoot 'inventory.json') -Encoding utf8
    & $Go version -m '../tools/NetworkCore.exe' | Set-Content -LiteralPath (Join-Path $noticeRoot 'build-info.txt') -Encoding utf8
    $goRuntimeRoot = & $Go env GOROOT
    Copy-Item -LiteralPath (Join-Path $goRuntimeRoot 'LICENSE') -Destination (Join-Path $noticeRoot 'Go-LICENSE') -Force
} finally { Pop-Location }
