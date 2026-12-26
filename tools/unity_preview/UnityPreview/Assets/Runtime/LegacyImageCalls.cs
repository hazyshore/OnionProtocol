using System;
using System.Collections;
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
    byte[] PortImageCalls(byte[] original,string digest){
        var index=JsonUtility.FromJson<ImageIndex>(Resources.Load<TextAsset>("LegacyImageCalls").text);
        if(index.sha!=digest)return original;
        var cecil=Load("Mono.Cecil");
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
            int changed=0;
            foreach(int token in index.methods){
                var method=lookup.Invoke(module,new object[]{token});
                int before=changed;
                foreach(var ins in Read<IEnumerable>(Read<object>(method,"Body"),"Instructions")){
                    var operand=Read<object>(ins,"Operand");
                    if(!methodRef.IsInstanceOfType(operand))continue;
                    var name=Read<string>(operand,"FullName");
                    object replacement;
                    if(name=="System.Boolean UnityEngine.Texture2D::LoadImage(System.Byte[])")replacement=load;
                    else if(name=="System.Byte[] UnityEngine.Texture2D::EncodeToPNG()")replacement=save;
                    else continue;
                    Write(ins,"OpCode",call);
                    Write(ins,"Operand",replacement);
                    changed++;
                }
                if(changed==before)throw new InvalidDataException("Image call index mismatch");
            }
            definition.GetMethod("Write",new[]{typeof(Stream)}).Invoke(module,new object[]{output});
            Debug.Log("CHAIN Unity 5 image calls mapped="+changed);
            return output.ToArray();
        }
    }
}
