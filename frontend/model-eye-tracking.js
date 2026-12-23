import {Matrix4,Quaternion,Vector3} from "./vendor/model/three.js";

const degrees=180/Math.PI;
const vector=a=>new Vector3(-a[0],a[1],a[2]);
const valid=(v,n)=>Array.isArray(v)&&v.length===n&&v.every(Number.isFinite);

// The rest frame defines the gaze axes before facial sliders move the parents.
// Compose the shaped chain separately, including inherited non-uniform scale.
function frame(nodes,index){
  const matrix=new Matrix4(),rotation=new Quaternion();
  const local=new Matrix4(),q=new Quaternion();
  if(!Number.isInteger(index)||index<0)return null;
  for(let depth=0;index>=0;depth++){
    const n=nodes?.[index];
    if(depth>=64||!n||!Number.isInteger(n.parent)||!valid(n.position,3)||
       !valid(n.rotation,4)||!valid(n.scale,3))return null;
    const [x,y,z,w]=n.rotation;
    q.set(x,-y,-z,w).normalize();
    matrix.premultiply(local.compose(vector(n.position),q,new Vector3(...n.scale)));
    rotation.premultiply(q);
    index=n.parent;
  }
  if(!Number.isFinite(matrix.determinant())||Math.abs(matrix.determinant())<1e-10)return null;
  return {matrix,rotation,position:new Vector3().setFromMatrixPosition(matrix)};
}

export function createEyeTracking(data,state){
  if(![1,3].includes(state?.lookType)||data?.eyes?.length!==2||!data.referenceNodes||
     !valid(data.look,3)||!valid(data.up,3)||!Number.isFinite(state.bendingMultiplier)||
     !Number.isFinite(state.maxAngleDifference))return null;
  const rest=data.referenceNodes,posed=data.headNodes;
  const root=frame(posed,data.root),initial=frame(rest,data.root),center=frame(posed,data.center);
  if(!root||!initial||!center)return null;
  const eyes=[];
  for(const index of data.eyes){
    const joint=frame(posed,index),parent=posed?.[index]?.parent;
    const prior=frame(rest,parent),current=frame(posed,parent);
    if(!joint||!prior||!current||rest[index]?.parent!==parent||
       rest[index]?.name!==posed[index]?.name||joint.position.length()>.5)return null;
    const basis=current.rotation.multiply(prior.rotation.invert()).multiply(initial.rotation);
    const forward=vector(data.look).applyQuaternion(basis).normalize();
    const right=forward.clone().cross(vector(data.up).applyQuaternion(basis)).normalize();
    if(right.lengthSq()<.99)return null;
    eyes.push({position:joint.position,forward,right,up:right.clone().cross(forward),angles:[0,0]});
  }
  const headQ=new Quaternion(),centerQ=new Quaternion(),rootQ=new Quaternion();
  const axisQuaternion=new Quaternion(),target=new Vector3(),origin=new Vector3(),dir=new Vector3(),offset=new Vector3();
  const worldCenter=new Matrix4(),inverse=new Matrix4();
  const angles=eyes.map(e=>e.angles);
  const front=new Vector3(0,-Math.sin(5/degrees),Math.cos(5/degrees));
  const spacing=data.correct&&Number.isFinite(data.separation)?data.separation:0;

  return (world,camera)=>{
    world.decompose(origin,headQ,dir);
    headQ.normalize();
    rootQ.copy(headQ).multiply(root.rotation);
    origin.copy(root.position).applyMatrix4(world);
    target.copy(camera);
    dir.subVectors(target,origin).applyQuaternion(axisQuaternion.copy(rootQ).invert());
    const h=Math.abs(Math.atan2(dir.x,dir.z)*degrees);
    const v=Math.abs(Math.atan2(dir.y,dir.z)*degrees);
    if(state.lookType===3||h>state.hAngleLimit||v>state.vAngleLimit){
      target.copy(front).applyQuaternion(rootQ).multiplyScalar(state.forntTagDis||1).add(origin);
    }
    offset.set(0,0,0);
    if(data.correct){
      worldCenter.multiplyMatrices(world,center.matrix);
      centerQ.copy(headQ).multiply(center.rotation);
      inverse.copy(worldCenter).invert();
      target.applyMatrix4(inverse);
      target.z=Math.max(.5,target.z);
      target.applyMatrix4(worldCenter);
      origin.setFromMatrixPosition(worldCenter);
      dir.subVectors(target,origin);
      // The binocular targets sit in a yaw-only camera frame under the
      // shaped eye centre. Transform offsets, never scale the viewing ray.
      offset.set(dir.z,0,-dir.x).normalize().multiplyScalar(spacing);
      offset.applyQuaternion(centerQ.invert()).applyMatrix4(worldCenter).sub(origin);
    }
    headQ.invert();
    for(const [i,eye] of eyes.entries()){
      origin.copy(eye.position).applyMatrix4(world);
      dir.subVectors(target,origin).addScaledVector(offset,i?-1:1).applyQuaternion(headQ);
      const x=dir.dot(eye.right),z=dir.dot(eye.forward);
      eye.angles[0]=Math.atan2(x,z)*degrees;
      eye.angles[1]=Math.atan2(dir.dot(eye.up),Math.hypot(x,z))*degrees;
    }
    return angles;
  };
}
