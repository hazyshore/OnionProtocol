"""Local asset lookup. Catalog rows and archive paths are data, never code."""
from functools import lru_cache
from bisect import bisect_right
import mmap
from pathlib import Path, PurePosixPath
import re
import struct
import zipfile
from io import BytesIO, BufferedReader, RawIOBase
from PIL import Image

import lz4.block
import msgpack
import UnityPy
from UnityPy.files import SerializedFile
from UnityPy.streams import EndianBinaryReader


def relative(name):
    key=name.replace("\\","/").removeprefix("abdata/")
    if (not key or ":" in key or "\0" in key or any(p in ("","..",".") for p in key.split("/"))
            or not key.lower().endswith(".unity3d")):
        raise ValueError("资源包路径无效")
    return key


def under(root,name):
    path=(root/relative(name)).resolve()
    if not path.is_relative_to(root):raise ValueError("资源路径越界")
    return path


def script_bytes(obj):
    return obj.read().m_Script.encode("utf8","surrogateescape")


def index(view):
    """Read only the directory of a UnityFS file. Return data start and block map."""
    if bytes(view[:8])!=b"UnityFS\0":raise ValueError("not UnityFS")
    header=bytes(view[:256])
    version=struct.unpack_from(">I",header,8)[0]
    at=header.index(b"\0",header.index(b"\0",12)+1)+1
    size,packed,plain,flags=struct.unpack_from(">QIII",header,at)
    at+=20
    if version>=7:at=(at+15)&~15
    start=size-packed if flags&128 else at
    if not (0<plain<=8<<20 and 0<packed<=8<<20 and start>=at and start+packed<=size<=len(view)):
        raise ValueError("bad directory")
    data=bytes(view[start:start+packed])
    codec=flags&63
    if codec in (2,3):data=lz4.block.decompress(data,uncompressed_size=plain)
    elif codec:raise NotImplementedError("directory codec")
    if len(data)!=plain:raise ValueError("directory length")
    if not flags&128:at+=packed
    if flags&512:at=(at+15)&~15
    count=struct.unpack_from(">I",data,16)[0]
    if count>100000 or 24+count*10>plain:raise ValueError("block count")
    blocks=list(struct.iter_unpack(">IIH",data[20:20+count*10]))
    off=20+count*10
    n=struct.unpack_from(">I",data,off)[0];off+=4
    if n>4096:raise ValueError("too many serialized files")
    total=sum(x for x,y,f in blocks)
    if total>2048<<20 or at+sum(y for x,y,f in blocks)>size:raise ValueError("bundle size")
    entries=[]
    for _ in range(n):
        pos,length,kind=struct.unpack_from(">QQI",data,off);off+=20
        end=data.index(0,off)
        name=data[off:end].decode("utf8");off=end+1
        if pos+length>total:raise ValueError("bundle range")
        entries.append((name,pos,length,kind))
    return at,blocks,entries


def mapped(path):
    with path.open("rb") as f:
        if path.stat().st_size>2048<<20:raise ValueError("资源包太大")
        return mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ)


class BundleBlocks:
    """One shared, seekable block directory. Keep at most one decoded block."""
    def __init__(self,blob,at,blocks):
        self.source=memoryview(blob)
        self.blocks=[]
        self.ends=[]
        self.cached=-1
        self.data=b""
        offset=0
        for plain,packed,flags in blocks:
            codec=flags&63
            if (codec not in (0,2,3) or plain>64<<20 or not plain or not packed or
                    (not codec and packed!=plain) or at<0 or at+packed>len(blob)):
                raise ValueError("invalid UnityFS block")
            self.blocks.append((at,packed,plain,codec))
            offset+=plain
            self.ends.append(offset)
            at+=packed

    def block(self,i):
        if self.cached!=i:
            at,packed,plain,codec=self.blocks[i]
            data=self.source[at:at+packed]
            if codec:
                try:data=memoryview(lz4.block.decompress(data,uncompressed_size=plain))
                except lz4.block.LZ4BlockError as e:raise ValueError("invalid compressed block") from e
                if len(data)!=plain:raise ValueError("short UnityFS block")
            self.cached=i
            self.data=data
        return self.data


class BundleSlice(RawIOBase):
    """Restrict the Unity reader to the requested serialized file or .resS."""
    def __init__(self,blocks,start,length):
        super().__init__()
        if start<0 or length<0 or not blocks.ends or start+length>blocks.ends[-1]:
            raise ValueError("invalid UnityFS entry")
        self.blocks=blocks
        self.start=start
        self.length=length
        self.pos=0

    def readable(self):return True
    def seekable(self):return True
    def tell(self):return self.pos

    def seek(self,offset,whence=0):
        if whence not in (0,1,2):raise ValueError("seek mode")
        n=(0,self.pos,self.length)[whence]+offset
        if n<0:raise ValueError("negative seek")
        self.pos=n
        return n

    def readinto(self,dest):
        view=memoryview(dest).cast("B")
        size=max(0,min(len(view),self.length-self.pos))
        n=0
        while n<size:
            at=self.start+self.pos
            i=bisect_right(self.blocks.ends,at)
            data=self.blocks.block(i)
            first=at-(self.blocks.ends[i-1] if i else 0)
            count=min(len(data)-first,size-n)
            view[n:n+count]=data[first:first+count]
            self.pos+=count
            n+=count
        return n


def unpack(blob):
    """Keep uncompressed .resS data file-backed, especially for KKS clothing."""
    env=UnityPy.Environment()
    try:
        at,blocks,entries=index(blob)
    except NotImplementedError:
        return UnityPy.load(bytes(blob))
    compressed=any((f&63) or x!=y for x,y,f in blocks)
    if compressed and any((f&63) not in (0,2,3) for _,_,f in blocks):
        return UnityPy.load(bytes(blob))
    # A 32 MiB LZ4 zipmod can contain a 1.3 GiB serialized file, most
    # of which belongs to other characters. Never inflate that whole file.
    directory=BundleBlocks(blob,at,blocks) if compressed else None
    view=memoryview(blob)
    for name,start,length,kind in entries:
        data=BufferedReader(BundleSlice(directory,start,length),65536) if directory else view[at+start:at+start+length]
        reader=EndianBinaryReader(data)
        item=SerializedFile(reader,env,name=name) if kind&4 else reader
        env.files[name]=item
        env.register_cab(name,item)
    return env


def files(env):
    return [f for f in env.cabs.values() if isinstance(f,SerializedFile)]


def normalized(asset):
    return PurePosixPath(asset).name.lower().removesuffix(".prefab")


def find(env,asset,kind="GameObject",*,equivalent=None,choose=None):
    wanted=normalized(asset)
    matches=[]
    exact=[]
    for file in files(env):
        for path,ptr in file.container.items():
            if not ptr.file_id and normalized(path)==wanted:
                obj=file.objects.get(ptr.path_id)
                if obj and obj.type.name==kind:
                    matches.append(obj)
                    if path.lower()==asset.lower():exact.append(obj)
    if exact:matches=exact
    if not matches:
        matches=[o for f in files(env) for o in f.objects.values()
                 if o.type.name==kind and (o.peek_name() or "").lower()==wanted]
    choices=list({(o.assets_file.name,o.path_id):o for o in matches}.values())
    if len(choices)!=1:
        if (kind=="GameObject" and 1<len(choices)<=4 and
                all(o.assets_file is choices[0].assets_file for o in choices)):
            if choose and "/" not in asset and "\\" not in asset:
                selected=choose(choices)
                if any(selected is obj for obj in choices):return selected
            if equivalent and equivalent(choices):return choices[0]
        raise LookupError(f"{kind} {asset} 匹配到 {len(matches)} 项")
    return matches[0]


@lru_cache(maxsize=3)
def _catalog(entries):
    result={}
    for file,_,_ in entries:
        env=UnityPy.load(Path(file).read_bytes())
        for o in env.objects:
            if o.type.name!="TextAsset":continue
            raw=script_bytes(o)
            if len(raw)>16<<20 or b"ChaListData" not in raw[:80]:continue
            row=msgpack.unpackb(raw,strict_map_key=False)
            category=int(row["categoryNo"])
            for values in row["dictList"].values():
                entry=dict(zip(row["lstKey"],values))
                if entry.get("ID","").isdigit():result[category,int(entry["ID"])]=entry
    return result


def catalog(root):
    entries=sorted((root/"list/characustom").glob("*.unity3d"))
    return _catalog(tuple((str(p),p.stat().st_size,p.stat().st_mtime_ns) for p in entries))


@lru_cache(4)
def cab_index(root):
    result={}
    for p in (root/"chara").glob("*.unity3d"):
        try:
            with mapped(p) as source:
                for name,_,_,kind in index(source)[2]:
                    if kind&4:result[name.lower()]=p.relative_to(root).as_posix()
        except (ValueError,NotImplementedError,struct.error,OSError):continue
    return result


class Assets:
    def __init__(self,root):
        self.root=(Path(root)/"abdata").resolve(strict=True)
        self.rows=catalog(self.root)
        self.opened={}
        self.cabs={}
        self.origins={}
        self.warnings=[]
        self.dependencies=set()

    def bundle(self,key,archive=None):
        name=relative(key)
        token=(name.lower(),archive)
        if token in self.opened:return self.opened[token]
        if archive:
            path=Path(archive)
            if not path.is_absolute() or path.suffix.lower() not in (".zipmod",".zip"):
                raise ValueError("无效的 Mod 包")
            with zipfile.ZipFile(path) as z:
                wanted="abdata/"+name.lower()
                matches=[i for i in z.infolist() if i.filename.replace("\\","/").lower()==wanted]
                if not matches:return self.bundle(name)
                if len(matches)!=1 or matches[0].file_size>512<<20:raise ValueError("Mod 资源不唯一或过大")
                blob=z.read(matches[0])
        else:
            path=under(self.root,name)
            blob=mapped(path)
        self.dependencies.add(path)
        env=unpack(blob)
        for f in files(env):
            self.cabs[f.name.lower(),archive]=f
            self.origins[id(f)]=archive
        self.opened[token]=env
        return env

    def loose(self,archive,bundle,asset):
        """Sideloader also exposes PNGs inside an archive as virtual bundle leaves."""
        if not archive or not bundle or not asset or asset in ("0","none"):return None
        if not re.fullmatch(r"[^/\\\\:\x00]{1,220}",asset):return None
        try:path="abdata/"+relative(bundle)[:-8]+"/"+asset.removesuffix(".png")+".png"
        except ValueError:return None
        name=Path(archive)
        if not name.is_absolute() or name.suffix.lower() not in (".zipmod",".zip"):return None
        with zipfile.ZipFile(name) as z:
            candidates=[i for i in z.infolist() if i.filename.replace(chr(92),"/").casefold()==path.casefold()]
            if len(candidates)!=1 or candidates[0].file_size>48<<20:return None
            with Image.open(BytesIO(z.read(candidates[0]))) as img:
                if img.format!="PNG" or img.width*img.height>33554432 or max(img.size)>8192:
                    raise ValueError("无效的 Mod 贴图")
                self.dependencies.add(name)
                img.thumbnail((2048,2048),Image.Resampling.BILINEAR)
                return img.convert("RGBA")

    def obj(self,ptr):
        if not ptr or not ptr.path_id:return None
        file=ptr.assetsfile
        if ptr.file_id:
            if not 1<=ptr.file_id<=len(file.externals):return None
            cab=file.externals[ptr.file_id-1].path.replace("\\","/").split("/")[-1].lower()
            archive=self.origins.get(id(file))
            dependency=self.cabs.get((cab,archive)) or self.cabs.get((cab,None))
            if not dependency:
                path=cab_index(self.root).get(cab)
                if path:self.bundle(path)
                dependency=self.cabs.get((cab,None))
            if dependency is None:return None
            file=dependency
        return file.objects.get(ptr.path_id)

    def piece(self,entry):
        category=entry.get("categoryNo")
        if entry.get("missingZipmod"):return None
        if entry.get("path") and entry.get("asset"):
            data=dict(entry.get("runtimeTextures") or {})
            data.update(MainData=entry["asset"],MainAB=relative(entry["bundle"]))
        else:
            data=self.rows.get((category,entry["slot"]))
        if not data or data.get("MainData") in ("","0","p_dummy",None):return None
        return data
