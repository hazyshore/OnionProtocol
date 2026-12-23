// Read a bounded clip in the local preview worker's curve format.
export function motionSource(data) {
  const clip=data?.source??data;
  const fail=()=>{throw Error("动作格式无效，请选择含骨骼绑定和采样曲线的动作 JSON");};
  const valid=v=>Number.isFinite(v)&&Math.abs(v)<1e12;
  const natural=v=>Number.isSafeInteger(v)&&v>=0;
  if (!clip||!Array.isArray(clip.bindings)||!clip.bindings.length||clip.bindings.length>4096 ||
      !valid(clip.speed)||!valid(clip.start)||!(clip.duration>0&&clip.duration<=3600)||!valid(clip.duration)) fail();
  const {stream,dense,constant}=clip;
  let count=0;
  for (const binding of clip.bindings) {
    if (!Array.isArray(binding)||!natural(binding[0])||![1,2,3].includes(binding[1])) fail();
    count+=binding[1]===2?4:3;
  }
  if (!Array.isArray(stream)||!Array.isArray(constant)||!constant.every(valid)||
      !dense||!natural(dense.frames)||!natural(dense.count)||!valid(dense.rate)||!valid(dense.begin)||
      !Array.isArray(dense.values)||dense.values.length!==dense.frames*dense.count||
      !dense.values.every(valid)||dense.count>0&&!dense.frames||stream.length+dense.count+constant.length!==count) fail();
  for(const keys of stream) {
    if (!Array.isArray(keys)||!keys.length) fail();
    let previous=-Infinity;
    for (const key of keys) {
      if (!Array.isArray(key)||key.length!==5||!Number.isFinite(key[0])||key[0]<previous||!key.slice(1).every(valid)) fail();
      previous=key[0];
    }
  }
  return clip;
}

// Pose files are data, never Unity components. A static pose may carry
// only named FK bones, or a frozen Studio animation with FK overrides.
export function libraryMotion(data){
  const source=data?.source;
  if(!source?.static)return motionSource(data);
  if(!Number.isFinite(source.time)||!Array.isArray(source.rotations)||source.rotations.length>4096||
     !source.rotations.every(x=>typeof x.name==="string"&&x.name.length<=4096&&
       Array.isArray(x.rot)&&x.rot.length===3&&x.rot.every(v=>Number.isFinite(v)&&Math.abs(v)<1e6))){
    throw Error("姿势数据无效");
  }
  return {...source,base:source.base?motionSource(source.base):null};
}

// Transfer the original curve channels once per clip. Tracks use the same
// resolved rig indices as the sampler which provides contact and camera data.
// A static pose, MMD or an oversized import stays on the full-pose protocol.
export function encodeUnityClip(source,tracks,effects){
  const bound=tracks.filter(track=>!effects?.owns(track.bone));
  if(!bound.length)return new ArrayBuffer(0);
  const {stream,dense,constant}=source;
  const keys=stream.reduce((n,curve)=>n+curve.length,0);
  const words=8+bound.length*7+stream.length+5*keys+dense.values.length+constant.length;
  if(words>8*1024*1024||bound.length>4096||stream.length+dense.count+constant.length>16384)
    return new ArrayBuffer(0);
  const data=new Float32Array(words);
  data.set([1,bound.length,stream.length,dense.count,dense.frames,dense.begin,dense.rate,constant.length]);
  let at=8;
  for(const {index,type,offset,base,rest,adjustment} of bound){
    data[at++]=index;
    data[at++]=type;
    data[at++]=offset;
    if(type===1){
      for(let i=0;i<3;i++)data[at+i]=base.position[i]-rest.position[i];
    }else if(type===3){
      for(let i=0;i<3;i++)data[at+i]=base.scale[i]/(rest.scale[i]||1);
    }else{
      if(adjustment)adjustment.toArray(data,at);
      else data[at+3]=1;
    }
    at+=4;
  }
  for(const curve of stream){
    if(!curve.length)return new ArrayBuffer(0);
    data[at++]=curve.length;
    for(const key of curve){
      data.set(key,at);
      at+=5;
    }
  }
  data.set(dense.values,at);
  data.set(constant,at+dense.values.length);
  return data.every(Number.isFinite)?data.buffer:new ArrayBuffer(0);
}
