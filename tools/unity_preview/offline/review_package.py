"""Build an offline portable archive and verify it against the staged files."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import zipfile
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stage_runtime import verify,allowed,digest


def require(ok,msg):
    if not ok:raise ValueError(msg)


def package(base,compile_log=None,portable_version=None):
    require(bool(compile_log) != bool(portable_version),"provide either installer log or portable version")
    stage=base/"OnionProtocol.V3"
    verify(stage/"unity-preview")
    files=sorted(p for p in stage.rglob("*") if p.is_file())
    for f in files:allowed(f)
    paths={str(p.resolve()).casefold() for p in files}
    compiled=set()
    outputs=[]
    version=portable_version
    if compile_log:
        compiled={line.split("Compressing: ",1)[1].strip().casefold()
                  for line in compile_log.read_text("utf-8-sig",errors="replace").splitlines() if "Compressing: " in line}
        require(compiled==paths,"setup input set differs from staged files")
        setup,=base.glob("OnionProtocol.V3.Setup-*.exe")
        version=setup.stem.removeprefix("OnionProtocol.V3.Setup-")
        outputs.append(setup)
    player=stage/"unity-preview/native/Player/OnionPreview_Data/Managed/Onion.Preview.dll"
    require(b"LiveRigProbe" not in player.read_bytes(),"instrumented test player")
    for name in ("OnionProtocol.V3.exe","unity-preview/OnionBindings/OnionBindings.exe"):
        raw=(stage/name).read_bytes().lower()
        for forbidden in (b"kkpreviewworker.exe",b"kkmodmanager-1.0.13.zip",b"modelinstallruntime"):
            require(forbidden not in raw,"legacy reference "+name)
    require((stage/"unity-preview/OnionBindings/character-core.version").read_text("ascii").strip()=="1","core")
    guide=stage/"预览说明.txt"
    require(re.fullmatch(r"3\.\d+\.\d+-pre\.\d+",version) and
            ("V"+version+" ") in guide.read_text("utf-8-sig").splitlines()[0],
            "preview version mismatch in guide")
    zip_path=base/f"OnionProtocol.V{version}-win-x64.zip"
    assets={f.relative_to(base).as_posix():f for f in files}
    with zipfile.ZipFile(zip_path,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for name,file in assets.items():z.write(file,name)
    with zipfile.ZipFile(zip_path) as z:
        require(len(z.namelist())==len(set(z.namelist()))==len(assets),"duplicate files")
        for name in z.namelist():
            with z.open(name) as stream:
                require(hashlib.file_digest(stream,"sha256").hexdigest()==digest(assets[name]),name)
    outputs.extend([zip_path,stage/"OnionProtocol.V3.exe",stage/"unity-preview/files.json"])
    result={p.relative_to(base).as_posix():digest(p) for p in outputs}
    (base/"SHA256SUMS.txt").write_text("".join(f"{h}  {p}\n" for p,h in result.items()),"utf8")
    print(json.dumps(dict(staged=len(paths),installerInputs=len(compiled),zipFiles=len(assets),hashes=result),indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("base",type=Path)
    parser.add_argument("compile_log",type=Path,nargs="?")
    parser.add_argument("--portable-version")
    args=parser.parse_args()
    package(args.base,args.compile_log,args.portable_version)
