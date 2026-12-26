$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent $PSScriptRoot
$goExe = Get-Command go.exe -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1 -ExpandProperty Source

if (-not $goExe) {
    $goRoots = @($env:GOROOT, (Join-Path $env:ProgramFiles 'Go'))
    foreach ($root in $goRoots) {
        if ($root) {
            $candidate = Join-Path $root 'bin\go.exe'
            if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                $goExe = $candidate
                break
            }
        }
    }
}

if (-not $goExe) {
    $arch = @{ X64 = 'amd64'; Arm64 = 'arm64'; X86 = '386' }[
        [string][System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture
    ]
    $moduleCaches = @(
        $env:GOMODCACHE
        foreach ($goPath in ($env:GOPATH -split ';')) {
            if ($goPath) { Join-Path $goPath 'pkg\mod' }
        }
        Join-Path $env:USERPROFILE 'go\pkg\mod'
    )

    $toolchains = foreach ($cache in ($moduleCaches | Select-Object -Unique)) {
        if ($cache) {
            $toolchainDir = Join-Path $cache 'golang.org'
            if (Test-Path -LiteralPath $toolchainDir -PathType Container) {
                Get-ChildItem -LiteralPath $toolchainDir -Directory -Filter "toolchain@*-go*.windows-$arch"
            }
        }
    }
    $goExe = $toolchains |
        Where-Object { $_.Name -match '-go\d+\.\d+\.\d+\.windows-' } |
        Sort-Object { [version]([regex]::Match($_.Name, '-go(\d+\.\d+\.\d+)').Groups[1].Value) } -Descending |
        ForEach-Object { Join-Path $_.FullName 'bin\go.exe' } |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
        Select-Object -First 1
}

if (-not $goExe) {
    Write-Error 'Go was not found. Install Go 1.24.6 or later, then try again.'
}

Write-Host "Starting OnionProtocol V3 with $goExe"
$previousCGO = $env:CGO_ENABLED
Push-Location -LiteralPath $repo
try {
    $env:CGO_ENABLED = '0'
    & $goExe run -tags production . @args
    exit $LASTEXITCODE
} finally {
    $env:CGO_ENABLED = $previousCGO
    Pop-Location
}
