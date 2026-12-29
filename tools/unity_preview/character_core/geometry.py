"""Export selected renderers, not all objects in the source bundle."""
from collections import defaultdict
import base64
import re
import zlib
import numpy as np
from UnityPy.helpers.MeshHelper import MeshHandler
from .dynamics import Strands
from .rig import apply_bones,euler,identifier,local,matrix,right


class Buffer:
    def __init__(self):
        self.data=bytearray()
        self.stream=None
        self.pending=None
        self.chunks=[]
        self.sent=0

    def write(self,values,dtype="<f4"):
        blob=np.asarray(values,dtype=dtype).tobytes()
        offset=len(self.data)
        if len(blob)+offset>256<<20:raise ValueError("网格数据超限")
        self.data.extend(blob)
        return [offset,len(blob)]

    def seal_part(self,encoder):
        # Geometry, repaired weights and expression deltas of earlier parts
        # are final. Only one bounded chunk can be in flight per request.
        if len(self.data)-self.sent<256<<10:return
        if self.pending is not None:
            if not self.pending.done():return
            self.chunks.append(self.pending.result())
        if self.stream is None:self.stream=zlib.compressobj(1)
        end=min(len(self.data),self.sent+(8<<20))
        self.pending=encoder.submit(self.stream.compress,bytes(memoryview(self.data)[self.sent:end]))
        self.sent=end

    def packet(self):
        if self.stream is None:
            packed=zlib.compress(self.data,1)
        else:
            self.chunks.append(self.pending.result())
            self.chunks.append(self.stream.compress(memoryview(self.data)[self.sent:]))
            self.chunks.append(self.stream.flush())
            packed=b"".join(self.chunks)
        return dict(bytes=len(self.data),deflate=base64.b64encode(packed).decode("ascii"))


def bind_matrix(m):
    return np.array([[getattr(m,f"e{r}{c}") for c in range(4)] for r in range(4)])


def repair_skin(out,geometry,bone_count):
    """Fill missing influences from the same triangle fan in bind space."""
    def view(key,width,dtype="<f4"):
        start,size=geometry[key]
        return np.frombuffer(out.data,dtype,count=size//4,offset=start).reshape(-1,width)
    weights=view("skinWeight",4)
    indices=view("skinIndex",4)
    # An invalid padding lane still reaches the GPU. Reject negative and
    # fractional joint numbers even if the other lanes are well-formed.
    bad=(indices<0)|(indices>=bone_count)|(indices!=np.floor(indices))|~np.isfinite(indices)
    if bad.any():
        geometry["invalidInfluences"]=int(np.count_nonzero(bad & (weights>0)))
        weights[bad]=0
        indices[bad]=0
    weights[(weights<0)|~np.isfinite(weights)]=0
    totals=weights.sum(axis=1,dtype=np.float64)
    missing=totals<=1e-12
    weights[missing]=0
    drift=(~missing)&(np.abs(totals-1)>1e-5)
    if drift.any():
        weights[drift]=weights[drift]/totals[drift,None]
        geometry["normalizedWeights"]=int(drift.sum())
    if not missing.any():return 0
    positions=view("position",3)
    faces=view("index",3,"<u4")
    count=0
    # A UV split can leave a whole disconnected island unweighted. Use its
    # exact duplicate positions only when all weighted copies agree.
    gaps=np.flatnonzero(missing)
    if len(gaps)<=8192:
        wanted={positions[i].tobytes():None for i in gaps}
        for i in range(len(weights)):
            if missing[i]:continue
            key=positions[i].tobytes()
            if key not in wanted:continue
            first=wanted[key]
            if first is None:
                if (indices[i]>=0).all() and (indices[i]<bone_count).all():wanted[key]=i
            elif first>=0 and (not np.array_equal(indices[first],indices[i]) or
                               not np.array_equal(weights[first],weights[i])):
                wanted[key]=-1
        for i in gaps:
            src=wanted[positions[i].tobytes()]
            if src is None or src<0:continue
            weights[i]=weights[src]
            indices[i]=indices[src]
            missing[i]=False
            count+=1
        if not missing.any():return count
    # Bound work on damaged assets. Never borrow from a nearby disconnected
    # surface (another sleeve, for example) just because it is close in 3D.
    patch=faces[missing[faces].any(axis=1)]
    # Dense cuffs and gloves can take dozens of hops. Bound the total
    # triangle visits instead of abandoning every island after eight hops.
    visits=0
    while len(patch) and len(patch)<=100000:
        visits+=len(patch)
        if visits>800000:break
        row,col=np.where(missing[patch])
        dst=np.repeat(patch[row,col],2)
        src=patch[row[:,None],(col[:,None]+[1,2])%3].ravel()
        valid=~missing[src] & (indices[src]>=0).all(axis=1) & (indices[src]<bone_count).all(axis=1)
        if not valid.any():break
        dst,src=dst[valid],src[valid]
        dist=np.sum((positions[dst]-positions[src])**2,axis=1)
        order=np.lexsort((src,dist,dst))
        best=order[np.r_[True,np.diff(dst[order])!=0]]
        dst,src=dst[best],src[best]
        weights[dst]=weights[src]
        indices[dst]=indices[src]
        missing[dst]=False
        count+=len(dst)
        patch=patch[missing[patch].any(axis=1)]
    return count


class PreviewMesh(MeshHandler):
    """View interleaved float channels directly instead of building tuples
    per vertex. Use UnityPy's decoder for packed or nonstandard channels."""
    def read_vertex_data(self,channels,streams):
        data=self.src.m_VertexData
        count=data.m_VertexCount
        if (not count or not isinstance(data.m_DataSize,(bytes,bytearray,memoryview)) or
                not data.m_DataSize or self.endianess!="<" or self.src.m_MeshCompression or
                any(c.dimension and c.format!=0 for c in channels)):
            return super().read_vertex_data(channels,streams)
        if not 0<count<=2000000:raise ValueError("顶点数量超限")
        self.m_VertexCount=count
        for i,c in enumerate(channels):
            if not c.dimension:continue
            stream=streams[c.stream]
            if not (stream.channelMask>>i)&1:continue
            dim=c.dimension&15
            if not 1<=dim<=4 or c.offset+4*dim>stream.stride:raise ValueError("无效顶点通道")
            values=np.ndarray((count,dim),dtype="<f4",buffer=data.m_DataSize,
                              offset=stream.offset+c.offset,strides=(stream.stride,4))
            self.assign_channel_vertex_data(i,values)

    def decompress_compressed_mesh(self):
        super().decompress_compressed_mesh()
        # UnityPy resets the count from the packed stream even on meshes
        # whose positions came entirely from the interleaved buffer.
        if not self.m_VertexCount and isinstance(self.m_Vertices,np.ndarray):
            self.m_VertexCount=len(self.m_Vertices)

    def triangles(self):
        parts=self.src.m_SubMeshes
        if not all(p.topology==0 and p.indexCount%3==0 for p in parts):
            yield from self.get_triangles()
            return
        width=2 if self.m_Use16BitIndices else 4
        for p in parts:
            first=p.firstByte//width
            if first<0 or p.indexCount<0 or first+p.indexCount>len(self.m_IndexBuffer):
                raise ValueError("三角面范围越界")
            yield np.asarray(self.m_IndexBuffer[first:first+p.indexCount],dtype="<u4").reshape(-1,3)


def mesh_data(mesh,out):
    h=PreviewMesh(mesh)
    h.process()
    count=len(h.m_Vertices)
    if not 0<count<=2000000:raise ValueError("顶点数量超限")
    def vectors(data,size,reflect=False):
        if data is None or not len(data):return None
        a=np.asarray(data,dtype="<f4")[:,:size].copy()
        if a.shape!=(count,size) or not np.all(np.isfinite(a)):
            if data is h.m_Vertices:raise ValueError("无效顶点位置")
            return None
        if reflect:
            a[:,0]*=-1
            # A reflected tangent frame reverses handedness. Unity reflects
            # Z again on import, restoring the original sign of the bitangent.
            if size==4:a[:,3]*=-1
        return out.write(a)
    fields={"position":vectors(h.m_Vertices,3,True),"normal":vectors(h.m_Normals,3,True),
            "tangent":vectors(h.m_Tangents,4,True),"skinIndex":vectors(h.m_BoneIndices,4),
            "skinWeight":vectors(h.m_BoneWeights,4)}
    result={k:v for k,v in fields.items() if v}
    result["uv"]={}
    for n in range(4):
        channel=vectors(getattr(h,"m_UV"+str(n),None),2)
        if channel:result["uv"][str(n)]=channel
    if "0" not in result["uv"]:result["uv"]["0"]=out.write(np.zeros((count,2),np.float32))
    start=0
    groups=[]
    index_at=len(out.data)
    for slot,triangles in enumerate(h.triangles()):
        if not len(triangles):continue
        a=np.asarray(triangles,dtype="<u4")
        if a.max()>=count:raise ValueError("三角面索引越界")
        out.write(a[:,::-1],"<u4")
        groups.append(dict(start=start,count=int(a.size),materialIndex=slot))
        start+=a.size
    if not groups:raise ValueError("空网格")
    result.update(index=[index_at,len(out.data)-index_at],groups=groups)
    return result,count


def expressions(item,mesh,out,targets):
    shapes=mesh.m_Shapes
    if not shapes or not shapes.channels:return
    start=len(out.data)
    rows=[]
    # Eyebrows may live on the face or a separate mesh. Their channel
    # names differ across head mods, so bind the selected FBS indices.
    brows={p[k] for p in targets.get("browPatterns",[]) for k in ("Close","Open")}
    for index,channel in enumerate(shapes.channels):
        if channel.frameCount<=0:continue
        if index not in brows and not re.match(r"^(eye|kuti)_",channel.name,re.I):continue
        step=shapes.shapes[channel.frameIndex+channel.frameCount-1]
        if step.vertexCount>item["vertices"]:raise ValueError("表情顶点超限")
        points=shapes.vertices[step.firstVertex:step.firstVertex+step.vertexCount]
        if any(x.index>=item["vertices"] for x in points):raise ValueError("表情索引越界")
        ix=out.write([x.index for x in points],"<u4")[0]
        pos=out.write([(v.vertex.x,v.vertex.y,v.vertex.z) for v in points])[0]
        rows.append(dict(name=channel.name,baseline=0,count=len(points),delta=dict(indices=ix-start,position=pos-start)))
    if not rows:return
    item["geometry"]["studioFaceBytes"]=[start,len(out.data)-start]
    item["studioFace"]=rows
    def key(i):
        return shapes.channels[i].name if 0<=i<len(shapes.channels) else ""
    for field,pairs in targets.items():
        item[field]=[[key(v["Close"]),key(v["Open"])] for v in pairs]


def offset_moves(rows):
    result=np.eye(4)
    if not isinstance(rows,list) or len(rows)<3 or not isinstance(rows[2],list):return result
    data=rows[2]
    for i in range(0,min(6,len(data)-2),3):
        pos,rot,scale=data[i:i+3]
        if not all(isinstance(v,list) and len(v)==3 for v in (pos,rot,scale)):continue
        result=result@matrix([p*.01 for p in pos],euler(rot),scale)
    return result


def anchor_for(rig,part,spec):
    role=part["role"]
    head=role in ("head","hair")
    if role=="hair":
        parent=rig.pivot@rig.head.transform("cf_J_FaceUp_ty")
        fields=part.get("fields",{})
        return parent,dict(domain="body",joint="cf_s_head"),matrix(fields.get("pos",[0]*3),euler(fields.get("rot",[0]*3)),fields.get("scl",[1]*3))
    if role=="accessory":
        fields=part.get("native") or part["fields"]
        key=fields.get("parentKey") or spec.get("Parent","")
        head=key in rig.head.names
        if head:base=rig.pivot@rig.head.transform(key)
        elif key in rig.body.names:base=rig.body.transform(key)
        else:
            # Keep the saved parent if it exists. A removed custom slot
            # can still have a valid default parent on the same list row.
            default=spec.get("Parent","")
            if default in rig.head.names:
                head=True
                key=default
                base=rig.pivot@rig.head.transform(key)
            elif default in rig.body.names:
                key=default
                base=rig.body.transform(key)
            elif fields.get("partsOfHead"):
                key="cf_s_head"
                base=rig.pivot
            else:base=np.eye(4)
        return base,dict(domain="head" if head else "body",joint=key),offset_moves(fields.get("addMove"))
    return (rig.pivot,dict(domain="body",joint="cf_s_head"),np.eye(4)) if head else (np.eye(4),None,np.eye(4))


def verified_prefix(tree,renderer,mesh,world,geometry,out):
    """Verify a shorter skin table against the prefab before retargeting."""
    count=min(len(renderer.m_Bones),len(mesh.m_BindPose))
    if not count or not geometry or out is None:return False
    def lanes(field):
        start,size=geometry[field]
        return np.frombuffer(out.data,"<f4",offset=start,count=size//4)
    weights=lanes("skinWeight")
    used=np.unique(lanes("skinIndex")[weights>0])
    if not used.size or not np.isfinite(used).all() or used.min()<0 or used.max()>=count:return False
    for index in used:
        k=int(index)
        if index!=k:return False
        ref=renderer.m_Bones[k]
        node=tree.ids.get(ref.path_id)
        if ref.file_id or node is None:return False
        bind=tree.world[node]@bind_matrix(mesh.m_BindPose[k])
        if not np.allclose(bind,world,atol=1e-4,rtol=1e-5):return False
    return True


def palette(rig,tree,renderer,mesh,domain,renderer_world,*,local_joint=None,geometry=None,out=None):
    if not renderer.m_Bones:return None
    if len(renderer.m_Bones)>2048:raise ValueError("骨骼数量超限")
    if len(renderer.m_Bones)!=len(mesh.m_BindPose):
        if not verified_prefix(tree,renderer,mesh,renderer_world,geometry,out):return None
        geometry["verifiedPrefix"]=True
    names=[];transforms=[];refs=[]
    inverse=np.linalg.inv(renderer_world)
    target=rig.head if domain=="head" else rig.body
    for pointer,b in zip(renderer.m_Bones,mesh.m_BindPose):
        i=tree.ids.get(pointer.path_id)
        if i is None:
            names.append(None);transforms.append(right(np.eye(4)));refs.append(None)
            continue
        n=tree.nodes[i]
        name=n["name"]
        rest=tree.world[i]
        # A prop may contain an entire local copy of part of the human rig.
        # Its names do not confer ownership of the character's body bones.
        ancestor=i if local_joint is None else -1
        if local_joint is not None:name=local_joint
        while ancestor>=0 and tree.nodes[ancestor]["name"] not in target.names:
            ancestor=tree.nodes[ancestor]["parent"]
        if ancestor>=0:
            driver=tree.nodes[ancestor]["name"]
            rest=target.transform(driver)@np.linalg.pinv(tree.world[ancestor])@rest if ancestor!=i else target.transform(driver)
            name=driver
        transforms.append(right(inverse@rest@bind_matrix(b)))
        names.append(name)
        ref=dict(file=n["identity"][0],pathId=str(pointer.path_id))
        refs.append(dict(source=ref,anchor=ref,inheritedDepth=0))
    return dict(version=1,domain=domain,joints=names,rendererMatrix=right(renderer_world),
                matrices=transforms,jointSources=refs)


ALL_STATES=["normal","upper","lower","half","second"]


def states(role,slot,name,path):
    if role not in ("clothes","clothesPart"):return ALL_STATES
    upper=role=="clothesPart" or slot in (0,2)
    lower=role=="clothes" and slot in (1,3,5)
    if not (upper or lower):return ALL_STATES
    # State is selected by the parent group. Individual meshes frequently
    # use the same suffix to distinguish material layers instead.
    group="panst" if role=="clothes" and slot==5 else "top|bot|bra|shorts"
    matches=re.findall(r"(?:^|/)(?:n|o)_(?:"+group+r")_([abc])(?=/|$)",path,re.I)
    state=matches[0].lower() if matches else ""
    if state=="c" and slot==3:return ["second"]
    if state=="b":return ["upper" if upper else "lower","half"]
    return ["normal","lower","second"] if upper else ["normal","upper"]


def renderers(tree,part):
    role=part["role"]
    for i,links in enumerate(tree.components):
        name=tree.nodes[i]["name"]
        if role=="body" and name!="o_body_a":continue
        if role=="head" and name.startswith("cf_O_namida"):continue
        for obj in links:
            if not obj or obj.type.name not in ("MeshRenderer","SkinnedMeshRenderer"):continue
            renderer=obj.read()
            if not renderer.m_Materials:continue
            if obj.type.name=="MeshRenderer":
                f=next((o for o in links if o and o.type.name=="MeshFilter"),None)
                if not f:continue
                ptr=f.read().m_Mesh
            else:ptr=renderer.m_Mesh
            target=tree.assets.obj(ptr)
            if target:yield i,obj,renderer,target


def body_accessories(tree):
    """Only declared rendNormal slots on the controller's own GameObject."""
    owners=set()
    renderers=defaultdict(set)
    for i,kind,data in tree.scripts({"ChaAccessoryClothes","ChaAccessoryComponent"}):
        if kind=="ChaAccessoryClothes":
            if data.get("m_Enabled"):owners.add(i)
        else:
            # The active clothes adapter can use a disabled descriptor on
            # the same GameObject. The renderer list is still serialized.
            for ref in data.get("rendNormal") or []:
                if ref and not ref.get("m_FileID") and ref.get("m_PathID"):
                    renderers[i].add(ref["m_PathID"])
    return {rid for i in owners for rid in renderers[i]}


def body_palette(rig,tree,renderer,mesh,*,used=None,renderer_world=None):
    # A clothing controller rebinds the renderer to the character skeleton.
    # Each bind pose is already relative to a body bone and needs no
    # additional accessory anchor or move handle, even for a mirrored hand.
    count=len(mesh.m_BindPose)
    if not 0<count<=len(renderer.m_Bones)<=2048:return None
    partial=count!=len(renderer.m_Bones)
    if partial and (not used or renderer_world is None or max(used)>=count):return None
    joints=[]
    matrices=[]
    for k,(ptr,pose) in enumerate(zip(renderer.m_Bones,mesh.m_BindPose)):
        i=tree.ids.get(ptr.path_id)
        if ptr.file_id or i is None:return None
        name=tree.nodes[i]["name"]
        if partial and k in used and not np.allclose(tree.world[i]@bind_matrix(pose),renderer_world,atol=1e-4):
            return None
        if name not in rig.body.names:
            if used is None or k in used:return None
            # Keep the palette index for an unused helper. It contributes no
            # vertex weight and must not invalidate the other body joints.
            joints.append(None)
            matrices.append(right(np.eye(4)))
            continue
        joints.append(name)
        matrices.append(right(rig.body.transform(name)@bind_matrix(pose)))
    return dict(version=1,domain="body",joints=joints,matrices=matrices,
                rendererMatrix=right(np.eye(4)),bodyBound=True)


def garment_palette(rig,tree,renderer,mesh,world,geometry,out):
    """Resolve direct and secondary garment bones in character space."""
    if "skinWeight" not in geometry:return None
    def field(key):
        start,size=geometry[key]
        return np.frombuffer(out.data,"<f4",count=size//4,offset=start)
    ids=field("skinIndex")
    weights=field("skinWeight")
    active=ids[weights>0]
    if not active.size or active.min()<0 or active.max()>=len(mesh.m_BindPose):return None
    used=set(np.unique(active).astype(int))
    direct=body_palette(rig,tree,renderer,mesh,used=used,renderer_world=world)
    if direct:
        # The player validates all four indices, including zero-weight
        # padding left behind when a mod strips unused bind poses.
        ids[(weights==0)&((ids<0)|(ids>=len(direct["joints"])))]=0
        return direct
    if len(mesh.m_BindPose)!=len(renderer.m_Bones):return None
    # Custom ribbons may be driven by a helper below a real spine joint.
    # In that case keep the helper's offset in the parent bone's space.
    for index in used:
        ptr=renderer.m_Bones[index]
        if ptr.file_id:return None
        i=tree.ids.get(ptr.path_id,-1)
        while i>=0 and tree.nodes[i]["name"] not in rig.body.names:i=tree.nodes[i]["parent"]
        if i<0:return None
    mixed=palette(rig,tree,renderer,mesh,"body",world)
    if mixed:mixed["bodyBound"]=True
    return mixed


def accessory_targets(tree):
    # The accessory component addresses individual renderers, not every
    # material in its prefab. Shared assets may serve several distinct roles.
    targets={}
    found=False
    for _,kind,data in tree.scripts({"ChaAccessoryComponent","ChaCustomHairComponent"}):
        found=True
        if kind=="ChaAccessoryComponent":
            mask=sum(1<<i for i in range(3) if data.get("useColor0"+str(i+1)))
            channels={"rendNormal":mask,"rendAlpha":8,"rendHair":16}
        else:channels={"rendHair":32,"rendAccessory":64}
        for prop,flags in channels.items():
            for ref in data.get(prop) or []:
                if not ref or ref.get("m_FileID") or not ref.get("m_PathID"):continue
                key=ref["m_PathID"]
                targets[key]=targets.get(key,0)|flags
    return targets if found else None


def set_hair_length(tree,rate):
    """Place length controls before sampling either the skin or the strand rest pose."""
    if not isinstance(rate,(int,float)) or not np.isfinite(rate):return 0
    changed=set()
    for _,_,controller in tree.scripts({"ChaCustomHairComponent"}):
        if not controller.get("m_Enabled",True):continue
        extra=controller.get("addLength")
        if not isinstance(extra,(int,float)) or not np.isfinite(extra):continue
        offset=extra*min(1,max(0,rate))
        bases=controller.get("baseLength") or []
        for index,ref in enumerate(controller.get("trfLength") or []):
            if not ref or ref.get("m_FileID"):continue
            joint=tree.ids.get(ref.get("m_PathID"))
            if joint is None or joint in changed:continue
            pos=tree.nodes[joint]["position"]
            base=bases[index] if index<len(bases) else pos[1]
            if not isinstance(base,(float,int)) or not np.isfinite(base+offset):continue
            pos[1]=base+offset
            changed.add(joint)
    if changed:tree.update()
    return len(changed)


def clothing_groups(component,converted):
    """Map renderer references to the generated texture assigned at load."""
    result={}
    for field,group in (("rendNormal01",1),("rendAlpha01",1),("rendNormal02",2),
                        ("rendNormal03",3),("rendAccessory",1)):
        if converted and group==3:continue
        refs=component.get(field) or []
        for ref in refs if isinstance(refs,list) else [refs]:
            if ref and not ref.get("m_FileID") and ref.get("m_PathID"):
                result[ref["m_PathID"]]=group
    return result


def export_part(rig,tree,part,spec,out,materials,face):
    root,attachment,offset=anchor_for(rig,part,spec)
    role=part["role"];slot=part["index"]
    domain="head" if role in ("head","hair") or attachment and attachment["domain"]=="head" else "body"
    if role=="accessory" and "N_move" in tree.names:
        # The two saved rows replace the local move handles. Applying a
        # world offset to the renderer would keep the prefab's rest offset.
        rows=(part.get("native") or part.get("fields",{})).get("addMove",[])
        if isinstance(rows,list) and len(rows)>=3 and isinstance(rows[2],list):
            moves=rows[2]
            for row,key in enumerate(("N_move","N_move2")):
                if key not in tree.names or len(moves)<3*row+3:continue
                pos,rotation,scale=moves[3*row:3*row+3]
                if not all(isinstance(v,list) and len(v)==3 for v in (pos,rotation,scale)):continue
                node=tree.nodes[tree.names[key]]
                node.update(position=[v*.01 for v in pos],rotation=euler(rotation),scale=list(scale))
            tree.update()
            offset=np.eye(4)
    # Apply slot-local ABMX after the two move handles and before collecting
    # bind poses and rest positions for the dynamic chains.
    if role=="accessory" and slot in rig.accessory_edits:
        apply_bones(tree,rig.accessory_edits[slot])
    if role=="hair":set_hair_length(tree,part["fields"].get("length"))
    groups=Strands(tree,part,spec,root@offset,attachment,
                   body=rig.body if role in ("clothes","clothesPart") else None)
    targets=accessory_targets(tree) if role in ("accessory","hair") else None
    body_renderers=body_accessories(tree) if role=="accessory" and targets is not None else set()
    garment_groups=None
    body_slots={}
    options={}
    converted=role=="accessory" and part.get("clothesToAccessory")
    clothes={}
    for _,kind,data in tree.scripts({"ChaCopyBodyMaterial","ChaClothesComponent"}):
        if kind=="ChaCopyBodyMaterial":
            for ref in data.get("rendTarget") or []:
                if ref and not ref["m_FileID"]:body_slots[ref["m_PathID"]]=data.get("customRenderQueue",-1)
        else:
            if converted or role in ("clothes","clothesPart"):
                clothes.update(clothing_groups(data,converted))
            for j,key in enumerate(("objOpt01","objOpt02")):
                refs=data.get(key) or []
                for ref in refs if isinstance(refs,list) else [refs]:
                    if ref and ref.get("m_PathID"):options[ref["m_PathID"]]=j
    descriptor=dict(role=role,asset=spec["MainData"],partIndex=slot,bundle=spec["MainAB"])
    for k in ("slot","categoryNo","guid"):
        if k in part:descriptor[k]=part[k]
    for i,obj,renderer,source in renderers(tree,part):
        name=tree.nodes[i]["name"]
        if name=="cf_O_canine" and not face.character["face"].get("doubleTooth"):continue
        mesh=source.read()
        if not mesh.m_IndexBuffer:continue
        geometry,count=mesh_data(mesh,out)
        transform=tree.world[i]
        world=root@offset@transform
        flags=targets.get(obj.path_id,0) if targets is not None else None
        target=clothes.get(obj.path_id,0) if clothes else None
        ids=[materials.add(tree.assets.obj(p),part,spec,name,face,j,flags if not j else 0,
                           target if not j or target is None else 0)
             for j,p in enumerate(renderer.m_Materials)]
        if not ids:
            # Keep geometry with no authored material addressable by renderer.
            ids=[materials.add(None,part,spec,name,face,0,flags,target)]
        if obj.path_id in body_slots:
            ids[0]=materials.body_copy(body_slots[obj.path_id],ids[0])
        for group in geometry["groups"]:group["materialIndex"]=min(group["materialIndex"],len(ids)-1)
        group_role="clothes" if part.get("clothesToAccessory") else role
        group_slot={105:0,106:1,107:2,108:3,110:5}.get(part.get("categoryNo"),0) if part.get("clothesToAccessory") else slot
        visible=bool(renderer.m_Enabled)
        if role=="accessory" and flags and flags&8:
            saved=(part.get("native") or part.get("fields",{})).get("color") or []
            if len(saved)>3 and isinstance(saved[3],list) and len(saved[3])==4 and saved[3][3]==0:visible=False
        if role in ("clothes","clothesPart"):
            hide=part["fields"].get("hideOpt") or []
            ancestor=i
            while ancestor>=0:
                which=options.get(int(tree.nodes[ancestor]["identity"][1]))
                if which is not None and which<len(hide) and hide[which]:visible=False
                ancestor=tree.nodes[ancestor]["parent"]
            for opt in re.findall(r"(?:^|/)op([12])(?=/|$)",tree.paths[i],re.I):
                if len(hide)>=int(opt) and hide[int(opt)-1]:visible=False
        item=dict(name=mesh.m_Name or name,object=name,enabled=visible,
                  source=identifier(source),rendererSource=identifier(obj),renderer=obj.type.name,
                  previewPart=descriptor,matrix=right(world),geometry=geometry,vertices=count,materials=ids,
                  shadowCastingMode=int(renderer.m_CastShadows),receiveShadows=bool(renderer.m_ReceiveShadows),
                  clothesStates=states(group_role,group_slot,name,tree.paths[i]))
        if role=="head":
            path=tree.paths[i].lower().split("/")
            gag=re.fullmatch("cf_o_gag_eye_0([0-2])",name.lower())
            if gag:item["eyeLayer"]=int(gag[1])+1
            elif "n_hitomi" in path:item["eyeLayer"]=-2
            elif "n_eyebase" in path:item["eyeLayer"]=-1
        if attachment:item["runtimeAttachment"]=attachment
        if obj.type.name=="SkinnedMeshRenderer" and "skinIndex" in geometry and "skinWeight" in geometry:
            # ClothesToAccessory can reuse the original clothes prefab without
            # a ChaAccessoryClothes component. Its body bind poses already
            # include placement. Applying the accessory parent doubles it.
            bound=converted or obj.path_id in body_renderers
            skin=garment_palette(rig,tree,renderer,mesh,transform,geometry,out) if bound else None
            chains=groups
            if skin:
                item["matrix"]=skin["rendererMatrix"]
                item.pop("runtimeAttachment",None)
                if groups.map:
                    if garment_groups is None:
                        garment_groups=Strands(tree,part,spec,np.eye(4),None,body=rig.body)
                    chains=garment_groups
            else:
                joint=attachment["joint"] if role=="accessory" and not bound and domain=="body" else None
                skin=palette(rig,tree,renderer,mesh,domain,transform,local_joint=joint,geometry=geometry,out=out)
            if skin:
                chains.attach(tree,renderer,skin)
                item["liveSkin"]=skin
                item["skinning"]=dict(mode="runtime-gpu-palette",bones=len(skin["joints"]),vertices=count,animated=True)
                if "skinWeight" in geometry:
                    repaired=repair_skin(out,geometry,len(skin["joints"]))
                    if repaired:item["skinning"]["repairedWeights"]=repaired
        if role=="head":expressions(item,mesh,out,face.targets.get(renderer.m_GameObject.path_id,{}))
        yield item
