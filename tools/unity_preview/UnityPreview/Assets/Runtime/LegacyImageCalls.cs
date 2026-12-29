using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using UnityEngine;

// Unity 5 exposed these as instance methods. Unity 2022 moved them to
// ImageConversion. Resolve the two exact signatures on a verified in-memory
// copy, so that Harmony can also inspect game methods using the old API.
internal sealed partial class PluginLab {
#pragma warning disable 0649
    [Serializable] sealed class ImageIndex { public string sha; public int[] methods; }
#pragma warning restore 0649
    byte[] PortImageCalls(byte[] original,string digest,Action pump){
        var index=JsonUtility.FromJson<ImageIndex>(Resources.Load<TextAsset>("LegacyImageCalls").text);
        var cecil=Load("Mono.Cecil");
        if(pump==null)return AdaptImageCalls(original,digest,index,cecil);
        // Adapt verified metadata on a worker while Unity uploads on main.
        // Join the worker before loading the adapted assembly.
        var task=System.Threading.Tasks.Task.Run(()=>AdaptImageCalls(original,digest,index,cecil));
        while(!task.IsCompleted){
            pump();
            if(!task.IsCompleted)System.Threading.Thread.Sleep(3);
        }
        return task.GetAwaiter().GetResult();
    }
    byte[] AdaptImageCalls(byte[] original,string digest,ImageIndex index,Assembly cecil){
        var definition=cecil.GetType("Mono.Cecil.ModuleDefinition",true);
        var codes=cecil.GetType("Mono.Cecil.Cil.OpCodes",true);
        var call=codes.GetField("Call").GetValue(null);
        var import=definition.GetMethod("ImportReference",new[]{typeof(MethodBase)});
        var lookup=definition.GetMethod("LookupToken",new[]{typeof(int)});
        using(var input=new MemoryStream(original,false))
        using(var module=(IDisposable)definition.GetMethod("ReadModule",new[]{typeof(Stream)}).Invoke(null,new object[]{input}))
        using(var output=new MemoryStream()){
            // Cecil needs the declaring enum metadata when writing optional
            // argument constants. This resolver only reads metadata, never
            // loads a discovered DLL into the player's AppDomain.
            var resolver=Read<object>(module,"AssemblyResolver");
            var search=resolver.GetType().GetMethod("AddSearchDirectory");
            var managed=Path.GetDirectoryName(Path.GetFullPath(Path.Combine(root,pins["Assembly-CSharp"].file)));
            search.Invoke(resolver,new object[]{managed});
            object Import(string name,params Type[] args){
                var target=typeof(ImageConversion).GetMethod(name,args);
                if(target==null)throw new MissingMethodException(name);
                return import.Invoke(module,new object[]{target});
            }
            var load=Import("LoadImage",typeof(Texture2D),typeof(byte[]));
            var save=Import("EncodeToPNG",typeof(Texture2D));
            var methodRef=cecil.GetType("Mono.Cecil.MethodReference",true);
            // Metadata tokens are specific to one build. On explicitly approved
            // variants discover the call sites from this module instead.
            bool indexed=index.sha==digest;
            IEnumerable<object> Methods(){
                if(indexed){
                    foreach(int token in index.methods)yield return lookup.Invoke(module,new object[]{token});
                    yield break;
                }
                foreach(var type in (IEnumerable)definition.GetMethod("GetTypes",Type.EmptyTypes).Invoke(module,null))
                    foreach(var method in Read<IEnumerable>(type,"Methods"))
                        if(Read<bool>(method,"HasBody"))yield return method;
            }
            var instruction=cecil.GetType("Mono.Cecil.Cil.Instruction",true);
            var operandProperty=instruction.GetProperty("Operand");
            var methodName=methodRef.GetProperty("Name");
            int changed=0;
            foreach(var method in Methods()){
                int before=changed;
                foreach(var ins in Read<IEnumerable>(Read<object>(method,"Body"),"Instructions")){
                    var operand=operandProperty.GetValue(ins);
                    if(!methodRef.IsInstanceOfType(operand))continue;
                    string member=(string)methodName.GetValue(operand);
                    if(member!="LoadImage"&&member!="EncodeToPNG")continue;
                    var name=Read<string>(operand,"FullName");
                    object replacement;
                    if(name=="System.Boolean UnityEngine.Texture2D::LoadImage(System.Byte[])")replacement=load;
                    else if(name=="System.Byte[] UnityEngine.Texture2D::EncodeToPNG()")replacement=save;
                    else continue;
                    string op=Read<object>(ins,"OpCode").ToString();
                    if(op!="call"&&op!="callvirt")continue;
                    Write(ins,"OpCode",call);
                    Write(ins,"Operand",replacement);
                    changed++;
                }
                if(indexed&&changed==before)throw new InvalidDataException("Image call index mismatch");
            }
            // KK's UserData.Path normally resolves beside the executable,
            // which may be read-only. Redirect only its simple FileData getter.
            bool redirected=false;
            var user=definition.GetMethod("GetType",new[]{typeof(string)}).Invoke(module,new object[]{"UserData"});
            if(user!=null&&previewData!=null){
                foreach(var method in Read<IEnumerable>(user,"Methods")){
                    if(Read<string>(method,"FullName")!="System.String UserData::get_Path()"||!Read<bool>(method,"IsStatic"))continue;
                    var il=Read<IList>(Read<object>(method,"Body"),"Instructions");
                    if(il.Count!=3||Read<object>(il[0],"OpCode").ToString()!="ldsfld"||
                       operandProperty.GetValue(il[1])?.ToString()!="System.String FileData::get_Path()"||
                       Read<object>(il[2],"OpCode").ToString()!="ret")continue;
                    Write(il[0],"OpCode",codes.GetField("Ldstr").GetValue(null));
                    Write(il[0],"Operand",previewData);
                    il.RemoveAt(1);
                    redirected=true;
                }
            }
            if(changed==0&&!redirected)return original;
            definition.GetMethod("Write",new[]{typeof(Stream)}).Invoke(module,new object[]{output});
            Debug.Log("CHAIN Unity 5 image calls mapped="+changed);
            return output.ToArray();
        }
    }
}
