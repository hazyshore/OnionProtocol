"""Bind face patterns and the two independently moving texture controllers."""
import math


def unit(v):
    return min(1,max(0,float(v)))


def vec(v):
    return [v[k] for k in "xyz"]


def eye_sets(materials,meshes):
    """Preserve the card row ID separately from the local blendshape index."""
    layers={m.get("eyeLayer") for m in meshes if m.get("enabled")}
    result=[]
    for (category,key),entry in sorted(materials.a.rows.items()):
        if category!=2 or not 0<=key<65536:continue
        try:
            pattern=int(entry["EyesPtn"])
            group=int(entry["EyeObjNo"])
            if not 0<=pattern<256 or not 0<=group<=3:continue
            row=dict(index=key,label=entry.get("Name","")[:80],pattern=pattern,
                     hideBase=int(entry["EyeBase"])!=1,hidePupil=int(entry["EyeHitomi"])==0,
                     layer=group)
            if group and group not in layers:continue
            prop="MainTex" if group else "EpsTex"
            if group or entry.get(prop) not in (None,"","0"):
                tex=materials.by_spec(entry,prop)
                if not tex:continue
                image=materials.image(tex,eye_effect=True)
                if image is None:continue
                row["image"]=materials.encode(image,tex.peek_name(),tex)
                if group:
                    tiles=[int(x) for x in entry["TileAnim"].split("/")]
                    if len(tiles)!=3 or not all(1<=x<=128 for x in tiles):continue
                    row["tiles"]=tiles
                    motion=[float(entry.get(k,"0")) for k in ("SizeSpeed","SizeWidth","AngleSpeed","Yurayura")]
                    if not all(math.isfinite(x) and abs(x)<=100 for x in motion):continue
                    row["motion"]=motion
            result.append(row)
            if len(result)>=256:break
        except (LookupError,ValueError,TypeError,AttributeError,OSError):
            materials.a.warnings.append(f"跳过不完整眼部表情 {key}")
    return result


class Face:
    def __init__(self,rig,tree,ch):
        self.targets={}
        self.controllers={}
        self.character=ch
        self.control=dict(min=0,max=.92,openMax=.92,fixedRate=-.1)
        self.blink=dict(frequency=30,baseSpeed=.15,enabled=True)
        self.gaze=None
        self.brow=None
        for _,_,g in rig.head.scripts({"EyeLookCalc"}):
            node=lambda ref:rig.head.ids.get(ref["m_PathID"],-1)
            indices=[node(e["eyeTransform"]) for e in g["eyeObjs"]]
            if len(indices)!=2 or min(indices)<0:continue
            pattern=(ch.get("status") or {}).get("eyesLookPtn",0)
            if not isinstance(pattern,int) or not 0<=pattern<len(g["eyeTypeStates"]):pattern=0
            self.gaze=dict(states=g["eyeTypeStates"],root=node(g["rootNode"]),center=node(g["trfCenter"]),
                           eyes=indices,look=vec(g["headLookVector"]),up=vec(g["headUpVector"]),
                           correct=bool(g["correct"]),separation=g["centerEyeLength"],awayRate=g["sorasiRate"],
                           profile=ch["game"].lower()+"-eyelook-core",headNodes=rig.head.nodes,
                           referenceNodes=rig.reference,pattern=pattern)
            break
        if tree is None:return
        for _,name,v in tree.scripts({"FaceBlendShape","EyeLookMaterialControll"}):
            if name=="EyeLookMaterialControll":
                side=int(v["eyeLR"])
                self.controllers[side]=v
                continue
            for ctrl,key in (("EyesCtrl","editorEyePatterns"),("MouthCtrl","studioMouthPatterns")):
                for obj in v[ctrl]["FBSTarget"]:
                    target=obj["ObjTarget"]["m_PathID"]
                    self.targets.setdefault(target,{})[key]=obj["PtnSet"]
            brow=v.get("EyebrowCtrl") or {}
            status=ch.get("status",{})
            pattern=status.get("eyebrowPtn",0)
            for obj in brow.get("FBSTarget",[]):
                pairs=obj.get("PtnSet") or []
                if not pairs:continue
                target=obj["ObjTarget"]["m_PathID"]
                selected=pattern if isinstance(pattern,int) and 0<=pattern<len(pairs) else 0
                self.targets.setdefault(target,{})["browPatterns"]=[pairs[selected]]
                self.brow=dict(min=unit(brow.get("OpenMin",0)),
                               max=unit(status.get("eyebrowOpenMax",brow.get("OpenMax",1))),
                               fixedRate=brow.get("FixedRate",-1),sync=bool(brow.get("SyncBlink",True)))
            b=v["BlinkCtrl"]
            self.blink.update(frequency=b["BlinkFrequency"],baseSpeed=b["BaseSpeed"])
            eye=v["EyesCtrl"]
            self.control.update(min=eye["OpenMin"],fixedRate=eye["FixedRate"],
                                eyeLook=[v["EyeLook"+k+"Correct"] for k in ("Up","Down","Side")])

    def eye(self,side):
        face=self.character["face"]
        data=self.controllers.get(side,{})
        x=(.2-.8*unit(face.get("pupilX",.5)))*(-1 if side else 1)
        y=unit(face.get("pupilY",.5))-.5
        scale=[1.8-2*unit(face.get("pupil"+k,.5)) for k in ("Width","Height")]
        highlight_rate=float if self.character.get("sliderUnlocker") else unit
        highlights=[.1-.2*highlight_rate(face.get(k,.5)) for k in ("hlUpY","hlDownY")]
        motion=dict(side=side,offset=[x,y],scale=scale,highlight=highlights,
                    textures={a["texName"]:bool(a["isYure"]) for a in data.get("texStates",[])})
        for key,default in (("InsideWait",-100),("OutsideWait",100),("DownWait",100),("UpWait",-100),
                            ("InsideLimit",-100),("OutsideLimit",100),("UpLimit",-80),("DownLimit",80),("power",.001)):
            motion[key]=data.get(key,default)
        if self.gaze and self.gaze["states"]:
            state=self.gaze["states"][self.gaze["pattern"]]
            low,high=state["minBendingAngle"],state["maxBendingAngle"]
            if high>low:x+=(1 if side else -1)*(high+low)/(high-low)
        length=max(1,math.hypot(x,y))
        def shift(t,k,lo,hi,a,b):
            f=(1+t/length)*.5
            v=(motion[lo]*(1-f)+motion[hi]*f)*motion["power"]*(1+4*unit(scale[k]))
            return min(motion[b],max(motion[a],v))-scale[k]*.5
        offset=[shift(x,0,"InsideWait","OutsideWait","InsideLimit","OutsideLimit"),
                shift(y,1,"DownWait","UpWait","UpLimit","DownLimit")]
        return motion,[1+v for v in scale],offset
