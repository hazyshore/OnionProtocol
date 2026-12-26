using System;
using System.Collections;
using System.Collections.Generic;
using System.Reflection;
using UnityEngine;

// The renderer uses one shared pose solver. Supply it with verified plugin
// parameters and the actual local-space collider descriptions for this game.
internal sealed partial class PluginLab {
    [Serializable] sealed class PhysicsProfile {
        public float[] parameters;
        public bool floor;
        public List<Capsule> capsules=new List<Capsule>();
    }
    [Serializable] sealed class Capsule {
        public string owner;
        public float[] a,b;
        public float radius;
    }
    readonly PhysicsProfile physics=new PhysicsProfile();
    public string ReadPhysics(Actor actor){
        if(selection!=null&&events!=null){
            if(Wants("bpc"))try{ReadBoneParameters(actor.data.physicsSettings);}
                catch(Exception ex){RecordFailure("bpc","BreastPhysicsController",ex);}
            if(Wants("colliders"))try{ReadColliders();}
                catch(Exception ex){physics.capsules.Clear();physics.floor=false;RecordFailure("colliders","Colliders",ex);}
        }
        return JsonUtility.ToJson(physics);
    }
    void ReadBoneParameters(float[] settings){
        var asm=Load(game=="KK"?"BreastPhysicsController":"KKS_BreastPhysicsController");
        var type=asm.GetType("BreastPhysicsController.ParamBustCustom",true);
        var profile=Activator.CreateInstance(type,true);
        var names=(string[])type.GetField("Bones",Any).GetValue(null);
        var set=type.GetMethod("SetParameterBone",Any);
        var get=type.GetMethod("GetParameterBone",Any);
        if(settings==null||settings.Length!=4)throw new InvalidOperationException("Missing preview settings");
        foreach(var x in settings)if(!float.IsFinite(x)||x<0||x>1)throw new ArgumentException("Invalid physics value");
        if(names==null||names.Length<1||names.Length>16)throw new InvalidOperationException("Invalid profile");
        float[] values=new float[4];
        foreach(string name in names){
            set.Invoke(profile,new object[]{name,true,settings[0],settings[1],settings[2],settings[3]});
            var entry=get.Invoke(profile,new object[]{name});
            var copy=entry.GetType().GetMethod("CopyParameterTo",Any);
            var target=copy.GetParameters()[0].ParameterType;
            var native=Activator.CreateInstance(target,true);
            copy.Invoke(entry,new object[]{native});
            int index=0;
            foreach(var prop in new[]{"Damping","Elasticity","Stiffness","Inert"}){
                float v=(float)target.GetField(prop,Any).GetValue(native);
                if(!Mathf.Approximately(v,settings[index]))throw new InvalidOperationException("Unexpected plugin value");
                values[index++]=v;
            }
        }
        physics.parameters=values;
        Debug.Log("PHYSICS BreastPhysicsController parameters verified joints="+names.Length);
    }
    void ReadColliders(){
        var table=Load(game+"_Colliders").GetType("KK_Plugins.ColliderConstants",true);
        physics.floor=table.GetField("FloorColliderData",Any).GetValue(null)!=null;
        foreach(var name in new[]{"ArmColliderDataList","LegColliderDataList"}){
            var list=(IEnumerable)table.GetField(name,Any).GetValue(null);
            foreach(object entry in list){
                object Field(string key)=>entry.GetType().GetField(key,Any).GetValue(entry);
                float radius=(float)Field("ColliderRadius"),height=(float)Field("CollierHeight");
                var center=(Vector3)Field("ColliderCenter");
                int axis=Convert.ToInt32(Field("ColliderDirection"));
                if(radius<=0||radius>1||axis<0||axis>2||physics.capsules.Count>=64)continue;
                var delta=Vector3.zero;delta[axis]=Mathf.Max(0,height*.5f-radius);
                float[] Point(Vector3 v)=>new[]{-v.x,v.y,v.z};
                physics.capsules.Add(new Capsule{owner=(string)Field("BoneName"),a=Point(center-delta),b=Point(center+delta),radius=radius});
            }
        }
        Debug.Log("PHYSICS Colliders capsules="+physics.capsules.Count+" floor="+physics.floor);
    }
}
