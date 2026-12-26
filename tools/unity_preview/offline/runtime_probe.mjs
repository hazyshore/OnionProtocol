// Private QA summaries only. Compare palette round trips on the actual weighted
// head vertices; never feed measurements or reference frames to the renderer.
import * as T from "../../../frontend/vendor/model/three.js";

function measure(mesh) {
  const {position,skinIndex,skinWeight}=mesh.geometry.attributes;
  const skeleton=mesh.skeleton;
  if(!skeleton||!skinIndex||!skinWeight)return null;
  const p=new T.Vector3(),q=new T.Quaternion(),s=new T.Vector3();
  const exact=[],flat=[];
  for(const [index,b] of skeleton.bones.entries()){
    const m=b.matrixWorld,inv=skeleton.boneInverses[index];
    m.decompose(p,q,s);
    exact.push(new T.Matrix4().multiplyMatrices(m,inv));
    flat.push(new T.Matrix4().compose(p,q.normalize(),s).multiply(inv));
  }
  const a=new T.Vector3(),b=new T.Vector3(),v=new T.Vector3(),temp=new T.Vector3();
  let max=0,squared=0,above=0;
  for(let i=0;i<position.count;i++){
    v.fromBufferAttribute(position,i);
    a.set(0,0,0);b.set(0,0,0);
    for(let j=i*4;j<i*4+4;j++){
      const w=skinWeight.array[j],k=skinIndex.array[j];
      if(!w)continue;
      a.addScaledVector(temp.copy(v).applyMatrix4(exact[k]),w);
      b.addScaledVector(temp.copy(v).applyMatrix4(flat[k]),w);
    }
    const d=a.distanceTo(b);
    max=Math.max(max,d);squared+=d*d;
    if(d>1e-4)above++;
  }
  return {max,rms:Math.sqrt(squared/position.count),vertices:position.count,above};
}

export function audit(geometry,sources,materials){
  return geometry.filter(({item})=>item.previewPart?.role==="head"||item.previewPart?.role==="hair")
    .map(({mesh,item,ids})=>({
      name:item.name,
      transform:/^cf_O(face|_face|hitomi|_eyeline)/i.test(item.name)?measure(mesh):null,
      slots:ids.map((id,index)=>{
        const m=materials[id],s=sources.get(item.materials[index]);
        return {name:s.name,shader:s.shader,queue:s.queue,draw:m.draw?.queue,
          native:m.portrait?.shader,eye:m.eye,side:m.gazeSide,edited:[...s.edited||[]],
          cutoff:s.floats?._Cutoff,shadow:s.colors?._ShadowColor,extend:s.floats?._ShadowExtend};
      })
    }));
}
