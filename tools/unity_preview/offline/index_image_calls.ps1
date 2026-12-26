# Read-only index of Unity 5 image calls in the exact KK assembly pinned by
# the player. Avoid enumerating every method body on each card open.
param([Parameter(Mandatory=$true)][string]$Root)
$ErrorActionPreference='Stop'
$assets=Join-Path $PSScriptRoot '../UnityPreview/Assets/Resources'
$pins=(Get-Content (Join-Path $assets 'PluginPins.json') -Raw | ConvertFrom-Json).files
function Get-VerifiedAssembly([string]$Name) {
    $match=@($pins | Where-Object {$_.game -eq 'KK' -and [IO.Path]::GetFileNameWithoutExtension($_.file) -eq $Name})
    if($match.Count -ne 1){throw $Name}
    $path=Join-Path $Root $match[0].file
    if((Get-FileHash -LiteralPath $path).Hash -ne $match[0].sha){throw $Name}
    return $path
}
$null=[Reflection.Assembly]::LoadFrom((Get-VerifiedAssembly 'Mono.Cecil'))
$source=Get-VerifiedAssembly 'Assembly-CSharp'
$asm=[Mono.Cecil.AssemblyDefinition]::ReadAssembly($source)
try {
    $targets=@('System.Boolean UnityEngine.Texture2D::LoadImage(System.Byte[])','System.Byte[] UnityEngine.Texture2D::EncodeToPNG()')
    $tokens=foreach($t in $asm.MainModule.GetTypes()){
        foreach($m in $t.Methods){
            if(!$m.HasBody){continue}
            $calls=$m.Body.Instructions.Operand.FullName
            if($calls -contains $targets[0] -or $calls -contains $targets[1]){$m.MetadataToken.ToInt32()}
        }
    }
    if(!$tokens){throw 'No legacy image calls'}
    $index=@{sha=(Get-FileHash -LiteralPath $source).Hash.ToLowerInvariant();methods=@($tokens)}
    [IO.File]::WriteAllText((Join-Path $assets 'LegacyImageCalls.json'),($index | ConvertTo-Json -Compress))
    Write-Output "Indexed $($tokens.Count) methods"
}finally{$asm.Dispose()}
