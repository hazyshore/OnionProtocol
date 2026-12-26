"""Differential QA against private protocol fixtures, outside the shipped app."""
import argparse
import base64
import gc
import hashlib
import json
import os
from pathlib import Path
import subprocess
import zlib

import numpy as np

# Shared math helpers are also used by the synthetic tests. They must be
# importable without the local fixture capture scripts or any game files.
DEST=Path(__file__).resolve().parents[3]/"build/unity-preview/offline/character-core"


def read(path):
    return json.loads(path.read_text('utf-8-sig'))


def require(ok,msg):
    if not ok:raise ValueError(msg)


def geometry(obj):
    binary=obj["geometryPacket"]
    buf=zlib.decompress(base64.b64decode(binary["deflate"],validate=True))
    require(len(buf)==binary["bytes"],"buffer size")
    index={}
    for m in obj["meshes"]:
        part=m["previewPart"]
        renderer=m["rendererSource"]
        key=part["role"],part["partIndex"],renderer["file"].lower(),str(renderer["pathId"])
        if key in index:raise ValueError("duplicate renderer")
        index[key]=m
    return index,buf


def array(buf,pair,dtype):
    offset,size=pair
    require(offset>=0 and offset%4==0 and size%4==0 and offset+size<=len(buf),"geometry offset")
    return np.frombuffer(buf,dtype=dtype,offset=offset,count=size//4)


def neutral(mesh,buf):
    g=mesh["geometry"]
    v=array(buf,g["position"],"<f").reshape(-1,3).copy()
    for shape in mesh.get("studioFace",[]):
        amount=shape.get("baseline",0)
        if not amount or not shape.get("delta"):continue
        start=g["studioFaceBytes"][0]
        delta=shape["delta"]
        n=shape["count"]
        rows=array(buf,(start+delta["indices"],4*n),"<I")
        dv=array(buf,(start+delta["position"],12*n),"<f").reshape(-1,3)
        v[rows]-=dv*np.array([-1,1,1],np.float32)*(amount/100)
    return v


def bind_positions(mesh,buf):
    """Compare raw renderer bind space before animation and plugin changes.

    A rigid mesh can store its transformed positions directly. A live
    palette stores the same offsets in column-major matrices instead.
    """
    v=neutral(mesh,buf)
    skin=mesh.get("liveSkin")
    g=mesh["geometry"]
    def points(v):
        return np.column_stack([v,np.ones(len(v))])
    if skin and g.get("skinIndex"):
        ids=array(buf,g["skinIndex"],"<f").reshape(-1,4)
        weights=array(buf,g["skinWeight"],"<f").reshape(-1,4)
        palette=np.asarray(skin["matrices"]).reshape(-1,4,4)
        require(len(v)==len(ids)==len(weights) and np.isfinite(weights).all(),"bind lengths")
        require(np.all((ids>=0)&(ids<len(palette))&(ids==np.floor(ids))),"palette index")
        vertices=points(v)
        out=np.zeros(v.shape,dtype=np.float64)
        for col,w in zip(ids.T,weights.T):
            selected=palette[col.astype(int),:,:3]
            out+=np.einsum("bi,bij->bj",vertices,selected)*w[:,None]
        v=out
    return points(v)@np.array(mesh["matrix"]).reshape(4,4)[:,:3]


def check(old,new):
    require(new.get("ok") and new["reader"]=="onion-core","missing implementation")
    ref,original=geometry(old)
    current,data=geometry(new)
    a,b=[s["characterPreview"]["motion"] for s in (old,new)]
    controls=("bindings","stream","dense","constant","speed","duration")
    require(all(a["source"][k]==b["source"][k] for k in controls),"standing motion")
    require(dict(a["bindingTable"])==dict(b["bindingTable"]),"binding table")
    require({s["id"] for s in a["catalog"]}=={s["id"] for s in b["catalog"]},"catalog")
    shapes={}
    for part in ("head","body"):
        src,dst=a[part]["nodes"],b[part]["nodes"]
        names={n["name"]:n for n in dst}
        common=[n for n in src if n["name"] in names]
        def diff(n):
            x=names[n["name"]]
            q,r=[np.array(y["rotation"]) for y in (n,x)]
            return max(float(np.max(abs(np.subtract(n["position"],x["position"])))),
                       float(np.max(abs(np.subtract(n["scale"],x["scale"])))),
                       min(float(np.linalg.norm(q-r)),float(np.linalg.norm(q+r))))
        errors=[diff(n) for n in common]
        shapes[part]=dict(reference=len(src),generated=len(dst),common=len(common),
                          near=sum(v<1e-5 for v in errors),max=max(errors,default=0))
    pairs=[]
    ids={m["id"] for m in new["materials"]}
    for k,mesh in current.items():
        require(all(i in ids for i in mesh["materials"]),"material slot")
        g=mesh["geometry"]
        idx=array(data,g["index"],"<I")
        v=neutral(mesh,data)
        require(len(v)==mesh["vertices"] and len(idx)>0 and idx.max()<len(v) and
                np.isfinite(v).all() and np.isfinite(mesh["matrix"]).all(),"invalid geometry")
        if k not in ref:continue
        item=ref[k]
        baseline=neutral(item,original)
        other=array(original,item["geometry"]["index"],"<I")
        row=dict(name=mesh["name"],count=len(v),sameTopology=bool(np.array_equal(idx,other)),
                 sameCount=len(v)==len(baseline))
        if row["sameCount"]:
            row["maxDelta"]=float(np.max(abs(v-baseline)))
            row["bindDelta"]=float(np.max(abs(bind_positions(mesh,data)-bind_positions(item,original))))
            row["referenceMode"]=(item.get("skinning") or {}).get("mode")
            row["currentMode"]=(mesh.get("skinning") or {}).get("mode")
        pairs.append(row)
    return dict(original=len(ref),generated=len(current),pairs=pairs,rig=shapes,
                missing=[ref[k]["name"] for k in ref.keys()-current.keys()],
                extra=[current[k]["name"] for k in current.keys()-ref.keys()],
                warnings=new["warnings"],motions=len(b["catalog"]))


def run(exe,out,inputs=None):
    out.mkdir(exist_ok=False)
    result=[]
    for i,record in enumerate(read(DEST/"samples.json")):
        key=record["hash"][:20];path=DEST/key
        request=(inputs or DEST)/key/"input.json"
        query=read(request)["character"]
        checkID=read(path/"input.json")["character"]
        require(all(query[f]==checkID[f] for f in ("id","game","coordinate")),"different identity")
        command=[exe,"--character"]
        env={**os.environ,"PATH":os.environ["SystemRoot"]+"/System32"}
        with (out/(key+".log")).open("wb") as log:
            p=subprocess.run(command,cwd=exe.parent,input=request.read_bytes()+b"\n",
                             stderr=log,stdout=subprocess.PIPE,check=True,timeout=150,env=env,
                             creationflags=subprocess.CREATE_NO_WINDOW)
        packet=json.loads(p.stdout);del p
        row=check(read(path/"packet.json"),packet)
        row.update(key=key,game=record["game"],sliderUnlocker=query.get("sliderUnlocker"),
                   physicsRoots=len(packet["characterPreview"].get("boneRoots",[])))
        result.append(row)
        print(i,key[:6],len(row["pairs"]),row["original"],row["generated"],row["missing"][:3],flush=True)
        (out/"report.json").write_text(json.dumps(dict(sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
             cards=result),ensure_ascii=False,indent=2),"utf8")
        del packet
        gc.collect()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("exe",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--inputs",type=Path,help="fresh requests from core_fixtures --inputs-only")
    args=parser.parse_args()
    run(args.exe.resolve(strict=True),args.output,args.inputs)
