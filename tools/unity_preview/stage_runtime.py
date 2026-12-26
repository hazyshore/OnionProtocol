"""Stage only standalone preview binaries, their local modules and notices.
Never stage reader caches, game content, legacy readers or editor projects.
"""
import argparse
import hashlib
import importlib.metadata as md
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
IMPORT=re.compile(r"""(?:from\s*|import\s*\(?\s*)["']([.][^"']+)["']""")
BLOCK={"assembly-csharp.dll","kkapi.dll","kksapi.dll","kkpreviewworker.exe","bepinex.dll",
       "koikatu.exe","koikatsusunshine.exe","charastudio.exe","unity.exe"}
SUFFIX={".unity3d",".zipmod",".vmd",".cs",".assetbundle",".log",".tsv",".pdb"}


def digest(path):
    with path.open("rb") as stream:return hashlib.file_digest(stream,"sha256").hexdigest()


def allowed(file):
    if file.is_symlink() or file.name.lower() in BLOCK or file.suffix.lower() in SUFFIX:
        raise ValueError("Unexpected runtime file "+str(file))


def modules(script,seen):
    if script in seen:return
    relative=script.relative_to(ROOT).as_posix()
    if not re.fullmatch(r"frontend/(?:model-[a-z0-9-]+|vendor/model/three)\.js|tools/unity_preview/(?:prepare|offline/runtime_probe)\.mjs",relative):
        raise ValueError("Unexpected module "+relative)
    seen.add(script)
    for name in IMPORT.findall(script.read_text("utf8")):
        modules((script.parent/name).resolve(strict=True),seen)


def licenses(target,helper,node_license):
    target.mkdir()
    shutil.copyfile(node_license,target/"Node.txt")
    shutil.copyfile(ROOT/"frontend/vendor/model/LICENSE.txt",target/"Three.txt")
    shutil.copyfile(ROOT/"tools/unity_preview/UnityPreview/Assets/Resources/BepInEx-LICENSE.txt",target/"BepInEx.txt")
    shutil.copyfile(Path(sys.base_prefix)/"LICENSE.txt",target/"Python.txt")
    units=md.packages_distributions()
    names={"UnityPy","Pillow","PyInstaller","msgpack","numpy","lz4"}
    for f in (helper/"_internal").iterdir():
        names.update(units.get(f.name.split(".")[0],[]))
    records={}
    for name in sorted(names):
        dist=md.distribution(name)
        found=[]
        for file in dist.files or []:
            if not re.fullmatch(r"(?i)(?:licen[sc]e|copying|notice)(?:[-.].*)?",file.name):continue
            if not any(".dist-info" in p for p in file.parts):continue
            path=Path(file.locate())
            if not path.is_file():continue
            label=f"{name}-{len(found)}.txt"
            shutil.copyfile(path,target/label)
            found.append(label)
        records[name]={"version":dist.version,"files":found}
    (target/"python-packages.json").write_text(json.dumps(records,indent=2),"utf8")


def verify(dest):
    manifest=json.loads((dest/"files.json").read_text("utf8"))
    actual={}
    for f in dest.rglob("*"):
        if f.is_file() and f!=dest/"files.json":
            allowed(f)
            actual[f.relative_to(dest).as_posix()]=digest(f)
    if actual!=manifest["sha256"]:raise ValueError("Preview runtime integrity mismatch")
    for key in ("native/Player/UnityPlayer.dll","native/Player/OnionPreview.exe",
                "native/Player/OnionPreview_Data/Managed/Onion.Preview.dll","OnionBindings/OnionBindings.exe",
                "OnionBindings/character-core.version","renderer/node.exe","renderer/tools/unity_preview/prepare.mjs","renderer/package.json"):
        if key not in actual:raise ValueError("Missing "+key)
    if (dest/"OnionBindings/character-core.version").read_text("ascii").strip()!="1":raise ValueError("Unsupported Character Core")
    print(len(actual),"verified files",manifest["node"])


def stage(dest,player,helper,node,node_license):
    if dest.exists():raise FileExistsError(dest)
    scripts=set()
    modules(ROOT/"tools/unity_preview/prepare.mjs",scripts)
    version=subprocess.check_output([node,"-v"],text=True,creationflags=subprocess.CREATE_NO_WINDOW).strip()
    if not re.match(r"^v\d+\.\d+\.\d+$",version):raise ValueError("node")
    if "Node.js is licensed" not in node_license.read_text("utf8"):raise ValueError("Node notice")
    for src,name in ((player,"native/Player"),(helper,"OnionBindings")):
        if not src.is_dir():raise FileNotFoundError(src)
        for file in src.rglob("*"):allowed(file)
        shutil.copytree(src,dest/name)
    renderer=dest/"renderer"
    renderer.mkdir()
    shutil.copyfile(node,renderer/"node.exe")
    (renderer/"package.json").write_text('{"private":true,"type":"module"}\n',"utf8")
    for file in scripts:
        out=renderer/file.relative_to(ROOT)
        out.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(file,out)
    licenses(dest/"notices",helper,node_license)
    inventory={f.relative_to(dest).as_posix():digest(f) for f in sorted(dest.rglob("*")) if f.is_file()}
    (dest/"files.json").write_text(json.dumps({"format":1,"node":version,"sha256":inventory},indent=2),"utf8")
    verify(dest)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    actions=parser.add_subparsers(dest="action",required=True)
    build=actions.add_parser("stage")
    for key in ("dest","player","helper","node","node_license"):build.add_argument(key,type=Path)
    check=actions.add_parser("verify")
    check.add_argument("dest",type=Path)
    args=vars(parser.parse_args())
    (stage if args.pop("action")=="stage" else verify)(**args)
