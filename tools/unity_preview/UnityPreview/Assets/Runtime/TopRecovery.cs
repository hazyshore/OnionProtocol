using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Collections.Generic;
using UnityEngine;
using Obj=UnityEngine.Object;

#pragma warning disable 0649
[Serializable] internal class RecoveryJoint {public string name;public int index;}
[Serializable] internal class RecoveryEdit {
    public string name,property;
    public int index,map;
    public bool linear;
    public float scalar;
    public float[] tint,offset,scale;
}
[Serializable] internal class TopRecovery {public int slot;public float[] colors;public RecoveryJoint[] joints;public RecoveryEdit[] edits;}
#pragma warning restore 0649

// Bounded reader for the stock ChaListData string table. No object
// deserialization, extensions, paths from cards or general MessagePack types.
internal sealed class TopTable {
    readonly byte[] data;
    int cursor;
    public TopTable(byte[] bytes){data=bytes;}
    int Byte(){if(cursor>=data.Length)throw new EndOfStreamException();return data[cursor++];}
    int Word()=>Byte()*256+Byte();
    int Number(){
        int tag=Byte();
        if(tag<128)return tag;
        switch(tag){
            case 0xcc:return Byte();
            case 0xcd:return Word();
            case 0xce:case 0xd2:return checked(Word()*65536+Word());
            default:throw new InvalidDataException("Expected positive table key");
        }
    }
    int Size(bool map){
        int tag=Byte();
        if((tag&240)==(map?128:144))return tag&15;
        if(tag==(map?222:220))return Word();
        throw new InvalidDataException("Unexpected table shape");
    }
    string Text(){
        int tag=Byte();
        int n=(tag&224)==160?tag&31:tag==217?Byte():tag==218?Word():-1;
        if(n<0||n>4096||cursor>data.Length-n)throw new InvalidDataException("Unexpected table text");
        string s=Encoding.UTF8.GetString(data,cursor,n);cursor+=n;return s;
    }
    string[] Row(){
        int n=Size(false);
        if(n>128)throw new InvalidDataException("Too many fields");
        var fields=new string[n];
        for(int i=0;i<n;i++)fields[i]=Text();
        return fields;
    }
    public Dictionary<string,string> Find(int slot){
        int fields=Size(true),category=-1;
        string[] keys=null,values=null;
        for(int i=0;i<fields;i++){
            switch(Text()){
                case "mark":case "filePath":Text();break;
                case "categoryNo":category=Number();break;
                case "distributionNo":Number();break;
                case "lstKey":keys=Row();break;
                case "dictList":
                    int count=Size(true);
                    if(count>4096)throw new InvalidDataException("Oversized table");
                    for(int j=0;j<count;j++){
                        int id=Number();var row=Row();
                        if(id==slot)values=row;
                    }
                    break;
                default:throw new InvalidDataException("Unrecognized list field");
            }
        }
        if(category!=105||keys==null||values==null||values.Length!=keys.Length)throw new InvalidDataException("No stock top entry");
        var result=keys.Zip(values,(k,v)=>new {k,v}).ToDictionary(x=>x.k,x=>x.v);
        if(result["ID"]!=slot.ToString()||result["MainAB"]!="chara/co_top_00.unity3d")throw new InvalidDataException("Wrong wardrobe entry");
        return result;
    }
}

internal sealed partial class NativeWardrobe {
    readonly List<Obj> extras=new List<Obj>();
    readonly Dictionary<string,Texture> stockMasks=new Dictionary<string,Texture>();
    readonly List<(SkinnedMeshRenderer src,SkinnedMeshRenderer view,Texture map,bool alpha)> recovered=new List<(SkinnedMeshRenderer,SkinnedMeshRenderer,Texture,bool)>();
    public int RecoveredCount=>recovered.Count;
    public readonly HashSet<int> AppliedTopEdits=new HashSet<int>();
    void ApplyTopEdits(Actor actor,Material native,Material aligned,ref Texture main){
        var rows=actor.data.recovery.edits;
        if(rows==null)return;
        var name=native.name.Replace(" (Instance)","").Trim();
        foreach(var e in rows){
            if(e.name!=name||!native.HasProperty(e.property))continue;
            switch(e.property){
            case "_MainTex":case "_DetailMask":case "_NormalMap":case "_LineMask":
                string target=e.property=="_DetailMask"?"_Detail":e.property=="_NormalMap"?"_NormalTex":e.property=="_LineMask"?"_Lines":"_MainTex";
                if(e.map>=0){
                    var image=actor.Map(e.map);
                    if(!image)continue;
                    if(target=="_MainTex"){
                        main=actor.Albedo(e.map,e.linear);
                        native.SetTexture(e.property,main);
                        aligned.SetFloat("_LinearMain",e.linear?1:0);
                    }else native.SetTexture(e.property,image);
                    aligned.SetTexture(target,image);
                    if(target=="_NormalTex"){
                        var maps=aligned.GetVector("_Maps");maps.z=1;maps.w=1;aligned.SetVector("_Maps",maps);
                    }
                }else if(e.scale?.Length!=2&&e.offset?.Length!=2)continue;
                if(e.scale?.Length==2){
                    var st=new Vector2(e.scale[0],e.scale[1]);
                    native.SetTextureScale(e.property,st);aligned.SetTextureScale(target,st);
                }
                if(e.offset?.Length==2){
                    var uv=new Vector2(e.offset[0],e.offset[1]);
                    native.SetTextureOffset(e.property,uv);aligned.SetTextureOffset(target,uv);
                }
                break;
            case "_Color":case "_ShadowColor":case "_SpecularColor":
                if(e.tint?.Length!=4)continue;
                var color=new Color(e.tint[0],e.tint[1],e.tint[2],e.tint[3]);
                native.SetColor(e.property,color);
                if(e.property=="_SpecularColor"){
                    color.a=aligned.GetVector("_ClothSpec").w;
                    aligned.SetVector("_ClothSpec",color);
                }else aligned.SetColor(e.property,color);
                break;
            case "_rimpower":case "_rimV":case "_SpecularPower":case "_Cutoff":
                native.SetFloat(e.property,e.scalar);
                if(e.property=="_Cutoff")aligned.SetFloat("_Cut",Mathf.Clamp01(e.scalar));
                if(e.property=="_SpecularPower"){
                    var spec=aligned.GetVector("_ClothSpec");spec.w=e.scalar;aligned.SetVector("_ClothSpec",spec);
                }
                break;
            default:continue;
            }
            AppliedTopEdits.Add(e.index);
        }
    }
    public void ShowRecovered(Actor actor,bool visible){
        foreach(var layer in recovered)layer.view.enabled=visible;
        foreach(var target in actor.parts){
            if(!target.name.StartsWith("o_body_")&&!target.name.StartsWith("o_bra_"))continue;
            foreach(var m in target.sharedMaterials)if(m.HasProperty("_OpCoverage"))m.SetFloat("_OpCoverage",visible?1:0);
        }
    }
    public bool Recovered{get;private set;}
    T Own<T>(T value)where T:Obj {extras.Add(value);return value;}
    static T Entry<T>(Package p,string name)where T:Obj{
        if(p==null||string.IsNullOrEmpty(name)||name=="0")return null;
        var file=p.names.FirstOrDefault(n=>string.Equals(Path.GetFileNameWithoutExtension(n),name,StringComparison.OrdinalIgnoreCase));
        return file==null?null:p.bundle.LoadAsset<T>(file);
    }
    void RecoverTop(Actor actor,string root,Material dye){
        var request=actor.data.recovery;
        var table=Entry<TextAsset>(Lease(Path.Combine(root,"abdata/list/characustom/00.unity3d")),"co_top_00");
        if(!table||table.bytes.Length>4<<20)throw new InvalidDataException("Missing stock list");
        var row=new TopTable(table.bytes).Find(request.slot);
        var pack=Lease(Path.Combine(root,"abdata/chara/co_top_00.unity3d"));
        var prefab=Entry<GameObject>(pack,row["MainData"]);
        var main=Entry<Texture2D>(pack,row["MainTex"]);
        var mask=Entry<Texture2D>(pack,row["ColorMaskTex"]);
        if(!prefab||!main||!mask||request.colors.Length!=9)throw new InvalidDataException("Missing top resources");
        // An outfit may be a dress with a skirt, a detachable collar and
        // alpha embroidery. Never mix the alternate "b" clothing state into it.
        var layers=prefab.GetComponentsInChildren<SkinnedMeshRenderer>(true)
            .Where(r=>r.transform.parent&&r.enabled&&r.gameObject.activeSelf&&
                (r.transform.parent.name=="n_top_a"||r.transform.parent.name=="n_bot_a"||
                 r.transform.parent.name=="N_sode_01")).ToArray();
        if(layers.Length>32||!layers.Any(r=>r.transform.parent.name=="n_top_a"))
            throw new InvalidDataException("Unsupported top layers");
        var indices=request.joints.ToDictionary(x=>x.name,x=>x.index);
        foreach(var source in layers){
            var skin=source.sharedMesh;
            if(!skin||!skin.isReadable||skin.vertexCount>150000||skin.subMeshCount!=1||
                source.sharedMaterials.Length!=1||!source.sharedMaterial||!source.sharedMaterial.shader||
                !source.sharedMaterial.shader.isSupported||
                (source.sharedMaterial.shader.name!="Koikano/main_clothes_opaque"&&
                 source.sharedMaterial.shader.name!="Koikano/main_clothes_alpha"))
                throw new InvalidDataException("Unsupported top layer "+source.name);
            if(source.bones.Length!=skin.bindposeCount||source.bones.Any(b=>!b||!indices.ContainsKey(b.name)))
                throw new InvalidDataException("Missing sleeve joints "+source.name);
        }
        var anchors=new Dictionary<string,Transform>();
        Transform Anchor(Transform bone){
            if(!anchors.TryGetValue(bone.name,out var child)){
                child=new GameObject("Anchor "+bone.name).transform;
                child.SetParent(actor.Joint(indices[bone.name]),false);
                child.localRotation=Quaternion.Euler(0,180,0);
                anchors.Add(bone.name,child);
            }
            return child;
        }
        var mixer=Own(new Material(Resources.Load<Shader>("TopPalette")));
        for(int i=0;i<3;i++){
            var c=request.colors;
            mixer.SetVector("_Dye"+i,new Vector4(c[i*3],c[i*3+1],c[i*3+2],1));
        }
        RenderTexture Paint(Texture src,Material op){
            var rt=Own(new RenderTexture(Math.Min(src.width,2048),Math.Min(src.height,2048),0,RenderTextureFormat.ARGB32){useMipMap=true,autoGenerateMips=true});
            if(!rt.Create())throw new InvalidDataException("Top texture allocation failed");
            var old=RenderTexture.active;
            try{Graphics.Blit(src,rt,op);}finally{RenderTexture.active=old;}
            return rt;
        }
        var colours=new Dictionary<Texture,(RenderTexture raw,RenderTexture toned)>();
        foreach(var source in layers){
            var alpha=source.sharedMaterial.shader.name.EndsWith("_alpha",StringComparison.Ordinal);
            var image=main;var channels=mask;
            if(alpha&&row.TryGetValue("MainTex03",out var extra)&&row.TryGetValue("ColorMask03Tex",out var extraMask)){
                var layer=Entry<Texture2D>(pack,extra);var layerMask=Entry<Texture2D>(pack,extraMask);
                if(layer&&layerMask){image=layer;channels=layerMask;}
            }
            if(!colours.TryGetValue(image,out var palette)){
                mixer.SetTexture("_Channels",channels);
                var raw=Paint(image,mixer);
                palette=(raw,Paint(raw,dye));colours.Add(image,palette);
            }
            var mat=Own(new Material(source.sharedMaterial){name=source.sharedMaterial.name});
            mat.SetTexture("_MainTex",palette.toned);
            if(mat.HasProperty("_Color"))mat.SetColor("_Color",Color.white);
            var node=new GameObject("Recovered "+source.name);
            node.transform.SetParent(actor.Group("clothes",0,true).transform,false);
            var output=node.AddComponent<SkinnedMeshRenderer>();
            output.bones=source.bones.Select(Anchor).ToArray();output.rootBone=actor.root.transform;
            output.sharedMesh=source.sharedMesh;output.sharedMaterial=mat;
            output.quality=SkinQuality.Bone4;output.updateWhenOffscreen=true;
            output.localBounds=new Bounds(actor.center,Vector3.one*6);
            var original=mat;
            var sharedShader=actor.parts[0].sharedMaterial.shader;
            if(sharedShader.name=="Onion/AlignedToon"){
                original=Own(new Material(sharedShader){name=mat.name});
                original.SetTexture("_MainTex",palette.raw);
                original.SetFloat("_Kind",4);original.SetFloat("_Cut",alpha?.015f:.38f);
                original.SetVector("_Cloth",new Vector4(0,1,1,1));
                original.SetVector("_Band",new Vector4(.116f,1,.6f,.116f));
                original.SetVector("_Flags",new Vector4(0,1,0,alpha?1:0));
                original.SetColor("_ShadowColor",new Color(.82f,.84f,.94f));
                if(alpha){original.renderQueue=3000;original.SetInt("_ZWrite",0);original.SetFloat("_Offset",-1);}
                foreach(var field in new[]{"_DetailMask","_LineMask"}){
                    if(mat.HasProperty(field)&&mat.GetTexture(field))
                        original.SetTexture(field=="_LineMask"?"_Lines":"_Detail",mat.GetTexture(field));
                }
            }
            Texture rawMain=palette.raw;
            if(original!=mat)ApplyTopEdits(actor,mat,original,ref rawMain);
            var toned=rawMain==palette.raw?palette.toned:Paint(rawMain,dye);
            pairs.Add(new Pair{renderer=output,original=original,stock=mat,raw=rawMain,adjusted=toned,recovered=true});
            extras.Remove(mat);
            recovered.Add((source,output,palette.raw,alpha));
        }
        Recovered=true;
        Debug.Log($"TOP recovered slot={request.slot} asset={row["MainData"]} layers={layers.Length} bones={anchors.Count}");
        foreach(var item in new[]{("body","OverBodyMask"),("bra","OverBraMask")}){
            var file="chara/mt_mask_"+item.Item1+"_00.unity3d";
            if(!row.TryGetValue(item.Item2+"AB",out string locator)||locator!=file)continue;
            var texture=Entry<Texture2D>(Lease(Path.Combine(root,"abdata",file)),row[item.Item2]);
            if(!texture)continue;
            stockMasks[item.Item1]=texture;
            foreach(var r in actor.root.GetComponentsInChildren<SkinnedMeshRenderer>(true)){
                if(!r.name.StartsWith("o_"+item.Item1+"_",StringComparison.Ordinal))continue;
                foreach(var target in r.sharedMaterials){
                    if(!target.HasProperty("_Mask"))continue;
                    target.SetTexture("_Mask",texture);
                    target.SetVector("_Channels",new Vector4(1,0,0,0));
                }
            }
        }
    }
}
