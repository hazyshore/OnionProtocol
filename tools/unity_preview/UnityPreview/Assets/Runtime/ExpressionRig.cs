using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

#pragma warning disable 0649
[Serializable] internal class ExpressionOption {
    public string key,label,pose;
    public bool hasOpen,hidePupil,hideBase;
    public int map=-1,layer;
    public int[] tiles;
    public float[] motion;
    public string Pose=>string.IsNullOrEmpty(pose)?key:pose;
}
[Serializable] internal class ExpressionData {
    public ExpressionOption[] eyes,mouths;
    public float eyeOpen;
    public string initialEye;
    public bool blink;
}
[Serializable] internal class ShapeData {
    public string key;
    public bool eye,open,brow;
    public int indices,positions,count;
}
#pragma warning restore 0649

internal sealed class ExpressionRig {
    sealed class Target {
        public SkinnedMeshRenderer renderer;
        public Dictionary<string,int> ids=new Dictionary<string,int>();
        readonly int[] active=new int[10];
        readonly float[] weights=new float[10];
        int count;
        public void Begin(){
            for(int i=0;i<count;i++)renderer.SetBlendShapeWeight(active[i],0);
            count=0;
        }
        public void Commit(){
            for(int i=0;i<count;i++)renderer.SetBlendShapeWeight(active[i],weights[i]*100);
        }
        public void Apply(int channel,string key,float value){
            if(value<=0)return;
            var prefix=channel>=4?"brow/":channel<2?"eye/":"mouth/";
            var phase=channel%2==0?"/op":"/cl";
            if(!ids.TryGetValue(prefix+key+phase,out int index)&&!ids.TryGetValue(prefix+"def"+phase,out index))index=-1;
            if(index<0)return;
            for(int i=0;i<count;i++)if(active[i]==index){weights[i]+=value;return;}
            active[count]=index;weights[count++]=value;
        }
    }
    readonly List<Target> targets=new List<Target>();
    readonly ExpressionData data;
    public int Count=>targets.Count;
    public int EyeIndex,MouthIndex;
    public bool Blink;
    public float EyeOpen,MouthOpen,BrowOpen=1;
    public int EyeCount=>data?.eyes?.Length??0;
    public int MouthCount=>data?.mouths?.Length??0;
    public ExpressionOption CurrentEye=>EyeCount>0?data.eyes[EyeIndex]:null;
    public string EyeName=>data.eyes[EyeIndex].label;
    public string MouthName=>data.mouths[MouthIndex].label;
    float previousOpen=-1,previousMouth=-1,previousBrow=-1;
    int previousEyeIndex=-1,previousMouthIndex=-1;
    long total;
    public ExpressionRig(ExpressionData source){data=source;Reset();}
    public void Reset(){
        EyeIndex=MouthIndex=0;BrowOpen=1;
        if(EyeCount>0&&!string.IsNullOrEmpty(data.initialEye))
            EyeIndex=Math.Max(0,Array.FindIndex(data.eyes,x=>x.key==data.initialEye));
        EyeOpen=Mathf.Clamp01(data?.eyeOpen??1);MouthOpen=0;
        Blink=data?.blink??false;
    }
    public void Select(string eye,string mouth,float open,float lips){
        EyeIndex=Math.Max(0,Array.FindIndex(data.eyes,x=>x.key==eye));
        MouthIndex=Math.Max(0,Array.FindIndex(data.mouths,x=>x.key==mouth));
        EyeOpen=Mathf.Clamp01(open);MouthOpen=Mathf.Clamp01(lips);
    }
    public void Cycle(bool eye,int direction){
        if(eye&&EyeCount>0)EyeIndex=(EyeIndex+EyeCount+direction)%EyeCount;
        if(!eye&&MouthCount>0){
            MouthIndex=(MouthIndex+MouthCount+direction)%MouthCount;
            MouthOpen=MouthIndex==0||!data.mouths[MouthIndex].hasOpen?0:.65f;
        }
    }
    public void Bind(ShapeData[] shapes,Mesh mesh,SkinnedMeshRenderer renderer,byte[] buffer){
        total+=(long)mesh.vertexCount*shapes.Length;
        if(shapes.Length>192||total>4000000)throw new InvalidDataException("Facial mesh limit");
        var target=new Target{renderer=renderer};
        var positions=new Vector3[mesh.vertexCount];
        foreach(var s in shapes){
            if(s.count<0||s.count>positions.Length||s.indices<0||s.positions<0||s.indices>buffer.Length-4L*s.count||s.positions>buffer.Length-12L*s.count)
                throw new InvalidDataException("Invalid facial offsets");
            string name=(s.brow?"brow/":s.eye?"eye/":"mouth/")+s.key+(s.open?"/op":"/cl");
            if(target.ids.ContainsKey(name))continue;
            Array.Clear(positions,0,positions.Length);
            for(int i=0;i<s.count;i++){
                int id=BitConverter.ToInt32(buffer,s.indices+i*4),off=s.positions+i*12;
                if(id<0||id>=positions.Length)throw new InvalidDataException("Facial vertex index");
                positions[id]=new Vector3(BitConverter.ToSingle(buffer,off),BitConverter.ToSingle(buffer,off+4),-BitConverter.ToSingle(buffer,off+8));
            }
            target.ids[name]=mesh.blendShapeCount;
            mesh.AddBlendShapeFrame(name,100,positions,null,null);
        }
        targets.Add(target);
    }
    bool wasMixing;
    public void Update(float seconds,bool animate,float[] mix=null){
        if(EyeCount==0||MouthCount==0)return;
        float open=EyeOpen,brow=BrowOpen;
        if(Blink&&animate){
            float phase=Mathf.Repeat(seconds,3.65f);
            brow*=Mathf.SmoothStep(0,1,Mathf.Clamp01(Mathf.Abs(phase-2.8f)/.095f));
            open*=brow;
        }
        if(mix==null&&!wasMixing&&brow==previousBrow&&open==previousOpen&&previousMouth==MouthOpen&&previousEyeIndex==EyeIndex&&previousMouthIndex==MouthIndex)return;
        wasMixing=mix!=null;
        string eye=data.eyes[EyeIndex].Pose,mouth=data.mouths[MouthIndex].key;
        float e=mix==null?1:Mathf.Clamp01(mix[2]),m=mix==null?1:Mathf.Clamp01(mix[3]);
        string lastEye=e<1?data.eyes[Mathf.Clamp((int)mix[0],0,EyeCount-1)].Pose:null;
        string lastMouth=m<1?data.mouths[Mathf.Clamp((int)mix[1],0,MouthCount-1)].key:null;
        foreach(var target in targets){
            target.Begin();
            target.Apply(4,"def",brow);target.Apply(5,"def",1-brow);
            target.Apply(0,eye,open*e);target.Apply(1,eye,(1-open)*e);
            target.Apply(2,mouth,MouthOpen*m);target.Apply(3,mouth,(1-MouthOpen)*m);
            if(e<1){target.Apply(0,lastEye,open*(1-e));target.Apply(1,lastEye,(1-open)*(1-e));}
            if(m<1){target.Apply(2,lastMouth,MouthOpen*(1-m));target.Apply(3,lastMouth,(1-MouthOpen)*(1-m));}
            target.Commit();
        }
        previousBrow=brow;previousOpen=open;previousMouth=MouthOpen;previousEyeIndex=EyeIndex;previousMouthIndex=MouthIndex;
    }
}
