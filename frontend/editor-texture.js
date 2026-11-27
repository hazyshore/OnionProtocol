(() => {
  const get=(id)=>document.getElementById(id);
  const dialog=get("editor-texture-dialog");
  const viewport=get("editor-viewer-scroll");
  const image=get("editor-viewer-img");
  const modePicker=get("editor-viewer-mode");
  let detail;
  let zoom=100;
  let revision=0;
  let transformed;
  let natural={width:0,height:0};

  function sizeLabel(n) {
    if (n>=1024*1024) return (n/(1024*1024)).toFixed(2)+" MB";
    if (n>=1024) return (n/1024).toFixed(1)+" KB";
    return n+" B";
  }
  function hasNormal(texture) {
    return texture.properties?.some((name)=>name==="NormalMap" || name==="NormalMap2");
  }
  function meta(texture,size=texture.bytes) {
    const bits=[texture.width && texture.height ? texture.width+" × "+texture.height : "尺寸未知",sizeLabel(size),texture.format];
    if (texture.texId!==undefined) bits.unshift("TexID "+texture.texId);
    if (texture.group!=="embedded") bits.push("使用 "+texture.usage+" 次");
    if (texture.risks?.length) bits.push("风险 "+texture.risks.join("、"));
    let text=bits.join(" · ");
    if (texture.properties?.length) text+="\n用途 "+texture.properties.join("、");
    return text;
  }

  async function normalURL(url,mode,cap) {
    const probe=new Image();
    probe.src=url;
    await probe.decode();
    const scale=Math.min(1,cap/Math.max(probe.naturalWidth,probe.naturalHeight));
    const canvas=document.createElement("canvas");
    canvas.width=Math.max(1,Math.round(probe.naturalWidth*scale));
    canvas.height=Math.max(1,Math.round(probe.naturalHeight*scale));
    const ctx=canvas.getContext("2d",{willReadFrequently:true});
    ctx.drawImage(probe,0,0,canvas.width,canvas.height);
    const pixels=ctx.getImageData(0,0,canvas.width,canvas.height);
    const colors=pixels.data;
    const center=(Math.floor(canvas.height/2)*canvas.width+Math.floor(canvas.width/2))*4;
    const useAlpha=colors[center+3]<245 && !(colors[center+2]>colors[center]+24 && colors[center+2]>colors[center+1]+24);
    const light=Math.hypot(.35,-.45,.82);
    for (let i=0;i<colors.length;i+=4) {
      const nx=(useAlpha?colors[i+3]:colors[i])/127.5-1;
      const ny=colors[i+1]/127.5-1;
      const nz=Math.sqrt(Math.max(0,1-nx*nx-ny*ny));
      if (mode==="lit") {
        const value=Math.floor(255*(.16+.84*Math.max(0,(nx*.35-ny*.45+nz*.82)/light)));
        colors[i]=value;colors[i+1]=value;colors[i+2]=value;
      } else {
        colors[i]=Math.floor((nx*.5+.5)*255);
        colors[i+1]=Math.floor((ny*.5+.5)*255);
        colors[i+2]=Math.floor((nz*.5+.5)*255);
      }
      colors[i+3]=255;
    }
    ctx.putImageData(pixels,0,0);
    return new Promise((resolve,reject)=>canvas.toBlob(
      (blob)=>blob ? resolve(URL.createObjectURL(blob)) : reject(new Error("无法生成贴图预览。")),"image/png"));
  }

  function sizePreview() {
    if (!dialog.open||!natural.width||!natural.height) return;
    const fit=Math.min(viewport.clientWidth/natural.width,viewport.clientHeight/natural.height,1);
    image.style.width=(natural.width*fit*zoom/100)+"px";
    image.style.height=(natural.height*fit*zoom/100)+"px";
    get("editor-viewer-zoom").textContent="滚轮缩放，拖动贴图查看细节。当前 "+zoom+"%";
  }

  async function refresh() {
    const stamp=++revision;
    const {url}=detail;
    try {
      const display=modePicker.value==="raw"?url:await normalURL(url,modePicker.value,2048);
      if (!dialog.open || stamp!==revision) {
        if (display!==url) URL.revokeObjectURL(display);
        return;
      }
      if (transformed) URL.revokeObjectURL(transformed);
      transformed=display===url?undefined:display;
      const preview=new Image();
      preview.src=display;
      await preview.decode();
      if (!dialog.open||stamp!==revision) return;
      natural={width:preview.naturalWidth,height:preview.naturalHeight};
      image.src=display;
      sizePreview();
    } catch(error) {
      if (stamp===revision) get("editor-viewer-zoom").textContent=String(error?.message || error);
    }
  }

  function show(texture,url,mode="raw") {
    detail={texture,url};
    get("editor-viewer-info").textContent=meta(texture);
    get("editor-viewer-mode-row").hidden=!hasNormal(texture);
    modePicker.value=hasNormal(texture)?mode:"raw";
    zoom=100;
    natural={width:0,height:0};
    dialog.showModal();
    viewport.scrollTo(0,0);
    void refresh();
  }
  modePicker.addEventListener("change",()=>{if (detail) void refresh();});
  get("editor-viewer-close").addEventListener("click",()=>dialog.close());
  dialog.addEventListener("close",()=>{
    revision++;
    if (transformed) URL.revokeObjectURL(transformed);
    transformed=undefined;
    detail=undefined;
    image.removeAttribute("src");
  });
  viewport.addEventListener("wheel",(event)=>{
    event.preventDefault();
    const old=zoom;
    const box=viewport.getBoundingClientRect();
    const x=event.clientX-box.left;
    const y=event.clientY-box.top;
    const left=viewport.scrollLeft;
    const top=viewport.scrollTop;
    zoom=Math.max(20,Math.min(800,zoom+(event.deltaY<0?10:-10)));
    sizePreview();
    viewport.scrollLeft=(left+x)*zoom/old-x;
    viewport.scrollTop=(top+y)*zoom/old-y;
  },{passive:false});
  viewport.addEventListener("keydown",(event)=>{
    if (event.key==="+" || event.key==="-" || event.key==="=") {
      event.preventDefault();
      zoom=Math.max(20,Math.min(800,zoom+(event.key==="-"?-10:10)));
      sizePreview();
    }
  });
  viewport.addEventListener("pointerdown",(event)=>{
    if (event.button!==0) return;
    const x=event.clientX;
    const y=event.clientY;
    const left=viewport.scrollLeft;
    const top=viewport.scrollTop;
    viewport.setPointerCapture(event.pointerId);
    viewport.onpointermove=(move)=>{
      viewport.scrollLeft=left+x-move.clientX;
      viewport.scrollTop=top+y-move.clientY;
    };
  });
  viewport.addEventListener("lostpointercapture",()=>{viewport.onpointermove=null;});
  new ResizeObserver(sizePreview).observe(viewport);

  window.onionEditorTexture={show,hasNormal,meta,normalURL};
})();

