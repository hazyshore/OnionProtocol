using System;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.Rendering;

// Only import material data. Use exactly the same pose, camera, geometry,
// UVs and renderer for each exposure. Do not instantiate the game prefab.
internal static class JacketLab {
    public static void Compare(SkinnedMeshRenderer[] source,string scene,string folder) {
        Directory.CreateDirectory(folder);
        const string part="o_top_jacket06_a";
        var original=source.Single(r=>r.name==part);
        var material=original.sharedMaterial;
        using(var actor=new Actor(scene,Resources.Load<Shader>("PreviewToon"))){
            var all=actor.root.GetComponentsInChildren<SkinnedMeshRenderer>(true);
            var jacket=all.Single(r=>r.name==part);
            if(jacket.sharedMesh.vertexCount!=original.sharedMesh.vertexCount)
                throw new InvalidDataException("Jacket mismatch");
            foreach(var r in all)r.enabled=r==jacket;
            var toon=jacket.sharedMaterial;
            var stock=new Material(material);
            Debug.Log($"PROBE LAB native={stock.shader.name} supported={stock.shader.isSupported} passes={stock.passCount} bones={jacket.bones.Length}");
            foreach(var n in stock.GetTexturePropertyNames()){
                var t=stock.GetTexture(n);
                Debug.Log($"PROBE LAB texture={n} value={(t?t.name:"empty")}");
            }
            var camera=new GameObject("Comparison").AddComponent<Camera>();
            camera.enabled=false;
            camera.clearFlags=CameraClearFlags.SolidColor;
            camera.backgroundColor=new Color32(211,225,237,255);
            camera.orthographic=true;
            camera.allowHDR=false;
            var baked=new Mesh();
            jacket.BakeMesh(baked);
            baked.RecalculateBounds();
            // A SkinnedMeshRenderer can reuse its first GPU pose within one
            // frame. Bake both poses explicitly for the synchronous probe.
            var view=new GameObject("Baked jacket");
            view.transform.SetParent(jacket.transform,false);
            var filter=view.AddComponent<MeshFilter>();
            filter.sharedMesh=baked;
            var surface=view.AddComponent<MeshRenderer>();
            jacket.enabled=false;
            var bounds=baked.bounds;
            camera.orthographicSize=Mathf.Max(bounds.extents.x,bounds.extents.y)*1.12f;
            camera.transform.position=jacket.transform.TransformPoint(bounds.center)+Vector3.back*4;
            Debug.Log($"PROBE LAB center={bounds.center} extents={bounds.extents}");
            var light=new GameObject("Key").AddComponent<Light>();
            light.type=LightType.Directional;light.intensity=1;
            RenderSettings.ambientMode=AmbientMode.Flat;RenderSettings.ambientLight=Color.gray;
            const int size=640;
            var rt=RenderTexture.GetTemporary(size,size,24,RenderTextureFormat.ARGB32);
            var tex=new Texture2D(size,size,TextureFormat.RGB24,false);
            camera.targetTexture=rt;
            var old=RenderTexture.active;
            void Shot(string id,Material m,float yaw){
                light.transform.rotation=Quaternion.Euler(20,yaw,0);
                surface.sharedMaterial=m;
                camera.Render();
                RenderTexture.active=rt;
                tex.ReadPixels(new Rect(0,0,size,size),0,0,false);
                File.WriteAllBytes(Path.Combine(folder,id+".png"),tex.EncodeToPNG());
            }
            try {
                Shot("preview",toon,0);
                Shot("stock",stock,0);
                if(stock.HasProperty("_MainTex"))stock.SetTexture("_MainTex",toon.GetTexture("_MainTex"));
                Shot("native",stock,0);
                Shot("oblique",stock,65);
                if(stock.HasProperty("_AlphaMask")){
                    var mask=stock.GetTexture("_AlphaMask");
                    stock.SetTexture("_AlphaMask",Texture2D.blackTexture);
                    Shot("mask",stock,0);
                    stock.SetTexture("_AlphaMask",mask);
                }
                actor.Animate(.66f);
                var first=baked.vertices;
                jacket.BakeMesh(baked);
                float delta=first.Zip(baked.vertices,(a,b)=>Vector3.Distance(a,b)).Max();
                Debug.Log($"PROBE LAB poseDelta={delta}");
                if(delta<1e-6f)throw new InvalidDataException("Static pose");
                Shot("pose",toon,0);
                Shot("native-pose",stock,0);
            } finally {
                RenderTexture.active=old;camera.targetTexture=null;
                RenderTexture.ReleaseTemporary(rt);
                UnityEngine.Object.Destroy(tex);UnityEngine.Object.Destroy(baked);UnityEngine.Object.Destroy(stock);
            }
        }
    }
}
