using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;

// Large PNGs may include hundreds of MB of textures. Hash the same open
// stream the native card reader will consume, without materializing a copy.
internal static class CardDigest {
    const string Lib="bcrypt.dll";
    [DllImport(Lib,CharSet=CharSet.Unicode,ExactSpelling=true)]
    static extern int BCryptOpenAlgorithmProvider(out IntPtr alg,string name,string provider,uint flags);
    [DllImport(Lib)] static extern int BCryptCloseAlgorithmProvider(IntPtr alg,uint flags);
    [DllImport(Lib)] static extern int BCryptCreateHash(IntPtr alg,out IntPtr hash,IntPtr state,uint stateSize,IntPtr key,uint keySize,uint flags);
    [DllImport(Lib)] static extern int BCryptHashData(IntPtr hash,[In]byte[] buffer,uint count,uint flags);
    [DllImport(Lib)] static extern int BCryptFinishHash(IntPtr hash,[Out]byte[] digest,uint size,uint flags);
    [DllImport(Lib)] static extern int BCryptDestroyHash(IntPtr hash);
    static void Check(int status){if(status!=0)throw new CryptographicException(status);}
    static byte[] Hash(Stream stream){
        Check(BCryptOpenAlgorithmProvider(out var alg,"SHA256",null,0));
        try{
            Check(BCryptCreateHash(alg,out var hash,IntPtr.Zero,0,IntPtr.Zero,0,0));
            try{
                var buffer=new byte[256*1024];
                int n;
                while((n=stream.Read(buffer,0,buffer.Length))!=0)Check(BCryptHashData(hash,buffer,(uint)n,0));
                var result=new byte[32];
                Check(BCryptFinishHash(hash,result,32,0));
                return result;
            }finally{BCryptDestroyHash(hash);}
        }finally{BCryptCloseAlgorithmProvider(alg,0);}
    }
    public static bool Matches(Stream stream,string expected){
        byte[] hash;
        try{hash=Hash(stream);}
        catch(Exception ex) when(ex is CryptographicException||ex is DllNotFoundException||ex is EntryPointNotFoundException){
            stream.Position=0;
            using(var sha=SHA256.Create())hash=sha.ComputeHash(stream);
        }
        return string.Equals(BitConverter.ToString(hash).Replace("-",""),expected,StringComparison.OrdinalIgnoreCase);
    }
}
