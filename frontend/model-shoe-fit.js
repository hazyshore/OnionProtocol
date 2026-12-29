import {Vector3} from "./vendor/model/three.js";

export const highHeel=Object.freeze({leg:25,ankle:10,toes:-30,height:.04});

const slicesPerSpan=24;

// A tall, forward-leaning heel can extend past the usual arch boundary
// before the ankle is rotated. Follow the descending shaft to the step
// back up to the sole. Use multiple vertices on both sides of the step so
// a single low ornament cannot move the boundary.
function heelEnd(bins){
  const floor=i=>bins.get(i)?.[2]?.y;
  for(let i=Math.floor(.57*slicesPerSpan);i<.83*slicesPerSpan;i++){
    const end=floor(i),prior=floor(i-1),start=floor(i-3);
    // The contact patch itself can extend over two almost level slices.
    if(!(end<-.45&&start-end>.03&&prior<=start+.02&&end<=prior+.04))continue;
    const next=bins.has(i+1)?i+1:i+2;
    if(Math.min(floor(next),floor(next+1))-end>.16)return (i+1)/slicesPerSpan;
  }
  return null;
}

// Use a few bottom vertices per longitudinal slice. Keep their identities
// fixed as the toe flexes, so a heel tip cannot become a forefoot sample.
function sampleSoles(shoes,feet){
  const bins=feet.map(()=>new Map());
  const vertices=shoes.reduce((sum,m)=>sum+m.geometry.attributes.position.count,0);
  const stride=Math.max(1,Math.ceil(vertices/32768)),point=new Vector3();
  for(const mesh of shoes){
    const count=mesh.geometry.attributes.position.count;
    for(let i=0;i<count;i+=stride){
      mesh.getVertexPosition(i,point);
      const side=Math.abs(point.x-feet[0].origin.x)<Math.abs(point.x-feet[1].origin.x)?0:1;
      const {origin,length}=feet[side];
      if(Math.abs(point.x-origin.x)>.65*length)continue;
      const z=(point.z-origin.z)/length,y=(point.y-origin.y)/length;
      if(!(y<=.18&&y>=-2&&z>=-.65&&z<2.1))continue;
      const id=Math.floor(z*slicesPerSpan);
      let bin=bins[side].get(id);
      if(!bin){bin=[];bins[side].set(id,bin);}
      if(bin.length===5&&bin[4].y<=y)continue;
      bin.push({mesh,i,y,z});
      bin.sort((a,b)=>a.y-b.y);
      if(bin.length>5)bin.pop();
    }
  }
  const ends=bins.map(heelEnd);
  // A one-sided discontinuity may be a buckle or an incomplete mesh.
  const extended=ends.every(e=>e!==null)&&Math.abs(ends[0]-ends[1])<=2/slicesPerSpan;
  return bins.map((bin,side)=>{
    const points=Array.from(bin.values()).flat();
    const boundary=extended?ends[side]:null;
    const heel=points.filter(p=>p.z<(boundary??.57)),front=points.filter(p=>p.z>=(boundary??.65));
    const pad=front.filter(p=>p.z<1.05),tip=front.filter(p=>p.z>=1.05);
    return {points,heel,front,pad,tip};
  });
}

// Ignore isolated low vertices on decorations. A sparse front or rear
// region cannot establish a reliable ground plane.
function low(samples){
  let a=Infinity,b=Infinity,c=Infinity;
  for(const {y} of samples){
    if(y<a){c=b;b=a;a=y;}
    else if(y<b){c=b;b=y;}
    else if(y<c)c=y;
  }
  return samples.length>=6?c:NaN;
}

const tenth=n=>Math.round(n*10)/10;

// Fit once in the shaped rest pose. All distances except the final lift
// are relative to the ankle-to-toe span (typically about 10 cm).
export function fitShoePose(meshes,rig){
  const shoes=meshes.filter(mesh=>{
    const part=mesh.userData.previewPart;
    return mesh.visible&&!mesh.userData.shadowOnly&&part?.role==="clothes"&&[7,8].includes(part.partIndex);
  });
  if(!shoes.length||shoes.some(m=>!m.isSkinnedMesh||m.userData.previewPart.partIndex!==shoes[0].userData.previewPart.partIndex))return null;
  const feet=[];
  for(const side of ["L","R"]){
    const joint=name=>rig.names.get("cf_j_"+name+"_"+side);
    const leg=joint("leg03"),foot=joint("foot"),toes=joint("toes");
    if(!leg||foot?.parent!==leg||toes?.parent!==foot)return null;
    const origin=foot.getWorldPosition(new Vector3());
    const span=toes.getWorldPosition(new Vector3()).sub(origin);
    if(!(span.z>.025&&span.z<.4&&Math.abs(span.x)<span.z*.4&&Math.abs(span.y)<span.z*.4))return null;
    const joints=[leg,foot,toes];
    feet.push({joints,rest:joints.map(b=>b.quaternion.clone()),origin,length:span.z});
  }
  const soles=sampleSoles(shoes,feet);
  // A strap above the ankle with no supporting sole is not a toe box.
  if(!soles.every(s=>low(s.front)<-.04))return null;
  const before=soles.map(s=>low(s.front)-low(s.heel));
  if(!before.every(g=>g>.14&&g<1)||Math.abs(before[0]-before[1])>.12)return null;

  const point=new Vector3();
  let best=null;
  function evaluate(total,toes,offset=0){
    if(total<5||total>50||toes>0||toes< -48||Math.abs(total+toes)>18)return;
    // Several angle pairs can place the same rigid sole flat. Prefer the
    // familiar preset's distribution of motion across the two joints.
    const leg=tenth(total*25/35+offset),ankle=tenth(total-leg);
    if(leg<0||leg>38||ankle<0||ankle>24)return;
    const angles=[leg,ankle,toes];
    for(const {joints,rest} of feet){
      joints.forEach((b,i)=>{b.quaternion.copy(rest[i]);b.rotateX(angles[i]*Math.PI/180);});
      joints[0].updateMatrixWorld(true);
    }
    let error=0,lift=0;
    for(let side=0;side<2;side++){
      const {length,origin}=feet[side],s=soles[side];
      for(const v of s.points){
        v.mesh.getVertexPosition(v.i,point);
        v.y=(point.y-origin.y)/length;
      }
      const rear=low(s.heel),front=low(s.front),bottom=low(s.points);
      const gap=Math.abs(front-rear);
      if(!(gap<Math.min(.09,before[side]*.45))||!Number.isFinite(bottom)||Math.min(rear,front)-bottom>.05)return;
      // A slightly raised toe is preferable to balancing on the very tip.
      const slope=low(s.tip)-low(s.pad);
      const tilt=Number.isFinite(slope)?Math.max(0,-slope-.03,slope-.07):0;
      error=Math.max(error,gap+.4*tilt);
      // Flat KK/KKS soles sit about 0.31 foot spans below the ankle.
      lift=Math.max(lift,(-bottom-.31)*length);
    }
    const score=error+.0008*Math.abs(toes+total*30/35)+.001*Math.abs(offset);
    if(Number.isFinite(score)&&lift<=.16&&(!best||score<best.score))
      best={total,toes,offset,leg,ankle,score,height:Math.round(lift*1000)/1000};
  }

  try{
    for(let total=5;total<=50;total+=5){
      const bend=Math.round(total*30/35);
      for(const delta of [0,8,-8])evaluate(total,Math.min(0,delta-bend));
    }
    if(!best)return null;
    for(const step of [2,1,.5]){
      const {total,toes,offset}=best;
      for(const d of [-step,0,step])for(const t of [-step,0,step])
        if(d||t)evaluate(total+d,toes+t,offset);
      for(const d of [-step,step])evaluate(best.total,best.toes,offset+d);
    }
    const {leg,ankle,toes,height}=best;
    return {leg,ankle,toes,height};
  }finally{
    for(const {joints,rest} of feet){
      joints.forEach((b,i)=>b.quaternion.copy(rest[i]));
      joints[0].updateMatrixWorld(true);
    }
  }
}
