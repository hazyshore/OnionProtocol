import {Box3,Object3D,Vector3} from "./vendor/model/three.js";

// Accessories can include unused or transparent geometry well below the
// soles. Keep them in the framing, but anchor the floor to feet and shoes.
// The Unity heel controller still calibrates its own warped shoe geometry.
export function poseBounds(meshes) {
  const box=new Box3(), bounds=new Box3();
  let contact=Infinity;
  for(const mesh of meshes){
    bounds.setFromObject(mesh,true);
    box.union(bounds);
    if(!mesh.visible||mesh.userData.shadowOnly)continue;
    const part=mesh.userData.previewPart;
    if(part?.role==="body"||part?.role==="clothes"&&(part.partIndex===7||part.partIndex===8))
      contact=Math.min(contact,bounds.min.y);
  }
  if(Number.isFinite(contact))box.min.y=contact;
  return box;
}

// Sample in character space once per pose. Moving shoes, hair and accessories
// must not drag the camera around during an animation. The height is for
// framing only. Every point on the vertical axis through the ankles is fixed.
export function orbitCenter(rig,bounds,heel=null) {
  if(heel?.leg)return shoePivot(rig,bounds)(heel.leg);
  const center=bounds.getCenter(new Vector3());
  function joint(name,side){
    const bone=rig.names.get(name+"_"+side);
    if(!bone)return null;
    const point=bone.getWorldPosition(new Vector3());
    return Number.isFinite(point.x)&&Number.isFinite(point.z)?point:null;
  }
  for(const name of ["cf_j_foot","cf_j_toes"]){
    const left=joint(name,"L"),right=joint(name,"R");
    if(left&&right)return center.set((left.x+right.x)/2,center.y,(left.z+right.z)/2);
  }
  for(const name of ["cf_j_hips","cf_j_root"]){
    const p=rig.names.get(name)?.getWorldPosition(new Vector3());
    if(p&&Number.isFinite(p.x)&&Number.isFinite(p.z))return center.set(p.x,center.y,p.z);
  }
  return center;
}

// Freeze the leg transforms at the same instant as the bare pivot. A slider
// change during a walk must not recenter the camera on the current stride.
export function shoePivot(rig,bounds,bare=orbitCenter(rig,bounds)) {
  const feet=[];
  for(const side of ["L","R"]){
    const foot=rig.names.get("cf_j_foot_"+side),calf=foot?.parent;
    if(calf?.name!=="cf_j_leg03_"+side||rig.names.get("cf_j_toes_"+side)?.parent!==foot)return ()=>bare;
    feet.push({offset:foot.position.clone().multiply(calf.scale),rotation:calf.quaternion.clone(),
      position:calf.position.clone(),world:calf.parent?.matrixWorld.clone()});
  }
  const axis=new Vector3(1,0,0);
  return leg=>{
    if(!leg)return bare;
    const center=new Vector3();
    for(const f of feet){
      const point=f.offset.clone().applyAxisAngle(axis,leg*Math.PI/180).applyQuaternion(f.rotation).add(f.position);
      if(f.world)point.applyMatrix4(f.world);
      center.addScaledVector(point,.5);
    }
    center.y=bare.y;
    return Number.isFinite(center.x)&&Number.isFinite(center.z)?center:bare;
  };
}

// Simulate in character space. The render root carries all geometry through
// the fixed studio light, without rotating gravity or applying inertia twice.
export function createTurntable() {
  const root=new Object3D(), rig=new Object3D(), attachments=[];

  function add(mesh) {
    if (mesh.isSkinnedMesh) {
      // Both animated and simulated joints stay in the separate rig. Three's
      // attached mode would cancel the model matrix after skinning.
      mesh.bindMode="detached";
    } else if (mesh.parent) {
      mesh.updateMatrix();
      attachments.push({mesh,anchor:mesh.parent,local:mesh.matrix.clone()});
      mesh.matrixAutoUpdate=false;
    }
    root.add(mesh);
  }

  function updatePose() {
    rig.updateMatrixWorld(true);
    for (const {mesh,anchor,local} of attachments) {
      mesh.matrix.multiplyMatrices(anchor.matrixWorld,local);
      mesh.matrixWorldNeedsUpdate=true;
    }
  }

  function rotate(yaw,center) {
    root.rotation.y=-yaw;
    root.position.copy(center).applyQuaternion(root.quaternion).negate().add(center);
    root.updateMatrix();
  }

  return {root,rig,add,updatePose,rotate};
}
