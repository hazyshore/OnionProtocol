param(
    [ValidatePattern('^3\.\d{1,5}\.\d{1,5}$')]
    [string]$Version = '3.0.0',
    [ValidateSet('dev', 'alpha', 'stable')]
    [string]$Channel = 'dev',
    [string]$Go = 'go',
    [string]$InnoCompiler = '',
    [string]$Aria2Archive = '',
    [string]$PreviewRuntime = '',
    [ValidateRange(0,65535)][int]$PreviewNumber = 0,
    [string]$GoWinRes = 'go-winres',
    [string]$LocalOutput = '',
    [switch]$PortableOnly,
    [string]$ManifestUrl = '',
    [string]$DownloadUrl = '',
    [string[]]$Notes = @(),
    [switch]$StampBuild,
    [switch]$Mandatory
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$stage = Join-Path $repo 'dist\onionprotocol-v3-native'
$installer = Join-Path $repo 'installer'
$setupDir = $installer
$compilerOptions = @()
if ($PortableOnly -and !$PreviewNumber) {
    throw '仅构建免安装包需要指定编号预览版'
}
if ($PreviewNumber -and (!$LocalOutput -or !$PreviewRuntime -or $Channel -ne 'dev')) {
    throw '编号预览版需要本地独立输出目录及完整的预览组件'
}
if ($StampBuild) {
    # One random ID per distribution, shared by all copies. No machine or user data.
    $distributionID = 'OP3-' + [guid]::NewGuid().ToString('N').Substring(0, 16).ToUpperInvariant()
    $compilerOptions += "/DDistributionID=$distributionID"
    Write-Host "Distribution ID: $distributionID"
}
if ($LocalOutput) {
    if ($Channel -ne 'dev' -or $DownloadUrl -or $ManifestUrl) { throw '隔离输出仅支持本地开发构建' }
    $setupDir = (New-Item -ItemType Directory -Path $LocalOutput).FullName
    $stage = Join-Path $setupDir 'OnionProtocol.V3'
    $compilerOptions += "/O$setupDir"
}
$display = if ($Channel -eq 'stable') { $Version } else { "$Version-$Channel" }
$fileVersion = $Version
if ($PreviewNumber) {
    $display = "$Version-pre.$PreviewNumber"
    $fileVersion = "$Version.$PreviewNumber"
}
$date = [DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(8)).ToString('yyyy-MM-dd')

foreach ($url in @($ManifestUrl, $DownloadUrl)) {
    if ($url -and $url -notmatch '^https://[^\s]+$') { throw '发布清单和安装包地址必须使用 HTTPS' }
}
if ($ManifestUrl -and $Channel -ne 'dev' -and !$DownloadUrl) { throw '自定义更新清单需要指定安装包的 HTTPS 下载地址（-DownloadUrl）' }

if (!$PortableOnly -and !$InnoCompiler) {
    $compiler = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($compiler) { $InnoCompiler = $compiler.Source }
    else {
        $InnoCompiler = @(
            (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe')
            (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe')
        ) | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    }
}
if (!$PortableOnly -and (!$InnoCompiler -or !(Test-Path -LiteralPath $InnoCompiler -PathType Leaf))) {
    throw '未找到 Inno Setup 编译器，请使用 -InnoCompiler 指定 ISCC.exe'
}
New-Item -ItemType Directory -Force -Path $stage | Out-Null
# The installer and portable archive must use the same set of files.
$notices = Join-Path $stage 'notices'
New-Item -ItemType Directory -Force -Path $notices | Out-Null
Copy-Item -LiteralPath (Join-Path $repo 'LICENSE') -Destination (Join-Path $notices 'OnionProtocol.txt') -Force
Copy-Item -LiteralPath (Join-Path $repo 'resources/licenses/KKSceneTimelineInfo-NOTICE.txt') -Destination $notices -Force
Copy-Item -LiteralPath (Join-Path $repo 'resources/licenses/InnoSetup-ChineseSimplified-MIT.txt') -Destination $notices -Force
foreach ($file in @('depth/LICENSE-Depth-Anything.txt', 'depth/LICENSE-ONNXRuntime.txt', 'depth/ThirdPartyNotices.txt', 'model/LICENSE.txt', 'modthumb/LICENSES.txt')) {
    $target = Join-Path $notices $file
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target) | Out-Null
    Copy-Item -LiteralPath (Join-Path $repo "frontend/vendor/$file") -Destination $target -Force
}
& "$PSScriptRoot\stage_bundled_7zip.ps1" -DistDir $stage -TargetName '7zip'
& "$PSScriptRoot\stage_bundled_aria2.ps1" -Destination (Join-Path $stage 'tools\aria2') -Archive $Aria2Archive

$monoTorrent = Join-Path $stage 'tools\monotorrent'
& "$PSScriptRoot\build_monotorrent_host.ps1" -OutputDir $monoTorrent
$monoFiles = @('OnionProtocol.MonoTorrentHost.exe', 'LICENSE', 'README.txt')
foreach ($name in $monoFiles[1..2]) {
    Copy-Item -LiteralPath (Join-Path $repo "third_party\monotorrent\$name") -Destination $monoTorrent -Force
}
$monoFiles | ForEach-Object {
    $digest = (Get-FileHash -LiteralPath (Join-Path $monoTorrent $_) -Algorithm SHA256).Hash.ToLowerInvariant()
    "$digest  $_"
} | Set-Content -LiteralPath (Join-Path $monoTorrent 'SHA256SUMS.txt') -Encoding ascii
& "$PSScriptRoot\build_plugin_metadata_host.ps1" -OutputDir (Join-Path $stage 'tools\plugin_metadata')

$previousCGO = $env:CGO_ENABLED
$previousGOOS = $env:GOOS
$previousGOARCH = $env:GOARCH
$definition = $null
Push-Location -LiteralPath $repo
try {
    $env:CGO_ENABLED = '0'
    $env:GOOS = 'windows'
    $env:GOARCH = 'amd64'
    $about = 'onionprotocol-desktop/internal/desktop'
    $link = "-s -w -H windowsgui -X $about.aboutBuildVersion=$display -X $about.aboutBuildDate=$date -X $about.aboutBuildChannel=$Channel"
    if ($ManifestUrl) { $link += " -X $about.aboutBuildManifestURL=$ManifestUrl" }
    if ($StampBuild) { $link += " -X $about.aboutDistributionID=$distributionID" }
    & $Go build -tags 'production,wv2runtime.embed' -trimpath -buildvcs=false -ldflags $link -o (Join-Path $stage 'OnionProtocol.V3.exe') .
    if ($LASTEXITCODE -ne 0) { throw "Go 编译失败（$LASTEXITCODE）" }
    if ($PreviewNumber) {
        # Update the staged executable only. Keep the default resource available
        # to go run and ordinary builds, which cannot link two .rsrc sections.
        $definition = Join-Path $repo ("op_preview_" + [guid]::NewGuid().ToString('N') + ".json")
        $resources = Get-Content -LiteralPath 'winres.json' -Raw -Encoding UTF8 | ConvertFrom-Json
        $resources.RT_VERSION.'#1'.'0409'.info.'0409'.FileDescription = "洋葱协议 V3 · Pre $PreviewNumber"
        $resources | Add-Member -NotePropertyName RT_MANIFEST -NotePropertyValue @{
            '#1' = @{ '0409' = @{ 'dpi-awareness' = 'per monitor v2'; 'use-common-controls-v6' = $true } }
        }
        [IO.File]::WriteAllText($definition, ($resources | ConvertTo-Json -Depth 10), [Text.UTF8Encoding]::new($false))
        & $GoWinRes patch --in $definition --delete --no-backup --file-version $fileVersion --product-version $display (Join-Path $stage 'OnionProtocol.V3.exe')
        if ($LASTEXITCODE -ne 0) { throw '写入 Windows 版本资源失败' }
    }
}
finally {
    if ($definition -and (Test-Path -LiteralPath $definition -PathType Leaf)) {
        Remove-Item -LiteralPath $definition
    }
    $env:CGO_ENABLED = $previousCGO
    $env:GOOS = $previousGOOS
    $env:GOARCH = $previousGOARCH
    Pop-Location
}

$previewArgs = @()
if ($PreviewRuntime) {
    $PreviewRuntime = (Resolve-Path -LiteralPath $PreviewRuntime).Path
    & python -X utf8 "$PSScriptRoot/unity_preview/stage_runtime.py" verify $PreviewRuntime
    if ($LASTEXITCODE -ne 0) { throw '角色预览组件校验失败' }
    if ($LocalOutput) {
        $bundle = Join-Path $stage 'unity-preview'
        Copy-Item -LiteralPath $PreviewRuntime -Destination $bundle -Recurse
        & python -X utf8 "$PSScriptRoot/unity_preview/stage_runtime.py" verify $bundle
        if ($LASTEXITCODE -ne 0) { throw '本地预览组件复制失败' }
        $PreviewRuntime = $bundle
        $guide = [IO.File]::ReadAllText("$PSScriptRoot/unity_preview/offline/PREVIEW.zh-CN.txt")
        [IO.File]::WriteAllText((Join-Path $stage '预览说明.txt'), $guide.Replace('{VERSION}', $display))
        $previewArgs += '/DIncludePreviewGuide'
    }
    $previewArgs += "/DPreviewRuntime=$PreviewRuntime"
}
if ($PortableOnly) {
    & python -X utf8 "$PSScriptRoot/unity_preview/offline/review_package.py" $setupDir --portable-version $display
    if ($LASTEXITCODE -ne 0) { throw '免安装 ZIP 打包或校验失败' }
    return
}
& $InnoCompiler @compilerOptions @previewArgs "/DReleaseVersion=$fileVersion" "/DDisplayVersion=$display" "/DStageDir=$stage" (Join-Path $installer 'OnionProtocol.V3.iss')
if ($LASTEXITCODE -ne 0) { throw "Inno Setup 编译失败（$LASTEXITCODE）" }
$setup = Join-Path $setupDir "OnionProtocol.V3.Setup-$display.exe"
Get-Item -LiteralPath $setup
if ($StampBuild) {
    $checksum = (Get-FileHash -Algorithm SHA256 -LiteralPath $setup).Hash.ToLowerInvariant()
    "$checksum  $([IO.Path]::GetFileName($setup))" | Set-Content -LiteralPath (Join-Path $setupDir "$distributionID.sha256") -Encoding ascii
}
if ($DownloadUrl) {
    $manifest = [ordered]@{
        channel = $Channel
        version = $display
        display_version = $display
        release_date = $date
        download_url = $DownloadUrl
        sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $setup).Hash.ToLowerInvariant()
        notes = $Notes
        mandatory = [bool]$Mandatory
    }
    $file = Join-Path $installer "latest-v3-$Channel.json"
    $manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $file -Encoding utf8NoBOM
    Get-Item -LiteralPath $file
}
