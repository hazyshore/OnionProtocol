using System;
using System.Collections.Generic;
using UnityEngine;

internal sealed partial class Actor {
    // Controllers enumerate children by role and slot. Keep the draw palette
    // in its original order even when a slot is split across several meshes.
    readonly Dictionary<(string,int),GameObject> objects=new Dictionary<(string,int),GameObject>();
    public GameObject Group(string role,int slot,bool create=false){
        if(objects.TryGetValue((role,slot),out var value)||!create)return value;
        var parent=role=="clothesPart"?Group("clothes",0,true):root;
        var group=new GameObject(role+"_"+slot);
        group.transform.SetParent(parent.transform,false);
        objects.Add((role,slot),group);
        return group;
    }

    public GameObject[] Groups(string role,int minimum){
        int size=minimum;
        foreach(var key in objects.Keys)
            if(key.Item1==role&&key.Item2>=0&&key.Item2<2048)size=Math.Max(size,key.Item2+1);
        var result=new GameObject[size];
        for(int i=0;i<size;i++)result[i]=Group(role,i);
        return result;
    }

    public GameObject RigObject(string name){
        if(data.rig==null)return null;
        for(int i=0;i<data.rig.Length;i++)if(data.rig[i].name==name)return bones[i].gameObject;
        return null;
    }

    // The first range is the authored hierarchy. Physics joints are separate
    // palette entries, so two garments can move relative to the same driver.
    int[] drivers;

    Transform[] BuildSkeleton(){
        int count=data.boneCount;
        int body=data.rig?.Length??0;
        Require(body<=count);
        var nodes=new Transform[count];
        drivers=new int[count];
        Array.Fill(drivers,-1);
        for(int i=0;i<count;i++){
            var joint=i<body?data.rig[i]:null;
            int parent=joint?.parent??-1;
            Require(parent>=-1&&parent<i);
            var node=new GameObject(joint?.name??("J"+i)).transform;
            node.SetParent(parent<0?root.transform:nodes[parent],false);
            nodes[i]=node;
        }
        foreach(var link in data.driven??Array.Empty<DrivenJoint>()){
            Require(link.index>=body&&link.index<count&&drivers[link.index]<0);
            Require(link.driver>=0&&link.driver<body);
            drivers[link.index]=link.driver;
        }
        if(body>0){
            var ids=new HashSet<string>();
            foreach(var mesh in data.meshes)Require(!string.IsNullOrEmpty(mesh.instance)&&ids.Add(mesh.instance));
            Debug.Log($"CHARACTER hierarchy={body} driven={data.driven?.Length??0} renderers={ids.Count}");
        }
        return nodes;
    }

    void WriteJoint(int index,Vector3 position,Quaternion rotation,Vector3 scale){
        var bone=bones[index];
        if(wearing&&index<shoeRotations.Length){
            var q=shoeRotations[index];
            if(q.x!=0)rotation*=q;
        }
        if(drivers[index]>=0){
            // Apply the simulated pivot in character space, before orbit.
            // Scale is a joint-local correction, not a translation multiplier.
            var driver=bones[drivers[index]];
            position+=rotation*driver.position;
            rotation*=driver.rotation;
            scale=Vector3.Scale(driver.lossyScale,scale);
        }
        bone.SetLocalPositionAndRotation(position,rotation);
        bone.localScale=scale;
    }

    public void CommitPose(float[] pose,int start){
        for(int i=0;i<bones.Length;i++,start+=10){
            var rotation=Q(pose,start+3);
            if(Quaternion.Dot(rotation,rotation)==0){
                Require(!(data.rig?.Length>0));
                continue;
            }
            WriteJoint(i,V(pose,start),rotation,V(pose,start+7));
        }
    }

    public void CommitVisibility(float[] pose,int start,bool[] defaults){
        for(int i=0;i<parts.Count;i++)
            parts[i].enabled=defaults[i]&&pose[start+i]!=0&&EyeVisible(i);
    }

    [Serializable] sealed class DrawTrace {
        public int mesh,sub,mode,revision,queue;
        public string shader;
        public string[] keywords,passes;
        public List<string> textures=new List<string>(),neutral=new List<string>();
    }
    static void TraceBinding(Material m,int mesh,int sub,int mode,int revision){
        var item=new DrawTrace{mesh=mesh,sub=sub,mode=mode,revision=revision,queue=m.renderQueue,
            shader=m.shader.name,keywords=m.shaderKeywords,passes=new string[m.passCount]};
        for(int i=0;i<m.passCount;i++)item.passes[i]=m.GetPassName(i);
        foreach(string key in m.GetTexturePropertyNames()){
            var map=m.GetTexture(key);
            if(!map)continue;
            item.textures.Add(key);
            if(map.name=="Onion flat AG")item.neutral.Add(key);
        }
        Debug.Log("OP_BIND "+JsonUtility.ToJson(item));
    }
    // Capture what will be drawn after mode selection, card overrides and
    // live edits. RenderStatus is intentionally a separate startup inventory.
    public void TraceMaterials(int mode,int revision){
        int visible=0,external=0;
        bool audit=Environment.GetEnvironmentVariable("ONION_PIPELINE_AUDIT")=="1";
        if(audit){
            var ramp=Shader.GetGlobalTexture("_RampG");
            Debug.Log($"OP_LIGHT mode={mode} ramp={(ramp?ramp.width:0)} ambient={Shader.GetGlobalVector("_ambientshadowG"):F4} line={Shader.GetGlobalFloat("_linewidthG")} color={Shader.GetGlobalVector("_LineColorG"):F4} space={QualitySettings.activeColorSpace}");
        }
        var queues=new Dictionary<int,int>();
        for(int i=0;i<parts.Count;i++){
            var view=parts[i];
            if(!view.enabled||!view.gameObject.activeInHierarchy)continue;
            var values=view.sharedMaterials;
            for(int j=0;j<values.Length;j++){
                var material=values[j];
                if(!material||!material.shader)continue;
                visible++;
                string shader=material.shader.name;
                if(material.shader.isSupported&&!shader.StartsWith("Onion/")&&!shader.StartsWith("Hidden/"))external++;
                int queue=material.renderQueue;
                queues.TryGetValue(queue,out int total);
                queues[queue]=total+1;
                if(audit){
                    TraceBinding(material,i,j,mode,revision);
                    var mesh=i<data.meshes.Length?data.meshes[i]:null;
                    Debug.Log($"DRAW id={mesh?.instance} sub={j} shader={shader} queue={queue} passes={material.passCount}");
                }
            }
        }
        Debug.Log($"CHARACTER mode={mode} revision={revision} visible={visible} external={external} queues={queues.Count}");
    }
}
