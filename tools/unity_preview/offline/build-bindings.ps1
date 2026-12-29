param([string]$Python="python",[ValidatePattern('^[a-zA-Z0-9-]+$')][string]$TestFolder)
$ErrorActionPreference='Stop'
$base=(New-Item -ItemType Directory -Force -Path "$PSScriptRoot/../../../build/unity-preview").FullName
if($TestFolder){$base=Join-Path $base $TestFolder}
$dir="$base/offline/binding-build"
[void](New-Item -ItemType Directory -Path $dir -Force)
& $Python "$PSScriptRoot/../character_core/attrs_cache.py" "$dir/_onion_attrs.py"
if($LASTEXITCODE -ne 0){throw "Helper class preparation failed"}
& $Python -m PyInstaller --paths "$dir" --clean --onedir --paths "$PSScriptRoot/.." --collect-data UnityPy --hidden-import UnityPy.resources --console --name OnionBindings --log-level WARN --distpath "$base" --workpath "$dir" --specpath "$dir" --exclude-module tkinter --exclude-module matplotlib --exclude-module scipy --exclude-module pandas --exclude-module torch --exclude-module IPython --exclude-module pytest --exclude-module PyQt5 --exclude-module PySide6 --exclude-module cv2 --exclude-module numba --exclude-module cryptography "$PSScriptRoot/bindings.py"
if($LASTEXITCODE -ne 0){throw "Helper build failed"}
'1' | Set-Content -Encoding ascii -LiteralPath "$base/OnionBindings/character-core.version"
