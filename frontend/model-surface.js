import {bindCharacter} from "./model-character.js";
import {unityEffects,frameMeter,compatibilityShadow} from "./model-unity-frame.js";
import {unityMaterial,liningSurface} from "./model-unity-material.js";
import * as T from "./vendor/model/three.js";

// Bind the live V3 skeleton to the scene exported for Unity. Rigid parts
// use their local transform because the turntable is sent separately.
export function nativeSurface(meshes,rig,materialSession,canvas,present,{layout,url,fps,onReady,onError,waiting}) {
  const {parts,bones}=bindCharacter(layout,meshes,rig);
  canvas.dataset.unityLinked=String(parts.filter(Boolean).length);
  // Matches SharedSurface.PumpSurface. Camera/lighting, contact shadows
  // and floor are followed by one visibility flag per mesh and joint TRS.
  const header=48;
  const simulation=layout.clipSampling?6:layout.rig?3:0;
  const extended=new Float32Array(header+parts.length+10*bones.length+simulation+5+14+1+4+5);
  const pose=extended.subarray(0,-29);
  const pos=new T.Vector3(),q=new T.Quaternion(),scale=new T.Vector3();
  function pack({camera,floor,hairUp,root,eyeShape,mouthShape,openness,lips,lightingOptions:fx,playing,physics},width,height) {
    const [w,h]=present.requestSize(playing&&fx.adaptive);
    const ratio=Math.min(1,4096/Math.max(w,h),Math.sqrt(3145728/(w*h)));
    const {Eyes,Mouths}=layout.expressions;
    const deg=180/Math.PI, p=camera.position, t=root.position;
    const native=document.getElementById("model-native-lighting").checked;
    pose.set([Math.max(1,Math.floor(w*ratio)),Math.max(1,Math.floor(h*ratio)),
      p.x,p.y,-p.z,-camera.rotation.x*deg,t.x,t.y,-t.z,-root.rotation.y*deg,
      camera.fov,camera.aspect,camera.userData?.vmd?.shift??camera.projectionMatrix.elements[8],
      Eyes?.findIndex(v=>v.Key===eyeShape)??0,Mouths?.findIndex(v=>v.Key===mouthShape)??0,openness,lips,
      fx.angle,...fx.lighting.key,Math.atan2(fx.lighting.height*(fx.style>=3 ? .52 : 1),2.8)*deg,
      native?2:0,fx.line*.001,
      ...fx.lighting.fill,fx.style,fx.gloss,compatibilityShadow(fx,native),fx.shadowTone,fx.softness*.24,fx.skinShadow,
      fx.shadows?1:0,fx.line,hairUp.x,hairUp.y,-hairUp.z,width,height,
      fx.post.enabled?fx.post.occlusion:0,floor.position.x,floor.position.y,-floor.position.z,
      floor.scale.x,floor.scale.y,fx.hiddenGarments,0]);
    for(let i=0;i<parts.length;i++)pose[header+i]=parts[i]?.visible===false?0:1;
    let at=header+parts.length;
    for(const m of bones){
      if(m){
        m.decompose(pos,q,scale);
        pose[at]=pos.x;pose[at+1]=pos.y;pose[at+2]=-pos.z;
        pose[at+3]=-q.x;pose[at+4]=-q.y;pose[at+5]=q.z;pose[at+6]=q.w;
        scale.toArray(pose,at+7);
      }
      at+=10;
    }
    if(simulation)pose.set(layout.clipSampling?physics:physics.slice(0,3),at);
  }
  const meshIndex=new Map(parts.map((m,i)=>[m,i]));
  let sent=-1,lastMotion=null;
  async function changeClip(motion,effects){
    const data=motion?motion.encode(effects):new ArrayBuffer(0);
    const response=await fetch(url+"&clip",{method:"POST",body:data,cache:"no-store"});
    if(!response.ok)throw Error("Unity 动作曲线传输失败");
    lastMotion=motion;
  }
  async function sendDrafts(){
    const version=materialSession.version;
    if(sent===version)return;
    const entries=[],images=[],files=new Map();
    for(const g of materialSession.groups.values()){
      if(!g.changes?.length)continue;
      for(const change of g.changes)if(change.file&&!files.has(change.bitmap)){
        files.set(change.bitmap,images.length);
        images.push(change.file);
      }
      for(const b of g.bindings){
        const part=meshIndex.get(b.mesh);
        if(part==null)continue;
        // -1 means keep the card texture. Non-negative indices point only
        // into the current user-selected PNG array.
        const data=unityMaterial(b.mesh.material[b.index],b.source,0,m=>files.get(m?.image)??-1);
        const {slots,instance}=layout.meshes[part];
        if(!slots)entries.push({part,slot:b.index,data});
        else slots.forEach((sourceSlot,slot)=>{
          if(sourceSlot===b.index)entries.push({part,instance,slot,
            data:b.mesh.geometry.groups[slot]?.lining?liningSurface(data,b.source):data});
        });
      }
    }
    if(sent>=0||entries.length||version>0){
      const png=await Promise.all(images.map(file=>new Promise((resolve,reject)=>{
        const input=new FileReader();
        input.onload=()=>resolve(input.result.split(",")[1]);
        input.onerror=()=>reject(input.error);
        input.readAsDataURL(file);
      })));
      if(closed)return;
      const response=await fetch(url+"&draft",{method:"POST",body:JSON.stringify({entries,png})});
      if(!response.ok)throw Error("Unity 材质更新失败");
    }
    sent=version;
  }
  const meter=frameMeter(fps);
  let closed=false,busy=false,pending=null,shown=true,generation=0;
  function visible(show){
    if(shown===show)return;
    shown=show;
    generation++;
    pending=null;
  }
  async function request(state) {
    if(closed||!shown)return;
    if(busy){pending=state;return;}
    // A queued pose may run after the page is hidden. Unity uses these CSS
    // dimensions to scale outlines and post effects, even at a fixed resolution.
    const {clientWidth:width,clientHeight:height}=canvas;
    if(!width||!height)return;
    const token=generation;
    const stale=()=>closed||token!==generation;
    busy=true;
    try{
      // Snapshot the rig with its own clock. Uploading edited textures can
      // yield while the next animation frame is already changing the rig.
      pack(state,width,height);
      if(layout.clipSampling)pose[pose.length-1]=state.motion?.phase(state.time)??0;
      const shot=state.camera.userData?.vmd;
      if(shot){
        const {x,y,z,w}=state.camera.quaternion;
        pose[47]=1;
        extended.set([-x,-y,z,w,shot.ortho],pose.length);
      }
      let length=pose.length+(shot?5:0);
      pose[47]+=8;
      // The edge darkening covers every transparent margin. Applying it
      // after transport lets empty background rows remain empty.
      const effects=unityEffects(state.lightingOptions,pose[0]/width);
      const vignette=effects[0]?effects[12]:0;
      effects[12]=0;
      extended.set(effects,length);
      length+=14;
      if(layout.expressions.Brows&&Number.isFinite(state.browOpen)){
        pose[47]+=16;
        extended[length++]=state.browOpen;
      }
      if(state.mix){
        const {eye,mouth,eyeWeight,mouthWeight}=state.mix;
        const {Eyes,Mouths}=layout.expressions;
        pose[47]+=4;
        extended.set([Math.max(0,Eyes?.findIndex(v=>v.Key===eye)??0),
          Math.max(0,Mouths?.findIndex(v=>v.Key===mouth)??0),eyeWeight,mouthWeight],length);
        length+=4;
      }
      if(state.irisShift||Number.isFinite(state.time)){
        pose[47]+=2;
        if(state.irisShift)extended.set(state.irisShift,length);
        else extended.fill(0,length,length+4);
        extended[length+4]=state.time||0;
        length+=5;
      }
      const [w,h]=pose;
      if(layout.clipSampling&&lastMotion!==state.motion)await changeClip(state.motion,state.poseEffects);
      if(stale())return;
      if(sent!==materialSession.version)await sendDrafts();
      if(stale())return;
      const response=await fetch(url,{method:"POST",body:extended.subarray(0,length),cache:"no-store"});
      if(!response.ok)throw Error((await response.text())||"Unity 画面传输中断 ("+response.status+")");
      const packed=new Uint32Array(await response.arrayBuffer());
      if(stale()||width!==canvas.clientWidth||height!==canvas.clientHeight)return;
      if(!present.draw(packed,w,h,vignette))return;
      meter.present();
      if(fps){
        const title=w+" × "+h+" · "+(present.reduced?"动态分辨率，暂停可查看原分辨率":"实际更新帧率，静止时按需刷新");
        if(fps.title!==title)fps.title=title;
      }
      if(!api.ready){api.ready=true;onReady();}
    }catch(e){if(!stale())onError(e);}
    finally{
      busy=false;
      if(pending&&!closed){const next=pending;pending=null;void request(next);}
    }
  }
  const api={ready:false,waiting,request,visible,dispose(){
    closed=true;pending=null;
    meter.dispose();
    delete canvas.dataset.unityLinked;
  }};
  return api;
}
