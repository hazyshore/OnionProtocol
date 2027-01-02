// Ordered by visual purpose. Unknown plugin properties stay available by name.
const families=[
  ["基本设置",[
    ["base","渲染与透明度",/^_(mode|surface|blend|srcblend|dstblend|zwrite|ztest|cull|alphaclip|cutoff|offset|stencil|renderqueue|colormask[0-9])/i],
    ["light","照明设置",/^_(light|unlit|ambient|exposure|direct|indirect|environment|giintensity|occlusion|receive)/i],
    ["uv","UV 设置",/^_(uv|scroll|tiling|rotate|masktiling|maskpattern)/i]]],
  ["纹理设置",[
    ["main","主色 / Alpha 设置",/^_(color([0-9]*|mask)|base(color|map)|main(tex|color)?[0-9]*|albedo|alpha.*|opacity|transparency|tint(color)?)$/i],
    ["layer","叠加纹理与细节",/^_(texture|detail(?!normal)|over|layer|tex|decal|gradation|paint)/i],
    ["rimshade","边缘阴影",/rimshade|rimshadow/i],
    ["shadow","阴影设置",/shadow|shade|ramp|toon|shading|feather/i],
    ["emission","自发光",/emiss|glow|emitt/i]]],
  ["法线贴图与反射设置",[
    ["matcap","MatCap",/matcap|capture/i],
    ["normal","法线贴图",/bump|normal/i],
    ["back","背光",/backlight|backlit|backrim/i],
    ["rim","边缘光",/rim|fresnel/i],
    ["specular","反射与高光",/spec|metal|smooth|gloss|reflect|^_refpower|highcolor|highlight|anisotrop|mirror|roughness|cubemap/i],
    ["glitter","闪粉",/glitter|sparkle/i]]],
  ["扩展设置",[
    ["ink","轮廓",/outline|linewidth|linecolor|linemask|linetex|^_line/i],
    ["parallax","视差与置换",/parallax|displace|tess|heightmap/i],
    ["fade","距离淡化与溶解",/fade|dissolve|distance/i],
    ["motion","动态与音频联动",/audio|wind|animation|speed/i],
    ["other","其他属性",/.*/]]]
];
const names={
 _NormalMapScale:"法线贴图强度",_NormalBackFaceFlip:"翻转背面法线",_DummyAmbient:"环境光颜色",
 _EmissionIntensity:"自发光强度",_MetallicGlossMap:"金属度与光滑度贴图",_SpecGlossMap:"高光与光滑度贴图",
 _MatcapTex:"MatCap 贴图",_MatcapTex2:"第二层 MatCap",_MatcapMask:"MatCap 遮罩",_MatcapColor:"MatCap 颜色",
 _MatcapUVRotation:"MatCap 旋转",_MatcapBlurLevel:"MatCap 模糊",_MatcapCancelCameraRolling:"抵消镜头滚转",
 _CoverTex:"覆盖贴图",_CoverColor:"覆盖颜色",_DetailUVRotation:"细节纹理旋转",_DetailAlbedoBlend:"细节颜色混合",
 _Tessellation:"曲面细分",_TessEdgeLength:"细分边长",_TessSmooth:"细分平滑度",_DisplaceStrength:"置换强度",
 _VertexNormalMap:"顶点法线贴图",_VertexNormalStrength:"顶点法线强度",_DetailNormalMapScale2:"第二层细节法线强度",
 _Mode:"渲染模式",_Color:"主色",_Color1:"第一色",_Color2:"第二色",_Color3:"第三色",_BaseColor:"基础颜色",
 _Alpha:"不透明度",_alpha:"不透明度",_alpha_a:"遮罩 A",_alpha_b:"遮罩 B",_AlphaMask:"透明遮罩",_Cutoff:"裁切阈值",
 _SrcBlend:"源混合",_DstBlend:"目标混合",_ZWrite:"深度写入",_ZTest:"深度测试",_Cull:"面剔除",
 _OcclusionStrength:"环境遮蔽",_UVSec:"UV 通道",_MaskTiling:"遮罩平铺",_MaskPattern:"遮罩图案",
 _BaseMap:"基础贴图",_MainTex:"主贴图",_ColorMask:"分色遮罩",_DetailMask:"细节遮罩",_LineMask:"轮廓遮罩",
 _ShadowColor:"阴影颜色",_SkinShadow:"皮肤阴影",_ShadowExtend:"阴影范围",_ShadowPower:"阴影强度",
 _ShadowExtendAnother:"第二层阴影范围",_AnotherRamp:"第二层渐变",_AnotherRampFull:"完整渐变",_RampG:"明暗渐变",
 _rampcontrast:"渐变对比度",_rampshift:"渐变偏移",_NormalMap:"法线贴图",_BumpMap:"凹凸贴图",_NormalMapDetail:"细节法线",
 _NormalScale:"法线强度",_BumpScale:"凹凸强度",_DetailNormalMapScale:"细节法线强度",_DetailMaskScale:"细节强度",
 _EmissionColor:"发光颜色",_EmissionMap:"发光贴图",_Emission:"发光强度",_Metallic:"金属度",_Glossiness:"光泽度",
 _GlossMapScale:"光泽贴图强度",_SmoothnessTextureChannel:"光滑度通道",_GlossyReflections:"光泽反射",_Smoothness:"光滑度",
 _SpecularHighlights:"镜面高光",_SpecularColor:"高光颜色",_SpecularPower:"高光强度",_SpecularPowerNail:"指甲高光",
 _SpeclarHeight:"高光高度",_SpeclarSwitch:"启用高光",_notusetexspecular:"忽略贴图高光",_HairGloss:"发丝高光",_MatCap:"材质捕捉",
 _RimColor:"边缘光颜色",_rimV:"边缘光范围",_rimpower:"边缘光强度",_rimshift:"边缘光偏移",_refpower:"反射强度",
 _LineWidthS:"描边宽度",_LineColor:"轮廓颜色",_linetexon:"材质线条",_linewidth:"原生描边宽度",_outline:"启用轮廓",
 _Parallax:"视差强度",_TessMax:"细分上限",_TessMin:"细分下限",_DisplaceMultiplier:"置换强度",_DetailBLineG:"细节绿通道",_DetailRLineR:"细节红通道"
};
const labels=new Map(Object.entries(names).map(([key,label])=>[key.toLowerCase(),label]));
function title(name){
  const known=labels.get(name.toLowerCase());
  if(known)return known;
  const match=/^_(overcolor|overtex|texture)(\d+)$/i.exec(name);
  if(match)return ({overcolor:"叠加颜色",overtex:"叠加贴图",texture:"纹理层"})[match[1].toLowerCase()]+" "+match[2];
  return name;
}
const blend=["零","一","目标颜色","源颜色","反向目标颜色","源透明度","反向源颜色","目标透明度","反向目标透明度","饱和源透明度","反向源透明度"];
const enums={_Mode:["不透明","裁切","淡出","透明"],_Cull:["关闭","正面","背面"],_SrcBlend:blend,_DstBlend:blend,
  _ZTest:["禁用","从不","小于","等于","小于等于","大于","不等于","大于等于","始终"],_UVSec:["UV 0","UV 1"]};
const toggles=/^_(ZWrite|GlossyReflections|SpecularHighlights|notusetexspecular|linetexon|outline|speclarswitch|AnotherRampFull|use[A-Z].*|enable[A-Z].*)$/;
export function groupProperties(fields){
  const result=families.map(([label,groups])=>({label,groups:groups.map(([id,title,match])=>({id,title,match,rows:[]}))}));
  const groups=result.flatMap(f=>f.groups);
  for(const [kind,keys] of Object.entries(fields))for(const key of new Set(keys)){
    const group=groups.find(g=>g.match.test(key));
    group.rows.push({kind,key,label:title(key)});
  }
  return result.map(f=>({...f,groups:f.groups.filter(g=>g.rows.length)})).filter(f=>f.groups.length);
}

const get=id=>document.getElementById("me-"+id);
const modes=["detail","presets","settings"];
const el=(tag,cls="",text="")=>{
  const node=document.createElement(tag);
  node.className=cls;node.textContent=text;
  return node;
};
function button(text,fn,cls=""){
  const b=el("button",cls,text);b.type="button";b.onclick=fn;return b;
}
function input(type,label){
  const b=el("input");b.type=type;b.setAttribute("aria-label",label);
  if(type==="number"){b.min="-1000000";b.max="1000000";b.step="any";}
  return b;
}
const precision=n=>Number(n.toFixed(5));
const storeKey="onion.me.presets.v1";
function readPresets(){
  try{
    const data=JSON.parse(localStorage.getItem(storeKey)||"[]");
    return Array.isArray(data)?data.filter(p=>typeof p?.name==="string"&&Array.isArray(p.values)).slice(0,48):[];
  }catch{return [];}
}
export function inspectorPanel(api){
  let group=null,sections=[],mode="detail",modified=false;
  const expanded=new Set(families.flatMap(([,parts])=>parts.map(([id])=>id)));
  const tabs=[...get("tabs").querySelectorAll("button")];
  // A large modded material can reference dozens of full-resolution PNGs.
  // Decode thumbnails only for visible rows, never during character loading.
  const paints=new Map();
  const thumbnails=new IntersectionObserver(entries=>{
    for(const entry of entries)if(entry.isIntersecting){
      const paint=paints.get(entry.target);
      thumbnails.unobserve(entry.target);paints.delete(entry.target);
      paint?.();
    }
  },{root:get("scroll"),rootMargin:"100px"});
  function setMode(next,resetScroll=true){
    if(resetScroll)get("scroll").scrollTop=0;
    mode=next;
    for(const id of modes)get(id).hidden=id!==next;
    for(const tab of tabs)tab.setAttribute("aria-pressed",String(tab.dataset.inspector===next));
    if(next==="settings"&&get("raw").open)get("texture").onchange();
    if(next==="presets")library();
  }
  for(const tab of tabs)tab.onclick=()=>setMode(tab.dataset.inspector);
  get("program-name").onclick=()=>{setMode("settings");get("shader").focus();};
  get("search").value="";
  get("raw").open=false;
  get("raw").ontoggle=()=>{
    if(get("raw").open&&!get("settings").hidden)get("texture").onchange();
  };
  function library(){
    const list=get("library"),presets=readPresets();list.replaceChildren();
    if(!presets.length)list.append(el("p","","还没有保存的预设。"));
    for(const p of presets){
      const row=el("div","me-preset"),note=el("div");
      note.append(el("strong","",p.name),el("small","",p.shader+" · "+p.values.length+" 项"));
      const remove=button("删除",()=>{
        if(remove.dataset.confirm!=="1"){remove.dataset.confirm="1";remove.textContent="确认删除";return;}
        savePresets(presets.filter(x=>x!==p));
      });
      row.append(note,button("应用",()=>api.paste(p.values)),remove);list.append(row);
    }
  }
  function savePresets(items){
    try{localStorage.setItem(storeKey,JSON.stringify(items));library();return true;}
    catch{api.status("本地预设无法写入，请检查存储空间。");return false;}
  }
  get("store").onclick=()=>{
    const presets=readPresets(),name=get("preset-name").value.trim(),values=api.copy();
    if(!name){get("preset-name").focus();api.status("请填写预设名称。");return;}
    if(!values.length||values.length>1024){api.status("预设需要 1 至 1024 个可用参数。");return;}
    if(presets.some(p=>p.name===name)){api.status("预设已存在，请换一个名称。");return;}
    if(presets.length>=48){api.status("最多保存 48 个预设，请先删除不用的预设。");return;}
    if(savePresets([{name,shader:get("shader").value,values},...presets])){
      get("preset-name").value="";api.status("已保存预设 · "+name);
    }
  };
  function textureFields(node,body,name,key,label){
    const source=group.source.textures.find(t=>t.property===key);
    const thumb=el("canvas","me-thumb"),size=el("small");
    thumb.width=thumb.height=96;
    const preview=el("div","me-texture-info");
    preview.append(name,size);
    const replace=button("替换",()=>api.replace(key)),save=button("导出",()=>api.exportPNG(key));
    const remove=button("移除",()=>api.removeTexture(key),"me-remove-map");
    remove.setAttribute("aria-label","移除"+label);
    replace.title="替换 PNG · "+key;save.title="导出 PNG · "+key;
    replace.setAttribute("aria-label","替换"+label);save.setAttribute("aria-label","导出"+label);
    const view=button("",()=>api.viewTexture(view,key,label),"me-view-map");
    view.title="放大查看"+label;
    view.setAttribute("aria-label",view.title);
    view.setAttribute("aria-haspopup","dialog");
    view.append(thumb);
    const hint=el("span","me-drop-hint");
    window.onionI18n.bind(hint,"model.me_drop_hint");
    node.prepend(view,preview);body.append(replace,save,remove,hint);
    const uv=el("div","me-inline-uv");
    const values=()=>api.uv(key);
    const inputs=["缩放 X","缩放 Y","偏移 X","偏移 Y"].map((axis,i)=>{
      const box=input("number",label+" "+axis),line=el("label","",axis);
      box.oninput=()=>{
        if(Number.isFinite(box.valueAsNumber)&&box.validity.valid)api.setUV(key,i,box.valueAsNumber);
      };
      box.onchange=()=>{box.value=precision(values()[i]);};
      line.append(box);uv.append(line);return box;
    });
    node.append(uv);
    let last;
    return ()=>{
      const edit=api.edited("texture",key);
      const current=edit?.file||api.textureID(source,edit)||null;
      api.syncRemove(remove,key);
      const coords=values();
      inputs.forEach((box,i)=>{if(document.activeElement!==box)box.value=precision(coords[i]);});
      uv.hidden=!current&&!edit?.scale&&!edit?.offset;
      if(current===last)return;
      last=current;
      view.disabled=save.disabled=!current;replace.textContent=current?"替换":"添加";
      size.textContent=current?"读取中…":"未设置";
      size.title=edit?.file?.name||key;
      thumb.width=96;
      thumbnails.unobserve(thumb);paints.delete(thumb);
      if(!current)return;
      const paint=image=>{
        const ctx=thumb.getContext("2d"),scale=96/Math.max(image.width,image.height);
        ctx.setTransform(scale,0,0,-scale,48,48);
        ctx.drawImage(image,-image.width/2,-image.height/2);
      };
      if(edit?.bitmap){
        size.textContent=edit.bitmap.width+" × "+edit.bitmap.height;paint(edit.bitmap);return;
      }
      paints.set(thumb,async()=>{
        const valid=()=>thumb.isConnected&&last===current;
        try{
          const header=await api.texture(current);
          if(!valid())return;
          if(!header){size.textContent="贴图不可用";return;}
          size.textContent=header.width+" × "+header.height;
          const img=await header.thumbnail();
          try{if(valid())paint(img);}finally{img.close();}
        }catch{if(valid())size.textContent="读取失败";}
      });
      thumbnails.observe(thumb);
    };
  }
  function field(row){
    const {key,kind,label}=row;
    const node=el("div","me-prop");node.dataset.property=key;node.dataset.kind=kind;
    const name=el("span","me-prop-name",label);
    name.title=label+" · "+key;
    const body=el("div","me-prop-input");
    const reset=button("↺",()=>api.reset(kind,key),"me-rewind");
    reset.title="还原 "+label;reset.setAttribute("aria-label",reset.title);
    node.append(name,body,reset);
    const value=()=>api.value(kind,key);
    const assign=(input,v)=>{if(input!==document.activeElement)input.value=v;};
    let sync=()=>{};
    if(kind==="texture"){
      sync=textureFields(node,body,name,key,label);
    }else if(kind==="float"){
      const control=api.control?.(key),initial=value()[0];
      // Manifest enums can be sparse. Keep their actual stored numbers.
      const opts=control===true?null:control??enums[key]?.map((name,i)=>[i,name]);
      if(opts?.some(([n])=>n===initial)){
        const select=el("select");select.setAttribute("aria-label",label);
        for(const [n,text] of opts)select.add(new Option(text,n));
        select.onchange=()=>api.set(kind,key,[Number(select.value)]);
        body.append(select);sync=()=>{select.value=String(value()[0]);};
      }else if((control===true||!control&&toggles.test(key))&&(initial===0||initial===1)){
        const toggle=input("checkbox",label);
        toggle.onchange=()=>api.set(kind,key,[Number(toggle.checked)]);
        body.append(toggle);sync=()=>{toggle.checked=!!value()[0];};
      }else{
        const slider=input("range",label),number=input("number",label+"数值");
        slider.step="any";
        const range=api.range?.(key);
        const max=range?.[1]??(/power|scale|width|emiss|intensity/i.test(key)?2:1);
        const min=range?.[0]??(/shift|offset|bias/i.test(key)?-1:0);
        slider.oninput=()=>api.set(kind,key,[precision(slider.valueAsNumber)]);
        number.oninput=()=>{if(Number.isFinite(number.valueAsNumber)&&number.validity.valid)api.set(kind,key,[number.valueAsNumber]);};
        number.onchange=()=>{number.value=precision(value()[0]);};
        body.append(slider,number);
        sync=()=>{
          const n=value()[0];
          if(document.activeElement!==slider){
            slider.min=Math.min(min,n,initial);slider.max=Math.max(max,n,initial);slider.value=n;
          }
          assign(number,precision(n));
        };
      }
    }else if(kind==="color"){
      const picker=button("",()=>api.pickColor(picker,key,label),"me-chip"),hex=input("text",label+" HEX");
      picker.setAttribute("aria-label","选择"+label);
      picker.setAttribute("aria-haspopup","dialog");
      hex.maxLength=7;hex.spellcheck=false;
      const rgba=el("div","me-values me-channels");rgba.hidden=true;
      const expand=button("RGBA",()=>{rgba.hidden=!rgba.hidden;expand.setAttribute("aria-expanded",String(!rgba.hidden));});
      expand.setAttribute("aria-expanded","false");
      const numbers=[..."RGBA"].map((axis,i)=>{
        const line=el("label","",axis),box=input("number",label+" "+axis);
        box.oninput=()=>{
          if(!Number.isFinite(box.valueAsNumber)||!box.validity.valid)return;
          const v=[...value()];v[i]=box.valueAsNumber;api.set(kind,key,v);
        };
        box.onchange=()=>{box.value=precision(value()[i]);};
        line.append(box);rgba.append(line);return box;
      });
      function pick(text){
        if(/^#?[a-f0-9]{6}$/i.test(text))api.set(kind,key,[...text.match(/../g).map(c=>parseInt(c,16)/255),value()[3]]);
      }
      hex.onchange=()=>{pick(hex.value.replace(/^#/,""));hex.value=api.hex(value());};
      body.append(picker,hex,expand);node.append(rgba);
      sync=()=>{
        const v=value(),color=api.hex(v);
        api.paintChip(picker,v);assign(hex,color);
        numbers.forEach((box,i)=>assign(box,precision(v[i])));
      };
    }
    return {...row,node,reset,sync};
  }
  function filter(){
    const text=get("search").value.trim().toLowerCase(),query=!!text||modified;
    let count=0,open=true;
    for(const cat of sections){
      let visible=0;
      for(const part of cat.groups){
        let shown=0,changes=0;
        for(const row of part.rows){
          const edited=!!api.edited(row.kind,row.key);
          changes+=Number(edited);
          row.node.toggleAttribute("data-edited",edited);row.reset.disabled=!edited;
          row.node.hidden=modified&&!edited||!!text&&!row.search.includes(text);
          if(!row.node.hidden)shown++;
        }
        part.node.hidden=!shown;
        part.reset.disabled=!changes;
        part.badge.textContent=changes?"已改 "+changes:String(shown);
        part.node.toggleAttribute("data-edited",!!changes);
        const on=query?!part.folded:expanded.has(part.id);
        part.body.hidden=!on;part.button.setAttribute("aria-expanded",String(on));
        if(shown&&!on)open=false;
        if(shown&&on)for(const row of part.rows)if(!row.node.hidden)row.sync();
        visible+=shown;
      }
      count+=visible;cat.node.hidden=!visible;
    }
    get("empty").hidden=!!count;
    get("empty").textContent=text?"没有匹配的属性。":"当前材质没有改动的颜色、贴图或数值。";
    get("fold").disabled=!count;get("fold").textContent=open?"收起":"展开";
    get("fold").setAttribute("aria-expanded",String(open));
    get("modified").setAttribute("aria-pressed",String(modified));
  }
  const filtered=()=>get("search").value.trim()||modified;
  function resetFilter(){
    for(const part of sections.flatMap(c=>c.groups))part.folded=false;
    filter();
  }
  get("search").oninput=resetFilter;
  get("modified").onclick=()=>{modified=!modified;resetFilter();};
  get("fold").onclick=()=>{
    const open=get("fold").getAttribute("aria-expanded")!=="true";
    for(const part of sections.flatMap(c=>c.groups))if(!part.node.hidden){
      if(filtered())part.folded=!open;
      else if(open)expanded.add(part.id);else expanded.delete(part.id);
    }
    filter();
  };
  function build(next){
    thumbnails.disconnect();paints.clear();
    if(group!==next){
      get("search").value="";modified=false;
      if(mode==="settings")setMode("detail",false);
    }
    group=next;
    const root=document.createDocumentFragment();
    const fields=Object.fromEntries(["color","texture","float"].map(kind=>[kind,[...get(kind).options].map(o=>o.value)]));
    sections=groupProperties(fields);
    // Lead with the surface controls and keep the primary map beside its tint.
    const surface=sections.findIndex(c=>c.groups.some(g=>g.id==="main"));
    if(surface>0)sections.unshift(...sections.splice(surface,1));
    const main=sections[0]?.groups.find(g=>g.id==="main");
    if(main){
      const priority=r=>/^_(Color|BaseColor)$/.test(r.key)?0:/^_(MainTex|BaseMap)$/.test(r.key)?1:2;
      main.rows.sort((a,b)=>priority(a)-priority(b));
    }
    for(const cat of sections){
      cat.node=el("div","me-family");
      cat.node.append(el("h4","",cat.label));root.append(cat.node);
      for(const part of cat.groups){
        part.node=el("div","me-block");
        const head=el("div","me-heading");
        part.button=button(part.title,()=>{
          if(filtered())part.folded=!part.folded;
          else if(expanded.has(part.id))expanded.delete(part.id);else expanded.add(part.id);
          filter();
        });
        part.badge=el("small");part.button.append(part.badge);
        part.reset=button("↺",()=>api.resetGroup(part.rows),"me-rewind");
        part.reset.title="还原此组";part.reset.setAttribute("aria-label","还原"+part.title);
        head.append(part.button,part.reset);
        part.body=el("div","me-fields");
        part.rows=part.rows.map(r=>{
          const row=field(r);
          row.search=[cat.label,part.title,r.key,r.label,r.kind==="texture"?"贴图 UV 缩放 偏移":""].join(" ").toLowerCase();
          part.body.append(row.node);
          return row;
        });
        part.node.append(head,part.body);cat.node.append(part.node);
      }
    }
    sync();
    get("groups").replaceChildren(root);
  }
  function sync(){
    if(!group)return;
    const shader=api.edited("shader","")?.shader||group.source.shader||"未指定";
    get("program-name").textContent=shader;get("program-name").title=shader+" · 编辑着色器";
    filter();
  }
  function locate(kind,key){
    setMode("detail");modified=false;get("search").value="";
    for(const part of sections.flatMap(c=>c.groups)){
      const row=part.rows.find(r=>r.key===key&&r.kind===kind);
      if(!row)continue;
      expanded.add(part.id);filter();
      row.node.scrollIntoView({block:"center"});
      row.node.querySelector("input,button,select")?.focus({preventScroll:true});
      break;
    }
  }
  setMode("detail");get("preset-name").value="";
  return {build,sync,locate,mode:setMode,dispose(){
    get("raw").ontoggle=null;
    thumbnails.disconnect();paints.clear();sections=[];group=null;
    get("groups").replaceChildren();get("library").replaceChildren();
  }};
}
