"""Read component data only, with no Unity MonoBehaviour execution."""
import math
import numpy as np
from .rig import right


def point(v):
    return [-v["x"],v["y"],v["z"]]


def curve(raw,t):
    keys=raw.get("m_Curve",[])
    if not keys:return 1
    if t<=keys[0]["time"]:return keys[0]["value"]
    for a,b in zip(keys,keys[1:]):
        if b["time"]<t:continue
        span=b["time"]-a["time"]
        if not span:return b["value"]
        u=(t-a["time"])/span
        slope=a["outSlope"]*(1-u)-b["inSlope"]*u
        if not math.isfinite(slope):return a["value"]
        return a["value"]+(b["value"]-a["value"])*u*u*(3-2*u)+slope*span*u*(1-u)
    return keys[-1]["value"]


def colliders(tree):
    result=[]
    for i,_,s in tree.scripts({"DynamicBoneCollider"}):
        n=tree.nodes[i]
        radius=s.get("m_Radius",0)
        if not 0<=radius<1:continue
        axis=s["m_Direction"]
        if axis not in (0,1,2):continue
        height=s["m_Height"]
        center=point(s["m_Center"])
        a,b=center[:],center[:]
        # Both games subtract a single radius before splitting the span.
        # A zero-radius axis still collides with particles of nonzero radius.
        length=max(0,(height-radius)*.5)*(-1 if axis==0 else 1)
        if not radius and not length:continue
        a[axis]-=length;b[axis]+=length
        result.append(dict(a=a,b=b,center=center,axis=axis,height=height,radius=radius,
                           owner=n["identity"],id=[n["identity"][0],s["_component"]],inside=bool(s["m_Bound"])))
    return result


def body_components(tree):
    """Bind the serialized Ver02 bones and their distinct reference poses."""
    def joint(ptr):
        if ptr.get("m_FileID"):return -1
        return tree.ids.get(ptr.get("m_PathID"),-1)

    def vector(raw):
        # The asset reader mirrors X. The Unity scene then mirrors Z.
        return dict(x=-raw["x"],y=raw["y"],z=-raw["z"])

    result=[]
    for owner,_,script in tree.scripts({"DynamicBone_Ver02"}):
        if not script["m_Enabled"] or script.get("Colliders"):continue
        bones=[joint(ptr) for ptr in script["Bones"]]
        if not 2<=len(bones)<=32 or min(bones)<0:continue
        root=joint(script["Root"])
        if root<0:continue
        # Some right-side prefabs reference the opposite root. The first
        # bound transform remains the unambiguous owner of that branch.
        parent=bones[0]
        while parent>=0 and parent!=root:parent=tree.nodes[parent]["parent"]
        if parent<0:root=bones[0]
        patterns=[]
        for pattern in script["Patterns"]:
            if len(pattern["Params"])!=len(bones):break
            entries=[]
            for param in pattern["Params"]:
                entry={k:v for k,v in param.items() if isinstance(v,(int,float,str))}
                entry["reference"]=joint(param["RefTransform"])
                for name in ("IsRotationCalc","IsMoveLimit","IsCrush"):entry[name]=bool(param[name])
                a,b=vector(param["MoveLimitMin"]),vector(param["MoveLimitMax"])
                entry["MoveLimitMin"]={k:min(a[k],b[k]) for k in a}
                entry["MoveLimitMax"]={k:max(a[k],b[k]) for k in a}
                entries.append(entry)
            row={k:v for k,v in pattern.items() if k.startswith("EndOffset") and isinstance(v,(int,float))}
            row.update(Name=pattern["Name"],Gravity=vector(pattern["Gravity"]),
                       EndOffset=vector(pattern["EndOffset"]),Params=entries)
            patterns.append(row)
        if not patterns or len(patterns)!=len(script["Patterns"]):continue
        result.append(dict(owner=owner,root=root,bones=bones,patterns=patterns,
                           rate=script["UpdateRate"],reflect=script["ReflectSpeed"],
                           loops=script["HeavyLoopMaxCount"],force=vector(script["Force"]),
                           selected=script["PtnNo"]))
    return result


def body_profile(ch):
    body=ch["body"]
    size=body["shapeValueBody"][4]
    softness=body.get("bustSoftness",.5)
    weight=body.get("bustWeight",.5)
    # KK and KKS interpolate the two halves of each three-point curve.
    # Weight controls gravity separately. Keep the card's raw sliders intact.
    t=min(1,max(0,size*softness+.01))
    def curve(low,mid,high):
        return low+(mid-low)*(2*t) if t<.5 else mid+(high-mid)*(2*t-1)
    return dict(applied=False,size=size,softness=softness,weight=weight,
                softParameters=dict(damping=curve(.2,.1,.1),elasticity=curve(.2,.15,.05),
                                    stiffness=curve(1,.1,.01)))


COEFFICIENTS=("Damping","Elasticity","Stiffness","Inert","Radius")


def strand_nodes(tree,children):
    """Retain skin drivers, paths to them and the tips defining rotation."""
    drivers=set()
    for group in tree.components:
        for component in group:
            if not component or component.type.name!="SkinnedMeshRenderer":continue
            for ptr in component.read().m_Bones:
                if not ptr.file_id and ptr.path_id in tree.ids:drivers.add(tree.ids[ptr.path_id])
    keep=set()
    for i in drivers:
        while i>=0 and i not in keep:
            keep.add(i)
            i=tree.nodes[i]["parent"]
    # Include immediate children to preserve forks and terminal directions.
    return keep.union(*(children[i] for i in keep))


def accessory_roots(tree):
    """Resolve DBE against this prefab, including nested controllers."""
    rows={}
    attached={}
    for owner,_,script in tree.scripts({"DynamicBone"}):
        ref=script.get("m_Root") or {}
        index=tree.ids.get(ref.get("m_PathID"))
        if ref.get("m_FileID") or index is None:continue
        node=tree.nodes[index]
        if not 0<len(node["name"])<=256:continue
        curves={}
        for i,channel in enumerate(COEFFICIENTS):
            keys=script.get("m_"+channel+"Distrib",{}).get("m_Curve",[])
            if 0<len(keys)<=128:
                values=[[p[k] for k in ("time","value","inSlope","outSlope")] for p in keys]
                if all(math.isfinite(x) for point in values for x in point):curves[i]=values
        params=[script.get("m_"+k,0) for k in COEFFICIENTS]
        row=dict(name=node["name"],component=script["_component"],file=node["identity"][0],curves=curves)
        if all(math.isfinite(x) and 0<=x<=1 for x in params):row["parameters"]=params
        rows[script["_component"]]=row
        if script.get("m_Enabled"):attached[index]=(row,script) if index not in attached else None
        if len(rows)>1024:raise ValueError("动态骨链数量超限")
    slots={}
    for group in tree.components:
        for component in group:
            if not component or component.type.name!="SkinnedMeshRenderer":continue
            renderer=component.read()
            if renderer.m_Mesh.file_id or len(renderer.m_Bones)>2048:continue
            for i,ptr in enumerate(renderer.m_Bones):
                root=tree.ids.get(ptr.path_id)
                if ptr.file_id or not attached.get(root):continue
                links=slots.setdefault(root,[])
                if len(links)<64:
                    links.append(dict(renderer=str(component.path_id),mesh=str(renderer.m_Mesh.path_id),index=i))
    for i,links in slots.items():
        row,script=attached[i]
        if "parameters" not in row or script.get("m_Exclusions") or script.get("m_notRolls"):continue
        parent=tree.nodes[i]["parent"]
        while parent>=0 and parent not in attached:parent=tree.nodes[parent]["parent"]
        if attached.get(parent):
            row.update(parent=attached[parent][0]["component"],slots=links,axis=script.get("m_FreezeAxis",0))
    return list(rows.values())


class Strands:
    def __init__(self,tree,part,spec,root,attachment,body=None):
        self.map={}
        role=part["role"]
        if role not in ("hair","clothes","clothesPart","accessory"):return
        children=[[] for _ in tree.nodes]
        for i,node in enumerate(tree.nodes):
            if node["parent"]>=0:children[node["parent"]].append(i)
        large_head=attachment and attachment.get("domain")=="head" and len(children)>256
        retained=None
        for owner,_,s in tree.scripts({"DynamicBone"}):
            ref=s.get("m_Root") or {}
            first=tree.ids.get(ref.get("m_PathID"))
            if first is None or not s["m_Enabled"] or first in self.map:continue
            # Imported sleeve joints live only in the garment prefab. Use the
            # same shaped arm ancestor as palette(), not the generic hip anchor.
            # Standard rig chains retain their original animation drivers.
            rebase=body is not None
            if rebase and role in ("clothes","clothesPart"):
                anchor=first
                while anchor>=0 and tree.nodes[anchor]["name"] not in body.names:
                    anchor=tree.nodes[anchor]["parent"]
                rebase=anchor>=0 and anchor!=first and tree.nodes[anchor]["name"].startswith(
                    ("cf_j_arm","cf_s_arm","cf_j_forearm","cf_s_forearm","cf_s_elbo","cf_j_hand","cf_s_wrist"))
            skip={tree.ids.get(r["m_PathID"]) for r in s["m_Exclusions"]}
            locked={tree.ids.get(r["m_PathID"]) for r in s.get("m_notRolls",[])}
            chain=[]
            todo=[(first,-1,0.)]
            distance=[]
            indices=[]
            limit=2048 if large_head else 256
            if large_head and retained is None:retained=strand_nodes(tree,children)
            while todo and len(chain)<limit:
                i,parent,d=todo.pop()
                if i in skip:continue
                if retained and i not in retained:continue
                n=tree.nodes[i]
                indices.append((i,len(chain)))
                distance.append(d)
                slot=len(chain)
                chain.append(dict(parent=parent,driver=n["name"] if role.startswith("clothes") else None,
                                  rotate=i not in locked,matrix=right(tree.world[i])))
                if rebase:
                    ancestor=i
                    while ancestor>=0 and tree.nodes[ancestor]["name"] not in body.names:
                        ancestor=tree.nodes[ancestor]["parent"]
                    if ancestor>=0:
                        driver=tree.nodes[ancestor]["name"]
                        bind=body.transform(driver)@np.linalg.pinv(tree.world[ancestor])@tree.world[i]
                        chain[-1].update(driver=driver,matrix=right(bind),localOffset=True)
                if not children[i] and len(chain)<limit:
                    # DynamicBone may model a whole lock as a single joint and
                    # a virtual tip. The tip has no renderer or binding slot.
                    tip=tree.world[i].copy()
                    extension=float(s.get("m_EndLength",0))
                    local=s.get("m_EndOffset",{})
                    if extension>0 and n["parent"]>=0:
                        delta=(tip[:3,3]-tree.world[n["parent"]][:3,3])*extension
                    elif local:
                        delta=tip[:3,:3]@np.array([local["x"],local["y"],local["z"]])
                    else:delta=None
                    if delta is not None and 1e-7<np.linalg.norm(delta)<2:
                        tip[:3,3]+=delta
                        end=dict(parent=slot,driver=None,rotate=False,matrix=right(tip))
                        if body is not None and chain[slot].get("localOffset"):
                            end.update(driver=driver,localOffset=True,
                                       matrix=right(bind@np.linalg.pinv(tree.world[i])@tip))
                        chain.append(end)
                        distance.append(d+float(np.linalg.norm(delta)))
                for child in reversed(children[i]):
                    length=float(np.linalg.norm(tree.world[child][:3,3]-tree.world[i][:3,3]))
                    todo.append((child,slot,d+length))
            if len(chain)<2:continue
            span=max(distance) or 1
            for bone,t in zip(chain,distance):
                values=[]
                for key in COEFFICIENTS:
                    v=s["m_"+key]*curve(s.get("m_"+key+"Distrib",{}),t/span)
                    values.append(max(0,min(1,v)))
                bone["parameters"]=values
            node=tree.nodes[first]
            identity=[role,part["index"],part.get("guid"),spec["MainAB"],spec["MainData"],
                      node["identity"][0],s["_component"]]
            skirt=role=="clothes" and (part["index"]==1 or "sk_" in node["name"])
            desc=dict(version=2,role="clothes" if role=="clothesPart" else role,identity=identity,
                      rootName=node["name"],attachment=attachment,parent=right(root),
                      owner=right(tree.world[owner]),bones=chain,force=point(s["m_Force"]),
                      gravity=point(s["m_Gravity"]),axis=s["m_FreezeAxis"],rate=s["m_UpdateRate"],
                      # At attachment the loader repopulates even an empty collider list.
                      bodyCollisions=s.get("m_Colliders") is not None,skirt=skirt,skirtBase=skirt)
            if role in ("hair","accessory") and (part.get("native") or part.get("fields") or {}).get("noShake"):
                desc["noShake"]=True
            for i,j in indices:self.map[i]=desc,j

    def attach(self,tree,renderer,skin):
        if not self.map:return
        paths={}
        result=[]
        links={}
        for j,p in enumerate(renderer.m_Bones):
            if j>=len(skin["joints"]):break
            target=tree.ids.get(p.path_id,-1)
            while target>=0 and target not in self.map:target=tree.nodes[target]["parent"]
            if target<0:continue
            profile,index=self.map[target]
            if id(profile) not in paths:
                paths[id(profile)]=len(result)
                result.append(profile)
            links[str(j)]=[paths[id(profile)],"hair:"+str(index)]
        if result:skin.update(dynamics=result,dynamicBindings=links)
