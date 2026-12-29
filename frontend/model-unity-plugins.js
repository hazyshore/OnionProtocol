// The API and extended-save libraries form one unit. MaterialEditor and
// DynamicBoneEditor require it. Explicit links work in either direction.
(()=>{
  const keys=["api","material","bones","color","bpc","colliders"];
  const needAPI=["material","bones","bpc","colliders"];
  const selected=set=>Array.from(set);
  const same=(a,b)=>a.size===b.size&&[...a].every(k=>b.has(k));
  function graph(records){
    const needs=new Map(needAPI.map(k=>[k,["api"]])),users=new Map();
    for(const row of records)if(row.key.startsWith("dll-"))needs.set(row.key,row.needs||[]);
    for(const [key,deps] of needs)for(const d of deps){
      if(!users.has(d))users.set(d,[]);
      users.get(d).push(key);
    }
    return {needs,users};
  }
  const coreGraph=graph([]);
  function toggle(set,links,key,on,deps=coreGraph){
    const queue=[key],seen=new Set();
    while(queue.length){
      const k=queue.pop();
      if(seen.has(k))continue;
      seen.add(k);
      if(on)set.add(k);else set.delete(k);
      if(links[k])queue.push(...Object.keys(links).filter(other=>links[other]===links[k]));
      queue.push(...((on?deps.needs:deps.users).get(k)||[]));
    }
  }
  function link(sets,links,key,group,deps=coreGraph){
    const peer=group&&Object.keys(links).find(k=>k!==key&&links[k]===group);
    if(group)links[key]=group;else delete links[key];
    if(peer)for(const set of sets)toggle(set,links,key,set.has(peer),deps);
  }
  // Filter by known function, not a loose "anim" substring. A DLL may
  // browse or control a clip without providing any source motion.
  const purposes={
    source:"动作导入",pose:"姿势工具",timeline:"时间轴",control:"播放与调整",physics:"物理与碰撞"
  };
  function purpose(record){
    if(!record)return null;
    const id=(record.guid||"").toLowerCase();
    const file=(record.file||"").toLowerCase().replace(/(?:\.dll(?:\.disabled)?|\.dl_)$/,"").replace(/^kks?_/,"");
    const match=(category,description)=>({category,description,label:purposes[category]+" · "+description});
    if(id==="org.fox.poselib"||/^poselib(?:rary)?(?:\.|$)/.test(file))return match("pose","读写已有姿势文件");
    if(id==="essuhauled.animationloader"||/^animationloader(?:\.|$)/.test(file))return match("source","需要额外动作包");
    if(id==="countd360.charaanime.kks"||file==="charaanime")return match("source","Studio 外部动作播放");
    if(/^(?:vmdplay|vmdmotion|mmdplay|motionloader)/.test(file))return match("source","需要外部动作文件");
    if(/^(?:timeline|autokeyframe)(?:\.|$)/.test(file))return match("timeline","关键帧与编排");
    if(/^timeline(?:flowcontrol|voicecontrol)/.test(file))return match("timeline","时间轴辅助");
    if(/^(?:kksandbox\.posebrowser|posequickload|posefolders|posetools)$/.test(file))return match("pose","浏览或整理已有姿势");
    if(/^(?:poseunlocker|fix_poseload|coordinatecaptureposeunlock|makeranimateposetoggle)$/.test(file))return match("pose","姿势切换或兼容修复");
    if(/^(?:kk(?:s)?pe|fkik|nodesconstraints|advikplugin|studioreflectfkfix)$/.test(file))return match("control","骨骼调整与约束");
    if(file==="kksandbox.animbrowser")return match("control","浏览已有动画");
    if(/^(?:animationcontroller|animationoverdrive)$/.test(file))return match("control","调整现有动画播放");
    if(/^(?:colliders|clothcolliders|dynamicboneeditor|dynamicbonedistributioneditor|breastphysicscontroller|buttphysicseditor|disablehipdynamicbones|fix_dynamicbones)$/.test(file))return match("physics","模拟或修正动作效果");
    return null;
  }
  function inCategory(kind,item){
    if(kind==="restricted")return !!item.environment;
    if(["studio","vr","host"].includes(kind))return item.environment===kind;
    if(kind==="partial")return !!item.partial;
    if(kind==="added")return !!item.added;
    if(kind==="candidate")return !!item.candidate;
    if(kind==="started")return !!item.started;
    if(kind==="library")return !!item.library;
    return kind==="all"||kind==="builtin"&&!item.local||kind==="motions"&&["source","pose","timeline","control"].includes(item.purpose?.category)||kind===item.purpose?.category;
  }
  // A process restriction is normal for an installed Studio or VR plugin.
  // Mixed DLLs with usable KK/KKS entries stay in the interactive catalog.
  function environment(record){
    if(["native","patcher"].includes(record?.kind))return "host";
    if(!record?.block)return "";
    const processes=record.block.split("仅限 ").pop();
    if(/CharaStudio|StudioNEOV2/i.test(processes))return "studio";
    if(/VR/i.test(processes))return "vr";
    return "other";
  }
  function expectedSkip(reason){
    return /^(仅限 |需要 Maker 界面)/.test(reason);
  }
  function partialProblem(status,entries){
    if(!status?.startsWith("partial:"))return "";
    for(const line of entries?.length?entries:[status]){
      const reason=line.split(" · ").slice(1).join(" · ");
      if(reason!=="入口已启动"&&!expectedSkip(reason))return reason||"入口初始化失败";
    }
    return "";
  }
  // These assemblies look each other up by type at runtime. Do not turn
  // their circular references into BepInDependency startup dependencies.
  function companionPlan(records,values,links,deps){
    const jet=records?.find(r=>r.guid==="madevil.JetPack"&&r.version==="2.9.1.0"&&values.has(r.key));
    if(!jet)return null;
    const next=new Set(values),missing=[];
    for(const file of ["KK_LaunchPad.dll","KK_PlusPack.dll","WhateverTheFuck.dll"]){
      const matches=records.filter(r=>r.file.toLowerCase()===file.toLowerCase()&&r.gameEnabled&&!r.block&&!r.missing?.length);
      if(matches.some(r=>values.has(r.key)))continue;
      if(matches.length!==1)missing.push(file);
      else toggle(next,links,matches[0].key,true,deps);
    }
    const added=[...next].filter(k=>!values.has(k));
    return missing.length||added.length?{added,missing}:null;
  }
  function loadProblem(key,report,needs,displayName){
    const status=report[key];
    if(!status||status==="failed"||status==="off")return "未加载，请检查安装或版本";
    if(!status.startsWith("error:"))return "";
    const reason=status.slice(6);
    if(reason!=="依赖未就绪"&&reason!=="依赖未勾选，请重新扫描")return reason;
    const missing=(needs.get(key)||[]).filter(k=>{
      const s=report[k];
      return !s||s==="failed"||s==="off"||s.startsWith("error:");
    });
    return missing.length?reason+" · "+missing.map(displayName).join("、"):reason;
  }
  // Dedicated adapter approvals never participate in "select all", links,
  // or dependency propagation. Only an explicit checkbox grants trust.
  function reviewFiles(files,selection){
    return (Array.isArray(files)?files:[]).filter(f=>/^[a-f0-9]{64}$/.test(f?.token)&&/^[a-f0-9]{64}$/.test(f.sha)&&
      typeof f.path==="string"&&(f.group==="core"?selection.size>0:
        f.group==="local"?[...selection].some(k=>k.startsWith("dll-")):selection.has(f.group)));
  }
  function waitingForTrust(key,status,groups){
    return status?.startsWith("error:")&&(status.includes("等待确认信任")||
      status==="error:依赖未就绪"&&needAPI.includes(key)&&groups.has("api"));
  }
  window.onionPluginSelection={toggle,link,graph,purpose,inCategory,environment,partialProblem,companionPlan,loadProblem,reviewFiles,waitingForTrust};
  window.onionUnityPlugins=({api,get,restart})=>{
    const grid=get("plugin-grid"),groupList=get("plugin-links"),feedback=get("plugin-feedback");
    const apply=get("plugin-apply"),discard=get("plugin-discard"),restore=get("plugin-restore");
    const inventory=get("plugin-inventory"),search=get("inventory-search"),items=get("inventory-items");
    const category=get("plugin-purpose");
    const trust=get("plugin-trust"),trustList=get("trust-files"),revoke=get("trust-clear");
    let trusted=new Set(),approved=new Set(),reviews=[],retry=false;
    const trustChanged=()=>!same(trusted,approved);
    const needsReload=()=>retry||trustChanged()||!same(applied,draft)||paramsChanged()&&draft.has("bpc");
    let game="",epoch=0,ready=null,busy=false,active=false,report=null;
    const initialParams=[.16,.18,.5,.25];
    let savedParams=[...initialParams],params=[...initialParams],mapped={};
    const paramsChanged=()=>params.some((v,i)=>v!==savedParams[i]);
    let applied=new Set(),saved=new Set(),savedLinks={},draft,defaults,links,records=null;
    const rows=new Map(),filters=Array.from(inventory.querySelectorAll("[data-scope]"));
    let scope="all",catalog=new Map(),deps=coreGraph,scanning=false,scanError="";
    let stamp="",checking=false,entryReport={},recent=new Set();
    const extra=k=>k.startsWith("dll-");
    const visible=()=>[...rows.keys()].filter(k=>k!=="all"&&!rows.get(k).row.hidden);
    const listKeys=()=>[...new Set([...keys,...catalog.keys(),...applied,...saved,...draft,...defaults,...Object.keys(links)])];
    const displayName=k=>names()[k]||catalog.get(k)?.name||catalog.get(k)?.file||"已移除或已更新的插件";
    const detailText=(k,r)=>{
      if(!extra(k))return k==="api"?"+ ExtensibleSaveFormat":label[k];
      if(!r)return "请清除旧选择并重新扫描";
      return [r.file,r.version,r.gameEnabled?"":"游戏已禁用"].filter(Boolean).join(" · ");
    };
    function matches(key){
      const entry=rows.get(key);
      return inCategory(category.value,entry)&&(!search.value.trim()||entry.text.includes(search.value.trim().toLowerCase()))&&
        (scope==="all"||scope==="error"&&entry.error||scope==="now"&&draft.has(key)||scope==="default"&&defaults.has(key));
    }
    function setScope(next){
      scope=next;
      for(const b of filters)b.setAttribute("aria-pressed",String(b.dataset.scope===scope));
      items.scrollTop=0;if(draft)draw();
    }
    category.onchange=()=>{items.scrollTop=0;draw();};
    for(const b of filters)b.onclick=()=>setScope(b.dataset.scope);
    groupList.ontoggle=()=>{if(draft)draw();};
    const names=()=>({api:game==="kks"?"KKSAPI":"KKAPI",material:"MaterialEditor",bones:"DynamicBoneEditor",color:"ColorCorrector",bpc:"BreastPhysicsController",colliders:"Colliders"});
    const label={api:"角色事件与扩展存档",material:"材质、贴图和着色器",bones:"动态骨骼参数",color:"色彩校正与泛光参数",bpc:"全局骨骼物理参数",colliders:"四肢与地面碰撞体"};
    const note=(text="",error=false)=>{feedback.textContent=text;feedback.dataset.error=String(error);};
    const el=(name,text)=>{const e=document.createElement(name);if(text)e.textContent=text;return e;};
    const companions=get("plugin-companions"),heading=el("summary"),explain=el("p"),buttons=el("div");
    explain.className="model-addon-note";
    companions.replaceChildren(heading,explain,buttons);
    function drawCompanions(){
      const plans=[["本次",draft],["默认",defaults]].map(([label,values])=>({label,values,plan:companionPlan(records,values,links,deps)})).filter(x=>x.plan);
      companions.hidden=!plans.length;
      companions.inert=busy;
      if(!plans.length){companions.open=false;return;}
      heading.textContent="JetPack 还需配套插件 · 查看清单";
      buttons.replaceChildren();
      const files=new Set();
      for(const {label,values,plan} of plans){
        const blocked=plan.added.filter(k=>rows.get(k)?.unavailable||catalog.get(k)?.gameEnabled===false).map(displayName);
        if(plan.missing.length||blocked.length){
          buttons.append(el("small",label+"无法联动，请检查文件是否缺失、重复或禁用："+[...plan.missing,...blocked].join("、")));
          continue;
        }
        for(const key of plan.added)files.add(catalog.get(key)?.file||displayName(key));
        const button=el("button","补选"+label+" "+plan.added.length+" 项");
        button.className="share-button";button.type="button";
        button.onclick=()=>{
          for(const key of plan.added)values.add(key);
          changed();
        };
        buttons.append(button);
      }
      explain.textContent=files.size?"仅补选可信的配套插件和依赖，应用前请核对。"+[...files].join("、"):"";
    }
    function showTrust(files){
      reviews=files||[];
      trustList.replaceChildren();
      let pending=false;
      for(const f of reviewFiles(reviews,applied)){
        const label=el("label"),box=el("input"),name=el("span",f.path.split(/[\\/]/).pop()+" · v"+f.version);
        box.type="checkbox";box.value=f.token;
        box.onchange=()=>{
          if(box.checked)approved.add(f.token);else approved.delete(f.token);
          changed();
        };
        name.append(el("small",f.path),el("small","SHA-256 · "+f.sha.slice(0,16)+"…"));
        label.title=f.path+"\nSHA-256 "+f.sha;
        label.append(box,name);trustList.append(label);
        if(!trusted.has(f.token))pending=true;
      }
      trust.open=pending;
    }
    function drawTrust(){
      const visible=new Set(reviewFiles(reviews,draft).map(f=>f.token));
      let pending=0;
      for(const box of trustList.querySelectorAll("input")){
        box.parentElement.hidden=!visible.has(box.value);
        if(box.parentElement.hidden&&!trusted.has(box.value))approved.delete(box.value);
        box.checked=approved.has(box.value);
        if(!box.parentElement.hidden&&!box.checked)pending++;
      }
      trust.hidden=!visible.size&&!trusted.size&&!approved.size;
      trust.inert=busy;
      trust.dataset.pending=String(pending>0);
      get("trust-summary").textContent=pending?"待确认信任 · "+pending+" 个组件":trustChanged()?"组件授权待保存":"组件信任 · 已授权 "+approved.size+" 项";
      revoke.hidden=!approved.size;
    }
    revoke.onclick=()=>{approved.clear();changed();};
    function tab(id){
      for(const key of ["native","card","diagnosis"]){
        get(key+"-section").hidden=key!==id;
        get(key+"-tab").setAttribute("aria-pressed",String(key===id));
      }
    }
    for(const key of ["native","card","diagnosis"])get(key+"-tab").onclick=()=>tab(key);
    function sync(available,wanted){
      get("plugin-tabs").hidden=false;
      get("native-tab").hidden=!available;
      if(get("diagnosis-section").hidden&&(!available||active!==wanted))tab(available&&wanted?"native":"card");
      active=available&&wanted;
      if(draft)draw();
    }
    function build(){
      grid.replaceChildren(items);items.replaceChildren();rows.clear();
      get("native-title").textContent=game.toUpperCase()+" 插件";

      const fields=get("parameter-list");
      fields.replaceChildren();
      for(const [i,name] of ["阻尼","弹性","刚度","惯性"].entries()){
        const label=el("label",name),input=el("input"),value=el("output");
        input.type="range";input.min=0;input.max=100;input.step=1;input.id="model-physics-param-"+i;
        input.oninput=()=>{params[i]=Number(input.value)/100;changed();};
        label.append(input,value);fields.append(label);
      }
      for(const key of ["all",...listKeys()]){
        const row=el("div"),cell=el("div"),name=key==="all"?"全选":displayName(key),r=catalog.get(key);
        row.className="plugin-choice"+(key==="all"?" plugin-all":"");
        const title=el("strong",name),detail=el("small"),state=el("small");
        cell.append(title);row.append(cell);
        row.classList.toggle("local-plugin",extra(key));
        const entry={detail,state,row,title,text:[name,r?.file,r?.guid,r?.version,detailText(key,r),r?.aliases].join(" ").toLowerCase()};
        if(key!=="all"){
          entry.local=extra(key);
          entry.added=recent.has(key);
          entry.candidate=entry.local&&r?.kind==="plugin"&&r.entries>0&&!r.block&&!r.missing?.length;
          entry.library=entry.local&&r?.kind==="managed_unknown";
          entry.environment=environment(r);
          entry.unavailable=!!entry.environment||r?.kind==="error"||!!r?.missing?.length||entry.local&&!r;
          entry.purpose=purpose(r);
          entry.badge=el("small",entry.purpose?.label);
          entry.badge.className="plugin-purpose";
          entry.badge.hidden=true;
          if(entry.purpose)entry.text+=" "+entry.purpose.label;
          cell.append(detail,entry.badge,state);
          entry.tip=[name,r?.file,r?.guid,r?.needs?.length?"依赖 "+r.needs.map(displayName).join("、"):""].filter(Boolean);
          const select=el("select");
          for(const i of [0,1,2,3])select.add(new Option(i?"联动组 "+i:"不联动",String(i)));
          select.id="model-link-"+key;select.setAttribute("aria-label",name+" 联动分组");
          select.onchange=()=>{link([draft,defaults],links,key,+select.value,deps);changed();};
          cell.append(select);entry.select=select;
        }
        for(const col of ["now","default"]){
          const head=col==="now"?"本次":"默认";
          const box=el("input"),holder=el("label",key==="all"?head:"");
          box.type="checkbox";box.id="model-plugin-"+col+"-"+key;
          box.setAttribute("aria-label",name+" · "+head+"启用");
          holder.title=name+" · "+head+"启用";
          holder.append(box);row.append(holder);entry[col]=box;
          box.onchange=()=>{
            const values=col==="now"?draft:defaults;
            const before=new Set(values);
            const targets=key==="all"?visible():[key];
            for(const k of targets){
              if(box.checked&&rows.get(k).unavailable)continue;
              toggle(values,links,k,box.checked,deps);
            }
            changed();
            const linked=[...rows.keys()].filter(k=>!targets.includes(k)&&values.has(k)!==before.has(k));
            if(linked.length)note("已联动 "+linked.length+" 项依赖或同组插件，包括 "+linked.slice(0,2).map(displayName).join("、")+"。");
          };
        }
        if(key==="all")grid.prepend(row);else items.append(row);rows.set(key,entry);
      }
    }
    function modified(){
      return trustChanged()||paramsChanged()||!same(defaults,saved)||[...new Set([...Object.keys(links),...Object.keys(savedLinks)])].some(k=>links[k]!==savedLinks[k]);
    }
    function changed(){
      note(trustChanged()?"应用后保存组件授权并重新载入预览。":needsReload()?(active?"应用后重新载入 Unity，保留当前角色与镜头。":"切到 Unity 时使用本次选择。"):
        modified()?"应用后保存默认选择和分组。":"");
      draw();
    }
    function resetState(){
      approved=new Set(trusted);retry=false;
      params=[...savedParams];draft=new Set(applied);defaults=new Set(saved);links={...savedLinks};
    }
    function reset(){resetState();draw();}
    function draw(){
      if(!draft)return;
      drawCompanions();
      drawTrust();
      const pending=needsReload();
      get("plugin-parameters").hidden=!draft.has("bpc")&&!defaults.has("bpc");
      get("parameter-list").inert=busy;
      for(const [i,v] of params.entries()){
        const input=get("physics-param-"+i);
        input.value=String(Math.round(v*100));
        input.nextElementSibling.value=input.value+"%";
      }
      apply.disabled=discard.disabled=busy||(!pending&&!modified());
      restore.disabled=busy||same(defaults,draft);
      apply.textContent=pending?"应用更改":modified()?"保存默认":"应用更改";
      grid.inert=groupList.inert=busy;
      let count=0,errors=0,failed=0,waiting=0,restricted=0;
      const reviewGroups=new Set(reviewFiles(reviews,applied).filter(f=>!trusted.has(f.token)).map(f=>f.group));
      const groups=[...new Set([1,2,3,...Object.values(links)])].sort((a,b)=>a-b);
      if(groups.at(-1)<99)groups.push(groups.at(-1)+1);
      for(const [key,row] of rows){
        if(key==="all")continue;
        const r=catalog.get(key),status=report?.[key],on=applied.has(key);
        row.now.checked=draft.has(key);row.default.checked=defaults.has(key);
        row.now.disabled=row.unavailable&&!row.now.checked;
        row.default.disabled=row.unavailable&&!row.default.checked;
        if(row.environment)restricted++;
        row.select.hidden=!groupList.open;
        if(groupList.open||links[key]||row.select.value!=="0"){
          const signature=groups.join(",");
          if(row.select.dataset.groups!==signature){
            row.select.replaceChildren(new Option("不联动","0"),...groups.map(g=>new Option("联动组 "+g,g)));
            row.select.dataset.groups=signature;
          }
          row.select.value=String(links[key]||0);
        }
        const unsupported=r?.block||{patcher:"需游戏预加载",native:"需原生宿主",error:"文件无法解析"}[r?.kind];
        const reason=on&&active&&report&&!row.environment?loadProblem(key,report,deps.needs,displayName):"";
        const awaiting=!!reason&&waitingForTrust(key,status,reviewGroups);
        if(awaiting)waiting++;else if(reason)failed++;
        const loaded=active&&on&&report&&!reason&&!row.environment;
        if(loaded)count++;
        const partial=row.partial=loaded&&status.startsWith("partial:");
        const unexpected=partial&&partialProblem(status,entryReport[key]);
        const partialText=partial&&(unexpected?status.slice(8).split(" · ")[0]+" · "+unexpected:status.slice(8));
        row.started=loaded&&(status==="started"||partial);
        row.error=!!(reason&&!awaiting||unexpected||r?.kind==="error"||r?.missing?.length||extra(key)&&!r);
        if(row.error)errors++;
        row.row.hidden=!matches(key);
        if(row.row.hidden)continue;
        row.badge.hidden=!row.purpose||category.value==="all"&&!search.value.trim();
        row.detail.textContent=(row.added?"新增 · ":"")+detailText(key,r)+(links[key]?" · 组 "+links[key]:"");
        const effect=key==="bpc"?(mapped.bpc?"已应用 · "+mapped.bpc+" 组骨骼":"当前模型无适用骨链"):
          key==="colliders"?(mapped.colliders?"已绑定 "+mapped.colliders+" 个碰撞体":"当前模型无匹配碰撞体"):"";
        row.title.parentElement.title=[...row.tip,...(on&&active&&entryReport[key]||r?.skipped||[])].join("\n");
        row.state.hidden=extra(key)&&!unsupported&&!on&&!draft.has(key)&&!row.error&&!r?.skipped?.length;
        row.state.dataset.status=reason&&!awaiting||unexpected?"error":loaded?"ok":"";
        row.state.textContent=draft.has(key)!==on?(draft.has(key)?"待启用":"待关闭"):
          row.environment?unsupported:
          !on?(unsupported|| (r?.missing?.length?"缺少依赖 "+r.missing[0]:!r&&extra(key)?"文件已更新或移除，请重新选择":r?.skipped?.length?"可尝试 "+r.entries+" 个入口 · 跳过 "+r.skipped.length+" 个":"已关闭")):
          !active?"切换至 Unity 后加载":!report?"准备中…":reason||
          (partial?"部分启动 "+partialText:
          status==="started"?"入口已启动":status==="library"?"程序集已载入":status==="unused"?"已加载 · 当前未分配原生发链":(effect||"已加载")+" · v"+status);
      }
      const targets=visible(),all=rows.get("all");
      all.title.textContent=(scope==="all"&&category.value==="all"&&!search.value.trim()?"全部插件":"筛选结果")+" · "+targets.length;
      for(const [col,set] of [["now",draft],["default",defaults]]){
        const selectable=targets.filter(k=>!rows.get(k).unavailable||set.has(k));
        const n=selectable.filter(k=>set.has(k)).length;
        all[col].checked=n>0&&n===selectable.length;
        all[col].indeterminate=n>0&&n<selectable.length;all[col].disabled=!selectable.length;
      }
      let empty=items.querySelector(".plugin-empty");
      if(!empty){empty=el("div","没有匹配的插件");empty.className="plugin-empty";items.append(empty);}
      empty.textContent=category.value==="added"&&!recent.size?"本次扫描未发现新增或更新的插件":"没有匹配的插件";
      empty.hidden=!!targets.length;
      get("inventory-title").textContent=scanning?"正在扫描本机插件…":scanError||("本机 "+(records?.length??0)+" 个文件 · 本次 "+draft.size+" · 默认 "+defaults.size+(restricted?" · 其他环境 "+restricted:""));
      get("inventory-title").title="角色 API 与扩展存档共用一个开关";
      for(const b of filters)if(b.dataset.scope==="error"){
        b.textContent=errors?"异常 "+errors:"异常";
        b.title="本次加载失败 "+failed+" 项，其他兼容性或文件问题 "+(errors-failed)+" 项。可在用途菜单查看其他环境的插件。";
      }
      get("native-count").textContent=active&&report?"已载入 "+count+" 项"+(waiting?" · 待确认 "+waiting+" 项":"")+(failed?" · 失败 "+failed+" 项":""):"本次 "+draft.size+" 项";
    }
    restore.onclick=()=>{draft=new Set(defaults);changed();};
    discard.onclick=()=>{note();reset();};
    apply.onclick=async()=>{
      if(busy||!draft)return;
      const at=epoch,refresh=needsReload(),persist=modified();
      busy=true;draw();
      try{
        if(persist)await api.ModelSaveUnityPluginDefaults(game,{enabled:selected(defaults),links,parameters:params,trusted:selected(approved)});
        if(epoch!==at)return;
        savedParams=[...params];saved=new Set(defaults);savedLinks={...links};applied=new Set(draft);
        trusted=new Set(approved);retry=false;
        if(refresh){report=null;showTrust([]);restart();}
        note(persist?(refresh?"已应用并保存默认设置。":"已保存，下次打开角色卡时生效。"):"已应用本次选择。");
      }catch(e){if(at===epoch)note("设置未应用。"+String(e),true);}
      finally{if(at===epoch){busy=false;draw();}}
    };
    function clear(){
      ++epoch;game="";ready=null;draft=null;report=null;busy=false;records=null;
      trusted.clear();approved.clear();retry=false;reviews=[];trust.hidden=true;trustList.replaceChildren();
      companions.hidden=true;companions.open=false;buttons.replaceChildren();
      grid.replaceChildren(items);items.replaceChildren();rows.clear();catalog.clear();deps=coreGraph;
      scanning=false;scanError="";stamp="";checking=false;entryReport={};recent.clear();setScope("all");
      groupList.open=false;search.value="";category.value="all";note();
      get("inventory-title").textContent="本机插件";
      get("plugin-parameters").open=false;get("plugin-parameters").hidden=true;
      get("inventory-refresh").disabled=false;
      apply.disabled=discard.disabled=restore.disabled=true;
    }
    function prepare(edition,cold=false){
      if(ready&&game===edition)return ready;
      clear();game=edition;
      const at=epoch;
      ready=(async()=>{
        const prefs=await api.ModelUnityPluginDefaults(game);
        if(at!==epoch)return;
        trusted=new Set(prefs.trusted||[]);
        savedParams=prefs.parameters?.length===4?[...prefs.parameters]:[...initialParams];
        applied=new Set(prefs.enabled||[]);saved=new Set(applied);savedLinks={...prefs.links};
        resetState();
        build();draw();
        // Cold launch stages the selected DLLs from a fresh scan. Use that
        // inventory for the panel once the host has validated the selection.
        if(!cold||![...applied].some(extra)){
          if(!get("addons").hidden||[...applied,...Object.keys(links)].some(extra))await readInventory();
        }

      })().catch(e=>{if(at===epoch){ready=null;note("无法读取默认设置。"+String(e),true);}throw e;});
      return ready;
    }
    async function readInventory(scan=false,nextStamp="",staged=false){
      if(!game||scanning||!draft)return;
      const at=epoch,button=get("inventory-refresh");
      scanning=button.disabled=true;draw();
      try{
        let snapshot=nextStamp;
        if(!snapshot&&api.ModelUnityPluginStamp){
          try{snapshot=await api.ModelUnityPluginStamp(game);}catch{/* A full scan can still succeed. */}
        }
        if(at!==epoch)return;
        const data=await api.ModelUnityPluginCatalog(game,scan||(!records&&!staged));
        if(at!==epoch)return;
        const previous=records?catalog:null;
        stamp=snapshot;records=data||[];scanError="";
        catalog=new Map();
        for(const r of records){
          const existing=catalog.get(r.key);
          if(existing)existing.aliases=[existing.aliases,r.name,r.file,r.guid].join(" ");
          else catalog.set(r.key,r);
        }
        const added=[...catalog.keys()].filter(k=>extra(k)&&previous&&!previous.has(k));
        if(scan&&report&&applied.size){
          retry=true;
          note("应用更改后会重新检查已启用的组件，更新过的文件需要重新确认。");
        }
        recent=new Set([...recent,...added].filter(k=>catalog.has(k)));
        deps=graph(records);
        build();
        if(added.length)note("发现 "+added.length+" 个文件，可筛选「新增或更新」查看。");
      }catch(e){if(at===epoch)scanError="扫描失败 · "+String(e);}
      finally{if(at===epoch){scanning=button.disabled=false;draw();}}
    }
    async function checkInventory(){
      if(!game||!draft||busy||scanning||checking||get("addons").hidden||get("native-section").hidden||document.hidden)return;
      if(!records)return readInventory();
      if(!api.ModelUnityPluginStamp)return;
      const at=epoch;
      checking=true;
      try{
        const value=await api.ModelUnityPluginStamp(game);
        if(at===epoch&&value&&value!==stamp&&!busy)await readInventory(true,value);
      }catch{/* Keep the last successful inventory during a transient file change. */}
      finally{if(at===epoch)checking=false;}
    }
    const observer=new MutationObserver(checkInventory);
    for(const id of ["addons","native-section"])observer.observe(get(id),{attributes:true,attributeFilter:["hidden"]});
    setInterval(checkInventory,5000);
    get("inventory-refresh").onclick=()=>readInventory(true);
    search.oninput=()=>{items.scrollTop=0;draw();};
    clear();
    return {prepare,clear,sync,parameters:()=>[...savedParams],choices:()=>({enabled:selected(applied),links:savedLinks,trusted:selected(trusted)}),
      report(value,counts,entries,files){
        report=value;mapped=counts||{};entryReport=entries||{};showTrust(files);
        if(draft)draw();
        if(value&&!records&&[...applied].some(extra))void readInventory(false,"",true);
      }};
  };
})();
