param(
    [string]$Configuration = "Release",
    [string]$OutputDir = ""
)

$ErrorActionPreference = "Stop"
$repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$project = Join-Path $PSScriptRoot "monotorrent_host\OnionProtocol.MonoTorrentHost.csproj"
if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    $OutputDir = Join-Path $repoRoot "third_party\monotorrent"
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
dotnet publish $project -c $Configuration -r win-x64 --self-contained true -p:PublishSingleFile=true -p:DebugType=None -o $OutputDir
if ($LASTEXITCODE -ne 0) {
    throw "MonoTorrent host publish failed with exit code $LASTEXITCODE"
}
if (-not (Test-Path -LiteralPath (Join-Path $OutputDir "OnionProtocol.MonoTorrentHost.exe") -PathType Leaf)) {
    throw "MonoTorrent host publish did not produce OnionProtocol.MonoTorrentHost.exe"
}

Write-Host "MonoTorrent host published to $OutputDir"
