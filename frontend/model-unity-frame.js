import {postSettings} from "./model-postfx.js";

// KK's saved depth is also used by native shaders. Convert only the
// compatibility ramp under the Maker lookup, leaving native values intact.
// A paired exposure / LUT / shadow sweep found half strength closer to the
// reference for nine of ten garment regions. This is a preview calibration.
export function compatibilityShadow(fx,native) {
  const amount=fx.shadowDepth;
  if(native || !fx.kkLookup || fx.style!==4 || !fx.post?.enabled)return amount;
  return amount*(1-.5*Math.min(1,Math.max(0,fx.post.grade??0)));
}

// UnityComposite.cs, trailer bit 8. The optional gaze/time data always stays last.
export function unityEffects(fx,ratio) {
  const p=postSettings({...fx.post,backdrop:fx.lighting.backdrop});
  return [Number(p.enabled),Number(fx.maker),p.bloom,p.threshold,p.haloStrength,p.backdrop,
    p.grade,p.radius,p.exposure,p.temperature,p.contrast,p.saturation,p.vignette,ratio];
}

// Unity supplies sparse rows in bottom-up order. The final shader has already
// resolved coverage, applied grading and converted to straight-alpha sRGB.
export function unpackUnityFrame(packed,rgba,w,h){
  if(packed.length<h||rgba.length!==w*h)throw Error("Unity 画面尺寸不匹配");
  rgba.fill(0);
  let offset=h;
  for(let y=0;y<h;y++){
    const x=packed[y]&65535,n=packed[y]>>>16;
    if(x+n>w||offset+n>packed.length)throw Error("Unity 画面行数据无效");
    if(n)rgba.set(packed.subarray(offset,offset+n),(h-1-y)*w+x);
    offset+=n;
  }
  if(offset!==packed.length)throw Error("Unity 画面不完整");
}

// Count successful canvas presentations only. Camera requests, rejected
// sizes and browser animation callbacks must not inflate the reading.
export function frameMeter(label,now=()=>performance.now()){
  let first,last,count=0,idle;
  const write=text=>{if(label&&label.textContent!==text)label.textContent=text;};
  function reset(){
    first=last=undefined;
    count=0;
    write("0 FPS");
  }
  function present(){
    const t=now();
    if(last===undefined||t-last>1100){
      first=t;
      count=0;
    }else{
      count++;
      const span=t-first;
      if(span>=600){
        write(Math.round(count*1000/span)+" FPS");
        first=t;count=0;
      }
    }
    last=t;
    clearTimeout(idle);
    idle=setTimeout(reset,1100);
  }
  write("— FPS");
  return {present,dispose(){clearTimeout(idle);write("— FPS");}};
}

// Match UnityComposite's black vignette in normalized screen coordinates.
// The overlay is composited in display space after tone mapping.
export function vignetteMask(w,h){
  const mask=document.createElement("canvas");
  mask.width=w;mask.height=h;
  const c=mask.getContext("2d");
  c.setTransform(w/2,0,0,h/2,w/2,h/2);
  const inner=Math.sqrt(.26),outer=Math.sqrt(1.92);
  const gradient=c.createRadialGradient(0,0,inner,0,0,outer);
  for(let i=0;i<=64;i++){
    const r=inner+(outer-inner)*i/64;
    const v=Math.min(1,Math.max(0,(r*r-.26)/(1.92-.26)));
    gradient.addColorStop(i/64,"rgba(0,0,0,"+(v*v*(3-2*v))+")");
  }
  c.fillStyle=gradient;
  c.fillRect(-1,-1,2,2);
  return mask;
}

// Lower resolution only when slow delivery and large frames coincide.
// Estimate the original payload to avoid toggling back and forth when the
// smaller frame itself reduces the transfer size.
export function playbackResolution(){
  let scale=1,start,frames=0,bytes=0;
  function reset(){
    scale=1;start=undefined;frames=bytes=0;
  }
  function sample(t,size,fullPixels){
    if(start===undefined||t-start>2200){
      start=t;frames=bytes=0;return;
    }
    frames++;
    bytes+=size;
    if(t-start<900)return;
    const fps=frames*1000/(t-start),payload=bytes/frames/(scale*scale);
    if(scale===1&&fps<26&&payload>1900000&&fullPixels>1000000)
      scale=Math.max(.72,Math.sqrt(800000/fullPixels));
    else if(scale<1&&(payload<1550000||fps>55))scale=1;
    start=t;frames=bytes=0;
  }
  return {reset,sample,get scale(){return scale;}};
}

export function unityCanvas(canvas){
  let frame,rgba,mask,space="srgb";
  // A canvas context's primaries cannot be changed after creation. A P3
  // target can present both sRGB and P3 ImageData without clipping the latter.
  const colorSpace=matchMedia("(color-gamut: p3)").matches?"display-p3":"srgb";
  const ctx=canvas.getContext("2d",{alpha:true,colorSpace})||canvas.getContext("2d");
  if(!ctx)throw Error("无法创建 Unity 画面显示层");
  const wideTarget=ctx.getContextAttributes?.().colorSpace==="display-p3";
  const ratio=Math.min(devicePixelRatio,2);
  const quality=playbackResolution();
  let fullWidth=0,fullHeight=0,requestedWidth=0,requestedHeight=0,auto=false;
  function size(w,h){
    if(canvas.width!==w)canvas.width=w;
    if(canvas.height!==h)canvas.height=h;
  }
  return {
    ratio,
    configure({gamut,wide,style}){
      space=wideTarget&&(gamut==="display-p3"||(gamut==="auto"&&wide&&style===3))?"display-p3":"srgb";
      return space;
    },
    resize(width,height){
      const scale=Math.min(ratio,4096/Math.max(width,height),Math.sqrt(3145728/(width*height)));
      const w=Math.max(1,Math.floor(width*scale)),h=Math.max(1,Math.floor(height*scale));
      if(w===fullWidth&&h===fullHeight)return;
      quality.reset();
      fullWidth=requestedWidth=w;
      fullHeight=requestedHeight=h;
      // Changing either backing dimension clears the last presented frame.
      // Once there is an image, resize only in draw() with its replacement.
      if(!frame)size(w,h);
    },
    get reduced(){return quality.scale<1||canvas.width!==fullWidth||canvas.height!==fullHeight;},
    requestSize(adaptive){
      auto=!!adaptive;
      if(!auto)quality.reset();
      requestedWidth=Math.max(1,Math.round(fullWidth*quality.scale));
      requestedHeight=Math.max(1,Math.round(fullHeight*quality.scale));
      return [requestedWidth,requestedHeight];
    },
    draw(packed,w,h,vignette=0){
      if(requestedWidth!==w||requestedHeight!==h)return false;
      // Keep the last frame visible until its replacement is ready.
      size(w,h);
      if(!frame||frame.width!==w||frame.height!==h||frame.colorSpace!==space){
        frame=new ImageData(w,h,{colorSpace:space});
        rgba=new Uint32Array(frame.data.buffer);
      }
      unpackUnityFrame(packed,rgba,w,h);
      ctx.putImageData(frame,0,0);
      if(vignette>0){
        if(mask?.width!==w||mask.height!==h)mask=vignetteMask(w,h);
        ctx.globalAlpha=vignette;
        ctx.drawImage(mask,0,0);
        ctx.globalAlpha=1;
      }
      if(auto)quality.sample(performance.now(),packed.byteLength,fullWidth*fullHeight);
      return true;
    },
    dispose(){
      frame=rgba=mask=null;
      ctx.clearRect(0,0,canvas.width,canvas.height);
    }
  };
}
