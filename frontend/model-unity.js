// The character, camera and UI live for the lifetime of the card.
// Select the canvas backend before opening a card. Context types cannot be switched in place.
window.onionUnityController=({api,get,current,notice,firstFrame,loadError})=>{
  const engine=get("engine"),fps=get("fps"),retry=get("unity-mode"),plugins=window.onionUnityPlugins({api,get,restart});
  let available=false,wanted=true,failed=false,session="",layout=null,version=0,loading=false;
  let chain=Promise.resolve();
  const page=get("page");
  function preparing(){
    if(available&&wanted){loading=true;page.toggleAttribute("data-unity-pending",true);sync();}
  }
  function sync(){
    if(!wanted||!loading)page.removeAttribute("data-unity-pending");
    page.toggleAttribute("data-unity-error",failed);
    engine.hidden=!available||(!layout&&!failed);
    retry.hidden=!failed;
    fps.hidden=failed;
    plugins.sync(available,wanted);
    engine.setAttribute("aria-busy",String(loading));
    engine.dataset.state=failed?"error":loading?"starting":wanted&&layout?"ready":wanted?"idle":"webgl";
  }
  function enqueue(fn){chain=chain.catch(()=>{}).then(fn);return chain;}
  function release(clear=false){
    if(clear){
      plugins.clear();
      // Pixels belong to the card, not to the short-lived outfit viewer.
      // Also clear on stop while there is no current viewer between loads.
      if(available){
        const canvas=get("image");
        if(page.hasAttribute("data-unity-frame"))
          canvas.getContext("2d")?.clearRect(0,0,canvas.width,canvas.height);
        canvas.style.background="";
        page.removeAttribute("data-unity-frame");
      }
    }else plugins.report(null);
    ++version;
    const old=session;
    session="";layout=null;loading=false;failed=false;
    if(old)enqueue(()=>api.ModelUnityStop(old));
    sync();
  }
  async function loaded(){
    if(!available)return;
    const {viewer,id:cardID,game,settings}=current();
    if(!viewer)return;
    const token=++version;
    const valid=()=>token===version&&current().viewer===viewer;
    function fail(e){
      if(!valid())return;
      release();failed=true;sync();loadError?.();
      viewer.attachSurface(null);
      const retained=page.hasAttribute("data-unity-frame")?"画面停留在上一次预览。":"";
      notice("预览中断。"+retained+"请点击左上角的“重试”。"+String(e?.message||e).slice(0,120));
    }
    loading=wanted;sync();
    try{
      await plugins.prepare(game);
      if(!valid()||!wanted)return;
      if(!session)await enqueue(async()=>{
        if(!valid())return;
        const id=await api.ModelUnityOpen(cardID,plugins.choices(),{...settings,physicsSettings:plugins.parameters()});
        if(!valid()){await api.ModelUnityStop(id);return;}
        session=id;
      });
      if(!valid())return;
      const url="/model/unity?id="+encodeURIComponent(session);
      const start=performance.now();
      while(!layout){
        const reply=await fetch(url,{cache:"no-store"});
        if(!valid())return;
        if(reply.status===202){
          if(performance.now()-start>90000)throw Error("等待角色数据超时");
          await new Promise(r=>setTimeout(r,140));
          if(!valid())return;
          continue;
        }
        if(!reply.ok)throw Error(await reply.text()||"播放器已结束");
        const data=await reply.json();
        if(!valid())return;
        layout=data;
      }
      if(layout.renderStatus?.recovered){
        try{await viewer.stock(url);}
        catch(e){if(valid())notice("衣装编辑数据补载失败 · "+String(e.message||e));}
        if(!valid())return;
        viewer.onTopEdits?.(layout.renderStatus.topEdits||[]);
      }
      viewer.attachSurface({url,layout,fps,waiting:page.hasAttribute("data-unity-pending"),onError:fail,onReady(){
        if(!valid())return;
        page.setAttribute("data-unity-frame","");
        loading=false;plugins.report(layout.plugins||{},layout.physicsApplied,layout.pluginEntries,layout.pluginTrust?.files);sync();firstFrame?.();
      }});
    }catch(e){fail(e);}
  }
  retry.onclick=()=>{
    if(!available||(wanted&&!failed))return;
    if(failed){failed=false;notice();preparing();}
    wanted=true;sync();void loaded();
  };
  function restart(){
    release();
    if(!wanted)return;
    preparing();current().viewer?.attachSurface(null);void loaded();
  }
  const ready=Promise.resolve(api?.ModelUnityReady?.()).catch(()=>false).then(ok=>{
    available=wanted=!!ok;
    sync();
    return available;
  });
  return {ready,sync,loaded,preparing,release,get layout(){return layout;}};
};
