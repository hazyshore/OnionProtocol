import {folderFiles,folderVariants,variantName,tintChoices} from "./model-outfit-batch.js";
import {batchRenderer} from "./model-batch-render.js";
import {coverControls,coverSession} from "./model-cover.js";
import {packageProfile} from "./model-materials.js";

const t=(key,args)=>window.onionI18n.t(`model.batch.${key}`,args);
function el(tag,cls="",text=""){
  const node=document.createElement(tag);
  if(cls)node.className=cls;
  if(text)node.textContent=text;
  return node;
}
function button(key,action,cls="share-button"){
  const node=el("button",cls,t(key));
  node.type="button";node.dataset.action=key;node.onclick=action;
  return node;
}
function field(key,control){
  const label=el("label","mb-field");
  label.append(el("span","",t(key)),control);
  return label;
}
function options(list,current){
  const select=el("select");
  for(const [value,text] of list)select.add(new Option(text,value));
  if(current&&list.some(([key])=>key===current))select.value=current;
  return select;
}
const item=values=>({selected:true,state:"",...values});
const describe=g=>window.onionI18n.status(g.label)+" · "+g.name;
const basename=file=>file.name.replace(/\.png$/i,"");
const primary="share-button share-primary";

export async function openOutfitBatch(context){
  const {api,info,active,groups,property,textures,colors,color,valid,files,entries}=context;
  const style=coverControls(()=>{if(!busy)resetResults();});
  const camera=coverSession(style,api,info,context.viewer,()=>context.records(
    [...context.drafts.values()].flatMap(map=>[...map.values()])));
  const renderer=batchRenderer(context,t,camera);
  const outfit=info.trialName||info.outfitNames?.[info.outfit]||info.title;
  const dialog=el("dialog");
  dialog.id="me-batch";dialog.dataset.onionLiteral="";
  dialog.setAttribute("aria-label",t("title"));
  const head=el("header"),close=button("close",finish);
  head.append(el("strong","",t("title")),close);
  const stage=el("div","mb-body"),tabs=el("div","mb-tabs");
  const photo=el("img"),frame=el("div","mb-frame"),target=el("div","mb-target");
  photo.alt=t("cover");photo.hidden=true;frame.append(el("span","",t("cover")),photo);
  const intro=el("div","mb-intro"),material=el("strong","",describe(active)),hint=el("small");
  material.title=material.textContent;
  target.append(material,hint);intro.append(frame,target);
  const controls=el("div","mb-controls"),maps=el("div","mb-mappings");
  const list=el("div","mb-list"),actions=el("div","mb-actions");
  const add=button("add",choose),all=button("all",toggleAll),clear=button("clear",clearRows);
  const file=el("input"),folder=el("input");
  for(const input of [file,folder]){
    input.type="file";input.accept=".png,image/png";input.multiple=true;input.hidden=true;
    input.onchange=()=>{const selected=[...input.files];input.value="";if(selected.length)void load(selected,input===folder);};
  }
  folder.setAttribute("webkitdirectory","");
  actions.append(add,all,clear,file,folder);
  const naming=el("input");naming.value="{outfit}_{name}";naming.maxLength=150;
  const templates=el("div","mb-tokens");
  templates.append(el("small","",t("skip_hint")));
  for(const tag of ["{outfit}","{name}","{index}"]){
    const token=el("button","",tag);token.type="button";
    token.onclick=()=>{naming.setRangeText(tag,naming.selectionStart,naming.selectionEnd,"end");naming.focus();naming.oninput();};
    templates.append(token);
  }
  const folderLine=el("div","mb-path"),dir=button("directory",()=>chooseDirectory().catch(e=>notice(errText(e)))),show=button("show",async()=>{
    try{await api.ShareOpenFolder(directory);}catch(error){notice(errText(error));}
  });
  folderLine.append(dir,show);
  const foot=el("footer"),status=el("p"),progress=el("progress"),bottom=el("div","mb-bottom");
  const run=button("generate",()=>execute(false),primary),retry=button("retry",()=>execute(true)),stop=button("stop",cancel);
  status.setAttribute("role","status");
  progress.hidden=stop.hidden=show.hidden=true;
  bottom.append(retry,stop,run);
  foot.append(status,progress,bottom);
  stage.append(tabs,intro,style.node,controls,maps,actions,list,field("naming",naming),templates,folderLine);
  dialog.append(head,stage,foot);
  const modes=["texture","color","linked"];
  const buttons=modes.map(key=>button(key,()=>switchMode(key),""));
  tabs.append(...buttons);
  const shader=(active.bindings[0].preview||active.source).shader;
  const choices=tintChoices(shader,colors,t("tint"));
  const texture=options(textures,property),tint=options(choices,choices.some(([k])=>k===color)?color:"@tint");
  const sets={texture:[],color:[],linked:[]};
  const mapping=new Map();
  let mode="texture",rows=sets.texture,directory="",busy=false,stopping=false,ended=false,activeRow=null;
  const done=new Promise(resolve=>dialog.addEventListener("close",resolve,{once:true}));
  const notice=text=>{status.textContent=text;status.title=text;};
  const errText=e=>window.onionI18n.status(e?.message||String(e));
  const selected=()=>rows.filter(r=>r.selected);
  const nameOf=r=>variantName(naming.value,r.name,r.index,outfit);
  const stateLabel=r=>r.state?t(r.state):t("preview");
  const current=()=>valid()&&!ended&&!stopping;
  function lock(on){
    busy=on;stage.inert=on;stop.hidden=!on;close.disabled=on;
    if(on){stopping=false;stop.disabled=false;}
    sync();
  }
  function cancel(){
    if(!busy)return;
    stopping=true;stop.disabled=true;notice(t("stopping"));
  }
  function finish(){
    if(busy){cancel();return;}
    ended=true;dialog.close();
  }
  function sync(){
    const chosen=selected();
    run.disabled=busy||!chosen.length;
    run.textContent=t("generate",{count:chosen.length});
    retry.hidden=!chosen.some(r=>r.state==="failed");retry.disabled=busy;
    all.disabled=clear.disabled=!rows.length;
    all.textContent=t(chosen.length&&chosen.length===rows.length?"none":"all");
    show.hidden=!directory;dir.title=directory;
    dir.textContent=directory||t("directory");
    if(!busy)progress.hidden=true;
  }
  function resetResults(){
    for(const r of rows){r.state="";r.error="";r.thumb=null;}
    activeRow=null;photo.hidden=true;
    notice("");renderRows();
  }
  function switchMode(next){
    if(busy||!modes.includes(next))return;
    if(mode!==next){activeRow=null;photo.hidden=true;}
    mode=next;rows=sets[mode];
    buttons.forEach((b,i)=>b.setAttribute("aria-pressed",String(modes[i]===mode)));
    const linked=mode==="linked";
    hint.textContent=t(mode==="color"&&tint.value==="@tint"?"tint_hint":mode+"_hint");material.textContent=linked?outfit:describe(active);
    material.title=material.textContent;
    controls.replaceChildren();maps.hidden=!linked;
    if(!linked)controls.append(field("property",mode==="color"?tint:texture));
    add.textContent=t(mode==="color"?"add_color":linked?"folder":"add");
    notice("");renderRows();
  }
  function toggleAll(){
    const on=rows.some(r=>!r.selected);
    for(const r of rows)r.selected=on;
    renderRows();
  }
  function clearRows(){
    rows.length=0;
    activeRow=null;photo.hidden=true;
    if(mode==="linked"){mapping.clear();maps.replaceChildren();}
    notice("");renderRows();
  }
  function choose(){
    if(mode!=="color"){(mode==="linked"?folder:file).click();return;}
    const hex=["#ef94ad","#89bdff","#78d8be"][rows.length]??"#ffffff";
    rows.push(item({hex,name:hex.slice(1)}));renderRows();list.scrollTop=list.scrollHeight;
  }
  function renderRows(){
    list.replaceChildren();
    if(!rows.length)list.append(el("div","mb-empty",t(mode==="color"?"palette":"drop")));
    for(const [index,row] of rows.entries()){
      row.index=index;
      const line=el("div","mb-item"),check=el("input"),label=el("input"),details=el("div","mb-name");
      const subtitle=el("small"),preview=button("preview",()=>previewOne(row)),remove=el("button","mb-delete","×");
      line.dataset.active=String(row===activeRow);
      check.type="checkbox";check.checked=row.selected;check.setAttribute("aria-label",t("select"));
      check.onchange=()=>{row.selected=check.checked;sync();};
      label.value=row.name;label.maxLength=150;label.setAttribute("aria-label",t("name"));
      label.title=row.file?.name||row.name;
      const update=()=>{
        subtitle.textContent=row.error||nameOf(row)||t("invalid_name");
        subtitle.title=subtitle.textContent;
        line.dataset.state=row.state;
        preview.textContent=stateLabel(row);
      };
      row.update=update;row.line=line;
      function updateName(){row.name=label.value;row.state=row.error="";update();sync();}
      label.oninput=updateName;
      remove.type="button";remove.title=t("remove");remove.setAttribute("aria-label",remove.title);
      remove.onclick=()=>{rows.splice(rows.indexOf(row),1);renderRows();};
      line.append(check);
      if(row.thumb)line.append(row.thumb);
      if(row.hex){
        const paint=el("input");paint.type="color";paint.value=row.hex;
        paint.setAttribute("aria-label",t("color"));
        paint.oninput=()=>{
          if(label.value===row.hex.slice(1))label.value=paint.value.slice(1);
          row.hex=paint.value;updateName();
        };
        paint.onchange=()=>{row.thumb?.remove();row.thumb=null;void previewOne(row);};
        line.append(paint);
      }
      details.append(label,subtitle);line.append(details,preview,remove);
      update();list.append(line);
    }
    sync();
  }
  function buildMapping(keys){
    maps.replaceChildren();mapping.clear();
    const index=groups.indexOf(active);
    const labels=[["",t("ignore")],...groups.map((g,i)=>[String(i),describe(g)])];
    let first=true;
    for(const [key,filename] of keys){
      const row=el("div","mb-map"),name=el("strong","",filename);
      name.title=filename;
      const group=options(labels,first?String(index):""),slot=el("select");
      group.setAttribute("aria-label",filename);slot.setAttribute("aria-label",t("property"));
      const update=()=>{
        const g=group.value===""?null:groups[+group.value];
        slot.replaceChildren();slot.disabled=!g;
        if(!g)return;
        const source=g.bindings[0].preview||g.source;
        const profile=packageProfile(source.shader,info.game,info.kkltVersion);
        const props=new Set(["_MainTex",...(source.textures||[]).map(m=>m.property),...profile?.textures||[]]);
        for(const prop of profile?.cubemaps||[])props.delete(prop);
        for(const [value,text] of g===active?textures:[...props].map(k=>[k,k]))slot.add(new Option(text,value));
        if(g===active&&property)slot.value=property;
        if(!slot.value)slot.selectedIndex=0;
      };
      update();first=false;
      group.onchange=()=>{update();resetResults();};slot.onchange=resetResults;
      row.append(name,group,slot);maps.append(row);mapping.set(key,{group,slot});
    }
  }
  function recipe(row){
    if(mode==="color")return [{group:active,property:tint.value,hex:row.hex}];
    if(mode==="texture")return [{group:active,property:texture.value,file:row.file}];
    const maps=[];
    for(const [key,{group,slot}] of mapping){
      if(group.value==="")continue;
      const file=row.files.get(key);
      if(!file)throw Error(t("missing",{name:key}));
      maps.push({group:groups[+group.value],property:slot.value,file});
    }
    if(!maps.length)throw Error(t("mapping"));
    return maps;
  }
  async function load(input,linked){
    try{
      if(linked){
        const data=folderVariants(input);
        if(!data.rows.length)throw Error(t("no_png"));
        sets.linked=data.rows.map(item);buildMapping(data.keys);
      }else{
        if(!input.length)throw Error(t("no_png"));
        for(const file of input)sets.texture.push(item({file,name:basename(file)}));
      }
      switchMode(linked?"linked":"texture");
      if(!linked)await previewOne(rows[rows.length-input.length]);
    }catch(error){notice(error.message==="duplicate"?t("duplicate"):errText(error));}
  }
  async function importDrop(files,entries){
    const linked=entries.some(e=>e.isDirectory);
    if(!linked)return load(files,false);
    lock(true);
    try{
      const input=await folderFiles(entries,current);
      if(current()){lock(false);await load(input,true);}
    }catch(error){notice(errText(error));}
    finally{lock(false);}
  }
  async function chooseDirectory(){
    const path=await api.ShareChooseFolder(t("directory"));
    if(!path||ended||!valid())return false;
    if(directory!==path){directory=path;resetResults();}
    return true;
  }
  function mark(row,state,error=""){
    row.state=state;row.error=error;row.update();
  }
  async function render(row,save){
    const thumb=el("canvas","mb-thumb");
    thumb.width=60;thumb.height=80;
    const result=await renderer.render(recipe(row),save,thumb);
    if(!current())return;
    row.thumb?.remove();row.thumb=thumb;
    row.line.firstChild.after(thumb);
    activeRow?.line?.removeAttribute("data-active");activeRow=row;row.line.dataset.active="true";
    photo.src="data:image/png;base64,"+result.cover;photo.hidden=false;
    if(!save)return;
    const written=await api.ModelExportVariant(info.id,directory,nameOf(row),result.cover,result.changes);
    mark(row,written.verified?"saved":"skipped");
  }
  async function previewOne(row){
    if(busy)return;
    lock(true);notice(window.onionI18n.t("model.cover.wait"));
    try{
      await render(row,false);
      if(stopping)await renderer.restore();
      else {notice("");if(row.state==="failed")mark(row,"");}
    }
    catch(error){mark(row,"failed",errText(error));notice(row.error);}
    finally{lock(false);}
  }
  async function execute(onlyFailed){
    if(busy)return;
    const jobs=selected().filter(r=>!onlyFailed||r.state==="failed");
    if(!jobs.length)return;
    const names=new Set();
    for(const row of jobs){
      const key=nameOf(row).toLowerCase();
      if(!key||names.has(key)){notice(t("invalid_name"));return;}
      names.add(key);
    }
    try{if(!directory&&!await chooseDirectory())return;}
    catch(error){notice(errText(error));return;}
    lock(true);progress.hidden=false;progress.max=jobs.length;progress.value=0;
    let saved=0,skipped=0,failed=0;
    try{
      for(const row of jobs){
        if(!current())break;
        mark(row,"");
        notice(t("working",{n:progress.value+1,total:jobs.length,name:row.name}));
        row.line.scrollIntoView({block:"nearest"});
        try{
          await render(row,true);
          if(row.state==="saved")saved++;
          else if(row.state==="skipped")skipped++;
        }catch(error){mark(row,"failed",errText(error));failed++;}
        if(!current())break;
        progress.value++;
      }
      notice((stopping?t("cancelled")+" · ":"")+t("result",{saved,skipped,failed}));
    }finally{
      try{await renderer.restore();}catch(error){notice(errText(error));}
      lock(false);
    }
  }
  naming.oninput=()=>{for(const r of rows){r.state=r.error="";r.update();}notice("");sync();};
  texture.onchange=resetResults;
  tint.onchange=()=>{hint.textContent=t(tint.value==="@tint"?"tint_hint":"color_hint");resetResults();};
  dialog.oncancel=e=>{e.preventDefault();finish();};
  dialog.ondragover=e=>{
    if(e.dataTransfer.types.includes("Files")){e.preventDefault();e.stopPropagation();e.dataTransfer.dropEffect="copy";dialog.classList.add("mb-hover");}
  };
  dialog.ondragleave=e=>{if(!dialog.contains(e.relatedTarget))dialog.classList.remove("mb-hover");};
  dialog.ondrop=e=>{
    e.preventDefault();e.stopPropagation();dialog.classList.remove("mb-hover");
    if(busy)return;
    const entries=[...e.dataTransfer.items].map(i=>i.webkitGetAsEntry?.()).filter(Boolean);
    void importDrop([...e.dataTransfer.files],entries);
  };
  document.body.append(dialog);
  try{
    switchMode(mode);dialog.showModal();
    if(files.length||entries.length)await importDrop(files,entries);
    await done;
  }finally{
    dialog.remove();
    try{await renderer.restore();}finally{await camera.dispose();}
  }
}
