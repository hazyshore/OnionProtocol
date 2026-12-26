param([string]$Editor="C:\Program Files\Unity\Hub\Editor\2022.3.22f1\Editor\Unity.exe",[switch]$Native,[switch]$ProbeRig,[switch]$Isolate,
      [ValidatePattern('^[a-zA-Z0-9-]{1,48}$')][string]$TestFolder)
$ErrorActionPreference="Stop"
$repo=(Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$out=(New-Item -ItemType Directory -Path (Join-Path $repo 'build/unity-preview') -Force).FullName
$project=(Join-Path $PSScriptRoot 'UnityPreview')
if($TestFolder){$out=(New-Item -ItemType Directory -Path (Join-Path $out $TestFolder) -Force).FullName}
elseif($Native){$out=(New-Item -ItemType Directory -Path (Join-Path $out 'native') -Force).FullName}
if ($Isolate -or $ProbeRig) {
    if (!$TestFolder) { throw "Isolated builds require a new TestFolder" }
    $scratch=(New-Item -ItemType Directory -Path (Join-Path $out 'Project')).FullName
    foreach ($name in @('Assets','Packages','ProjectSettings')) {
        Copy-Item -LiteralPath (Join-Path $project $name) -Destination $scratch -Recurse
    }
    $project=$scratch
    if ($ProbeRig) {
        $code=Join-Path $project 'Assets/Runtime'
        Copy-Item -LiteralPath "$PSScriptRoot/offline/LiveRigProbe.cs" -Destination $code
        $actor=Join-Path $code 'Actor.cs'
        $surface=Join-Path $code 'SharedSurface.cs'
        $actorText=[IO.File]::ReadAllText($actor)
        $surfaceText=[IO.File]::ReadAllText($surface)
        $marker='if(details)RenderDepth(w,h);'
        if(!$actorText.Contains('mesh.UploadMeshData(true);') -or !$surfaceText.Contains($marker)){throw 'Rig probe markers changed'}
        [IO.File]::WriteAllText($actor,$actorText.Replace('mesh.UploadMeshData(true);','mesh.UploadMeshData(false);'))
        [IO.File]::WriteAllText($surface,$surfaceText.Replace($marker,'if((flags&2)!=0)LiveRigProbe.Measure(current,eyeUV[4],face.EyeOpen);'+$marker))
    }
}
$env:OP_PLAYER=Join-Path $out 'Player/OnionPreview.exe'
$log=Join-Path $out 'unity-build.log'
$editorArgs=@('-batchmode','-quit','-nographics','-projectPath',('"' + $project + '"'),'-buildTarget','Win64','-executeMethod','PreviewBuild.Build','-logFile',('"'+$log+'"'))
$p=Start-Process -FilePath $Editor -ArgumentList $editorArgs -Wait -PassThru -WindowStyle Hidden
if ($p.ExitCode -ne 0) {
 Select-String -Path $log -Pattern 'error CS|Shader error|Exception|Build failed|Aborting batchmode'|Select-Object -Last 12
 throw "Unity build exited $($p.ExitCode). $log"
}
Get-Item $env:OP_PLAYER |Select-Object FullName,Length
