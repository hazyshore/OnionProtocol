// Port of Hazyshore.VrcLibrary.MmdPlayer.VmdMotion. Keep tracks in frames
// and convert from MMD's -Z front into the preview's right-handed +Z front.
import * as T from "./vendor/model/three.js";

// Folder scans validate the same sections and values as playback, but only
// need track names and durations. Avoid retaining a Three.js object per key.
export function parseVmd(buffer,summary=false){
  const bytes=new Uint8Array(buffer),v=new DataView(buffer);
  if(bytes.length>64*1024*1024)throw Error("单个 VMD 不能超过 64 MB");
  const decoder=new TextDecoder("shift_jis");
  let at=0,total=0;
  function take(n){
    if(at+n>bytes.length)throw Error("VMD 不完整，无法读取关键帧");
    at+=n;return at-n;
  }
  function text(n){
    const i=take(n),a=bytes.subarray(i,i+n),end=a.indexOf(0);
    return decoder.decode(end<0?a:a.subarray(0,end)).normalize("NFKC");
  }
  const uint=()=>v.getUint32(take(4),true);
  const frame=()=>{
    const f=uint();
    if(f>30*60*60*4)throw Error("VMD 时间轴超过 4 小时");
    return f;
  };
  const num=()=>{
    const n=v.getFloat32(take(4),true);
    if(!Number.isFinite(n)||Math.abs(n)>1e6)throw Error("VMD 含有无效数值");
    return n;
  };
  function count(size,optional=false){
    if(optional&&at===bytes.length)return 0;
    const n=uint();
    total+=n;
    if(n*size>bytes.length-at||total>600000)throw Error("VMD 关键帧数量异常或文件不完整");
    return n;
  }
  const pos=()=>new T.Vector3(num(),num(),-num());
  const curve=n=>bytes.subarray(take(n),at);
  const bones=new Map(),expressions=new Map(),ik=new Map(),camera=[];
  function add(map,name,key){
    if(!map.has(name)){
      if(map.size>=8192)throw Error("VMD 轨道过多");
      map.set(name,[]);
    }
    if(!summary)map.get(name).push(key);
  }
  const header=text(30);
  if(header!=="Vocaloid Motion Data 0002"&&header!=="Vocaloid Motion Data file")throw Error("请选择 VMD 动作文件");
  const model=text(header.endsWith("file")?10:20);
  let danceEnd=0;
  for(let i=count(111);i--;){
    const name=text(15),f=frame();
    if(summary){
      for(let j=0;j<7;j++)num();
      take(64);add(bones,name);
    }else{
      const p=pos(),q=new T.Quaternion(-num(),-num(),num(),num()).normalize();
      add(bones,name,{f,p,q,curve:curve(64)});
    }
    danceEnd=Math.max(danceEnd,f);
  }
  for(let i=count(23);i--;){
    const name=text(15),f=frame();
    add(expressions,name,{f,value:num()});
    danceEnd=Math.max(danceEnd,f);
  }
  const cameraCount=count(61,true);
  let cameraEnd=0;
  for(let i=cameraCount;i--;){
    const f=frame();
    cameraEnd=Math.max(cameraEnd,f);
    if(summary){
      for(let j=0;j<7;j++)num();
      take(29);
    }else camera.push({f,distance:num(),p:pos(),angles:pos(),curve:curve(24),fov:uint(),ortho:!!bytes[take(1)]});
  }
  take(count(28,true)*28);
  take(count(9,true)*9);
  for(let i=count(9,true);i--;){
    const f=frame();take(1);
    for(let j=count(21);j--;)add(ik,text(20),{f,value:bytes[take(1)]});
  }
  if(summary)return {bones,expressions,cameraCount,duration:danceEnd/30,cameraDuration:cameraEnd/30};
  const order=(a,b)=>a.f-b.f;
  for(const map of [bones,expressions,ik])for(const track of map.values())track.sort(order);
  camera.sort(order);
  return {model,bones,expressions,ik,camera,cameraCount,duration:danceEnd/30,cameraDuration:cameraEnd/30};
}

function segment(keys,f){
  let lo=0,hi=keys.length;
  while(lo<hi){
    const mid=(lo+hi)>>>1;
    if(keys[mid].f<=f)lo=mid+1;else hi=mid;
  }
  const a=keys[Math.max(0,lo-1)],b=keys[Math.min(lo,keys.length-1)];
  return [a,b,a===b?0:(f-a.f)/(b.f-a.f)];
}

function cubic(t,a,b){
  const s=1-t;
  return 3*s*t*(s*a+t*b)+t*t*t;
}

export function ease(curve,channel,t,shot=false){
  if(t<=0||t>=1)return t;
  const i=shot?channel*4:channel;
  const x1=curve[i]/127,x2=curve[i+(shot?1:8)]/127;
  const y1=curve[i+(shot?2:4)]/127,y2=curve[i+(shot?3:12)]/127;
  if(x1===y1&&x2===y2)return t;
  let lo=0,hi=1;
  for(let j=0;j<12;j++){
    const mid=(lo+hi)/2;
    if(cubic(mid,x1,x2)<t)lo=mid;else hi=mid;
  }
  return cubic((lo+hi)/2,y1,y2);
}

function position(a,b,t,shot=false){
  const p=a.p.clone();
  for(const [i,key] of ["x","y","z"].entries())p[key]+=(b.p[key]-p[key])*ease(b.curve,i,t,shot);
  return p;
}
export function bone(keys,f){
  if(!keys)return {p:new T.Vector3(),q:new T.Quaternion()};
  const [a,b,t]=segment(keys,f);
  return {p:position(a,b,t),q:a.q.clone().slerp(b.q,ease(b.curve,3,t))};
}
export function ikOn(keys,f){
  return !keys||f<keys[0].f||!!segment(keys,f)[0].value;
}
export function weight(keys,f){
  if(!keys)return 0;
  const [a,b,t]=segment(keys,f);
  return Math.max(0,Math.min(1,a.value+(b.value-a.value)*t));
}
export function shotAt(keys,f,unit){
  const [a,b,progress]=segment(keys,f);
  const t=b.f-a.f===1?0:progress;
  const angles=a.angles.clone().lerp(b.angles,ease(b.curve,3,t,true));
  const q=new T.Quaternion().setFromAxisAngle(new T.Vector3(0,1,0),angles.y)
    .multiply(new T.Quaternion().setFromAxisAngle(new T.Vector3(1,0,0),angles.x))
    .multiply(new T.Quaternion().setFromAxisAngle(new T.Vector3(0,0,1),angles.z));
  const distance=(a.distance+(b.distance-a.distance)*ease(b.curve,4,t,true))*unit;
  const p=position(a,b,t,true).multiplyScalar(unit).add(new T.Vector3(0,0,-distance).applyQuaternion(q));
  const fov=Math.max(1,Math.min(179,a.fov+(b.fov-a.fov)*ease(b.curve,5,t,true)));
  return {p,q,fov,ortho:a.ortho?Math.max(.01,Math.abs(distance)*Math.tan(fov*Math.PI/360)):0};
}
