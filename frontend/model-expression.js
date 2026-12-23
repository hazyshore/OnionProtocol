const unit=x=>Math.min(1,Math.max(0,x));
// X is in KK coordinates. Positive vertical angles look upward. Normalize
// before applying the material's offset, including the asymmetric eye limits.
function boundedGaze(state,horizontal,vertical,right){
  const bend=a=>Math.sign(a*state.bendingMultiplier)*Math.max(0,
    Math.max(0,Math.abs(a)-(state.thresholdAngleDifference||0))*Math.abs(state.bendingMultiplier),
    Math.abs(a)-state.maxAngleDifference);
  const lo=right?-state.maxBendingAngle:state.minBendingAngle;
  const hi=right?-state.minBendingAngle:state.maxBendingAngle;
  const v=bend(vertical),limit=v<0?state.downBendingAngle:state.upBendingAngle;
  return [Math.max(lo,Math.min(hi,bend(horizontal))),Math.sign(v)*Math.min(Math.abs(limit),Math.abs(v))];
}
function rates(state,[h,v],right){
  const lo=right?-state.maxBendingAngle:state.minBendingAngle;
  const hi=right?-state.minBendingAngle:state.maxBendingAngle;
  const x=hi>lo?2*unit((h-lo)/(hi-lo))-1:0;
  const limit=v<0?state.downBendingAngle:state.upBendingAngle;
  return [x,Math.sign(v)*unit(Math.abs(v)/(Math.abs(limit)||1))];
}
export function gazeRates(state,horizontal,vertical,right=false){
  return rates(state,boundedGaze(state,horizontal,vertical,right),right);
}

// One playback clock drives both renderers. A redraw at the same timestamp
// must not consume another closed frame, random sample or gaze step.
export function facialTimeline(random=Math.random){
  let time,dt,delay,elapsed,hold,phase,duration,blinkOpen,playing;
  const directions=[],readback=[],tracks=[];
  const wait=()=>.2*Math.floor(random()*30);
  function reset(){
    time=undefined;
    directions.length=readback.length=tracks.length=0;
    phase="off";blinkOpen=1;
  }
  reset();
  function blink(enabled){
    if(!enabled){phase="off";return blinkOpen=1;}
    if(phase==="off"){
      phase="rest";delay=wait();
      return blinkOpen=1;
    }
    if(dt<=0)return blinkOpen;
    if(phase==="rest"){
      delay-=dt;
      if(delay<0){
        phase="close";duration=.15+.05*random();
        hold=1+Math.floor(random()*3);elapsed=0;
      }
    }else{
      elapsed+=dt;
      const u=unit(elapsed/duration);
      blinkOpen=phase==="close"?1-u:u;
      if(elapsed>duration){
        if(phase==="open"){phase="rest";delay=wait();}
        else if(--hold===0){phase="open";duration=.15+.05*random();elapsed=0;}
      }
    }
    return blinkOpen;
  }
  function transition(i,key){
    let a=tracks[i];
    if(!a||!playing)a=tracks[i]={key,from:key,weight:1};
    if(a.key!==key)a=tracks[i]={key,from:a.key,weight:0};
    a.weight=unit(a.weight+dt/.15);
    return a;
  }
  function sample(t,running,automatic,eye,mouth){
    if(time!=null&&(t<time||t-time>.25))reset();
    dt=running&&time!=null?Math.max(0,t-time):0;
    playing=running;
    time=t;
    const a=transition(0,eye),b=transition(1,mouth);
    return {open:blink(automatic),mix:a.weight===1&&b.weight===1?null:
      {eye:a.from,mouth:b.from,eyeWeight:a.weight,mouthWeight:b.weight}};
  }
  function gaze(state,h,v,right){
    const target=boundedGaze(state,h,v,right);
    const i=right?1:0,prev=directions[i];
    if(playing&&prev&&Number.isFinite(state.leapSpeed)&&state.leapSpeed>0){
      const factor=unit(dt*state.leapSpeed);
      for(let k=0;k<2;k++)target[k]=prev[k]+(target[k]-prev[k])*factor;
    }
    directions[i]=target;
    return rates(state,target,right);
  }
  // The material controller runs in Update, and the eyelids in early
  // LateUpdate. EyeLookController writes the next sample at order 10800.
  // A paused scrub has no next frame, so resolve the target immediately.
  function gazeForFace(state,h,v,right){
    const i=right?1:0,previous=directions[i];
    if(playing&&dt===0&&readback[i])return readback[i];
    const current=gaze(state,h,v,right);
    return readback[i]=playing&&previous?rates(state,previous,right):current;
  }
  return {sample,gaze,gazeForFace,reset};
}

function eyeOffset(g,[h,v]){
    let x=h+g.offset[0],y=v+g.offset[1];
    const len=Math.max(1,Math.hypot(x,y));
    const axis=(a,b,f,i,min,max)=>Math.max(min,Math.min(max,
      (a+(b-a)*(.5+.5*f/len))*g.power*(1+4*unit(g.scale[i]))));
    return [axis(g.InsideWait,g.OutsideWait,x,0,g.InsideLimit,g.OutsideLimit),
            axis(g.DownWait,g.UpWait,y,1,g.UpLimit,g.DownLimit)];
}

// A legacy head can use a renderer reference assigned only at runtime.
// Reconstruct its neutral transforms before MaterialEditor is applied.
export function restoreEyeMaterials(packet,info){
  const profiles=info.recoveredEyes,state=packet.characterPreview.gaze?.states?.[info.eyesLook];
  if(profiles?.length!==2||!state||packet.materials.some(m=>m.runtimeGaze))return packet;
  const replacements=new Map();
  for(const profile of profiles){
    const {file,renderer,side,scale,highlight,textures}=profile;
    const mesh=packet.meshes.find(m=>m.previewPart.role==="head"&&m.rendererSource?.file===file&&m.rendererSource.pathId===renderer);
    if(!mesh||mesh.materials.length!==1||mesh.name!==["cf_Ohitomi_L02","cf_Ohitomi_R02"][side])return packet;
    const input=packet.materials.find(m=>m.id===mesh.materials[0]);
    if(!input||input.sourceProfile!=="legacy-eye"||!input.textures.some(t=>t.property==="_MainTex")||textures._MainTex!==false)return packet;
    const motion=eyeOffset(profile,gazeRates(state,0,0,side===1));
    if(!motion.every(Number.isFinite))return packet;
    const maps=input.textures.map(t=>{
      if(textures[t.property]!==false)return t;
      const y=t.property==="_overtex1"?highlight[0]:t.property==="_overtex2"?highlight[1]:0;
      return {...t,scale:[1+scale[0],1+scale[1]],offset:[motion[0]-.5*scale[0],motion[1]-.5*scale[1]+y]};
    });
    replacements.set(input.id,{...input,runtimeGaze:profile,textures:maps});
  }
  if(replacements.size!==2)return packet;
  return {...packet,materials:packet.materials.map(m=>replacements.get(m.id)||m)};
}

export function irisMotion(g,rate,neutral){
  // Only send motion relative to straight ahead so saved scale/pan survives.
  if(!g?.offset||!g.scale)return [0,0];
  const a=eyeOffset(g,rate),b=eyeOffset(g,neutral);
  return a.map((x,i)=>Number.isFinite(x-b[i])?Math.min(1,Math.max(-1,x-b[i])):0);
}

// The maker's 100% slider represents the input rate, not a fully open
// blendshape. The game limits travel and lowers the lids for a downward gaze.
export function lidOpenness(control,state,open,horizontal,vertical,tracking){
  if(!control)return open;
  const clamp=n=>Math.max(0,Math.min(1,n));
  const max=clamp(Math.min(control.max??1,control.openMax??1));
  const min=clamp(control.min??0);
  if(control.fixedRate>=0)return clamp(control.fixedRate);
  let limit=max;
  if(state?.lookType===1&&control.eyeLook&&Math.abs(horizontal)<state.hAngleLimit&&Math.abs(vertical)<state.vAngleLimit){
    const [up,down,side]=control.eyeLook;
    const ratio=(a,b)=>Math.sqrt(clamp(Math.abs(a)/(Math.abs(b)||1)));
    // EyeLookCalc bends the gaze before FaceBlendShape adjusts the lids.
    // The horizontal rate uses both bounds, including asymmetric neutral angles.
    if(Number.isFinite(state.bendingMultiplier)&&Number.isFinite(state.maxAngleDifference)){
      const [x,y]=tracking||gazeRates(state,horizontal,vertical);
      const v=(y<0?-down:up)*Math.sqrt(Math.abs(y));
      const delta=Math.min(up,Math.max(-Math.max(side,down),v-side*Math.sqrt(Math.abs(x))));
      limit=Math.min(1-up,max)+max*delta;
      return Math.floor(100*clamp(min+(limit-min)*open)+1e-5)/100;
    }
    const v=vertical<0?-down*ratio(vertical,state.downBendingAngle):up*ratio(vertical,state.upBendingAngle);
    const h=side*ratio(horizontal,horizontal<0?state.minBendingAngle:state.maxBendingAngle);
    limit=Math.min(1-up,max)+max*Math.max(-Math.max(side,down),v-h);
  }
  return clamp(min+(limit-min)*open);
}

// In the KK editor the slider sets an upper bound. With blinking
// disabled it also sets a forced opening rate. Blink animation and MMD
// supply independent rates, never a second copy of the upper bound.
export function makerLidOpenness(control,slider,blinkEnabled,blinkRate,tracking){
  const requested=unit(slider);
  if(!control||!tracking||!control.eyeLook)return requested*blinkRate;
  if(control.fixedRate>=0)return Math.floor(unit(control.fixedRate)*100+1e-5)/100;
  const maximum=Math.min(.92,requested,control.max??1);
  const [up,down,side]=control.eyeLook,[x,y]=tracking;
  const vertical=(y<0?-down:up)*Math.sqrt(Math.abs(y));
  const correction=Math.min(up,Math.max(-Math.max(side,down),vertical-side*Math.sqrt(Math.abs(x))));
  const limit=Math.min(1-up,maximum)+maximum*correction;
  const rate=blinkEnabled?blinkRate:Math.min(requested,blinkRate);
  const min=unit(control.min??0);
  return Math.floor(100*unit(min+(limit-min)*unit(rate))+1e-5)/100;
}

// Eyebrows have their own FBS range and receive the blink input before
// gaze correction. Manually narrowing the eye slider must not move them.
export function browOpenness(control,blinkRate){
  if(!control)return 1;
  const min=unit(control.min??0),max=unit(control.max??1);
  const rate=control.fixedRate>=0?unit(control.fixedRate):control.sync?unit(blinkRate):1;
  return Math.floor(100*unit(min+(max-min)*rate)+1e-5)/100;
}

// Studio exports sparse deltas per mesh. A single facial selection must drive
// the face, outlines, eye whites, teeth and tongue with matching suffixes.
const labels={
  def:"默认",egao:"笑脸",bisyou:"微笑",winkl:"左眨眼",winkr:"右眨眼",setunai:"难过",
  tere:"害羞",ikari:"生气",ikari02:"生气 2",sinken:"认真",sinken02:"认真 2",sinken03:"认真 3",
  tumara:"无聊",kurusi:"难受",keno:"嫌弃",sian:"思考",kanasi:"悲伤",naki:"哭泣",
  aseri:"慌张",rakutan:"失落",komaru:"困扰",doya:"得意",gyul:"左闭眼",gyur:"右闭眼",
  gyu:"闭眼",gyul02:"左闭眼 2",gyur02:"右闭眼 2",gyu02:"闭眼 2",uresi:"开心",
  uresi_s:"轻笑",uresi_ss:"浅笑",doki:"惊讶",doki_s:"惊讶 2",doki_ss:"惊讶 3",sabisi:"寂寞",
  human:"不满",akire:"无奈",odoro:"吃惊",odoro_s:"吃惊 2",neko:"猫嘴",san:"嘟嘴",
  niko:"笑",mogu:"咀嚼",tabe:"进食"
};
// Some imported heads retain a sliver of the iris even at the final closed
// shape. Gate only dedicated iris renderers, never the head or eyelash groups.
export function irisVisibility(){
  const targets=[];
  let closed=false;
  return {
    add(mesh){
      if(mesh.material.length&&mesh.material.every(m=>m.userData.eyePass===2||m.userData.irisDepthOnly))
        targets.push({mesh,wasVisible:true});
    },
    update(hasEyelids,openness){
      const next=hasEyelids&&openness<=.001;
      if(next===closed)return;
      closed=next;
      for(const item of targets){
        if(closed){item.wasVisible=item.mesh.visible;item.mesh.visible=false;}
        else item.mesh.visible=item.wasVisible;
      }
    }
  };
}

const shapePattern=/^(eye|kuti)_[^.]+\.[^_]+_(.+)_(op|cl)\d*$/i;
const patternFields={eye:"editorEyePatterns",mouth:"studioMouthPatterns"};
// Pattern numbers are shared across the face renderers. Shape names are
// local to each mesh, and a close endpoint may even reference an open pose.
function patternIndices(face,kind){
  const result=new Map(),pairs=face?.[patternFields[kind]];
  if(Array.isArray(pairs))pairs.forEach((pair,index)=>{
    if(!Array.isArray(pair)||pair.length!==2)return;
    const m=shapePattern.exec(pair[1]);
    if(!m||result.has(m[2]))return;
    if(m[3]==="op"||pair[0]===pair[1])result.set(m[2],index);
  });
  return result;
}

const extraEyes={1:"双眼闭合",3:"闭眼笑",21:"旋涡眼 1",22:"旋涡眼 2",23:"旋涡眼 3",24:"星星瞳",25:"爱心瞳",
  26:"爱心眼",27:"火焰眼",28:"夸张眨眼",29:"竖线眼",30:"眯眼",31:"横线眼",32:"大哭",39:"左眼眨动",40:"右眼眨动"};

// Card IDs select visibility and effects. Multiple IDs can drive one FBS pair.
// Keep a stable animation key for each ordinary pose and explicit aliases
// for extra rows, so selecting a star does not change the MMD smile mapping.
export function eyeMenu(primary,editor,items){
  const pairs=primary?.editorEyePatterns,rows=editor?.eyeSets;
  if(!Array.isArray(pairs)||!Array.isArray(rows)||!pairs.length)return [];
  const poses=new Map(),keys=new Set(),result=[];
  for(const row of rows){
    if(row.layer&&!items.some(m=>m.eyeLayer===row.layer&&m.enabled!==false))continue;
    let index=row.pattern;
    if(!pairs[index]&&(row.index===39||row.index===40))index=row.index===39?5:6;
    const pair=pairs[index];
    if(!Array.isArray(pair)||!pair[1])continue;
    const match=shapePattern.exec(pair[1]);
    let pose=poses.get(index);
    if(!pose){
      pose=match?.[3]==="op"?match[2]:index===0?"def":"fbs"+index;
      if([...poses.values()].includes(pose))pose="fbs"+index;
      poses.set(index,pose);
    }
    const key=keys.has(pose)||row.image||row.layer?"set"+row.index:pose;
    if(keys.has(key))continue;
    keys.add(key);
    result.push({...row,key,pose,pattern:index,hasOpen:pair[0]!==pair[1]||match?.[3]==="op",
      label:extraEyes[row.index]||labels[key]||labels[match?.[2]]||row.label||key});
  }
  return result.some(opt=>opt.key==="def")?result:[];
}

export function faceShapes(onGroups,items=[],editor=null){
  let primary=items.find(item=>/^cf_O_face$/i.test(item.name));
  // Imported heads may rename the mesh while keeping the component's
  // GameObject and its blendshape bindings. Reject ambiguous candidates.
  if(!primary){
    const matches=items.filter(item=>item.previewPart?.role==="head"&&item.object==="cf_O_face"&&
      Array.isArray(item.editorEyePatterns)&&item.editorEyePatterns.length&&
      item.studioFace?.some(s=>/^eye_face\./i.test(s.name)));
    if(matches.length===1)primary=matches[0];
  }
  const isPrimary=item=>item===primary||/^cf_O_face$/i.test(item.name);
  const indicesByKind={eye:patternIndices(primary,"eye"),mouth:patternIndices(primary,"mouth")};
  const menu=eyeMenu(primary,editor,items);
  const byKey=new Map(menu.map(option=>[option.key,option]));
  const poseFor=key=>byKey.get(key)?.pose??key;
  for(const opt of menu)indicesByKind.eye.set(opt.pose,opt.pattern);
  const fixedEyes=new Map();
  const choices={eye:new Set(["def"]),mouth:new Set(["def"])}, targets=[];
  let hasEyelids=false;
  const opened={eye:new Set(),mouth:new Set()};
  function add(item,mesh,buffer) {
    const range=item.geometry.studioFaceBytes;
    if (!range||!item.studioFace?.length) return;
    const groups={eye:new Map(),mouth:new Map()},shapes=new Map();
    const attribute=mesh.geometry.getAttribute("position");
    // Each renderer owns its mutable positions even when a packet shares a
    // mesh range. The worker exports posed vertices and raw Unity deltas.
    const baseline=attribute.array.slice();
    const eyeTargets=new Set(item.editorEyePatterns?.flat()||[]);
    for (const shape of item.studioFace) {
      const match=shapePattern.exec(shape.name);
      const brow=item.browPatterns?.[0];
      const isBrow=!match&&!!shape.name&&brow?.includes(shape.name);
      const unnamedEye=!match&&!isBrow&&!!shape.name&&eyeTargets.has(shape.name);
      if ((!match&&!isBrow&&!unnamedEye)||!shape.delta) continue;
      const kind=isBrow?"brow":unnamedEye||match[1]==="eye"?"eye":"mouth";
      const {indices,position}=shape.delta, count=shape.count;
      if (![indices,position,count].every(n=>Number.isSafeInteger(n)&&n>=0) || indices+4*count>range[1] ||
          position+12*count>range[1] || range[0]+range[1]>buffer.byteLength) continue;
      const key=unnamedEye?null:isBrow?"def":match[2], map=groups[kind]??=new Map();
      if (!unnamedEye&&!map.has(key)) map.set(key,{});
      const ids=new Uint32Array(buffer,range[0]+indices,count);
      let delta=new Float32Array(buffer,range[0]+position,count*3);
      if(Number.isFinite(shape.baseline)){
        // Mirror X once, exactly as the base mesh conversion does. Remove
        // the baked weight of the channels we actually animate. Leave other
        // channels (e.g. eyebrow pose) as authored.
        delta=delta.slice();
        const weight=shape.baseline*.01;
        for(let i=0;i<count;i++){
          delta[3*i]*=-1;
          if(ids[i]>=attribute.count||!weight)continue;
          for(let k=0;k<3;k++)baseline[ids[i]*3+k]-=delta[i*3+k]*weight;
        }
      }
      const target={ids,delta};
      if(unnamedEye){shapes.set(shape.name,target);continue;}
      if(isBrow){
        if(shape.name===brow[0])map.get(key).cl=target;
        if(shape.name===brow[1])map.get(key).op=target;
      }else map.get(key)[match[3]]=target;
      shapes.set(shape.name,target);
      if (!isBrow&&isPrimary(item)) {
        choices[kind].add(key);
        if (match[3]==="op") opened[kind].add(key);
      }
    }
    if (!shapes.size) return;
    for(const kind of ["eye","mouth"]){
      const pairs=item[patternFields[kind]];
      if(!Array.isArray(pairs))continue;
      const indices=primary?indicesByKind[kind]:patternIndices(item,kind);
      for(const [key,index] of indices){
        const pair=pairs[index];
        if(!Array.isArray(pair)||pair.length!==2)continue;
        const cl=shapes.get(pair[0]),op=shapes.get(pair[1]);
        if(!cl&&!op)continue;
        // Missing sparse deltas are neutral. A zero-count endpoint also
        // prevents the Unity player from substituting its default expression.
        const zero={ids:new Uint32Array(),delta:new Float32Array()};
        groups[kind].set(key,{cl:cl||zero,op:op||zero});
        if(kind==="eye"&&isPrimary(item)&&pair[0]===pair[1])
          fixedEyes.set(key,/_op\d*$/i.test(pair[1])?1:0);
      }
    }
    // The Unity exporter also consumes these positions before any update.
    attribute.array=baseline.slice();
    attribute.needsUpdate=true;
    onGroups?.(mesh,groups);
    if (groups.eye.get("def")?.cl) hasEyelids=true;
    function blend(shape,weight) {
      if (!shape||!weight) return;
      const {ids,delta}=shape;
      for (let i=0;i<ids.length;i++) {
        if (ids[i]>=attribute.count) continue;
        const j=ids[i]*3;
        for(let k=0;k<3;k++) attribute.array[j+k]+=delta[i*3+k]*weight;
      }
    }
    targets.push((eye,mouth,eyeOpen,mouthOpen,mix,browOpen)=>{
      attribute.array.set(baseline);
      const brow=groups.brow?.get("def");
      if(brow){blend(brow.cl,1-browOpen);blend(brow.op,browOpen);}
      for(const kind of ["eye","mouth"]) {
        const map=groups[kind],key=kind==="eye"?poseFor(eye):mouth;
        const neutral=map.get("def"),current=map.get(key)||neutral;
        const amount=kind==="eye"?eyeOpen:mouthOpen;
        const weight=mix?(kind==="eye"?mix.eyeWeight:mix.mouthWeight):1;
        const previous=weight<1?(map.get(kind==="eye"?poseFor(mix.eye):mix.mouth)||neutral):null;
        if(previous){
          blend(previous.cl||neutral?.cl,(1-amount)*(1-weight));
          blend(previous.op||neutral?.op,amount*(1-weight));
        }
        if(current){
          blend(current.cl||neutral?.cl,(1-amount)*weight);
          blend(current.op||neutral?.op,amount*weight);
        }
      }
      attribute.needsUpdate=true;
    });
  }
  let lastEye,lastMouth,lastOpen,lastLips,lastBrow,mixing=false;
  function update(eye,mouth,open,lips,mix=null,browOpen=1) {
    if (!mix&&!mixing&&lastEye===eye && lastMouth===mouth && lastOpen===open && lastLips===lips && lastBrow===browOpen) return;
    mixing=!!mix;
    lastEye=eye;lastMouth=mouth;lastOpen=open;lastLips=lips;lastBrow=browOpen;
    for(const apply of targets) apply(eye,mouth,open,lips,mix,browOpen);
  }
  function list(kind) {
    if(kind==="eye"&&menu.length){
      const represented=new Set(menu.map(o=>o.pose));
      const extra=[...choices.eye].filter(key=>!represented.has(key)&&!byKey.has(key)&&opened.eye.has(key));
      return menu.concat(extra.map((key,i)=>({key,index:menu.at(-1).index+i+1,label:labels[key]||key,hasOpen:true})));
    }
    return [...choices[kind]].map((key,index)=>({key,index,label:labels[key]||key,hasOpen:opened[kind].has(key)}));
  }
  return {add,update,list,initialEye:menu.find(x=>x.index===editor?.eyes)?.key??"def",eyeRate:(key,rate)=>fixedEyes.get(poseFor(key))??rate,get hasEyelids(){return hasEyelids;}};
}
