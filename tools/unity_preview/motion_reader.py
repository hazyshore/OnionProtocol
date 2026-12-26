"""Read local Studio clips, single-character zipmod animations and saved poses.
Protocol: one bounded JSON request on stdin, one UTF-8 response on stdout.
No Unity or plugin code is loaded. No asset data is extracted to disk.
"""
import csv
import gc
import hashlib
import io
import json
import math
import re
import struct
import sys
import zipfile
import zlib
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

MB = 1024 * 1024
CATEGORIES = {
    0: "基础", 1: "姿势", 2: "情绪", 3: "走路与跑步", 4: "站姿", 5: "交谈",
    6: "坐姿", 7: "桌椅", 8: "地面", 9: "进食", 10: "动作", 11: "反应",
    12: "休息", 13: "表演", 14: "男性动作", 60: "追加动作",
}
EXTRA = {20:"和风",21:"机械",22:"舞蹈",23:"幻想",61:"造型",65:"休闲"}
def checked(root, rel):
    root = Path(root).resolve()
    relative=Path(rel)
    if relative.anchor or ".." in relative.parts or ":" in str(rel):
        raise ValueError("资源路径无效")
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("动作文件已移动，请刷新")
    return path

def small(path, limit):
    if path.stat().st_size > limit:
        raise ValueError("文件过大")
    return path.read_bytes()

def load_bundle(src):
    import UnityPy
    if isinstance(src, Path):
        if src.stat().st_size > 1200*MB:
            raise ValueError("资源包过大")
        src = str(src)
    return UnityPy.load(src)

def key(text):
    return str(text).strip().casefold()

def asset_name(path):
    return key(path).replace("\\","/").removeprefix("abdata/").lstrip("/")

def make_item(kind, label, group, ref, source_name=""):
    token = json.dumps([kind,ref],sort_keys=True,ensure_ascii=False).encode()
    return dict(id=kind+"-"+hashlib.sha256(token).hexdigest()[:28],label=label[:160],
                group=group[:80],sourceName=source_name[:240],ref=ref)

def studio_tables(root):
    rows = {}
    bones = {}
    for file in sorted((root/"abdata/studio/info").glob("*.unity3d")):
        if not file.resolve().is_relative_to(root):
            continue
        env=load_bundle(file)
        for path, obj in env.container.items():
            filename=key(path.split("/")[-1])
            bone=filename=="bone_00.asset"
            if not bone and not re.fullmatch(r"anime_\d+_0[07]_\d+\.asset",filename):
                continue
            for entry in obj.read_typetree().get("list",[]):
                cols=entry.get("list",[])
                if not cols or not cols[0].isdigit():
                    continue
                if bone:
                    if len(cols)>=4 and cols[1]:
                        bones[int(cols[0])]=(cols[1],int(cols[3]))
                    continue
                if len(cols)<7 or cols[1] not in ("0","7") or not cols[2].isdigit() or not cols[6].strip():
                    continue
                g,c,n=int(cols[1]),int(cols[2]),int(cols[0])
                bundle=asset_name(cols[4])
                if bundle.startswith("studio/anime/") and (root/"abdata"/bundle).is_file():
                    rows[g,c,n]=(bundle,cols[5].strip(),cols[6].strip(),cols[3].strip())
        del env
    return rows,bones

def transforms(clip):
    return clip.m_ClipBindingConstant.genericBindings

def valid_clip(data):
    bindings=transforms(data)
    if not 0<len(bindings)<=4096 or any(v.typeID!=4 or v.attribute not in (1,2,3) for v in bindings):
        return False
    mus=data.m_MuscleClip
    if not 0<=mus.m_StopTime-mus.m_StartTime<=3600:
        return False
    curve=mus.m_Clip.data
    dense=curve.m_DenseClip
    count=curve.m_StreamedClip.curveCount+dense.m_CurveCount+len(curve.m_ConstantClip.data)
    return count==sum(4 if b.attribute==2 else 3 for b in bindings)

def clip_index(env,wanted,rig):
    # Keys are (controller, state). A state often has a different display
    # name from its referenced clip; different controllers may reuse names.
    wanted={(key(c),key(s)) for c,s in wanted}
    controllers={c for c,_ in wanted}
    targets={}
    byname={}
    objects={}
    for o in env.objects:
        if o.type.name=="AnimationClip":
            objects[o.path_id]=o
            byname.setdefault(key(o.peek_name()),[]).append(o.path_id)
    for o in env.objects:
        if o.type.name!="AnimatorController" or key(o.peek_name()) not in controllers:continue
        try:
            ctrl=o.read()
            names=dict(ctrl.m_TOS)
            for machine in ctrl.m_Controller.m_StateMachineArray:
                for state_ref in machine.data.m_StateConstantArray:
                    state=state_ref.data
                    pair=(key(ctrl.m_Name),key(names.get(state.m_NameID,"")))
                    if pair not in wanted:continue
                    indices={node.data.m_ClipID for tree in state.m_BlendTreeConstantArray
                             for node in tree.data.m_NodeArray if node.data.m_ClipID<len(ctrl.m_AnimationClips)}
                    if len(indices)!=1:continue
                    ptr=ctrl.m_AnimationClips[indices.pop()]
                    if ptr.path_id in objects:
                        speed=state.m_Speed if .01<=state.m_Speed<=8 else 1
                        targets[pair]=(ptr.path_id,speed)
        except (ValueError,IndexError,TypeError,AttributeError,struct.error):
            continue
    result={}
    scores={}
    for pair in sorted(wanted):
        ids=byname.get(pair[1],[])
        speed=1
        if pair in targets:
            oid,speed=targets[pair]
            ids=[oid]
        for oid in ids:
            if oid not in scores:
                try:
                    data=objects[oid].read()
                    if not valid_clip(data):continue
                    score=len({b.path for b in transforms(data)} & rig)
                    scores[oid]=(score,data.m_MuscleClip.m_StopTime-data.m_MuscleClip.m_StartTime)
                except (AttributeError,IndexError,ValueError,TypeError,struct.error):
                    continue
            score,length=scores[oid]
            if score<3 or score<=result.get(pair,(0,0))[1]:continue
            result[pair]=(str(oid),score,length,objects[oid].peek_name(),speed)
            if score>=50:break
    return result

def studio(root,rig,existing):
    rows,_=studio_tables(root)
    seen=set(existing)|{"tpose","t-pose"}
    items=[]
    for bundle in sorted({r[0] for r in rows.values()}):
        candidates={(x[1],x[2]) for x in rows.values() if x[0]==bundle and key(x[2]) not in seen}
        if not candidates:
            continue
        env=load_bundle(checked(root/"abdata",bundle))
        clips=clip_index(env,candidates,rig)
        del env
        gc.collect()
        for (g,c,n),(b,controller,clip,title) in sorted(rows.items()):
            if b!=bundle or key(clip) in seen or (key(controller),key(clip)) not in clips:
                continue
            oid,_,duration,real,speed=clips[key(controller),key(clip)]
            seen.add(key(clip))
            group=(CATEGORIES if g==0 else EXTRA).get(c,"其他")
            ref=dict(bundle=b,clip=real,oid=oid,speed=speed)
            item=make_item("studio",title or clip,group,ref,clip+" "+controller)
            item["duration"]=duration/speed
            items.append(item)
    return dict(items=items,note="按片段名去重，已排除编辑器同名动作。")

def decode_clip(d):
    if not valid_clip(d):
        raise ValueError("动作通道与预览骨架不兼容")
    m=d.m_MuscleClip
    c=m.m_Clip.data
    stream=c.m_StreamedClip
    dense=c.m_DenseClip
    if len(stream.data)>4_000_000 or len(dense.m_SampleArray)>4_000_000:
        raise ValueError("动作曲线过大")
    raw=struct.pack("<%dI"%len(stream.data),*stream.data)
    channels=[[] for _ in range(stream.curveCount)]
    at=0
    while at<len(raw):
        t,n=struct.unpack_from("<fi",raw,at)
        at+=8
        if n<0 or n>len(channels) or at+20*n>len(raw):
            raise ValueError("动作关键帧损坏")
        for _ in range(n):
            i,a,b,q,value=struct.unpack_from("<iffff",raw,at)
            at+=20
            if not 0<=i<len(channels):
                raise ValueError("曲线索引越界")
            if not math.isfinite(t):
                continue
            if not all(map(math.isfinite,(a,b,q))):
                a=b=q=0
            channels[i].append([t,a,b,q,value])
    if any(not ch for ch in channels):
        raise ValueError("关键帧通道不完整")
    return dict(speed=1,start=m.m_StartTime,duration=max(m.m_StopTime-m.m_StartTime,1/60),
        bindings=[[b.path,b.attribute] for b in transforms(d)],stream=channels,constant=c.m_ConstantClip.data,
        dense=dict(frames=dense.m_FrameCount,count=dense.m_CurveCount,rate=dense.m_SampleRate,
                   begin=dense.m_BeginTime,values=dense.m_SampleArray))

def read_clip(env,ref):
    for o in env.objects:
        if o.type.name!="AnimationClip" or str(o.path_id)!=ref["oid"]:
            continue
        if key(o.peek_name())==key(ref["clip"]):
            source=decode_clip(o.read())
            source["speed"]=ref.get("speed",1)
            return source
    raise ValueError("动作资源已更新，请刷新动作列表")


def decode_text(data):
    if data.startswith((b"\xff\xfe",b"\xfe\xff")):
        return data.decode("utf-16")
    for enc in ("utf-8-sig","gb18030","cp932"):
        try:
            return data.decode(enc)
        except UnicodeError:
            continue
    raise ValueError("不支持的清单编码")

def get_member(z,entry,limit):
    if entry.file_size>limit or entry.flag_bits&1 or entry.is_dir():
        raise ValueError("资源条目过大或已加密")
    with z.open(entry) as src:
        raw=src.read(limit+1)
    if len(raw)>limit:
        raise ValueError("资源超限")
    return raw

def xml_entries(data,stats):
    text=decode_text(data)
    if "<!doctype" in text.lower() or "<!entity" in text.lower():
        raise ValueError("不支持外部 XML 定义")
    doc=ElementTree.fromstring(text)
    tag=lambda e:e.tag.split("}")[-1]
    for loader in doc.iter():
        if tag(loader)!="AnimationLoader":
            continue
        for item in loader:
            if tag(item)!="Animation":
                continue
            fields={tag(e):(e.text or "").strip() for e in item}
            paths=[(k,v) for k,v in fields.items() if k.startswith("Path") and v]
            if len(paths)>1:
                stats["multi"]+=1
                continue
            if not paths:
                continue
            field,location=paths[0]
            suffix=field[4:]
            controller=fields.get("Controller"+suffix,"")
            clip=fields.get("ClipName"+suffix) or fields.get("Clip") or fields.get("State") or fields.get("AnimationName")
            title=fields.get("AnimationName") or clip or controller
            if title:
                yield (asset_name(location),controller,clip or "",title,"Animation Loader")

def mod_tables(z,entries,stats):
    categories={}
    result=[]
    for name,entry in entries.items():
        if name=="manifest.xml":
            try:
                manifest=get_member(z,entry,4*MB)
                if b"AnimationLoader" in manifest or manifest.startswith((b"\xff\xfe",b"\xfe\xff")):
                    result.extend(xml_entries(manifest,stats))
            except (ValueError,ElementTree.ParseError,UnicodeError):stats["invalid"]+=1
        elif name.startswith("studio/info/") and re.search(r"/anime(category)?_[^/]+\.csv$",name):
            text=decode_text(get_member(z,entry,4*MB))
            for row in csv.reader(io.StringIO(text)):
                row=[v.strip() for v in row]
                if len(row)<2 or not row[0].isdigit():
                    continue
                if "/animecategory_" in name:
                    group=Path(name).stem.split("_")[-1]
                    categories[group,row[0]]=row[1]
                elif len(row)>=7 and row[1].isdigit() and row[2].isdigit() and row[6]:
                    result.append((asset_name(row[4]),row[5],row[6],row[3] or row[6],(row[1],row[2])))
    for bundle,controller,clip,title,group in result:
        if isinstance(group,tuple):
            group=categories.get(group,"Studio 动作包")
            # Only independent player tracks belong in the solo viewer.
            if re.search(r"(^|/)(h|hscene|h_motion|h_anim|hanime|h_animation|h_list)(/|$)",bundle):
                continue
        yield bundle,controller,clip,title,group

def mod_entries(path):
    return {asset_name(e.filename):e for e in path.infolist() if not e.is_dir()}

def scan_loader(root,mods,rig,config):
    root,mods,config=root.resolve(),mods.resolve(),config.resolve()
    items=[]
    stats=Counter()
    seen=set()
    standalone=[]
    if config.is_dir():
        for file in config.rglob("*.xml"):
            if not file.resolve().is_relative_to(config):continue
            try:standalone.extend(xml_entries(small(file,4*MB),stats))
            except (OSError,ValueError,ElementTree.ParseError):stats["invalid"]+=1
    needed={row[0] for row in standalone}
    def inspect(env,rows,archive,stamp):
        candidates={(row[1],row[2]) for row in rows}
        clips=clip_index(env,candidates,rig)
        for bundle,controller,clip,title,group in rows:
            if (key(controller),key(clip)) not in clips:
                continue
            oid,_,duration,real,speed=clips[key(controller),key(clip)]
            ref=dict(bundle=bundle,oid=oid,clip=real,speed=speed,archive=archive,stamp=stamp)
            row=make_item("loader",title,group,ref,controller+" "+clip+" "+Path(archive).stem)
            identity=(bundle,key(controller),key(clip))
            if identity in seen:continue
            seen.add(identity);row["duration"]=duration/speed
            row["origin"]="xml" if group=="Animation Loader" else "csv"
            items.append(row)
    for index,file in enumerate(sorted(mods.rglob("*.zipmod"))):
        if index>=40000:break
        if not file.resolve().is_relative_to(mods):continue
        try:
            with zipfile.ZipFile(file) as z:
                entries=mod_entries(z)
                groups={}
                for row in mod_tables(z,entries,stats):
                    groups.setdefault(row[0],[]).append(row)
                for bundle in needed.intersection(entries):
                    groups.setdefault(bundle,[]).extend(r for r in standalone if r[0]==bundle)
                for bundle,rows in groups.items():
                    if not bundle.endswith(".unity3d"):continue
                    if all((bundle,key(row[1]),key(row[2])) in seen for row in rows):continue
                    if bundle not in entries:
                        if any(row[-1]=="Animation Loader" for row in rows):standalone.extend(rows);needed.add(bundle)
                        continue
                    entry=entries[bundle]
                    try:
                        env=load_bundle(get_member(z,entry,256*MB))
                        inspect(env,rows,file.relative_to(mods).as_posix(),str(entry.CRC))
                        del env
                        gc.collect()
                    except Exception:stats["invalid"]+=1
        except (OSError,zipfile.BadZipFile,ValueError,RuntimeError,csv.Error):stats["invalid"]+=1
    for bundle in sorted({r[0] for r in standalone}):
        if not bundle.endswith(".unity3d"):continue
        try:
            unresolved=[r for r in standalone if r[0]==bundle and (bundle,key(r[1]),key(r[2])) not in seen]
            if not unresolved:continue
            env=load_bundle(checked(root/"abdata",bundle))
            inspect(env,unresolved,"","")
            del env
        except Exception:stats["invalid"]+=1
    xml=sum(x["origin"]=="xml" for x in items)
    note=f"XML 单人动作 {xml} 条 · 动作包 {len(items)-xml} 条"
    if stats["multi"]:note+=f" · {stats['multi']} 条多人配置需完整场景"
    if stats["invalid"]:note+=f" · {stats['invalid']} 处未能读取"
    return dict(items=items,note=note)

def open_loader(mods,root,ref):
    if not ref["archive"]:
        return read_clip(load_bundle(checked(root/"abdata",ref["bundle"])),ref)
    with zipfile.ZipFile(checked(mods,ref["archive"])) as z:
        entry=mod_entries(z).get(ref["bundle"])
        if not entry or str(entry.CRC)!=ref["stamp"]:
            raise ValueError("动作包已更新，请重新扫描")
        env=load_bundle(get_member(z,entry,256*MB))
    return read_clip(env,ref)

# PoseLibrary accepts a PNG with a .NET-serialized Studio pose after IEND,
# standalone DAT, and an older named-transform f3p stream (optionally gzip).
class PoseReader:
    def __init__(self,data):self.stream=io.BytesIO(data)
    def take(self,n):
        raw=self.stream.read(n)
        if len(raw)!=n:raise ValueError("姿势文件不完整")
        return raw
    def unpack(self,fmt):return struct.unpack("<"+fmt,self.take(struct.calcsize("<"+fmt)))
    def integer(self):return self.unpack("i")[0]
    def string(self):
        size=0
        for n in range(5):
            byte=self.take(1)[0];size|=(byte&127)<<(7*n)
            if byte<128 and size<=4096:return self.take(size).decode("utf8")
        raise ValueError("姿势名称过长")
    def changes(self,named):
        size=self.integer()
        if not 0<=size<=4096:raise ValueError("姿势骨骼数量异常")
        rows={}
        for _ in range(size):
            name=self.string() if named else self.integer()
            vals=self.unpack("9f")
            if not all(math.isfinite(v) and abs(v)<1e6 for v in vals):raise ValueError("姿势数据异常")
            rows[name]=vals
        return rows

def pose_file(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        at=8
        while at+12<=len(data):
            length,kind=struct.unpack_from(">I4s",data,at)
            at+=length+12
            if kind==b"IEND":break
        data=data[at:]
    if data.startswith(b"f3p"):
        if len(data)<4:raise ValueError("姿势头不完整")
        raw=data[4:]
        if data[3]:
            gz=zlib.decompressobj(31)
            raw=gz.decompress(raw,4*MB+1)
            if len(raw)>4*MB or not gz.eof:raise ValueError("姿势压缩数据异常")
        return dict(title="",fk=PoseReader(raw).changes(True),ik=False,base=None,time=0)
    r=PoseReader(data)
    if r.string()!="【pose】":raise ValueError("未找到 Studio 姿势标记")
    version,sex=r.unpack("ii")
    if version not in (100,101) or sex not in (0,1):raise ValueError("不支持的姿势版本")
    title=r.string()
    base=r.unpack("iii")
    time=r.unpack("f")[0] if version>=101 else 0
    if not math.isfinite(time):raise ValueError("姿势时间无效")
    ik=r.take(1)[0]
    r.take(5);r.changes(False)
    fk=r.take(1)[0];flags=r.take(7)
    rows=r.changes(False)
    r.take(4)
    return dict(title=title,fk=rows if fk else {},ik=bool(ik),flags=flags,base=base,time=time)

def scan_poses(folder):
    items=[];bad=0
    for file in sorted(folder.rglob("*")):
        if file.suffix.lower() not in (".png",".dat") or not file.resolve().is_relative_to(folder):continue
        if len(items)>=5000:break
        try:
            parsed=pose_file(small(file,16*MB))
            rel=file.relative_to(folder).as_posix()
            group="姿势 · 含 IK" if parsed["ik"] else "静态姿势"
            items.append(make_item("poses",parsed["title"] or file.stem,group,dict(file=rel),rel))
        except (OSError,ValueError,struct.error,zlib.error):bad+=1
    note="读取 UserData/studio/pose 的 PNG 和 DAT。"
    if bad:note+=f" 已跳过 {bad} 个无法识别的文件。"
    if any(x["group"]=="姿势 · 含 IK" for x in items):note+=" 当前读取基础动作与 FK，未解算 Studio IK。"
    return dict(items=items,note=note)

def read_pose(root,folder,ref,rig):
    pose=pose_file(small(checked(folder,ref["file"]),16*MB))
    rows,bones=studio_tables(root) if pose["base"] else ({},{})
    entry=rows.get(pose["base"])
    base=None
    if entry:
        bundle,controller,clip,_=entry
        env=load_bundle(checked(root/"abdata",bundle))
        match=clip_index(env,{(controller,clip)},rig).get((key(controller),key(clip)))
        if match:base=read_clip(env,dict(oid=match[0],clip=match[3]))
    changes=[]
    for ident,v in pose["fk"].items():
        if isinstance(ident,str):
            name=ident.split("/")[-1]
        elif ident in bones:
            name,group=bones[ident]
            # FK slots are grouped by region in Studio.
            slot={0:3,1:3,2:3,3:3,4:3,5:4,6:5,7:0,8:0,9:0,10:1,11:2,12:2}.get(group,6)
            if not pose["flags"][slot]:continue
        else:continue
        changes.append(dict(name=name,rot=v[3:6]))
    if not base and not changes:raise ValueError("此姿势缺少可用的基础动作或 FK 数据")
    return dict(static=True,time=pose["time"],base=base,rotations=changes,partial=bool(pose["ik"] or pose["base"] and pose["base"][0]>=0 and not base))


def handle(request):
    root=Path(request["root"]).resolve()
    kind=request["kind"]
    ref=request.get("ref")
    rig=set(request["bindings"])
    if kind=="studio":
        if ref is None:return studio(root,rig,{key(x) for x in request["existing"]})
        return dict(source=read_clip(load_bundle(checked(root/"abdata",ref["bundle"])),ref))
    if kind=="loader":
        mods=Path(request["mods"]).resolve()
        if ref is None:return scan_loader(root,mods,rig,Path(request["config"]).resolve())
        return dict(source=open_loader(mods,root,ref))
    if kind=="poses":
        folder=Path(request.get("poseFolder",root/"UserData/studio/pose")).resolve()
        if ref is None:return scan_poses(folder)
        return dict(source=read_pose(root,folder,ref,rig),label=Path(ref["file"]).stem)
    raise ValueError("未知动作来源")

def main():
    import contextlib
    try:
        with contextlib.redirect_stdout(sys.stderr):
            request=json.loads(sys.stdin.buffer.read(2*MB))
            response=handle(request)
            body=json.dumps(response,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode("utf8")
            if len(body)>32*MB:raise ValueError("动作数据超过 32 MiB")
    except Exception as ex:
        message="请在本机 Python 安装 UnityPy" if isinstance(ex,ImportError) else str(ex)[:220]
        body=json.dumps(dict(error=message or "无法解析该资源")).encode("utf8")
    sys.stdout.buffer.write(body)


if __name__=="__main__":
    main()
