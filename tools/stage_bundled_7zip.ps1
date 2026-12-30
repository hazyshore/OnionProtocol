param(
    [string]$DistDir = (Join-Path $PSScriptRoot "..\dist\v2-nuitka\main.dist"),
    [string]$SourceDir = "",
    [ValidateSet('7-Zip', '7zip')]
    [string]$TargetName = '7-Zip'
)

$ErrorActionPreference = "Stop"

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$requiredFiles = @("7z.exe", "7z.dll", "License.txt")
$optionalFiles = @("readme.txt", "History.txt", "COPYING.LESSER.txt", "SOURCE.txt")
if ([string]::IsNullOrWhiteSpace($SourceDir)) {
    $SourceDir = Join-Path $repoRoot "third_party\7zip"
}
# Keep the unmodified upstream archive with its matching Windows x64 binaries.
$pinned = @{}
if ((Resolve-Path -LiteralPath $SourceDir).Path -eq (Join-Path $repoRoot "third_party\7zip")) {
    $pinned = @{
        "7z.exe" = "2bff20bd679d45166b8c2d039044a4ca16189e6d69ff9c82345b4c1306986ec4"
        "7z.dll" = "9657871fdd714c96a3a21f59abf04abb14944516c2a10c8cb606c12a71a75957"
        "7z2601-src.tar.xz" = "b2389e0e930b2f9a348cf0fe7d9870a46482a8ec044ee0bdf42e2136db31c3d6"
    }
    $requiredFiles += @("COPYING.LESSER.txt", "SOURCE.txt", "7z2601-src.tar.xz")
}

foreach ($name in $requiredFiles) {
    $path = Join-Path $SourceDir $name
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Missing bundled 7-Zip file: $path"
    }
    if ($pinned.ContainsKey($name) -and (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $pinned[$name]) {
        throw "Bundled 7-Zip 26.01 checksum mismatch: $path"
    }
}

if (-not (Test-Path -LiteralPath $DistDir -PathType Container)) {
    throw "Nuitka/PyInstaller dist dir does not exist: $DistDir"
}

$targetDir = Join-Path $DistDir "tools\$TargetName"
New-Item -ItemType Directory -Force -Path $targetDir | Out-Null

foreach ($name in (($requiredFiles + $optionalFiles) | Select-Object -Unique)) {
    $sourcePath = Join-Path $SourceDir $name
    if (Test-Path -LiteralPath $sourcePath -PathType Leaf) {
        Copy-Item -LiteralPath $sourcePath -Destination (Join-Path $targetDir $name) -Force
    }
}

Write-Host ("Bundled 7-Zip staged: {0}" -f $targetDir)
