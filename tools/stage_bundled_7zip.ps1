param(
    [string]$DistDir = (Join-Path $PSScriptRoot "..\dist\v2-nuitka\main.dist"),
    [string]$SourceDir = "",
    [ValidateSet('7-Zip', '7zip')]
    [string]$TargetName = '7-Zip'
)

$ErrorActionPreference = "Stop"

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$requiredFiles = @("7z.exe", "7z.dll", "License.txt")
if ([string]::IsNullOrWhiteSpace($SourceDir)) {
    $SourceDir = Join-Path $repoRoot "third_party\7zip"
    $requiredFiles += @("COPYING.LESSER.txt", "SOURCE.txt")
}

foreach ($name in $requiredFiles) {
    $path = Join-Path $SourceDir $name
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Missing bundled 7-Zip file: $path"
    }
}

if (-not (Test-Path -LiteralPath $DistDir -PathType Container)) {
    throw "Nuitka/PyInstaller dist dir does not exist: $DistDir"
}

$targetDir = Join-Path $DistDir "tools\$TargetName"
New-Item -ItemType Directory -Force -Path $targetDir | Out-Null

foreach ($name in @("7z.exe", "7z.dll", "License.txt", "readme.txt", "History.txt", "COPYING.LESSER.txt", "SOURCE.txt")) {
    $sourcePath = Join-Path $SourceDir $name
    if (Test-Path -LiteralPath $sourcePath -PathType Leaf) {
        Copy-Item -LiteralPath $sourcePath -Destination (Join-Path $targetDir $name) -Force
    }
}

Write-Host ("Bundled 7-Zip staged: {0}" -f $targetDir)
