(() => {
  const api=window.onionDesktopApp;
  const get=id=>document.getElementById("model-"+id);
  const page=get("page"), canvas=get("image"), stage=get("stage");
  const lighting=get("lighting"),drawers=[...get("utilities").querySelectorAll(".model-effects")];
  const openDrawer=()=>drawers.find(d=>d.open);
  function closeDrawers(){for(const d of drawers)d.open=false;}
  let toon,heels,skin,advanced,filters,soft,particles,photo;
  const scenery=window.onionModelBackground(get,applyEffects);
  const fpsLimit=get("fps-limit"),backgroundLimit=get("fps-background");
  const limitKey="onion.preview.fps.v1";
  function saveLimit(){
    try{localStorage.setItem(limitKey,JSON.stringify([fpsLimit.value,backgroundLimit.checked]));}catch{}
  }
  try{
    const [value,background]=JSON.parse(localStorage.getItem(limitKey)||"[]");
    if([...fpsLimit.options].some(o=>o.value===value))fpsLimit.value=value;
    backgroundLimit.checked=background===true;
  }catch{}
  fpsLimit.onchange=backgroundLimit.onchange=saveLimit;
  const wideDisplay=matchMedia("(color-gamut: p3)");
  const actions=get("list"), search=get("search"), controls=window.onionModelControls;
  const motionKind=get("motion-kind"),motionRefresh=get("motion-refresh"),motionNote=get("motion-note");
  let editorCatalog=[],libraryTicket=0,currentLabel="";
  const staticPose=()=>active===tPose.id||active.startsWith("poses-")||active.startsWith("pose-file-");
  const tPose={id:"T-pose",label:"T-pose · T 字站姿",sourceName:"T pose tpose T字 绑定姿势"};
  let trialPath="", fittingPath="", fittingModel="", materialEditor, sculpt;
  let viewer, card, path, catalog=[], clips=new Map(), active="", paused=false;
  let ticket=0, motionTicket=0, pendingMotion=null, drag;
  const normalCamera={yaw:0,pitch:0,lift:0,zoom:1,closeUp:false,direction:"front"};
  const detailCameras=new Map();
  let camera=normalCamera;
  const panel=get("panel"), rail=get("tabs"), focus=get("focus");
  const clamp=(x,a,b)=>Math.min(b,Math.max(a,x));
  const {views:directions,pole,create:createAxis}=window.onionViewAxis;
  const axis=createAxis(get("axis"),(dx,dy)=>{
    if(!viewer)return;
    orbit(camera.yaw+dx,camera.pitch+dy);
  });
  function view(duration=null) {
    get("zoom").value=camera.zoom;
    get("percent").textContent=Math.round(camera.zoom*100)+"%";
    get("minus").disabled=camera.zoom<=.5;
    get("plus").disabled=camera.zoom>=6;
    if (!viewer||page.hidden) return;
    const clean=page.hasAttribute("data-clean");
    const menu=openDrawer();
    const drawer=menu ? menu.querySelector(".model-effects-panel") : !panel.hidden&&!panel.inert ? panel : null;
    const right=clean||!drawer ? 0 : page.clientWidth-drawer.offsetLeft-(menu?get("utilities").offsetLeft:0);
    const left=clean||get("reference").hidden ? 0 : get("reference").offsetWidth+24;
    viewer.view(camera,{left,right,rail:clean?0:rail.offsetWidth+24,clean,duration,axis});
  }
  function markView(name) {
    camera.direction=name;
    for (const b of get("views").querySelectorAll("[data-view]")){
      const selected=String(b.dataset.view===name);
      if(b.getAttribute("aria-pressed")!==selected)b.setAttribute("aria-pressed",selected);
    }
  }
  function preset(name,duration=340) {
    // Reset the manual orbit and render the current authored shot without
    // rewinding the timeline, resampling physics or touching the audio clock.
    const following=mmd.setCamera(name==="reset");
    Object.assign(camera,{yaw:0,pitch:0,lift:0,zoom:1,closeUp:name==="face"});
    if (directions[name]) [camera.yaw,camera.pitch]=directions[name];
    if(name==="heels")Object.assign(camera,{yaw:directions.left[0],zoom:4,lift:-.44});
    if (name==="face") camera.zoom=4;
    if (name==="portrait") Object.assign(camera,{zoom:2.1,lift:.265});
    markView(name==="reset"?"front":name);
    view(following?0:duration);
  }
  // Each temporary view owns its orbit and zoom. Closing either one reveals
  // the most recently opened view still present, even for out-of-order closes.
  function detailView(name,on){
    if(on&&!detailCameras.has(name)){
      camera={};
      detailCameras.set(name,camera);
      preset(name);
      return;
    }
    if(!on&&detailCameras.delete(name)){
      camera=[...detailCameras.values()].at(-1)??normalCamera;
      markView(camera.direction);
    }
    view(300);
  }
  function showReference(maker) {
    const image=get("portrait");
    image.alt=get("source-label").textContent=maker?"游戏实拍 · 首套":"卡内肖像";
    image.dataset.source=maker?"maker":"portrait";
    image.src="/model/data?asset="+image.dataset.source+"&id="+encodeURIComponent(card.id);
    get("source-switch").hidden=!(card.hasPortrait&&card.maker?.length);
    get("source-switch").textContent=maker?"看卡面":"看游戏";
  }
  get("source-switch").onclick=()=>showReference(get("portrait").dataset.source!=="maker");
  function compare(on) {
    get("reference").hidden=!on;
    get("compare").setAttribute("aria-pressed",String(on));
    if(on)showReference(!!card.maker?.length);
    detailView("portrait",on);
  }
  get("compare").onclick=()=>compare(get("reference").hidden);
  get("portrait").onerror=()=>{compare(false);get("compare").hidden=true;};
  page.querySelectorAll("[data-view]").forEach(b=>b.onclick=e=>{
    const name=b.dataset.view;
    // The near endpoint covers its opposite in a head-on view. Pointer
    // clicks flip the pair, while keyboard activation uses the named view.
    preset(e.detail&&b.dataset.target?b.dataset.target:name);
  });
  // Keep the two corners independent. The canvas remains available for
  // orbiting even where a retracted toolbar would normally intercept input.
  function dock(id){
    const bar=get(id),handle=get(id+"-handle");
    let timer,hovering=false;
    function reveal(){
      clearTimeout(timer);
      bar.removeAttribute("data-tucked");
      if(!viewer||bar.hidden||page.hidden||page.matches("[data-clean],[data-unity-pending]"))return;
      timer=setTimeout(()=>{
        if(hovering||bar.matches(":active,:has(:active,:focus-visible)"))return;
        bar.setAttribute("data-tucked","");
      },2000);
    }
    bar.onpointerenter=e=>{hovering=e.pointerType==="mouse";reveal();};
    bar.onpointerleave=()=>{hovering=false;reveal();};
    for(const event of ["focusin","focusout","pointerup","pointercancel","input","keydown"])
      bar.addEventListener(event,reveal);
    handle.onclick=reveal;
    return {bar,reveal};
  }
  const cardDock=dock("cardbar"),zoomDock=dock("tools");
  function revealDocks(){
    cardDock.reveal();
    zoomDock.reveal();
  }
  new MutationObserver(revealDocks).observe(page,{attributes:true,attributeFilter:["data-unity-pending"]});
  stage.addEventListener("pointermove",e=>{
    if(!viewer||e.buttons||e.pointerType==="touch"||page.hasAttribute("data-clean"))return;
    if(!cardDock.bar.hasAttribute("data-tucked")&&!zoomDock.bar.hasAttribute("data-tucked"))return;
    const rect=stage.getBoundingClientRect();
    if(rect.bottom-e.clientY>80)return;
    const left=e.clientX-rect.left<rect.width/2;
    const {bar,reveal}=left?cardDock:zoomDock;
    if(bar.hasAttribute("data-tucked")&&(left?e.clientX-rect.left:rect.right-e.clientX)<bar.offsetWidth+28)reveal();
  });
  function zoom(value,duration=null) {
    mmd.manual();
    camera.zoom=clamp(value,.5,6);
    zoomDock.reveal();
    view(duration);
  }
  get("zoom").oninput=e=>zoom(Number(e.target.value));
  get("minus").onclick=()=>zoom(camera.zoom/1.2,190);
  get("plus").onclick=()=>zoom(camera.zoom*1.2,190);
  function cleanView(on) {
    page.toggleAttribute("data-clean",on);
    revealDocks();
    focus.setAttribute("aria-pressed",String(on));
    const label=on?"显示控件":"隐藏控件";
    focus.title=label;
    focus.setAttribute("aria-label",label);
    if (on) closeDrawers();
    view(300);
  }
  focus.onclick=()=>cleanView(!page.hasAttribute("data-clean"));
  window.addEventListener("keydown",e=>{
    if (!viewer||page.hidden||e.defaultPrevented||e.repeat||document.querySelector("dialog[open]")) return;
    const action=window.onionKeys.action(e,"model");
    if(!e.target.closest?.("input,textarea,select,button,[contenteditable]")){
      if(action==="pause"){e.preventDefault();get("pause").click();return;}
      if(action==="modelPrev"||action==="modelNext"){e.preventDefault();stepCard(action==="modelPrev"?-1:1);return;}
    }
    if (e.key==="Escape") {
      if (page.hasAttribute("data-clean")) cleanView(false);
      else if (openDrawer()) closeDrawers();
      else if (!panel.hidden&&!panel.inert) controls.closePanel(true);
      else if (!get("reference").hidden) compare(false);
      else return;
      e.preventDefault();
    } else if (action==="clean"&&
               !e.target.closest?.("input,textarea,select,[contenteditable]")) {
      e.preventDefault();
      cleanView(!page.hasAttribute("data-clean"));
    }
  });
  function orbit(nextYaw,nextPitch){
    mmd.manual();
    const {yaw,pitch}=camera;
    if(camera.direction)markView("");
    camera.yaw=nextYaw;
    camera.pitch=clamp(nextPitch,-pole,pole);
    viewer?.turn(camera.yaw-yaw,camera.pitch-pitch,(yaw+camera.yaw)/2);
    viewer?.dragView(camera);
  }
  canvas.oncontextmenu=e=>e.preventDefault();
  let pickTicket=0;
  function endDrag(){
    drag=null;
    canvas.removeAttribute("data-dragging");
  }
  canvas.onpointerdown=e=>{
    ++pickTicket;
    canvas.setPointerCapture(e.pointerId);
    drag={x:e.clientX,y:e.clientY,height:Math.max(1,canvas.clientHeight),move:e.button===2||e.shiftKey,pointer:e.pointerId,
      click:e.button===0&&!e.shiftKey&&e.isPrimary!==false,...camera};
  };
  canvas.onpointerup=async e=>{
    if(!drag?.click||drag.pointer!==e.pointerId||Math.hypot(e.clientX-drag.x,e.clientY-drag.y)>4)return;
    drag=null;
    const editor=materialEditor,owner=viewer,serial=++pickTicket;
    if(!editor||!owner||page.hasAttribute("data-clean")||page.hasAttribute("data-unity-pending")||
       (!panel.inert&&!panel.hidden&&page.dataset.panel!=="material"&&!e.ctrlKey))return;
    const rect=canvas.getBoundingClientRect();
    const uvPicker=editor.uvPicker;
    try{
      const hit=await owner.pick((e.clientX-rect.left)/rect.width,(e.clientY-rect.top)/rect.height);
      if(serial!==pickTicket||owner!==viewer||editor!==materialEditor||page.hidden)return;
      if(uvPicker!==editor.uvPicker)return;
      if(uvPicker)return uvPicker(hit);
      if(hit&&editor.pick(hit))controls.inspect();
      else if(!hit&&page.dataset.panel==="material")editor.hideOutline();
    }catch(error){if(owner===viewer)controls.notice(String(error));}
  };
  canvas.onpointercancel=canvas.onlostpointercapture=endDrag;
  canvas.onpointermove=e=>{
    if (!drag||drag.pointer!==e.pointerId) return;
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
    if(drag.click&&Math.hypot(dx,dy)<=4)return;
    if(!canvas.hasAttribute("data-dragging"))canvas.setAttribute("data-dragging","");
    drag.click=false;
    if (drag.move) {
      mmd.manual();
      camera.lift=clamp(drag.lift+dy/drag.height/camera.zoom,-.65,.7);
      viewer?.dragView(camera);
    }
    else orbit(drag.yaw-dx*.009,drag.pitch+dy*.007);
  };
  canvas.onwheel=e=>{
    e.preventDefault();
    zoom(camera.zoom*Math.exp(-e.deltaY*.001));
  };
  // A panel or DPI transition can change the drawable area independently
  // of the stage. Recompute the camera and output size in the same callback.
  const viewportResize=new ResizeObserver(()=>view());
  viewportResize.observe(stage);
  document.getElementById("me-browse").addEventListener("click",()=>requestAnimationFrame(()=>view(220)));
  viewportResize.observe(canvas,{box:"device-pixel-content-box"});
  let comparing="";
  function compareLight(next=""){
    comparing=next;
    for(const id of ["light","shadow"]){
      const b=get(id+"-compare");
      b.setAttribute("aria-pressed",String(next===id));
      b.textContent=next===id?"返回调整":"对比原效果";
    }
  }
  for(const id of ["light","shadow"])get(id+"-compare").onclick=()=>{
    compareLight(comparing===id?"":id);
    applyEffects();
  };
  for(const drawer of drawers)drawer.addEventListener("toggle",()=>{
    if (drawer.open) {
      for(const other of drawers)if(other!==drawer)other.open=false;
      controls.closePanel();
    }else if(drawer===lighting&&comparing){
      compareLight();applyEffects();
    }
    view(300);
  });
  for(const drawer of drawers){
    drawer.querySelector(".model-fx-close").onclick=()=>{
      drawer.open=false;
      drawer.querySelector("summary").focus();
    };
    const panels=drawer.querySelectorAll(".model-effects-nav [aria-controls]");
    for (const tab of panels) tab.onclick=()=>{
      for (const b of panels) {
        b.setAttribute("aria-pressed",String(b===tab));
        document.getElementById(b.getAttribute("aria-controls")).hidden=b!==tab;
      }
      for(const bar of drawer.querySelectorAll("footer[data-for]"))bar.hidden=bar.dataset.for!==tab.getAttribute("aria-controls");
      drawer.querySelector(".model-effects-body").scrollTop=0;
      if(tab.getAttribute("aria-controls")==="model-filters")filters?.scan();
      if(comparing){compareLight();applyEffects();}
    };
  }
  const times=lighting.querySelectorAll("[data-time]");
  for (const b of times) b.onclick=()=>{compareLight();get("time").value=b.dataset.time;applyEffects();};
  get("collision-settings").onclick=()=>{
    get("tab-addons").click();
    get("native-tab").click();
    get("plugin-purpose").value="all";
    get("inventory-search").value="Colliders";
    get("plugin-inventory").querySelector('[data-scope="all"]').click();
    get("plugin-now-colliders")?.scrollIntoView({block:"nearest"});
  };
  const readings=[...get("utilities").querySelectorAll('label input[type="range"]')].map(input=>{
    const readout=document.createElement("span");
    readout.setAttribute("aria-hidden","true");
    input.after(readout);
    const unit=input.dataset.unit||(input===get("angle")?"°":input===get("exposure")?" EV":input===get("scene-blur")?" px":"%");
    return ()=>{
      const text=input.value+unit;
      if (readout.textContent!==text) readout.textContent=text;
      input.setAttribute("aria-valuetext",text);
    };
  });
  const sculptView=()=>detailView("face",page.dataset.panel==="face"||
    (page.dataset.panel==="sculpt"&&sculpt?.closeUp()));
  controls.init({effects:applyEffects,layout:name=>{
    if(name!=="wear")heels?.leave();
    if(name==="closet")sculpt?.enterCloset();
    if(name==="sculpt")sculptView();
    else detailView("face",name==="face");
  },
    wear:i=>open(path,i,null,card.hasShoeChoice?card.shoes:-1,""),
    trial(coordinate){
      if(!viewer)return fitOutfit(coordinate);
      if(page.dataset.panel==="closet"&&sculpt?.assembling())return sculpt.addGarment(coordinate);
      return open(path,card.outfit,null,card.shoes,coordinate);
    }
  });
  get("assemble-trial").onclick=()=>{
    if(!card?.editableTrial||!sculpt?.canAssemble())return;
    get("tab-closet").click();
    sculpt.openAssembly();
  };
  const ratio=id=>Number(get(id).value)/100;
  function graphicDefaults(info,globals,keep) {
    const cfg=info.graphics||{};
    toon.load(info,globals,keep);
    for (const [id,v] of [["shadows",cfg.selfShadow??true],["bloom",cfg.bloom??true]]) {
      const field=get(id);
      field.defaultChecked=v;
      if (!keep) field.checked=v;
    }
    for (const [id,v] of [["grade",cfg.grade===false?0:100],
      ["bloom-gain",viewer.hasMakerLookup?Math.round((cfg.bloomGain??1.5)*100):22],
      ["bloom-threshold",viewer.hasMakerLookup?88:81],
      ["occlusion",cfg.occlusion===false?0:13],
      ["vignette",cfg.vignette===false?0:10],["aperture",cfg.depthOfField?12:0]]) {
      const field=get(id);
      field.defaultValue=String(v);
      if (!keep) field.value=String(v);
    }
  }
  function postOptions() {
    const enabled=get("post-enabled").checked, bloom=get("bloom").checked;
    for (const field of get("post").querySelectorAll("input")) {
      if (field!==get("post-enabled")) field.disabled=!enabled||(!bloom&&field.id.startsWith("model-bloom-"));
    }
    const filter=filters?.current(enabled);
    get("grade").disabled=!enabled||!!filter;
    return {enabled,bloom,filter,softGlow:soft?.frame(),grade:filter?ratio("filter-strength"):ratio("grade"),gain:ratio("bloom-gain"),haloStrength:ratio("bloom-halo"),
      threshold:ratio("bloom-threshold"),radius:ratio("bloom-radius"),
      exposure:Number(get("exposure").value),contrast:ratio("contrast"),saturation:ratio("saturation"),
      temperature:ratio("temperature"),occlusion:ratio("occlusion"),aperture:ratio("aperture"),vignette:ratio("vignette")};
  }
  const profileSelect=get("chest-profile"),presetFile=get("preset-file"),presetResult=get("preset-result");
  const importedProfiles=new Map();
  let importVersion=0;
  function showProfile(){
    const item=importedProfiles.get(profileSelect.value);
    if (item) window.onionI18n.bind(presetResult,"model.mapped",{done:item.supported,total:item.total},"已映射 {done} / {total} 项参数，仅本次运行有效。");
    else presetResult.textContent="";
  }
  profileSelect.onchange=showProfile;
  get("preset-import").onclick=()=>presetFile.click();
  presetFile.oninput=e=>e.stopPropagation();
  presetFile.onchange=async()=>{
    const files=Array.from(presetFile.files);
    presetFile.value="";
    if(!files.length)return;
    const version=++importVersion;
    if(files.length>32){presetResult.textContent="一次最多选择 32 份预设。";return;}
    const {parseSoftBodyPreset}=await import("./model-softbody.js");
    const valid=[];
    let reason="";
    for(const file of files){
      try{
        if(file.size>65536||!/\.sbpreset$/i.test(file.name))throw Error("请选择 64 KB 以内的 .sbpreset 文件");
        valid.push(parseSoftBodyPreset(await file.text()));
      }catch(e){reason=e.message||"预设格式错误";}
    }
    if(version!==importVersion)return;
    if(!valid.length){presetResult.textContent="未导入。"+reason;return;}
    const newNames=new Set(valid.map(v=>"user:"+v.name).filter(id=>!importedProfiles.has(id)));
    if(importedProfiles.size+newNames.size>64){presetResult.textContent="本次运行最多保留 64 份预设。";return;}
    for(const item of valid){
      const id="user:"+item.name;
      if(!importedProfiles.has(id))profileSelect.add(new Option(item.name,id));
      importedProfiles.set(id,item);
    }
    profileSelect.value="user:"+valid[0].name;
    showProfile();
    if(files.length>1)presetResult.textContent="导入 "+valid.length+" 份，跳过 "+(files.length-valid.length)+" 份。"+presetResult.textContent;
    applyEffects();
  };
  function applyEffects() {
    if (!viewer) return;
    const physics=get("physics").checked;
    if(viewer.hasMakerLookup){
      for(const [id,value] of [["bloom-gain",Math.round((card.graphics?.bloomGain??1.5)*100)],["bloom-threshold",88]]){
        const field=get(id),follow=field.value===field.defaultValue;
        field.defaultValue=String(value);
        if(follow)field.value=String(value);
      }
    }
    const original=comparing==="light",shadow=comparing==="shadow";
    const time=original?"0":get("time").value;
    // Keep dark text legible over both fixed backgrounds and the evening sky.
    const background=scenery.update(card);
    const lift=background==="scene" ? .20 : background?.css ? (1-background.backdrop)*.3 : Math.max(0,Number(time)-50)*.0056;
    page.style.setProperty("--glass-lift",String(lift));
    for (const update of readings) update();
    for (const b of times) b.setAttribute("aria-pressed",String(time===b.dataset.time));
    const phase=Number(time)/50,from=Math.floor(phase),mix=Math.round((phase-from)*100);
    const phaseName=times[from].textContent.trim();
    const timeLabel=mix?phaseName+" → "+times[from+1].textContent.trim()+" "+mix+"%":phaseName;
    if(get("time").getAttribute("aria-valuetext")!==timeLabel){
      get("light-time").textContent=timeLabel;
      get("time").setAttribute("aria-valuetext",timeLabel);
    }
    const physicsGroups={};
    for (const role of ["chest","hair","clothes","accessory"]) {
      const field=get("motion-"+role);
      field.disabled=!physics||!viewer.physicsRoles.has(role);
      physicsGroups[role]=field.checked;
    }
    profileSelect.disabled=get("motion-chest").disabled||!physicsGroups.chest;
    const torsoProfile=profileSelect.value==="legacy"?"legacy":importedProfiles.get(profileSelect.value)?.profile;
    const moving=physics&&[...viewer.physicsRoles].some(role=>physicsGroups[role]);
    controls.updateParts();
    heels?.visibility(viewer.parts.state("shoes")!=="false");
    get("skin-shadow").disabled=!get("shadows").checked;
    get("physics").disabled=!viewer.chains;
    get("blink").disabled=get("eyes").disabled=!viewer.hasEyelids;
    get("inertia").disabled=!moving;
    get("wind").disabled=!physics||![...viewer.physicsRoles].some(role=>role!=="chest" && physicsGroups[role]);
    if (viewer.chains) window.onionI18n.bind(get("chains"),"model.chains_count",{count:viewer.chains},"骨链：{count}");
    else get("chains").textContent="无动态骨链";
    get("collision-settings").disabled=get("native-tab").hidden||!get("plugin-now-colliders");
    get("face-eyes").value=get("eyes").value;
    const gamut=get("gamut");
    get("adaptive").disabled=!viewer.direct;
    const settings={physics,torsoProfile,fpsLimit:+fpsLimit.value,backgroundLimit:backgroundLimit.checked,
      adaptive:get("adaptive").checked,antiAliasing:Number(get("aa").value),gamut:gamut.value,wide:wideDisplay.matches,
      eyeShape:controls.face.eye,mouthShape:controls.face.mouth,
      background,skinShadow:shadow ? .08 : ratio("skin-shadow"),skinFinish:skin?.frame(),advancedLighting:advanced?.frame(),
      skinScale:skin?.scaleFrame(),particles:particles?.settings(),photo:photo?.frame(),
      shadowDepth:shadow?toon.original.shadow/100:ratio("shadow-depth"),shadowTone:shadow?0:ratio("shadow-tone"),softness:shadow ? .08 : ratio("softness"),post:postOptions(),
      timeOfDay:Number(time)/100,brightness:original?1:ratio("brightness"),blink:get("blink").checked,
      inertia:Number(get("inertia").value)/100,physicsGroups,
      mouthOpen:Number(get("mouth-open").value)/100,shadows:shadow?get("shadows").defaultChecked:get("shadows").checked,eyeOpen:Number(get("eyes").value)/100,
      angle:original?0:Number(get("angle").value),gloss:original?1:ratio("gloss"),
      toon:toon.frame(shadow),line:Math.round((shadow?toon.original.width/100:ratio("line"))*55)/20,wind:Number(get("wind").value)/100};
    viewer.coverOptions=settings;
    const activeGamut=viewer.configure(settings);
    if(background==="auto")get("bg-sample").style.background=canvas.style.background||"linear-gradient(135deg,#f8fdff,#d1e4f4)";
    const automatic=gamut.options[0];
    const name=activeGamut==="display-p3"?"P3":"sRGB";
    if (gamut.value==="auto") {
      const title="自动 · "+name;
      if (automatic.textContent!==title) automatic.textContent=title;
    } else {
      automatic.textContent="自动";
      if (gamut.value!==activeGamut) gamut.value=activeGamut;
    }
    view();
  }
  wideDisplay.addEventListener("change",applyEffects);
  function resetInputs(drawer){
    for(const field of drawer.querySelectorAll("input")) {
      if (field.type==="checkbox") field.checked=field.defaultChecked;
      else field.value=field.defaultValue;
    }
  }
  get("light-defaults").onclick=()=>{
    compareLight();
    resetInputs(get("light-controls"));
    applyEffects();
  };
  get("shadow-defaults").onclick=()=>{
    compareLight();
    resetInputs(get("shadow-controls"));
    advanced?.sync();
    toon?.reset();
    applyEffects();
  };
  get("physics-defaults").onclick=()=>{
    resetInputs(get("dynamics"));
    ++importVersion;
    profileSelect.value="natural";showProfile();
    applyEffects();
  };
  get("defaults").onclick=()=>{
    resetInputs(get("picture"));
    get("gamut").value="auto";
    get("aa").value="0";
    fpsLimit.value="0";saveLimit();
    applyEffects();
  };
  get("post-reset").onclick=()=>{
    resetInputs(get("post"));
    filters?.reset();
    applyEffects();
  };
  page.addEventListener("pointerdown",e=>{
    if(e.target!==canvas&&!e.target.closest(".model-effects,#model-engine"))closeDrawers();
  });
  for(const drawer of drawers){
    drawer.addEventListener("input",event=>{
      if(drawer.id==="model-background-panel"||event.target===get("toon-name")||event.target.type==="file")return;
      if(comparing)compareLight();
      applyEffects();
    });
    drawer.addEventListener("keydown",e=>{
      if (e.key==="Escape") { e.preventDefault();drawer.open=false;drawer.querySelector("summary").focus(); }
    });
  }
  function syncVisibility(){
    const show=!page.hidden&&!document.hidden;
    viewer?.visible(show);
    if(show)view();
  }
  document.addEventListener("visibilitychange",syncVisibility);
  window.addEventListener("onion:page",()=>{
    clearDropHighlight();
    revealDocks();
    syncVisibility();
    if (!page.hidden) {
      if(!page.hasAttribute("data-unity-pending"))controls.preload(card);
    }
  });

  function status(text) {
    const statusNode = get("status");
    window.onionI18n.present(statusNode, () => statusNode.title = window.onionI18n.status(text));
  }
  const missing=get("missing"),missingDialog=get("missing-dialog");
  function showMissingMods(info){
    const mods=Object.entries(info?.unresolvedMods||{});
    missing.hidden=!mods.length;
    if (mods.length) window.onionI18n.bind(missing.querySelector("span"),"model.missing_count",{count:mods.length},"未找到 {count} 个 Mod");
    else missing.querySelector("span").textContent="";
    get("missing-rows").replaceChildren();
    missing.removeAttribute("title");
    if(!mods.length)return;
    const summary=mods.map(([guid,parts])=>parts.join("、")+" · "+guid);
    missing.title=summary.slice(0,4).join("\n");
    for(const [guid,parts] of mods){
      const row=document.createElement("li"),part=document.createElement("strong"),id=document.createElement("code");
      window.onionI18n.present(part, () => parts.map(window.onionI18n.text).join(" / "));
      id.textContent=guid;
      row.append(part,id);
      get("missing-rows").append(row);
    }
  }
  missing.onclick=()=>missingDialog.showModal();
  const localME=get("local-me"),localDialog=get("local-me-dialog");
  function showLocalTextures(info){
    localDialog.close();
    const data=info?.localTextures;
    localME.hidden=!data?.total;
    const rows=get("local-me-rows"),message=get("local-me-status");
    rows.replaceChildren();
    message.textContent=get("local-me-dir").textContent="";
    if(localME.hidden)return;
    const missing=data.missing||[],count=missing.length;
    const bind=window.onionI18n.bind;
    const save=get("local-me-save"),copy=get("local-me-copy"),reload=get("local-me-reload");
    const trial=!!info.trialName||!!info.editableTrial;
    localME.toggleAttribute("data-complete",!count);
    bind(localME.querySelector("span"),count?"model.local_me.missing":"model.local_me.found",{count:count||data.total});
    bind(get("local-me-summary"),"model.local_me.summary",{found:data.total-count,total:data.total});
    get("local-me-dir").textContent=data.directory;
    bind(get("local-me-help"),count?"model.local_me.help":trial?"model.local_me.trial":"model.local_me.portable");
    const list=document.createDocumentFragment();
    for(const {file,material} of missing){
      const item=document.createElement("li"),name=document.createElement("code");
      if(material){
        const label=document.createElement("strong");
        label.textContent=material;
        item.append(label);
      }
      name.textContent=file;
      item.append(name);list.append(item);
    }
    rows.append(list);
    copy.hidden=!count;
    save.hidden=trial;
    save.disabled=!!count;
    reload.disabled=false;
    copy.onclick=async()=>{
      try{
        const ok=await window.runtime.ClipboardSetText([...new Set(missing.map(m=>m.file))].join("\n"));
        if(card===info)bind(message,ok?"model.local_me.copied":"model.fx.copy_error");
      }catch{if(card===info)bind(message,"model.fx.copy_error");}
    };
    reload.onclick=()=>{
      localDialog.close();
      void open(path,info.outfit,null,info.shoes,trialPath);
    };
    save.onclick=async()=>{
      if(card!==info||count||trial||save.disabled)return;
      save.disabled=reload.disabled=true;
      message.textContent="";
      try{
        const target=await api.EditorChooseOutput(path,"me-embedded");
        if(!target||card!==info)return;
        bind(message,"model.local_me.saving");
        const result=await api.ModelEmbedLocalTextures(info.id,target);
        if(card===info)bind(message,"model.local_me.saved",{path:result.output});
      }catch(e){
        if(card===info)window.onionI18n.present(message,()=>window.onionI18n.status(String(e)));
      }finally{if(card===info)save.disabled=reload.disabled=false;}
    };
  }
  localME.onclick=()=>localDialog.showModal();
  get("missing-send").onclick=get("missing-repair").onclick=()=>{
    if(!path||!window.onionCompletionNative)return;
    const files=trialPath?[path,trialPath]:[path];
    missingDialog.close();
    document.getElementById("completion-page").dispatchEvent(new CustomEvent("onion:completion-drop",{detail:files}));
    document.querySelector('[data-module="completion"]').click();
  };
  const rootRepair=window.onionPreviewRecovery(api,get,page);
  function display(busy=false,error="") {
    rootRepair.clear();
    unityController?.sync();
    for (const id of ["image","views","tools","utilities","focus","tabs"]) get(id).hidden=!viewer;
    for(const drawer of drawers)drawer.hidden=!viewer;
    get("cardbar").hidden=!viewer&&!busy;
    revealDocks();
    if (!viewer) closeDrawers();
    get("empty").hidden=!!viewer;
    get("progress").hidden=!busy;
    get("settings").hidden=get("pick").hidden=busy;
    get("fit-pick").hidden=busy||!!fittingPath;
    get("fit-cancel").hidden=busy||!!viewer||!fittingPath;
    get("missing-repair").hidden=!window.onionCompletionNative||!/(没有载入头模 (?!原版)|缺失或未索引|缺失的 Mod)/.test(error);
    get("change").disabled=busy||!!mmd.source;
    get("batch").hidden=batch.length<2||!viewer;
    get("card-index").textContent=(batch.indexOf(path)+1)+" / "+batch.length;
    get("stop").disabled=!busy&&!viewer;
    get("footwear").hidden=!viewer||!card.hasShoeChoice;
    get("shoes").hidden=!viewer||!card.hasShoeChoice;
    get("obj").hidden=!viewer||!card.objImport?.outfits?.length;
    get("selector").hidden=!viewer||!card.selector;
    get("materials").hidden=!viewer||(!card.hasMaterialEdits&&!card.overlays);
    get("search").disabled=!viewer||!catalog.length;
    get("speed").disabled=get("pause").disabled=!viewer||staticPose();
    if(busy||error){
      get("heading").textContent=busy?"正在组装角色模型":"无法预览这张卡";
      get("hint").textContent=busy?"正在读取游戏网格、材质和动作，请稍候。":error;
    }else{
      window.onionI18n.bind(get("heading"),"model.heading");
      window.onionI18n.bind(get("hint"),"model.hint");
    }
    if (!viewer) {
      get("notes").hidden=true;
      status(busy?"正在读取本地资源":error?"加载失败":"支持 KK / KKS");
      window.onionI18n.bind(get("current"), "model.empty_motion", {}, "载入后显示动作");
      actions.replaceChildren();
    }
  }
  function release(keep=false,switching=false) {
    photo?.detach(keep);
    particles?.detach(keep);
    soft?.detach(keep);
    filters?.detach(keep);
    skin?.detach(keep);
    get("aa").disabled=true;
    advanced?.detach(keep);
    heels?.clear();
    if(!keep)scenery.clear();
    if(!keep){mmd.clear();beforeDance=null;lockDance(false);}
    else mmd.speed(0);
    unityController?.release(!keep,switching);
    endDrag();
    materialEditor?.dispose();
    materialEditor=null;
    if (!keep) {
      sculpt?.clear();
      detailCameras.clear();camera=normalCamera;
      controls.clear();trialPath="";imports.clear();poseImports.clear();
    }
    get("audit-dialog").close();
    missingDialog.close();
    showMissingMods(null);
    showLocalTextures(null);
    compare(false);
    get("portrait").removeAttribute("src");
    cancelMotionRead();
    viewer?.dispose();
    viewer=null;
    if (!keep) cleanView(false);
    get("avatar").removeAttribute("src");
    get("avatar").hidden=true;
    clips.clear();
    catalog=[];editorCatalog=[];libraryTicket++;
    if(!keep){motionKind.value="editor";currentLabel="";}
    motionRefresh.hidden=motionNote.hidden=true;
    card=null;
    delete get("name").dataset.onionLiteral;
    get("name").textContent="未载入角色卡";
  }
  get("stop").onclick=async()=>{
    const owner=ticket;
    if(sculpt?.busy()||materialEditor?.busy)return;
    if(!await window.onionDrafts.confirmPreview()||ticket!==owner)return;
    ticket++;
    batch=[];fittingPath=fittingModel="";
    scenery.stop();
    release();
    display();
    await api?.ModelStop();
  };
  let beforeDance=null;
  const danceLocks=new Map();
  function lockDance(on){
    clearDropHighlight();
    page.toggleAttribute("data-mmd-playing",on);
    if(!on){
      for(const [button,state] of danceLocks){
        button.disabled=state.disabled;
        if(state.title===null)button.removeAttribute("title");else button.title=state.title;
        button.removeAttribute("data-mmd-locked");
      }
      danceLocks.clear();
      return;
    }
    for(const id of ["change","prev-card","next-card","compare","tab-wear","tab-closet","tab-face","tab-sculpt","tab-actions","tab-addons"]){
      const button=get(id);
      if(danceLocks.has(button))continue;
      danceLocks.set(button,{disabled:button.disabled,title:button.getAttribute("title")});
      button.disabled=true;
      button.setAttribute("data-mmd-locked","");
      button.title="请先在 MMD 面板结束舞蹈";
    }
  }
  const mmd=window.onionMmdPlayer({
    get,
    begin(source){
      if(!viewer)throw Error("请先载入角色");
      cancelMotionRead();
      if(!get("reference").hidden)compare(false);
      if(active!=="mmd")beforeDance={active,paused,currentLabel,clip:clips.get(active),rate:get("speed").value};
      const result=viewer.play(source);
      lockDance(true);
      active="mmd";paused=false;
      currentLabel="MMD · "+source.label;
      get("current").textContent=currentLabel;
      speed();view(0);
      return result;
    },
    seek(){viewer?.seekDance();},
    ended(){paused=true;speed();},
    restore(){
      lockDance(false);
      if(!beforeDance||!viewer)return;
      const state=beforeDance;beforeDance=null;
      viewer.play(state.clip||null);
      active=state.active;paused=state.paused;currentLabel=state.currentLabel;
      get("speed").value=state.rate;
      if(state.clip)clips.set(active,state.clip);
      get("current").textContent=currentLabel;speed();view(0);
    }
  });
  function speed() {
    get("speed").disabled=get("pause").disabled=staticPose();
    get("pause").textContent=paused?"继续":"暂停";
    const rate=staticPose()||paused?0:Number(get("speed").value);
    viewer?.speed(rate);
    mmd.speed(rate);
  }
  get("pause").onclick=()=>{paused=!paused;speed();};
  get("speed").onchange=speed;
  const imports=new Map(), favorites=new Set();
  try {for (const id of JSON.parse(localStorage.getItem("onion-model-favorites")||"[]")) favorites.add(id);} catch {}
  function group(id) {
    return ({Stand:"站姿", Mstand:"男性站姿", GSit:"坐姿", GSleep:"躺姿", Other:"特殊姿势"})[id.split("_")[0]]||"其他";
  }
  function setMotionNote(message="",error=false){
    motionNote.textContent=message;motionNote.hidden=!message;
    motionNote.toggleAttribute("data-error",error);
  }
  function setPendingMotion(id){
    if(pendingMotion===id)return;
    pendingMotion=id;
    // A favorite may also have a button in its original group.
    for(const button of actions.querySelectorAll("[aria-busy]"))button.removeAttribute("aria-busy");
    if(id!==null)for(const button of actions.querySelectorAll('button[data-motion-id="'+CSS.escape(id)+'"]')){
      button.setAttribute("aria-busy","true");
    }
  }
  function cancelMotionRead(){
    motionTicket++;
    setPendingMotion(null);
    get("current").textContent=currentLabel;
  }
  async function chooseLibrary(refresh=false,keepSearch=false){
    if(!card||!viewer)return;
    const kind=motionKind.value,seq=++libraryTicket,id=card.id;
    cancelMotionRead();
    if(!keepSearch)search.value="";
    motionRefresh.hidden=kind==="editor";
    get("pose-file").hidden=kind!=="poses";
    motionRefresh.disabled=search.disabled=true;
    catalog=[];
    actions.replaceChildren();
    get("motion-count").textContent="";
    if(kind==="editor"){
      if(api?.ModelCancelMotionLibrary)void api.ModelCancelMotionLibrary(id).catch(()=>{});
      catalog=editorCatalog;setMotionNote();search.disabled=false;list();return;
    }
    setMotionNote(kind==="loader"?"正在扫描本机动作包，首次读取可能需要一至两分钟…":"正在读取本机动作索引…");
    try{
      const result=JSON.parse(await api.ModelMotionLibrary(id,kind,refresh));
      if(seq!==libraryTicket||id!==card?.id)return;
      catalog=result.items||[];
      if(refresh)for(const key of clips.keys())if(key.startsWith(kind+"-"))clips.delete(key);
      setMotionNote(result.note);
      search.disabled=!catalog.length&&!(kind==="poses"&&poseImports.size);
      list();
    }catch(e){
      if(seq===libraryTicket)setMotionNote("读取失败 · "+String(e),true);
    }finally{if(seq===libraryTicket)motionRefresh.disabled=false;}
  }
  const poseImports=new Map();
  get("pose-file").onclick=async()=>{
    if(!viewer||!card)return;
    const seq=libraryTicket;
    try{
      const raw=await api.ModelImportStudioPose(card.id);
      if(!raw||seq!==libraryTicket)return;
      const data=JSON.parse(raw);
      const source=(await import("./model-motion.js")).libraryMotion(data);
      if(seq!==libraryTicket)return;
      if(!viewer.supportsMotion(source))throw Error("没有与当前角色匹配的骨骼");
      if(poseImports.size>=12)throw Error("本次预览最多导入 12 个外部姿势");
      const item={id:"pose-file-"+data.label,label:data.label,source};
      poseImports.set(item.id,item);search.disabled=false;search.value="";list();await play(item);list();
    }catch(e){if(seq===libraryTicket)setMotionNote(String(e),true);}
  };
  motionKind.onchange=()=>chooseLibrary();
  motionRefresh.onclick=()=>chooseLibrary(true,true);
  function list() {
    const q=search.value.trim().toLowerCase(),editor=motionKind.value==="editor";
    actions.replaceChildren();
    const groups=new Map([["常用",editor?[tPose]:[]]]);
    for(const item of catalog){
      const type=item.group||group(item.id);
      if(!groups.has(type))groups.set(type,[]);
      groups.get(type).push(item);
      if(favorites.has(item.id)||item.id.startsWith("Stand_D_"))groups.get("常用").push(item);
    }
    if(editor)groups.set("已导入",[...imports.values()]);
    if(motionKind.value==="poses")groups.set("外部姿势",[...poseImports.values()]);
    const total=catalog.length+(editor?imports.size+1:motionKind.value==="poses"?poseImports.size:0);
    get("motion-count").textContent=total+" 个";
    for(const [type,items] of groups){
      const matches=q?items.filter(c=>[type,c.label,c.id,c.sourceName].join(" ").toLowerCase().includes(q)):items;
      if(!matches.length)continue;
      const section=document.createElement("details"),title=document.createElement("summary");
      window.onionI18n.present(title,()=>window.onionI18n.text(type)+" · "+matches.length);
      section.append(title);
      let end=0;
      const more=document.createElement("button");
      more.type="button";more.className="motion-more";
      function pageOfRows(){
        more.remove();
        const stop=Math.min(end+60,matches.length),fragment=document.createDocumentFragment();
        for(;end<stop;end++){
          const item=matches[end];
          const row=document.createElement("div"),b=document.createElement("button");
          b.type="button";b.textContent=item.label||item.id;b.dataset.motionId=item.id;
          if(item.id===pendingMotion)b.setAttribute("aria-busy","true");
          b.title=editor?item.id:[item.sourceName,item.duration?item.duration.toFixed(2)+" 秒":""].filter(Boolean).join(" · ");
          b.setAttribute("aria-pressed",String(item.id===active));b.onclick=()=>play(item);
          row.append(b);
          if(item!==tPose){
            const pin=document.createElement("button");
            pin.type="button";pin.textContent=item.source?"×":favorites.has(item.id)?"★":"☆";
            pin.title=item.source?"移除导入动作":favorites.has(item.id)?"移出常用":"加入常用";
            pin.setAttribute("aria-label",pin.title+" "+b.textContent);
            pin.onclick=()=>{
              if(item.source){
                (item.source.static?poseImports:imports).delete(item.id);
                if(active===item.id)void play(editorCatalog[0]||tPose);
              }else{
                if(favorites.has(item.id))favorites.delete(item.id);else favorites.add(item.id);
                try{localStorage.setItem("onion-model-favorites",JSON.stringify([...favorites]));}catch{}
              }
              list();
            };
            row.append(pin);
          }
          fragment.append(row);
        }
        section.append(fragment);
        if(end<matches.length){
          window.onionI18n.bind(more,"model.more_motions",{count:matches.length-end},"继续显示 · 还有 {count} 个");
          more.onclick=pageOfRows;section.append(more);
        }
      }
      section.ontoggle=()=>{if(section.open&&!end)pageOfRows();};
      section.open=!!q||matches.some(item=>item.id===active&&(type==="常用"||!groups.get("常用").includes(item)));
      if(section.open)pageOfRows();
      actions.append(section);
    }
    if(!actions.children.length)actions.textContent=q?"没有匹配的动作":motionKind.value==="poses"?"未找到姿势文件，添加 PNG 或 DAT 后点击刷新。":"未找到可播放的动作";
  }
  search.oninput=list;
  get("import-motion").onclick=()=>get("motion-file").click();
  get("motion-file").onchange=async e=>{
    const file=e.target.files[0];e.target.value="";
    if (!file||!viewer) return;
    const request=ticket;
    try{
      if (file.size>8*1024*1024||imports.size>=12) throw Error("单个动作不能超过 8 MB，每次预览最多导入 12 个动作");
      const {motionSource}=await import("./model-motion.js");
      const source=motionSource(JSON.parse(await file.text()));
      if (ticket!==request) return;
      if (!viewer.supportsMotion(source)) throw Error("该动作与当前骨骼不匹配");
      const item={id:"local-"+file.name,label:file.name.replace(/\.json$/i,""),source};
      imports.set(item.id,item);
      search.value="";controls.notice();await play(item);list();
    }catch(error){if (request===ticket) controls.notice(String(error));}
  };
  async function play(item) {
    if(mmd.source||pendingMotion===item.id)return;
    const serial=++motionTicket;
    try {
      let source=item.source||clips.get(item.id);
      if (item!==tPose && !source) {
        setPendingMotion(item.id);
        window.onionI18n.bind(get("current"),"model.load_motion",{name:item.label||item.id},"正在读取 {name}");
        const raw=await api.ModelMotion(card.id,item.id);
        if(serial!==motionTicket)return;
        const data=JSON.parse(raw);
        source=/^(studio|loader|poses)-/.test(item.id)?(await import("./model-motion.js")).libraryMotion(data):data.source;
        if(serial!==motionTicket)return;
        if(!viewer.supportsMotion(source))throw Error("与当前角色骨架不匹配");
        if (clips.size>=8) clips.delete(clips.keys().next().value);
      }
      if (source) clips.set(item.id,source);
      viewer.play(item===tPose?null:source);
      view();
      active=item.id;
      paused=false;
      speed();
      currentLabel=item===tPose?tPose.label:item.label+(source.static?(source.partial?" · 姿势（部分还原）":" · 静态姿势"):" · "+(source.duration/Math.abs(source.speed||1)).toFixed(2)+" 秒");
      get("current").textContent=currentLabel;
      for (const button of actions.querySelectorAll("button[aria-pressed]")) button.setAttribute("aria-pressed",String(button.dataset.motionId===active));
    } catch(e) {
      if(serial===motionTicket)window.onionI18n.present(get("current"),()=>window.onionI18n.t("model.motion_failed",{error:window.onionI18n.text(e?.message||String(e))},"动作读取失败 · {error}"));
    } finally {
      if(serial===motionTicket)setPendingMotion(null);
    }
  }

  function audit() {
    const {rows,matched,inactive,skipped,total}=viewer.materialReport;
    const parts=["上衣","下装","内搭","内裤","手套","裤袜","袜子","室内鞋","室外鞋"];
    const part=row=>row.object===1 ? parts[row.slot]||"服装 "+row.slot :
      row.object===2 ? "饰品 "+(row.slot+1) : row.object===3 ? "发型 "+(row.slot+1) : "角色";
    get("audit-summary").textContent=`共 ${total} 条 · 当前匹配 ${matched} · 其他状态或隐藏 ${inactive} · 未定位 ${skipped}`;
    const body=get("audit-rows");
    body.replaceChildren();
    for (const row of [...rows].sort((a,b)=>Number(a.inactive)-Number(b.inactive)||b.count-a.count)) {
      const tr=document.createElement("tr");
      for (const text of [part(row),row.name,row.count,row.reason]) {
        const cell=document.createElement("td");
        cell.textContent=text;
        tr.append(cell);
      }
      if (row.hint||row.target) {
        const hint=document.createElement("small");
        hint.textContent=[row.target&&[row.target.guid,"ID "+row.target.id].filter(Boolean).join(" · "),row.hint&&"槽位中有 "+row.hint].filter(Boolean).join("　");
        tr.lastChild.append(hint);
      }
      body.append(tr);
    }
    get("audit-dialog").showModal();
    body.closest(".model-audit-scroll").scrollTop=0;
  }
  get("audit").onclick=audit;
  function showSelector(info,packet) {
    const data=info.selector, details=get("selector"), list=get("selector-info");
    list.replaceChildren();
    details.open=false;
    if (!data) return;
    const assets=new Set(packet.meshes.filter(m=>m.previewPart?.role==="body"&&m.enabled)
      .map(m=>m.previewPart.asset||m.name));
    const rows=[
      ["插件",data.plugin],
      [data.source+(data.version?" · v"+data.version:""),data.selection],
      ["资源包",data.package],
      ["匹配",data.match],
      ["当前预览",Array.from(assets).join("、")||"基础模型"]
    ];
    for (const [label,value] of rows) {
      if (!value) continue;
      const title=document.createElement("dt"), text=document.createElement("dd");
      title.textContent=label;text.textContent=value;
      list.append(title,text);
    }
  }
  function showObjImport(info,on,useEdits) {
    const obj=info.objImport;
    if (!obj?.outfits?.length) return;
    const stats=viewer.objStats;
    const available=!!obj.meshes?.length;
    const field=get("use-obj");
    field.disabled=!available;
    field.checked=on&&available;
    const other=obj.outfits.find(n=>n!==info.outfit);
    get("obj-outfit").hidden=available||other==null;
    if (!available&&other!=null) {
      window.onionI18n.bind(get("obj-outfit"),"model.outfit_objects",{number:other+1},"查看方案 {number} 的自定义模型");
      get("obj-outfit").onclick=()=>open(path,other,null,-1,"");
    }
    const label=get("obj-status");
    label.title="插件管理器 · "+info.game.toUpperCase()+" · "+obj.plugin+"。独立解析无需启用插件。";
    label.textContent=!available ? "当前方案没有可用的导入网格" : !on ? "显示原饰品模型" :
      [stats.meshes+" / "+obj.meshes.length+" 个网格",stats.triangles.toLocaleString()+" 个三角形",
        useEdits && viewer.materialReport.imported ? "匹配 "+viewer.materialReport.imported+" 条导入材质记录" : ""].filter(Boolean).join(" · ");
  }
  let pluginState;
  // The host knows the card edition after parsing. -1 still requests the saved outfit.
  const defaultOutfit=-2;
  // Only sessions started from a standalone coordinate keep it when
  // switching characters. A normal character preview keeps its own outfits.
  function openCharacter(file){
    return open(file,defaultOutfit,null,-1,fittingPath);
  }
  async function fitOutfit(coordinate){
    if(!coordinate||viewer)return;
    const serial=++ticket;
    fittingPath=fittingModel="";
    controls.notice();
    display(true);
    const name=coordinate.split(/[\\/]/).pop();
    get("name").dataset.onionLiteral="";
    get("name").textContent=name;
    try{
      const source=await api.ModelFittingCharacter(coordinate);
      if(serial!==ticket)return;
      fittingPath=coordinate;
      fittingModel=source;
      if(source)return openCharacter(source);
      display();
      window.onionI18n.bind(get("hint"),"model.fit_missing",{name});
    }catch(error){
      if(serial!==ticket)return;
      display(false,String(error?.message||error));
      if(error?.code==="preview_game_root")rootRepair.show(error,()=>{
        if(serial===ticket)return fitOutfit(coordinate);
      });
    }
  }
  get("fit-pick").onclick=async()=>{
    const owner=ticket;
    try{
      const file=await api.ModelChooseCoordinate();
      if(owner===ticket&&file)await fitOutfit(file);
    }catch(error){if(owner===ticket)controls.notice(String(error));}
  };
  get("fit-cancel").onclick=()=>{
    ++ticket;
    fittingPath=fittingModel="";
    controls.notice();display();
  };
  async function open(file,outfit=defaultOutfit,existing=null,shoes=-1,coordinate="",selection=null,draft=null) {
    if (!file) return;
    const request=ticket;
    if (!draft&&!existing&&sculpt&&!await sculpt.canLeave())return false;
    const transfer=draft&&materialEditor?.canCarry();
    if ((!transfer&&materialEditor && !await materialEditor.canLeave()) || request!==ticket) return false;
    if(!batch.includes(file))batch=[];
    const keep=!!viewer&&path===file&&outfit>=0;
    const switching=keep&&!coordinate&&!existing&&(outfit!==card.outfit||!!card.trialName);
    const options=selection || (keep?pluginState:null);
    const pose=keep && (mmd.source||clips.get(active)||imports.get(active)?.source);
    const oldAction=active;
    const savedSearch=search.value;
    const wasPaused=keep && paused;
    const serial=++ticket;
    const previous=viewer;
    controls.notice();
    if (keep) {
      cancelMotionRead();
      controls.busy(true,switching&&page.hasAttribute("data-unity-frame"));
      if(switching)controls.outfitStage(outfit,6);
      get("change").disabled=true;
      get("loading").textContent=coordinate?"正在试穿服装卡…":"正在更新预览…";
    } else {
      release(false,true);display(true);
      get("name").dataset.onionLiteral="";
      get("name").textContent=file.split(/[\\/]/).pop();
    }
    path=file;
    if (existing) {
      get("heading").textContent="正在更新预览";
      get("hint").textContent="正在应用网格和材质设置。";
    }
    try {
      if (!api?.ModelOpen) throw Error("请在洋葱协议 V3 桌面版中打开角色预览。");
      if (!await api.ModelRuntimeReady())throw Error("内置角色解析器不完整，请重新解压完整版本。");
      if (serial!==ticket) return;
      const {defaults,preparePreview,renderPlugins}=await import("./model-plugins.js");
      const state=options||defaults;
      const useEdits=state.materials, useObj=state.objects;
      if (serial!==ticket) return;
      let info=existing,launch;
      if (!info) {
        if (draft) info=await api.ModelPreviewSculpt(card.id,shoes,state.bones!==false,state.fit!==false,draft);
        else if (state.fit===false) info=await api.ModelPreviewWithAdapters(file,outfit,shoes,coordinate,state.bones,false);
        else if (!state.bones) info=await api.ModelPreviewWithBones(file,outfit,shoes,coordinate,false);
        else if (coordinate) info=await api.ModelTryOn(file,outfit,shoes,coordinate);
        else if (shoes!==-1 && api.ModelOpenWithShoes) info=await api.ModelOpenWithShoes(file,outfit,shoes);
        else if (!keep&&unityController) ({info,launch}=await unityController.readCard(file,state,()=>api.ModelOpen(file,outfit)));
        else info=await api.ModelOpen(file,outfit);
      }
      if (serial!==ticket) return;
      if(switching)controls.outfitStage(outfit,7);
      const unityOnly=await unityController?.ready;
      if(serial!==ticket)return;
      if(!keep)launch??=unityController?.preparing(info,state);
      const response=await fetch("/model/data?id="+encodeURIComponent(info.id)+(unityOnly?"&headers=1":""),{cache:"no-store"});
      if (!response.ok) throw Error("模型数据已失效，请重新载入。");
      const packet=await response.json();
      const {createViewer}=await import("./model-renderer.js");
      const {mannequinFace}=await import("./model-cover.js");
      const {openMaterialEditor}=await import("./model-material-editor.js");
      sculpt??=(await import("./model-sculpt.js")).sculptPanel(api,sculptView,
        (changes,shoes=card.shoes)=>open(path,card.outfit,null,shoes,trialPath,null,changes),
        pose=>viewer?.sculptPose(pose),()=>materialEditor);
      const lightingUI=await import("./model-lighting.js");
      filters??=(await import("./model-filters.js")).filterPanel(get,applyEffects);
      toon??=lightingUI.lightingPanel(get,applyEffects);
      advanced??=lightingUI.advancedLightingPanel(get,applyEffects);
      soft??=lightingUI.softGlowPanel(get,applyEffects);
      particles??=(await import("./model-particles.js")).particlePanel(get,applyEffects);
      photo??=(await import("./model-photo.js")).photoPanel(get,applyEffects,{particles,filters,soft,advanced});
      skin??=(await import("./model-skin.js")).skinPanel(get,applyEffects);
      heels??=(await import("./model-heels.js")).heelPanel(get,pose=>{
        if(viewer){viewer.setShoePose(pose);view(0);}
      },on=>detailView("heels",on));
      if (serial!==ticket) return;
      const preview=preparePreview(info,state);
      const carry=transfer&&materialEditor.hasDrafts()?materialEditor.takeDrafts():null;
      if (keep) {
        release(true,true);
        launch=unityController?.preparing(info,state);
      }
      const result=await createViewer(canvas,packet,preview,useEdits,!!unityOnly);
      if (serial!==ticket) { result.dispose();return; }
      viewer=result;
      card=info;
      if(!unityOnly){skin.attach(null,"");soft.attach(true);}
      showMissingMods(info);
      showLocalTextures(info);
      pluginState=state;
      trialPath=coordinate;
      graphicDefaults(info,packet.globals,keep);
      filters.load(info,keep);
      if (!keep) get("eyes").value=get("eyes").defaultValue=String(Math.round(100*(info.eyesOpen??1)));
      if (!keep) get("blink").checked=get("blink").defaultChecked=!!info.blink;
      syncMaterialToggle();
      const {matched,total,families,rows}=viewer.materialReport;
      const layers=state.overlays?Object.keys(preview.overlays||{}).length:0;
      const report=[useEdits && total ? `当前匹配 ${matched} / ${total} 条` : "",...families,layers ? `KSOX ${layers} 层` : ""].filter(Boolean).join(" · ") || "使用基础材质";
      get("audit").hidden=!useEdits||!rows.length;
      const hiddenParts=viewer.materialReport.clothingHides;
      const clothingNote=hiddenParts?.length?" · "+(state.clothingHides?"卡内隐藏":"已忽略隐藏设置")+
        "「"+hiddenParts.slice(0,3).join("、")+(hiddenParts.length>3?"等":"")+"」（可在「插件」调整）":"";
      window.onionI18n.present(get("material-report"),()=>window.onionI18n.status(report+clothingNote));
      showObjImport(info,useObj,useEdits);
      if (!keep) get("addon-details").open=false;
      renderPlugins(info,viewer,state,changePlugins);
      showSelector(info,packet);
      get("compare").hidden=!info.hasPortrait&&!info.maker?.length;
      get("compare").textContent=info.maker?.length?"游戏对照":"卡面参照";
      get("name").dataset.onionLiteral="";
      if(fittingPath)fittingPath=coordinate;
      window.onionI18n.bind(get("change").querySelector("span"),fittingPath?"model.fit_change":"model.change_label");
      const mannequin=fittingPath&&file===fittingModel&&/[\\/]mannequin\.png$/i.test(file);
      if(mannequin){
        mannequinFace(viewer);
        get("eyes").value=get("eyes").defaultValue="0";
        get("blink").checked=false;
      }
      if(mannequin)window.onionI18n.bind(get("name"),"model.cover.mannequin",{name:info.trialName});
      else get("name").textContent=fittingPath?info.trialName+" · "+info.title:info.title;
      get("name").title=get("name").textContent;
      if (info.hasPortrait) {
        get("avatar").onerror=()=>{get("avatar").hidden=true;};
        get("avatar").hidden=false;
        get("avatar").src="/model/data?asset=portrait&id="+encodeURIComponent(info.id);
      }
      const {motion}=packet.characterPreview;
      editorCatalog=motion.catalog||[];catalog=editorCatalog;
      active=motion.source.state;
      clips.set(active,motion.source);
      if (keep ? oldAction===tPose.id : mannequin) {
        viewer.play(null);
        active=tPose.id;
      } else if (pose) {
        viewer.play(pose);
        active=oldAction;
        if(!pose.mmd)clips.set(active,pose);
      }
      controls.load(info,viewer,keep);
      // Save dialogs should suggest the outfit name, never the cached preset.
      const saveSource=file===fittingModel&&fittingPath?fittingPath:file;
      sculpt.load(info,saveSource,packet.characterPreview,!!draft||!!existing);
      if(switching&&unityOnly)controls.outfitStage(info.outfit,8);
      materialEditor=openMaterialEditor(viewer,info,saveSource,useEdits,sculpt,carry,speed);
      sculpt.bindMaterials();
      get("shoes").value=info.shoes??1;
      if (!keep) get("speed").value="1";
      paused=!!wasPaused;
      speed();
      search.value=keep?savedSearch:"";
      display();
      if(!keep||!pose)currentLabel=active===tPose.id?tPose.label:imports.get(active)?.label||catalog.find(c=>c.id===active)?.label||active;
      get("current").textContent=currentLabel;
      const edition=info.sourceGame?info.sourceGame.toUpperCase()+" → "+info.game.toUpperCase():info.game.toUpperCase();
      status(edition+(info.stockHead?" · 原版头模代替":"")+" · "+packet.meshes.length+" 个网格");
      const recovered=state.coverage===false?[]:info.compatibility?.recoveredMasks||[];
      const warnings=(packet.warnings||[]).map(w=>typeof w==="string"&&w.includes("遮罩")&&
        recovered.some(ab=>w.toLowerCase().endsWith(ab.toLowerCase()))?"已从同一 Mod 的独立资源包找回衣装遮罩":w);
      // The resolver and reader can both flag the same missing part.
      const notes=[...new Set([...preview.notes,...warnings])].filter(note=>{
        if(typeof note!=="string")return true;
        const part=note.match(/^未定位部件 (.+)$/);
        return !part||!preview.notes.includes("缺失或未索引 · "+part[1]);
      });
      if (families.length) notes.push("部分 Mod Shader 使用兼容着色，反射、细分曲面和插件特效可能与游戏不同。");
      get("notes").hidden=!notes.length;
      get("notes").open=false;
      window.onionI18n.present(get("notes").querySelector("div"),() => notes.map(window.onionI18n.status).join("\n"));
      if(info.game==="kks"&&useEdits){
        const {reconcileTopEdits}=await import("./model-materials.js");
        if(serial!==ticket)return;
        result.onTopEdits=indices=>{
          if(result!==viewer||!reconcileTopEdits(result.materialReport,indices))return;
          const r=result.materialReport;
          const updatedReport = [`当前匹配 ${r.matched} / ${r.total} 条`,`含 Unity 补载 ${r.recovered} 条`,...families].join(" · ")+clothingNote;
          window.onionI18n.present(get("material-report"),()=>window.onionI18n.status(updatedReport));
          get("audit").hidden=!r.rows.length;
          const updated=notes.filter(s=>!/^有 \d+ 条材质或渲染器记录未定位/.test(s));
          if(r.skipped)updated.push("有 "+r.skipped+" 条材质或渲染器记录未定位，可查看匹配明细。");
          get("notes").hidden=!updated.length;
          window.onionI18n.present(get("notes").querySelector("div"),() => updated.map(window.onionI18n.status).join("\n"));
          renderPlugins(info,result,state,changePlugins);
        };
      }
      void chooseLibrary(false,true);
      applyEffects();
      if (!keep) preset("reset",0);
      viewer.visible(!page.hidden&&!document.hidden);
      unityController?.loaded(launch);
      if(!unityOnly)controls.preload(info);
      return true;
    } catch(e) {
      if (serial!==ticket) return;
      if (keep && viewer===previous) {
        controls.busy(false);
        controls.preload(card);
        get("change").disabled=false;
        get("shoes").value=card.shoes;
        controls.notice(String(e?.message||e));
        return;
      }
      release();
      display(false,String(e?.message||e));
      await api?.ModelStop?.();
      if(serial===ticket&&e?.code==="preview_game_root"){
        rootRepair.show(e,()=> {
          if(serial===ticket)return open(file,outfit,null,shoes,coordinate,options);
        });
      }
    }
  }
  async function changePlugins(next,key) {
    if (!card||!viewer) return;
    const reload=next.bones!==pluginState.bones || next.fit!==pluginState.fit || (key==="bones" && card.boneFallback);
    await open(path,card.outfit,reload?null:card,card.shoes,trialPath,next);
  }
  function syncMaterialToggle() {
    const field=get("use-materials");
    field.checked=card.hasMaterialEdits?pluginState.materials:pluginState.overlays;
    field.indeterminate=!!(card.hasMaterialEdits && card.overlays && pluginState.overlays!==pluginState.materials);
  }
  get("shoes").onchange=async e=>{
    const next=Number(e.target.value);
    const draft=sculpt?.appliedDraft();
    const keep=draft&&(draft.shapes.length||draft.slots.length||draft.hair?.length||draft.garments?.length||sculpt.pending()||materialEditor?.hasDrafts());
    if(await open(path,card.outfit,null,next,trialPath,null,keep?draft:null)!==true&&card)e.target.value=card.shoes;
  };
  get("use-materials").onchange=get("use-obj").onchange=e=>{
    const on=e.target.checked;
    const materials=e.target===get("use-materials");
    if (materials) syncMaterialToggle();
    else e.target.checked=pluginState.objects;
    changePlugins({...pluginState,...(materials?{materials:card.hasMaterialEdits?on:pluginState.materials,overlays:on}:{objects:on})});
  };
  get("addon-check").onclick=get("selector-plugins").onclick=get("plugins").onclick=()=>{
    if (!window.onionPluginUI || !card) return;
    window.onionPluginUI.enqueueCard(path);
    document.querySelector('[data-module="plugins"]').click();
    if (document.getElementById("plugin-game").value!==card.game) {
      document.getElementById("plugin-requirements-status").textContent="已加入队列，请切换到 "+card.game.toUpperCase()+" 检查这张卡的插件依赖。";
    }
  };
  get("pick").onclick=get("change").onclick=async()=>{
    try {
      if (!api?.EditorChooseCards) throw Error("请在洋葱协议 V3 桌面版中打开角色预览。");
      const files=await api.EditorChooseCards();
      if (files?.length) {batch=files;await openCharacter(files[0]);}
    } catch(e) { status(String(e)); }
  };
  get("settings").onclick=()=>document.querySelector('[data-module="settings"]').click();
  let batch=[];
  function stepCard(n){
    if(!viewer||batch.length<2||get("change").disabled)return;
    void openCharacter(batch[(batch.indexOf(path)+n+batch.length)%batch.length]);
  }
  get("prev-card").onclick=()=>stepCard(-1);
  get("next-card").onclick=()=>stepCard(1);
  const unityController=window.onionUnityController?.({
    beforeAttach:(current,status,url)=>{
      get("aa").disabled=!status?.antiAliasing;
      filters?.supported(!!status?.filterLut);
      advanced?.attach(status);
      soft?.attach(!!status?.softGlow);
      particles?.attach(status?.particles);
      photo?.attach(status?.photo);
      skin?.attach(status,url);
      if(pluginState.heels!==false)heels?.load(current,status);
    },
    firstFrame:()=>controls.preload(card),
    loadError:()=>{photo?.detach(true);particles?.detach(true);advanced?.detach(true);skin?.detach(true);if(card&&!card.trialName)controls.outfitStage(card.outfit,-2);},
    api,get,notice:controls.notice,current:()=>({viewer,id:card?.id,game:card?.game,settings:pluginState})
  });
  const diagnosis=get("diagnosis-section"),feedback=get("diagnosis-status"),save=get("diagnosis-save");
  async function diagnose(exporting=false){
    if(!viewer||diagnosis.hidden||get("addons").hidden)return;
    const active=viewer;
    if(exporting)save.disabled=true;
    try{
      const {inspectModel,displayDiagnostics}=await import("./model-diagnostics.js");
      if(active!==viewer)return;
      const report=inspectModel({...viewer.renderInputs,viewer,settings:pluginState,
        engine:get("engine").dataset.state,layout:unityController?.layout,
        notice:get("notice").textContent});
      displayDiagnostics(get("diagnosis-rows"),report);
      feedback.textContent="展开各项查看详情。报告仅保存到本机。";
      if(exporting){
        const saved=await api.ModelExportDiagnostics(JSON.stringify(report));
        if(active===viewer)feedback.textContent=saved?"已保存诊断报告。":"已取消导出。";
      }
    }catch(error){if(active===viewer)feedback.textContent=String(error?.message||error);}
    finally{if(exporting)save.disabled=false;}
  }
  const watchDiagnosis=new MutationObserver(()=>void diagnose());
  for(const node of [diagnosis,get("addons"),get("engine")])
    watchDiagnosis.observe(node,{attributes:true,attributeFilter:["hidden","data-state"]});
  get("diagnosis-refresh").onclick=()=>diagnose();
  save.onclick=()=>diagnose(true);
  // The card browser always requests a character, even if the previous
  // preview left the coordinate drawer open. Only file drops use that drawer.
  page.addEventListener("onion:model-open",e=>openCharacter(e.detail));
  const mediaFile=name=>/\.(vmd|mp3|wav|ogg|m4a|aac|flac)$/i.test(name);
  function showMmd(){
    if(!viewer){controls.notice("请先载入角色卡，再选择 MMD 文件。");return false;}
    if(get("tab-mmd").disabled)return false;
    if(page.hasAttribute("data-clean"))cleanView(false);
    if(panel.inert||get("mmd").hidden)get("tab-mmd").click();
    return true;
  }
  // Take browser File handles from the drop, never ask the host to read a
  // user-controlled path. Wails may also report the same drop by filename.
  let textureTarget=null;
  function textureRow(target){
    return target?.closest?.('#me-tools .me-prop[data-kind="texture"],#me-tools .me-map');
  }
  function highlightTexture(row){
    if(row===textureTarget)return;
    textureTarget?.classList.remove("me-drop-active");
    textureTarget=row;
    row?.classList.add("me-drop-active");
  }
  function clearDropHighlight(){
    highlightTexture(null);
    // Wails marks every element from the hovered child up to the drop target.
    // MMD consumes the drop before the window-level cleanup can run.
    page.classList.remove("wails-drop-target-active");
    for(const node of page.querySelectorAll(".wails-drop-target-active"))
      node.classList.remove("wails-drop-target-active");
  }
  page.addEventListener("dragleave",e=>{
    if(!page.contains(e.relatedTarget))clearDropHighlight();
    else if(!textureTarget?.contains(e.relatedTarget))highlightTexture(null);
  });
  window.addEventListener("dragend",clearDropHighlight);
  window.addEventListener("blur",clearDropHighlight);
  page.addEventListener("dragover",e=>{
    if(!e.dataTransfer.types.includes("Files"))return;
    e.preventDefault();
    const row=textureRow(e.target);
    highlightTexture(row);
    if(row)e.dataTransfer.dropEffect="copy";
  });
  page.addEventListener("drop",e=>{
    clearDropHighlight();
    const row=textureRow(e.target);
    if(row&&e.dataTransfer.types.includes("Files")){
      // Consume the File here before Wails interprets the PNG as a card.
      e.preventDefault();
      e.stopPropagation();
      ++dropSerial;
      const items=[...e.dataTransfer.items].map(item=>item.webkitGetAsEntry?.()).filter(Boolean);
      void materialEditor?.dropTexture(row.dataset.property,[...e.dataTransfer.files],items);
      return;
    }
    const entries=[...e.dataTransfer.items].map(item=>item.webkitGetAsEntry?.()).filter(Boolean);
    const folder=entries.some(entry=>entry.isDirectory);
    const files=[...e.dataTransfer.files];
    if(!folder&&!files.some(f=>mediaFile(f.name)))return;
    e.preventDefault();
    // Wails also resolves this drop to a native path at window level.
    // Consume the browser handles here so the folder never opens as a card.
    e.stopPropagation();
    if(showMmd())void mmd.importFiles(files,e.target.closest("[data-mmd-slot]")?.dataset.mmdSlot,folder?entries:null);
  },true);
  let dropSerial=0;
  page.addEventListener("onion:model-drop",async e=>{
    const serial=++dropSerial,request=ticket;
    clearDropHighlight();
    if(mediaFile(e.detail)){showMmd();return;}
    if(mmd.source){showMmd();return;}
    try{
      const kind=await api?.ModelDropKind?.(e.detail);
      if(serial!==dropSerial||request!==ticket||page.hidden)return;
      if(page.dataset.panel==="closet"&&sculpt?.acceptPartDrop(e.detail))return;
      if(!controls.drop(e.detail,kind))void openCharacter(e.detail);
    }catch(error){
      if(serial===dropSerial&&request===ticket)controls.notice(String(error));
    }
  });
})();
