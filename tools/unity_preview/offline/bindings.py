"""Read static binding metadata from a single local UnityFS stream, without running scripts."""
import base64,json,sys,struct,math,os
import gc
# The generated Unity classes are all retained after import. Defer cyclic
# collection until the first packet is sent, just like the asset graph.
defer_import_gc=__name__=="__main__" and sys.argv[1:]==["--character"] and gc.isenabled()
if defer_import_gc:gc.disable()
if getattr(sys,"frozen",False) and sys.argv[1:]==["--character"]:
    from character_core.attrs_cache import templates
    import _onion_attrs
    with templates(_onion_attrs.methods):
        import UnityPy
    _onion_attrs.methods.clear()
else:
    import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

def point_bytes(rows):
    buf=bytearray()
    for x,y,z in rows:
        if not all(math.isfinite(v) and abs(v)<=50 for v in (x,y,z)):raise ValueError('position bounds')
        buf.extend(struct.pack('<fff',-x,y,z))
    return base64.b64encode(buf).decode('ascii')

def read_bundle(raw):
    if len(raw)>96<<20 or not raw.startswith(b'UnityFS\0'):raise ValueError('bundle')
    scene=UnityPy.load(raw)
    by_file={}
    for obj in scene.objects:
        by_file.setdefault(obj.assets_file.name,{})[obj.path_id]=obj
    total=0
    output=[]
    for file,objects in by_file.items():
        def local(link,kind):
            if link.file_id or link.path_id not in objects:raise ValueError('nonlocal reference')
            obj=objects[link.path_id]
            if obj.type.name!=kind:raise ValueError('object type')
            return obj.read()
        controllers=set()
        renderers={}
        for obj in objects.values():
            if obj.type.name!='MonoBehaviour':continue
            try:
                data=obj.read()
                script=local(data.m_Script,'MonoScript')
                owner=data.m_GameObject.path_id
                if not data.m_Enabled or data.m_GameObject.file_id:continue
                if (script.m_AssemblyName,script.m_Name)==('KK_AccessoryClothes.dll','ChaAccessoryClothes'):
                    controllers.add(owner)
                if (script.m_AssemblyName,script.m_Name)==('Assembly-CSharp.dll','ChaAccessoryComponent'):
                    renderers[owner]=[x['m_PathID'] for x in obj.read_typetree()['rendNormal'] if not x['m_FileID']]
            except (ValueError,KeyError,AttributeError,TypeError):continue
        for owner in sorted(controllers):
            for rid in renderers.get(owner,[]):
                if rid not in objects or objects[rid].type.name!='SkinnedMeshRenderer':continue
                renderer=objects[rid].read()
                mesh=local(renderer.m_Mesh,'Mesh')
                if not 0<len(renderer.m_Bones)==len(mesh.m_BindPose)<=256:continue
                if not 0<mesh.m_VertexData.m_VertexCount<=65536:continue
                names=[]
                for ptr in renderer.m_Bones:
                    tr=local(ptr,'Transform')
                    names.append(local(tr.m_GameObject,'GameObject').m_Name)
                if not all(0<len(n)<=128 for n in names):continue
                h=MeshHandler(mesh)
                h.process()
                if len(h.m_Vertices)!=len(h.m_Normals) or len(h.m_Vertices)!=mesh.m_VertexData.m_VertexCount:continue
                total+=len(h.m_Vertices)
                if total>65536 or len(output)>=24:raise ValueError('limit')
                # Unity to Three.js. Reflect X on both sides and serialize column-major.
                matrices=[[getattr(m,'e%d%d'%(r,c))*(-1 if (r==0)!=(c==0) else 1)
                           for c in range(4) for r in range(4)] for m in mesh.m_BindPose]
                output.append(dict(file=file,renderer=str(rid),mesh=str(renderer.m_Mesh.path_id),joints=names,
                     bind=matrices,position=point_bytes(h.m_Vertices),normal=point_bytes(h.m_Normals)))
    return output

def read_gaze(raw):
    """Read local eye controllers, including prefabs whose renderer is set on load."""
    if len(raw)>96<<20 or not raw.startswith(b'UnityFS\0'):raise ValueError('bundle')
    output=[]
    for asset in UnityPy.load(raw).assets:
        objects=asset.objects
        renderers={}
        for obj in objects.values():
            if obj.type.name not in ('SkinnedMeshRenderer','MeshRenderer'):continue
            owner=obj.read().m_GameObject
            if not owner.file_id:renderers.setdefault(owner.path_id,[]).append(obj.path_id)
        for obj in objects.values():
            if obj.type.name!='MonoBehaviour':continue
            try:
                component=obj.read()
                ptr=component.m_Script
                if not component.m_Enabled or ptr.file_id or component.m_GameObject.file_id:continue
                script=objects[ptr.path_id]
                if script.type.name!='MonoScript':continue
                cls=script.read()
                if (cls.m_AssemblyName,cls.m_Name)!=('Assembly-CSharp.dll','EyeLookMaterialControll'):continue
                data=obj.read_typetree()
                candidates=renderers.get(component.m_GameObject.path_id,[])
                ref=data['_renderer']
                if ref['m_FileID'] or len(candidates)!=1 or ref['m_PathID'] not in (0,candidates[0]):continue
                side=data['eyeLR']
                if side not in (0,1):continue
                textures={t['texName']:bool(t['isYure']) for t in data['texStates']
                          if t['texName'] in ('_MainTex','_overtex1','_overtex2')}
                if '_MainTex' not in textures:continue
                values={key:data[key] for key in ('InsideWait','OutsideWait','UpWait','DownWait',
                         'InsideLimit','OutsideLimit','UpLimit','DownLimit','power')}
                if not all(math.isfinite(v) and abs(v)<=10000 for v in values.values()):continue
                if not 0<values['power']<=.1:continue
                output.append(dict(file=asset.name,renderer=str(candidates[0]),side=side,textures=textures,**values))
                if len(output)>128:raise OverflowError('too many eye controllers')
            except (ValueError,KeyError,AttributeError,TypeError):continue
    return output

class RootLimit(ValueError):
    pass


def selected_transforms(scene, names):
    # Use prefab object IDs from the bundle itself. Repeated leaf bone names
    # are common in hair packs and are not unique identifiers.
    if not isinstance(names,list) or not 0<len(names)<=512:return set()
    wanted={name.casefold() for name in names if isinstance(name,str) and 0<len(name)<=512}
    result=set()
    for path,ptr in scene.container.items():
        leaf=path.rsplit('/',1)[-1].casefold()
        if not leaf.endswith('.prefab') or leaf[:-7] not in wanted:continue
        if ptr.type.name!='GameObject':continue
        go=ptr.read()
        for component in go.m_Component:
            tr=component.component
            if tr.file_id or not tr.path_id or tr.type.name!='Transform':continue
            result.add((tr.assetsfile.name,tr.path_id))
    return result


def in_prefab(file,objects,tr,selected):
    for _ in range(128):
        if (file,tr.path_id) in selected:return True
        parent=tr.read().m_Father
        if parent.file_id or not parent.path_id:return False
        tr=objects.get(parent.path_id)
        if not tr or tr.type.name!='Transform':return False
    return False


def read_roots(raw, prefabs=None):
    """Resolve accessory component IDs to actual root transforms, in the same CAB."""
    if len(raw)>96<<20 or not raw.startswith(b'UnityFS\0'):raise ValueError('bundle')
    scene=UnityPy.load(raw)
    try:
        return collect_roots(scene)
    except RootLimit:
        selected=selected_transforms(scene,prefabs)
        if not selected:raise
        return collect_roots(scene,selected)


def collect_roots(scene,selected=None):
    by_file={}
    for obj in scene.objects:
        by_file.setdefault(obj.assets_file.name,{})[obj.path_id]=obj
    output=[]
    for file,objects in by_file.items():
        scripts={o.path_id for o in objects.values() if o.type.name=='MonoScript'
                 and o.read().m_ClassName=='DynamicBone'}
        if not scripts:continue
        roots={}
        pending=[]
        for obj in objects.values():
            if obj.type.name!='MonoBehaviour':continue
            try:
                data=obj.read_typetree()
                if data['m_Script']['m_FileID'] or data['m_Script']['m_PathID'] not in scripts:continue
                ptr=data['m_Root']
                if ptr['m_FileID'] or not ptr['m_PathID']:continue
                tr=objects[ptr['m_PathID']]
                if tr.type.name!='Transform':continue
                if selected is not None and not in_prefab(file,objects,tr,selected):continue
                go=tr.read().m_GameObject
                if go.file_id or objects[go.path_id].type.name!='GameObject':continue
                name=objects[go.path_id].read().m_Name
                if not 0<len(name)<=256:continue
                curves={}
                for i,key in enumerate(('Damping','Elasticity','Stiffness','Inert','Radius')):
                    values=data.get('m_'+key+'Distrib',{}).get('m_Curve',[])
                    if 0<len(values)<=128:
                        points=[[v[k] for k in ('time','value','inSlope','outSlope')] for v in values]
                        if all(math.isfinite(x) for point in points for x in point):curves[i]=points
                row=dict(file=file,component=str(obj.path_id),name=name,curves=curves)
                params=[data.get('m_'+key,0) for key in ('Damping','Elasticity','Stiffness','Inert','Radius')]
                if all(math.isfinite(x) and 0<=x<=1 for x in params):row['parameters']=params
                output.append(row)
                if data.get('m_Enabled'):
                    roots[tr.path_id]=row['component'] if tr.path_id not in roots else None
                    pending.append((tr,row,data))
            except (AttributeError,KeyError,ValueError,TypeError,IndexError):
                continue
            if len(output)>1024:raise RootLimit('component limit')
        # A nested DynamicBone can be flattened into the parent's joint
        # palette by the reader. Identify it by transform ID, never by order.
        palettes={}
        for obj in objects.values():
            if obj.type.name!='SkinnedMeshRenderer':continue
            mesh=obj.read()
            if mesh.m_Mesh.file_id or len(mesh.m_Bones)>4096:continue
            for index,ptr in enumerate(mesh.m_Bones):
                if ptr.path_id in roots and not ptr.file_id:
                    palettes.setdefault(ptr.path_id,[]).append(dict(renderer=str(obj.path_id),
                        mesh=str(mesh.m_Mesh.path_id),index=index))
        for tr,row,data in pending:
            if not roots.get(tr.path_id) or tr.path_id not in palettes:continue
            ptr=tr.read().m_Father
            for _ in range(64):
                if ptr.file_id or not ptr.path_id or ptr.path_id not in objects:break
                if ptr.path_id in roots:
                    if roots[ptr.path_id] and not data.get('m_Exclusions') and not data.get('m_notRolls'):
                        if 'parameters' in row:
                            row.update(parent=roots[ptr.path_id],slots=palettes[tr.path_id][:64],
                                       axis=data.get('m_FreezeAxis',0))
                    break
                parent=objects[ptr.path_id]
                if parent.type.name!='Transform':break
                ptr=parent.read().m_Father
    return output

def read_mask(raw,name):
    if len(raw)>96<<20 or not raw.startswith(b'UnityFS\0'):raise ValueError('bundle')
    scene=UnityPy.load(raw)
    found=[o for o in scene.objects if o.type.name=='Texture2D' and o.peek_name()
           and o.peek_name().casefold()==name.casefold()]
    if len(found)!=1:raise ValueError('missing or ambiguous mask')
    tex=found[0].read()
    if not (0<tex.m_Width<=8192 and 0<tex.m_Height<=8192 and tex.m_Width*tex.m_Height<=32<<20):
        raise ValueError('mask size')
    if tex.m_StreamData and tex.m_StreamData.path:raise ValueError('external texture')
    # Decode only the supported Windows mask formats. UnityPy.export also
    # imports a native audio backend, which is absent in the read-only helper.
    from PIL import Image
    formats={3:('RGB','raw','RGB'),4:('RGBA','raw','RGBA'),5:('RGBA','raw','ARGB'),
             10:('RGBA','bcn',1),12:('RGBA','bcn',3),14:('RGBA','raw','BGRA'),25:('RGBA','bcn',7)}
    mode,codec,layout=formats[tex.m_TextureFormat]
    image=Image.frombytes(mode,(tex.m_Width,tex.m_Height),tex.image_data,codec,layout)
    image.transpose(Image.Transpose.FLIP_TOP_BOTTOM).save(sys.stdout.buffer,format='PNG')

if __name__=='__main__':
    if sys.argv[1:]==['--character']:
        if not getattr(sys,'frozen',False):
            from pathlib import Path
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        from character_core.reader import main
        main(restore_gc=defer_import_gc)
        sys.exit(0)
    if sys.argv[1:]==['--motion']:
        if not getattr(sys,'frozen',False):
            from pathlib import Path
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        from motion_reader import main
        main()
        sys.exit(0)
    raw=sys.stdin.buffer.read((96<<20)+1)
    if len(sys.argv)==3 and sys.argv[1]=='--mask':
        read_mask(raw,sys.argv[2])
        sys.exit(0)
    if sys.argv[1:]==['--gaze']:result=read_gaze(raw)
    elif sys.argv[1:]==['--roots']:
        selected=os.environ.get('ONION_SELECTED_PREFABS','')
        result=read_roots(raw,json.loads(selected) if 0<len(selected)<=16384 else None)
    else:result=read_bundle(raw)
    print(json.dumps(result,allow_nan=False,separators=(',',':')))
