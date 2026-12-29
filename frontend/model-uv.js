// UV0 comes from the same indexed geometry as the preview, including
// separated garment linings. Only visit submeshes using the selected slot.
function visitUV({bindings,meshes},visitor){
  for(const {mesh,index} of bindings){
    if(meshes&&!meshes.includes(mesh))continue;
    const g=mesh.geometry,uv=g?.attributes.uv;
    if(!uv?.count)continue;
    const indices=g.index?.array,length=indices?.length??uv.count;
    const groups=g.groups?.length?g.groups:[{materialIndex:0,start:0,count:length}];
    const triangle=visitor(uv);
    for(const group of groups){
      if(group.materialIndex!==index)continue;
      const end=Math.min(length,group.start+group.count);
      for(let i=group.start;i+2<end;i+=3){
        const a=indices?indices[i]:i,b=indices?indices[i+1]:i+1,c=indices?indices[i+2]:i+2;
        if(a<uv.count&&b<uv.count&&c<uv.count&&triangle(a,b,c))return true;
      }
    }
  }
  return false;
}

// Convert the raw UV0 returned by the posed ID pass to the selected map.
export function texturePoint(source,hit){
  if(!hit?.uv||!source.bindings.some(b=>b.mesh===hit.mesh&&b.index===hit.index)||
    source.meshes&&!source.meshes.includes(hit.mesh))return null;
  const [sx,sy,ox,oy]=source.transform;
  const fold=(n,clamped)=>clamped?Math.min(1,Math.max(0,n)):n===1?1:n-Math.floor(n);
  return [fold(hit.uv[0]*sx+ox,source.wrapU),fold(hit.uv[1]*sy+oy,source.wrapV)];
}

// Reject empty atlas space before setting the marker. The shader handles all
// matching islands, so mirrored sleeves and stacked UVs light up together.
export function containsUV(source,[u,v],onFace){
  const [sx,sy,ox,oy]=source.transform;
  return visitUV(source,uv=>(a,b,c)=>{
    const ax=uv.getX(a)*sx+ox,ay=uv.getY(a)*sy+oy;
    const bx=uv.getX(b)*sx+ox,by=uv.getY(b)*sy+oy;
    const cx=uv.getX(c)*sx+ox,cy=uv.getY(c)*sy+oy;
    const det=(bx-ax)*(cy-ay)-(by-ay)*(cx-ax);
    if(!Number.isFinite(det)||Math.abs(det)<1e-15)return false;
    const left=Math.min(ax,bx,cx)-u,right=Math.max(ax,bx,cx)-u;
    const bottom=Math.min(ay,by,cy)-v,top=Math.max(ay,by,cy)-v;
    const col=source.wrapU?0:Math.ceil(left),row=source.wrapV?0:Math.ceil(bottom);
    const nx=source.wrapU?1:Math.floor(right)-col+1,ny=source.wrapV?1:Math.floor(top)-row+1;
    if(nx*ny>1024)return false;
    for(let i=0;i<nx;i++)for(let j=0;j<ny;j++){
      const x=u+col+i-ax,y=v+row+j-ay;
      const p=(x*(cy-ay)-y*(cx-ax))/det,q=(y*(bx-ax)-x*(by-ay))/det;
      if(p>=-1e-6&&q>=-1e-6&&p+q<=1.000001){
        if(onFace){
          const dx=col+i,dy=row+j;
          onFace([[ax-dx,1-ay+dy],[bx-dx,1-by+dy],[cx-dx,1-cy+dy]]);
        }
        return true;
      }
    }
    return false;
  });
}

export function traceUV(source,line){
  const {transform,wrapU,wrapV}=source;
  const [sx,sy,ox,oy]=transform;
  if(![sx,sy,ox,oy].every(Number.isFinite))throw Error("贴图缩放或偏移无效");
  let count=0;
  visitUV(source,uv=>{
    const seen=new Set();
    function edge(a,b){
      if(a===b||a>=uv.count||b>=uv.count)return;
      const key=Math.min(a,b)*uv.count+Math.max(a,b);
      if(seen.has(key))return;
      seen.add(key);
      const x=uv.getX(a)*sx+ox,y=uv.getY(a)*sy+oy;
      const u=uv.getX(b)*sx+ox,v=uv.getY(b)*sy+oy;
      if(!Number.isFinite(x+y+u+v)||x===u&&y===v)return;
      // Translate the whole edge, then clip to the texture. Taking the
      // fractional part per vertex would draw seams across the full map.
      const left=Math.min(x,u),right=Math.max(x,u),bottom=Math.min(y,v),top=Math.max(y,v);
      if(wrapU&&(right<0||left>1)||wrapV&&(top<0||bottom>1))return;
      const col=wrapU||left===1&&right===1?0:Math.floor(left);
      const row=wrapV||bottom===1&&top===1?0:Math.floor(bottom);
      const cols=wrapU?1:Math.max(1,Math.ceil(right)-col);
      const rows=wrapV?1:Math.max(1,Math.ceil(top)-row);
      if(cols*rows>256||count+cols*rows>1000000)throw Error("UV 网格或贴图重复次数过多，请减小缩放");
      for(let i=0;i<cols;i++)for(let j=0;j<rows;j++){
        // Unity UVs have their origin at bottom left, PNGs at top left.
        line(x-col-i,1-y+row+j,u-col-i,1-v+row+j);
        count++;
      }
    }
    return (a,b,c)=>{edge(a,b);edge(b,c);edge(c,a);};
  });
  return count;
}

export function uvSize(width,height,longEdge){
  if(!longEdge)return [width,height];
  const scale=longEdge/Math.max(width,height);
  return [Math.max(1,Math.round(width*scale)),Math.max(1,Math.round(height*scale))];
}

export function uvPath(source,width,height){
  const path=new Path2D();
  const count=traceUV(source,(x,y,u,v)=>{
    path.moveTo(x*width,y*height);
    path.lineTo(u*width,v*height);
  });
  if(!count)throw Error("当前材质没有可显示的 UV0 线框");
  return path;
}

// Both the viewport and exported image use this full, unzoomed path.
export function paintUV(ctx,path,image,{color,opacity},width,height,stroke){
  ctx.save();
  ctx.beginPath();
  ctx.rect(0,0,width,height);
  ctx.clip();
  ctx.scale(width/image.naturalWidth,height/image.naturalHeight);
  ctx.strokeStyle=color;
  ctx.globalAlpha=opacity;
  ctx.lineWidth=stroke*image.naturalWidth/width;
  ctx.stroke(path);
  ctx.restore();
}

export async function uvPNG(path,image,style,edge,includeImage){
  const [w,h]=uvSize(image.naturalWidth,image.naturalHeight,edge);
  const canvas=document.createElement("canvas");
  canvas.width=w;canvas.height=h;
  try{
    const ctx=canvas.getContext("2d");
    if(!ctx)throw Error("无法创建导出画布，请降低分辨率");
    if(includeImage)ctx.drawImage(image,0,0,w,h);
    paintUV(ctx,path,image,style,w,h,1);
    const blob=await new Promise(resolve=>canvas.toBlob(resolve,"image/png"));
    if(!blob)throw Error("PNG 编码失败，请降低分辨率");
    return blob;
  }finally{canvas.width=canvas.height=0;}
}
