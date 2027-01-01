// RGB24, 32 horizontal blue slices, bottom row first, as in Amplify Color.
export const size=32**3*3;
export function atlas(sample){
  const rgb=new Uint8ClampedArray(size);
  let i=0;
  for(let g=0;g<32;g++)for(let b=0;b<32;b++)for(let r=0;r<32;r++){
    for(const c of sample(r/31,g/31,b/31))rgb[i++]=c*255;
  }
  return new Uint8Array(rgb.buffer);
}
// .cube rows advance red first, then green, then blue. Resample both
// file types once, including non-default input domains and end points.
function resample(n,data,lo=[0,0,0],hi=[1,1,1]){
  return atlas((...color)=>{
    const p=color.map((v,i)=>Math.max(0,Math.min(1,(v-lo[i])/(hi[i]-lo[i])))*(n-1));
    const [r,g,b]=p.map(Math.floor),out=[0,0,0];
    for(let dz=0;dz<2;dz++)for(let dy=0;dy<2;dy++)for(let dx=0;dx<2;dx++){
      const w=(dx?p[0]-r:1-p[0]+r)*(dy?p[1]-g:1-p[1]+g)*(dz?p[2]-b:1-p[2]+b);
      if(!w)continue;
      const i=((b+dz)*n*n+(g+dy)*n+r+dx)*3;
      for(let k=0;k<3;k++)out[k]+=data[i+k]*w;
    }
    return out;
  });
}
export function parseCube(text){
  let n=0,values,count=0,lo=[0,0,0],hi=[1,1,1];
  const error=()=>{throw Error("需要完整的 2–64 阶 3D .cube 调色表");};
  for(const raw of text.split(/\r?\n/)){
    const line=raw.split("#",1)[0].trim();
    if(!line||/^TITLE\s/.test(line))continue;
    const parts=line.split(/\s+/);
    if(parts[0]==="LUT_3D_SIZE"){
      if(n||parts.length!==2)error();
      n=Number(parts[1]);
      if(!Number.isInteger(n)||n<2||n>64)error();
      values=new Float32Array(n**3*3);
      continue;
    }
    const key=parts[0];
    if(key==="DOMAIN_MIN"||key==="DOMAIN_MAX")parts.shift();
    const tuple=parts.map(Number);
    if(tuple.length!==3||tuple.some(v=>!Number.isFinite(v)||Math.abs(v)>65536))error();
    if(key==="DOMAIN_MIN")lo=tuple;
    else if(key==="DOMAIN_MAX")hi=tuple;
    else{
      if(!values||count>=values.length)error();
      values.set(tuple,count);count+=3;
    }
  }
  if(!n||count!==values.length||hi.some((v,i)=>v<=lo[i]))error();
  return resample(n,values,lo,hi);
}
export function pngLut(w,n,rgba){
  if(w!==n*n||n<2||n>64||rgba.length!==w*n*4)throw Error("请选择横向 LUT 图，例如 1024 × 32 PNG");
  if(n===32){
    const rgb=new Uint8Array(size);
    for(let y=0;y<n;y++){
      let j=(31-y)*3072;
      for(let i=y*4096;i<(y+1)*4096;i+=4){
        rgb[j++]=rgba[i];rgb[j++]=rgba[i+1];rgb[j++]=rgba[i+2];
      }
    }
    return rgb;
  }
  const data=new Float32Array(n**3*3);
  for(let b=0;b<n;b++)for(let g=0;g<n;g++)for(let r=0;r<n;r++){
    const i=((n-1-g)*w+b*n+r)*4,j=(b*w+g*n+r)*3;
    for(let k=0;k<3;k++)data[j+k]=rgba[i+k]/255;
  }
  return resample(n,data);
}
