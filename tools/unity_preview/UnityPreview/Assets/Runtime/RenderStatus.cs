using System;
using System.Collections.Generic;
using UnityEngine;

// Count renderer slots after automatic material selection and before live edits.
internal sealed partial class Actor {
    [Serializable] sealed class Status {
        public bool liveLighting=true,skinFinish,advancedLighting=true,skinScale=true,antiAliasing=true,filterLut=true,softGlow=true,particles,photo;
        public int shoeSlot;
        public int contours,alphaRepairs,cutouts,maskDyes;
        public int total,bound,requested,matched,properties,recovered,irisChannels,irisProfiles;
        public List<int> topEdits=new List<int>();
        public bool picking,uvPicking,identity,file,reload,coordinate,extended;
        public List<string> shaders=new List<string>(), fallback=new List<string>(), alignedReasons=new List<string>();
    }
    public string RenderStatus(bool picking=false,bool skinFinish=false){
        var spriteShader=Resources.Load<Shader>("PreviewParticles");
        var photoShader=Resources.Load<Shader>("PhotoEffects");
        var report=new Status{photo=photoShader&&photoShader.isSupported&&photoShader.passCount==4,particles=spriteShader&&spriteShader.isSupported,shoeSlot=ShoeSlot,picking=picking,uvPicking=picking&&PreviewPlayer.SupportsUVPick,skinFinish=skinFinish,identity=identity!=null,file=fileBound,reload=reloadConfirmed,
            coordinate=coordinateConfirmed,extended=extensions!=null,
            properties=wardrobe?.Properties??0,recovered=wardrobe?.RecoveredCount??0};
        if(report.recovered>0)report.topEdits.AddRange(wardrobe.AppliedTopEdits);
        for(int i=0;i<Math.Min(parts.Count,data.meshes.Length);i++){
            var mats=parts[i].sharedMaterials;
            var mesh=data.meshes[i];
            if(mesh.eyeChannels?.Length>=2)report.irisChannels++;
            for(int j=0;j<mesh.groups.Length;j++){
                var surface=data.materials[mesh.groups[j].material];
                if(data.game=="kk"&&surface.irisProfile>0)report.irisProfiles++;
                // JsonUtility may create an empty object for a JSON null.
                var spec=string.IsNullOrEmpty(surface.replacement?.shader)?surface.portrait:surface.replacement;
                string request=spec?.shader;
                var shader=j<mats.Length&&mats[j]?mats[j].shader:null;
                bool active=shader&&shader.isSupported&&!shader.name.StartsWith("Onion/")&&
                    !shader.name.StartsWith("Hidden/");
                report.total++;
                if(!active&&!string.IsNullOrEmpty(surface.alignedReason)&&!report.alignedReasons.Contains(surface.alignedReason))
                    report.alignedReasons.Add(surface.alignedReason);
                if(active){
                    report.bound++;
                    if(!report.shaders.Contains(shader.name))report.shaders.Add(shader.name);
                }
                if(string.IsNullOrEmpty(request))continue;
                report.requested++;
                if(active&&shader.name==request){
                    report.matched++;
                    if(spec.contour)report.contours++;
                    if(spec.restoreAlpha)report.alphaRepairs++;
                    if(spec.cutout)report.cutouts++;
                    if(spec.maskDye)report.maskDyes++;
                }
                else if(report.fallback.Count<64&&!report.fallback.Contains(request))
                    report.fallback.Add(request.Substring(0,Math.Min(128,request.Length)));
            }
        }
        return JsonUtility.ToJson(report);
    }
}
