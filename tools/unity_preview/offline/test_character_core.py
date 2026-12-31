"""No game or local card is required by these tests."""
import io
import gc
import json
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch
import zipfile

import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from character_core import assets, geometry, rig, face, dynamics, materials, reader


class CoreTests(unittest.TestCase):
    def test_skin_underlay_precedes_tint_and_cheek_paint(self):
        base=Image.new("RGBA",(4,4),(0,0,0,190))
        white=Image.new("RGBA",(4,4),(255,255,255,255))
        red=Image.new("RGBA",(4,4),(255,0,0,255))
        tint=[.5,1,1,1]
        cheek=[(red,materials.WHITE,(.5,.5,-1,-1))]
        face=materials.face_atlas(base,red,tint,materials.WHITE,cheek,under=white)
        self.assertEqual(face.getpixel((512,512)),(255,0,0,255))
        self.assertAlmostEqual(face.getpixel((0,0))[0],128,delta=1)
        body=materials.dye(base,red,[tint],under=white)
        self.assertEqual(body.getpixel((0,0)),(128,255,255,190))
        self.assertEqual(base.getpixel((0,0)),(0,0,0,190))

    def test_skin_underlay_alpha_and_invalid_inputs(self):
        base=Image.new("RGBA",(3,1),(0,0,0,64))
        under=Image.new("RGBA",base.size,(255,255,255,0))
        under.putpixel((1,0),(255,255,255,128))
        under.putpixel((2,0),(255,255,255,255))
        decoded=materials.skin_underlay(materials.encode_png(under))
        result=materials.underpaint(base,decoded)
        self.assertEqual([result.getpixel((x,0)) for x in range(3)],
                         [(0,0,0,64),(188,188,188,64),(255,255,255,64)])
        for bad in (None,"","abc?","YWJj"):
            self.assertIsNone(materials.skin_underlay(bad))

    def test_streamed_parts_match_single_deflate(self):
        buf=geometry.Buffer()
        with reader.ThreadPoolExecutor(max_workers=1) as pool:
            for length in (450000,570000,23,900000):
                buf.data.extend(np.random.default_rng(length).bytes(length))
                buf.seal_part(pool)
            expected=geometry.Buffer()
            expected.data=buf.data
            self.assertEqual(buf.packet(),expected.packet())

    def test_attrs_templates_rebind_hash_salt_and_restore_compiler(self):
        from character_core import attrs_cache as cache
        original=cache.make._compile_and_eval
        code={}
        def generate(salt):
            namespace={}
            cache.make._compile_and_eval("def __hash__(self):\n    return hash((\n        %d,\n        self.value))"%salt,
                {},namespace,"<attrs generated methods UnityPy.classes.generated.Sample>")
            return namespace["__hash__"](Obj(value=12))
        with cache.templates(code,building=True):
            self.assertEqual(generate(42),hash((42,12)))
        self.assertEqual(len(code),1)
        with cache.templates(code):
            self.assertEqual(generate(-31),hash((-31,12)))
        self.assertIs(original,cache.make._compile_and_eval)

    def test_index_materializes_only_matching_objects(self):
        file=Obj(types=[Obj(class_id=1),Obj(class_id=28)],reader=Obj(),
                 header=Obj(file_size=1024,data_offset=128))
        row=lambda i,kind:struct.pack("<qIIi",i,20,30,kind)
        file.objects=assets.ObjectIndex(file,row(-100,0)+row(17,1)+row(120,0))
        self.assertEqual(len(file.objects.cache),0)
        found,=assets.objects_of(file,"Texture2D")
        self.assertEqual(found.byte_start,148)
        self.assertEqual(list(file.objects.cache),[17])
        self.assertIs(found,file.objects[17])
        self.assertIsNone(file.objects.get(19))
        self.assertEqual(list(file.objects),[-100,17,120])
        for invalid in [row(17,0)+row(-2,1),row(4,3),struct.pack("<qIIi",1,890,40,1)]:
            with self.assertRaises(ValueError):assets.ObjectIndex(file,invalid)

    def test_shared_feed_bounds_and_deferred_texture_bytes(self):
        view=bytearray(128)
        feed=materials.TextureFeed(view)
        feed.capacity=len(view)
        feed.publish(b"garment",2)
        feed.publish(b"png",True)
        self.assertEqual(struct.unpack_from("<III",view),(30,7,2))
        self.assertEqual(struct.unpack_from("<II",view,19),(3,1))
        self.assertEqual(view[27:30],b"png")
        feed.publish(bytes(120),False)
        self.assertEqual(feed.end,30)
        with reader.ThreadPoolExecutor(max_workers=2) as pool:
            for fmt,block in [(10,8),(12,16)]:
                t=Obj(m_TextureFormat=fmt,m_Width=256,m_Height=256,get_image_data=lambda:bytes(range(256))*(16*block))
                pending=materials.PendingImage(pool,t)
                self.assertEqual(materials.encode_png(pending),materials.encode_png(materials.decode(t)))

    def test_character_packet_transport_preserves_unicode_and_encoded_data(self):
        packet=dict(type="character",title='角色 "test" 🧅',textures=[dict(id="img0",image="AA==")],
                    geometryPacket=dict(bytes=3,deflate="abc/"),warnings=["警告"])
        self.assertEqual(json.loads(reader.packet_bytes(packet)),packet)
        packet["textures"][0]["image"]='bad"payload'
        with self.assertRaises(ValueError):reader.packet_bytes(packet)

    def test_deferred_atlas_keeps_pixels_and_order(self):
        from PIL import ImageChops
        pixels=np.random.default_rng(24).integers(0,256,(90,96,4),dtype=np.uint8)
        image=Image.fromarray(pixels)
        mask=Image.fromarray(pixels[::-1])
        colors=[[.3,.6,.8,1],None,[.6,.3,.1,1]]
        alt=[.1,.1,.9,1]
        pattern=mask.getchannel("A")
        paint=Image.new("RGB",image.size,"white")
        for i,tint in enumerate(colors):
            if not tint:continue
            pigment=materials.solid(tint,image.size)
            if i==2:pigment=Image.composite(pigment,materials.solid(alt,image.size),pattern)
            paint=Image.composite(pigment,paint,mask.getchannel(i))
        expected=ImageChops.multiply(image.convert("RGB"),paint)
        expected.putalpha(image.getchannel("A"))
        with reader.ThreadPoolExecutor(max_workers=2) as pool:
            store=materials.Materials(Obj(),dict(body={},face={}),pool)
            self.assertEqual(store.encode(materials.dye_job(image,mask,colors,{2:(alt,pattern)}),"cloth"),"img0")
            self.assertEqual(store.encode(image,"plain"),"img1")
            rows=store.finish_textures()
        self.assertEqual(rows[0]["image"],materials.encode_png(expected))
        self.assertEqual((rows[0]["width"],rows[0]["height"]),image.size)
        self.assertEqual(rows[1]["image"],materials.encode_png(image))
        with self.assertRaises(ValueError):materials.dye_job(image,mask,[["invalid",0,1]])

    def test_reader_collects_after_reply_and_restores_gc(self):
        inp=io.BytesIO(b'{"mode":"character"}\n{"mode":"character"}\n')
        out=io.BytesIO()
        enabled=gc.isenabled()
        replies=[]
        def request(_):
            self.assertFalse(gc.isenabled())
            if not replies:raise assets.ReadCancelled()
            return dict(ok=True)
        with patch.object(reader.sys,"stdin",Obj(buffer=inp)),patch.object(reader.sys,"stdout",Obj(buffer=out)), \
             patch.object(reader,"request",request),patch.object(gc,"collect",side_effect=lambda:replies.append(out.getvalue())):
            reader.main()
        self.assertEqual(enabled,gc.isenabled())
        self.assertEqual(replies,[b'{"cancelled":true}\n',b'{"cancelled":true}\n{"ok":true}\n'])

    def test_resource_cache_uses_bytes_and_recent_access(self):
        cache=assets.ByteCache(10)
        cache.put("a",1,5)
        cache.put("b",2,5)
        self.assertEqual(cache.get("a"),1)
        cache.put("c",3,4)
        self.assertIsNone(cache.get("b"))
        cache.put("a",4,2)
        cache.put("huge",5,11)
        self.assertEqual(cache.used,6)
        self.assertEqual(cache.get("a"),4)
        self.assertIsNone(cache.get("huge"))

    def test_cancel_escapes_optional_asset_handlers(self):
        with patch.object(assets,"_cancelled",return_value=True):
            m=materials.Materials(Obj(warnings=[]),dict(body={},face={}))
            with self.assertRaises(assets.ReadCancelled):
                m.image(Obj(assets_file=object(),path_id=5))
            self.assertFalse(m.images)
            self.assertFalse(m.a.warnings)

    def test_cached_texture_keeps_original_size_and_charges_each_request(self):
        file=object()
        a=Obj(sources={id(file):("bundle-v1","file")},warnings=[])
        data=Obj(m_Width=4096,m_Height=4,m_StreamData=None,m_ColorSpace=1,m_TextureFormat=4,
                 get_image_data=lambda:bytes([5,10,12,255])*4096*4)
        obj=Obj(assets_file=file,path_id=7,read=lambda:data)
        def store():return materials.Materials(a,dict(body={},face={}))
        with patch.object(materials,"_decoded",assets.ByteCache(1<<20)):
            small=store()
            small.texels=138<<20
            self.assertEqual(small.image(obj).width,256)
            obj.read=lambda:self.fail("cache miss")
            full=store()
            self.assertEqual(full.image(obj).width,2048)
            self.assertEqual(full.texels,2048*2)
            a.sources[id(file)]=("bundle-v2","file")
            obj.read=lambda:None
            self.assertIsNone(store().image(obj))

    def test_cached_prefab_rebinds_components_and_does_not_share_transforms(self):
        file=Obj(name="fixture",objects={})
        source=Obj(sources={id(file):("fixture-v1","file")},obj=lambda p:file.objects[p.path_id])
        def ptr(i):return Obj(file_id=0,path_id=i)
        def obj(i,record):
            file.objects[i]=Obj(path_id=i,assets_file=file,read=lambda:record)
        v=Obj(x=0,y=0,z=0,w=1)
        for i in range(20):
            obj(i+1,Obj(m_GameObject=ptr(i+101),m_LocalPosition=v,m_LocalRotation=v,
                        m_LocalScale=Obj(x=1,y=1,z=1),m_Children=[ptr(i+2)] if i<19 else []))
            obj(i+101,Obj(m_Component=[Obj(component=ptr(i+1)),Obj(component=ptr(201))],
                          m_Name=str(i),m_IsActive=True))
        obj(201,"first")
        root=file.objects[101]
        with patch.object(rig,"_prefabs",assets.ByteCache(1<<20)):
            first=rig.Tree(source,root)
            first.nodes[0]["position"][0]=100
            root.read=lambda:self.fail("tree was rebuilt")
            obj(201,"replacement")
            second=rig.Tree(source,root)
            self.assertEqual(second.nodes[0]["position"][0],0)
            self.assertEqual(second.components[0][0].read(),"replacement")

    def test_torso_curve_clamps_the_product_and_preserves_gravity(self):
        for size,softness,expected in [
                (.5,-1,(.2,.2,1)),(.5,.48,(.15,.175,.55)),
                (.7,.7,(.1,.15,.1)),(1,.74,(.1,.10,.055)),(2,1,(.1,.05,.01))]:
            result=dynamics.body_profile(dict(body=dict(shapeValueBody=[0]*4+[size],
                bustSoftness=softness,bustWeight=-1)))
            self.assertEqual(result["weight"],-1)
            params=result["softParameters"]
            for key,value in zip(("damping","elasticity","stiffness"),expected):
                self.assertAlmostEqual(params[key],value)

    def test_body_patterns_keep_reference_bones_and_mirrored_limits(self):
        def pointer(index):
            return dict(m_FileID=0,m_PathID=index)
        origin=dict(x=0,y=0,z=0)
        parameter=dict(RefTransform=pointer(4),IsRotationCalc=0,IsMoveLimit=1,IsCrush=0,
                       MoveLimitMin=dict(x=-2,y=-1,z=-3),MoveLimitMax=dict(x=1,y=4,z=2))
        pattern=dict(Name='default',Gravity=origin,EndOffset=origin,Params=[parameter,parameter])
        source=dict(m_Enabled=1,Root=pointer(1),Bones=[pointer(2),pointer(3)],Patterns=[pattern],
                    UpdateRate=60,ReflectSpeed=1,HeavyLoopMaxCount=5,Force=origin,PtnNo=0)
        tree=Obj(ids={n:n for n in range(5)},nodes=[dict(parent=i) for i in [-1,0,0,2,2]],
                 scripts=lambda names:[(0,'DynamicBone_Ver02',source)])
        record,=dynamics.body_components(tree)
        self.assertEqual(record['root'],2)
        item=record['patterns'][0]['Params'][1]
        self.assertEqual(item['reference'],4)
        self.assertEqual(item['MoveLimitMin'],dict(x=-1,y=-1,z=-2))
        self.assertEqual(item['MoveLimitMax'],dict(x=2,y=4,z=3))

    def test_invalid_joint_lanes_and_partial_weights(self):
        out=geometry.Buffer()
        geo=dict(position=out.write([[0,0,0],[1,0,0],[0,1,0]]),
                 skinIndex=out.write([[2,900,-1,0],[0,1,0,0],[1,.5,0,0]]),
                 skinWeight=out.write([[.25,.75,0,0],[-1,.3,0,0],[1,.25,0,0]]),
                 index=out.write([[0,1,2]],"<u4"))
        geometry.repair_skin(out,geo,3)
        self.assertEqual(geo["invalidInfluences"],2)
        self.assertEqual(geo["normalizedWeights"],2)
        def get(k):return np.frombuffer(out.data,"<f4",12,geo[k][0]).reshape(3,4)
        np.testing.assert_allclose(get("skinWeight").sum(axis=1),1)
        self.assertTrue((get("skinIndex")<3).all() and (get("skinIndex")>=0).all())

    def test_authored_mip_and_mask_channels(self):
        raw=bytes([33,7,140,0])*4096
        mip=bytes([23,99,88,0])*2048
        self.assertEqual(materials.decode_large(raw+mip,4,"RGBA","raw","RGBA",4096,1,2).getpixel((0,0)),(23,99,88,0))
        self.assertEqual(materials.decode_large(raw,4,"RGBA","raw","RGBA",4096,1,1).getpixel((0,0)),(33,7,140,0))
        with self.assertRaises(ValueError):materials.decode_large(raw[:-1],4,"RGBA","raw","RGBA",4096,1,1)

    def test_pattern_scope_per_garment_and_channel(self):
        m=materials.Materials(Obj(),dict(body={},face={}))
        m.image=lambda x:x
        m.by_id=lambda *v:"stock"
        m.by_spec=lambda row,key,path:path
        ref=dict(guid="fabric",reference={},path="pattern")
        p=dict(patternReferences={"3":ref},categoryNo=212)
        self.assertEqual(m.fabric_pattern(p,0,1),"pattern")
        self.assertEqual(m.fabric_pattern(p,1,1),"stock")
        self.assertEqual(m.fabric_pattern(dict(p,categoryNo=211),0,1),"stock")
        ref["missingZipmod"]=True
        self.assertIsNone(m.fabric_pattern(p,0,1))

    def test_missing_skin_weights_follow_connected_surface(self):
        out=geometry.Buffer()
        weights=np.zeros((6,4),np.float32)
        weights[[0,1],0]=1
        idx=np.zeros((6,4),np.float32)
        idx[1,0]=2
        geo=dict(position=out.write([[x,0,0] for x in [0,1,.8,.9,1.1,.81]]),
                 skinWeight=out.write(weights),skinIndex=out.write(idx),
                 index=out.write([[0,1,2],[2,3,4]],"<u4"))
        self.assertEqual(geometry.repair_skin(out,geo,3),3)
        def values(key):
            return np.frombuffer(out.data,"<f4",24,geo[key][0]).reshape(-1,4)[:,0].tolist()
        self.assertEqual(values("skinIndex"),[0,2,2,2,2,0])
        self.assertEqual(values("skinWeight"),[1,1,1,1,1,0])
        self.assertEqual(geometry.repair_skin(out,geo,3),0)

    def test_disconnected_seam_requires_identical_position_and_joint(self):
        out=geometry.Buffer()
        geo=dict(position=out.write([[x,0,0] for x in [1,2,1,2,2,1.0001]]),
                 skinIndex=out.write([[i,0,0,0] for i in [2,2,0,0,1,0]]),
                 skinWeight=out.write([[v,0,0,0] for v in [1,1,0,0,1,0]]),
                 index=out.write([[2,2,2],[3,5,3]],"<u4"))
        self.assertEqual(geometry.repair_skin(out,geo,3),1)
        self.assertEqual(np.frombuffer(out.data,"<f4",24,geo["skinIndex"][0])[8::4].tolist(),[2,0,1,0])

    def test_long_weightless_strip_reaches_the_last_connected_face(self):
        out=geometry.Buffer()
        n=52
        geo=dict(position=out.write([[i,i%2,0] for i in range(n)]),
                 skinWeight=out.write([[int(i==0),0,0,0] for i in range(n)]),
                 skinIndex=out.write([[1,0,0,0]]+[[0]*4]*(n-1)),
                 index=out.write([[i,i+1,i+2] for i in range(n-2)],"<u4"))
        self.assertEqual(geometry.repair_skin(out,geo,2),n-1)
        self.assertTrue(np.all(np.frombuffer(out.data,"<f4",n*4,geo["skinIndex"][0])[::4]==1))

    def test_hair_length_uses_serialized_base_and_does_not_accumulate(self):
        component=dict(trfLength=[dict(m_PathID=77,m_FileID=0),dict(m_PathID=78,m_FileID=1)],
                       baseLength=[-.13,-.15],addLength=-.06)
        tree=Obj(scripts=lambda _: [(0,"ChaCustomHairComponent",component)],ids={77:0,78:1},
                 nodes=[dict(position=[1,-.12,2]),dict(position=[0,-.1,0])],update=lambda:None)
        for _ in range(2):
            self.assertEqual(geometry.set_hair_length(tree,.5),1)
            self.assertAlmostEqual(tree.nodes[0]["position"][1],-.16)
            self.assertEqual(tree.nodes[1]["position"][1],-.1)
        geometry.set_hair_length(tree,0)
        self.assertAlmostEqual(tree.nodes[0]["position"][1],-.13)

    def test_shoe_palette_only_uses_enabled_valid_channels(self):
        component=dict(useColorN01=1,useColorA03=1,defMainColor01=dict(r=.2,g=.3,b=.4,a=0),
                       defMainColor03=dict(r=1,g=.6,b=.2,a=1))
        tree=Obj(scripts=lambda _: [(0,"ChaClothesComponent",component)])
        self.assertEqual(reader.shoe_palette(tree),[[.2,.3,.4,1],[1,1,1,1],[1,.6,.2,1]])
        for bad in (None,dict(r=float("nan"),g=0,b=1),dict(r=1.1,g=1,b=1)):
            component["defMainColor01"]=bad
            self.assertIsNone(reader.shoe_palette(tree))

    def test_cloth_groups_follow_renderer_not_slot_or_order(self):
        ref=lambda i:dict(m_FileID=0,m_PathID=i)
        controller=dict(rendNormal01=[ref(7)],rendAlpha01=[ref(4)],rendNormal02=[ref(2)],
                        rendNormal03=[ref(5)],rendAccessory=ref(9),rendEmblem01=ref(11))
        self.assertEqual(geometry.clothing_groups(controller,False),{7:1,4:1,2:2,5:3,9:1})
        self.assertEqual(geometry.clothing_groups(controller,True),{7:1,4:1,2:2,9:1})

    def test_local_texture_generation_keeps_secondary_maps_separate(self):
        mat=materials.Materials(Obj(),dict(body={},face={}))
        maps={"t":Image.new("RGBA",(1,1),(255,255,255,180)),
              "m":Image.new("RGBA",(1,1),(0,255,0,255))}
        mat.image=lambda value,**options:maps[value]
        mat.by_spec=lambda spec,key,*args:spec.get(key)
        part=dict(index=0,role="clothes")
        spec=dict(MainTex02="t",ColorMask02Tex="m")
        for _ in range(2):
            self.assertEqual(mat.clothing_atlas(part,spec,2,[[1,0,0,1],[0,0,1,1]]),"img0")
        self.assertIsNone(mat.clothing_atlas(part,spec,3,[[1,1,1,1]]))
        self.assertEqual(len(mat.textures),1)
        import base64
        im=Image.open(io.BytesIO(base64.b64decode(mat.textures[0]["image"])))
        self.assertEqual(im.getpixel((0,0)),(0,0,255,180))

    def test_background_png_preserves_ids_order_and_bytes(self):
        with reader.ThreadPoolExecutor(max_workers=2) as pool:
            mat=materials.Materials(Obj(),dict(body={},face={}),pool)
            images=[Image.new("RGBA",(size,size),(25,50,90,130)) for size in (512,8,256)]
            for i,img in enumerate(images):
                self.assertEqual(mat.encode(img,str(i)),"img"+str(i))
            self.assertEqual(len(mat.pending),2)
            rows=mat.finish_textures()
            self.assertFalse(mat.pending)
            self.assertEqual([r["image"] for r in rows],[materials.encode_png(img) for img in images])
            self.assertEqual([r["id"] for r in rows],["img0","img1","img2"])

    def test_texture_lookup_only_reads_name_with_known_layout(self):
        name="头发".encode()
        data=struct.pack("<i",len(name))+name+b"inline pixels"
        stream=assets.EndianBinaryReader(data,endian="<")
        field=Obj(m_Type="string",m_Name="m_Name")
        obj=Obj(reader=stream,byte_size=len(data),reset=lambda:setattr(stream,"Position",0),
                serialized_type=Obj(node=Obj(m_Children=[field])),peek_name=lambda:"fallback")
        self.assertEqual(assets.texture_name(obj),"头发")
        self.assertEqual(stream.Position,4+len(name))
        obj.byte_size=5
        self.assertEqual(assets.texture_name(obj),"fallback")
        obj.byte_size=len(data)
        field.m_Name="other"
        self.assertEqual(assets.texture_name(obj),"fallback")

    def test_pattern_channels_repeat_and_uv_origin(self):
        raw=np.zeros((4,4,4),np.uint8)
        raw[:,:,0]=np.arange(16).reshape(4,4)*15
        raw[:,:,1]=90
        tex=Image.fromarray(raw)
        self.assertTrue(np.array_equal(np.array(materials.pattern_mask(tex,(4,4),[1,1])),raw[:,:,0]))
        self.assertEqual(materials.pattern_mask(tex,(4,4),[1,1],True).getpixel((0,0)),30)
        repeat=np.array(materials.pattern_mask(tex,(80,80),[0,0]))
        self.assertTrue(np.array_equal(repeat,np.tile(raw[:,:,0],(20,20))))

    def test_clothes_adapter_can_read_disabled_descriptor(self):
        descriptor=dict(m_Enabled=0,rendNormal=[dict(m_FileID=0,m_PathID=17)])
        script=[(0,"ChaAccessoryComponent",descriptor),(0,"ChaAccessoryClothes",dict(m_Enabled=1))]
        self.assertEqual(geometry.body_accessories(Obj(scripts=lambda _:script)),{17})
        self.assertEqual(geometry.body_accessories(Obj(scripts=lambda _:script[:1])),set())

    def test_palette_requires_proof_before_accepting_trailing_bones(self):
        identity=Obj(**{f"e{i}{j}":float(i==j) for i in range(4) for j in range(4)})
        body=Obj(names={"spine":0},transform=lambda _:np.eye(4))
        tree=Obj(ids={4:0,5:1},nodes=[dict(name="spine"),dict(name="unused")],world=[np.eye(4),np.eye(4)])
        renderer=Obj(m_Bones=[Obj(file_id=0,path_id=i) for i in [4,5]])
        def resolve(poses,used,world):
            return geometry.body_palette(Obj(body=body),tree,renderer,Obj(m_BindPose=poses),
                                         used=used,renderer_world=world)
        self.assertTrue(resolve([identity],{0},np.eye(4))["bodyBound"])
        self.assertIsNone(resolve([identity],{0},np.eye(4)*2))
        self.assertIsNone(resolve([identity],{1},np.eye(4)))
        self.assertEqual(resolve([identity,identity],{0},np.eye(4))["joints"],["spine",None])
        self.assertIsNone(resolve([identity,identity],{0,1},np.eye(4)))

    def test_local_accessory_joint_avoids_body_name_collision(self):
        identity=Obj(**{f"e{i}{j}":float(i==j) for i in range(4) for j in range(4)})
        tree=Obj(ids={8:0},nodes=[dict(name="spine",identity=["a",0])],world=[np.eye(4)])
        renderer=Obj(m_Bones=[Obj(file_id=0,path_id=8)])
        body=Obj(names={"spine":0},transform=lambda _:rig.matrix([0,1.2,0],[0,0,0,1],[1]*3))
        def solve(joint):
            return geometry.palette(Obj(body=body),tree,renderer,Obj(m_BindPose=[identity]),"body",
                                    np.eye(4),local_joint=joint)
        self.assertEqual(solve(None)["matrices"][0][13],1.2)
        self.assertEqual(solve("neck")["matrices"][0][13],0)
        self.assertEqual(solve("neck")["joints"],["neck"])

    def test_large_hair_hierarchy_keeps_late_drivers_and_tips(self):
        bones=[Obj(file_id=0,path_id=99)]
        renderer=Obj(type=Obj(name="SkinnedMeshRenderer"),read=lambda:Obj(m_Bones=bones))
        parents=[-1]+[0]*300+[300,301]
        tree=Obj(components=[[renderer]],ids={99:301},nodes=[dict(parent=i) for i in parents])
        children=[list(range(1,301))]+[[] for _ in range(299)]+[[301],[302],[]]
        self.assertTrue({300,301,302}<=dynamics.strand_nodes(tree,children))

    def test_lighting_ramp_saved_zero_and_missing(self):
        ramps={k:Obj(peek_name=lambda i=k:str(i)) for k in (0,1,9)}
        mats=Obj(by_id=lambda cat,i,key:ramps.get(i) if (cat,key)==(432,"MainTex") else None,
                 image=lambda o:o,encode=lambda img,name,obj:name)
        for index,expected in [(None,"1"),(0,"0"),(9,"9"),(998,"1")]:
            self.assertEqual(reader.lighting_ramp(mats,index),expected)
        del ramps[1]
        self.assertEqual(reader.lighting_ramp(mats,None),"0")
        ramps.clear()
        self.assertIsNone(reader.lighting_ramp(mats,2))

    def test_ramp_mod_uses_list_and_matching_bundle(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"local.zipmod"
            rows="432\r\r\n0\nlist\nID,Name,MainTexAB,MainTex\n850,完全なめらか１,chara/test.unity3d,gt_ramp_00\n851,Missing,chara/missing.unity3d,gt_ramp_01\n"
            with zipfile.ZipFile(path,"w") as z:
                z.writestr("abdata/list/characustom/custom.csv",rows.encode("utf-8-sig"))
                z.writestr("abdata/list/characustom/other.csv",rows.replace("432","433"))
                z.writestr("abdata/chara/test.unity3d",b"stub")
            result=reader.mod_ramps(path,path.stat().st_size,path.stat().st_mtime_ns)
            self.assertEqual([(r["ID"],r["Name"]) for r in result],[("850","完全なめらか１")])

    def test_seekable_bundle_slices(self):
        import lz4.block
        chunks=[b"start"*61,b"B"*262144,b"plain",bytes(range(256))*320]
        compressed=[lz4.block.compress(v,store_size=False) if i%2 else v for i,v in enumerate(chunks)]
        raw=b"".join(chunks)
        blob=b"dir"+b"".join(compressed)
        blocks=assets.BundleBlocks(blob,3,[(len(v),len(compressed[i]),3 if i%2 else 0)
                                          for i,v in enumerate(chunks)])
        stream=io.BufferedReader(assets.BundleSlice(blocks,17,len(raw)-23),64)
        self.assertEqual(stream.read(29),raw[17:46])
        self.assertEqual(blocks.cached,0)
        stream.seek(-8,2)
        self.assertEqual(stream.read(),raw[-14:-6])
        stream.seek(0)
        self.assertEqual(stream.read(),raw[17:-6])
        stream.seek(0)
        reader=assets.EndianBinaryReader(stream)
        reader.Position=len(chunks[0])-19
        self.assertEqual(reader.read_bytes(7),raw[len(chunks[0])-2:len(chunks[0])+5])
        with self.assertRaises(ValueError):assets.BundleSlice(blocks,3,len(raw))
        with self.assertRaises(ValueError):assets.BundleBlocks(blob,3,[(20,3,0)])
        with self.assertRaises(ValueError):assets.BundleBlocks(blob,3,[(0,1,2)])
        stream.close()

    def test_asset_path_and_virtual_png(self):
        for name in ("../foo.unity3d","x/../../foo.unity3d","/evil.unity3d","a:stream.unity3d",
                     "abdata/..\\abdata/x.unity3d","x.dll","\\\\server\\a.unity3d",""):
            with self.assertRaises(ValueError):assets.relative(name)
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/"abdata").mkdir()
            archive=root/"input.zipmod"
            buf=io.BytesIO()
            Image.new("RGBA",(4,5),(17,128,92,151)).save(buf,format="PNG")
            with zipfile.ZipFile(archive,"w") as z:
                z.writestr("abdata/chara/thumb/MyFace.png",buf.getvalue())
                z.writestr("abdata/chara/Direct.PNG",buf.getvalue())
            a=assets.Assets(root)
            im=a.loose(archive,"chara/thumb.unity3d","myface")
            self.assertEqual(im.getpixel((1,1)),(17,128,92,151))
            self.assertIsNone(a.loose(archive,"chara/thumb.unity3d","../MyFace"))
            for directory in ("chara","abdata/chara","chara.unity3d"):
                self.assertEqual(a.loose(archive,directory,"direct").size,(4,5))
            self.assertEqual(a.loose(archive,"chara","DIRECT.PNG").size,(4,5))
            for directory in ("../chara","chara/..","chara/../chara","/chara","c:chara","abdata/"):
                self.assertIsNone(a.loose(archive,directory,"direct"))
            with self.assertRaises(ValueError):assets.relative("chara")
            with zipfile.ZipFile(archive,"a") as z:z.writestr("abdata/CHARA/THUMB/myface.PNG",buf.getvalue())
            self.assertIsNone(a.loose(archive,"chara/thumb.unity3d","myface"))

    def test_duplicate_prefabs_require_equal_references_and_hierarchy(self):
        def build(base,material=17,active=True):
            def ptr(i):return {"m_FileID":0,"m_PathID":i}
            obj=Obj(path_id=base+2,type=Obj(name="SkinnedMeshRenderer"),byte_size=200,
                    read_typetree=lambda:dict(bones=[ptr(base)],owner=ptr(base+1),materials=[ptr(material)]))
            return Obj(ids={base:0},components=[[obj]],active=[active],
                       nodes=[dict(identity=["cab",str(base+1)],parent=-1,name="renderer",position=[0,0,0])])
        a=reader.prefab_signature(build(40))
        self.assertEqual(a,reader.prefab_signature(build(50)))
        self.assertNotEqual(a,reader.prefab_signature(build(50,18)))
        self.assertNotEqual(a,reader.prefab_signature(build(50,active=False)))
        obj=build(50)
        obj.nodes[0]["position"][1]=.01
        self.assertNotEqual(a,reader.prefab_signature(obj))

    def test_prefab_alias_precedence(self):
        a,b=Obj(path_id=3,file_id=0),Obj(path_id=4,file_id=0)
        fake=Obj(name="cab",objects={},container={"named":a,"deep/named.prefab":b})
        for ptr in (a,b):fake.objects[ptr.path_id]=Obj(assets_file=fake,path_id=ptr.path_id,type=Obj(name="GameObject"))
        from unittest.mock import patch
        with patch.object(assets,"files",return_value=[fake]):
            self.assertIs(assets.find(None,"named"),fake.objects[3])
            fake.container={"deep/named.prefab":a,"other/named.prefab":b}
            with self.assertRaises(LookupError):assets.find(None,"named")
            with self.assertRaises(LookupError):assets.find(None,"named",equivalent=lambda items:False)
            self.assertIs(assets.find(None,"named",equivalent=lambda items:True),fake.objects[3])
            fake.objects[4].assets_file=Obj(name="second")
            with self.assertRaises(LookupError):assets.find(None,"named",equivalent=lambda items:True)

    def test_head_selection_preserves_paths_and_rejects_foreign_candidates(self):
        from unittest.mock import patch
        file=Obj(name="cab",objects={},container={})
        for i in (1,2):
            file.container[f"folder{i}/head.prefab"]=Obj(file_id=0,path_id=i)
            file.objects[i]=Obj(assets_file=file,path_id=i,type=Obj(name="GameObject"))
        with patch.object(assets,"files",return_value=[file]):
            last=lambda items:items[-1]
            self.assertIs(assets.find(None,"head",choose=last),file.objects[2])
            self.assertIs(assets.find(None,"folder1/head.prefab",choose=last),file.objects[1])
            with self.assertRaises(LookupError):assets.find(None,"other/head.prefab",choose=last)
            with self.assertRaises(LookupError):assets.find(None,"head",choose=lambda items:Obj())
            file.objects[2].assets_file=Obj(name="other")
            with self.assertRaises(LookupError):assets.find(None,"head",choose=last)

    def test_head_selection_uses_live_bound_eye_surfaces_and_scoped_edits(self):
        from unittest.mock import patch
        group=["cf_O_face","cf_Ohitomi_L","cf_Ohitomi_R","cf_Ohitomi_L02","cf_Ohitomi_R02",
               "cf_O_eyeline","disabled","inactive"]
        tree=Obj(nodes=[dict(name=n) for n in group],active=[True]*7+[False],assets=Obj(obj=lambda ptr:ptr))
        targets=[["","line"],["cf_O_face","line"],["cf_O_eyeline","line"],["cf_O_eyeline",""],
                 ["disabled",""],["inactive",""]]
        def check(broken):
            rows=[]
            for i,n in enumerate(group):
                mat=Obj(type=Obj(name="Material"),peek_name=lambda i=i:"line" if i==5 else "face")
                view=Obj(m_Enabled=i!=6,m_Materials=[None if broken and i==5 else mat])
                rows.append((i,None,view,Obj(type=Obj(name="Mesh"))))
            with patch.object(reader,"renderers",return_value=rows):
                return reader.head_evidence(tree,dict(headTargets=targets),dict(MatData="face"))
        good,bad=check(False),check(True)
        self.assertEqual(good[0],{("","line"),("cf_O_eyeline","line"),("cf_O_eyeline","")})
        self.assertEqual(bad[0],set())
        self.assertEqual(reader.choose_head([bad,good]),1)
        self.assertEqual(reader.choose_head([good,bad]),0)
        self.assertEqual(reader.choose_head([(set(),good[1]),bad]),0)
        self.assertIsNone(reader.choose_head([good,good]))
        self.assertIsNone(reader.choose_head([good,({("","other")},bad[1])]))
        self.assertIsNone(reader.choose_head([(set(),{"face"}),(set(),{"face","iris"})]))

    def test_mirrored_axis_and_bind_order(self):
        m=rig.matrix([2,-1,3],rig.euler((21,-31,13)),[-.4,1,2])
        reflected=np.array(rig.right(m)).reshape(4,4).T
        v=np.array([1,2,3,1])
        mirror=np.diag([-1,1,1,1])
        np.testing.assert_allclose(reflected@mirror@v,mirror@m@v)
        self.assertAlmostEqual(rig.inverse_scale(-.4),-2.5)
        self.assertEqual(rig.inverse_scale(0),1)

    def test_extended_slider_and_wrapped_angle(self):
        frames=[struct.pack("<i9f",i,x,0.,0.,a,0.,0.,s,1.,1.) for i,(x,a,s) in
                enumerate([(1,350,2),(1,10,2),(3,20,3)])]
        blob=struct.pack("<iB",1,1)+b"j"+struct.pack("<i",3)+b"".join(frames)
        rules=b"0\tj\t1\t0\t0\t1\t0\t0\t1\t0\t0\n"
        result=rig.sliders(blob,rules,[.25])["j"]
        self.assertAlmostEqual(result[3]%360,0)
        self.assertIsNone(result[1])
        result=rig.sliders(blob,rules,[-.5])["j"]
        self.assertAlmostEqual(result[0],0)
        self.assertAlmostEqual(result[6],1.5)

        self.assertEqual(rig.sliders(blob,rules,[-.5],False)["j"][0],1)
        self.assertEqual(rig.sliders(blob,rules,[1.5],False)["j"][0],3)

    def test_face_instances_by_renderer_and_slot(self):
        channel=materials.head_channel
        self.assertEqual(channel("cf_Ohitomi_R",0),"white")
        self.assertEqual(channel("cf_Ohitomi_L02",0),"left")
        self.assertEqual(channel("cf_Ohitomi_R02",0),"right")
        self.assertEqual(channel("cf_O_eyeline",0),"upper")
        self.assertEqual(channel("cf_O_eyeline",1),"shadow")
        self.assertIsNone(channel("cf_O_face",2))
        self.assertIsNone(channel("cf_Ohitomi_L",1))

    def test_side_specific_offsets(self):
        f=face.Face(Obj(head=Obj(scripts=lambda s:[])),None,{"face":{"pupilX":.7,"pupilY":.4}})
        g1,scale1,left=f.eye(0)
        g2,scale2,right=f.eye(1)
        self.assertEqual(scale1,scale2)
        self.assertAlmostEqual(g1["offset"][0],-g2["offset"][0])
        self.assertAlmostEqual(left[1],right[1])
        self.assertAlmostEqual(left[0]+right[0],1-scale1[0])

    def test_wardrobe_parent_group_precedes_leaf(self):
        states=geometry.states
        self.assertIn("normal",states("clothes",5,"panst_b","n_panst_a/panst_b"))
        self.assertNotIn("normal",states("clothes",5,"upper","n_panst_b/upper"))
        self.assertNotIn("normal",states("clothes",0,"top","n_top_b/top"))
        self.assertEqual(states("clothes",3,"object","n_bot_c/object"),["second"])

    def test_collider_axis_span(self):
        def capsule(radius,height):
            props=dict(m_Radius=radius,m_Height=height,m_Direction=0,m_Bound=0,
                       m_Center=dict(x=0,y=0,z=0),_component="9")
            return dynamics.colliders(Obj(nodes=[dict(identity=["cab","8"])],
                                          scripts=lambda kinds:[(0,"DynamicBoneCollider",props)]))
        self.assertAlmostEqual(capsule(.09,.13)[0]["a"][0],.02)
        self.assertAlmostEqual(capsule(0,.17)[0]["b"][0],-.085)
        self.assertEqual(capsule(.1,.05)[0]["b"],[0,0,0])
        self.assertFalse(capsule(0,0))

    def test_bind_space_matches_baked_and_palette(self):
        from core_audit import bind_positions
        out=geometry.Buffer()
        g={"position":out.write([[0,0,0]]),"skinWeight":out.write([.75,.25,0,0]),
           "skinIndex":out.write([0,1,0,0])}
        baked={"position":out.write([[.5,0,0]])}
        identity=np.eye(4)
        move=identity.copy()
        move[3,0]=2
        transform=identity.copy()
        transform[3,1]=4
        skinned=dict(geometry=g,matrix=transform.ravel(),liveSkin=dict(matrices=[identity.ravel(),move.ravel()]))
        flat=dict(geometry=baked,matrix=transform.ravel())
        np.testing.assert_allclose(bind_positions(flat,out.data),bind_positions(skinned,out.data))
        np.testing.assert_allclose(bind_positions(skinned,out.data),[[.5,4,0]])

    def test_renderer_colour_masks_and_custom_hair(self):
        def refs(*ids):
            return [dict(m_FileID=0,m_PathID=i) for i in ids]
        component=dict(rendNormal=refs(2),rendAlpha=refs(3),rendHair=refs(4),useColor01=1,useColor03=1)
        custom=dict(rendHair=refs(2),rendAccessory=refs(5))
        tree=Obj(scripts=lambda kinds:[(0,"ChaAccessoryComponent",component),(0,"ChaCustomHairComponent",custom)])
        self.assertEqual(geometry.accessory_targets(tree),{2:37,3:8,4:16,5:64})

    def test_brow_channel_binding_uses_indices_not_prefix(self):
        names=["mayuge.mayu00_def_cl","mayuge.mayu00_def_op","mayuge.mayu01_other"]
        channels=[Obj(name=n,frameCount=1,frameIndex=i) for i,n in enumerate(names)]
        delta=Obj(index=0,vertex=Obj(x=0,y=1,z=0))
        shapes=Obj(channels=channels,vertices=[delta],shapes=[Obj(firstVertex=0,vertexCount=1)]*3)
        item=dict(geometry={},vertices=1)
        geometry.expressions(item,Obj(m_Shapes=shapes),geometry.Buffer(),dict(browPatterns=[dict(Close=0,Open=1)]))
        self.assertEqual(item["browPatterns"],[names[:2]])
        self.assertEqual([x["name"] for x in item["studioFace"]],names[:2])

    def test_dynamic_roots_match_exact_renderer_and_parent(self):
        ref=lambda i:Obj(file_id=0,path_id=i)
        renderer=Obj(m_Mesh=ref(99),m_Bones=[ref(11),ref(12)])
        component=Obj(path_id=42,type=Obj(name="SkinnedMeshRenderer"),read=lambda:renderer)
        keys=[dict(time=0,value=.25,inSlope=0,outSlope=1)]
        def script(i):
            return dict(m_Enabled=True,m_Root=dict(m_PathID=i),_component=str(i+20),
                        m_Damping=.6,m_DampingDistrib=dict(m_Curve=keys))
        tree=Obj(nodes=[dict(name="root",identity=["cab","1"],parent=-1),
                        dict(name="end",identity=["cab","2"],parent=0)],
                 components=[[component]],ids={11:0,12:1},
                 scripts=lambda kinds:[(0,"DynamicBone",script(i)) for i in (11,12)])
        parent,child=dynamics.accessory_roots(tree)
        self.assertEqual(child["parent"],parent["component"])
        self.assertEqual(child["slots"],[dict(renderer="42",mesh="99",index=1)])
        self.assertEqual(child["curves"][0],[[0,.25,0,1]])
        self.assertEqual(child["parameters"][0],.6)

    def test_foreground_card_overrides_settings(self):
        for mode,default,expected in [(2,False,True),(1,True,False),(0,True,True),(0,False,False)]:
            ch=dict(face=dict(foregroundEyes=mode),graphics=dict(foregroundEyes=default))
            self.assertEqual(materials.foreground(ch,"foregroundEyes"),expected)

    def test_clothing_controller_uses_body_joints_once(self):
        # The same asset can contain a body-bound pair and a normal accessory.
        refs=lambda rid:dict(m_Enabled=1,rendNormal=[dict(m_FileID=0,m_PathID=rid)])
        components=[(0,"ChaAccessoryClothes",dict(m_Enabled=1)),(0,"ChaAccessoryComponent",refs(20)),
                    (1,"ChaAccessoryComponent",refs(21)),(1,"ChaAccessoryClothes",dict(m_Enabled=0))]
        tree=Obj(scripts=lambda kinds:components,ids={7:0},nodes=[dict(name="finger_L")])
        self.assertEqual(geometry.body_accessories(tree),{20})
        renderer=Obj(m_Bones=[Obj(file_id=0,path_id=7)])
        bind=Obj(**{f"e{r}{c}":float(r==c) for r in range(4) for c in range(4)})
        body=Obj(names={"finger_L":0},transform=lambda name:rig.matrix([.6,1.2,0],[0,0,0,1],[1]*3))
        skin=geometry.body_palette(Obj(body=body),tree,renderer,Obj(m_BindPose=[bind]))
        self.assertEqual(skin["matrices"][0][12:15],[-.6,1.2,0])
        body.names.clear()
        self.assertIsNone(geometry.body_palette(Obj(body=body),tree,renderer,Obj(m_BindPose=[bind])))

    def test_skin_prefix_only_if_all_active_lanes_proven(self):
        out=geometry.Buffer()
        bind=Obj(**{f"e{r}{c}":float(r==c) for r in range(4) for c in range(4)})
        tree=Obj(ids={5:0},world=[np.eye(4)])
        renderer=Obj(m_Bones=[Obj(file_id=0,path_id=i) for i in (5,6)])
        def valid(i,world):
            geo=dict(skinWeight=out.write([1,0,0,0]),skinIndex=out.write([i,0,0,0]))
            return geometry.verified_prefix(tree,renderer,Obj(m_BindPose=[bind]),world,geo,out)
        self.assertTrue(valid(0,np.eye(4)))
        self.assertFalse(valid(1,np.eye(4)))
        self.assertFalse(valid(0,np.eye(4)*2))

    def test_sleeve_follows_shaped_arm_not_prefab_origin(self):
        props=dict(m_Root={"m_PathID":7},m_Enabled=1,m_Exclusions=[],m_EndOffset=dict(x=0,y=-.1,z=0),
                   m_Damping=.3,m_Elasticity=.2,m_Stiffness=.2,m_Inert=.5,m_Radius=.01,m_Force=dict(x=0,y=-.003,z=0),
                   m_Gravity=dict(x=0,y=0,z=0),m_FreezeAxis=0,m_UpdateRate=60,m_Colliders=[],_component="11")
        arm="cf_j_arm00_L"
        def pos(x,y):
            return rig.matrix([x,y,0],[0,0,0,1],[1]*3)
        tree=Obj(nodes=[dict(parent=-1,name=arm),dict(parent=0,name="pendant",identity=["cab","7"])],
                 ids={7:1},world=[pos(.1,1.4),pos(.3,1.4)],scripts=lambda kinds:[(0,"DynamicBone",props)])
        body=Obj(names={arm:0},transform=lambda key:pos(.15,1.2))
        def chain():
            p=dynamics.Strands(tree,dict(role="clothes",index=4),dict(MainAB="a",MainData="b"),np.eye(4),None,body)
            return p.map[1][0]
        profile=chain()
        self.assertEqual(profile["rootName"],"pendant")
        self.assertEqual(profile["force"],[0,-.003,0])
        for i,bone in enumerate(profile["bones"]):
            self.assertEqual(bone["driver"],arm)
            self.assertTrue(bone["localOffset"])
            np.testing.assert_allclose(bone["matrix"][12:15],[-.35,1.2-i*.1,0])
        body.names["pendant"]=1
        self.assertEqual(chain()["bones"][0]["driver"],"pendant")

    def test_virtual_tip(self):
        props=dict(m_Root={"m_PathID":7},m_Enabled=1,m_Exclusions=[],m_EndOffset=dict(x=0,y=-.025,z=0),
                   m_Damping=.3,m_Elasticity=.2,m_Stiffness=.2,m_Inert=.5,m_Radius=.01,m_Force=dict(x=0,y=0,z=0),
                   m_Gravity=dict(x=0,y=0,z=0),m_FreezeAxis=0,m_UpdateRate=60,m_Colliders=[],_component="11")
        t=Obj(nodes=[dict(parent=-1,name="root",identity=["cab","8"])],ids={7:0},world=[np.eye(4)],
              scripts=lambda kinds:[(0,"DynamicBone",props)])
        p=dynamics.Strands(t,dict(role="hair",index=1),dict(MainAB="a",MainData="b"),np.eye(4),None)
        skin={"joints":["root"]}
        p.attach(t,Obj(m_Bones=[Obj(path_id=7),Obj(path_id=7)]),skin)
        self.assertTrue(skin["dynamics"][0]["bodyCollisions"])
        bones=skin["dynamics"][0]["bones"]
        self.assertEqual([e["parent"] for e in bones],[-1,0])
        self.assertAlmostEqual(bones[1]["matrix"][13],-.025)
        self.assertEqual(len(skin["dynamicBindings"]),1)

    def test_bad_mode_rejected_without_asset_reads(self):
        with self.assertRaises(ValueError):reader.request(dict(root=".",mode="nosuch"))

    def test_float16_texture(self):
        data=np.array([[[0,.5,1,1]],[[.25,2,0,.5]]],dtype="<f2")
        image=materials.decode(Obj(m_Width=1,m_Height=2,m_TextureFormat=17,get_image_data=data.tobytes))
        self.assertEqual(image.getpixel((0,0)),(64,255,0,128))
        self.assertEqual(image.getpixel((0,1)),(0,128,255,255))


if __name__=="__main__":unittest.main()
