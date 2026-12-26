param(
    [string]$Configuration = "Release",
    [string]$OutputDir = ""
)

$ErrorActionPreference = "Stop"
$repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$project = Join-Path $PSScriptRoot "plugin_metadata_host\OnionProtocol.PluginMetadataHost.csproj"
if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    $OutputDir = Join-Path $repoRoot "third_party\plugin_metadata"
}
dotnet publish $project -c $Configuration -r win-x64 --self-contained true -p:PublishSingleFile=true -p:DebugType=None -o $OutputDir
if ($LASTEXITCODE -ne 0) {
    throw "Plugin metadata host publish failed with exit code $LASTEXITCODE"
}
if (-not (Test-Path -LiteralPath (Join-Path $OutputDir "OnionProtocol.PluginMetadataHost.exe") -PathType Leaf)) {
    throw "Plugin metadata host publish did not produce OnionProtocol.PluginMetadataHost.exe"
}
$licenseSource = Join-Path $repoRoot "tools\plugin_metadata_host\LICENSE-Mono.Cecil.txt"
Copy-Item -LiteralPath $licenseSource -Destination (Join-Path $OutputDir "LICENSE-Mono.Cecil.txt") -Force
@(
    "OnionProtocol.PluginMetadataHost is a self-contained .NET 8 static metadata reader.",
    "It uses Mono.Cecil 0.11.6 and never loads or executes plugin assemblies."
) | Set-Content -LiteralPath (Join-Path $OutputDir "README.txt") -Encoding utf8
Get-ChildItem -LiteralPath $OutputDir -File | Where-Object { $_.Name -ne "SHA256SUMS.txt" } | ForEach-Object {
    $digest = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    "$digest  $($_.Name)"
} | Set-Content -LiteralPath (Join-Path $OutputDir "SHA256SUMS.txt") -Encoding ascii
Write-Host "Plugin metadata host published to $OutputDir"
