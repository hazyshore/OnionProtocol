using System;
using System.Collections;
using System.Collections.Generic;
using System.Reflection;
using System.IO;
using System.Globalization;
using UnityEngine;

// A typed bridge for the game's ExtendedSave API. The only permitted
// record values are bounded primitives and opaque bytes; never evaluate
// object type names, methods, scripts or paths taken from card data.
internal sealed class SavedPluginRecords:IDisposable {
#pragma warning disable 0649
    [Serializable] class Data {public string hash;public Record[] records;}
    [Serializable] class Record {public string id;public int version;public Value[] fields;}
    [Serializable] class Value {public string key,kind,value;}
#pragma warning restore 0649
    readonly Assembly assembly;
    readonly Type api;
    readonly MethodInfo read,write;
    readonly List<string> assigned=new List<string>();
    readonly object file;
    object ConvertValue(Value x){
        switch(x.kind){
            case "nil":return null;
            case "binary":return Convert.FromBase64String(x.value??"");
            case "text":return x.value??"";
            case "bool":return bool.Parse(x.value);
            case "int":return int.Parse(x.value,CultureInfo.InvariantCulture);
            case "single":return BitConverter.ToSingle(BitConverter.GetBytes(uint.Parse(x.value,CultureInfo.InvariantCulture)),0);
            case "double":return BitConverter.ToDouble(BitConverter.GetBytes(ulong.Parse(x.value,CultureInfo.InvariantCulture)),0);
            default:throw new InvalidDataException("Invalid extension record");
        }
    }
    public SavedPluginRecords(Assembly ext,object card){
        file=card;assembly=ext;
        api=ext.GetType("ExtensibleSaveFormat.ExtendedSave",true);
        var dataType=ext.GetType("ExtensibleSaveFormat.PluginData",true);
        read=api.GetMethod("GetExtendedDataById",new[]{file.GetType().BaseType,typeof(string)});
        write=api.GetMethod("SetExtendedDataById",new[]{file.GetType().BaseType,typeof(string),dataType});
    }
    public void Attach(string path,string hash){
        if(!File.Exists(path)||new FileInfo(path).Length>8<<20)return;
        var data=JsonUtility.FromJson<Data>(File.ReadAllText(path));
        if(data.hash!=hash||data.records==null||data.records.Length>256)throw new InvalidDataException("Mismatched extension data");
        var dataType=assembly.GetType("ExtensibleSaveFormat.PluginData",true);
        int fields=0;
        foreach(var record in data.records){
            var payload=Activator.CreateInstance(dataType);
            var map=new Dictionary<string,object>();
            if(record.fields==null||record.fields.Length>512)continue;
            foreach(var x in record.fields)map.Add(x.key,ConvertValue(x));
            dataType.GetField("version").SetValue(payload,record.version);
            dataType.GetField("data").SetValue(payload,map);
            write.Invoke(null,new[]{file,record.id,payload});
            assigned.Add(record.id);
            if(!ReferenceEquals(read.Invoke(null,new[]{file,record.id}),payload))throw new InvalidDataException("Extension readback mismatch");
            fields+=map.Count;
        }
        Debug.Log($"EXTENDED bound records={assigned.Count} fields={fields}");
    }
    public void Dispose(){
        try{
            var map=(IDictionary)api.GetMethod("GetAllExtendedData",new[]{file.GetType().BaseType}).Invoke(null,new[]{file});
            foreach(var key in assigned)map?.Remove(key);
            Debug.Log("EXTENDED released="+assigned.Count);
        }catch(Exception e){Debug.LogWarning("EXTENDED release fallback "+e.GetBaseException().Message);}
        assigned.Clear();
    }
}
