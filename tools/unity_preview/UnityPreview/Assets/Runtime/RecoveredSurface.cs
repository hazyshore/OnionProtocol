using System;
using System.IO;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

// Transfer only the fitted stock submeshes and the painted maps needed by
// the current WebGL fallback. The app owns this session's temporary directory.
internal sealed partial class NativeWardrobe {
    [Serializable] sealed class StockLayer {
        public string name,material;
        public int map,count;
        public bool alpha;
        public string[] bones;
        public int[] triangles;
        public float[] bind,position,normal,uv,weights,indices;
    }
    [Serializable] sealed class StockPacket {
        public int version=1,body=-1,bra=-1;
        public List<string> textures=new List<string>();
        public List<StockLayer> layers=new List<StockLayer>();
    }
    static string ReadColour(Texture map){
        var save=RenderTexture.active;
        int w=Math.Min(2048,map.width),h=Math.Min(2048,map.height);
        var rt=RenderTexture.GetTemporary(w,h,0,RenderTextureFormat.ARGB32);
        var image=new Texture2D(w,h,TextureFormat.RGBA32,false);
        try{
            Graphics.Blit(map,rt);RenderTexture.active=rt;
            image.ReadPixels(new Rect(0,0,w,h),0,0,false);
            return Convert.ToBase64String(image.EncodeToPNG());
        }finally{RenderTexture.active=save;RenderTexture.ReleaseTemporary(rt);UnityEngine.Object.Destroy(image);}
    }
    public void PublishStock(string output){
        if(!Recovered||recovered.Sum(p=>p.src.sharedMesh.vertexCount)>120000)return;
        var packet=new StockPacket();
        var maps=new Dictionary<Texture,int>();
        int Map(Texture texture){
            if(!texture)return -1;
            if(!maps.TryGetValue(texture,out int index)){
                index=packet.textures.Count;maps.Add(texture,index);
                packet.textures.Add(ReadColour(texture));
            }
            return index;
        }
        if(stockMasks.TryGetValue("body",out var body))packet.body=Map(body);
        if(stockMasks.TryGetValue("bra",out var bra))packet.bra=Map(bra);
        foreach(var layer in recovered){
            var mesh=layer.src.sharedMesh;
            var skin=mesh.boneWeights;
            var mirror=Matrix4x4.Scale(new Vector3(-1,1,1));
            var bind=mesh.bindposes.Select(m=>mirror*m*mirror).ToArray();
            packet.layers.Add(new StockLayer{
                name=layer.src.name,material=layer.src.sharedMaterial.name,map=Map(layer.map),alpha=layer.alpha,count=mesh.vertexCount,
                bones=layer.src.bones.Select(b=>b.name).ToArray(),
                bind=bind.SelectMany(m=>Enumerable.Range(0,16).Select(i=>m[i])).ToArray(),
                triangles=mesh.triangles,
                position=mesh.vertices.SelectMany(v=>new[]{-v.x,v.y,v.z}).ToArray(),
                normal=mesh.normals.SelectMany(v=>new[]{-v.x,v.y,v.z}).ToArray(),
                uv=mesh.uv.SelectMany(v=>new[]{v.x,v.y}).ToArray(),
                weights=skin.SelectMany(w=>new[]{w.weight0,w.weight1,w.weight2,w.weight3}).ToArray(),
                indices=skin.SelectMany(w=>new[]{(float)w.boneIndex0,w.boneIndex1,w.boneIndex2,w.boneIndex3}).ToArray()
            });
        }
        var json=JsonUtility.ToJson(packet);
        if(json.Length>24<<20)throw new InvalidDataException("Stock surface limit");
        File.WriteAllText(Path.Combine(output,"stock.json"),json);
    }
}
