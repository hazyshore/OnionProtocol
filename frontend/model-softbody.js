import {Matrix4,Quaternion,Vector3} from "./vendor/model/three.js";

const limit=(n,min,max)=>Math.min(max,Math.max(min,n));

// Unitless controls for the preview's 60 Hz solver. The Natural reference
// uses percentages for compliance/viscosity and ratios for the other fields.
export const naturalProfile=Object.freeze({
  horizontal:.584,vertical:.906,forward:.519,firmness:.757,lag:.4,viscosity:.714,
  largeDamping:1.7,rebound:.733,loss:.5,amount:1.929,softness:.588,
  squash:.348,stretch:1.348,transfer:1,tipMotion:.682,tipRebound:.621
});

const fields=new Map([
  ["Horizontal Compliance",["horizontal",100,1]],["Vertical Compliance",["vertical",100,1]],
  ["Forward Compliance",["forward",100,1]],["Root Firmness",["firmness",1,1]],
  ["Tip Lag",["lag",1,1]],["Tissue Viscosity",["viscosity",100,1]],
  ["Large Motion Damping",["largeDamping",1,4]],["Rebound Amount",["rebound",1,2]],
  ["Recoil Loss",["loss",1,1]],["Motion Amount",["amount",1,5]],
  ["Softness (Joint Physics)",["softness",100,1]],["Squash",["squash",1,2]],
  ["Stretch",["stretch",1,2]],["Inertia Transfer",["transfer",1,2]],
  ["Motion Tip",["tipMotion",1,2]],["Rebound Tip",["tipRebound",1,2]]
]);
function decode(value){
  if(value.length>512)throw Error("预设字段过长");
  return new TextDecoder("utf-8",{fatal:true}).decode(Uint8Array.from(atob(value),c=>c.charCodeAt(0)));
}

// Parse text only. Presets can never select DLLs, paths or shader programs.
export function parseSoftBodyPreset(text){
  if(typeof text!=="string"||text.length>65536)throw Error("预设文件过大");
  const lines=text.replace(/^\uFEFF/,"").trim().split(/\r?\n/);
  if(lines.shift()!=="HS2STUDIO_SOFTBODY_PRESET_1")throw Error("无法识别此预设格式");
  if(!lines.includes("Group=Breast"))throw Error("请选择胸部物理预设（Breast）");
  const result={...naturalProfile},seen=new Set();
  let name="",count=0,expected=-1;
  for(const line of lines){
    if(line.startsWith("Name="))name=decode(line.slice(5)).replace(/[\u0000-\u001f\u007f]/g,"").slice(0,48);
    if(line.startsWith("ValueCount="))expected=Number(line.slice(11));
    if(!line.startsWith("Value."))continue;
    const m=/^Value\.([A-Za-z0-9+/]+={0,2})=([a-z]):(.*)$/.exec(line);
    if(!m)throw Error("预设字段格式错误");
    count++;
    const key=decode(m[1]);
    if(!key.startsWith("p."))continue;
    const spec=fields.get(key.slice(2));
    if(!spec)continue;
    const [id,divisor,max]=spec,n=Number(m[3]);
    if(seen.has(id)||m[2]!=="f"||!m[3].trim()||!Number.isFinite(n))throw Error("物理参数无效或重复");
    result[id]=limit(n/divisor,0,max);seen.add(id);
  }
  if(count!==expected||!seen.has("horizontal")||!seen.has("vertical")||!seen.has("forward"))throw Error("缺少必要的物理参数");
  return {name:name||"自定义",profile:Object.freeze(result),supported:seen.size,total:count};
}

const point=()=>new Vector3();
function section(){
  return {delta:new Matrix4(),scale:point().set(1,1,1),offset:point(),velocity:point()};
}
function clear(part){
  part.delta.identity();part.scale.set(1,1,1);
  part.offset.set(0,0,0);part.velocity.set(0,0,0);
}
export function createSoftBody(root,mid,tip,spine){
  const proximal=section(),distal=section();
  const x=point(),y=point(),z=point(),load=point(),tailLoad=point(),drive=point();
  const hinge=point(),nextHinge=point(),segment=point(),aim=point(),tilt=point();
  const q=new Quaternion(),inverseOrigin=new Matrix4();

  // Displacements are fractions of rest length, sampled along the moving
  // torso frame. Use two half steps per animation tick for stiff profiles.
  function integrate(state,drive,k,drag,maxOffset,extraDamping){
    const {offset,velocity}=state;
    for(let i=0;i<2;i++){
      const fraction=offset.length()/Math.max(.00001,maxOffset);
      const decay=Math.exp(-.5*(drag+extraDamping*fraction*fraction));
      velocity.addScaledVector(drive,.5).addScaledVector(offset,-k*.5)
        .multiplyScalar(decay).clampLength(0,.072);
      offset.addScaledVector(velocity,.5);
      if(offset.lengthSq()>maxOffset*maxOffset){
        offset.setLength(maxOffset);
        // Remove outward velocity at the limit instead of storing energy.
        const dot=offset.dot(velocity);
        if(dot>0)velocity.addScaledVector(offset,-dot/Math.max(offset.lengthSq(),1e-12));
      }
    }
  }

  function bend(part,from,to,anchor,p,weight){
    segment.subVectors(to,from);
    if(segment.lengthSq()<1e-12)segment.copy(z);
    else segment.normalize();
    const u=part.offset;
    tilt.copy(x).multiplyScalar(u.x).addScaledVector(y,u.y);
    aim.copy(segment).add(tilt).normalize();
    q.setFromUnitVectors(segment,aim);
    part.delta.makeRotationFromQuaternion(q).setPosition(anchor)
      .multiply(inverseOrigin.makeTranslation(-from.x,-from.y,-from.z));
    // Scale around each joint, leaving its position and segment length
    // intact. Two radial scale factors cancel the longitudinal change.
    const axial=1+limit(u.z*weight*(u.z<0?p.squash:p.stretch),-.035,.035);
    const radial=1/Math.sqrt(axial);
    part.scale.set(radial,radial,axial);
  }

  function reset(){clear(proximal);clear(distal);}
  function step(link,base,end,acceleration,length,p,turn=0,orbit=null){
    const compliance=link.compliance;
    if(compliance<=0||link.driveScale<=0||!p.amount||!p.transfer){reset();return;}
    z.subVectors(end,base).normalize();
    x.set(1,0,0);
    if(spine)x.transformDirection(spine.matrixWorld);
    x.addScaledVector(z,-x.dot(z));
    if(x.lengthSq()<1e-8)x.set(0,1,0).cross(z);
    if(x.lengthSq()<1e-8)x.set(0,0,1).cross(z);
    x.normalize();y.crossVectors(z,x).normalize();
    // Ver02 limits particle travel to twice the rest length times
    // (1 - stiffness). It does not attenuate the incoming turn impulse
    // by that same factor. Keep clip acceleration and orbit independent.
    drive.copy(acceleration).multiplyScalar(compliance);
    if(orbit)drive.add(orbit);
    load.set(drive.dot(x)*p.horizontal,drive.dot(y)*p.vertical,drive.dot(z)*p.forward)
      .multiplyScalar(link.driveScale*p.amount*p.transfer*(.45+.45*p.softness)/length).clampLength(0,.15);
    const clipLimit=.245*compliance,orbitLimit=Math.min(.245,2*compliance);
    const maxOffset=clipLimit+(orbitLimit-clipLimit)*turn;
    const stiffness=limit(link.spring*(1.18-.35*p.softness),.035,.68);
    const drag=link.damping*1.2+.14*p.viscosity+.16*p.loss+.04;
    const shock=.65*p.largeDamping;
    integrate(proximal,load,stiffness*(1+p.firmness*.65),drag+.10*p.firmness,maxOffset,shock);
    tailLoad.copy(load).multiplyScalar(p.tipMotion*(1-.6*p.lag))
      .addScaledVector(proximal.offset,stiffness*(.22+.68*p.lag));
    integrate(distal,tailLoad,stiffness*(1-.42*p.lag),
      Math.max(.15,drag-.10*p.rebound*p.tipRebound),maxOffset,shock);
    if(mid){
      hinge.setFromMatrixPosition(mid.matrixWorld);
      bend(proximal,base,hinge,base,p,1-p.firmness);
      nextHinge.copy(hinge).applyMatrix4(proximal.delta);
      bend(distal,hinge,end,nextHinge,p,1);
    }else bend(distal,base,end,base,p,1);
  }
  const sections=new Map();
  root.traverse(bone=>sections.set(bone,mid?proximal:distal));
  mid?.traverse(bone=>sections.set(bone,distal));
  // Some rigs put auxiliary bones alongside the middle joint.
  tip.traverse(bone=>sections.set(bone,distal));
  return {step,reset,sections};
}
