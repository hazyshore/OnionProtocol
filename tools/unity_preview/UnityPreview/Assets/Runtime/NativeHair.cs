using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using UnityEngine;

#pragma warning disable 0649
[Serializable] internal class HairLink {public int point,slot;}
[Serializable] internal class HairContact {
    public int owner,axis;
    public bool inside;
    public float height,radius;
    public float[] center;
}
[Serializable] internal class HairChain {
    public HairLink[] links;
    public float[] offsets,force,gravity,parameters;
    public int[] parents,locked;
    public bool collision;
    public float rate;
    public int driver;
    public float damping,elasticity,stiffness,inertia,radius,weight;
}
#pragma warning restore 0649

// Each hierarchy is simulated by the game's unmodified DynamicBone component.
// Convert the solved pose to a delta about each joint's pivot before
// driving the corresponding skinning proxy.
internal sealed class NativeHair {
    sealed class Joint {
        public Transform particle,driver,proxy;
        public Vector3 rest;
    }
    readonly List<Joint> joints=new List<Joint>();
    readonly List<Component> groups=new List<Component>();
    readonly List<HairChain> profiles=new List<HairChain>();
    readonly List<Dictionary<Transform,int>> pointIndices=new List<Dictionary<Transform,int>>();
    readonly MethodInfo setup,reset,solve;
    readonly FieldInfo particles,clock,particleTransform;
    readonly FieldInfo position,previous,parent;
    readonly FieldInfo[] coefficients;
    static readonly string[] fields={"m_Damping","m_Elasticity","m_Stiffness","m_Inert","m_Radius"};
    int epoch=-1;
    float seconds;
    bool failed;
    bool reportedMotion;
    readonly string role;
    public int Count=>groups.Count;
    public bool running{get;private set;}
    public float delta{get;private set;}
    static List<Component> Contacts(Transform[] bones,HairContact[] contacts,Type script){
        var list=new List<Component>();
        if(contacts==null||contacts.Length==0)return list;
        Type type=script.Assembly.GetType("DynamicBoneCollider",true);
        foreach(var contact in contacts){
            var holder=new GameObject("Hair contact");
            holder.SetActive(false);
            holder.transform.SetParent(bones[contact.owner],false);
            var shape=holder.AddComponent(type);
            var center=contact.center;
            type.GetField("m_Center").SetValue(shape,new Vector3(center[0],center[1],center[2]));
            type.GetField("m_Radius").SetValue(shape,contact.radius);
            type.GetField("m_Height").SetValue(shape,contact.height);
            void SetEnum(string name,int value){
                var field=type.GetField(name);
                field.SetValue(shape,Enum.ToObject(field.FieldType,value));
            }
            SetEnum("m_Direction",contact.axis);
            SetEnum("m_Bound",contact.inside?1:0);
            list.Add(shape);
        }
        return list;
    }

    public NativeHair(Transform[] bones,HairChain[] chains,HairContact[] contacts,Type script,Type editor,string role){
        this.role=role;
        const BindingFlags flags=BindingFlags.Instance|BindingFlags.Public|BindingFlags.NonPublic;
        setup=script.GetMethod("SetupParticles",flags);
        reset=script.GetMethod("InitTransforms",flags);
        solve=script.GetMethod("UpdateDynamicBones",flags);
        if(setup==null||reset==null||solve==null)throw new MissingMethodException("DynamicBone");
        particles=script.GetField("m_Particles",flags);
        clock=script.GetField("m_Time",flags);
        var particle=script.GetNestedType("Particle",BindingFlags.Public|BindingFlags.NonPublic);
        particleTransform=particle.GetField("m_Transform",flags);
        position=particle.GetField("m_Position",flags);
        previous=particle.GetField("m_PrevPosition",flags);
        parent=particle.GetField("m_ParentIndex",flags);
        coefficients=fields.Select(name=>particle.GetField(name,flags)).ToArray();
        var colliders=Contacts(bones,contacts,script);
        int verified=0;
        foreach(var chain in chains.Take(128)){
            if(chain.offsets==null||chain.offsets.Length<6||chain.offsets.Length>6144||chain.offsets.Length%3!=0||
               chain.links==null||chain.links.Length>8192||chain.weight<=0)continue;
            Transform driver=bones[chain.driver];
            var host=new GameObject("Live strand");
            host.SetActive(false);host.transform.SetParent(driver,false);
            var points=new List<Transform>();
            var offsets=new List<Vector3>();
            for(int i=0;i<chain.offsets.Length;i+=3){
                Vector3 offset=new Vector3(chain.offsets[i],chain.offsets[i+1],chain.offsets[i+2]);
                var p=new GameObject("Strand "+i/3).transform;
                int parent=chain.parents?[i/3]??(i/3-1);
                p.SetParent(parent<0?host.transform:points[parent],false);
                p.localPosition=parent<0?offset:offset-offsets[parent];
                points.Add(p);offsets.Add(offset);
            }
            var component=host.AddComponent(script);
            ((Behaviour)component).enabled=false;
            // Unity normally fills these serialized collections on prefab
            // load. A component created at runtime starts with null lists.
            foreach(string name in new[]{"m_notRolls","m_Colliders","m_Exclusions","m_DampingDistrib","m_ElasticityDistrib","m_InertDistrib","m_StiffnessDistrib","m_RadiusDistrib"}){
                var field=script.GetField(name);
                if(field!=null&&field.GetValue(component)==null)
                    field.SetValue(component,Activator.CreateInstance(field.FieldType));
            }
            void Set(string name,object value){script.GetField("m_"+name).SetValue(component,value);}
            Set("Root",points[0]);Set("Damping",chain.damping);Set("Elasticity",chain.elasticity);
            Set("Stiffness",chain.stiffness);Set("Inert",chain.inertia);Set("Radius",chain.radius);
            Set("Force",new Vector3(chain.force[0],chain.force[1],chain.force[2]));
            Set("UpdateRate",chain.parents==null?60f:chain.rate);
            if(chain.gravity?.Length==3)Set("Gravity",new Vector3(chain.gravity[0],chain.gravity[1],chain.gravity[2]));
            var locked=(IList)script.GetField("m_notRolls").GetValue(component);
            foreach(int index in chain.locked??Array.Empty<int>())locked.Add(points[index]);
            var contactsForChain=(IList)script.GetField("m_Colliders").GetValue(component);
            if(chain.collision)foreach(var contact in colliders)contactsForChain.Add(contact);
            script.GetMethod("SetWeight").Invoke(component,new object[]{Mathf.Clamp01(chain.weight)});
            var record=Activator.CreateInstance(editor,new object[]{0,groups.Count,points[0].name});
            float read=(float)editor.GetMethod("GetDampingOriginal").Invoke(record,new object[]{component});
            if(!Mathf.Approximately(read,chain.damping))throw new InvalidOperationException("DBE damping mismatch");
            verified++;
            foreach(var link in chain.links){
                joints.Add(new Joint{particle=points[link.point],driver=driver,proxy=bones[link.slot],rest=offsets[link.point]});
            }
            groups.Add(component);
            profiles.Add(chain);
            var indices=new Dictionary<Transform,int>();
            for(int i=0;i<points.Count;i++)indices.Add(points[i],i);
            pointIndices.Add(indices);
        }
        Debug.Log($"BRIDGE DynamicBone chains={Count} joints={joints.Count} editorReads={verified} contacts={colliders.Count}");
    }
    public void Enable(bool value){
        running=value;
        try{
            for(int i=0;i<groups.Count;i++){
                var g=groups[i];
                if(!value){reset.Invoke(g,null);continue;}
                clock.SetValue(g,0f);
                setup.Invoke(g,null);
                var values=profiles[i].parameters;
                if(values==null)continue;
                var nodes=(IList)particles.GetValue(g);
                // AppendParticles can bypass non-rolling transforms. A particle
                // index is not necessarily the index in the serialized tree.
                if(values.Length!=pointIndices[i].Count*fields.Length)throw new InvalidOperationException("Invalid particle profile");
                foreach(var node in nodes){
                    var transform=(Transform)particleTransform.GetValue(node);
                    if(!transform||!pointIndices[i].TryGetValue(transform,out int index))continue;
                    for(int k=0;k<fields.Length;k++)
                        coefficients[k].SetValue(node,values[index*fields.Length+k]);
                }
            }
        }catch(Exception e){running=false;PluginLab.Problem("strand setup",e);}
        delta=0;
    }
    // A single explicit step after the animated pose avoids competing
    // Update/LateUpdate ordering in a dynamically loaded game assembly.
    public void Commit(int generation,float time,float mix){
        if(failed||Count==0)return;
        if(mix<0){
            if(running)Enable(false);
            return;
        }
        if(!running||epoch!=generation||time<seconds){
            if(running)Enable(false);
            epoch=generation;
            seconds=time;
            Enable(true);
            if(!running){failed=true;return;}
            // Settle with the loaded pose held fixed. Repeated requests of
            // that same pose must not advance the component a second time.
            for(int i=0;i<60&&running;i++)Integrate(1f/60);
            if(running)Debug.Log($"CHARACTER live dynamic chains={Count} epoch={epoch} role={role}");
        }else if(time>seconds){
            Integrate(time-seconds);
            seconds=time;
        }
        if(!running){failed=true;return;}
        if(mix>0){
            WritePose(mix);
            if(!reportedMotion&&time>0&&delta>.001f){
                reportedMotion=true;
                Debug.Log($"CHARACTER dynamic pose time={time:F4} peakAngle={delta:F4} role={role}");
            }
        }
    }
    void Integrate(float dt){
        if(!running)return;
        try{
            var args=new object[]{Mathf.Clamp(dt,0,.05f)};
            // Restore every input before writing any solved transforms.
            foreach(var g in groups)reset.Invoke(g,null);
            foreach(var g in groups)solve.Invoke(g,args);
        }catch(Exception e){running=false;PluginLab.Problem("strand step",e);return;}
    }
    // Called only by the isolated regression host, after the component ran.
    public string Measure(){
        if(!running)return "off";
        int count=0,invalid=0,edges=0;
        float stepMax=0,errorMax=0;
        foreach(var group in groups){
            var nodes=(IList)particles.GetValue(group);
            foreach(var node in nodes){
                var p=(Vector3)position.GetValue(node);
                var old=(Vector3)previous.GetValue(node);
                int index=(int)parent.GetValue(node);
                var tr=(Transform)particleTransform.GetValue(node);
                count++;
                if(!float.IsFinite(p.sqrMagnitude+old.sqrMagnitude)){invalid++;continue;}
                stepMax=Mathf.Max(stepMax,Vector3.Distance(p,old));
                if(index<0||!tr||!tr.parent)continue;
                var root=(Vector3)position.GetValue(nodes[index]);
                float length=tr.parent.TransformVector(tr.localPosition).magnitude;
                float err=Mathf.Abs(Vector3.Distance(root,p)-length);
                if(!float.IsFinite(err)){invalid++;continue;}
                errorMax=Mathf.Max(errorMax,err);
                edges++;
            }
        }
        return FormattableString.Invariant($"{count},{edges},{invalid},{stepMax:R},{errorMax:R}");
    }
    public void Apply(float dt){
        Integrate(dt);
        if(running)WritePose(1);
    }
    void WritePose(float mix){
        foreach(var j in joints){
            var q=Quaternion.Inverse(j.driver.rotation)*j.particle.rotation;
            Vector3 movement=j.driver.InverseTransformPoint(j.particle.position)-q*j.rest;
            float angle=Quaternion.Angle(Quaternion.identity,q);
            if(!float.IsFinite(angle)||!float.IsFinite(movement.sqrMagnitude)||angle>90||movement.sqrMagnitude>.25f)continue;
            delta=Mathf.Max(delta,angle);
            j.proxy.SetPositionAndRotation(Vector3.Lerp(j.proxy.position,j.driver.TransformPoint(movement),mix),
                Quaternion.Slerp(j.proxy.rotation,j.driver.rotation*q,mix));
        }
    }
}
