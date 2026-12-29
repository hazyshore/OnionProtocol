"""Resolve serialized material slots and generate neutral albedos from card colours."""
import base64
import mmap
import os
import struct
import threading
from functools import partial
from io import BytesIO
import re
import numpy as np
from PIL import Image,ImageChops
from .assets import ByteCache,check_cancel,find,texture_name
from .rig import identifier
from .passes import inspect_shader

WHITE=[1,1,1,1]


def uv(v):
    return [v.x,v.y]


def rgba(v):
    return [v.r,v.g,v.b,v.a]


def color(v):
    return tuple(max(0,min(255,round(255*float(x)))) for x in v[:3])


def solid(tint,size):
    return Image.new("RGB",size,color(tint))


def pattern_mask(texture,size,tiling,kks=False):
    """Repeat in UV space with the bottom-left origin of the game's atlas."""
    def axis(length,texels,value,flip=False):
        rate=20-19*min(1,max(0,float(value)))
        coord=(np.arange(length,dtype=np.float32)+.5)/length
        if flip:coord=1-coord
        sample=(coord*rate%1)*texels-.5
        if flip:sample=texels-1-sample
        left=np.floor(sample).astype(np.int32)
        return left%texels,(left+1)%texels,(sample-left).astype(np.float32)
    w,h=size
    u0,u1,du=axis(w,texture.width,tiling[0])
    v0,v1,dv=axis(h,texture.height,tiling[1],True)
    raw=np.asarray(texture,dtype=np.float32)
    channel=raw[:,:,:3].mean(axis=2) if kks else raw[:,:,0]
    # Keep the temporary samples bounded even for 2048px garments.
    result=np.empty((h,w),dtype=np.uint8)
    for i in range(0,h,64):
        j=slice(i,i+64)
        a=channel[v0[j]]*(1-dv[j,None])+channel[v1[j]]*dv[j,None]
        result[j]=np.rint(a[:,u0]*(1-du)+a[:,u1]*du).clip(0,255).astype(np.uint8)
    return Image.fromarray(result)


def skin_underlay(encoded):
    """Only decode the current outfit's optional KSOX PNG, never a file path."""
    if not isinstance(encoded,str) or len(encoded)>((32<<20)+2)//3*4:return None
    try:
        with Image.open(BytesIO(base64.b64decode(encoded,validate=True)),formats=["PNG"]) as image:
            if max(image.size)>8192 or image.width*image.height>32<<20:return None
            result=image.convert("RGBA")
            # Pillow's PNG sRGB value is a rendering intent (often zero),
            # not the boolean colour-space flag used by the Unity reader.
            result.info["srgb"]=True
            return result
    except (ValueError,OSError,Image.DecompressionBombError):
        return None


def underpaint(base,layer):
    # KSOX blends onto the source atlas before the game's tint masks and
    # makeup pass. Keep the underlying mesh's coverage, including cutouts.
    if layer.size!=base.size:layer=layer.resize(base.size,Image.Resampling.BILINEAR)
    result=base.copy()
    for y in range(0,base.height,128):
        check_cancel()
        box=(0,y,base.width,min(y+128,base.height))
        ink=layer.crop(box)
        low,high=ink.getchannel("A").getextrema()
        if not high:continue
        src=base.crop(box)
        if low==255 and base.info.get("srgb",True):
            ink.putalpha(src.getchannel("A"))
            result.paste(ink,box)
            continue
        rgb=pixels(src)[:,:,:3]
        paint=pixels(ink)
        rgb+=(paint[:,:,:3]-rgb)*paint[:,:,3:]
        encoded=srgb(rgb) if base.info.get("srgb",True) else np.rint(rgb*255).clip(0,255).astype(np.uint8)
        patch=Image.fromarray(encoded)
        patch.putalpha(src.getchannel("A"))
        result.paste(patch,box)
    return result


def dye(source,mask,colors,patterns=None,under=None):
    if source is None:return None
    if isinstance(source,PendingImage):source=source.result()
    if isinstance(mask,PendingImage):mask=mask.result()
    if under is not None:source=underpaint(source,under)
    base=source.convert("RGB")
    if mask is None:
        if colors:base=ImageChops.multiply(base,solid(colors[0],source.size))
    else:
        if mask.size!=source.size:mask=mask.resize(source.size,Image.Resampling.BILINEAR)
        paint=Image.new("RGB",base.size,"white")
        for index,(tint,channel) in enumerate(zip(colors,mask.split()[:3])):
            if not tint:continue
            pigment=color(tint)
            if patterns and index in patterns:
                alt,pattern=patterns[index]
                pigment=Image.composite(Image.new("RGB",base.size,pigment),solid(alt,base.size),pattern)
            paint.paste(pigment,(0,0,*base.size),channel)
        base=ImageChops.multiply(base,paint)
    base.putalpha(source.getchannel("A"))
    return base


def dye_job(source,mask,colors,patterns=None):
    # Reject invalid card colours while the reader can still skip just
    # that optional part. Only the pixel work belongs in the encoder.
    for i,tint in enumerate(colors[:3]):
        if not tint:continue
        if len(color(tint))!=3:raise ValueError("染色数据不完整")
        if patterns and i in patterns:color(patterns[i][0])
    return partial(dye,source,mask,colors,patterns)


def linear(rgb):
    c=np.asarray(rgb[:3],dtype=np.float32)
    return np.where(c<=.04045,c/12.92,((c+.055)/1.055)**2.4)


def srgb(c):
    c=np.clip(c,0,1)
    return np.rint(np.where(c<=.0031308,12.92*c,1.055*c**(1/2.4)-.055)*255).astype(np.uint8)


def gradient(image,u,v):
    # Bilinear sampling at texel centers, with clamped border texels.
    x=np.clip(u*image.width-.5,0,image.width-1)
    y=np.clip(v*image.height-.5,0,image.height-1)
    ix=x.astype(np.int32);iy=y.astype(np.int32)
    x=(x-ix).astype(np.float32);y=(y-iy).astype(np.float32)
    channel=np.asarray(image.getchannel("R"),np.float32)/255
    if image.info.get("srgb",True):
        channel=np.where(channel<=.04045,channel/12.92,((channel+.055)/1.055)**2.4)
    row=channel[:,ix]*(1-x)+channel[:,np.minimum(ix+1,image.width-1)]*x
    return (row[iy]*(1-y[:,None])+row[np.minimum(iy+1,image.height-1)]*y[:,None])[:,:,None]


def pixels(image):
    v=np.asarray(image,dtype=np.float32)/255
    if image.info.get("srgb",True):
        c=v[:,:,:3]
        v[:,:,:3]=np.where(c<=.04045,c/12.92,((c+.055)/1.055)**2.4)
    return v


def face_atlas(base,mask,main,sub,overlays,under=None):
    # Work in linear RGB; the face mask is multiplicative and uses its blue
    # channel as a minimum, unlike the ordered garment colour channels.
    size=(1024,1024)
    def resize(image):
        return image if image.size==size else image.resize(size,Image.Resampling.BILINEAR)
    if under is not None:base=underpaint(base,under)
    rgb=pixels(resize(base))[:,:,:3]
    if mask:
        m=pixels(resize(mask))
        first=1+(linear(main)-1)*m[:,:,:1]
        second=1+(linear(sub)-1)*m[:,:,1:2]
        rgb*=np.maximum(first*second,m[:,:,2:3])
    for image,tint,uv in overlays:
        if not image or not tint or len(tint)!=4 or not tint[3]:continue
        x,y,w,h=uv
        # Use the shader's UV tile without repeating the cheek or lip atlas.
        region=(round((1-x-.5/(1-w))*size[0]),round((y-.5/(1-h))*size[1]))
        layer=image.resize((max(1,round(size[0]/(1-w))),max(1,round(size[1]/(1-h)))),Image.Resampling.BILINEAR)
        ix,iy=region
        left,top=max(ix,0),max(iy,0)
        right,bottom=min(ix+layer.width,size[0]),min(iy+layer.height,size[1])
        if right<=left or bottom<=top:continue
        sample=pixels(layer)[top-iy:bottom-iy,left-ix:right-ix]
        dst=rgb[top:bottom,left:right]
        dst+=(sample[:,:,:3]*linear(tint)-dst)*(sample[:,:,3:]*tint[3])
    return Image.fromarray(srgb(rgb)).convert("RGBA")


def eye_map(image,base,sub,pupil=None,mask=None):
    if max(image.size)>1024:
        image=image.copy()
        image.thumbnail((1024,1024))
    level=np.asarray(image.getchannel("R"),np.float32)[:,:,None]/255
    if pupil is None:
        rgb=linear(sub)+level*(linear(base)-linear(sub))
    else:
        tint=linear(base)
        if mask is not None:
            stretch=4*(1-min(1,max(0,pupil.get("gradScale",.5))))
            offset=min(1,max(0,pupil.get("gradOffsetY",.5)))-.5
            x=(np.arange(image.width,dtype=np.float32)+.5)/image.width
            y=(np.arange(image.height,dtype=np.float32)+.5)/image.height
            weight=gradient(mask,(x-.5)*stretch+.5,(y-.5-offset)*stretch+.5)
            tint=linear(sub)+(tint-linear(sub))*weight
        # Blend a multiply layer with burn/dodge according to the saved contrast.
        lo=1-(1-tint)/np.maximum(2*level,1e-7)
        hi=tint/np.maximum(2-2*level,1e-7)
        light=np.clip(np.where(level>.5,hi,lo),0,1)
        rgb=level*tint+(light-level*tint)*pupil.get("gradBlend",0)
    result=Image.fromarray(srgb(rgb))
    result.putalpha(image.getchannel("A") if pupil else 255)
    return result


def profile(name):
    leaf=name.split("/")[-1]
    if leaf.startswith("toon_"):
        return "legacy-"+leaf.split("_")[1]
    return ("kks-" if name.startswith("Koikano/") else "")+leaf.replace("_","-")


def decode_large(pixels,fmt,mode,codec,raw,w,h,mips):
    """Read a complete authored mip if available, else reduce in block rows."""
    block=4 if codec=="bcn" else 1
    unit={1:1,3:3,4:4,5:4,7:2,10:8,12:16,14:4,25:16,26:8,27:16,63:1}[fmt]
    def row(n):return ((n+block-1)//block)*unit
    def size(x,y):return row(x)*((y+block-1)//block)
    offset=0
    while mips>1 and max(w,h)>2048:
        next_w,next_h=max(1,w//2),max(1,h//2)
        skip=size(w,h)
        if offset+skip+size(next_w,next_h)>len(pixels):break
        offset+=skip
        w,h=next_w,next_h
        mips-=1
    if offset+size(w,h)>len(pixels):raise ValueError("贴图内容不完整")
    # Never materialize a 64-megapixel RGBA buffer. 128 rows are aligned
    # to compressed blocks and to the reduction factor.
    factor=4 if max(w,h)>4096 else 2 if max(w,h)>2048 else 1
    result=Image.new("RGBA",((w+factor-1)//factor,(h+factor-1)//factor))
    for y in range(0,h,128):
        height=min(128,h-y)
        n=size(w,height)
        strip=Image.frombytes(mode,(w,height),pixels[offset:offset+n],codec,raw).convert("RGBA")
        if factor>1:
            # Preserve independent mask channels even if alpha is zero.
            strip=Image.merge("RGBA",[channel.reduce(factor) for channel in strip.split()])
        result.paste(strip,(0,y//factor))
        offset+=n
    return result.transpose(Image.Transpose.FLIP_TOP_BOTTOM)


def decode(texture):
    # Only use the texture codec. Importing UnityPy.export in a frozen
    # executable also initializes an unrelated native audio backend.
    fmt=texture.m_TextureFormat
    if fmt==17 and texture.m_Width*texture.m_Height>33554432:raise ValueError("浮点贴图尺寸异常")
    pixels=texture.get_image_data()
    layout={1:("RGBA","raw","A"),3:("RGB","raw","RGB"),4:("RGBA","raw","RGBA"),
            5:("RGBA","raw","ARGB"),7:("RGB","raw","BGR;16"),10:("RGBA","bcn",1),
            12:("RGBA","bcn",3),14:("RGBA","raw","BGRA"),25:("RGBA","bcn",7),
            26:("L","bcn",4),27:("RGB","bcn",5),63:("L","raw","L")}
    if fmt==17:
        w,h=texture.m_Width,texture.m_Height
        data=np.frombuffer(pixels,"<f2",count=w*h*4).reshape(h,w,4)
        return Image.fromarray(np.rint(np.clip(data[::-1].astype(np.float32),0,1)*255).astype(np.uint8))
    if fmt not in layout:raise ValueError("不支持的纹理格式 "+str(fmt))
    mode,codec,raw=layout[fmt]
    if texture.m_Width*texture.m_Height>33554432:
        return decode_large(pixels,fmt,mode,codec,raw,texture.m_Width,texture.m_Height,getattr(texture,"m_MipCount",1))
    return rgba_image(mode,(texture.m_Width,texture.m_Height),pixels,codec,raw)


def rgba_image(mode,size,pixels,codec,raw):
    image=Image.frombytes(mode,size,pixels,codec,raw).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    return image if image.mode=="RGBA" else image.convert("RGBA")


class PendingImage:
    """Only immutable DXT blocks go to the pool, never UnityPy streams."""
    def __init__(self,pool,t):
        self.width,self.height=t.m_Width,t.m_Height
        self.size=(self.width,self.height)
        self.info={}
        fmt=1 if t.m_TextureFormat==10 else 3
        raw=t.get_image_data()
        if len(raw)<((self.width+3)//4)*((self.height+3)//4)*(8 if fmt==1 else 16):
            raise ValueError("贴图数据不完整")
        self.future=pool.submit(rgba_image,"RGBA",self.size,raw,"bcn",fmt)

    def result(self):
        image=self.future.result()
        image.info.update(self.info)
        return image


# The game instantiates materials at the referenced renderer and slot.
# A custom head may reuse one placeholder for unrelated controllers, or put
# identically named layers on its face mesh that must keep their own atlas.
def foreground(ch,key):
    mode=ch["face"].get(key,0)
    return mode==2 or mode==0 and bool((ch.get("graphics") or {}).get(key))


def head_channel(renderer,index):
    if renderer=="cf_O_eyeline" and index==1:return "shadow"
    if index:return None
    return {"cf_O_face":"face","cf_O_eyeline":"upper","cf_O_eyeline_low":"lower",
            "cf_O_noseline":"nose","cf_O_mayuge":"brow","cf_Ohitomi_L":"white",
            "cf_Ohitomi_R":"white","cf_Ohitomi_L02":"left","cf_Ohitomi_R02":"right"}.get(renderer)


class TextureFeed:
    """Optional first-request PNG hints. Never replace bytes in the packet."""
    capacity=32<<20
    def __init__(self,view):
        self.view=view
        self.lock=threading.Lock()
        self.end=4

    @classmethod
    def open(cls):
        token=os.environ.pop("ONION_TEXTURE_STREAM","")
        if os.name!="nt" or not re.fullmatch("[A-Z2-7]{26,64}",token):return None
        try:return cls(mmap.mmap(-1,cls.capacity,tagname="Local\\OnionTextures-"+token))
        except (OSError,ValueError):return None

    def publish(self,data,kind):
        with self.lock:
            end=self.end+8+len(data)
            if end>self.capacity:return
            struct.pack_into("<II",self.view,self.end,len(data),int(kind))
            self.view[self.end+8:end]=data
            # Publish the aligned DWORD last. The Windows player never
            # reads a record until the complete payload is visible.
            struct.pack_into("<I",self.view,0,end)
            self.end=end


def encode_png(img,feed=None,mip=True):
    if isinstance(img,PendingImage):img=img.result()
    output=BytesIO()
    img.save(output,format="PNG",compress_level=1)
    png=output.getvalue()
    if feed is not None and img.width*img.height>=65536:feed.publish(png,mip)
    return base64.b64encode(png).decode("ascii")


def bake_png(build,feed=None):
    check_cancel()
    img=build()
    return img.width,img.height,encode_png(img,feed)


# The worker serves requests serially. Keep only source pixels and PNG
# payloads, never an asset environment, a dyed atlas or a character binding.
_decoded=ByteCache(80<<20)
_png=ByteCache(24<<20)


def source_image(obj,key,pool=None):
    t=obj.read()
    if not (0<t.m_Width<=8192 and 0<t.m_Height<=8192 and t.m_Width*t.m_Height<=67108864):
        raise ValueError("贴图尺寸异常")
    if t.m_StreamData and t.m_StreamData.path and not obj.assets_file.environment.get_cab(t.m_StreamData.path.split("/")[-1]):
        raise ValueError("外部贴图资源未载入")
    if pool and t.m_TextureFormat in (10,12) and max(t.m_Width,t.m_Height)<=2048 and t.m_Width*t.m_Height>=65536:
        image=PendingImage(pool,t)
    else:
        image=decode(t)
    if max(image.size)>2048:image.thumbnail((2048,2048),Image.Resampling.BILINEAR)
    image.info["srgb"]=bool(t.m_ColorSpace)
    # Texture bytes alone cannot distinguish a repeating atlas
    # from a clamped mask. Keep the serialized sampler per asset.
    settings=getattr(t,"m_TextureSettings",None)
    if settings:
        wrap=getattr(settings,"m_WrapMode",0)
        image.info["sampler"]=dict(
            u=getattr(settings,"m_WrapU",wrap),
            v=getattr(settings,"m_WrapV",wrap),
            filter=getattr(settings,"m_FilterMode",1),
            aniso=getattr(settings,"m_Aniso",1),
            mipmaps=getattr(t,"m_MipCount",1)>1)
    # Save the costly downsampled sources. Caching every ordinary map
    # would evict them before the next outfit reaches the same renderer.
    if key and max(t.m_Width,t.m_Height)>2048:
        _decoded.put(key,image,image.width*image.height*4)
    return image


class Materials:
    def __init__(self,assets,ch,encoder=None,feed=None):
        self.a=assets
        self.feed=feed
        self.ch=ch
        self.face=ch["face"]
        self.body=ch["body"]
        self.records=[]
        self.textures=[]
        self.encoder=encoder
        self.pending=[]
        self.ids={}
        self.shaders={}
        self.images={}
        self.encoded={}
        self.garment_atlases={}
        self.patterns={}
        self.archive=None
        self.masks={}
        self.refs={}
        for entry in ch.get("faceReferences",[]):
            if entry.get("path") and entry.get("reference"):
                self.refs[entry["categoryNo"],entry["slot"]]=(entry["reference"],entry["path"])
        self.texels=0
        self.effect_texels=0
        self.over_budget=set()
        self.reduced=0

    def source_key(self,obj):
        source=getattr(self.a,"sources",{}).get(id(obj.assets_file))
        return (source,obj.path_id) if source else None

    def image(self,obj,*,eye_effect=False,defer=False):
        if not obj:return None
        key=(id(obj.assets_file),obj.path_id)
        # Some presets point their default texture at a gag atlas before
        # the expression table is read. Only retry budget rejections.
        if key not in self.images or eye_effect and key in self.over_budget:
            self.over_budget.discard(key)
            try:
                check_cancel()
                cache_key=self.source_key(obj)
                image=_decoded.get(cache_key) if cache_key else None
                if image is None:
                    image=source_image(obj,cache_key,self.encoder if eye_effect or (defer and self.texels<=116<<20) else None)
                count=image.width*image.height
                if eye_effect:
                    # Shared by the entire expression menu, never per entry.
                    if self.effect_texels+count>8<<20:raise ValueError("眼部特效贴图预算已用完")
                    self.effect_texels+=count
                else:
                    # Reserve space for later slots. An oversized candidate
                    # must not consume the budget of every following texture.
                    available=(140<<20)-self.texels
                    if available < 24<<20:
                        limit=1024 if available>12<<20 else 512 if available>4<<20 else 256
                        if max(image.size)>limit:
                            image=image.copy()
                            image.thumbnail((limit,limit),Image.Resampling.LANCZOS)
                            self.reduced+=1
                            count=image.width*image.height
                    if count>available:
                        self.over_budget.add(key)
                        raise ValueError("纹理预算已用完")
                    self.texels+=count
                self.images[key]=image
            except Exception as ex:
                self.a.warnings.append(f"贴图 {obj.path_id} · {str(ex)[:128]}")
                self.images[key]=None
        value=self.images[key]
        if not (defer or eye_effect) and isinstance(value,PendingImage):return value.result()
        return value

    def encode(self,img,name,source=None):
        if img is None:return None
        key=(id(source.assets_file),source.path_id) if source else None
        if key and key in self.encoded:return self.encoded[key]
        index="img"+str(len(self.textures))
        # Atlas inputs have already been resolved and decoded on this thread.
        # Bake and encode them as one job while the next prefab is read.
        if isinstance(img,partial):
            if self.encoder:
                row=dict(id=index,name=name,width=None,height=None,source=None)
                self.pending.append((row,self.encoder.submit(bake_png,img,self.feed),None))
                self.textures.append(row)
                return index
            img=img()
        row=dict(id=index,name=name,width=img.width,height=img.height,
                 source=identifier(source) if source else None)
        # Reserve IDs on the reader thread. Only completed images cross
        # threads, never UnityPy's shared, seekable bundle readers.
        origin=self.source_key(source) if key and self.images.get(key) is img else None
        png_key=(origin,img.size) if origin else None
        cached=_png.get(png_key) if png_key else None
        if cached is not None:
            row["image"]=cached
        elif self.encoder and img.width*img.height>=65536:
            mip=img.info.get("sampler",{}).get("mipmaps",True) if source else True
            self.pending.append((row,self.encoder.submit(encode_png,img,self.feed,mip),png_key))
        else:
            row["image"]=encode_png(img)
        self.textures.append(row)
        if source and "srgb" in img.info:
            self.textures[-1]["linearSource"]=not img.info["srgb"]
        if source and "sampler" in img.info:
            self.textures[-1]["sampler"]=img.info["sampler"]
        if key:self.encoded[key]=index
        return index

    def finish_textures(self):
        for row,task,key in self.pending:
            check_cancel()
            if row["width"] is None:
                row["width"],row["height"],row["image"]=task.result()
            else:
                row["image"]=task.result()
            if key:_png.put(key,row["image"],len(row["image"]))
        self.pending.clear()
        return self.textures

    def resolve(self,bundle,name,archive=None):
        if not bundle or not name or bundle=="0" or name in ("0","none","-"):return None
        try:
            env=self.a.bundle(bundle,archive)
            return find(env,name,"Texture2D")
        except (LookupError,ValueError,OSError):return None

    def by_spec(self,spec,property,archive=None,ab=None):
        bundle=spec.get(ab or property+"AB")
        if not bundle or bundle=="0":bundle=spec.get("MainAB")
        return self.resolve(bundle,spec.get(property),archive)

    def by_id(self,category,index,key):
        row,archive=self.refs.get((category,index),(self.a.rows.get((category,index),{}),None))
        return self.by_spec(row,key,archive,"ColorMaskAB" if key=="ColorMaskTex" else None)

    def flag_masks(self,spec,archive):
        for target,key in (("body","OverBodyMask"),("bra","OverBraMask")):
            if target in self.masks:continue
            obj=self.by_spec(spec,key,archive)
            if obj:self.masks[target]=obj

    def shader(self,material):
        obj=self.a.obj(material.m_Shader)
        if not obj:return "",None
        key=(id(obj.assets_file),obj.path_id)
        if key not in self.shaders:
            name=""
            state=None
            try:
                parsed=obj.read().m_ParsedForm
                name=parsed.m_Name
                state=inspect_shader(parsed)
            except (AttributeError,ValueError,TypeError,IndexError,KeyError,OverflowError):
                if not name:name=obj.peek_name() or ""
            self.shaders[key]=name,state
        return self.shaders[key]

    def body_copy(self,queue,fallback):
        body=next((s for s in self.records if s["name"] in ("cf_m_body","cm_m_body")),None)
        if not body:return fallback
        key=("skin-copy",body["id"],fallback,queue)
        if key not in self.ids:
            mid="mat"+str(len(self.records))
            self.ids[key]=mid
            self.records.append(dict(body,id=mid,name="DoNotEdit_"+body["name"],
                                     queue=queue if queue>=0 else body["queue"]))
        return self.ids[key]

    def fabric_pattern(self,part,channel,code):
        if channel==0 and part.get("categoryNo") in (202,212):channel=3
        ref=part.get("patternReferences",{}).get(str(channel))
        if not ref:return self.image(self.by_id(430,code,"MainTex"))
        if ref.get("missingZipmod"):return None
        if not ref.get("guid"):return self.image(self.by_id(430,ref["slot"],"MainTex"))
        row=ref["reference"]
        obj=self.by_spec(row,"MainTex",ref["path"])
        if obj:return self.image(obj)
        tex=self.a.loose(ref["path"],row.get("MainTexAB"),row.get("MainTex"))
        if tex is None:self.a.warnings.append(f'衣装图案缺少贴图 · {ref["guid"]} · {ref["slot"]}')
        return tex

    def clothing_atlas(self,part,spec,group,colors):
        suffix="" if group==1 else f"{group:02d}"
        key=(part["role"],part["index"],group)
        if key not in self.garment_atlases:
            path=part.get("path")
            main=self.by_spec(spec,"MainTex"+suffix,path)
            mask=self.by_spec(spec,"ColorMask"+suffix+"Tex",path,"ColorMask"+suffix+"AB")
            # Missing secondary maps must not fall back to the first atlas.
            image=None
            if main and mask:
                base=self.image(main,defer=True)
                tint=self.image(mask,defer=True)
                if base is not None and tint is not None:
                    patterns={}
                    layers=(part.get("cardMaterialSnapshot") or {}).get("clothesColors") or []
                    for i,layer in enumerate(layers[:3]):
                        code=layer.get("pattern")
                        alt=layer.get("patternColor")
                        scale=layer.get("tiling")
                        if type(code) is not int or code<=0 or not isinstance(alt,list) or len(alt)!=4:continue
                        if not isinstance(scale,list) or len(scale)!=2 or not all(isinstance(x,(int,float)) and np.isfinite(x) for x in scale):continue
                        tex=self.fabric_pattern(part,i,code)
                        if tex is None:continue
                        patterns[i]=(alt,pattern_mask(tex,base.size,scale,self.ch["game"]=="KKS"))
                    image=dye_job(base,tint,colors,patterns)
                    if patterns:self.patterns[key]=sorted(patterns)
            self.garment_atlases[key]=self.encode(image,"clothes-runtime")
        return self.garment_atlases[key]

    def add(self,obj,part,spec,renderer,face,index=0,flags=None,garment=None):
        role=part["role"]
        slot=part["index"]
        channel=head_channel(renderer,index) if role=="head" else None
        # Some custom heads leave all three expression slots empty. Bind
        # the corresponding global material before applying the card edits.
        gag=re.fullmatch(r"cf_O_gag_eye_0([0-2])",renderer,re.I) if role=="head" and not index else None
        if gag and obj is None:
            channel="gag"+gag[1]
            try:obj=find(self.a.bundle("chara/mm_base.unity3d"),"cf_m_gageye_0"+gag[1],"Material")
            except (ValueError,OSError,LookupError):pass
        side=int(channel=="right")
        iris=channel in ("left","right")
        cache=(role,slot,id(obj.assets_file) if obj else None,obj.path_id if obj else 0,channel,flags if role in ("accessory","hair") else None,garment)
        if cache in self.ids:return self.ids[cache]
        mid="mat"+str(len(self.records))
        self.ids[cache]=mid
        colors={};floats={};links={};maps={}
        if obj:
            mat=obj.read()
            name=mat.m_Name
            shader,pass_state=self.shader(mat)
            props=mat.m_SavedProperties
            colors={k:rgba(v) for k,v in props.m_Colors}
            floats=dict(props.m_Floats)
            for k,t in props.m_TexEnvs:
                maps[k]=dict(property=k,scale=uv(t.m_Scale),offset=uv(t.m_Offset))
                if t.m_Texture.path_id:links[k]=self.a.obj(t.m_Texture)
            queue=mat.m_CustomRenderQueue
            keywords=mat.m_ShaderKeywords or ""
        else:
            name=renderer
            shader=""
            pass_state=None
            queue=-1
            keywords=""
        if shader.startswith("Shader Forge/toon_"):shader=shader.split("/")[-1]
        if not shader:shader="Shader Forge/main_opaque"
        if (self.feed and role in ("clothes","clothesPart") and not part.get("guid") and
                not part.get("path") and re.fullmatch("[a-zA-Z0-9_-]{1,100}",name or "")):
            bundle=spec.get("MainAB","")
            if isinstance(bundle,str) and bundle.startswith("chara/") and bundle.isascii() and len(bundle)<128:
                self.feed.publish((bundle+"|"+name).encode("ascii"),2)
        data=dict(id=mid,name=name,shader=shader,sourceProfile=profile(shader),colors=colors,floats=floats,
                  queue=queue,keywords=keywords,textures=[],source=identifier(obj) if obj else {})
        if pass_state:data["passState"]=pass_state
        self.records.append(data)
        archive=part.get("path")
        def assign(k,img,tag):
            if img is None:return
            links.pop(k,None)
            maps[k]=dict(property=k,scale=[1,1],offset=[0,0],texture=self.encode(img,tag))
        def attach(k,obj):
            if obj:links[k]=obj
        def face_asset(k):
            obj=self.by_spec(spec,k,archive,"ColorMaskAB" if k=="ColorMaskTex" else "MainTexAB")
            img=self.image(obj)
            if img is None and k=="MainTex":
                img=self.a.loose(archive,spec.get("MainTexAB"),spec.get(k))
            return img
        def paint(spec,key="MainTex",mask="ColorMaskTex",colors=()):
            main=self.image(self.by_spec(spec,key,archive),defer=True)
            tint=self.image(self.by_spec(spec,mask,archive,"ColorMaskAB"),defer=True)
            return dye_job(main,tint,colors) if main and tint else main
        b=self.body;f=self.face
        if role=="body" or channel=="face" and "main_skin" in shader:
            is_body=role=="body"
            main=b.get("skinMainColor",WHITE)
            sub=b.get("skinSubColor",main)
            if is_body:
                spec=dict(MainAB="chara/oo_base.unity3d",MainTex="cf_body_00_t",
                          ColorMaskTex="cf_body_00_mc" if self.ch["sex"] else "cm_body_00_mc")
                attach("_AlphaMask",self.masks.get("body"))
            if is_body:
                texture=paint(spec,colors=[main,sub])
            else:
                texture=None
                if name==spec.get("MatData") or name=="cf_m_face_00":
                    layer=face_asset("MainTex")
                    if layer is not None:
                        makeup=f.get("baseMakeup") or {}
                        layers=[(self.image(self.by_id(402,makeup.get("cheekId"),"CheekTex")),
                                 makeup.get("cheekColor"),(.5,.64,-.33,-4)),
                                (self.image(self.by_id(404,f.get("lipLineId"),"LiplineTex")),
                                 f.get("lipLineColor"),(.5,.745,-8,-20))]
                        texture=partial(face_atlas,layer,face_asset("ColorMaskTex"),main,sub,layers)
            if texture is None and is_body:texture=solid(main,(16,16)).convert("RGBA")
            atlas_name="body-runtime" if is_body else "character-face"
            assign("_MainTex",texture,atlas_name)
            # Keep the original for the live KSOX switch. Material copies
            # share both atlas IDs, but never change the cached game pixels.
            slot_name="BodyUnder" if is_body else "FaceUnder"
            encoded=(self.ch.get("skinUnderlays") or {}).get(slot_name)
            if encoded and isinstance(texture,partial):
                under=skin_underlay(encoded)
                if under is not None:
                    variant=self.encode(partial(texture,under=under),atlas_name)
                    data["skinUnder"]=dict(slot=slot_name,base=maps["_MainTex"]["texture"],texture=variant)
                else:self.a.warnings.append("皮肤底层纹理无法合成 · "+slot_name)
            # The atlas already contains the two skin colours. Retain the
            # authored fallback tint for draws with no texture. These controls
            # are evaluated before MaterialEditor applies saved changes.
            if texture is not None:
                params=b if is_body else f
                floats["_DetailNormalMapScale"]=params.get("detailPower",0)
                floats["_SpecularPower"]=params.get("skinGlossPower" if is_body else "cheekGlossPower",0)
                floats["_SpecularPowerNail"]=params.get("nailGlossPower" if is_body else "lipGlossPower",0)
                if is_body:
                    floats["_linetexon"]=float(bool(b.get("drawAddLine")))
                    floats["_nipsize"]=b.get("areolaSize",.5)
                    colors["_overcolor1"]=b.get("nipColor",WHITE)
                    colors["_overcolor2"]=b.get("nailColor",WHITE)
                else:
                    colors["_overcolor1"]=(f.get("baseMakeup") or {}).get("lipColor",WHITE)
            if not is_body:
                makeup=f.get("baseMakeup",{})
                attach("_overtex3",self.by_id(401,makeup.get("eyeshadowId"),"EyeshadowTex"))
                if "eyeshadowColor" in makeup:colors["_overcolor3"]=makeup["eyeshadowColor"]
        elif role=="head" and iris:
            pupil=f.get("pupil",[{},{}])[side]
            base=self.image(self.by_id(408,pupil.get("id"),"EyeTex"))
            if base is not None:
                tint=pupil.get("baseColor",WHITE)
                gradient_map=self.image(self.by_id(409,pupil.get("gradMaskId"),"ColorMaskTex"))
                img=partial(eye_map,base,tint,pupil.get("subColor",tint),pupil,gradient_map)
                assign("_MainTex",img,"character-iris-"+str(side))
            for i,(key,label) in enumerate([("Up","EyeHiUpTex"),("Down","EyeHiDownTex")]):
                attach("_overtex"+str(i+1),self.by_id(410+i,f.get("hl"+key+"Id"),label))
                colors["_overcolor"+str(i+1)]=f.get("hl"+key+"Color",WHITE)
            colors["_Color"]=WHITE
            shape=f.get("shapeValueFace",[])
            if len(shape)>33:floats["_rotation"]=(.02-.04*min(1,max(0,shape[33])))*(-1 if side else 1)
            g,scale,off=face.eye(side)
            data["runtimeGaze"]=g
            for i,k in enumerate(("_MainTex","_overtex1","_overtex2")):
                entry=maps.setdefault(k,dict(property=k))
                entry.update(scale=scale,offset=[off[0],off[1]+(g["highlight"][i-1] if i else 0)])
        elif role=="head":
            if channel=="white":
                img=self.image(self.by_id(407,f.get("whiteId"),"EyeWhiteTex"))
                if img is not None:assign("_MainTex",partial(eye_map,img,f.get("whiteBaseColor",WHITE),f.get("whiteSubColor",WHITE)),"character-white")
            for target,category,prop,tex,tint in [
                ("brow",406,"eyebrowId","EyebrowTex","eyebrowColor"),
                ("upper",412,"eyelineUpId","EyelineUpTex","eyelineColor"),
                ("shadow",412,"eyelineUpId","EyelineShadowTex","eyelineColor"),
                ("lower",413,"eyelineDownId","EyelineDownTex","eyelineColor"),
                ("nose",414,"noseId","NoseTex","")]:
                if channel==target:
                    if f.get(prop) is not None and (category,f[prop]) in self.a.rows:
                        row=self.a.rows[category,f[prop]]
                        if row.get(tex)=="0" and (category,f[prop]) not in self.refs:
                            links.pop("_MainTex",None)
                    attach("_MainTex",self.by_id(category,f.get(prop),tex))
                    if tint:colors["_Color"]=b.get("skinMainColor",WHITE) if channel=="shadow" else f.get(tint,WHITE)
            if channel=="brow" and foreground(self.ch,"foregroundEyebrow"):
                data["queue"]=2474 if self.ch["game"]=="KK" else 2800
        elif role=="hair":
            if shader=="Shader Forge/main_hair_front":data["queue"]=2475
            fields=part["fields"]
            # A custom hair component addresses its strands and ornaments
            # separately and changes only the renderer's first material.
            if flags is None or flags&32:
                for key,prop in [("_Color","baseColor"),("_Color2","startColor"),("_Color3","endColor"),("_LineColor","outlineColor")]:
                    if prop in fields:colors[key]=fields[prop]
                attach("_HairGloss",self.by_id(433,self.ch["hair"].get("glossId",0),"MainTex"))
            else:data["preserveHairTint"]=True
            if flags and flags&64:
                data["hairDecoration"]=True
                data["preserveHairTint"]=True
                for key,tint in zip(("_Color","_Color2","_Color3"),fields.get("acsColor") or []):
                    if isinstance(tint,list) and len(tint)==4:colors[key]=tint
        elif role=="accessory":
            saved=(part.get("native") or part.get("fields",{})).get("color") or []
            allowed=flags if flags is not None else 15
            for i,(prop,c) in enumerate(zip(("_Color","_Color2","_Color3","_Color4"),saved)):
                if allowed&(1<<i) and prop in colors and isinstance(c,list) and len(c)==4:colors[prop]=c
            hair=self.ch.get("hair",{})
            primary=(hair.get("parts") or [{}])[0] or {}
            if allowed&16 and primary.get("startColor"):
                for prop in ("_Color","_Color2","_Color3"):
                    if prop in colors:colors[prop]=primary["startColor"]
            if allowed&96:
                # Keep plugin data separate. The drawing layer can disable
                # the saved settings and still reapply MaterialEditor last.
                info=dict(slot=slot,strand=bool(allowed&32),decoration=bool(allowed&64))
                if allowed&32:
                    info.update({k:primary[k] for k in ("baseColor","startColor","endColor","outlineColor") if k in primary})
                    gloss=self.by_id(433,hair.get("glossId",0),"MainTex")
                    if gloss:info["gloss"]=self.encode(self.image(gloss),texture_name(gloss),gloss)
                data["hairComponent"]=info
            if shader=="Shader Forge/main_hair_front" and queue==2850:data["queue"]=2475
        elif role in ("clothes","clothesPart"):
            if slot==2 and role=="clothes":attach("_AlphaMask",self.masks.get("bra"))
            layers=(part.get("cardMaterialSnapshot") or {}).get("clothesColors",[])
            colorset=[v.get("baseColor",WHITE) for v in layers]
            if garment is None and "emblem" not in name.lower() and colorset:
                texture=paint(spec,colors=colorset)
                if texture is not None:
                    assign("_MainTex",texture,"clothes-runtime")
                    data["runtimeClothes"]=dict(group=1,useColor=True,colors=colorset)
        if garment:
            if role=="accessory":
                colorset=(part.get("native") or part.get("fields",{})).get("color") or []
            if colorset and all(isinstance(v,list) and len(v)==4 for v in colorset[:3]):
                atlas=self.clothing_atlas(part,spec,garment,colorset[:3])
                if atlas is not None:
                    links.pop("_MainTex",None)
                    maps["_MainTex"]=dict(property="_MainTex",scale=[1,1],offset=[0,0],texture=atlas)
                    data["runtimeClothes"]=dict(group=garment,useColor=True,colors=colorset[:3])
                    patterns=self.patterns.get((role,slot,garment))
                    if patterns:data["runtimeClothes"]["patterns"]=patterns
        if role=="head" and foreground(self.ch,"foregroundEyes"):
            rank=0
            if re.fullmatch("cf_Ohitomi_[LR]",renderer):rank=1
            elif iris:rank=2
            elif renderer.startswith("cf_O_eyeline"):rank=2 if channel=="shadow" else 3
            if rank:
                data["queue"]=(2471+rank if not iris else 2474) if self.ch["game"]=="KK" else 2800+rank
        for k,ref in links.items():
            if not ref or ref.type.name!="Texture2D":continue
            img=self.image(ref,defer=True)
            if img is not None:
                entry=maps.setdefault(k,dict(property=k,scale=[1,1],offset=[0,0]))
                entry["texture"]=self.encode(img,texture_name(ref),ref)
                if k=="_AlphaMask" and (role=="body" or (role=="clothes" and slot==2)):
                    entry["previewGarmentSlot"]=0
        data["textures"]=list(maps.values())
        return mid
