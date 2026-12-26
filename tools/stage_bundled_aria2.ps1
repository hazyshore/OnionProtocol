param(
    [Parameter(Mandatory = $true)]
    [string]$Destination,
    [string]$Archive = ''
)

$ErrorActionPreference = 'Stop'
$package = 'aria2-1.37.0-win-64bit-build1'
$release = 'https://github.com/aria2/aria2/releases/tag/release-1.37.0'
$url = "https://github.com/aria2/aria2/releases/download/release-1.37.0/$package.zip"
$expectedHash = '67D015301EEF0B612191212D564C5BB0A14B5B9C4796B76454276A4D28D9B288'
$downloaded = !$Archive
if ($downloaded) {
    $Archive = [IO.Path]::GetTempFileName()
}

try {
    if ($downloaded) {
        curl.exe --fail --silent --show-error --location --retry 2 --connect-timeout 15 --max-time 120 --output $Archive $url
        if ($LASTEXITCODE -ne 0) { throw 'Failed to download the pinned aria2 archive. Pass -Archive to use a local copy.' }
    }
    if ((Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash -ne $expectedHash) {
        throw "aria2 archive does not match the pinned Windows x64 build: $Archive"
    }

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $Archive).Path)
    try {
        $Destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination)
        [IO.Directory]::CreateDirectory($Destination) | Out-Null
        foreach ($name in @('aria2c.exe', 'COPYING', 'LICENSE.OpenSSL')) {
            $entry = $zip.GetEntry("$package/$name")
            if (!$entry) { throw "aria2 archive is missing $name" }
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $Destination $name), $true)
        }
    }
    finally {
        $zip.Dispose()
    }
    @('aria2 1.37.0 Windows x64 build 1', $release, 'https://github.com/aria2/aria2/tree/release-1.37.0') |
        Set-Content -LiteralPath (Join-Path $Destination 'SOURCE.txt') -Encoding ascii
}
finally {
    if ($downloaded) { Remove-Item -LiteralPath $Archive -Force }
}
