import { pngLut } from "../../../frontend/model-lut.js";
import { load } from "unity-asset-reader";
import { decodeImage, imageInfo, initTexture, isImage } from "unity-asset-reader-texture";

const square = 112;
let initialized;

function textureKey(name) {
  return name.trim().replaceAll("\\", "/").split("/").pop().replace(/\.[^.]+$/, "").toLowerCase();
}

async function decodeThumbnail(bytes, names) {
  const env = load(new Uint8Array(bytes));
  const wanted = new Set(names.map(textureKey));
  initialized ||= initTexture({ wasmPath: new URL("./wasm/", self.location.href).href });
  await initialized;
  for (const asset of env.assets("Texture2D", "Sprite")) {
    if (!isImage(asset) || !wanted.has(textureKey(asset.name || ""))) continue;
    try {
      const dimensions = imageInfo(asset);
      if (dimensions.width * dimensions.height > 16_000_000) continue;
      const { rgba, width, height } = await decodeImage(asset);
      const source = new OffscreenCanvas(width, height);
      source.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(rgba), width, height), 0, 0);
      const result = new OffscreenCanvas(square, square);
      const scale = Math.min(square / width, square / height);
      const w = Math.max(1, Math.round(width * scale));
      const h = Math.max(1, Math.round(height * scale));
      result.getContext("2d").drawImage(source, (square - w) / 2, (square - h) / 2, w, h);
      return await result.convertToBlob({ type: "image/png" });
    } catch {
      // A later matching sprite or texture can still supply the preview.
    }
  }
  return null;
}

// A background gallery uses one short-lived worker per bundle. Decode each
// landscape once, then release the archive and the full-size pixel buffers.
async function backgrounds(bytes) {
  const env = load(new Uint8Array(bytes));
  initialized ||= initTexture({ wasmPath: new URL("./wasm/", self.location.href).href });
  await initialized;
  const assets = [...env.assets("Texture2D")].filter(asset =>
    /^bg_(?!op$)[a-z0-9_]+$/i.test(asset.name) && isImage(asset));
  assets.sort((a,b)=>a.name.localeCompare(b.name));
  const source = new OffscreenCanvas(1,1), thumb = new OffscreenCanvas(192,108);
  for (const asset of assets.slice(0,64)) {
    try {
      const size = imageInfo(asset);
      if (size.width < 640 || size.width <= size.height || size.width * size.height > 8_400_000) continue;
      const {rgba,width,height} = await decodeImage(asset);
      source.width = width;
      source.height = height;
      source.getContext("2d",{alpha:false}).putImageData(new ImageData(new Uint8ClampedArray(rgba),width,height),0,0);
      thumb.getContext("2d").drawImage(source,0,0,192,108);
      self.postMessage({name:asset.name,thumb:await thumb.convertToBlob(),
        image:await source.convertToBlob({type:"image/jpeg",quality:.96})});
    } catch {
      // Unsupported texture formats should not hide other scenes.
    }
  }
}

// decodeImage returns top-down image rows. Unity samples a linear RGB
// atlas from the bottom row, including hardware sRGB decoding on tagged mods.
async function filters({bytes,names}) {
  const env=load(new Uint8Array(bytes));
  const wanted=new Set(names.map(name=>name.toLowerCase()));
  initialized ||= initTexture({wasmPath:new URL("./wasm/",self.location.href).href});
  await initialized;
  const linear=Uint8Array.from({length:256},(_,v)=>Math.round(255*(v<=10?v/3294.6:((v/255+.055)/1.055)**2.4)));
  for(const asset of env.assets("Texture2D")){
    const name=asset.name?.toLowerCase();
    if(!wanted.has(name))continue;
    try{
      const info=imageInfo(asset);
      if(info.width!==info.height**2||info.height<2||info.height>64)continue;
      const {rgba}=await decodeImage(asset);
      const srgb=info.colorSpace?.toLowerCase()==="srgb";
      if(srgb)for(let i=0;i<rgba.length;i++)rgba[i]=linear[rgba[i]];
      const rgb=pngLut(info.width,info.height,rgba);
      self.postMessage({name,rgb},[rgb.buffer]);
      wanted.delete(name);
      if(!wanted.size)break;
    }catch{ /* Skip malformed textures individually. */ }
  }
}

self.onmessage = async ({ data }) => {
  try {
    if(data.mode==="filters"){
      await filters(data);
      self.postMessage(null);
      return;
    }
    if (data.mode === "backgrounds") {
      await backgrounds(data.bytes);
      self.postMessage(null);
      return;
    }
    if (data.mode === "sb3u") {
      const bytes = data.url ? await bundleChunks(data.url,data.size) : data.bytes;
      self.postMessage({ hash: sb3u(bytes) });
      return;
    }
    if (data.mode === "fingerprint") {
      const bytes = data.url ? await bundleChunks(data.url,data.size) : data.bytes;
      self.postMessage(await fingerprint(bytes));
      return;
    }
    const blob = await decodeThumbnail(data.bytes, data.names);
    self.postMessage(blob);
  } catch (error) {
    self.postMessage(data.mode==="sb3u" ? {hash:0} : data.mode==="fingerprint"?{error:String(error?.message||error)}:null);
  }
};

async function bundleChunks(url,size) {
  const chunkSize = 8 * 1024 * 1024;
  if (!Number.isSafeInteger(size) || size < 1 || size > 2 * 1024 ** 3) throw new Error("Unity 资源包大小无效");
  const data = new Uint8Array(size);
  for (let offset=0;offset<size;offset+=chunkSize) {
    const response = await fetch(`${url}?chunk=${offset/chunkSize}`);
    if (!response.ok) throw new Error((await response.text()).trim() || "无法读取 Unity 资源包");
    const part = new Uint8Array(await response.arrayBuffer());
    if (part.length!==Math.min(chunkSize,size-offset)) throw new Error("Unity 资源包分块长度无效");
    data.set(part,offset);
  }
  return data;
}

function sb3u(bytes) {
  const env = load(bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes));
  let first = 5381, second = 5381, index = 0, objects = 0;
  for (const object of env.objects) {
    let data;
    try {
      data = object.readTypeTree();
    } catch {
      try { data = object.read(); } catch { continue; }
    }
    const name = data?.m_Name || data?.name || "";
    // V2 reads ClassIDType.class_id from UnityPy's enum, which defaults to zero.
    const line = String(object.pathId) + "\0" + "0\0" + "0\0" + name + "\n";
    for (const char of line) {
      const odd = index % 2;
      const code = char.codePointAt(0) || index - odd;
      if (odd) second = (Math.imul(second, 33) ^ code) >>> 0;
      else first = (Math.imul(first, 33) ^ code) >>> 0;
      index++;
    }
    objects++;
  }
  return objects ? (first + Math.imul(second, 1566083941)) >>> 0 : 0;
}

async function fingerprint(bytes) {
  const env = load(bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes));
  const signatures = [];
  for (const object of env.objects) {
    object.position = 0;
    const raw = object.readBytes(object.byteSize);
    signatures.push([String(object.pathId), object.type, object.byteSize, await sha256(raw)]);
  }
  const containers = [];
  for (const bundle of env.assets("AssetBundle")) {
    for (const asset of bundle.data.container || []) {
      containers.push(JSON.stringify(asset, (key, value) => typeof value === "bigint" ? String(value) : value));
    }
  }
  signatures.sort((left,right) => JSON.stringify(left).localeCompare(JSON.stringify(right)));
  containers.sort();
  const digest = await sha256(new TextEncoder().encode(JSON.stringify([signatures,containers])));
  return { digest, objects:signatures.length };
}

async function sha256(raw) {
  const result = await crypto.subtle.digest("SHA-256",raw);
  return Array.from(new Uint8Array(result), (byte) => byte.toString(16).padStart(2,"0")).join("");
}
