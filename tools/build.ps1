param([switch]$SkipTests, [switch]$FrameworkDependent, [switch]$SkipPythonBuild, [switch]$CreateArchives)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $projectRoot
try {
    if (-not $SkipPythonBuild) { & (Join-Path $PSScriptRoot 'build-python-modules.ps1'); if ($LASTEXITCODE -ne 0) { throw 'Local modules build failed.' } }
    if (-not $SkipPythonBuild) { & (Join-Path $PSScriptRoot 'build-network-module.ps1'); if ($LASTEXITCODE -ne 0) { throw 'Network module build failed.' } }
    if (-not $SkipTests) {
        & (Join-Path $PSScriptRoot 'check.ps1')
        if ($LASTEXITCODE -ne 0) { throw 'Source checks failed.' }
    }
    $flavor = if ($FrameworkDependent) { 'framework-dependent' } else { 'standalone' }
    $moduleVersion = (Get-Content -LiteralPath 'toolkit.json' -Raw | ConvertFrom-Json).version
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $destination = Join-Path $projectRoot "artifacts/PackageTrace-$moduleVersion-win-x64-$flavor-$stamp"
    $moduleDestination = Join-Path $destination 'modules/package-acquire'
    New-Item -ItemType Directory -Path $moduleDestination -Force | Out-Null
    $selfContained = if ($FrameworkDependent) { 'false' } else { 'true' }
    dotnet publish hosts/standalone-windows/PackageTrace.csproj -c Release -r win-x64 --self-contained $selfContained -p:RuntimeFrameworkVersion=8.0.31 -p:PublishSingleFile=false -p:DebugType=None -o $destination
    if ($LASTEXITCODE -ne 0) { throw 'Desktop publish failed.' }
    dotnet publish modules/package-acquire/engine/PackageAcquire.Worker/PackageAcquire.Worker.csproj -c Release -r win-x64 --self-contained $selfContained -p:RuntimeFrameworkVersion=8.0.31 -p:PublishSingleFile=false -p:DebugType=None -o (Join-Path $moduleDestination 'runtime')
    if ($LASTEXITCODE -ne 0) { throw 'Worker publish failed.' }
    Copy-Item -LiteralPath 'modules/package-acquire/ui' -Destination $moduleDestination -Recurse
    Copy-Item -LiteralPath 'modules/package-acquire/module.json' -Destination $moduleDestination
    $desktopModule = Join-Path $moduleDestination 'desktop'
    New-Item -ItemType Directory -Path $desktopModule -Force | Out-Null
    foreach ($component in @('PackageAcquire.Browser.Wpf.dll','Microsoft.Web.WebView2.Core.dll','Microsoft.Web.WebView2.Wpf.dll','WebView2Loader.dll')) {
        Copy-Item -LiteralPath (Join-Path $destination $component) -Destination $desktopModule
    }
    Copy-Item -LiteralPath 'README.md','VALIDATION.md','THIRD-PARTY-NOTICES.md','LICENSE' -Destination $destination
    $guideHtml = [IO.File]::ReadAllText((Join-Path $projectRoot 'modules/mobile-forensics/ui/guide.html'))
    $guideHtml = $guideHtml.Replace('href="guide.css"', 'href="modules/mobile-forensics/ui/guide.css"').Replace('src="guide.js"', 'src="modules/mobile-forensics/ui/guide.js"')
    [IO.File]::WriteAllText((Join-Path $destination '手机采集教程.html'), $guideHtml, [Text.UTF8Encoding]::new($false))
    $docsDestination = Join-Path $destination 'docs'
    New-Item -ItemType Directory -Path $docsDestination -Force | Out-Null
    Copy-Item -LiteralPath 'docs/多平台手机采集.md','docs/聊天记录采集设计.md','docs/网络取证集成范围.md' -Destination $docsDestination
    Copy-Item -LiteralPath 'third-party-licenses' -Destination $destination -Recurse
    Copy-Item -LiteralPath 'third-party-licenses' -Destination $moduleDestination -Recurse
    Copy-Item -LiteralPath 'THIRD-PARTY-NOTICES.md' -Destination $moduleDestination
    Copy-Item -LiteralPath 'sdk/module-protocol.md' -Destination $moduleDestination
    foreach ($newModule in @('mobile-forensics','telegram-forensics','network-forensics')) {
        $newDestination = Join-Path $destination "modules/$newModule"
        New-Item -ItemType Directory -Path $newDestination -Force | Out-Null
        foreach ($component in @('runtime','ui','module.json','third-party-licenses')) {
            Copy-Item -LiteralPath "modules/$newModule/$component" -Destination $newDestination -Recurse
        }
        if (Test-Path -LiteralPath "modules/$newModule/tools") { Copy-Item -LiteralPath "modules/$newModule/tools" -Destination $newDestination -Recurse }
        if (Test-Path -LiteralPath "modules/$newModule/SOURCE.json") { Copy-Item -LiteralPath "modules/$newModule/SOURCE.json" -Destination $newDestination }
        if (Test-Path -LiteralPath "modules/$newModule/README.md") { Copy-Item -LiteralPath "modules/$newModule/README.md" -Destination $newDestination }
        Copy-Item -LiteralPath 'sdk/local-module-protocol.md' -Destination $newDestination
        Copy-Item -LiteralPath 'THIRD-PARTY-NOTICES.md' -Destination $newDestination
    }
    Copy-Item -LiteralPath 'toolkit.json' -Destination $destination
    $nugetRoot = Join-Path $env:USERPROFILE '.nuget/packages'
    foreach ($runtimePackage in @('microsoft.netcore.app.runtime.win-x64','microsoft.windowsdesktop.app.runtime.win-x64')) {
        $runtimePath = Join-Path $nugetRoot "$runtimePackage/8.0.31"
        if (Test-Path -LiteralPath $runtimePath) {
            $licensePath = Join-Path $destination "third-party-licenses/$runtimePackage-8.0.31"
            New-Item -ItemType Directory -Path $licensePath -Force | Out-Null
            Get-ChildItem -LiteralPath $runtimePath -File | Where-Object { $_.Name -match 'LICENSE|NOTICE|\.nuspec$' } | Copy-Item -Destination $licensePath
            if ($runtimePackage -eq 'microsoft.netcore.app.runtime.win-x64') { Copy-Item -LiteralPath $licensePath -Destination (Join-Path $moduleDestination 'third-party-licenses') -Recurse }
        }
    }
    $records = Get-ChildItem -LiteralPath $destination -File -Recurse | ForEach-Object {
        [ordered]@{ file = [IO.Path]::GetRelativePath($destination, $_.FullName).Replace('\','/'); sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant() }
    }
    $records | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $destination 'checksums.json') -Encoding utf8
    Write-Output "DELIVERY=$destination"
    if ($CreateArchives) {
        Compress-Archive -LiteralPath $destination -DestinationPath "$destination.zip"
        Compress-Archive -LiteralPath $moduleDestination -DestinationPath "$destination-module.zip"
        foreach ($newModule in @('mobile-forensics','telegram-forensics','network-forensics')) { Compress-Archive -LiteralPath (Join-Path $destination "modules/$newModule") -DestinationPath "$destination-$newModule.zip" }
        Write-Output "ZIP=$destination.zip"
    }
} finally { Pop-Location }

