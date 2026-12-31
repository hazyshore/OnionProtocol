"""Orchestrate one independent preview request. Assets are read from local paths only."""
import csv
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import gc
import json
import math
import os
import re
from pathlib import Path
import sys
import time
import traceback
import zipfile

from .dynamics import colliders,body_components,body_profile,accessory_roots
from .assets import Assets,find,check_cancel,ReadCancelled
from .face import Face,eye_sets
from .geometry import Buffer,export_part,renderers
from .materials import Materials,TextureFeed
from .motion import catalog,source
from .rig import Rig,Tree,right,sample_sculpt


def select(assets,character):
    shoe=7+min(1,max(0,character.get("status",{}).get("shoesType",1)))
    body=dict(role="body",index=0)
    prefab="p_cf_body_00" if character["sex"] else "p_cm_body_00"
    rows=[(body,dict(MainAB="chara/oo_base.unity3d",MainData=prefab))]
    custom_top=any(p["role"]=="clothes" and p["index"]==0 and p.get("path") and p.get("asset") not in ("p_dummy",None) for p in character["pieces"])
    for p in character["pieces"]:
        if custom_top and p["role"]=="clothesPart":continue
        role,slot=p["role"],p["index"]
        if role=="clothes" and slot in (7,8) and slot!=shoe:
            if not p.get("shoeDefaults"):continue
            # An outfit export includes both shoes. Only read the inactive
            # prefab's palette, never export a second pair of meshes.
            p=dict(p,paletteOnly=True)
        spec=assets.piece(p)
        if spec is None:
            if role=="head" and not (p.get("asset")=="p_cf_head_00" and p.get("guid")=="deathweasel.nohead"):
                raise ValueError("没有载入头模 %s（槽位 %s）。请在 Mod 仓库中核对该 GUID、版本和游戏目录。"%(p.get("guid") or "原版",p["slot"]))
            if p.get("missingZipmod"):assets.warnings.append("未定位部件 "+str(p.get("guid",role)))
            continue
        rows.append((p,spec))
    return rows


def shoe_palette(tree):
    """Read the three dye channels from the selected clothing controller."""
    for _,_,data in tree.scripts({"ChaClothesComponent"}):
        if not data.get("m_Enabled",True):continue
        colors=[]
        for channel in ("01","02","03"):
            color=data.get("defMainColor"+channel)
            if not (data.get("useColorN"+channel) or data.get("useColorA"+channel)):
                colors.append([1,1,1,1])
                continue
            if not isinstance(color,dict):return None
            rgb=[color.get(k) for k in "rgb"]
            if not all(type(v) in (float,int) and math.isfinite(v) and 0<=v<=1 for v in rgb):return None
            colors.append(rgb+[1])
        if any(c!=[1,1,1,1] for c in colors):return colors


def prefab_signature(tree):
    """Compare the consumed hierarchy. Local PPtrs vary between exported copies."""
    if len(tree.nodes)>4096 or sum(map(len,tree.components))>4096:raise ValueError("预制体过大")
    local={}
    for path_id,index in tree.ids.items():
        local[path_id]=("joint",index)
        local[int(tree.nodes[index]["identity"][1])]=("object",index)
        for slot,obj in enumerate(tree.components[index]):
            if not obj or obj.byte_size>2<<20:raise ValueError("预制体组件不可核对")
            local[obj.path_id]=("component",index,slot)
    def key(obj):
        if isinstance(obj,(list,tuple)):return tuple(map(key,obj))
        if not isinstance(obj,dict):return obj
        # Nonlocal mesh, material and script references must match literally.
        if len(obj)==2 and obj.get("m_FileID")==0 and obj.get("m_PathID") in local:
            return local[obj["m_PathID"]]
        return {k:key(v) for k,v in obj.items()}
    return [({k:v for k,v in node.items() if k!="identity"},tree.active[i],
             [(o.type.name,key(o.read_typetree())) for o in tree.components[i]])
            for i,node in enumerate(tree.nodes)]


def head_evidence(tree,part,spec):
    """Only count bound, visible surfaces. Repeated edits are one target."""
    names=set()
    materials=set()
    pairs=set()
    eyes=set()
    for i,_,view,mesh in renderers(tree,part):
        if not tree.active[i] or not view.m_Enabled or mesh.type.name!="Mesh":continue
        name=tree.nodes[i]["name"]
        bound=set()
        for ptr in view.m_Materials:
            obj=tree.assets.obj(ptr)
            if obj and obj.type.name=="Material":
                label=obj.peek_name()
                if label:bound.add(label.removesuffix(" (Instance)"))
        if not bound:continue
        names.add(name)
        materials.update(bound)
        pairs.update((name,m) for m in bound)
        match=re.fullmatch(r"c[fm]_ohitomi_([lr])(02)?(?:_\d+)?",name,re.I)
        if match:eyes.add((match[1].lower(),bool(match[2])))
    pairs.update((name,"") for name in names)
    pairs.update(("",name) for name in materials)
    matches=pairs.intersection(map(tuple,part.get("headTargets",[])))
    # Keep distinct evidence for a working lid, paired sclerae and pupils.
    # A name suffix is fine for a mesh, but does not match an exact card edit.
    traits=set()
    if spec.get("MatData") in materials:traits.add("catalog")
    if any(re.fullmatch(r"c[fm]_o_face(?:_\d+)?",n,re.I) for n in names):traits.add("face")
    for layer in (False,True):
        if {("l",layer),("r",layer)}<=eyes:traits.add("iris" if layer else "sclera")
    for lid in ("eyeline","eyeline_low"):
        if any(re.fullmatch(r"c[fm]_o_"+lid+r"(?:_\d+)?",n,re.I) for n in names):traits.add(lid)
    return matches,traits


def choose_head(evidence):
    # Conflicting card targets, or equally plausible different heads, are
    # ambiguous. Never break those ties by archive order or mesh size.
    wanted=set().union(*(hits for hits,_ in evidence))
    candidates=[i for i,(hits,traits) in enumerate(evidence)
                if hits==wanted and traits & {"catalog","face"}]
    if not candidates:return None
    complete=set().union(*(evidence[i][1] for i in candidates))
    best=[i for i in candidates if evidence[i][1]==complete]
    if len(best)==1 and (wanted or {"iris","sclera"}<=complete):return best[0]
    return None


def tree_for(a,p,spec):
    env=a.bundle(spec["MainAB"],p.get("path"))
    selected=None
    def head(objects):
        nonlocal selected
        try:
            trees=[Tree(a,obj) for obj in objects]
            if any(len(t.nodes)>4096 or sum(map(len,t.components))>4096 for t in trees):return None
            index=choose_head([head_evidence(t,p,spec) for t in trees])
            if index is None:
                signature=prefab_signature(trees[0])
                if any(prefab_signature(t)!=signature for t in trees[1:]):return None
                index=0
        except (ValueError,LookupError,AttributeError,TypeError,EOFError,RecursionError,OSError):
            return None
        selected=trees[index]
        return objects[index]
    def equivalent(objects):
        nonlocal selected
        if p.get("role") not in ("clothes","clothesPart","hair","accessory"):return False
        try:
            first=Tree(a,objects[0])
            signature=prefab_signature(first)
            for obj in objects[1:]:
                if signature!=prefab_signature(Tree(a,obj)):return False
        except (ValueError,KeyError,AttributeError,IndexError,TypeError,EOFError,RecursionError):
            return False
        selected=first
        return True
    obj=find(env,spec["MainData"],equivalent=equivalent,choose=head if p.get("role")=="head" else None)
    return env,selected or Tree(a,obj)


def lighting_ramp(mats,index):
    # KK and KKS use catalog IDs, not file suffixes. Zero is an explicit
    # soft ramp. Use the standard two-tone ramp when no choice was saved.
    for slot in dict.fromkeys((index if type(index) is int else 1,1,0)):
        obj=mats.by_id(432,slot,"MainTex")
        if obj:
            image=mats.image(obj)
            if image is not None:return mats.encode(image,obj.peek_name(),obj)
    return None


@lru_cache(maxsize=512)
def mod_ramps(path,size,modified):
    # Resource names alone cannot identify ramps, and a mod can reuse a
    # stock texture name in a different bundle. Require a category 432 row.
    rows=[]
    with zipfile.ZipFile(path) as z:
        files={i.filename.replace(chr(92),"/").lower():i for i in z.infolist()}
        for name,entry in files.items():
            if not name.startswith("abdata/list/characustom/") or not name.endswith(".csv") or entry.file_size>512*1024:continue
            with z.open(entry) as stream:
                if b"432" not in stream.read(16):continue
                stream.seek(0)
                raw=stream.read()
            try:text=raw.decode("utf-8-sig")
            except UnicodeDecodeError:text=raw.decode("cp932")
            data=csv.reader(text.splitlines())
            first=next(data,[])
            if not first or first[0].strip()!="432":continue
            keys=next(([s.strip() for s in r] for r in data if r and r[0].strip()=="ID"),[])
            for values in data:
                row=dict(zip(keys,(s.strip() for s in values)))
                if not row.get("ID","").isdigit() or not row.get("MainTex"):continue
                bundle=files.get("abdata/"+row.get("MainTexAB","").lower())
                if bundle and bundle.file_size<=8<<20:rows.append(row)
                if len(rows)>=128:return rows
    return rows


def lighting_choices(mats,settings):
    options=[]
    def append(index,row,guid="",archive=None):
        if len(options)>=128:return
        obj=mats.by_spec(row,"MainTex",archive)
        if not obj:return
        t=obj.read()
        if not 0<t.m_Width*t.m_Height<=65536:return
        image=mats.image(obj)
        if image is not None:
            options.append(dict(id=index,name=row.get("Name","")[:96],guid=guid,
                                texture=mats.encode(image,obj.peek_name(),obj)))
    for index,row in sorted((i,r) for (cat,i),r in mats.a.rows.items() if cat==432):
        try:append(index,row)
        except Exception:continue
    for source in mats.ch.get("rampSources",[]):
        path=Path(source["path"])
        try:
            st=path.stat()
            for row in mod_ramps(path,st.st_size,st.st_mtime_ns):
                append(int(row["ID"]),row,source["guid"],str(path))
        except Exception:
            # A broken optional mod must not prevent a character from opening.
            continue
    selected=next((r for r in options if r["id"]==settings.get("rampId")),None)
    return options,selected["texture"] if selected else lighting_ramp(mats,settings.get("rampId"))


def character(root,ch,encoder=None,feed=None):
    begin=time.monotonic()
    check_cancel()
    a=Assets(root)
    rows=select(a,ch)
    try:hp,hs=next((p,s) for p,s in rows if p["role"]=="head")
    except StopIteration:raise ValueError("角色缺少头部资源")
    head_env,tree=tree_for(a,hp,hs)
    rig=Rig(a,ch,(head_env,hs,tree))
    face=Face(rig,tree,ch)
    motion=rig.motion
    motion["catalog"]=catalog(root,ch["sex"])
    motion["source"]=source(root,"Stand_D_00",ch["sex"])
    bound=dict(motion["bindingTable"])
    motion["bindingNodes"]=[bound.get(v[0],-1) for v in motion["source"]["bindings"]]
    mats=Materials(a,ch,encoder,feed)
    for p,spec in rows:
        # Only the top or its inner shirt owns the body and bra masks.
        # Outer and decoration rows may carry copied, inactive columns.
        if p["role"] in ("clothes","clothesPart") and p["index"]==0:
            mats.flag_masks(spec,p.get("path"))
    out=Buffer()
    slots=set(ch.get("physicsSlots") or [])
    roots={}
    parts=[]
    meshes=[]
    shoe_colors={}
    for p,spec in rows:
        role=p["role"]
        check_cancel()
        try:
            model=tree if role=="head" else tree_for(a,p,spec)[1]
            if p.get("shoeDefaults") and role=="clothes" and p["index"] in (7,8):
                colors=shoe_palette(model)
                if colors:
                    shoe_colors[str(p["index"])]=colors
                    snapshot=p["cardMaterialSnapshot"]
                    layers=[dict(layer,baseColor=color) for layer,color in zip(snapshot["clothesColors"],colors)]
                    p=dict(p,cardMaterialSnapshot=dict(snapshot,clothesColors=layers))
                if p.get("paletteOnly"):continue
            batch=list(export_part(rig,model,p,spec,out,mats,face))
            if not batch and role not in ("body","head"):continue
            if role=="accessory" and p["index"] in slots:
                try:
                    for row in accessory_roots(model):
                        if len(roots)>=4096:break
                        roots[row["file"],row["component"]]=row
                except (KeyError,TypeError,AttributeError,ValueError) as err:
                    a.warnings.append("饰品骨链信息无效 "+str(err)[:90])
            parts.append(dict(role=role,index=p["index"],asset=spec["MainData"],meshes=len(batch),
                              name=spec.get("Name","")))
            meshes.extend(batch)
            if encoder:out.seal_part(encoder)
        except (ValueError,LookupError,OSError,AttributeError,TypeError) as err:
            if role in ("body","head"):raise
            a.warnings.append(f'{role} [{p["index"]}] {spec["MainData"]} · {str(err)[:130]}')
    check_cancel()
    # The mesh buffer is immutable from this point. Deflate can run while
    # the reader resolves expression maps, lights and the accessory list.
    geometry=encoder.submit(out.packet) if encoder else None
    pivot=right(rig.pivot)[12:15]
    view=dict(id=ch["id"],coordinate=ch["coordinate"],kind="character",parts=parts,
              motion=motion,shape=rig.shape,orbitPivot=pivot,gaze=face.gaze,blink=face.blink,
              faceEditor=dict(eyes=(ch.get("status") or {}).get("eyesPtn",0),mouth=0,open=0,
                              eyeSets=eye_sets(mats,meshes),eyeControl=face.control,browControl=face.brow),
              boneRoots=list(roots.values()),bodyDynamics=body_components(rig.body),hairColliders=colliders(rig.body),bustDynamics=body_profile(ch),topKind=ch["clothes"]["parts"][0].get("id",0))
    if shoe_colors:view["shoeColors"]=shoe_colors
    settings=ch.get("graphics") or {}
    ramps,ramp=lighting_choices(mats,settings)
    globals_=dict(ramps=ramps,values=dict(_ambientshadowG=[.019,.027,.039,settings.get("shadowDepth",.26)],
                              _LineColorG=[.5,.5,.5,1-settings.get("lineDepth",1)],
                              _linewidthG=settings.get("lineWidth",.307)),textures={})
    if ramp is not None:globals_["textures"]["_RampG"]=ramp
    if mats.reduced:a.warnings.append(f"已缩小 {mats.reduced} 张后续贴图以保留完整材质")
    view["textureUsage"]=dict(texels=mats.texels,reduced=mats.reduced,rejected=len(mats.over_budget))
    # Keep the picker tied to this edition's installed game lists and skeleton.
    view["accessoryCatalog"]=[dict(type=c,id=i,name=r.get("Name","")[:96],parent=r.get("Parent",""))
        for (c,i),r in sorted(a.rows.items()) if 121<=c<=130 and i>=0 and r.get("MainData") not in (None,"","p_dummy")]
    view["accessoryParents"]=sorted(k for k in rig.body.names.keys()|rig.head.names.keys() if k.startswith("a_n_"))
    if rig.sculpt:
        view["sculptPose"]=rig.sculpt
        motion["sculptHead"]=True
    return dict(ok=True,type="character",reader="onion-core",schemaVersion=1,
                characterPreview=view,meshes=meshes,materials=mats.records,textures=mats.finish_textures(),
                cardMaterials=[],cardMaterialMap={},garmentNodes=[],globals=globals_,
                dependencies=[dict(path=str(p),size=p.stat().st_size,modified=p.stat().st_mtime_ns) for p in sorted(a.dependencies)],
                warnings=list(dict.fromkeys(a.warnings)),vertices=sum(m["vertices"] for m in meshes),
                geometryPacket=geometry.result() if geometry else out.packet(),timings=dict(total=round((time.monotonic()-begin)*1000)))


def request(data,feed=None):
    if data["mode"]=="sculpt":
        return dict(ok=True,pose=sample_sculpt(data["recipe"],data["changes"]))
    root=Path(data["root"]).resolve(strict=True)
    if data["mode"]=="standing-motion":
        return dict(ok=True,source=source(root,data["state"],data.get("sex",1)))
    if data["mode"]!="character":raise ValueError("不支持的请求")
    with ThreadPoolExecutor(max_workers=3) as encoder:
        return character(root,data["character"],encoder,feed)


def packet_bytes(packet):
    """Avoid a wide Unicode copy of all PNGs when the title contains CJK.
    Only reader-generated base64 takes the ASCII path."""
    def encode(value):
        return json.dumps(value,allow_nan=False,ensure_ascii=False,separators=(",",":")).encode()
    if packet.get("type")!="character":return encode(packet)
    def binary_row(row,field):
        data=row[field].encode("ascii")
        if data.translate(None,b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/="):
            raise ValueError("Invalid base64 payload")
        rest={k:v for k,v in row.items() if k!=field}
        return [encode(rest)[:-1],b',"',field.encode("ascii"),b'":"',data,b'"}']
    parts=[b'{']
    for key,value in packet.items():
        if len(parts)>1:parts.append(b',')
        parts.extend((encode(key),b':'))
        if key=="textures":
            parts.append(b'[')
            for i,row in enumerate(value):
                if i:parts.append(b',')
                parts.extend(binary_row(row,"image"))
            parts.append(b']')
        elif key=="geometryPacket":parts.extend(binary_row(value,"deflate"))
        else:parts.append(encode(value))
    parts.append(b'}')
    return b''.join(parts)


def main(restore_gc=False):
    sized=os.getenv("ONION_REPLY_SIZE")=="1"
    while True:
        raw=sys.stdin.buffer.readline((64<<20)+1)
        if not raw:break
        if len(raw)>64<<20:raise ValueError("请求过大")
        # The live prefab graph is reachable throughout assembly. Scan it
        # once after the reply, not repeatedly as the object tables grow.
        light=b'"mode":"sculpt"' in raw[:64]
        defer_gc=restore_gc or (not light and gc.isenabled())
        restore_gc=False
        if defer_gc:gc.disable()
        try:
            try:
                feed=TextureFeed.open()
                try:
                    payload=json.loads(raw)
                    response=request(payload,feed) if feed else request(payload)
                finally:
                    if feed:feed.view.close()
                check_cancel()
                data=packet_bytes(response)
                if len(data)>256<<20:raise ValueError("模型数据超过预览内存上限")
            except ReadCancelled:
                data=b'{"cancelled":true}'
            except Exception as e:
                traceback.print_exc(file=sys.stderr)
                data=json.dumps(dict(ok=False,error=str(e)[:500] or type(e).__name__)).encode()
            response=None
            if sized:sys.stdout.buffer.write(b"ONION-SIZE %d\n"%len(data))
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.write(b"\n")
            sys.stdout.buffer.flush()
            del data,raw
        finally:
            if not light:gc.collect()
            if defer_gc:gc.enable()


if __name__=="__main__":main()
