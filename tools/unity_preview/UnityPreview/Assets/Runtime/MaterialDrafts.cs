using System;
using System.IO;
using System.Collections.Generic;
using UnityEngine;
using Obj=UnityEngine.Object;

internal sealed partial class Actor {
    [Serializable] class FieldEdit {
        public string kind,property,shader;
        public int queue,image;
        public float[] value,scale,offset;
    }
    [Serializable] class Draft {public int part,slot;public string instance;public Surface data;public FieldEdit[] fields;}
    [Serializable] class Drafts {public Draft[] entries;public string[] png;}
    readonly List<Obj> draftResources=new List<Obj>();
    readonly Dictionary<int,Material[]> originals=new Dictionary<int,Material[]>();
    internal bool garmentBlendDraft;
    // Preserve the active native program when all edits are properties of
    // that program. Atlas changes and paired coverage passes use the existing
    // aligned draft path. Never change the shared original material.
    Material NativeDraft(Material source,Surface s,FieldEdit[] fields,List<Texture2D> images){
        if(fields==null||fields.Length==0||!source||s.eye!=0||s.portrait?.contour==true||
           s.portrait?.cutout==true||s.replacement?.restoreAlpha==true||
           source.shader.name.StartsWith("Onion/"))return null;
        foreach(var e in fields){
            if(e==null||string.IsNullOrEmpty(e.property)||e.property.Length>160)return null;
            if(e.kind=="texture"&&s.kind==2&&!s.face&&source.shader.name=="KKUTS"){
                // Only independent ME layers can be changed without rebuilding
                // the composited body atlas and its garment coverage.
                switch(e.property){
                    case "_overtex1":case "_overtex2":case "_overtex3":
                    case "_Set_HighColorMask":case "_Outline_Sampler":
                    case "_LineMask":case "_DetailMask":
                        if(!source.HasProperty(e.property)||e.image>=images.Count||e.image< -2)return null;
                        continue;
                }
            }
            if(e.value==null)return null;
            if(e.kind=="keyword"){
                if(!source.shader.keywordSpace.FindKeyword(e.property).isValid||e.value.Length!=1)return null;
                continue;
            }
            int i=source.shader.FindPropertyIndex(e.property);
            if(i<0)return null;
            var t=source.shader.GetPropertyType(i);
            if(e.kind=="color"&&e.value.Length==4&&t==UnityEngine.Rendering.ShaderPropertyType.Color)continue;
            if(e.kind=="float"&&e.value.Length==1&&(t==UnityEngine.Rendering.ShaderPropertyType.Float||t==UnityEngine.Rendering.ShaderPropertyType.Range))continue;
            return null;
        }
        var m=new Material(source);
        draftResources.Add(m);
        foreach(var e in fields){
            var v=e.value;
            if(e.kind=="texture"){
                if(e.image==-2)m.SetTexture(e.property,null);
                else if(e.image>=0)m.SetTexture(e.property,DraftTexture(images[e.image],e.property.StartsWith("_overtex",StringComparison.Ordinal)));
                if(e.scale?.Length==2)m.SetTextureScale(e.property,new Vector2(e.scale[0],e.scale[1]));
                if(e.offset?.Length==2)m.SetTextureOffset(e.property,new Vector2(e.offset[0],e.offset[1]));
            }else if(e.kind=="color")m.SetColor(e.property,new Color(v[0],v[1],v[2],v[3]));
            else if(e.kind=="float")m.SetFloat(e.property,v[0]);
            else if(v[0]>0)m.EnableKeyword(e.property);
            else m.DisableKeyword(e.property);
        }
        return m;
    }
    Texture2D DraftTexture(Texture2D map,bool colour){
        if(!colour||QualitySettings.activeColorSpace!=ColorSpace.Linear)return map;
        var copy=new Texture2D(map.width,map.height,map.format,map.mipmapCount>1,false);
        draftResources.Add(copy);
        copy.Apply(false,true);
        Graphics.CopyTexture(map,copy);
        return copy;
    }
    public void ClearDrafts(){
        foreach(var v in azOffsets.Values)if(v.mat){
            v.mat.mainTextureOffset=v.uv;
            v.mat.SetTextureOffset("_overtex1",v.first);
            v.mat.SetTextureOffset("_overtex2",v.second);
        }
        azOffsets.Clear();
        azBlendDraft=garmentBlendDraft=false;
        lastEye=null;
        foreach(var pair in originals)if(parts[pair.Key])parts[pair.Key].sharedMaterials=pair.Value;
        originals.Clear();
        foreach(var item in draftResources)if(item)Obj.Destroy(item);
        draftResources.Clear();
    }
    // A complete snapshot is applied to the original slots, so compare,
    // undo and a change of shader never accumulate prior adjustments.
    public void ApplyDrafts(string path){
        ClearDrafts();
        var edits=JsonUtility.FromJson<Drafts>(File.ReadAllText(path));
        if(edits.entries==null||edits.entries.Length>8192)throw new InvalidDataException("Invalid material list");
        var images=new List<Texture2D>();
        long total=0;
        foreach(string png in edits.png??Array.Empty<string>()){
            byte[] bytes=Convert.FromBase64String(png);
            int Size(int i)=>(bytes[i]<<24)|(bytes[i+1]<<16)|(bytes[i+2]<<8)|bytes[i+3];
            if(bytes.Length<24||bytes.Length>16<<20||Size(0)!=unchecked((int)0x89504e47)||Size(4)!=0x0d0a1a0a)
                throw new InvalidDataException("Invalid PNG");
            int w=Size(16),h=Size(20);
            total+=(long)w*h;
            if(w<1||h<1||w>8192||h>8192||(long)w*h>33554432||total>67108864)
                throw new InvalidDataException("Texture limit");
            var tex=new Texture2D(2,2,TextureFormat.RGBA32,true,true);
            draftResources.Add(tex);
            if(!ImageConversion.LoadImage(tex,bytes,true))throw new InvalidDataException("Texture decode failed");
            images.Add(tex);
        }
        foreach(var edit in edits.entries){
            if(edit.part<0||edit.part>=data.meshes.Length)continue;
            var part=data.meshes[edit.part];
            if(data.rig?.Length>0&&edit.instance!=part.instance)throw new InvalidDataException("Renderer instance changed");
            int slot=edit.slot;
            if(slot<0||slot>=part.groups.Length)continue;
            var renderer=parts[edit.part];
            var mats=renderer.sharedMaterials;
            if(!originals.ContainsKey(edit.part))originals[edit.part]=renderer.sharedMaterials;
            int id=part.groups[slot].material;
            var src=data.materials[id];var s=edit.data;var a=s.aligned;var old=src.aligned;
            var original=originals[edit.part][slot];
            var direct=ProfileDraft(original,src,s,edit.fields,images)??NativeDraft(original,src,edit.fields,images);
            if(!direct&&s.replacement!=null&&(part.role=="clothes"||part.role=="clothesPart")){
                direct=wardrobe?.SwapDraft(this,original,src,s);
                if(direct){
                    draftResources.Add(direct);
                    if(s.blend&&direct.renderQueue>2500)garmentBlendDraft=true;
                }
            }
            if(direct){
                mats[slot]=direct;
                renderer.sharedMaterials=mats;
                continue;
            }
            if(a==null||old==null)continue;
            var changes=new Dictionary<string,Texture2D>();
            int Bind(string name,int image,int existing){
                if(image==-2)return -1;
                if(image>=0&&image<images.Count)changes[name]=images[image];
                return existing;
            }
            s.eye=src.eye;s.name=src.name;
            if(s.eye!=0)s.draw=src.draw;
            s.main=Bind("_MainTex",s.main,src.main);
            if(!changes.ContainsKey("_MainTex"))a.linearMain=old.linearMain;
            s.detail=Bind("_Detail",s.detail,src.detail);
            s.mask=Bind("_Mask",s.mask,src.mask);
            s.under=Bind("_Under",s.under,src.under);
            s.over=Bind("_Over",s.over,src.over);
            s.gradient=Bind("_Gradient",s.gradient,src.gradient);
            s.gloss=Bind("_Gloss",s.gloss,src.gloss);
            s.glintA=Bind("_GlintA",s.glintA,src.glintA);
            s.glintB=Bind("_GlintB",s.glintB,src.glintB);
            a.ramp=Bind("_Ramp",a.ramp,old.ramp);
            a.trimRamp=Bind("_TrimRamp",a.trimRamp,old.trimRamp);
            a.normal=Bind("_NormalTex",a.normal,old.normal);
            a.lines=Bind("_Lines",a.lines,old.lines);
            a.dye=Bind("_DyeTex",a.dye,old.dye);
            a.emissionMap=Bind("_EmitTex",a.emissionMap,old.emissionMap);
            a.capture=Bind("_MatCap",a.capture,old.capture);
            a.captureMask=Bind("_MatCapMask",a.captureMask,old.maskedCapture?old.captureMask:-1);
            if(a.highMaps?.Length==2){
                bool inherited=old.highMaps?.Length==2;
                a.highMaps[0]=Bind("_HighMap",a.highMaps[0],inherited&&a.highST!=null?old.highMaps[0]:-1);
                a.highMaps[1]=Bind("_HighMask",a.highMaps[1],inherited&&a.highMaskST!=null?old.highMaps[1]:-1);
            }
            var material=MakeMaterial(s,surfaces[id].shader,true);
            foreach(var change in changes)material.SetTexture(change.Key,change.Value);
            mats[slot]=material;
            renderer.sharedMaterials=mats;
        }
        Debug.Log("DRAFT slots="+edits.entries.Length+" textures="+images.Count);
    }
}
