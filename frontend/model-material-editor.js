const get=id=>document.getElementById("me-"+id);
const colorNames={_Color:"主色",_Color2:"副色",_Color3:"第三色",_ShadowColor:"阴影色",_shadowcolor:"阴影色",_LineColor:"描边色",_EmissionColor:"发光色",_SpecularColor:"高光色",_RimColor:"边缘光"};
const floatNames={_ShadowExtend:"阴影范围",_ShadowPower:"阴影强度",_rimpower:"边缘光",_LineWidthS:"描边宽度",_Metallic:"金属度",_Glossiness:"光泽",_Smoothness:"光滑度",_SpecularPower:"高光强度",_Emission:"发光强度",_Cutoff:"透明裁切",_NormalScale:"法线强度",_BumpScale:"凹凸强度",_DetailNormalMapScale:"细节法线强度",_DetailMaskScale:"细节遮罩强度",_DetailRLineR:"细节红通道",_DetailBLineG:"细节蓝通道",_linetexon:"材质线条",_linewidth:"原生描边宽度",_outline:"原生描边",_ShadowExtendAnother:"第二层阴影范围"};
const mapNames={_MainTex:"主贴图",_BaseMap:"基础贴图",_NormalMap:"法线",_NormalMapDetail:"细节法线",_BumpMap:"凹凸",_DetailMask:"细节遮罩",_LineMask:"线条遮罩",_AnotherRamp:"第二层明暗渐变",_RampG:"明暗渐变",_ColorMask:"分色遮罩",_HairGloss:"发丝高光",_EmissionMap:"发光贴图",_MatCap:"材质捕捉"};
const label=(names,key)=>names[key]?names[key]+" · "+key:key;
const same=(a,b)=>a.length===b.length&&a.every((v,i)=>v===b[i]);
const hex=rgba=>"#"+rgba.slice(0,3).map(x=>Math.round(Math.min(1,Math.max(0,x))*255).toString(16).padStart(2,"0")).join("");
const round=x=>Number(x.toFixed(5));
const option=(node,key,text)=>node.append(new Option(text,key));
const encode=file=>new Promise((resolve,reject)=>{
  const reader=new FileReader();
  reader.onerror=()=>reject(Error("无法读取贴图"));
  reader.onload=()=>resolve(reader.result.split(",")[1]);
  reader.readAsDataURL(file);
});

export function openMaterialEditor(viewer,info,path,useEdits) {
  const {groups,apply}=viewer.materialSession;
  const api=window.onionDesktopApp, drafts=new Map(), pending=new Set(), errors=new Map();
  const selector=get("material");
  let active,disposed=false,saving=false,revision=0,saved=0,reading=false,comparing=false;
  const readonly=!useEdits || !!info.trialName || !groups.size;
  get("info").textContent=!groups.size?"没有可编辑材质":info.trialName?"试穿期间请先在「衣装」还原卡内衣装。":
    !useEdits?"请先在「衣装」开启「应用卡内材质」。":"只编辑当前方案。头发与角色材质由所有方案共享。";
  get("tools").hidden=get("footer").hidden=readonly;
  get("query").value="";
  get("status").textContent="";
  const status=text=>{if (!disposed) get("status").textContent=text;};
  const delta=(kind,property="")=>drafts.get(active.key)?.get(kind+property);
  const all=()=>[...drafts.values()].flatMap(m=>[...m.values()]);
  const dirty=()=>drafts.size>0 && revision!==saved;
  function refresh() {
    if (disposed) return;
    const n=all().length;
    get("count").textContent=n?(dirty()?n+" 项改动":n+" 项已另存"):groups.size+" 个材质";
    get("compare").hidden=readonly;
    get("compare").disabled=!n||saving||reading;
    get("compare").textContent=comparing?"正在查看原材质 · 返回编辑":"对比原材质";
    get("compare").setAttribute("aria-pressed",String(comparing));
    get("save").disabled=!n||saving||reading||comparing||!!pending.size||!!errors.size;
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
    const rows=comparing?[]:[...(drafts.get(g.key)?.values()||[])];
    const task=apply(g,rows);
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
  function change(kind,property,record) {
    const map=drafts.get(active.key)||new Map();
    const key=kind+property, previous=map.get(key);
    if (!record && !previous) return;
    if (record) map.set(key,{object:active.object,slot:active.slot,name:active.name,kind,property,...record});
    else map.delete(key);
    if (map.size) drafts.set(active.key,map); else drafts.delete(active.key);
    if (previous?.bitmap && previous.bitmap!==record?.bitmap) previous.bitmap.close();
    revision++;
    status("");
    update(active);
    refresh();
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
  const colorBase=()=>active.source.colors?.[get("color").value]||[1,1,1,1];
  const currentColor=()=>delta("color",get("color").value)?.value||colorBase();
  const rgba=vectorFields("rgba",["R","G","B","A"],(i,n)=>{
    const value=[...currentColor()];value[i]=n;setColor(value,i);
  });
  function showColor(value,skip=-1) {
    get("hex").value=get("picker").value=hex(value);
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
  get("picker").oninput=e=>pick(e.target.value);
  get("hex").onchange=e=>pick(e.target.value.trim());
  get("color").onchange=()=>{showColor(currentColor());refresh();};

  function showFloat() {
    const key=get("float").value;
    const value=delta("float",key)?.value[0]??active.source.floats[key];
    const bar=get("slider");
    bar.min=Math.min(0,value);
    bar.max=Math.max(/Power|Scale|Emission|Width|rimpower/.test(key)?2:1,value);
    bar.step="any";
    bar.value=value;get("number").value=round(value);
    refresh();
  }
  function number(value) {
    if (!Number.isFinite(value) || Math.abs(value)>1e6) return;
    const property=get("float").value, base=active.source.floats[property];
    change("float",property,value===base?null:{value:[value],original:[base]});
  }
  get("float").onchange=showFloat;
  get("slider").oninput=e=>{const n=round(e.target.valueAsNumber);get("number").value=n;number(n);};
  get("number").oninput=e=>{number(e.target.valueAsNumber);get("slider").value=e.target.value;};
  get("number").onchange=showFloat;

  function textureBase() {
    return active.source.textures.find(t=>t.property===get("texture").value);
  }
  function textureChange(extra) {
    const property=get("texture").value, source=textureBase();
    const patch={...delta("texture",property),...extra};
    patch.scaleOriginal=source?.scale||[1,1];
    patch.offsetOriginal=source?.offset||[0,0];
    if (patch.scale && same(patch.scale,patch.scaleOriginal)) delete patch.scale;
    if (patch.offset && same(patch.offset,patch.offsetOriginal)) delete patch.offset;
    change("texture",property,patch.file||patch.scale||patch.offset?patch:null);
  }
  const uv=vectorFields("uv",["缩放 X","缩放 Y","偏移 X","偏移 Y"],(i,n)=>{
    const field=i<2?"scale":"offset";
    const values=[...(delta("texture",get("texture").value)?.[field]||textureBase()?.[field]||(i<2?[1,1]:[0,0]))];
    values[i%2]=n;textureChange({[field]:values});
  });
  function showTextureStatus() {
    const key=get("texture").value;
    const {mesh,index}=active.bindings[0];
    const slot=mesh.material[index].userData.textureSlots?.get(key);
    const file=comparing?null:delta("texture",key)?.file;
    const status=slot?.status || (textureBase()?.texture||file?"当前预览未使用":"未绑定贴图");
    const dimensions=slot?.width?" · "+slot.width+" × "+slot.height:"";
    get("size").textContent=(file?file.name+" · ":"")+status+dimensions;
  }
  let thumbnailRequest=0;
  function showTexture() {
    const key=get("texture").value, source=textureBase(), edit=delta("texture",key);
    const values=[...(edit?.scale||source?.scale||[1,1]),...(edit?.offset||source?.offset||[0,0])];
    uv.forEach((input,i)=>input.value=round(values[i]));
    const mat=active.bindings[0].initial;
    const image=edit?.bitmap||(["_MainTex","_BaseMap"].includes(key)?mat.map?.image:["_NormalMap","_BumpMap"].includes(key)?mat.normalMap?.image:null);
    const canvas=get("preview");
    const ticket=++thumbnailRequest;
    canvas.hidden=true;
    function paint(bitmap){
      if(disposed||ticket!==thumbnailRequest)return;
      canvas.hidden=false;
      canvas.width=96;
      const ctx=canvas.getContext("2d"), r=96/Math.max(bitmap.width,bitmap.height);
      ctx.translate(48,48);ctx.scale(r,-r);
      ctx.drawImage(bitmap,-bitmap.width/2,-bitmap.height/2);
    }
    if(image?.thumbnail){
      image.thumbnail().then(bitmap=>{
        try{paint(bitmap);}finally{bitmap.close();}
      }).catch(()=>{if(!disposed&&ticket===thumbnailRequest)get("size").textContent="无法读取缩略图";});
    }else if(image)paint(image);
    showTextureStatus();
    refresh();
  }
  get("texture").onchange=showTexture;
  get("replace").onclick=()=>get("file").click();
  get("file").onchange=async e=>{
    const file=e.target.files[0];e.target.value="";
    if (!file) return;
    reading=true;refresh();
    try {
      const bytes=all().reduce((n,d)=>n+(d.file?.size||0),0)-(delta("texture",get("texture").value)?.file?.size||0);
      if (file.size>16*1024*1024||bytes+file.size>48*1024*1024) throw Error("单张贴图上限 16 MB，合计 48 MB");
      const h=new DataView(await file.slice(0,24).arrayBuffer());
      if (h.byteLength<24||h.getUint32(0)!==0x89504e47||h.getUint32(4)!==0x0d0a1a0a) throw Error("请选择 PNG 文件");
      const w=h.getUint32(16),height=h.getUint32(20);
      if (w>8192||height>8192||w*height>32*1024*1024) throw Error("贴图尺寸过大");
      const bitmap=await createImageBitmap(file,{imageOrientation:"flipY",premultiplyAlpha:"none",colorSpaceConversion:"none"});
      if (disposed) {bitmap.close();return;}
      textureChange({bitmap,file});showTexture();
    } catch(error) {status(String(error));}
    finally {reading=false;refresh();}
  };
  function showShader() {
    const edit=delta("shader");
    get("shader").value=edit?.shader??active.source.shader??"";
    get("queue").value=edit?.queue??active.source.queue??-1;
    refresh();
  }
  get("shader").onchange=get("queue").onchange=()=>{
    const shader=get("shader").value.trim(), queue=get("queue").valueAsNumber;
    const shaderOriginal=active.source.shader||"",queueOriginal=active.source.queue??-1;
    if (!Number.isInteger(queue)||queue< -1||queue>5000) {showShader();return;}
    const patch={shaderOriginal,queueOriginal};
    if (shader && shader!==shaderOriginal) patch.shader=shader;
    if (queue!==queueOriginal) patch.queue=queue;
    change("shader","",patch.shader||patch.queue!=null?patch:null);
    showShader();
  };
  function loadFields() {
    showColor(currentColor());
    if (get("float").value) showFloat();
    showTexture();showShader();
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
  function select() {
    active=groups.get(selector.value);
    get("properties").hidden=!active;
    if (!active) {refresh();return;}
    const {source,bindings}=active;
    const targets=[...new Set(bindings.map(b=>b.renderer))];
    get("target").textContent=targets.slice(0,2).join(" · ")+(targets.length>2?" 等 "+targets.length+" 个网格":"");
    properties("color",Object.keys(source.colors||{}),colorNames,"_Color");
    properties("float",Object.keys(source.floats||{}).filter(k=>Number.isFinite(source.floats[k])),floatNames);
    const maps=source.textures.map(t=>t.property);
    properties("texture",maps,mapNames,maps.includes("_BaseMap")&&!maps.includes("_MainTex")?"_BaseMap":"_MainTex");
    loadFields();
  }
  function filter() {
    const text=get("query").value.trim().toLowerCase();
    selector.replaceChildren();
    for (const g of groups.values()) {
      if (![g.label,g.name,g.source.shader,...g.bindings.map(b=>b.renderer)].join(" ").toLowerCase().includes(text)) continue;
      option(selector,g.key,g.name);
    }
    selector.disabled=!selector.options.length;
    if (selector.disabled) option(selector,"","没有匹配的材质");
    else if (!text) selector.value=active?.key||[...groups.values()].find(g=>g.object===1&&g.slot===0&&!/emblem/i.test(g.name))?.key||selector.value;
    select();
  }
  selector.onchange=select;
  get("query").oninput=filter;
  const shaders=get("shader-list");
  shaders.replaceChildren();
  for (const name of new Set([...groups.values()].map(g=>g.source.shader).concat(["Standard","Unlit/Texture","Shader Forge/main_opaque","Shader Forge/main_alpha"]))) {
    if (name) option(shaders,name,name);
  }
  for (const kind of ["color","float","texture","shader"]) get(kind+"-reset").onclick=()=>{
    change(kind,kind==="shader"?"":get(kind).value,null);loadFields();
  };
  if (!readonly) filter();
  refresh();
  get("compare").onclick=()=>{
    comparing=!comparing;
    for (const key of drafts.keys()) update(groups.get(key));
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
    drafts.clear();revision++;saved=revision;status("");
    for (const key of keys) update(groups.get(key));
    if (active) loadFields();
    refresh();
  };
  get("save").onclick=async()=>{
    saving=true;refresh();
    try {
      const target=await api.EditorChooseOutput(path,"card");
      if (!target||disposed) return;
      status("正在写入材质并校验新卡…");
      const records=[];
      for (const {bitmap,file,...change} of all()) {
        if (file) change.png=await encode(file);
        records.push(change);
      }
      const result=await api.ModelSaveMaterials(info.id,target,records);
      if (!result.verified) throw Error("新卡未通过校验");
      saved=revision;
      status("已另存 · "+result.output+"。卡面沿用原图。");
    } catch(error) {status(String(error));}
    finally {saving=false;refresh();}
  };
  return {canLeave,dispose(){
    disposed=true;
    for (const change of all()) change.bitmap?.close();
    drafts.clear();
    for (const node of get("material").closest(".model-pane").querySelectorAll("input,select,button")) {
      node.oninput=node.onchange=node.onclick=null;
    }
    selector.replaceChildren();
    get("preview").width=96;
  }};
}
