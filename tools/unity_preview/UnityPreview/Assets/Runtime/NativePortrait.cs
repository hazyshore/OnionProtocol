using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.Rendering;
using Obj=UnityEngine.Object;

// Keep the iris and sclera paired. Never replace only one half of the stencil.
internal sealed class NativePortrait:IDisposable {
    sealed class Slot {
        public Renderer view;
        public int index,bit,inkPass=-1;
        public int eye;
        public Material original,native,coverage,fringe,faceDepth,faceEdge;
        public Part part;
        public Surface surface;
    }
    readonly List<Slot> slots=new List<Slot>();
    readonly List<Obj> owned=new List<Obj>();
    public int Hair=>slots.Count(s=>s.bit==1);
    public int Face=>slots.Count(s=>s.bit==2);
    public int Eyes=>slots.Count(s=>s.bit==4);
    public int Wanted{get;private set;}
    public int Mode{get;private set;}
    Material eyelidMask;
    CommandBuffer coverageCommands,contourCommands,depthCommands;
    readonly List<Slot> contours=new List<Slot>();
    readonly List<Slot> solidFaces=new List<Slot>();
    readonly List<Material> materials=new List<Material>();
    bool Bound(Slot slot){
        if(!slot.view||!slot.view.enabled||!slot.view.gameObject.activeInHierarchy)return false;
        slot.view.GetSharedMaterials(materials);
        return slot.index<materials.Count&&materials[slot.index]==slot.native;
    }
    // Native face shaders may be tagged TransparentCutout. The Opaque replacement
    // camera otherwise sees teeth, tongue and neck through the skin.
    public CommandBuffer FaceDepth(){
        if(solidFaces.Count==0)return null;
        depthCommands??=new CommandBuffer{name="Native face contact depth"};
        depthCommands.Clear();
        foreach(var s in solidFaces)if(Bound(s))
            depthCommands.DrawRenderer(s.view,s.faceDepth,s.index,0);
        return depthCommands;
    }
    void AddSolidFace(Slot slot){
        var s=slot.surface;
        var m=slot.native;
        if(!s.face||slot.bit!=2||s.blend||!s.depthWrite||s.opacity!=1||s.mask>=0||
           s.draw==null||s.draw.zTest!=4||s.draw.comp!=8||s.draw.write!=0||s.draw.cull!=0||
           (m.shader.name!="Shader Forge/main_skin"&&m.shader.name!="xukmi/SkinPlus"&&m.shader.name!="KKUTS")||!m.mainTexture||
           s.portrait.maps?.Any(x=>x.name=="_AlphaMask")==true)return;
        var depth=Resources.Load<Shader>("SurfaceDepth");
        if(!depth||!depth.isSupported)return;
        slot.faceDepth=Keep(new Material(depth){mainTexture=m.mainTexture,mainTextureScale=m.mainTextureScale,mainTextureOffset=m.mainTextureOffset});
        slot.faceDepth.SetFloat("_Cut",s.cutoff);
        slot.faceDepth.SetFloat("_OpSolidFace",1);
        solidFaces.Add(slot);
    }
    public CommandBuffer OpaqueSupport(Texture contactDepth){
        if(contours.Count==0)return null;
        contourCommands??=new CommandBuffer{name="Portrait coverage and contours"};
        contourCommands.Clear();
        foreach(var slot in contours){
            if(!Bound(slot))continue;
            if(slot.faceEdge&&contactDepth){
                slot.faceEdge.SetTexture("_ContactDepth",contactDepth);
                contourCommands.DrawRenderer(slot.view,slot.faceEdge,slot.index,0);
            }else if(slot.inkPass>=0)contourCommands.DrawRenderer(slot.view,slot.original,slot.index,slot.inkPass);
            else contourCommands.DrawRenderer(slot.view,slot.coverage,slot.index,0);
        }
        return contourCommands;
    }
    public bool NeedsMask=>eyelidMask&&(Mode&4)!=0;
    public void SetIris(Texture t){if(eyelidMask)eyelidMask.SetTexture("_Iris",t);}
    bool completeEyes;
    public int Available=>(Hair>0?1:0)|(Face>0?2:0)|(completeEyes?4:0);
    public Vector3 Center{get;private set;}
    T Keep<T>(T value)where T:Obj{owned.Add(value);return value;}
    static Color RGB(float[] v)=>new Color(v[0],v[1],v[2],1);
    static void ColorOf(Material m,string property,Color v){
        if(m.HasProperty(property))m.SetColor(property,v);
    }
    static void SetMap(Material m,string key,Texture t){
        if(t&&m.HasProperty(key))m.SetTexture(key,t);
    }
    internal Texture FaceMap(Actor actor,Surface s){
        bool composite=s.face&&s.portrait?.shader?.StartsWith("xukmi/SkinPlus",StringComparison.Ordinal)==true&&actor.data.game=="kk";
        // Use the texture encoding for face albedo too. A SkinPlus shader
        // swap does not turn an sRGB atlas into linear data.
        var raw=actor.Albedo(s.main,s.aligned?.linearMain==true);
        bool tess=s.portrait?.shader=="xukmi/SkinPlusTess";
        bool baked=composite&&s.aligned?.skin?.Length==4&&s.aligned.skin[3]>.5f;
        if(!raw||(!tess&&!baked&&s.over<0&&s.under<0))return raw;
        var painter=Keep(new Material(Resources.Load<Shader>("PortraitMix")));
        painter.SetFloat("_Iris",s.eye==2?1:0);
        painter.SetFloat("_Baked",baked?1:0);
        painter.SetFloat("_Gain",tess?.80f:1);
        var under=actor.Albedo(s.under);var over=actor.Albedo(s.over);
        painter.SetTexture("_Under",under);painter.SetTexture("_Over",over);
        painter.SetFloat("_HasUnder",under?1:0);painter.SetFloat("_HasOver",over?1:0);
        var rt=Keep(new RenderTexture(raw.width,raw.height,0,RenderTextureFormat.ARGB32){autoGenerateMips=true,useMipMap=true});
        if(!rt.Create())throw new InvalidOperationException("Face texture allocation");
        var prev=RenderTexture.active;
        try{Graphics.Blit(raw,rt,painter);}finally{RenderTexture.active=prev;}
        return rt;
    }
    public NativePortrait(Actor actor,PluginLab plugins){
        var views=actor.parts.ToArray();
        if(views.Length!=actor.data.meshes.Length)return;
        var cache=new Dictionary<int,Material>();
        int eyeRequests=0;
        bool merged=false,left=false,right=false;
        for(int i=0;i<views.Length;i++){
            var part=actor.data.meshes[i];var r=views[i];
            if(part.name=="cf_O_face"){
                var mesh=new Mesh();
                try{r.BakeMesh(mesh);mesh.RecalculateBounds();Center=mesh.bounds.center;}
                finally{Obj.Destroy(mesh);}
            }
            var active=r.sharedMaterials;
            for(int j=0;j<part.groups.Length;j++){
                int id=part.groups[j].material;
                var s=actor.data.materials[id];var p=s.portrait;
                if(s.eye!=0){
                    eyeRequests++;
                    if(s.eye==1&&part.name=="cf_O_face")merged=true;
                    if(s.eye==2){
                        left|=part.name.StartsWith("cf_Ohitomi_L02",StringComparison.OrdinalIgnoreCase);
                        right|=part.name.StartsWith("cf_Ohitomi_R02",StringComparison.OrdinalIgnoreCase);
                    }
                }
                bool hair=s.kind==1;
                if(string.IsNullOrEmpty(p?.shader)||s.copied||(s.eye==0&&!hair&&part.name!="cf_O_face"))continue;
                if(s.eye==0)Wanted++;
                // A missing MatCap normal with the dedicated normal switch
                // enabled can blow out the fringe. Keep the view-space cap
                // on the aligned path until the requested normal is available.
                if(hair&&actor.data.game=="kk"&&p.shader=="KKUTShair"&&
                    p.props?.Any(v=>v.name=="_MatCap"&&v.scalar>0)==true&&
                    p.props.Any(v=>v.name=="_Is_NormalMapForMatCap"&&v.scalar>0)&&
                    p.maps?.Any(v=>v.name=="_MatCap_Sampler")==true&&
                    !p.maps.Any(v=>v.name=="_NormalMapForMatCap")){
                    Debug.Log("PORTRAIT MatCap normal unavailable "+p.shader);
                    continue;
                }
                // A reflective pass authored against the game's opaque
                // background can leave the offscreen canvas nearly clear.
                // Preserve the card's partial opacity in the aligned pass.
                if(hair&&s.blend&&s.opacity<1&&p.shader.StartsWith("xukmi/Hair",StringComparison.Ordinal)
                   &&p.shader.EndsWith("Reflect",StringComparison.Ordinal)
                   &&p.props!=null&&p.props.Any(v=>v.name=="_transparency")){
                    Debug.Log("PORTRAIT offscreen alpha fallback "+p.shader);
                    continue;
                }
                try{
                    if(!cache.TryGetValue(id,out var m)){
                        var shader=plugins.wardrobeShaders.Resolve(p.shader);
                        if(!shader||!shader.isSupported)continue;
                        if(!hair&&s.main<0)continue;
                        m=Keep(new Material(shader){name=s.name});
                        p.Initialize(actor,m);
                        if(s.eye!=0){
                            var main=FaceMap(actor,s);
                            if(!main||!m.HasProperty("_MainTex"))continue;
                            m.SetTexture("_MainTex",main);
                            m.SetTextureScale("_MainTex",new Vector2(s.uv[0],s.uv[1]));
                            m.SetTextureOffset("_MainTex",new Vector2(s.uv[2],s.uv[3]));
                            ColorOf(m,"_Color",RGB(s.color));
                            SetMap(m,"_overtex1",actor.Map(s.glintA)??Texture2D.blackTexture);
                            SetMap(m,"_overtex2",actor.Map(s.glintB)??Texture2D.blackTexture);
                            foreach(var key in new[]{"_overtex1","_overtex2"}){
                                if(!m.HasProperty(key))continue;
                                m.SetTextureScale(key,new Vector2(s.uv[0],s.uv[1]));
                                m.SetTextureOffset(key,new Vector2(s.uv[2],s.uv[3]));
                            }
                            m.renderQueue=actor.data.game=="kk"&&p.queue>=1000&&p.queue<=5000?p.queue:2440+s.eye;
                            if(m.HasProperty("_isHighLight"))m.SetFloat("_isHighLight",actor.data.hideGlints?0:1);
                            if(!actor.data.hideGlints)m.EnableKeyword("_ISHIGHLIGHT_ON");
                        }else if(hair){
                            SetMap(m,"_MainTex",actor.Albedo(s.main,s.aligned?.linearMain==true));
                            SetMap(m,"_ColorMask",actor.Map(s.gradient));
                            SetMap(m,"_DetailMask",actor.Map(s.detail));
                            SetMap(m,"_HairGloss",actor.Map(s.gloss)??Texture2D.blackTexture);
                            if(p.oldHair){
                                m.EnableKeyword("_OLDHAIR_ON");m.EnableKeyword("_COLOR2ONOFF_ON");m.EnableKeyword("_COLOR3ONOFF_ON");
                                m.SetFloat("_oldhair",1);m.SetFloat("_Color2onoff",1);m.SetFloat("_Color3onoff",1);
                            }
                            if(s.gloss>=0)m.EnableKeyword("_SPECLARSWITCH_ON");
                            var tint=RGB(s.color);
                            if(s.main<0&&s.gradient<0){
                                var flat=Keep(new Texture2D(1,1));flat.SetPixel(0,0,Color.red);flat.Apply();
                                SetMap(m,"_ColorMask",flat);
                            }
                            bool forge=shader.name.StartsWith("Shader Forge/"),plus=shader.name.StartsWith("xukmi/");
                            Color Adjust(Color c){
                                if(QualitySettings.activeColorSpace==ColorSpace.Linear)return c;
                                float exponent=plus?1.8f:forge?1.65f:1.22f;
                                float scale=plus?.76f:forge?.88f:1;
                                if(s.main>=0&&!plus)return c;
                                return new Color(Mathf.Pow(c.r,exponent)*scale,Mathf.Pow(c.g,exponent)*scale,Mathf.Pow(c.b,exponent)*scale,1);
                            }
                            ColorOf(m,"_Color",Adjust(tint));
                            ColorOf(m,"_Color2",Adjust(Color.Lerp(tint,RGB(s.root),.7f)));ColorOf(m,"_Color3",Adjust(Color.Lerp(tint,RGB(s.tip),plus?.85f:.4f)));
                            ColorOf(m,"_GlossColor",new Color(.6f,.57f,.53f,1));
                            ColorOf(m,"_LineColor",tint*.42f);
                            if(shader.name.StartsWith("xukmi/")&&m.HasProperty("_SpecularHairPower"))m.SetFloat("_SpecularHairPower",.18f);
                        }else{
                            var face=FaceMap(actor,s);
                            SetMap(m,"_MainTex",face);
                            ColorOf(m,"_Color",Color.white);
                            if(shader.name=="KKUTS"){
                                SetMap(m,"_BaseMap",face);
                                SetMap(m,"_1st_ShadeMap",face);SetMap(m,"_2nd_ShadeMap",face);
                                ColorOf(m,"_BaseColor",Color.white);
                                ColorOf(m,"_2nd_ShadeColor",new Color(.99f,.86f,.84f,1));
                                foreach(var prop in new[]{"_Is_LightColor_Base","_Is_LightColor_1st_Shade","_Is_LightColor_2nd_Shade"})
                                    if(m.HasProperty(prop))m.SetFloat(prop,0);
                            }
                            // A second global ramp on top of the baked face atlas
                            // over-darkens cheeks. Keep the neutral face response.
                            // Explicit MaterialEditor property overrides follow.
                            if(shader.name=="Shader Forge/main_skin"){
                                m.SetTexture("_RampG",Texture2D.whiteTexture);
                                m.SetFloat("_ShadowExtend",.2f);
                                ColorOf(m,"_ShadowColor",new Color(1,.97f,.97f,1));
                            }
                            if(shader.name=="xukmi/SkinPlusTess"){
                                m.SetTexture("_RampG",Texture2D.whiteTexture);
                                if(m.HasProperty("_ShadowExtend"))m.SetFloat("_ShadowExtend",.35f);
                                ColorOf(m,"_ShadowColor",new Color(1,.96f,.94f,1));
                            }
                        }
                        int values=plugins.SetWardrobeValues(m,p.props);
                        if(actor.data.game=="kk"&&s.eye!=0&&shader.name=="Shader Forge/main_alpha"){
                            // A general alpha shader on a painted eye inherits
                            // a strong viewing-angle rim. Preserve explicit edits.
                            if(m.HasProperty("_SpecularPower")&&p.props?.Any(v=>v.name=="_SpecularPower")!=true)
                                m.SetFloat("_SpecularPower",0);
                            if(m.HasProperty("_rimV")&&p.props?.Any(v=>v.name=="_rimV")!=true)
                                m.SetFloat("_rimV",Mathf.Min(.25f,m.GetFloat("_rimV")));
                        }
                        // The original untagged outline expands all boundaries
                        // of a submesh, including internal mouth and eye seams.
                        p.ApplyKeywords(m);
                        if(actor.data.game=="kk"&&(s.eye!=0||s.face)){
                            bool lineEdit=p.keywords?.Any(k=>k.name=="_OUTLINE_ON")==true||
                                p.props?.Any(v=>v.name=="_LineWidthS"||v.name=="_OutlineOn"||v.name=="_outline")==true;
                            if(!lineEdit){
                                m.SetShaderPassEnabled("Always",false);
                                m.DisableKeyword("_OUTLINE_ON");
                                foreach(string prop in new[]{"_LineWidthS","_OutlineOn","_outline"})
                                    if(m.HasProperty(prop))m.SetFloat(prop,0);
                            }
                        }
                        Debug.Log($"PORTRAIT {part.name} {shader.name} values={values} queue={m.renderQueue}");
                        cache[id]=m;
                    }
                    Material fringe=null;
                    if(hair&&p.shader=="xukmi/HairFrontPlus"){
                        for(int k=0;k<part.groups.Length;k++){
                            var layer=actor.data.materials[part.groups[k].material];
                            if(layer.aligned?.insideFringe==true&&layer.name==s.name&&layer.main==s.main){
                                fringe=active[k];break;
                            }
                        }
                    }
                    var slot=new Slot{view=r,index=j,eye=s.eye,bit=s.eye!=0?4:hair?1:2,original=active[j],native=m,part=part,surface=s,fringe=fringe};
                    if(p.cutout){
                        var cover=Resources.Load<Shader>("EyeCoverage");
                        if(!cover||!cover.isSupported||!m.mainTexture||s.blend||!s.depthWrite||
                            !hair||p.shader!="Shader Forge/main_hair"||actor.data.game!="kk")continue;
                        slot.coverage=Keep(new Material(cover){mainTexture=m.mainTexture,mainTextureScale=m.mainTextureScale,mainTextureOffset=m.mainTextureOffset});
                        slot.coverage.SetFloat("_Cutoff",s.cutoff);
                        slot.coverage.SetInt("_ZTest",(int)CompareFunction.Equal);
                        contours.Add(slot);
                    }else if(p.contour){
                        if(!s.face||s.eye!=0||s.aligned?.ink==null||p.shader!="Shader Forge/main_skin")continue;
                        slot.inkPass=active[j].FindPass("ONION_INK");
                        if(slot.inkPass<0)continue;
                        contours.Add(slot);
                    }
                    if(actor.data.game=="kk")AddSolidFace(slot);
                    // A custom head can have deliberately flattened lighting
                    // normals. Use the tagged face depth for its silhouette.
                    if(p.faceEdge&&slot.inkPass>=0&&slot.faceDepth){
                        var edge=Resources.Load<Shader>("FaceEdge");
                        if(edge&&edge.isSupported){
                            slot.faceEdge=Keep(new Material(edge));
                            slot.faceEdge.SetVector("_Ink",slot.original.GetVector("_Ink"));
                            slot.faceEdge.SetFloat("_InkWidth",s.aligned.ink.width);
                        }
                    }
                    slots.Add(slot);
                }catch(Exception ex){Debug.LogWarning("PORTRAIT fallback "+ex.Message);}
            }
        }
        completeEyes=Eyes==eyeRequests&&(merged
            ?actor.data.game=="kk"&&left&&right&&slots.Any(s=>s.eye==1)
            :Eyes==4);
        if(completeEyes&&actor.data.game=="kk"){
            var coverage=Resources.Load<Shader>("EyeCoverage");
            if(coverage&&coverage.isSupported)foreach(var slot in slots){
                if(slot.eye!=1)continue;
                var m=slot.coverage=Keep(new Material(coverage));
                m.mainTexture=slot.native.mainTexture;
                m.mainTextureOffset=slot.native.mainTextureOffset;
                m.mainTextureScale=slot.native.mainTextureScale;
                m.SetFloat("_Cutoff",slot.surface.cutoff);
            }
        }
    }
    public CommandBuffer EyeCoverage(){
        if((Mode&4)==0)return null;
        coverageCommands?.Clear();
        foreach(var s in slots){
            if(s.eye!=1||!s.coverage||!s.view||!s.view.enabled||!s.view.gameObject.activeInHierarchy)continue;
            coverageCommands??=new CommandBuffer{name="Visible eye coverage"};
            coverageCommands.DrawRenderer(s.view,s.coverage,s.index,0);
        }
        return coverageCommands;
    }
    public void Look(Vector4 motion){
        if((Mode&4)==0)return;
        foreach(var slot in slots){
            var s=slot.surface;
            if(s.gazeSide==0||!slot.native)continue;
            int n=s.gazeSide==1?0:2;
            var uv=new Vector2(s.uv[2]+motion[n],s.uv[3]+motion[n+1]);
            slot.native.SetTextureOffset("_MainTex",uv);
            if(s.glintY?.Length!=2)continue;
            if(slot.native.HasProperty("_overtex1"))slot.native.SetTextureOffset("_overtex1",uv+Vector2.up*s.glintY[0]);
            if(slot.native.HasProperty("_overtex2"))slot.native.SetTextureOffset("_overtex2",uv+Vector2.up*s.glintY[1]);
        }
    }
    public void FillHair(Func<Part,Material> get){
        foreach(var s in slots.Where(x=>x.bit==1&&x.native.shader.name.StartsWith("Koikano/"))){
            var src=get(s.part);
            if(!src)continue;
            foreach(var name in new[]{"_ColorMask","_DetailMask","_MainTex","_NormalMap"}){
                var t=src.HasProperty(name)?src.GetTexture(name):null;
                if(t){Debug.Log($"HAIR {s.part.name} {name}={t.name}");SetMap(s.native,name,t);}
            }
        }
    }
    public void Apply(){
        Mode=Available;
        if(!eyelidMask&&slots.Any(s=>s.eye==2&&s.native.shader.name=="Koikano/main_eye"))
            eyelidMask=Keep(new Material(Resources.Load<Shader>("EyelidMask")){renderQueue=2442});
        foreach(var s in slots){
            if(!s.view)continue;
            if(eyelidMask&&s.eye==2)s.view.gameObject.layer=NeedsMask?28:0;
            if(eyelidMask&&s.eye==1){
                s.view.sharedMaterials=NeedsMask?new[]{s.native,eyelidMask}:new[]{s.original};
                continue;
            }
            var mats=s.view.sharedMaterials;
            // The loaded shader already supplies its own MAINALPHA pass.
            if(s.fringe)s.fringe.SetInt("_Comp",(s.bit&Mode)!=0?1:3);
            mats[s.index]=(s.bit&Mode)!=0?s.native:s.original;
            s.view.sharedMaterials=mats;
        }
    }
    public void Dispose(){
        depthCommands?.Release();depthCommands=null;solidFaces.Clear();
        coverageCommands?.Release();coverageCommands=null;
        contourCommands?.Release();contourCommands=null;contours.Clear();materials.Clear();
        foreach(var obj in owned)if(obj)Obj.Destroy(obj);
        owned.Clear();slots.Clear();
    }
}
