"""Read Maker catalogs and evaluate the clip references in Unity controllers."""
from pathlib import Path
from functools import lru_cache
import re
import UnityPy
from motion_reader import decode_clip, checked


def label(state, original):
    names={"Stand_D_00":"默认站姿","Stand_D_01":"摆动站姿"}
    match=re.fullmatch(r"(Stand|GSit|GSleep|Other|Mstand)_(\d+)(?:_00)?",state)
    if match:
        group={"Stand":"站姿","GSit":"坐姿","GSleep":"躺姿","Other":"特殊姿势","Mstand":"男性站姿"}
        return f"{group[match[1]]} {int(match[2])+1:02}"
    return names.get(state,original)


def load(file):
    if file.stat().st_size>128<<20:raise ValueError("动作包过大")
    return UnityPy.load(file.read_bytes())


def catalog(root,sex=1):
    base=Path(root)/"abdata/custom"
    kks=(base/"customscenelist").is_dir()
    files=sorted((base/"customscenelist").glob("*.unity3d") if kks else base.glob("customscenelist*.unity3d"))
    key=tuple((str(p),p.stat().st_mtime_ns,p.stat().st_size) for p in files)
    return _catalog(key,kks,sex)


@lru_cache(4)
def _catalog(files,kks,sex):
    rows={}
    for file,_,_ in files:
        for o in load(Path(file)).objects:
            if o.type.name!="MonoBehaviour" or not o.peek_name().startswith("cus_pose"):continue
            for record in o.read_typetree()["list"]:
                row=record["list"]
                if len(row)<5 or not row[0].isdigit():continue
                number,bundle,controller,title,state=row[:5]
                if not re.fullmatch(r"custom/custompose(?:_\d+)?\.unity3d",bundle):continue
                if state.startswith("Pose_H_") or (kks and sex and state.startswith("Mstand")):continue
                if len(row)>5+sex and row[5+sex]=="0":continue
                rows[state]=dict(id=state,label=label(state,title),sourceName=title,bundle=bundle,
                                 controller=controller,listId=int(number))
    return sorted(rows.values(),key=lambda x:x["listId"])


def source(root,state,sex=1):
    row=next((item for item in catalog(root,sex) if item["id"]==state),None)
    if row is None:raise ValueError("动作未列入角色编辑器目录")
    file=checked(Path(root)/"abdata",row["bundle"])
    stat=file.stat()
    return _source(str(file),stat.st_mtime_ns,stat.st_size,row["controller"],state)


@lru_cache(8)
def _source(file,modified,size,controller,state):
    env=load(Path(file))
    objects={o.path_id:o for o in env.objects if o.type.name=="AnimationClip"}
    for o in env.objects:
        if o.type.name!="AnimatorController" or o.peek_name()!=controller:continue
        data=o.read()
        names=dict(data.m_TOS)
        for machine in data.m_Controller.m_StateMachineArray:
            for ref in machine.data.m_StateConstantArray:
                value=ref.data
                if names.get(value.m_NameID)!=state:continue
                indices={n.data.m_ClipID for t in value.m_BlendTreeConstantArray for n in t.data.m_NodeArray
                         if 0<=n.data.m_ClipID<len(data.m_AnimationClips)}
                if len(indices)!=1:continue
                clip=data.m_AnimationClips[indices.pop()]
                if clip.file_id or clip.path_id not in objects:continue
                out=decode_clip(objects[clip.path_id].read())
                out.update(state=state,controller=controller,controllerPathId=o.path_id,
                           clipPathId=clip.path_id,speed=value.m_Speed,cycleOffset=value.m_CycleOffset,
                           loop=bool(value.m_Loop))
                return out
    raise ValueError("找不到编辑器动画片段 "+state)
