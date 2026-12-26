using System;
using System.IO;
using UnityEngine;

// A session owns one resolved clip. Unbound channels, IK, Studio poses and
// imported MMD frames keep the submitted transforms. The same pose buffer
// feeds skinning and the character's DynamicBone components.
internal sealed class CharacterMotion {
    readonly struct Track {
        public readonly int joint,type,channel;
        public readonly Vector4 modifier;
        public Track(int joint,int type,int channel,Vector4 modifier){
            this.joint=joint;
            this.type=type;
            this.channel=channel;
            this.modifier=modifier;
        }
    }
    readonly Track[] tracks;
    readonly float[] data,channels;
    readonly int[] starts;
    readonly int denseCount,frames,denseStart;
    readonly float begin,rate;
    readonly bool audit=Environment.GetEnvironmentVariable("ONION_PIPELINE_AUDIT")=="1";
    int samples;
    float maxError,lastPhase=float.NaN;

    static int Index(float value,int limit){
        if(value<0||value>=limit||value!=(int)value)throw new InvalidDataException("Clip index");
        return (int)value;
    }

    public CharacterMotion(byte[] raw,int joints){
        if(raw.Length<32||raw.Length>32<<20||raw.Length%4!=0)throw new InvalidDataException("Clip size");
        data=new float[raw.Length/4];
        Buffer.BlockCopy(raw,0,data,0,raw.Length);
        if(data[0]!=1||Array.Exists(data,v=>!float.IsFinite(v)))throw new InvalidDataException("Clip format");
        int trackCount=Index(data[1],4097);
        int streamed=Index(data[2],16385);
        denseCount=Index(data[3],16385);
        frames=Index(data[4],data.Length+1);
        begin=data[5];
        rate=data[6];
        int constants=Index(data[7],16385);
        channels=new float[streamed+denseCount+constants];
        if(channels.Length>16384||denseCount>0&&frames==0||8+7*trackCount>data.Length)
            throw new InvalidDataException("Clip channels");
        int at=8;
        tracks=new Track[trackCount];
        for(int i=0;i<tracks.Length;i++){
            int joint=Index(data[at++],joints);
            int type=Index(data[at++],4);
            if(type==0)throw new InvalidDataException("Clip target");
            int start=Index(data[at++],channels.Length-(type==2?3:2));
            var modifier=new Vector4(data[at],data[at+1],data[at+2],data[at+3]);
            tracks[i]=new Track(joint,type,start,modifier);
            at+=4;
        }
        starts=new int[streamed+1];
        for(int i=0;i<streamed;i++){
            if(at>=data.Length)throw new InvalidDataException("Missing stream");
            int keys=Index(data[at++],data.Length+1);
            if(keys==0||keys>(data.Length-at)/5)throw new InvalidDataException("Clip keys");
            starts[i]=at;
            at+=5*keys;
        }
        starts[streamed]=at+1;
        denseStart=at;
        if(at+(long)denseCount*frames+constants!=data.Length)throw new InvalidDataException("Clip payload");
        Array.Copy(data,data.Length-constants,channels,streamed+denseCount,constants);
        Debug.Log($"CHARACTER clip tracks={tracks.Length} streams={streamed} dense={denseCount} constants={constants}");
    }

    void Sample(float time){
        for(int i=0;i<starts.Length-1;i++){
            int start=starts[i],lo=0,hi=(starts[i+1]-1-start)/5;
            while(lo+1<hi){
                int mid=(lo+hi)/2;
                if(data[start+5*mid]<=time)lo=mid;
                else hi=mid;
            }
            int p=start+5*lo;
            double x=data[p]<-1e10f?0:(double)time-data[p];
            channels[i]=(float)(((data[p+1]*x+data[p+2])*x+data[p+3])*x+data[p+4]);
        }
        if(denseCount==0)return;
        double frame=Math.Clamp(((double)time-begin)*rate,0,frames-1);
        int first=(int)frame;
        int a=denseStart+first*denseCount,b=denseStart+Math.Min(first+1,frames-1)*denseCount;
        for(int i=0;i<denseCount;i++)
            channels[starts.Length-1+i]=(float)(data[a+i]+(frame-first)*((double)data[b+i]-data[a+i]));
    }

    static float Scale(float v)=>Mathf.Abs(v)<1e-6f?(v<0?-1e-6f:1e-6f):v;

    public void Apply(float[] pose,int start,float phase){
        bool changed=lastPhase!=phase;
        if(changed){Sample(phase);lastPhase=phase;samples++;}
        foreach(var track in tracks){
            int i=track.channel,at=start+10*track.joint;
            float x=channels[i],y=channels[i+1],z=channels[i+2];
            var m=track.modifier;
            if(track.type==2){
                var q=new Quaternion(-x,y,-z,channels[i+3]).normalized*new Quaternion(-m.x,-m.y,m.z,m.w);
                at+=3;
                if(audit){
                    var prev=new Quaternion(pose[at],pose[at+1],pose[at+2],pose[at+3]);
                    maxError=Mathf.Max(maxError,1-Mathf.Abs(Quaternion.Dot(prev,q)));
                }
                pose[at]=q.x;pose[at+1]=q.y;pose[at+2]=q.z;pose[at+3]=q.w;
            }else{
                if(track.type==3)at+=7;
                var v=track.type==1?new Vector3(-x-m.x,y+m.y,-z-m.z):
                    new Vector3(Scale(x*m.x),Scale(y*m.y),Scale(z*m.z));
                if(audit)maxError=Mathf.Max(maxError,(v-new Vector3(pose[at],pose[at+1],pose[at+2])).magnitude);
                pose[at]=v.x;pose[at+1]=v.y;pose[at+2]=v.z;
            }
        }
        if(audit&&changed&&(samples<=3||samples%10==0))
            Debug.Log($"CHARACTER sample={samples} phase={phase:R} error={maxError:R}");
    }
}
