"""Transform trees, Unity ZXY rotations and slider tracks from local assets."""
from copy import deepcopy
from base64 import b64encode,b64decode
import math
import struct
import zlib
import msgpack
import numpy as np
from .assets import ByteCache,find,files,objects_of,script_bytes,check_cancel


def xyz(v):
    return [v.x,v.y,v.z]


def quat(x,y,z,w):
    d=math.sqrt(x*x+y*y+z*z+w*w)
    return [x/d,y/d,z/d,w/d] if d>1e-10 else [0,0,0,1]


def mul(a,b):
    x,y,z,w=a
    X,Y,Z,W=b
    return quat(w*X+x*W+y*Z-z*Y,w*Y+y*W+z*X-x*Z,w*Z+z*W+x*Y-y*X,w*W-x*X-y*Y-z*Z)


def euler(degrees):
    x,y,z=[math.radians(v)*.5 for v in degrees]
    sx,sy,sz=map(math.sin,(x,y,z))
    cx,cy,cz=map(math.cos,(x,y,z))
    return quat(cy*sx*cz+sy*cx*sz,sy*cx*cz-cy*sx*sz,cy*cx*sz-sy*sx*cz,cy*cx*cz+sy*sx*sz)


def matrix(position,rotation,scale):
    x,y,z,w=rotation
    a,b,c=scale
    return np.array([[(1-2*(y*y+z*z))*a,2*(x*y-w*z)*b,2*(x*z+w*y)*c,position[0]],
                     [2*(x*y+w*z)*a,(1-2*(x*x+z*z))*b,2*(y*z-w*x)*c,position[1]],
                     [2*(x*z-w*y)*a,2*(y*z+w*x)*b,(1-2*(x*x+y*y))*c,position[2]],
                     [0.,0.,0.,1.]])


def local(n):
    return matrix(n["position"],n["rotation"],n["scale"])


def right(m):
    out=m.copy()
    out[0,:]*=-1
    out[:,0]*=-1
    return out.T.ravel().tolist()


def identifier(obj):
    return dict(file=obj.assets_file.name,pathId=str(obj.path_id))


# Store local prefab data before applying any sliders, hair length or ABMX.
# A byte snapshot cannot keep a UnityPy environment or its mappings alive.
_prefabs=ByteCache(8<<20)


class Tree:
    def __init__(self,assets,root):
        self.assets=assets
        origin=assets.sources.get(id(root.assets_file))
        key=(origin,root.path_id) if origin else None
        saved=_prefabs.get(key) if key else None
        if saved:
            self.nodes,self.ids,self.names,components,self.active,self.paths=msgpack.unpackb(saved,strict_map_key=False)
            self.components=[[root.assets_file.objects[i] for i in group] for group in components]
            self.update()
            return
        self.nodes=[]
        self.ids={}
        self.names={}
        self.components=[]
        self.active=[]
        self.paths=[]
        top=root.read()
        if not top.m_Component:raise ValueError("empty object")
        stack=[(top.m_Component[0].component,-1)]
        while stack:
            if len(self.nodes)%128==0:check_cancel()
            ptr,parent=stack.pop()
            if ptr.file_id:key=None
            obj=assets.obj(ptr)
            if not obj:
                key=None
                continue
            if obj.path_id in self.ids or len(self.nodes)>24000:raise ValueError("bad transform tree")
            tr=obj.read()
            if tr.m_GameObject.file_id:key=None
            game=assets.obj(tr.m_GameObject).read()
            if any(pair.component.file_id for pair in game.m_Component[1:]):key=None
            i=len(self.nodes)
            self.ids[obj.path_id]=i
            self.names.setdefault(game.m_Name,i)
            self.components.append([assets.obj(pair.component) for pair in game.m_Component[1:]])
            self.active.append(bool(game.m_IsActive) and (parent<0 or self.active[parent]))
            path=(self.paths[parent]+"/" if parent>0 else "")+game.m_Name if parent>=0 else ""
            if len(path)>4096:raise ValueError("transform path too long")
            self.paths.append(path)
            rotation=tr.m_LocalRotation
            self.nodes.append(dict(name=game.m_Name,identity=[obj.assets_file.name,str(tr.m_GameObject.path_id)],parent=parent,
                position=xyz(tr.m_LocalPosition),rotation=xyz(rotation)+[rotation.w],scale=xyz(tr.m_LocalScale)))
            stack.extend((child,i) for child in reversed(tr.m_Children))
        if (key and 20<=len(self.nodes)<=4096 and sum(map(len,self.paths))<=1<<20 and
                all(c and c.assets_file is root.assets_file for group in self.components for c in group)):
            ids=[[c.path_id for c in group] for group in self.components]
            data=msgpack.packb((self.nodes,self.ids,self.names,ids,self.active,self.paths))
            _prefabs.put(key,data,len(data))
        self.update()

    def update(self):
        self.world=[]
        for n in self.nodes:
            m=local(n)
            self.world.append(self.world[n["parent"]]@m if n["parent"]>=0 else m)

    def scripts(self,wanted):
        for i,comps in enumerate(self.components):
            for obj in comps:
                if not obj or obj.type.name!="MonoBehaviour":continue
                try:
                    script=self.assets.obj(obj.read().m_Script)
                    name=script.peek_name() if script else None
                    if name in wanted:
                        data=obj.read_typetree()
                        data["_component"]=str(obj.path_id)
                        yield i,name,data
                except (KeyError,TypeError,AttributeError,ValueError):continue

    def transform(self,name):
        return self.world[self.names[name]]

    def binding_table(self):
        return [[zlib.crc32(p.encode("utf8")),i] for i,p in enumerate(self.paths) if i]


def tracks(blob):
    count=struct.unpack_from("<I",blob)[0]
    if count>4096:raise ValueError("shape count")
    at=4
    result={}
    for _ in range(count):
        n=blob[at];at+=1
        if n>=128:raise ValueError("shape key")
        name=blob[at:at+n].decode("utf8");at+=n
        size=struct.unpack_from("<I",blob,at)[0];at+=4
        if not 0<size<=4096:raise ValueError("shape frames")
        result[name]=np.frombuffer(blob,dtype="<f",count=10*size,offset=at).reshape(size,10)[:,1:].astype(float)
        at+=40*size
    return result


def sliders(blob,rules,values,unlocked=True):
    keyframes=tracks(blob)
    result={}
    for line in rules.decode("utf-8-sig").splitlines():
        fields=line.split("\t")
        if len(fields)<11 or not fields[0].isdigit():continue
        index,name=int(fields[0]),fields[1]
        if index>=len(values) or name not in keyframes:continue
        curve=keyframes[name]
        t=float(values[index])*(len(curve)-1)
        if not math.isfinite(t) or abs(t)>100000:raise ValueError("invalid shape")
        if not unlocked:t=min(len(curve)-1,max(0,t))
        left=min(max(int(t),0),len(curve)-2)
        sample=curve[0]
        if len(curve)>1:
            diff=curve[left+1]-curve[left]
            diff[3:6]=(diff[3:6]+180)%360-180
            sample=curve[left]+(t-left)*diff
            # Unlocked shape controls extend position and scale across the
            # whole keyed range. The tangent of the outer span can be flat.
            if t<0 or t>len(curve)-1:
                rate=float(values[index])
                span=curve[-1]-curve[0]
                span[3:6]=(span[3:6]+180)%360-180
                sample=curve[0]+rate*span
                if (("thigh" in name and "01" in name) or
                    any(tag in name for tag in ("cf_s_Mune","cf_s_Mouth","cf_s_LegLow","cf_s_MayuTip")) or
                    name.startswith("cf_a_bust") and name.endswith("_size")):
                    sample[3:6]=curve[0 if t<0 else -1,3:6]
        row=result.setdefault(name,[None]*9)
        for i,bit in enumerate(fields[2:11]):
            if bit=="1":row[i]=float(sample[i])
    return result


def set_channels(node,channels):
    for offset,field in [(0,"position"),(6,"scale")]:
        for i,v in enumerate(channels[offset:offset+3]):
            if v is not None:node[field][i]=v
    if any(v is not None for v in channels[3:6]):
        node["rotation"]=euler([v or 0 for v in channels[3:6]])


def inverse_scale(value):
    # Unlocked sliders legitimately mirror a local axis. Replacing every
    # negative value with epsilon would send the camera bounds off the model.
    if abs(value)<1e-6:return 1.0
    return 1.0/value


def body_shape(tree,rows):
    # A channel group may feed more than one bone. Sum translation tracks,
    # multiply scale tracks, and keep the remaining authored rest channels.
    def row(key):
        values=rows.get("cf_a_"+key,[None]*9)
        return [float(v) if v is not None else float(i>=6) for i,v in enumerate(values)]
    def put(name,t=None,r=None,s=None):
        if name not in tree.names:return
        node=tree.nodes[tree.names[name]]
        if t is not None:
            node["position"]=[old if new is None else new for old,new in zip(node["position"],t)]
        if r is not None:node["rotation"]=euler(r)
        if s is not None:node["scale"]=list(s)
    def combine(*keys):
        a=np.array([row(k) for k in keys])
        return [*a[:,:6].sum(axis=0),*a[:,6:].prod(axis=0)]
    aid=row("height_aid")[6]
    put("cf_n_height",s=row("height")[6:])
    put("cf_d_kokan",[None,None,row("dan")[2]])
    head,neck=row("head"),row("neck")
    put("cf_s_head",[None,head[1],None],s=[v*aid for v in head[6:]])
    put("cf_s_neck",[None,0,neck[2]],s=[neck[6]*aid,1,neck[8]*aid])
    for bone,extra in (("spine01","berry"),("spine02","spine02_aid_berry"),("spine03",None),
                       ("waist01","berry"),("waist02",None)):
        a=combine(bone,extra) if extra else row(bone)
        put("cf_s_"+bone,[None,a[1] if extra=="berry" else None,a[2]],(a[3],0,0),
            (a[6]*aid,a[7] if extra=="berry" else 1,a[8]*aid))
    # Combine waist/hip tracks around the eight skirt attachment points.
    front,back=row("sk_berry"),row("sk_siri")
    put("cf_d_sk_top",s=[aid]*3)
    bend_x,bend_z=[(row("sk_thigh01_"+axis)[3]+180)%360-180 for axis in ("sx","sz")]
    for j in range(8):
        tag=f"sk_{j:02d}"
        base=row(tag+"_00")
        delta=row(tag+"_01")
        sign=1 if j<4 else -1
        side=min(j,8-j)
        x=base[0]+delta[0]+sign*(back[0]*(0,0,.5,1,0)[side]-front[0]*(0,.5,1,0,0)[side])
        z=base[2]+delta[2]+(front[2] if side<=1 else back[2] if side>=3 else 0)
        correction=.6*(bend_x+bend_z) if j%2 else bend_x if side==2 else bend_z
        angle=base[3]+delta[3]+delta[5]+correction
        if side>=3:angle+=back[3]
        put("cf_d_"+tag+"_00",[x,None,z],[angle,base[4],base[5]])
    center=combine("hit_berry_shape","hit_berry_shape2","hit_berry_shape3")
    center[1]+=2*row("hit_spinety_shape")[1]
    put("cf_hit_berry",center[:3],s=np.array(center[6:])*aid)
    for name,key,numbers in [("spine01","spine01",(1,2)),("spine02","spine02",(1,2,3)),
                             ("arm","arm",(2,3,4)),("shoulder","shoulder",(1,2,3)),
                             ("siri","siri",range(1,7)),("waist","waist",range(1,6)),
                             ("bust02","bust",(1,2))]:
        hit=combine(*(f"hit_{key}_shape{i}" for i in numbers))
        scale=np.array(hit[6:])*(1 if name=="bust02" else aid)
        if name=="arm":scale[0]=1
        if name=="waist":
            hit[1]+=row("hit_spinety_shape")[1]
            # The first two waist tracks control uniform girth via X.
            girth=row("hit_waist_shape1")[6]*row("hit_waist_shape2")[6]
            scale=np.array(combine(*("hit_waist_shape"+str(i) for i in (3,4,5)))[6:])*aid*girth
            hit[2]=row("hit_waist_shape2")[2]+row("hit_waist_shape3")[2]
        if name=="siri":
            tracks=[row("hit_siri_shape"+str(i)) for i in numbers]
            hit[1]=sum(tracks[i][1] for i in (2,3,5))
            hit[2]=sum(tracks[i][2] for i in (0,2,5))
            scale=np.prod([tracks[i][6:] for i in (0,2,3)],axis=0)*aid*tracks[5][6]
        for suffix in ([""] if name=="spine01" else ["_L","_R"]):
            pos=[None,None,hit[2]]
            if name in ("siri","bust02","shoulder"):pos[0]=hit[0]*(-1 if suffix=="_R" else 1)
            if name!="spine01":pos[1]=hit[1]
            put("cf_hit_"+name+suffix,None if name=="arm" else pos,s=scale)
    for side,sign in [("L",1),("R",-1)]:
        end="_"+side
        def limb(bone,*args,**kw):put("cf_s_"+bone+end,*args,**kw)
        limb("hand",s=[aid]*3)
        shoulder=row("shoulder")
        for name,key in (("shoulder02","shoulder"),("arm01","arm")):
            a=row(key+end+"_aid03")
            limb(name,[a[0]+(sign*shoulder[0] if key=="shoulder" else 0),shoulder[1],0 if key=="shoulder" else None],
                 s=(shoulder[6] if key=="shoulder" else 1,shoulder[7]*aid,shoulder[8]*a[8]*aid))
        for name,keys in (("arm02",["arm02"]),("arm03",["arm03_blend01","arm03_blend02"]),
                          ("forearm01",["farm01"]),("forearm02",["farm02_blend01","farm02_blend03"]),
                          ("wrist",["farm03"])):
            a=combine(*keys)
            limb(name,[None,a[1],a[2]] if name=="arm02" else None,
                 r=(0,0,0) if name=="forearm02" else None,s=(1,a[7]*aid,a[8]*aid))
        for bone in ("thigh01","thigh02","thigh03","leg01","leg02","leg03"):
            key=bone+end
            if bone=="thigh01":a=combine(key,key+"_aid")
            elif bone=="thigh02":a=combine(key+"_blend01",key+"_blend03")
            else:a=row("leg03" if bone=="leg03" else key)
            gain=1 if bone=="leg03" else aid
            limb(bone,([None,a[1],a[2]] if bone=="leg02" else [a[0],None,a[2]]) if bone!="leg03" else None,
                 [a[3],0,a[5]] if bone in ("thigh01","thigh03") else None,(a[6]*gain,1,a[8]*gain))
        seat,w1,w2=row("siri"),row("waist01"),row("waist02")
        limb("siri",[0,seat[1],seat[2]+.3*w2[2]],[seat[3],0,0],
             [seat[6]+.5*(w2[6]-1),seat[7],seat[8]+.5*(w1[8]+w2[8]-2)])
        base=combine("bust_ty","bust00_aid03_sz","bust00_aid02_sz","bust_L_ry","bust_rx")
        limb("bust00",[None,row("bust_ty")[1],base[2]],[row("bust_rx")[3],0,0])
        depth=row("bust_tz")
        for j in (1,2,3):
            name="bust0"+str(j)
            size=row(name+"_size")
            shape=row(name+"_shape1")
            dx=row("bust"+end+"_tx")[0] if j==1 else None
            ry=row("bust"+end+"_ry")[4]+sign*size[4] if j==1 else 0
            pos=[dx,size[1],size[2]+depth[2]*[0,0,1,.5][j]]
            put("cf_d_"+name+end,pos,[size[3],ry,0],size[6:])
            width=[shape[q]*(depth[q] if j>1 else 1) for q in (6,7)]
            limb(name,[sign*shape[0] if j!=3 else None,shape[1],shape[2]],
                 [shape[3],sign*shape[4],0],width+[[1,depth[8],shape[8],1][j]])
        size,shift=row("bnip01_size"),row("bnip01")
        attached=row("d_bnip01_size")
        put("cf_d_bnip01"+end,[None,None,size[2]+shift[2]],s=[attached[6],attached[6],attached[8]])
        limb("bnip01",[None,None,(.01-shift[2])*1.2],s=combine("bnip01","bnip01_size")[6:])
        limb("bnip025",s=[(1.2*row("bnip02_size")[i] if i<8 else 1)*inverse_scale(shift[i]) for i in range(6,9)])
        intermediate=row("bnip015_size")
        limb("bnip015",[None,None,.0125+intermediate[2]-shift[2]],s=[.1+intermediate[6]*intermediate[7]]*2+[.1+intermediate[6]*intermediate[8]])
        tip=combine("bnip02","bnip02_size")
        limb("bnip02",[None,None,.004+tip[2]+shift[0]],s=tip[6:])
        attach=combine("bnipacc_stand","bnipacc_size")
        limb("bnipacc",[None,None,row("bnipacc_stand")[2]],s=[attach[i]*inverse_scale(tip[i]) for i in (6,7,8)])


def apply_bones(tree,mods):
    changes={}
    for edit in mods:
        name=edit["bone"]
        if name not in tree.names:continue
        node=tree.nodes[tree.names[name]]
        scale=edit.get("scale",[1]*3)
        pos=edit.get("position",[0]*3)
        rot=edit.get("rotation",[0]*3)
        length=edit.get("length",1)
        node["scale"]=[a*b for a,b in zip(node["scale"],scale)]
        node["position"]=[a*length+b for a,b in zip(node["position"],pos)]
        node["rotation"]=mul(node["rotation"],euler(rot))
        changes[name]=dict(scale=scale!=[1]*3,scaleFactor=scale,rotation=any(rot),position=any(pos) or length!=1)
    tree.update()
    return changes


def text(env,name):
    for f in files(env):
        for o in objects_of(f,"TextAsset"):
            if o.peek_name().casefold()==name.casefold():return script_bytes(o)
    raise LookupError(name)


class Rig:
    def __init__(self,assets,ch,head):
        env=assets.bundle("chara/oo_base.unity3d")
        rules=assets.bundle("list/customshape.unity3d")
        self.body=Tree(assets,find(env,"p_cf_body_bone"))
        self.head=Tree(assets,find(env,"p_cf_head_bone"))
        body=deepcopy(self.body.nodes)
        # Prefab attachment transforms override the generic base head.
        if len(head)>2:
            tree=head[2]
            for name,i in self.head.names.items():
                if name.startswith("a_n_") and name in tree.names:
                    source=tree.nodes[tree.names[name]]
                    for k in ("position","rotation","scale"):self.head.nodes[i][k]=source[k][:]
        rest=deepcopy(self.head.nodes)
        unlocked=ch.get("sliderUnlocker",ch["game"]=="KK")
        body_curve=text(env,"cf_anmShapeBody")
        body_rules=text(rules,"cf_custombody")
        sizes=sliders(body_curve,body_rules,ch["body"]["shapeValueBody"],unlocked)
        body_shape(self.body,sizes)
        try:
            curve=text(head[0],head[1]["ShapeAnime"])
        except (KeyError,LookupError):
            curve=text(assets.bundle("chara/bo_head_00.unity3d"),"cf_anmShapeHead_00")
        head_rules=text(rules,"cf_customhead")
        face=sliders(curve,head_rules,ch["face"]["shapeValueFace"],unlocked)
        for name,channels in face.items():
            if name in self.head.names:set_channels(self.head.nodes[self.head.names[name]],channels)
        mods=[]
        self.accessory_edits={}
        for edit in ch.get("boneModifiers",[]):
            where=edit.get("location",1)
            if where in (0,1):mods.append(edit)
            elif isinstance(where,int) and 10<=where<522:
                self.accessory_edits.setdefault(where-10,[]).append(edit)
        changes=apply_bones(self.body,mods)
        apply_bones(self.head,mods)
        self.pivot=self.body.transform("cf_s_head")
        self.reference=rest
        self.motion=dict(version=1,enabled=True,sex=ch["sex"],body=dict(nodes=self.body.nodes,restNodes=body),
                         head=dict(nodes=self.head.nodes),bindingTable=self.body.binding_table(),modifiers=changes,
                         handCorrections=[])
        self.shape=dict(body=len(sizes),head=len(face),abmx=len(changes))
        # The interactive worker uses the very same curves, including the
        # selected head mod. No asset lookup or mesh rebuild during dragging.
        self.sculpt=None
        if len(curve)+len(body_curve)<1<<20 and len(rest)<1024:
            def recipe(blob,rules,nodes,values):
                return dict(curve=b64encode(blob).decode(),rules=b64encode(rules).decode(),
                    nodes=[[n["name"],n["position"],n["rotation"],n["scale"]] for n in nodes],values=values)
            self.sculpt=dict(unlocked=unlocked,mods=mods,
                face=recipe(curve,head_rules,rest,ch["face"]["shapeValueFace"]),
                body=recipe(body_curve,body_rules,body,ch["body"]["shapeValueBody"]))


class LocalPose:
    def __init__(self,rows):
        self.nodes=[dict(name=k,position=p,rotation=q,scale=s) for k,p,q,s in rows]
        self.names={n["name"]:i for i,n in enumerate(self.nodes)}

    def update(self):
        pass  # Only local channels are streamed. Unity composes the hierarchy.


def sample_sculpt(recipe,changes):
    result={}
    for area in ("face","body"):
        row=recipe[area]
        values=row["values"][:]
        edits=[e for e in changes if e["area"]==area]
        if not edits:continue
        for e in edits:values[e["index"]]=e["value"]
        tree=LocalPose(row["nodes"])
        sampled=sliders(b64decode(row["curve"]),b64decode(row["rules"]),values,recipe["unlocked"])
        if area=="body":body_shape(tree,sampled)
        else:
            for name,channels in sampled.items():
                if name in tree.names:set_channels(tree.nodes[tree.names[name]],channels)
        apply_bones(tree,recipe["mods"])
        result[area]=[[*n["position"],*n["rotation"],*n["scale"]] for n in tree.nodes]
    return result
