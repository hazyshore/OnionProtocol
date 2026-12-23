// Depth is private to the focus view. The virtual gallery never starts a
// worker, decodes an extra preview, or allocates a WebGL drawing buffer.
(() => {
  const vertex = `#version 300 es
    out vec2 uv;
    void main() {
      vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
      gl_Position = vec4(p*2.0-1.0, 0.0, 1.0);
      uv = vec2(p.x, 1.0-p.y);
    }`;
  const fragment = `#version 300 es
    precision highp float;
    in vec2 uv;
    uniform sampler2D cover;
    uniform sampler2D disparity;
    uniform vec2 travel;
    out vec4 color;

    void main() {
      // Keep the printed frame fixed. This also bounds sampling for artwork
      // with a transparent border and preserves the entire cover at rest.
      vec2 edge = min(uv, 1.0-uv);
      vec2 delta = travel * smoothstep(vec2(0.0), vec2(.085), edge);
      // Trace the nearest crossing of the depth field. A single offset
      // lookup would show a second copy of the silhouette at depth edges.
      vec2 sampleUV = uv - delta * .52;
      float stepZ = 1.0/12.0;
      float z = 1.0;
      float gap = z - texture(disparity, sampleUV).r;
      for (int i=0; i<12; i++) {
        if (gap<=0.0) break;
        vec2 prev=sampleUV;
        float lastGap=gap;
        sampleUV+=delta*stepZ;
        z-=stepZ;
        gap=z-texture(disparity,sampleUV).r;
        if (gap<=0.0) {
          sampleUV=mix(prev,sampleUV,lastGap/max(lastGap-gap,.00001));
          break;
        }
      }
      color=texture(cover,sampleUV);
    }`;

  // Some WebView2 installations can run the local depth worker without
  // exposing WebGL2. Reuse its small map and buffers only for the open card.
  function canvasRenderer(canvas) {
    const ctx=canvas.getContext("2d",{willReadFrequently:true});
    if(!ctx)throw new Error("Canvas unavailable");
    let source,output,offsets;
    return {
      clear(){
        canvas.hidden=true;
        canvas.width=canvas.height=1;
        source=output=offsets=null;
      },
      set(image,{width:w,height:h,map}){
        canvas.width=w;canvas.height=h;
        ctx.drawImage(image,0,0,w,h);
        source=ctx.getImageData(0,0,w,h).data;
        output=ctx.createImageData(w,h);
        offsets=new Float32Array(w*h);
        const range=Math.min(w,h)*.041;
        for(let y=0,i=0;y<h;y++)for(let x=0;x<w;x++,i++){
          const edge=Math.min(x,w-1-x,y,h-1-y);
          offsets[i]=(.48-map[i]/255)*Math.min(range,edge*.5);
        }
      },
      draw(x,y,gain){
        if(!offsets || Math.abs(x)+Math.abs(y)<.002){canvas.hidden=true;return}
        const {width:w,height:h,data}=output;
        const dx=x*gain,dy=y*gain*.82;
        for(let row=0,i=0;row<h;row++)for(let col=0;col<w;col++,i++){
          const u=col+offsets[i]*dx,v=row+offsets[i]*dy;
          const a=Math.min(w-2,Math.floor(u)),b=Math.min(h-2,Math.floor(v));
          const p=4*(a+b*w),q=p+4*w,fx=u-a,fy=v-b;
          for(let k=0;k<4;k++){
            const top=source[p+k]*(1-fx)+source[p+k+4]*fx;
            const bottom=source[q+k]*(1-fx)+source[q+k+4]*fx;
            data[4*i+k]=top*(1-fy)+bottom*fy;
          }
        }
        ctx.putImageData(output,0,0);
        canvas.hidden=false;
      }
    };
  }

  function createRenderer(canvas) {
    const gl=canvas.getContext("webgl2",{
      alpha:true, premultipliedAlpha:true, antialias:false, depth:false,
      stencil:false, preserveDrawingBuffer:false, powerPreference:"low-power"
    });
    if (!gl) return canvasRenderer(canvas);
    if (gl.isContextLost()) throw new Error("WebGL2 is unavailable");
    const program=gl.createProgram();
    for(const [type,src] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
      const shader=gl.createShader(type);
      gl.shaderSource(shader,src);
      gl.compileShader(shader);
      gl.attachShader(program,shader);
      gl.deleteShader(shader);
    }
    gl.linkProgram(program);
    if(!gl.getProgramParameter(program,gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);
    gl.uniform1i(gl.getUniformLocation(program,"cover"),0);
    gl.uniform1i(gl.getUniformLocation(program,"disparity"),1);
    const travel=gl.getUniformLocation(program,"travel");
    const textures=[];
    function bind(unit){
      const tex=gl.createTexture();
      textures.push(tex);
      gl.activeTexture(gl.TEXTURE0+unit);
      gl.bindTexture(gl.TEXTURE_2D,tex);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
    }
    function clear(){
      canvas.hidden=true;
      for(const tex of textures) gl.deleteTexture(tex);
      textures.length=0;
      canvas.width=canvas.height=1;
    }
    return {
      clear,
      set(image,field){
        const w=image.naturalWidth, h=image.naturalHeight;
        // Oversample the warp on typical 252x352 cards. The cover texture
        // itself stays native unless it exceeds the GPU budget.
        const scale=Math.min(1.5,896/Math.max(w,h));
        canvas.width=Math.max(1,Math.round(w*scale));
        canvas.height=Math.max(1,Math.round(h*scale));
        gl.viewport(0,0,canvas.width,canvas.height);
        let source=image;
        if(scale<1){
          source=document.createElement("canvas");
          source.width=canvas.width;source.height=canvas.height;
          source.getContext("2d").drawImage(image,0,0,source.width,source.height);
        }
        bind(0);
        gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true);
        gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,source);
        bind(1);
        gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,false);
        gl.pixelStorei(gl.UNPACK_ALIGNMENT,1);
        gl.texImage2D(gl.TEXTURE_2D,0,gl.R8,field.width,field.height,0,gl.RED,gl.UNSIGNED_BYTE,field.map);
        if(gl.getError()!==gl.NO_ERROR)throw new Error("Depth texture upload failed");
        gl.uniform2f(travel,0,0);
        gl.drawArrays(gl.TRIANGLES,0,3);
      },
      draw(x,y,strength){
        if(!textures.length || Math.abs(x)+Math.abs(y)<.002){
          if(!canvas.hidden)canvas.hidden=true;
          return;
        }
        const range=Math.min(canvas.width,canvas.height)*.041*strength;
        gl.uniform2f(travel,x*range/canvas.width,y*range*.82/canvas.height);
        gl.drawArrays(gl.TRIANGLES,0,3);
        if(canvas.hidden)canvas.hidden=false;
      }
    };
  }

  // Card IDs include root, path, size and modification time. Keep only the
  // normalized single-channel depth, never the user's original image.
  const cache=new Map();
  function remember(key,field){
    cache.delete(key);
    cache.set(key,field);
    if(cache.size>48)cache.delete(cache.keys().next().value);
  }

  window.createCardDepth = function({get,image}) {
    const canvas=get("cf-depth-canvas"), badge=get("cf-depth"), label=get("cf-depth-label");
    const canRun=!!(window.Worker && window.WebAssembly && window.OffscreenCanvas && window.createImageBitmap);
    let current=null, renderer, ready=false, serial=0;
    let x=0,y=0, worker, running=null, waiting=null, idleTimer, delay, watchdog;
    let easeFrame=0, gain=1;
    function status(state,title){
      badge.dataset.state=state;
      badge.title=title;
      label.textContent=({loading:"生成中",ready:"空间视差",flat:"平面图",error:"仅倾斜"})[state];
    }
    function draw(px,py){
      x=px;y=py;
      if(ready)renderer.draw(x,y,gain);
    }
    function terminate(){
      clearTimeout(watchdog);
      clearTimeout(idleTimer);
      if(worker)worker.onmessage=worker.onerror=null;
      worker?.terminate();
      worker=null;
      running=null;
    }
    function idle(){
      clearTimeout(idleTimer);
      if(worker && !running)idleTimer=setTimeout(terminate,20000);
    }
    function fail(error){
      ready=false;
      renderer?.clear();
      status("error","空间视差加载失败，已保留鼠标倾斜");
      console.warn("Card depth preview:",error);
    }
    function present(field){
      if(!field.map){status("flat","没有足够的景深差异，显示原图");return}
      try{
        renderer.set(image,field);
        ready=true;
        status("ready","移动鼠标查看空间视差");
        // If the pointer was already resting over the preview, blend in
        // the displacement instead of snapping to a different viewpoint.
        if(Math.abs(x)+Math.abs(y)>.01){
          const begin=performance.now();
          gain=0;
          const ease=now=>{
            const t=Math.min(1,Math.max(0,(now-begin)/200));
            gain=t*t*(3-2*t);
            draw(x,y);
            if(t<1)easeFrame=requestAnimationFrame(ease);
          };
          easeFrame=requestAnimationFrame(ease);
        }else draw(x,y);
      }catch(error){fail(error)}
    }
    function finish(data){
      const job=running;
      if(!job)return;
      clearTimeout(watchdog);
      running=null;
      if(data.error)terminate();
      else remember(job.key,data);
      if(job.serial===serial && current){
        if(data.error)fail(data.error);
        else present(data);
      }
      idle();
      pump();
    }
    async function pump(){
      if(!waiting || running)return;
      const job=running=waiting;
      waiting=null;
      clearTimeout(idleTimer);
      try{
        const w=image.naturalWidth,h=image.naturalHeight;
        const ratio=350/Math.max(w,h);
        const dimension=n=>Math.max(56,14*Math.round(n*ratio/14));
        const bitmap=await createImageBitmap(image,{
          resizeWidth:dimension(w),resizeHeight:dimension(h),resizeQuality:"high"
        });
        if(running!==job || job.serial!==serial){
          bitmap.close();
          if(running===job){running=null;idle();pump()}
          return;
        }
        if(!worker){
          worker=new Worker("card-depth-worker.js",{type:"module",name:"Card depth"});
          worker.onmessage=event=>finish(event.data);
          worker.onerror=event=>finish({error:event.message||"Worker unavailable"});
        }
        watchdog=setTimeout(()=>finish({error:"Depth processing timed out"}),20000);
        worker.postMessage({bitmap},[bitmap]);
      }catch(error){if(running===job)finish({error:String(error)})}
    }
    function reset(){
      serial++;
      cancelAnimationFrame(easeFrame);
      gain=1;
      clearTimeout(delay);
      waiting=null;
      ready=false;
      renderer?.clear();
    }
    function start(){
      reset();
      if(!current)return;
      if(!canRun){status("error","当前运行环境不支持空间视差，已保留鼠标倾斜");return}
      const job={key:current.id,serial};
      const cached=cache.get(job.key);
      status("loading","正在本机生成深度图，原图仍可查看");
      delay=setTimeout(async()=>{
        try {
          await image.decode();
          if(job.serial!==serial)return;
          if(Math.min(image.naturalWidth,image.naturalHeight)<48){
            status("flat","图片尺寸过小，显示原图");
            return;
          }
          renderer ||= createRenderer(canvas);
          if(cached){
            remember(job.key,cached);
            present(cached);
          } else if (running?.key===job.key) {
            running.serial=job.serial;
          } else {
            waiting=job;
            pump();
          }
        }catch(err){if(job.serial===serial)fail(err)}
      },cached?0:270);
    }
    canvas.addEventListener("webglcontextlost",e=>{
      e.preventDefault();
      renderer=null;
      reset();
      terminate();
      canvas.hidden=true;
      if(current)status("error","图形设备暂不可用，已保留鼠标倾斜");
    });
    canvas.addEventListener("webglcontextrestored",start);
    return {
      open(card){current=card;x=y=0;start()},
      close(){current=null;reset();if(running)terminate();else idle()},
      draw
    };
  };
})();
