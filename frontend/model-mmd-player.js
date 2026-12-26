// Local files live only for the current card. No game plugins or asset uploads.
window.onionMmdPlayer=({get,begin,restore,seek,ended})=>{
  const el=id=>get("mmd-"+id);
  const start=el("start"),stop=el("stop"),bar=el("seek"),loop=el("loop"),camera=el("camera"),volume=el("volume");
  const reset=get("tools").querySelector('[data-view="reset"]');
  const labels={motion:"舞蹈 VMD",face:"表情 VMD",shots:"镜头 VMD",music:"配乐"};
  const slots={},selected={},choices={};
  const nativeSelections=new Set();
  let picking=false,pendingToken="";
  const hint="可拖入整个舞蹈文件夹，自动识别子目录里的镜头、表情和配乐。";
  let session=null,serial=0,rate=0,reading=false,dirty=false;
  const clock=t=>Math.floor(t/60)+":"+String(Math.floor(t%60)).padStart(2,"0");
  function note(text,error=false){
    el("message").textContent=text;
    el("message").toggleAttribute("data-error",error);
  }
  function setCamera(enabled){
    const follow=!!(enabled&&session?.shots.length);
    if(session)session.useCamera=follow;
    camera.checked=follow;
    return follow;
  }
  function update(){
    start.disabled=reading||!selected.motion;
    start.textContent=reading?"读取中…":session&&!dirty?"从头播放":"载入并播放";
    stop.disabled=bar.disabled=!session;
    camera.disabled=!session?.shots.length;
    camera.checked=!!session?.useCamera;
    reset.title=camera.disabled?"复位镜头":"恢复当前进度的 MMD 镜头";
    reset.setAttribute("aria-label",reset.title);
    for(const [key,{pick,info,clear,alternates}] of Object.entries(slots)){
      const name=selected[key]?.file.name;
      const embedded=key==="face"&&selected.motion?.data.expressions.size>0?"动作内置表情":
        key==="shots"&&selected.motion?.data.camera.length?"动作内置镜头":"";
      const items=choices[key]||[];
      info.textContent=name||embedded||(key==="motion"?"选择文件…":"可选");
      info.hidden=items.length>1;
      pick.title=name||labels[key];clear.hidden=!name;
      alternates.hidden=items.length<2;
      alternates.disabled=reading;
      if(!alternates.hidden){
        const names=items.map(it=>it.file.name);
        const options=items.map((it,i)=>{
          const title=names.indexOf(names[i])!==names.lastIndexOf(names[i])?it.path:names[i];
          const type=key==="music"?it.file.name.split(".").pop().toUpperCase()+" · ":"";
          return new Option(type+title,String(i));
        });
        const selectedIndex=items.findIndex(it=>it.file===selected[key]?.file);
        alternates.replaceChildren();
        if(CSS.supports("appearance","base-select")){
          const display=document.createElement("button");
          display.type="button";display.textContent=options[selectedIndex].text;
          alternates.append(display);
        }
        alternates.append(...options);
        alternates.selectedIndex=selectedIndex;
        alternates.title=selected[key]?.path||"";
      }
    }
  }
  function progress(){
    const t=session?.time||0,d=session?.duration||0;
    bar.max=d||1;bar.value=t;
    if(el("time").textContent!==clock(t))el("time").textContent=clock(t);
    if(el("length").textContent!==clock(d))el("length").textContent=clock(d);
  }
  function resetFiles(){
    for(const k of Object.keys(labels)){delete selected[k];delete choices[k];}
  }
  // Keep old tracks usable on cancel, a failed scan, or while the previous
  // song is still playing. Release native file access when no longer needed.
  function releaseUnused(){
    const keep=new Set(Object.values(choices).flat().map(item=>item.file.token));
    if(session?.musicToken)keep.add(session.musicToken);
    if(pendingToken)keep.add(pendingToken);
    for(const token of nativeSelections){
      if(keep.has(token))continue;
      nativeSelections.delete(token);
      window.onionDesktopApp.ModelReleaseMMD(token).catch(()=>{});
    }
  }
  async function pickFiles(key,input){
    const api=window.onionDesktopApp;
    if(!api?.ModelChooseMMD){input.click();return;}
    if(picking||reading)return;
    const pending=serial;
    picking=true;
    try{
      const {token,files}=await api.ModelChooseMMD(key);
      if(!token)return;
      pendingToken=token;
      nativeSelections.add(token);
      if(pending!==serial)return;
      const media=files.map(({path,size},i)=>{
        const url="/model/mmd?token="+encodeURIComponent(token)+"&i="+i;
        return {name:path.split("/").pop(),size,webkitRelativePath:path,token,url,
          async arrayBuffer(){
            const response=await fetch(url,{cache:"no-store"});
            if(!response.ok)throw Error("文件已更改或无法读取，请重新选择。");
            return response.arrayBuffer();
          }};
      });
      await choose(key,media,{folder:key==="folder"});
    }catch(e){if(pending===serial)note(e.message||String(e),true);}
    finally{picking=false;pendingToken="";releaseUnused();}
  }
  async function choose(key,files,{folder=false,entries=null,alternative=null}={}){
    if(!files.length&&!entries&&!alternative)return;
    const op=++serial,current=()=>op===serial;
    reading=true;update();note(folder?"正在扫描文件夹…":"正在识别文件…");
    try{
      const {scanMmd,droppedFiles,loadCandidate}=await import("./model-mmd-files.js");
      if(!current())return;
      if(alternative){
        const item=await loadCandidate(alternative,key);
        if(!current())return;
        selected[key]=item;dirty=true;
        note("已切换"+labels[key]+"，点击载入并播放。");
        return;
      }
      const records=entries?await droppedFiles(entries,current):files.map(file=>({file,path:file.webkitRelativePath||file.name}));
      if(!current())return;
      const result=await scanMmd(records,{current,slot:folder||key==="motion"?null:key,
        progress:(i,n)=>{if(n>1)note("正在识别 "+i+" / "+n+" …");}});
      if(!current()||!result)return;
      const {chosen,groups,skipped}=result;
      if(folder&&!chosen.motion)throw Error("文件夹里没有可用的舞蹈 VMD，已保留原来的选择。");
      if(folder||chosen.motion&&records.length>1)resetFiles();
      Object.assign(selected,chosen);Object.assign(choices,groups);dirty=true;
      const versions=Object.values(groups).some(items=>items.length>1);
      const summary=selected.motion?"已识别 "+clock(selected.motion.data.duration)+" 的舞蹈。":"请再选择舞蹈 VMD。";
      note(summary+(versions?"同类文件可下拉切换。":"")+(skipped?"已跳过 "+skipped+" 个不适用文件。":""));
    }catch(e){if(current())note(e.message||String(e),true);}
    finally{if(current()){reading=false;releaseUnused();update();}}
  }
  const folderPicker=el("directory");
  el("folder").onclick=()=>pickFiles("folder",folderPicker);
  folderPicker.onchange=()=>{
    const files=[...folderPicker.files];folderPicker.value="";
    void choose("motion",files,{folder:true});
  };
  for(const [key,label] of Object.entries(labels)){
    const row=document.createElement("div"),input=document.createElement("input");
    const pick=document.createElement("button"),clear=document.createElement("button");
    const title=document.createElement("strong"),info=document.createElement("span");
    input.type="file";input.hidden=true;input.id="model-mmd-file-"+key;
    const music=".mp3,.wav,.ogg,.m4a,.aac,.flac";
    input.multiple=key==="motion";
    input.accept=key==="music"?music:key==="motion"?".vmd,"+music:".vmd";
    pick.type=clear.type="button";pick.className=clear.className="share-button";
    title.textContent=label;pick.append(title,info);clear.textContent="×";
    clear.title="移除"+label;clear.setAttribute("aria-label",clear.title);
    pick.onclick=()=>pickFiles(key,input);
    input.onchange=()=>{const files=[...input.files];input.value="";void choose(key,files);};
    clear.onclick=()=>{
      ++serial;reading=false;dirty=true;delete selected[key];delete choices[key];
      if(key==="motion")stop.click();
      releaseUnused();
      note(session?"点击载入并播放以应用更改。":hint);update();
    };
    row.dataset.mmdSlot=key;
    const alternates=document.createElement("select");
    alternates.setAttribute("aria-label","切换"+label);
    alternates.onchange=()=>void choose(key,[],{alternative:choices[key][alternates.selectedIndex]});
    row.append(pick,alternates,clear,input);el("files").append(row);
    slots[key]={pick,info,clear,alternates};
  }
  function sync(){
    const s=session,a=s?.audio;
    if(!a)return;
    if(!rate||get("page").hidden||document.hidden||s.time>=a.duration){a.pause();return;}
    a.playbackRate=rate;
    if(Math.abs(a.currentTime-s.time)>.08)a.currentTime=s.time;
    if(a.paused)a.play().catch(e=>{
      if(session===s&&e.name!=="AbortError")note("音频无法播放，请检查文件格式或重新播放。",true);
    });
  }
  function detach(){
    const a=session?.audio;
    session=null;
    if(a){
      a.onloadedmetadata=a.onerror=null;
      a.pause();if(a.src.startsWith("blob:"))URL.revokeObjectURL(a.src);a.removeAttribute("src");a.load();
    }
    releaseUnused();
    progress();update();
  }
  function jump(t){
    const s=session;
    if(!s)return;
    s.time=Math.min(t,s.duration);
    if(s.audio)s.audio.currentTime=Math.min(t,s.audio.duration||t);
    sync();seek();progress();
  }
  function play(){
    if(!selected.motion||reading)return;
    const motion=selected.motion.data,shots=selected.shots?.data||(motion.camera.length?motion:null),face=selected.face?.data;
    const duration=Math.max(motion.duration,shots?.cameraDuration||0,face?.duration||0);
    const expressions=new Map([...motion.expressions,...(face?.expressions||[])]);
    const s={mmd:true,motion,expressions,shots:shots?.camera||[],useCamera:!!shots,time:0,duration,
      label:selected.motion.file.name.replace(/\.vmd$/i,""),
      advance(dt,speed){
        const a=s.audio;
        let next=s.time+dt*speed;
        // Music is the master clock, including after a slow render frame.
        if(a&&!a.paused&&!a.ended&&a.readyState>=2)next=a.currentTime;
        if(next>=s.duration){
          if(loop.checked){
            next=next%s.duration;
            s.time=next;
            if(a){a.currentTime=next;sync();}
          }else{next=s.duration;ended();}
        }
        s.time=next;progress();return next;
      }};
    try{
      detach();session=s;
      const result=begin(s);
      note("已匹配 "+result.tracks+" 条骨骼轨道 · "+result.feet+" 组足部 IK");
      if(selected.music){
        const a=s.audio=new Audio();
        a.volume=Number(volume.value)/100;a.preservesPitch=false;
        a.onloadedmetadata=()=>{
          if(session!==s)return;
          if(Number.isFinite(a.duration))s.duration=Math.max(s.duration,a.duration);
          progress();sync();
        };
        a.onerror=()=>{if(session===s)note("音乐解码失败，舞蹈继续播放。",true);};
        const file=selected.music.file;
        s.musicToken=file.token;
        a.src=file.token?file.url:URL.createObjectURL(file);
        sync();
      }
      dirty=false;update();progress();
    }catch(e){detach();restore();note(e.message||String(e),true);}
  }
  start.onclick=play;
  stop.onclick=()=>{detach();restore();note("已结束舞蹈，文件可再次播放。");};
  volume.oninput=()=>{if(session?.audio)session.audio.volume=Number(volume.value)/100;};
  bar.oninput=()=>jump(Number(bar.value));
  camera.onchange=()=>{if(session){setCamera(camera.checked);seek();}};
  window.addEventListener("onion:page",sync);
  document.addEventListener("visibilitychange",sync);
  progress();update();
  return {
    get source(){return session;},
    importFiles(files,slot="motion",entries=null){return choose(slot,files,{folder:!!entries,entries});},
    speed(value){
      rate=value;
      if(rate&&session&&session.time>=session.duration)jump(0);
      sync();
    },
    setCamera,
    manual(){if(session?.useCamera)setCamera(false);},
    detach,
    clear(){
      ++serial;reading=dirty=false;
      resetFiles();
      detach();note(hint);
    }
  };
};
