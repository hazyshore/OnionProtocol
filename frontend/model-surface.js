import {bindCharacter} from "./model-character.js";
import {unityEffects,frameMeter} from "./model-unity-frame.js";
import {unityMaterial,liningSurface,paintedHairTint,garmentShaderDraft} from "./model-unity-material.js";
import * as T from "./vendor/model/three.js";

// Frames arrive in submission order. Limit outstanding work in request()
// and return to the normal app transport on connection failure.
const deltaProtocol="onion.rgba.v1";
export function frameStream(address,delta=false){
  if(typeof WebSocket==="undefined"||!/^ws:\/\/127\.0\.0\.1:\d{1,5}\/[a-zA-Z0-9]+$/.test(address))return null;
  let socket,closed=false;
  const waiting=[];
  try{socket=delta?new WebSocket(address,deltaProtocol):new WebSocket(address);}catch{return null;}
  socket.binaryType="arraybuffer";
  function close(){
    if(closed)return;
    closed=true;
    socket.close();
    for(const entry of waiting.splice(0))entry.reply(null);
  }
  socket.onclose=socket.onerror=close;
  socket.onmessage=event=>waiting.shift()?.reply(event.data);
  return {
    get ready(){return !closed&&socket.readyState===1;},
    get delta(){return socket.protocol===deltaProtocol;},
    // Do not add a fourth pose on slower machines where it would just
    // increase input lag. Keep the legacy limit during a long transfer.
    get lowLatency(){return !waiting.length||performance.now()-waiting[0].at<24;},
    send(data){
      return new Promise(resolve=>{
        const timeout=setTimeout(close,6000);
        waiting.push({at:performance.now(),reply(frame){clearTimeout(timeout);resolve(frame);}});
        try{socket.send(data);}catch{close();}
      });
    },close
  };
}

// WebView can deliver several socket messages between two refreshes.
// Pace completed frames against the display. Never let a burst build an
// unbounded delay or charge the FPS counter for discarded frames.
export function playbackPresenter(clock=()=>performance.now()){
  const queue=[];
  let raf=0,last=-Infinity,lastPaint=-Infinity;
  // Delta packets must advance the reference even when not presented.
  function discard(){queue.shift().skip?.();}
  function paint(now){
    raf=0;
    if(!queue.length)return;
    const wall=clock();
    // Pace a burst already waiting at the previous refresh. A new frame
    // delivered since then needn't wait an extra refresh at 200+ Hz.
    // Never age out a scheduled frame while the next one is still early.
    // An immediate camera update supersedes all waiting timed frames.
    const scheduled=queue[0].due>0;
    while(queue.length>1&&queue[1].due<=now&&(queue[0].due||wall-queue[0].arrived>14))discard();
    const first=queue[0];
    if(first.due?now>=first.due:
       scheduled||first.arrived>lastPaint||now-last>=5.4||queue.length===3||wall-first.arrived>=10){
      last=now;lastPaint=wall;
      queue.shift().show();
    }
    if(queue.length)raf=requestAnimationFrame(paint);
  }
  return {
    push(show,skip,due=0){
      if(queue.length===3)discard();
      queue.push({arrived:clock(),show,skip,due});
      if(!raf)raf=requestAnimationFrame(paint);
    },
    clear(){
      if(raf)cancelAnimationFrame(raf);
      while(queue.length)discard();
      raf=0;last=lastPaint=-Infinity;
    }
  };
}

// Bind the live V3 skeleton to the scene exported for Unity. Rigid parts
// use their local transform because the turntable is sent separately.
export function nativeSurface(meshes,rig,materialSession,canvas,present,{layout,url,fps,onReady,onError,waiting}) {
  const {parts,bones}=bindCharacter(layout,meshes,rig);
  canvas.dataset.unityLinked=String(parts.filter(Boolean).length);
  // Matches SharedSurface.PumpSurface. Camera/lighting, contact shadows
  // and floor are followed by one visibility flag per mesh and joint TRS.
  const header=48;
  const simulation=layout.clipSampling?6:layout.rig?3:0;
  const poseSize=header+parts.length+10*bones.length+simulation;
  const extended=new Float32Array(poseSize+5+14+1+4+5+3+4+13+8+2+2+5+19+27+11+256);
  const pose=extended.subarray(0,poseSize);
  const pos=new T.Vector3(),q=new T.Quaternion(),scale=new T.Vector3();
  // The pose buffer persists across requests. Unchanged local matrices
  // (especially accessory corrections) retain their exact serialized TRS.
  const prior=new Array(bones.length);
  function pack({camera,floor,hairUp,root,eyeShape,mouthShape,openness,lips,lightingOptions:fx,playing,physics},width,height) {
    const [w,h]=present.requestSize(playing&&fx.adaptive);
    const ratio=Math.min(1,4096/Math.max(w,h),Math.sqrt(3145728/(w*h)));
    const {Eyes,Mouths}=layout.expressions;
    const deg=180/Math.PI, p=camera.position, t=root.position;
    // Keep the 48-float frame layout compatible with existing players.
    // Word 22 requests native bindings. Word 27 describes the LUT input.
    pose.set([Math.max(1,Math.floor(w*ratio)),Math.max(1,Math.floor(h*ratio)),
      p.x,p.y,-p.z,-camera.rotation.x*deg,t.x,t.y,-t.z,-root.rotation.y*deg,
      camera.fov,camera.aspect,camera.userData?.vmd?.shift??camera.projectionMatrix.elements[8],
      Eyes?.findIndex(v=>v.Key===eyeShape)??0,Mouths?.findIndex(v=>v.Key===mouthShape)??0,openness,lips,
      fx.angle,...fx.lighting.key,Math.atan2(fx.lighting.height*.52,2.8)*deg,
      2,fx.line*.001,
      ...fx.lighting.fill,fx.useLookup?4:3,fx.gloss,fx.shadowDepth,fx.shadowTone,fx.softness*.24,fx.skinShadow,
      fx.shadows?1:0,fx.line,hairUp.x,hairUp.y,-hairUp.z,width,height,
      fx.post.enabled?fx.post.occlusion:0,floor.position.x,floor.position.y,-floor.position.z,
      floor.scale.x,floor.scale.y,fx.hiddenGarments,0]);
    for(let i=0;i<parts.length;i++){
      const mesh=parts[i];
      pose[header+i]=mesh?.visible===false||mesh?.userData?.meHidden||mesh?.userData?.coveredByTop?0:mesh?.userData?.meFocus?2:1;
    }
    let at=header+parts.length;
    for(let i=0;i<bones.length;i++){
      const m=bones[i];
      if(m&&!prior[i]?.equals(m)){
        (prior[i]??=new T.Matrix4()).copy(m);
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
  let marker=null;
  function markUV(source,point,width,height){
    marker=null;
    if(!point)return;
    const ids=new Set();
    for(const {mesh,index} of source.bindings){
      if(source.meshes&&!source.meshes.includes(mesh))continue;
      const part=meshIndex.get(mesh);
      if(part==null||part>=4095)continue;
      // A split lining may have its own draw but the same source slot.
      layout.meshes[part].slots?.forEach((slot,sub)=>{
        if(slot===index&&sub<4096)ids.add((part+1)*4096+sub);
      });
    }
    if(!ids.size)throw Error("当前网格未绑定到 Unity 预览");
    if(ids.size>256)throw Error("材质槽过多，请先选中单个物体");
    const longest=Math.max(width,height);
    const values=new Float32Array([...point,...source.transform,+!!source.wrapU,+!!source.wrapV,
      width/longest,height/longest,ids.size,...ids]);
    if(!values.every(Number.isFinite))throw Error("UV 坐标超出范围");
    marker=values;
  }
  async function pick(x,y){
    if(!layout.renderStatus?.picking||closed||!api.ready)return;
    const word=v=>Math.max(0,Math.min(65535,Math.floor(v*65536)));
    const response=await fetch(url+"&pick",{method:"POST",body:new Uint16Array([word(x),word(y)]),cache:"no-store"});
    if(!response.ok)throw Error("Unity 物体选取失败");
    const {part,sub,uv}=await response.json();
    if(closed||!parts[part])return null;
    return {mesh:parts[part],index:layout.meshes[part].slots?.[sub]??sub,uv};
  }
  let sent=-1,lastMotion=null,painted=-1,waitingForPaint;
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
        // -1 keeps the card binding, -2 clears a slot with no underlying
        // map. Restored PNGs are transient and never become card edits.
        let clear=false;
        if(b.restored)for(const map of b.restored.values()){
          if(!map){clear=true;continue;}
          if(!files.has(map.image)){
            files.set(map.image,images.length);
            images.push(map.file);
          }
        }
        const source=b.preview??b.source;
        const data=unityMaterial(b.mesh.material[b.index],source,0,m=>files.get(m?.image)??(clear&&!m?-2:-1));
        data.replacement=garmentShaderDraft(b.part,source,g.changes);
        const {slots,instance}=layout.meshes[part];
        const dye=g.changes.find(c=>c.kind==="color"&&c.property==="_Color");
        // An empty native property list uses the fully resolved surface.
        const aligned=dye&&paintedHairTint(source.game,b.part,source,data,dye.value);
        const fields=aligned?[]:g.changes.map(({kind,property,value,bitmap,scale,offset,shader,queue})=>
          ({kind,property,value,scale,offset,shader,queue:queue??(shader?.startsWith("KKLT/")?source.queue:-2),image:b.restored?.has(property)?
            files.get(b.restored.get(property)?.image)??-2:files.get(bitmap)??-1}));
        // A live shader swap starts from a fresh Unity material.
        if(source.faceBlushRate!=null&&fields.some(f=>f.kind==="shader"&&(f.shader==="Az/StandardSkin"||f.shader==="KKLT/Skin"||f.shader==="KKLT/SkinTess")))
          fields.push({kind:"color",property:"_overcolor2",value:source.colors._overcolor2});
        if(!slots)entries.push({part,slot:b.index,data,fields});
        else slots.forEach((sourceSlot,slot)=>{
          if(sourceSlot===b.index)entries.push({part,instance,slot,fields,
            data:b.mesh.geometry.groups[slot]?.lining?liningSurface(data,source):data});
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
  let uploaded=null,filterRevision=0,uploadedSprite=null,spriteRevision=0;
  let uploadedMask=null,maskRevision=0;
  const meter=frameMeter(fps);
  const viewport=present.viewport??canvas;
  const stream=frameStream(layout.frameStream,layout.asyncFrames);
  const history={};
  const playback=playbackPresenter();
  // Keep both GPU slots fed across a burst of socket completions.
  function limit(){
    if(!layout.asyncFrames)return 2;
    return stream?.delta&&stream.lowLatency?4:3;
  }
  let closed=false,busy=0,pipelined=false,pending=null,shown=true,generation=0;
  function visible(show){
    if(shown===show)return;
    shown=show;
    playback.clear();
    generation++;
    pending=null;
  }
  async function request(state) {
    if(closed||!shown)return;
    // Clips, material updates and still frames drain all submissions first.
    const filter=layout.renderStatus?.filterLut&&state.lightingOptions.post.enabled?state.lightingOptions.post.filter:null;
    const upload=filter&&filter.pair!==uploaded;
    const particles=layout.renderStatus?.particles&&state.particles;
    const sprite=particles&&state.lightingOptions.particles?.sprite;
    const sendSprite=sprite&&sprite!==uploadedSprite;
    const photo=layout.renderStatus?.photo&&state.lightingOptions.photo;
    const sendMask=photo?.mask&&photo.mask!==uploadedMask;
    const fast=!sendMask&&!sendSprite&&!upload&&api.ready&&state.playing&&stream?.ready&&sent===materialSession.version&&
      (!layout.clipSampling||lastMotion===state.motion);
    if(busy&&(!fast||!pipelined||busy>=limit())){pending=state;return;}
    // A queued pose may run after the page is hidden. Unity uses these CSS
    // dimensions to scale outlines and post effects, even at a fixed resolution.
    const {clientWidth:width,clientHeight:height}=viewport;
    if(!width||!height)return;
    const token=generation;
    const stale=()=>closed||token!==generation;
    busy++;
    pipelined=fast;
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
      if(layout.renderStatus?.antiAliasing)pose[47]+=(state.lightingOptions.antiAliasing&3)<<11;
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
      if(layout.renderStatus?.liveLighting&&state.lightingOptions.toon){
        const {ramp,lineDepth,lineWidth}=state.lightingOptions.toon;
        pose[47]+=32;
        extended.set([ramp,lineDepth,lineWidth],length);
        length+=3;
      }
      const shoe=state.shoePose;
      if(shoe&&layout.renderStatus?.shoeSlot===shoe.slot){
        pose[47]+=64;
        extended[length++]=shoe.leg;
        extended[length++]=shoe.ankle;
        extended[length++]=shoe.toes;
        extended[length++]=shoe.height;
      }
      const finish=state.lightingOptions.skinFinish;
      if(layout.renderStatus?.skinFinish&&finish?.length===13){
        pose[47]+=128;
        extended.set(finish,length);
        length+=finish.length;
      }
      const advanced=state.lightingOptions.advancedLighting;
      if(layout.renderStatus?.advancedLighting&&advanced?.length===8){
        pose[47]+=256;
        extended.set(advanced,length);
        length+=advanced.length;
      }
      const scales=state.lightingOptions.skinScale;
      if((pose[47]&128)&&layout.renderStatus?.skinScale&&scales?.length===2){
        pose[47]+=512;
        extended.set(scales,length);
        length+=scales.length;
      }
      if(filter){
        if(upload){
          const response=await fetch(url+"&filters",{method:"POST",body:filter.pair});
          if(!response.ok)throw Error("滤镜上传失败");
          uploaded=filter.pair;
          filterRevision=filterRevision%0xffffff+1;
          if(stale())return;
        }
        pose[47]+=8192;
        extended[length++]=filterRevision;
        extended[length++]=filter.mix;
      }
      const soft=state.lightingOptions.post.softGlow;
      if(effects[0]&&layout.renderStatus?.softGlow&&soft?.length===5&&soft[0]>0){
        pose[47]+=16384;
        extended.set(soft,length);
        length+=5;
      }
      if(particles?.length===18){
        if(sendSprite){
          const response=await fetch(url+"&particle",{method:"POST",body:sprite});
          if(!response.ok)throw Error("粒子贴图上传失败");
          uploadedSprite=sprite;
          spriteRevision=spriteRevision%0xffffff+1;
          if(stale())return;
        }
        pose[47]+=32768;
        if(fast&&stream.delta&&present.byteCanvas&&effects[0]&&(effects[2]>0||soft?.[0]>0))pose[47]+=131072;
        extended.set(particles,length);
        length+=particles.length;
        extended[length++]=sprite?spriteRevision:0;
      }
      if(photo?.values?.length===25){
        if(sendMask){
          const response=await fetch(url+"&projection",{method:"POST",body:photo.mask});
          if(!response.ok)throw Error("投影贴图上传失败");
          uploadedMask=photo.mask;
          maskRevision=maskRevision%0xffffff+1;
          if(stale())return;
        }
        pose[47]+=65536;
        extended.set(photo.values,length);
        length+=25;
        extended[length++]=state.photoTime;
        extended[length++]=photo.mask?maskRevision:0;
      }
      if(marker){
        pose[47]+=1024;
        extended.set(marker,length);
        length+=marker.length;
      }
      const [w,h]=pose;
      if(layout.clipSampling&&lastMotion!==state.motion)await changeClip(state.motion,state.poseEffects);
      if(stale())return;
      if(sent!==materialSession.version)await sendDrafts();
      if(stale())return;
      const frameVersion=sent;
      const body=extended.subarray(0,length);
      let buffer;
      if(fast){
        buffer=await stream.send(body);
        if(!buffer){
          if(!stale()&&!pending)pending=state;
          return;
        }
      }else{
        const response=await fetch(url,{method:"POST",body,cache:"no-store"});
        if(!response.ok)throw Error((await response.text())||"Unity 画面传输中断 ("+response.status+")");
        buffer=await response.arrayBuffer();
      }
      const delta=fast&&stream.delta;
      function showFrame(skip=false){
        if(closed)return;
        const paint=!skip&&!stale()&&width===viewport.clientWidth&&height===viewport.clientHeight;
        if(!paint&&!delta)return;
        try{
          if(!present.draw(new Uint32Array(buffer),w,h,vignette,delta?history:null,paint))return;
          painted=frameVersion;
          if(waitingForPaint?.version===painted)waitingForPaint.finish(true);
          meter.present();
          if(fps){
            const title=w+" × "+h+" · "+(present.reduced?"动态分辨率，暂停可查看原分辨率":"实际更新帧率，静止时按需刷新");
            if(fps.title!==title)fps.title=title;
          }
          if(!api.ready){api.ready=true;onReady();}
        }catch(e){if(!stale())onError(e);}
      }
      if(stale()){showFrame(true);return;}
      if(fast&&layout.asyncFrames)playback.push(showFrame,delta?()=>showFrame(true):null,state.presentAt);
      else{playback.clear();showFrame();}
    }catch(e){if(!stale())onError(e);}
    finally{
      busy--;
      if(pending&&!closed){const next=pending;pending=null;void request(next);}
    }
  }
  const api={ready:false,waiting,request,visible,pick,
    // A successful draft upload alone says nothing about the canvas pixels.
    // Wait for the matching frame, including when playback is paused.
    waitForMaterial(version){
      waitingForPaint?.finish(false);
      if(closed||!shown)return Promise.resolve(false);
      if(painted===version)return Promise.resolve(true);
      return new Promise(resolve=>{
        const finish=ok=>{clearTimeout(timer);waitingForPaint=null;resolve(ok);};
        const timer=setTimeout(()=>finish(false),30000);
        waitingForPaint={version,finish};
      });
    },
    markUV:layout.renderStatus?.uvPicking?markUV:null,
    get smoothMotion(){return layout.clipSampling&&stream?.ready;},
    get canSample(){return busy<limit();},
    dispose(){
      closed=true;pending=null;
      waitingForPaint?.finish(false);
      playback.clear();
      stream?.close();
      history.image=history.rgba=null;
      meter.dispose();
      delete canvas.dataset.unityLinked;
    }
  };
  return api;
}
