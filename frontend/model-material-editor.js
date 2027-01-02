import {previewMaterial,shaderFamily,hasTextureOverride,textureID,packageProfile} from "./model-materials.js";
import {objectInspector} from "./model-object-editor.js";
import {accessoryLink} from "./model-slot-material.js";
import {inspectorPanel} from "./model-inspector.js";
import {colorDialog,textureDialog,paintChip} from "./model-material-dialogs.js";
import {shaderProfiles} from "./model-shader-profiles.js";
import {azNames} from "./model-az-profiles.js";
import {kkltNamesFor} from "./model-kklt-profiles.js";
const get=id=>document.getElementById("me-"+id);
const colorNames={_Color:"主色",_Color2:"副色",_Color3:"第三色",_ShadowColor:"阴影色",_shadowcolor:"阴影色",_LineColor:"描边色",_EmissionColor:"发光色",_SpecularColor:"高光色",_RimColor:"边缘光"};
const floatNames={_ShadowExtend:"阴影范围",_ShadowPower:"阴影强度",_rimpower:"边缘光",_LineWidthS:"描边宽度",_Metallic:"金属度",_Glossiness:"光泽",_Smoothness:"光滑度",_SpecularPower:"高光强度",_Emission:"发光强度",_Cutoff:"透明裁切",_NormalScale:"法线强度",_BumpScale:"凹凸强度",_DetailNormalMapScale:"细节法线强度",_DetailMaskScale:"细节遮罩强度",_DetailRLineR:"细节红通道",_DetailBLineG:"细节蓝通道",_linetexon:"材质线条",_linewidth:"原生描边宽度",_outline:"原生描边",_ShadowExtendAnother:"第二层阴影范围"};
const mapNames={_MainTex:"主贴图",_BaseMap:"基础贴图",_NormalMap:"法线",_NormalMapDetail:"细节法线",_BumpMap:"凹凸",_DetailMask:"细节遮罩",_LineMask:"线条遮罩",_AnotherRamp:"第二层明暗渐变",_RampG:"明暗渐变",_ColorMask:"分色遮罩",_HairGloss:"发丝高光",_EmissionMap:"发光贴图",_MatCap:"材质捕捉"};
const label=(names,key)=>names[key]?names[key]+" · "+key:key;
const same=(a,b)=>a.length===b.length&&a.every((v,i)=>v===b[i]);
const hex=rgba=>"#"+rgba.slice(0,3).map(x=>Math.round(Math.min(1,Math.max(0,x))*255).toString(16).padStart(2,"0")).join("");
const round=x=>Number(x.toFixed(5));
const option=(node,key,text)=>node.append(new Option(text,key));
// Put the original and common replacements in the first screenful. The
// browser filters datalist suggestions by the entire current shader name.
export function shaderChoices(original,cardNames,game,version) {
  const choices=new Map(),seen=new Set();
  function add(group,name){
    if(!name||seen.has(name))return;
    seen.add(name);
    if(!choices.has(group))choices.set(group,[]);
    choices.get(group).push(name);
  }
  add("",original);
  for(const name of ["KKUTS","KKUSS","KKUTSalpha","KKUSSalpha"])add("常用",name);
  // Keep the current assignment available for undo, but list the other
  // KKLT shaders only in the verified edition's group.
  for(const name of cardNames)if(!name?.startsWith("KKLT/"))add("卡内着色器",name);
  for(const name of [...shaderProfiles.keys(),...azNames,...(game==="kks"?[]:kkltNamesFor(version)),"Standard","Unlit/Texture"])
    add(name.startsWith("Shader Forge/")?"Shader Forge":shaderFamily(name,game,version),name);
  return choices;
}
const encode=file=>new Promise((resolve,reject)=>{
  const reader=new FileReader();
  reader.onerror=()=>reject(Error("无法读取贴图"));
  reader.onload=()=>resolve(reader.result.split(",")[1]);
  reader.readAsDataURL(file);
});

// Match the desktop picker's PNG boundary check. A character or coordinate
// card also decodes as an image, but carries private data after the first IEND.
export function materialPNGError(data){
  const invalid="model.me_drop_invalid",h=new DataView(data);
  if(h.byteLength<33||h.getUint32(0)!==0x89504e47||h.getUint32(4)!==0x0d0a1a0a||
     h.getUint32(8)!==13||h.getUint32(12)!==0x49484452)return invalid;
  const w=h.getUint32(16),height=h.getUint32(20);
  if(!w||!height)return invalid;
  if(w>8192||height>8192||w*height>32*1024*1024)return "model.me_drop_dimensions";
  for(let offset=8;offset+12<=h.byteLength;){
    const size=h.getUint32(offset),end=offset+size+12;
    if(h.getUint32(offset+4)===0x49454e44)return size===0&&end===h.byteLength?null:invalid;
    offset=end;
  }
  return invalid;
}

export function openMaterialEditor(viewer,info,path,useEdits,sculpt,carry,resume) {
  const session=viewer.materialSession,{groups,objects,apply}=session;
  const targetFor=key=>groups.get(key)||objects.get(key);
  const undo=[],redo=[],custom=new Map();
  let clipboard=null,object=null,outlineHidden=false;
  get("advanced").open=get("structure").open=false;get("field").value="";
  const api=window.onionDesktopApp, drafts=new Map(), pending=new Set(), errors=new Map();
  const selector=get("material");
  let active,fieldSource,disposed=false,saving=false,revision=0,saved=0,reading=false,comparing=false;
  const unsupportedTrial=!!info.trialName&&!info.editableTrial;
  const readonly=!useEdits || unsupportedTrial || !groups.size;
  get("info").textContent=!groups.size?"没有可编辑材质":unsupportedTrial?"该服装卡的槽位数据不完整，仅支持试穿。":
    !useEdits?"请先在「衣装」开启「应用卡内材质」。":info.editableTrial?
    "另存时保留当前试穿搭配，原角色卡和服装卡不变。":"另存为新卡。发型与身体材质由各套衣装共享。";
  get("tools").hidden=get("footer").hidden=readonly;
  get("scroll").scrollTop=0;
  get("query").value="";
  get("status").textContent="";
  const status=text=>{if (!disposed) get("status").textContent=text;};
  const delta=(kind,property="")=>drafts.get(active.key)?.get(kind+property);
  const all=()=>[...drafts.values()].flatMap(m=>[...m.values()]);
  const dirty=()=>drafts.size>0 && revision!==saved;
  const locked=()=>saving||reading||comparing;
  const canSaveMaterials=()=>!!drafts.size&&!locked()&&!pending.size&&!errors.size;
  const panel=document.getElementById("model-material"),page=document.getElementById("model-page");
  const accessorySlot=()=>object?.object===2?object.slot:!object&&active?.object===2?active.slot:null;
  function outline(){
    const visible=!batching&&page.dataset.panel==="material"&&!panel.hidden&&!panel.hasAttribute("data-unbound-slot");
    session.outline(!disposed&&!outlineHidden&&!comparing&&visible&&!page.hidden&&!page.hasAttribute("data-clean")&&
      object&&!object.dormant&&!object.hidden?object:null);
  }
  let batching=false;
  const watch=new MutationObserver(()=>{
    if(page.hidden||panel.hidden||page.dataset.panel!=="material")popup?.close();
    outline();
  });
  watch.observe(page,{attributes:true,attributeFilter:["data-panel","data-clean","hidden"]});
  watch.observe(panel,{attributes:true,attributeFilter:["hidden"]});
  const inspector=objectInspector(session,readonly,{
    read:(target,i)=>drafts.get(target.key)?.get("renderer"+i)?.value[0]??target.defaults[i],
    write(target,i,value){
      const original=target.defaults[i];
      change("renderer",String(i),value===original?null:{value:[value],original:[original]},target);
    },
    focus(target,key,keepPosition){
      object=target;
      outlineHidden=false;
      if(keepPosition)outline();
      else if(!readonly)filter(key);
      else refresh();
      sculpt?.fromMaterial(target?.object===2?target.slot:null,keepPosition);
    }
  });
  const baseFor=(kind,key)=>kind==="float"?[fieldSource.floats?.[key]??0]:fieldSource.colors?.[key]||[1,1,1,1];
  let popup;
  function trackPopup(dialog){
    popup=dialog;
    dialog.addEventListener("close",()=>{if(popup===dialog)popup=null;},{once:true});
  }
  function pickColor(anchor,key,label){
    const original=baseFor("color",key);
    const current=()=>delta("color",key)?.value??original;
    trackPopup(colorDialog(anchor,label,current(),hex,value=>{
      if(same(value,current()))return;
      change("color",key,same(original,value)?null:{value,original});
      if(get("color").value===key)showColor(value);
    }));
  }
  function viewTexture(anchor,key,label){
    const edit=delta("texture",key),file=edit?.file,id=textureID(textureBase(key),edit);
    const uv={bindings:active.bindings,meshes:object?.meshes,transform:textureValues(key),
      save:async blob=>api.ModelExportMaterialUV(info.id,await encode(blob))};
    if(viewer.uvPicking)uv.locate=(point,w,h)=>viewer.markUV(uv,point,w,h);
    trackPopup(textureDialog(anchor,label,async()=>{
      if(file)return file;
      const header=await session.texture(id);
      uv.wrapU=header?.wrapU;uv.wrapV=header?.wrapV;
      return header?.original();
    },uv));
  }
  const details=inspectorPanel({
    pickColor,viewTexture,paintChip,
    edited:delta,texture:session.texture,hex,status,copy:parameters,paste:pasteParameters,
    uv:textureValues,setUV,replace:replacePNG,exportPNG,removeTexture,syncRemove,textureID,
    control:key=>packageProfile(fieldSource?.shader,info.game,info.kkltVersion)?.controls?.[key],
    range:key=>packageProfile(fieldSource?.shader,info.game,info.kkltVersion)?.ranges[key],
    value:(kind,key)=>delta(kind,key)?.value??baseFor(kind,key),
    set(kind,key,value){
      const original=baseFor(kind,key);
      change(kind,key,same(original,value)?null:{value,original});
      if(kind==="color"&&get(kind).value===key)showColor(value);
      if(kind==="float"&&get(kind).value===key)showFloat();
    },
    reset(kind,key){change(kind,key,null);loadFields();},
    resetGroup(rows){
      const map=new Map(drafts.get(active.key));
      const images=[];
      for(const {kind,key} of rows){
        const old=map.get(kind+key);
        if(old?.bitmap)images.push(old.bitmap);
        map.delete(kind+key);
      }
      commit(active,map);
      if(images.length){undo.length=0;for(const img of images)img.close();}
      loadFields();
    }
  });
  function refresh(syncDetails=true) {
    if (disposed) return;
    window.onionDrafts?.set("materials",dirty());
    const n=all().length;
    get("count").textContent=n?(dirty()?n+" 项改动":n+" 项已另存"):groups.size+" 个材质";
    get("history").hidden=readonly&&!sculpt?.available();
    get("objects").inert=get("tree").inert=locked();
    get("add-object").disabled=locked()||!!pending.size||!!sculpt?.busy()||!sculpt?.available();
    get("clear").disabled=locked();
    get("undo").disabled=locked()||!undo.length;
    get("redo").disabled=locked()||!redo.length;
    get("revert").disabled=!active||!drafts.has(active.key);
    get("paste-values").disabled=!clipboard;
    inspector.refresh();
    outline();
    if(active&&syncDetails)details.sync();
    get("compare").hidden=readonly;
    get("compare").disabled=!n||saving||reading;
    get("compare").textContent=comparing?"返回编辑":"对比原材质";
    get("compare").setAttribute("aria-pressed",String(comparing));
    get("save").disabled=!canSaveMaterials();
    get("batch-open").hidden=readonly||!sculpt?.available()||!eligible(active);
    get("batch-open").disabled=locked()||!!pending.size||!!errors.size;
    get("footer").hidden=readonly&&!sculpt?.available();
    sculpt?.syncMaterials();
    get("reset").disabled=!n||saving||reading||comparing;
    get("tools").inert=saving||reading||comparing;
    for (const kind of ["color","float","texture","shader"]) {
      const changed=active&&delta(kind,kind==="shader"?"":get(kind).value);
      const button=get(kind+"-reset");
      button.disabled=!changed;
      button.closest("section").toggleAttribute("data-edited",!!changed);
      if (kind!=="shader") for (const opt of get(kind).options) {
        const edited=active&&delta(kind,opt.value);
        const title=(edited?"● ":"")+opt.dataset.title;
        if (opt.textContent!==title) opt.textContent=title;
      }
    }
    for (const item of selector.options) {
      const g=groups.get(item.value);
      if (g) {
        const title=(drafts.has(g.key)?"● ":"")+g.label+" · "+g.name;
        if (item.textContent!==title) item.textContent=title;
      }
    }
  }
  function update(g) {
    if(!g)return;
    const rows=comparing?[]:[...(drafts.get(g.key)?.values()||[])];
    if(g.meshes){
      const enabled=rows.find(c=>c.property==="0")?.value[0]??g.defaults[0];
      session.visibility(g,!enabled);
      return;
    }
    const task=apply(g,rows.filter(r=>r.kind!=="rename"&&r.kind!=="copy"));
    const version=g.revision;
    pending.add(task);
    task.then(()=>{
      if (g.revision===version) {
        errors.delete(g.key);
        if (!disposed && active===g) showTextureStatus();
      }
    },e=>{
      if (g.revision===version) {
        errors.set(g.key,String(e));
        status("预览失败，请还原该材质 · "+e);
      }
    }).finally(()=>{pending.delete(task);refresh();});
  }
  function commit(g,map,field=""){
    const before=drafts.get(g.key)||new Map();
    const now=performance.now(),last=undo.at(-1);
    sculpt?.materialEdited();
    // Group a slider gesture, but never coalesce across an explicit save.
    if(field&&last?.g===g&&field===last.field&&now-last.time<400&&revision!==saved&&!redo.length&&last.time>=(sculpt?.lastEdit()??0)){
      last.after=map;last.time=last.stamp=now;
    }else undo.push({g,before,after:map,field,time:now,stamp:now});
    if(undo.length>80)undo.shift();
    redo.length=0;
    setDraft(g,map);
  }
  function setDraft(g,map){
    if(map.size)drafts.set(g.key,map);else drafts.delete(g.key);
    revision++;status("");update(g);refresh();
  }
  function replay(from,to,side){
    if(locked()||!from.length)return;
    const item=from.pop();
    to.push(item);item.time=-Infinity;item.stamp=performance.now();
    setDraft(item.g,item[side]);
    if(item.g===active)select(true);
  }
  get("undo").onclick=()=>sculpt?.available()?sculpt.travel(false):replay(undo,redo,"before");
  get("redo").onclick=()=>sculpt?.available()?sculpt.travel(true):replay(redo,undo,"after");
  function change(kind,property,record,g=active,keepImage=false){
    const map=new Map(drafts.get(g.key));
    const key=kind+property,previous=map.get(key);
    if(!record&&!previous)return;
    if(record)map.set(key,{object:g.object,slot:g.slot,name:g.name,kind,property,...record});
    else map.delete(key);
    commit(g,map,kind==="color"||kind==="float"?key:"");
    // Removal is undoable. A new upload still bounds image history.
    if(!keepImage&&previous?.bitmap!==record?.bitmap){
      undo.length=0;previous?.bitmap?.close();refresh();
    }
  }
  function vectorFields(id,names,handler) {
    const node=get(id);
    node.replaceChildren();
    return names.map((name,i)=>{
      const wrapper=document.createElement("label"), input=document.createElement("input");
      input.type="number";input.step="any";input.min="-1000000";input.max="1000000";
      input.oninput=()=>{if (Number.isFinite(input.valueAsNumber)&&input.validity.valid) handler(i,input.valueAsNumber);};
      input.onchange=()=>{if (!input.value||!input.validity.valid) loadFields();};
      wrapper.append(name,input);node.append(wrapper);
      return input;
    });
  }
  const colorBase=()=>fieldSource.colors?.[get("color").value]||[1,1,1,1];
  const currentColor=()=>delta("color",get("color").value)?.value||colorBase();
  const rgba=vectorFields("rgba",["R","G","B","A"],(i,n)=>{
    const value=[...currentColor()];value[i]=n;setColor(value,i);
  });
  function showColor(value,skip=-1) {
    get("hex").value=hex(value);
    paintChip(get("picker"),value);
    rgba.forEach((field,i)=>{if (skip!==i) field.value=round(value[i]);});
  }
  function setColor(value,skip) {
    const original=colorBase();
    change("color",get("color").value,same(original,value)?null:{value,original});
    showColor(value,skip);
  }
  const pick=text=>{
    if (!/^#?[0-9a-f]{6}$/i.test(text)) return showColor(currentColor());
    const rgb=text.replace("#","").match(/../g).map(x=>parseInt(x,16)/255);
    setColor([...rgb,currentColor()[3]]);
  };
  get("picker").onclick=e=>pickColor(e.currentTarget,get("color").value,get("color").selectedOptions[0].text);
  get("hex").onchange=e=>pick(e.target.value.trim());
  get("color").onchange=()=>{showColor(currentColor());refresh();};

  function showFloat() {
    const key=get("float").value;
    const value=delta("float",key)?.value[0]??fieldSource.floats?.[key]??0;
    const bar=get("slider");
    const profile=packageProfile(fieldSource.shader,info.game,info.kkltVersion);
    const range=profile?.ranges[key];
    bar.min=Math.min(range?.[0]??0,value);
    bar.max=Math.max(range?.[1]??(/Power|Scale|Emission|Width|rimpower/.test(key)?2:1),value);
    bar.step=profile?.controls?.[key]&&Number.isInteger(value)?"1":"any";
    bar.value=value;get("number").value=round(value);
  }
  function number(value) {
    if (!Number.isFinite(value) || Math.abs(value)>1e6) return;
    const property=get("float").value, base=fieldSource.floats?.[property]??0;
    change("float",property,value===base?null:{value:[value],original:[base]});
  }
  get("float").onchange=()=>{showFloat();refresh(false);};
  get("slider").oninput=e=>{const n=round(e.target.valueAsNumber);get("number").value=n;number(n);};
  get("number").oninput=e=>{number(e.target.valueAsNumber);get("slider").value=e.target.value;};
  get("number").onchange=showFloat;

  function textureBase(key=get("texture").value) {
    return active.source.textures.find(t=>t.property===key);
  }
  function syncRemove(button,key){
    const edit=delta("texture",key);
    button.disabled=!!edit?.removeTexture||(!edit?.file&&!hasTextureOverride(textureBase(key)));
    button.title=button.disabled?"没有可移除的自定义贴图":"移除自定义贴图，恢复游戏或 Mod 原图，保留缩放和偏移";
  }
  function removeTexture(key){
    if(locked()||disposed||!key)return;
    const source=textureBase(key),edit=delta("texture",key);
    if(edit?.removeTexture||(!edit?.file&&!hasTextureOverride(source)))return;
    get("texture").value=key;
    textureChange(key,{bitmap:undefined,file:undefined,removeTexture:hasTextureOverride(source)},true);
    showTexture();
    status("已移除自定义贴图，保留原有缩放和偏移。");
  }
  function textureChange(property,extra,keepImage=false) {
    const source=textureBase(property);
    const patch={...delta("texture",property),...extra};
    patch.scaleOriginal=source?.scale||[1,1];
    patch.offsetOriginal=source?.offset||[0,0];
    if (patch.scale && same(patch.scale,patch.scaleOriginal)) delete patch.scale;
    if (patch.offset && same(patch.offset,patch.offsetOriginal)) delete patch.offset;
    change("texture",property,patch.file||patch.scale||patch.offset||patch.removeTexture?patch:null,active,keepImage);
  }
  function textureValues(key){
    const edit=delta("texture",key),source=textureBase(key);
    return [...(edit?.scale||source?.scale||[1,1]),...(edit?.offset||source?.offset||[0,0])];
  }
  function setUV(key,i,n){
    const values=textureValues(key);values[i]=n;
    textureChange(key,i<2?{scale:values.slice(0,2)}:{offset:values.slice(2)});
    if(key===get("texture").value&&document.activeElement!==uv[i])uv[i].value=round(n);
  }
  const uv=vectorFields("uv",["缩放 X","缩放 Y","偏移 X","偏移 Y"],(i,n)=>setUV(get("texture").value,i,n));
  function showTextureStatus() {
    const key=get("texture").value;
    const {mesh,index}=active.bindings[0];
    const slot=mesh.material[index].userData.textureSlots?.get(key);
    const edit=comparing?null:delta("texture",key),file=edit?.file,id=textureID(textureBase(),edit);
    const mapped=packageProfile(fieldSource?.shader,info.game,info.kkltVersion)?.textures.includes(key);
    const status=mapped&&(file||id)?shaderFamily(fieldSource.shader,info.game,info.kkltVersion)+" 贴图已指定":slot?.status || (id||file?"当前预览未使用":"未绑定贴图");
    const dimensions=slot?.width?" · "+slot.width+" × "+slot.height:"";
    get("size").textContent=(file?file.name+" · ":"")+status+dimensions;
  }
  let thumbnailRequest=0;
  function showTexture() {
    const key=get("texture").value, source=textureBase(), edit=delta("texture",key);
    const values=textureValues(key);
    uv.forEach((input,i)=>input.value=round(values[i]));
    const mat=active.bindings[0].initial;
    const fallback=!edit?.removeTexture&&(["_MainTex","_BaseMap"].includes(key)?mat.map?.image:["_NormalMap","_BumpMap"].includes(key)?mat.normalMap?.image:null);
    const id=textureID(source,edit);
    get("export").disabled=!edit?.file&&!id;
    syncRemove(get("remove"),key);
    const canvas=get("preview");
    const ticket=++thumbnailRequest;
    get("view-map").hidden=true;
    // The detailed inspector has its own visible thumbnails. Only decode
    // this second copy when the raw shader fields are actually in use.
    if(!get("raw").open||get("settings").hidden)return;
    function paint(bitmap){
      if(disposed||ticket!==thumbnailRequest)return;
      get("view-map").hidden=false;
      get("view-map").disabled=get("export").disabled;
      canvas.width=96;
      const ctx=canvas.getContext("2d"), r=96/Math.max(bitmap.width,bitmap.height);
      ctx.translate(48,48);ctx.scale(r,-r);
      ctx.drawImage(bitmap,-bitmap.width/2,-bitmap.height/2);
    }
    if(edit?.bitmap)paint(edit.bitmap);
    else if(id||fallback)Promise.resolve(session.texture(id)).then(async header=>{
      if(disposed||ticket!==thumbnailRequest)return;
      const image=header||fallback;
      if(!image?.thumbnail){if(image)paint(image);return;}
      const bitmap=await image.thumbnail();
      try{paint(bitmap);}finally{bitmap.close();}
    }).catch(()=>{if(!disposed&&ticket===thumbnailRequest)get("size").textContent="无法读取缩略图";});
    showTextureStatus();
  }
  get("texture").onchange=()=>{showTexture();refresh(false);};
  get("view-map").onclick=e=>viewTexture(e.currentTarget,get("texture").value,get("texture").selectedOptions[0].text);
  async function replacePNG(key,files){
    if(locked()||disposed||readonly||!active||!key||sculpt?.busy())return;
    if(!files&&!api?.ModelChooseMaterialPNG){
      get("texture").value=key;
      get("file").click();
      return;
    }
    const target=active;
    const warn=code=>{if(!disposed&&active===target)window.onionI18n.bind(get("status"),code);};
    if(files&&files.length!==1)return warn("model.me_drop_single");
    reading=true;refresh();
    try{
      const used=all().reduce((n,d)=>n+(d.file?.size||0),0)-(delta("texture",key)?.file?.size||0);
      const limit=Math.min(16*1024*1024,48*1024*1024-used);
      let name,data;
      if(files){
        const source=files[0];
        if(source.size>limit)return warn("model.me_drop_limit");
        name=source.name;
        data=await source.arrayBuffer();
      }else{
        const selected=await api.ModelChooseMaterialPNG(info.id);
        if(!selected?.data||disposed||active!==target)return;
        name=selected.name;
        data=(Uint8Array.fromBase64?Uint8Array.fromBase64(selected.data):Uint8Array.from(atob(selected.data),c=>c.charCodeAt(0))).buffer;
      }
      if(data.byteLength>limit)return warn("model.me_drop_limit");
      const error=materialPNGError(data);
      if(error)return warn(error);
      // Preserve the validated bytes if the source is overwritten before export.
      const file=new File([data],name,{type:"image/png"});
      const bitmap=await createImageBitmap(file,{imageOrientation:"flipY",premultiplyAlpha:"none",colorSpaceConversion:"none"});
      if(disposed||active!==target){bitmap.close();return;}
      get("texture").value=key;
      textureChange(key,{bitmap,file,removeTexture:false});showTexture();
    }catch(error){
      if(error?.name==="InvalidStateError"||error?.name==="NotReadableError")warn("model.me_drop_invalid");
      else status(String(error));
    }
    finally{reading=false;refresh();}
  }
  get("replace").onclick=()=>replacePNG(get("texture").value);
  get("export").onclick=()=>exportPNG(get("texture").value);
  async function exportPNG(key){
    const file=delta("texture",key)?.file;
    const id=textureID(textureBase(key),delta("texture",key));
    reading=true;refresh();
    try{
      const bytes=file||await (await session.texture(id))?.original();
      if(!bytes)throw Error("没有可用的 PNG 原图");
      if(await api.ModelExportMaterialPNG(info.id,await encode(bytes)))status("已导出原尺寸贴图。");
    }catch(e){status(String(e));}
    finally{reading=false;refresh();}
  }
  get("file").onchange=e=>{
    const file=e.target.files[0];e.target.value="";
    if(file)void replacePNG(get("texture").value,[file]);
  };
  get("remove").onclick=()=>removeTexture(get("texture").value);
  const shaderSelect=get("shader"),manual=get("shader-name");
  const cardShaders=new Set([...groups.values()].map(g=>g.source.shader));
  function loadShaders(){
    const list=document.createDocumentFragment();
    for(const [label,names] of shaderChoices(active.source.shader,cardShaders,info.game,info.kkltVersion)){
      const group=label?document.createElement("optgroup"):list;
      if(label){group.label=label==="KKLT"&&info.kkltVersion?"KKLT "+info.kkltVersion:label;list.append(group);}
      for(const name of names)option(group,name,name);
    }
    shaderSelect.replaceChildren(list);
    manual.value="";
    get("shader-manual").open=false;
  }
  function showShader() {
    const edit=delta("shader");
    const name=edit?.shader??active.source.shader??"";
    shaderSelect.value=name;
    if(name&&shaderSelect.value!==name){
      option(shaderSelect,name,name);
      shaderSelect.value=name;
    }
    get("queue").value=edit?.queue??fieldSource.queue??-1;
  }
  function setShader(shader,queue=delta("shader")?.queue){
    const shaderOriginal=active.source.shader||"",queueOriginal=active.source.queue??-1;
    if (queue!=null&&(!Number.isInteger(queue)||queue< -1||queue>5000)) {showShader();return;}
    const patch={shaderOriginal,queueOriginal};
    if (shader && shader!==shaderOriginal) patch.shader=shader;
    if (queue!=null&&(patch.shader||queue!==queueOriginal)) patch.queue=queue;
    change("shader","",patch.shader||patch.queue!=null?patch:null);
    select(true);
  }
  shaderSelect.onchange=()=>setShader(shaderSelect.value);
  get("queue").onchange=()=>setShader(shaderSelect.value,get("queue").valueAsNumber);
  get("shader-use").onclick=()=>{
    const name=manual.value.trim();
    if(!name){manual.focus();return;}
    setShader(name);
    manual.value="";
    get("shader-manual").open=false;
    shaderSelect.focus();
  };
  manual.onkeydown=e=>{
    if(e.key==="Enter"&&!e.isComposing){e.preventDefault();get("shader-use").click();}
  };
  function loadFields() {
    showColor(currentColor());
    if (get("float").value) showFloat();
    showTexture();showShader();
    refresh(false);
  }
  const originalKeywords=()=>new Set(String(active.source.keywords||"").split(/\s+/).filter(k=>/^_[a-zA-Z0-9_]{1,80}$/.test(k)));
  function advanced(){
    const keys=originalKeywords(),box=get("keywords");
    box.replaceChildren();
    for(const name of new Set([...keys,...Object.keys(active.source.keywordEdits||{}),...custom.get(active.key)?.keyword||[]])){
      const line=document.createElement("label"),input=document.createElement("input");
      const original=Number(keys.has(name));
      input.type="checkbox";input.checked=!!(delta("keyword",name)?.value[0]??original);
      input.onchange=()=>change("keyword",name,Number(input.checked)===original?null:{value:[Number(input.checked)],original:[original]});
      line.append(input,name);box.append(line);
    }
    const op=delta("rename")||delta("copy");
    get("new-name").value=op?.target||"";
    get("cancel-name").disabled=!op;
    get("rename").disabled=new Set(active.bindings.map(b=>b.renderer)).size!==1;
    get("structure-note").textContent=op?(op.kind==="rename"?"重命名为 ":"复制到 ")+op.target+" · 另存后重开生效":
      get("rename").disabled?"多个渲染器共享该材质，请创建副本。":"结构变更在另存后重开生效。";
  }
  get("add").onclick=()=>{
    const kind=get("kind").value,name="_"+get("field").value.trim().replace(/^_+/,"");
    if(!/^_[a-zA-Z0-9_]{1,80}$/.test(name)){status("属性名仅支持字母、数字和下划线。");return;}
    if(!custom.has(active.key))custom.set(active.key,{});
    (custom.get(active.key)[kind]??=new Set()).add(name);
    get("field").value="";
    select(true);
    if(kind==="keyword")get("keywords").lastChild?.scrollIntoView({block:"nearest"});
    else{
      get(kind).value=name;get(kind).onchange();
      details.locate(kind,name);
    }
    status("已添加 "+name+"，修改值后写入。");
  };
  function structure(kind){
    const target=get("new-name").value.trim(),map=new Map(drafts.get(active.key));
    if(kind&&(!target||groups.has(active.object+"/"+active.slot+"/"+target)||all().some(c=>c.target===target))){
      status("请输入未使用的材质名称。");return;
    }
    map.delete("rename");map.delete("copy");
    if(kind)map.set(kind,{kind,object:active.object,slot:active.slot,name:active.name,renderer:active.bindings[0].renderer,target});
    commit(active,map);advanced();
  }
  get("duplicate").onclick=()=>structure("copy");
  get("rename").onclick=()=>structure("rename");
  get("cancel-name").onclick=()=>structure(null);
  get("revert").onclick=()=>{
    const old=drafts.get(active.key);
    commit(active,new Map());
    for(const v of old?.values()||[])if(v.bitmap){v.bitmap.close();undo.length=0;}
    select(true);
  };
  function parameters(){
    const values=[];
    for(const [kind,props] of [["float",fieldSource.floats],["color",fieldSource.colors]]){
      for(const [property,base] of Object.entries(props||{})){
        const value=delta(kind,property)?.value??(kind==="float"?[base]:base);
        if(value?.every(Number.isFinite))values.push({kind,property,value:[...value]});
      }
    }
    return values;
  }
  get("copy-values").onclick=()=>{
    clipboard=parameters();get("paste-values").disabled=false;
    status("已复制颜色与数值 · 粘贴仅应用同名属性。");
  };
  get("paste-values").onclick=()=>pasteParameters(clipboard);
  function pasteParameters(values){
    const map=new Map(drafts.get(active.key));
    let count=0;
    for(const row of values.slice(0,1024)){
      const {kind,property,value}=row||{};
      if(!["float","color"].includes(kind)||typeof property!=="string"||!Array.isArray(value)||
         value.length!==(kind==="color"?4:1)||!value.every(n=>Number.isFinite(n)&&Math.abs(n)<=1e6))continue;
      const props=fieldSource[kind==="float"?"floats":"colors"];
      if(!props||!Object.hasOwn(props,property))continue;
      const v=props[property];
      if(v==null)continue;
      const original=kind==="float"?[v]:v;
      const key=kind+property;
      if(same(value,original)){if(map.delete(key))count++;continue;}
      map.set(key,{kind,property,value,original,object:active.object,slot:active.slot,name:active.name});count++;
    }
    if(count){commit(active,map);select(true);}
    status("已更新 "+count+" 个同名属性。");
  }
  function properties(kind,keys,labels,first) {
    const list=get(kind);
    list.replaceChildren();
    const available=new Set(keys);
    if (first) available.add(first);
    const sorted=[...new Set([first,...Object.keys(labels),...keys])].filter(k=>k&&available.has(k));
    for (const k of sorted) {
      option(list,k,label(labels,k));
      list.lastChild.dataset.title=label(labels,k);
    }
    list.closest("section").hidden=!sorted.length;
  }
  function select(keep=false) {
    popup?.close();
    // Switching renderers (e.g. left/right eye) can keep the same material.
    // Explicit rebuilds after shader edits or history replay still take priority.
    if(!keep&&active&&active===groups.get(selector.value)){
      refresh(false);
      return;
    }
    const prior=keep===true?["color","float","texture"].map(k=>[k,get(k).value]):[];
    const previous=active;
    active=groups.get(selector.value);
    get("properties").hidden=!active;
    if (!active) {refresh();return;}
    if(previous!==active)loadShaders();
    const {bindings}=active;
    const swap=delta("shader");
    const source=swap?.shader?previewMaterial(active.source,[swap]):active.source;
    fieldSource=source;
    const targets=[...new Set(bindings.map(b=>b.renderer))];
    get("target").toggleAttribute("data-shared",targets.length>1);
    get("target").textContent=targets.length>1?"共享材质 · 修改将作用于 "+targets.length+" 个渲染器":targets[0];
    get("target").title=targets.join(" · ");
    const more=custom.get(active.key)||{};
    const profile=packageProfile(source.shader,info.game,info.kkltVersion);
    properties("color",[...Object.keys(source.colors||{}),...more.color||[]],colorNames,profile?.defaults._BaseColor?"_BaseColor":"_Color");
    properties("float",[...Object.keys(source.floats||{}).filter(k=>Number.isFinite(source.floats[k])),...more.float||[]],floatNames);
    const maps=[...source.textures.map(t=>t.property),...profile?.textures||[],...more.texture||[]]
      .filter(key=>!profile?.cubemaps?.includes(key));
    properties("texture",maps,mapNames,maps.includes("_BaseMap")&&!maps.includes("_MainTex")?"_BaseMap":"_MainTex");
    for(const [id,key] of prior)if([...get(id).options].some(o=>o.value===key))get(id).value=key;
    advanced();
    details.build(active);
    loadFields();
  }
  function filter(preferred) {
    selector.hidden=!!object?.dormant;
    const text=get("query").value.trim().toLowerCase();
    selector.replaceChildren();
    for (const g of groups.values()) {
      if(object&&!object.materials.has(g.key))continue;
      if (![g.label,g.name,g.source.shader,...g.bindings.map(b=>b.renderer)].join(" ").toLowerCase().includes(text)) continue;
      option(selector,g.key,g.name);
    }
    selector.disabled=!selector.options.length;
    if (selector.disabled) option(selector,"","没有匹配的材质");
    else if (!text) {
      const next=preferred||active?.key||[...groups.values()].find(g=>g.object===1&&g.slot===0&&!/emblem/i.test(g.name))?.key;
      if([...selector.options].some(o=>o.value===next))selector.value=next;
    }
    select();
  }
  selector.onchange=()=>{
    select();
    sculpt?.fromMaterial(accessorySlot(),false);
  };
  get("query").oninput=()=>filter();
  for (const kind of ["color","float","texture","shader"]) get(kind+"-reset").onclick=()=>{
    change(kind,kind==="shader"?"":get(kind).value,null);
    if(kind==="shader")select(true);else loadFields();
  };
  if(carry){
    for(const [key,map] of carry.rows){
      drafts.set(key,map);
      const g=targetFor(key);
      if(g)update(g);
      else {
        const c=map.values().next().value;
        // Only the active shoe is loaded. Keep edits to the other shoe
        // scoped to its own slot until it can be rendered again.
        if(!(c?.object===1&&(c.slot===7||c.slot===8)&&c.slot!==7+info.shoes))
          errors.set(key,"找不到对应材质");
      }
    }
    revision=carry.dirty?1:0;
    for(const item of carry.history){
      const g=targetFor(item.key);
      if(g)undo.push({...item,g,time:-Infinity});
    }
    if(errors.size)status("部分编辑目标未载入，请还原后再另存。");
  }
  if (!readonly) filter(carry?.active);
  else refresh();
  get("compare").onclick=()=>{
    comparing=!comparing;
    for (const key of drafts.keys()) update(targetFor(key));
    refresh();
  };
  async function canLeave() {
    if (saving||reading) return false;
    if (!dirty()) return true;
    const dialog=get("confirm");
    if (dialog.open) return false;
    dialog.returnValue="cancel";
    dialog.showModal();
    return new Promise(resolve=>dialog.addEventListener("close",()=>resolve(dialog.returnValue==="discard"),{once:true}));
  }
  get("reset").onclick=async()=>{
    if (!await canLeave()||disposed) return;
    const keys=[...drafts.keys()];
    for (const change of all()) change.bitmap?.close();
    undo.length=redo.length=0;drafts.clear();revision++;saved=revision;status("");
    for (const key of keys) update(targetFor(key));
    if (active) select(true);
    refresh();
  };
  get("apply").onclick=()=>sculpt?.run(false);
  get("save").onclick=()=>sculpt?.available()?sculpt.run(true):saveMaterials();
  async function materialRecords(outfitOnly=false,rows=all()){
    const records=[];
    for (const {bitmap,file,...change} of rows) {
      if(outfitOnly&&change.object!==1&&change.object!==2)continue;
      if(file)change.png=await encode(file);
      records.push(change);
    }
    return records;
  }
  function eligible(group){
    return (group?.object===1||group?.object===2)&&group.bindings.length>0&&!group.dormant;
  }
  async function batch(property,files=[],entries=[]){
    if(disposed||locked()||readonly||!eligible(active))return;
    if(!sculpt?.available()||sculpt.pending()||sculpt.busy()||pending.size||errors.size||
       page.matches("[data-unity-pending],[data-unity-error],[data-mmd-playing]")){
      window.onionI18n.bind(get("status"),"model.batch.busy");return;
    }
    batching=reading=true;refresh();viewer.speed(0);status("");
    try{
      const {openOutfitBatch}=await import("./model-batch-panel.js");
      if(disposed)return;
      const fields=(kind)=>[...get(kind).options].map(o=>[o.value,o.dataset.title]);
      await openOutfitBatch({api,viewer,info,active,property,files,entries,valid:()=>!disposed,
        textures:fields("texture"),colors:fields("color"),color:get("color").value,
        original:key=>baseFor("color",key),pngError:materialPNGError,
        groups:[...groups.values()].filter(eligible),drafts:new Map(drafts),
        records:rows=>materialRecords(true,rows)});
    }catch(error){status(String(error?.message||error));}
    finally{
      batching=reading=false;
      if(!disposed){refresh();resume?.();window.onionModelControls?.refreshWardrobe();}
    }
  }
  window.onionI18n.bind(get("batch-open"),"model.batch.open");
  get("batch-open").onclick=()=>batch(get("texture").value);
  async function saveMaterials(){
    saving=true;refresh();
    try {
      const target=await api.EditorChooseOutput(path,"card");
      if (!target||disposed) return;
      status("正在写入材质并校验新卡…");
      const records=await materialRecords();
      const result=await api.ModelSaveMaterials(info.id,target,records);
      if (!result.verified) throw Error("新卡未通过校验");
      saved=revision;
      sculpt?.markSaved();
      status("已另存 · "+result.output+"。卡面沿用原图。"+(sculpt?.pending()?"未应用的形态、衣装和饰品调整没有写入。":""));
      return result.output;
    } catch(error) {status(String(error));return false;}
    finally {saving=false;refresh();}
  };
  function shortcut(e){
    if(disposed||locked()||e.defaultPrevented||e.isComposing||e.repeat||
       document.getElementById("model-material").hidden||document.getElementById("model-page").hidden||
       document.querySelector("dialog[open]")||e.target.closest?.("input,textarea,select,[contenteditable]"))return;
    const action=window.onionKeys.action(e,"model");
    if(action==="hideObject"&&object)get("hide").click();
    else if(action==="undoMaterial")get("undo").click();
    else if(action==="redoMaterial"||action==="redoAlt")get("redo").click();
    else return;
    e.preventDefault();
  }
  window.addEventListener("keydown",shortcut);
  const link=accessoryLink({session,inspector,readonly,locked,
    current:()=>({object,active,source:fieldSource,delta}),hex,
    update(key,record){
      change("color",key,record);
      if(get("color").value===key)showColor(currentColor());
      details.build(active);
    }
  });
  return {canLeave,link,outline,accessorySlot,
    get selected(){return object},
    get selectedMaterial(){return active},
    get shader(){return fieldSource?.shader},
    get locked(){return locked()},
    get busy(){return saving||reading},
    get pendingPreview(){return pending.size>0},
    history(redoing){
      if(locked())return;
      const list=redoing?redo:undo,item=list.at(-1);
      if(!item)return;
      return {slot:item.g.object===2?item.g.slot:null,stamp:item.stamp,
        run:()=>redoing?replay(redo,undo,"after"):replay(undo,redo,"before")};
    },
    forgetRedo(){redo.length=0;get("redo").disabled=true},
    get count(){return all().length},
    get canSave(){return canSaveMaterials()},
    save:saveMaterials,
    dropTexture(key,files,entries=[]){
      key??=get("texture").value;
      if(eligible(active)&&(files.length>1||entries.some(e=>e.isDirectory)))return batch(key,files,entries);
      return replacePNG(key,files);
    },
    outfitRecords:()=>materialRecords(true),
    coverViewer:viewer,
    focusPart(kind,slot){
      const matches=[...objects.values()].filter(o=>o.object===kind&&o.slot===slot&&!o.dormant);
      const target=matches.find(o=>!o.hidden)||matches[0];
      if(target)inspector.choose(target);
      return !!target;
    },
    clearSlot(){inspector.choose(null)},
    canCarry:()=>!readonly&&!locked()&&![...drafts.values()].some(map=>{
      const c=map.values().next().value;
      return c?.object===2&&sculpt?.replacing(c.slot)||c?.object===1&&sculpt?.replacingGarment?.(c.slot)||
        c?.object===3&&sculpt?.replacingHair?.(c.slot);
    }),
    takeDrafts(){
      const history=undo.filter(item=>drafts.has(item.g.key)).map(({g,...entry})=>({...entry,key:g.key}));
      const snapshot={rows:new Map(drafts),dirty:dirty(),active:active?.key,history};
      drafts.clear();
      return snapshot;
    },
    hasDrafts:()=>drafts.size>0,pick:hit=>!disposed&&!locked()&&inspector.pick(hit),
    get uvPicker(){return popup?.open?popup.uvPicker:null;},
    // A background click dismisses the overlay only. Keep it dismissed
    // through edits, compare and redraws until another explicit pick.
    hideOutline(){
      if(disposed||!object)return;
      outlineHidden=true;
      outline();
    },
    dispose(){
      popup?.close();
      window.onionDrafts?.set("materials",false);
      manual.onkeydown=null;
      window.removeEventListener("keydown",shortcut);
      watch.disconnect();
      inspector.dispose();details.dispose();undo.length=redo.length=0;
      disposed=true;
      for (const change of all()) change.bitmap?.close();
      drafts.clear();
      for (const node of get("material").closest(".model-pane").querySelectorAll("input,select,button")) {
        node.oninput=node.onchange=node.onclick=null;
      }
      selector.replaceChildren();
      get("keywords").replaceChildren();
      get("preview").width=96;
    }
  };
}
