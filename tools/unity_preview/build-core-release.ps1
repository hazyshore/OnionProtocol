# Reproducible local RC. Only compile project code and stage its direct dependencies.
[CmdletBinding(DefaultParameterSetName='Build')]
param(
    [Parameter(Mandatory=$true,ParameterSetName='Build')][string]$Editor,
    [Parameter(Mandatory=$true,ParameterSetName='Existing')][string]$Player,
    [Parameter(Mandatory=$true)][string]$NodeLicense,
    [string]$Node = 'node.exe',
    [ValidateRange(1,65535)][int]$PreviewNumber = 2,
    [string]$Aria2Archive = '',
    [string]$GoWinRes = 'go-winres',
    [ValidatePattern('^[a-zA-Z0-9-]{1,35}$')][string]$Batch = ('core-'+(Get-Date -Format 'yyyyMMdd-HHmmss'))
)
$ErrorActionPreference='Stop'
$repo=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$work=Join-Path $repo "build/unity-preview/$Batch"
$destination=Join-Path $repo "build/$Batch-release"
$runtime=Join-Path $work 'runtime'
$log=Join-Path $work 'release.log'
$binary=(Get-Command $Node -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$notice=(Resolve-Path -LiteralPath $NodeLicense).Path
if ((Test-Path -LiteralPath $work) -or (Test-Path -LiteralPath $destination)){
    throw '构建目录已存在，请使用新的批次名'
}
if($PSCmdlet.ParameterSetName -eq 'Build'){
    $editorPath=(Resolve-Path -LiteralPath $Editor).Path
}else{
    $playerPath=(Resolve-Path -LiteralPath $Player).Path
    if(!(Test-Path -LiteralPath (Join-Path $playerPath 'OnionPreview.exe'))){throw '缺少播放器'}
}
Push-Location -LiteralPath $repo
try {
    if ($PSCmdlet.ParameterSetName -eq 'Build'){
        & "$PSScriptRoot/build.ps1" -Editor $editorPath -Native -Isolate -TestFolder $Batch
        $playerPath=Join-Path $work 'Player'
    }
    & "$PSScriptRoot/offline/build-bindings.ps1" -TestFolder $Batch
    & python -X utf8 "$PSScriptRoot/stage_runtime.py" stage $runtime $playerPath (Join-Path $work 'OnionBindings') $binary $notice
    if($LASTEXITCODE){throw '角色运行组件打包失败'}
    & "$repo/tools/build_v3_release.ps1" -Channel dev -PreviewNumber $PreviewNumber -LocalOutput $destination -PreviewRuntime $runtime -Aria2Archive $Aria2Archive -GoWinRes $GoWinRes *> $log
    if($LASTEXITCODE){throw "V3 构建失败，详见 $log"}
    & python -X utf8 "$PSScriptRoot/offline/review_package.py" $destination $log
    if($LASTEXITCODE){throw '安装包清单或免安装 ZIP 校验失败'}
    Write-Output $destination
} finally {
    Pop-Location
}
