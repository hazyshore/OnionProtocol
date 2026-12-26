"""Read declarative output state only. Do not interpret shader programs."""
import math
import re

QUEUES={"background":1000,"geometry":2000,"alphatest":2450,"transparent":3000,"overlay":4000}


def queue_number(value):
    match=re.fullmatch(r"([a-z]+)([+-]\d{1,4})?",str(value).replace(" ","").lower())
    if not match or match[1] not in QUEUES:return None
    number=QUEUES[match[1]]+int(match[2] or 0)
    return number if 1000<=number<=5000 else None


def tags(record):
    return {key.lower():value for key,value in getattr(getattr(record,"m_Tags",None),"tags",())}


def setting(field,maximum):
    if field is None:return None
    prop=getattr(field,"name","")
    if prop and prop!="<noninit>":
        return prop if re.fullmatch(r"_[A-Za-z0-9_]{1,80}",prop) else None
    n=getattr(field,"val",None)
    if isinstance(n,(int,float)) and math.isfinite(n) and 0<=n<=maximum and int(n)==n:return int(n)
    return None


def inspect_shader(parsed):
    """One unambiguous forward colour pass from the first subshader."""
    if not parsed or not parsed.m_SubShaders:return None
    sub=parsed.m_SubShaders[0]
    options=[]
    outline=False
    for item in sub.m_Passes:
        state=getattr(item,"m_State",None)
        if state is None:continue
        tag={**tags(sub),**tags(item),**tags(state)}
        name=(state.m_Name or "").upper()
        mode=tag.get("lightmode","").upper()
        if "OUTLINE" in name:
            outline=True
            continue
        if mode not in ("FORWARDBASE","") or any(v in name for v in ("SHADOW","META","DEPTH","ADD")):continue
        if not mode and name not in ("FORWARD","FORWARDBASE","BASE","UNLIT",""):continue
        options.append((mode=="FORWARDBASE",state,tag))
    candidates=[v for v in options if v[0]] or options
    if len(candidates)!=1:return None
    _,st,tag=candidates[0]
    result=dict(outline=outline,mode=tag.get("lightmode","")[:64])
    q=queue_number(tag.get("queue"))
    if q is not None:result["queue"]=q
    for key,attr,limit in (("cull","culling",2),("test","zTest",8),("write","zWrite",1)):
        value=setting(getattr(st,attr,None),limit)
        if value is not None:result[key]=value
    blend=getattr(st,"rtBlend0",None)
    if blend and setting(blend.blendOp,4)==0 and not getattr(st,"rtSeparateBlend",False):
        for key,attr in (("src","srcBlend"),("dst","destBlend")):
            value=setting(getattr(blend,attr,None),10)
            if value is not None:result[key]=value
    return result
