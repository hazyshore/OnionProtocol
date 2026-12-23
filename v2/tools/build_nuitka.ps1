<#
.SYNOPSIS
    Build the Windows standalone distribution with all runtime resources.

.DESCRIPTION
    The plugin cloud public key is runtime data (not Python source). Nuitka
    does not discover it automatically, so this entry point includes it
    explicitly and fails the build if the resulting distribution is missing
    the key. The key is public verification material and is safe to ship.
#>
[CmdletBinding()]
param(
    [string]$ProjectRoot = "",
    [string]$OutputDir = '',
    [string]$Python = 'python',
    [switch]$NoBuild
)

$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($ProjectRoot)) {
    $ProjectRoot = Split-Path -Parent $PSScriptRoot
}
$ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path
if (Test-Path -LiteralPath (Join-Path $ProjectRoot 'v2\main.py') -PathType Leaf) {
    $ProjectRoot = Join-Path $ProjectRoot 'v2'
}
$SharedRoot = Split-Path -Parent $ProjectRoot
if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    $OutputDir = Join-Path $SharedRoot 'dist\v2-nuitka'
}
$mainFile = Join-Path $ProjectRoot 'main.py'
$iconFile = Join-Path $SharedRoot 'icon.ico'
$publicKey = Join-Path $SharedRoot 'resources\plugin_cloud_public_key.pem'

foreach ($required in @($mainFile, $iconFile, $publicKey)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required build input is missing: $required"
    }
}

$distDir = Join-Path $OutputDir 'main.dist'
$distKey = Join-Path $distDir 'resources\plugin_cloud_public_key.pem'
$pythonExecutable = if (Test-Path -LiteralPath $Python -PathType Leaf) {
    (Resolve-Path -LiteralPath $Python).ProviderPath
} else {
    $command = Get-Command -Name $Python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $command) {
        throw "Python interpreter not found: $Python. Activate a build environment or pass -Python with its executable path."
    }
    $command.Source
}

if (-not $NoBuild) {
    New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
    $arguments = @(
        '-m', 'nuitka', $mainFile,
        '--standalone',
        '--enable-plugin=pyside6',
        '--windows-console-mode=disable',
        "--windows-icon-from-ico=$iconFile",
        '--assume-yes-for-downloads',
        '--nofollow-import-to=UnityPy',
        '--no-deployment-flag=excluded-module-usage',
        '--include-package=cryptography',
        '--include-package=cffi',
        '--include-package=pycparser',
        '--include-package=msgpack',
        '--include-package=PIL',
        '--include-package=requests',
        '--include-package=bs4',
        '--include-package=lxml',
        '--include-package=soupsieve',
        '--include-package=charset_normalizer',
        '--include-package=idna',
        '--include-package=urllib3',
        '--include-package=typing_extensions',
        '--include-package-data=certifi',
        "--include-data-dir=$(Join-Path $SharedRoot 'icons')=icons",
        "--include-data-dir=$(Join-Path $SharedRoot 'themes')=themes",
        "--include-data-dir=$(Join-Path $SharedRoot 'locales')=locales",
        "--include-data-file=$iconFile=icon.ico",
        "--include-data-file=$publicKey=resources/plugin_cloud_public_key.pem",
        "--output-dir=$OutputDir",
        '--output-filename=OnionProtocol.exe',
        '--lto=no'
    )
    & $pythonExecutable @arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Nuitka build failed with exit code $LASTEXITCODE"
    }
}

if (-not (Test-Path -LiteralPath $distKey -PathType Leaf)) {
    throw "Build validation failed: missing $distKey"
}

$sourceHash = (Get-FileHash -LiteralPath $publicKey -Algorithm SHA256).Hash
$distHash = (Get-FileHash -LiteralPath $distKey -Algorithm SHA256).Hash
if ($sourceHash -ne $distHash) {
    throw "Build validation failed: public key hash differs (source=$sourceHash, dist=$distHash)"
}

$sitePackages = & $pythonExecutable -c "import sysconfig; print(sysconfig.get_paths()['purelib'])"
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($sitePackages)) {
    throw "Unable to query site-packages from: $pythonExecutable"
}
if (-not (Test-Path -LiteralPath $sitePackages -PathType Container)) {
    throw "Unable to locate Python site-packages: $sitePackages"
}

$vendorDir = Join-Path $distDir 'vendor'
New-Item -ItemType Directory -Force -Path $vendorDir | Out-Null
$vendorPackages = @(
    'UnityPy', 'fsspec', 'attrs', 'attr', 'lz4', 'PIL',
    'texture2ddecoder', 'etcpak', 'astc_encoder', 'archspec',
    'fmod_toolkit', 'pyfmodex'
)
foreach ($name in $vendorPackages) {
    $source = Join-Path $sitePackages $name
    if (-not (Test-Path -LiteralPath $source -PathType Container)) {
        throw "Required UnityPy vendor package is missing: $source"
    }
    Copy-Item -LiteralPath $source -Destination $vendorDir -Recurse -Force
}

$vendorMetadataPatterns = @(
    'unitypy-*.dist-info', 'fsspec-*.dist-info', 'attrs-*.dist-info',
    'lz4-*.dist-info', 'pillow-*.dist-info', 'texture2ddecoder-*.dist-info',
    'etcpak-*.dist-info', 'astc_encoder_py-*.dist-info',
    'archspec-*.dist-info', 'fmod_toolkit-*.dist-info',
    'pyfmodex-*.dist-info', 'brotli-*.dist-info'
)
foreach ($pattern in $vendorMetadataPatterns) {
    $matches = @(Get-ChildItem -LiteralPath $sitePackages -Directory -Filter $pattern)
    if ($matches.Count -eq 0) {
        throw "Required UnityPy vendor metadata is missing: $pattern"
    }
    foreach ($match in $matches) {
        Copy-Item -LiteralPath $match.FullName -Destination $vendorDir -Recurse -Force
    }
}

$brotliModule = Join-Path $sitePackages 'brotli.py'
$brotliBinaries = @(Get-ChildItem -LiteralPath $sitePackages -File -Filter '_brotli*.pyd')
if (-not (Test-Path -LiteralPath $brotliModule -PathType Leaf) -or $brotliBinaries.Count -eq 0) {
    throw "Required UnityPy Brotli runtime is missing from $sitePackages"
}
Copy-Item -LiteralPath $brotliModule -Destination $vendorDir -Force
foreach ($binary in $brotliBinaries) {
    Copy-Item -LiteralPath $binary.FullName -Destination $vendorDir -Force
}

Write-Host "Nuitka distribution validated: $distKey"
Write-Host "UnityPy vendor runtime staged: $vendorDir"
