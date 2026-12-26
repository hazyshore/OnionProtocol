import {Matrix4, Vector3, BufferAttribute} from "./vendor/model/three.js";

// Some exported garments and hair have an inward-facing UV layout on the exact
// same surface. When both passes draw both sides the lining wins the depth
// tie. Split just the paired triangles, preserving single sheets and trims.
export function separateLining(g,sources) {
  const {position,uv,skinIndex,skinWeight}=g.attributes;
  if(!uv||!position||!g.index||g.groups.length<2||g.index.count>600000)return;
  const atlas=new Map();
  for(const group of g.groups){
    const src=sources[group.materialIndex];
    if(!src||src.copied||!/^Shader Forge\/main_(opaque|alpha|hair(?:_front)?)$/i.test(src.shader)||
       ["_Cull","_CullMode","_CullOption"].some(k=>src.edited?.has(k)||src.floats?.[k]!=null))continue;
    const texture=src.textures?.find(t=>t.property==="_MainTex")?.texture;
    if(!texture)continue;
    if(!atlas.has(texture))atlas.set(texture,[]);
    atlas.get(texture).push(group);
  }
  const indices=g.index.array,paired=new Set();
  for(const groups of atlas.values()){
    if(groups.length<2||groups.every(g=>g.materialIndex===groups[0].materialIndex))continue;
    const points=new Map(),faces=new Map(),ids=new Uint32Array(position.count);
    function vertex(i){
      if(ids[i])return ids[i];
      let key=[position.getX(i),position.getY(i),position.getZ(i)].map(x=>Math.round(x*1e5)).join("/");
      if(skinIndex&&skinWeight){
        for(let k=0;k<4;k++){
          const w=Math.round(skinWeight.array[i*4+k]*1e4);
          if(w)key+=":"+skinIndex.array[i*4+k]+","+w;
        }
      }
      if(!points.has(key))points.set(key,points.size+1);
      return ids[i]=points.get(key);
    }
    for(const {start,count,materialIndex} of groups){
      for(let j=start;j<start+count;j+=3){
        const u=indices[j],v=indices[j+1],w=indices[j+2];
        let a=vertex(u),b=vertex(v),c=vertex(w);
        if(a===b||b===c||c===a)continue;
        if(b<a&&b<c)[a,b,c]=[b,c,a];
        else if(c<a&&c<b)[a,b,c]=[c,a,b];
        const key=a+"/"+Math.min(b,c)+"/"+Math.max(b,c);
        // Compare atlas regions by UV centroid. Copied layers and coincident
        // faces sampling the same texels do not need a different draw state.
        const x=uv.getX(u)+uv.getX(v)+uv.getX(w),y=uv.getY(u)+uv.getY(v)+uv.getY(w);
        const first=faces.get(key);
        if(!first){faces.set(key,{j,materialIndex,b,x,y});continue;}
        if(first.materialIndex===materialIndex||first.b===b||
           Math.abs(first.x-x)+Math.abs(first.y-y)<1e-5)continue;
        paired.add(first.j);paired.add(j);
      }
    }
  }
  if(!paired.size)return;
  // Index buffers can be shared by other renderers. Never reorder their data.
  const next=indices.slice(),groups=[];
  for(const group of g.groups){
    const {start,count,materialIndex}=group;
    let at=start;
    for(const lining of [false,true]){
      const begin=at;
      for(let j=start;j<start+count;j+=3){
        if(paired.has(j)!==lining)continue;
        next[at++]=indices[j];next[at++]=indices[j+1];next[at++]=indices[j+2];
      }
      if(at>begin)groups.push({start:begin,count:at-begin,materialIndex,lining});
    }
  }
  g.setIndex(new BufferAttribute(next,1));g.groups=groups;
}

// Offset the outer fabric in the shaped bind pose, then transform that
// offset back per vertex. Neither the body nor shared packet buffers change.
export function fitOverInner(mesh,skin,rig,layer){
  const {position,normal,skinWeight,skinIndex}=mesh.geometry.attributes;
  const hips=rig.names.get("cf_j_hips"),neck=rig.names.get("cf_j_neck");
  if(!normal||!skinWeight||!skinIndex||!hips||!neck)return;
  const hipY=hips.matrixWorld.elements[13],height=neck.matrixWorld.elements[13]-hipY;
  if(!(height>.05))return;
  const {bones,boneInverses}=mesh.skeleton;
  const palette=bones.map((b,i)=>new Matrix4().multiplyMatrices(b.matrixWorld,boneInverses[i]));
  const torso=skin.joints.map(name=>/^c[fm]_[sdj]_(bust|bnip|spine|shoulder|arm0|waist)/i.test(name));
  const blend=new Matrix4(),p=new Vector3(),d=new Vector3(),out=position.clone();
  // Keep the collar outside the shirt as the shoulder bends.
  const gap=Math.min(.01,height*(layer==="collar" ? .037 : .033));
  for(let i=0;i<position.count;i++){
    let weight=0;
    blend.elements.fill(0);
    for(let k=0;k<4;k++){
      const j=skinIndex.getComponent(i,k),w=skinWeight.getComponent(i,k);
      if(!w||!palette[j])continue;
      if(torso[j])weight+=w;
      for(let n=0;n<16;n++)blend.elements[n]+=palette[j].elements[n]*w;
    }
    if(!weight||Math.abs(blend.determinant())<1e-7)continue;
    p.fromBufferAttribute(position,i);
    const y=(d.copy(p).applyMatrix4(blend).y-hipY)/height;
    // Leave a tucked hem inside the waist trim, with full clearance at
    // the upper torso. The accessory and the shirt retain their skin weights.
    const lower=layer==="overlay"?(y-.08)/.14:(y+.19)/.25;
    const fade=Math.min(1,weight*2,lower,(1.16-y)/.16);
    if(fade<=0)continue;
    blend.setPosition(0,0,0);
    d.fromBufferAttribute(normal,i).transformDirection(blend).multiplyScalar(gap*fade).applyMatrix4(blend.invert());
    out.setXYZ(i,p.x+d.x,p.y+d.y,p.z+d.z);
  }
  mesh.geometry.setAttribute("position",out);
}

// A modded sailor shirt can project past the stock tie. Measure its front
// surface in the shaped pose and lift the hanging part as one piece, keeping
// the neckline pinned. Ignore unrelated panels and gaps too large to be a seam.
export function fitSailorTie(shirt,tie,skin) {
  const g=tie.geometry,{position,skinIndex,skinWeight}=g.attributes;
  const index=shirt.geometry.index;
  if(!skinIndex||!skinWeight||!index||!shirt.isSkinnedMesh||!tie.isSkinnedMesh)return;
  const moving=skin.joints.map(name=>/^cf_j_spinesk_0[1-9]$/.test(name));
  if(!moving.some(Boolean)||index.count*position.count>24000000)return;
  const points=[];
  for(let i=0;i<position.count;i++){
    let weight=0;
    for(let j=0;j<4;j++)if(moving[skinIndex.getComponent(i,j)])weight+=skinWeight.getComponent(i,j);
    if(weight>.01)points.push({i,weight,p:tie.getVertexPosition(i,new Vector3())});
  }
  if(!points.length)return;
  const verts=new Map();
  function at(i){
    const id=index.getX(i);
    if(!verts.has(id))verts.set(id,shirt.getVertexPosition(id,new Vector3()));
    return verts.get(id);
  }
  let lift=0;
  for(let j=0;j<index.count;j+=3){
    const a=at(j),b=at(j+1),c=at(j+2);
    const dx=b.x-a.x,dy=b.y-a.y,ex=c.x-a.x,ey=c.y-a.y;
    const det=dx*ey-dy*ex;
    if(Math.abs(det)<1e-10)continue;
    const low=Math.min(a.y,b.y,c.y),high=Math.max(a.y,b.y,c.y);
    for(const {p,weight} of points){
      if(weight<.5||p.y<low||p.y>high)continue;
      const u=((p.x-a.x)*ey-(p.y-a.y)*ex)/det;
      const v=((p.y-a.y)*dx-(p.x-a.x)*dy)/det;
      if(u<0||v<0||u+v>1)continue;
      const overlap=a.z+u*(b.z-a.z)+v*(c.z-a.z)-p.z;
      if(overlap<.025)lift=Math.max(lift,overlap+.005);
    }
  }
  if(lift<=0)return;
  const out=position.clone(),delta=new Vector3(),blend=new Matrix4();
  const {bones,boneInverses}=tie.skeleton;
  const palette=bones.map((bone,i)=>new Matrix4().multiplyMatrices(bone.matrixWorld,boneInverses[i]));
  for(const {i,weight} of points){
    blend.elements.fill(0);
    for(let k=0;k<4;k++){
      const w=skinWeight.getComponent(i,k),bone=palette[skinIndex.getComponent(i,k)];
      if(w&&bone)for(let n=0;n<16;n++)blend.elements[n]+=bone.elements[n]*w;
    }
    if(Math.abs(blend.determinant())<1e-7)continue;
    delta.set(0,0,weight*Math.min(.016,lift)).applyMatrix4(blend.setPosition(0,0,0).invert());
    out.setXYZ(i,position.getX(i)+delta.x,position.getY(i)+delta.y,position.getZ(i)+delta.z);
  }
  g.setAttribute("position",out);
}

// Jacket and shirt sleeves are independently skinned. Some stock pairs have
// less than a millimetre between them before the elbow even starts bending.
// Fit just the overlapping span once, in the character's shaped bind pose.
export function fitSleeves(layers,rig) {
  if (!layers.some(l=>l.outer) || !layers.some(l=>!l.outer)) return;
  const p=new Vector3(), axis=new Vector3(), radial=new Vector3();
  const transform=new Matrix4(), blended=new Matrix4();
  for (const side of ["L","R"]) {
    const arm=["arm00","forearm01","hand"].map(name=>rig.names.get("cf_j_"+name+"_"+side));
    if (arm.some(b=>!b)) continue;
    const [shoulder,elbow,wrist]=arm.map(b=>new Vector3().setFromMatrixPosition(b.matrixWorld));
    const upper=shoulder.distanceTo(elbow), lower=elbow.distanceTo(wrist);
    if (upper<1e-5 || lower<1e-5) continue;
    const begin=[1,1], reach=[0,0], samples=[];
    for (const layer of layers) {
      const {mesh,skin,outer}=layer, {skinWeight,skinIndex,position}=mesh.geometry.attributes;
      if (!skinWeight || !skinIndex) continue;
      const sleeve=skin.joints.map(j=>typeof j==="string" && j.endsWith("_"+side) && /^cf_s_(?:arm|forearm|elbo|wrist)/.test(j));
      if (!sleeve.some(Boolean)) continue;
      for (let i=0;i<position.count;i++) {
        let weight=0;
        for (let k=0;k<4;k++) if (sleeve[skinIndex.getComponent(i,k)]) weight+=skinWeight.getComponent(i,k);
        if (weight<.1) continue;
        mesh.getVertexPosition(i,p);
        const forearm=axis.subVectors(p,elbow).dot(radial.subVectors(wrist,elbow))>0;
        const start=forearm ? elbow : shoulder;
        axis.subVectors(forearm?wrist:elbow,start).normalize();
        radial.subVectors(p,start);
        const distance=radial.dot(axis);
        radial.addScaledVector(axis,-distance);
        const t=(distance+(forearm?upper:0))/(upper+lower);
        if (!(t>=0 && t<=1.05) || radial.length()>.42*upper) continue;
        const index=Number(outer);
        begin[index]=Math.min(begin[index],t);
        reach[index]=Math.max(reach[index],t);
        samples.push({layer,i,t,weight,radial:radial.clone()});
      }
    }
    const start=Math.max(...begin), end=Math.min(...reach);
    if (end-start<.1) continue;
    for (const {layer,i,t,weight,radial} of samples) {
      const fade=Math.min(1,(t-start)/.06,(end-t)/.09,weight*1.5);
      if (fade<=0) continue;
      const {mesh,outer}=layer, {bones,boneInverses}=mesh.skeleton;
      const {skinWeight,skinIndex,position}=mesh.geometry.attributes;
      // Transform the displacement back to mesh space. Radial offsets keep
      // duplicated UV seams closed, including those with split normals.
      blended.elements.fill(0);
      for (let k=0;k<4;k++) {
        const j=skinIndex.getComponent(i,k), w=skinWeight.getComponent(i,k);
        if (!w) continue;
        transform.multiplyMatrices(bones[j].matrixWorld,boneInverses[j]);
        for (let n=0;n<16;n++) blended.elements[n]+=w*transform.elements[n];
      }
      if (Math.abs(blended.determinant())<1e-6) continue;
      const gap=Math.min(.009*(upper+lower),radial.length()*.14)*fade;
      radial.setLength(gap*(outer ? .45 : -.55)).applyMatrix4(blended.setPosition(0,0,0).invert());
      if (!layer.fitted) {
        layer.fitted=new BufferAttribute(position.array.slice(),3);
        mesh.geometry.setAttribute("position",layer.fitted);
      }
      p.fromBufferAttribute(position,i).add(radial);
      layer.fitted.setXYZ(i,p.x,p.y,p.z);
    }
  }
}
