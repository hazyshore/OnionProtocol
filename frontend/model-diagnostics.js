import {recordSummary} from "./model-plugins.js";
import {shaderFamily} from "./model-materials.js";

const clean=s=>String(s??"").replace(/(?:[a-z]:[\\/]|\\\\)[^\n]*/ig,"[本地路径]").slice(0,350);
const list=items=>[...new Set(items.filter(Boolean).map(clean))].slice(0,80);
const names=a=>a.length?a.join("、"):"无";
const fail=s=>s==="failed"||String(s).startsWith("error:");

// Always read the current draw bindings. A card record, an installed plugin
// and a shader bound to a renderer are three different pieces of evidence.
export function inspectModel({meshes,info,report,settings,viewer,warnings,engine,layout,notice}){
  const rows=[],issues=[],materials=new Set(),roles=new Map(),unknown=[],textures=[],hair=[],shaders=new Set();
  const add=(label,value,details=[],review=false)=>{
    rows.push({label,value,details:list(details),review});
    if(review)issues.push(label);
  };
  let iris=0,white=0,embedded=0,depthOnly=0,visible=0,linear=0,hairCount=0,copies=0,groups=0;
  const bindings=[],gazeSides=new Set();
  for(const m of meshes){
    const name=m.userData.sourceName,role=m.userData.previewPart.role;
    if(m.visible)visible++;
    roles.set(role,(roles.get(role)||0)+1);
    for(const g of m.geometry.groups){
      const mat=m.material[g.materialIndex];
      if(!mat)continue;
      groups++;
      const u=mat.userData;
      if(u.eyePass===1){white++;if(name==="cf_O_face")embedded++;}
      if(u.eyePass===2||u.irisDepthOnly)iris++;
      if(u.irisDepthOnly)depthOnly++;
      if(u.gazeSide===1||u.gazeSide===2)gazeSides.add(u.gazeSide);
      if(bindings.length<512)bindings.push({mesh:clean(name),slot:g.materialIndex,material:clean(u.name),shader:clean(u.shader),
        draw:u.draw,eye:u.eyePass||0,gazeSide:u.gazeSide||0,blend:mat.transparent,depthWrite:mat.depthWrite,cutoff:mat.alphaTest,
        opacity:mat.opacity,linear:!!mat.defines.OP_LINEAR_MAIN,copy:!!u.copy});
      if(materials.has(mat))continue;
      materials.add(mat);
      if(u.copy)copies++;
      if(mat.defines.OP_LINEAR_MAIN)linear++;
      if(u.shader)shaders.add(clean(u.shader));
      if(u.shader&&shaderFamily(u.shader,info.game,info.kkltVersion)==="fallback")unknown.push(u.shader);
      if(mat.defines.OP_HAIR){
        hairCount++;
        if(mat.transparent&&mat.opacity===1&&!mat.depthWrite&&!u.copy)hair.push(name+" · "+u.name);
      }
      for(const [key,record] of u.textureSlots||[])textures.push({target:clean(name+" · "+key),state:record.status});
    }
  }
  const native=engine==="ready"?layout?.renderStatus:null;
  const recovered=native?.recovered||0;
  const missing=!((roles.get("head")||info.hiddenHead)&&roles.get("body"));
  const roleName={head:"头部",body:"身体",hair:"发型",clothes:"衣装",clothesPart:"衣装分件",accessory:"饰品"};
  add("模型网格",visible+" / "+meshes.length+" 可见",[
    ...[...roles].map(([k,n])=>(roleName[k]||k)+" · "+n),
    recovered?"Unity 额外补载 "+recovered+" 件衣装":"",
    info.hiddenHead?"已匹配 No Head 替换。卡片主动隐藏原版头部。":"",
    missing?"未找到独立头部或身体网格，请核对头模与身体资源。":""],missing);
  const faulty=textures.filter(t=>t.state!=="已载入");
  const warningsAll=list([...(info.notes||[]),...(warnings||[])]);
  const resources=warningsAll.filter(w=>/缺失|缺少|未找到|不可用|超过读取预算|未能|未索引|失败|找不到|无法解析/.test(w));
  add("贴图引用",textures.length?(textures.length-faulty.length)+" / "+textures.length+" 已载入":"无贴图引用",
    [...faulty.map(t=>t.target+" · "+t.state),"线性色彩主贴图 · "+linear+" 个材质","统计已请求的贴图引用，同一贴图可用于多个材质。"],faulty.length>0);
  const emptyEyes=info.emptyPupils?.L&&info.emptyPupils?.R&&!iris&&!depthOnly;
  const badEye=!info.hiddenHead&&!emptyEyes&&(iris===0||white===0);
  if(!info.hiddenHead&&info.game==="kk"){
    const expected=Number(!info.emptyPupils?.L)+Number(!info.emptyPupils?.R);
    add("视线材质",emptyEyes?"卡片关闭独立虹膜":gazeSides.size+" / 2 侧绑定",[
      gazeSides.size?"已绑定 "+[...gazeSides].sort().map(n=>n===1?"左眼":"右眼").join("、"):"没有独立的视线材质绑定。",
      info.recoveredEyes&&gazeSides.size?"控制器来自头模组件。":"",
      "按实际绘制组统计。眼球是否移动还取决于视线模式、贴图和遮挡。"
    ],!emptyEyes&&gazeSides.size<expected);
  }
  add("眼睛遮罩",info.hiddenHead?"头部已隐藏":emptyEyes?"卡内关闭虹膜":depthOnly?"深度回退":badEye?"需核对":embedded?"合并眼白":"独立眼白",info.hiddenHead?["No Head 替换无需原版眼睛遮罩。"]:emptyEyes?["左右眼均选择了空贴图，保留头模绘制的眼睛。"]:[
    depthOnly?"没有独立眼白，已改用网格深度遮挡 "+depthOnly+" 组虹膜。请核对闭眼效果。":"",
    "眼白绘制组 "+white+" · 虹膜绘制组 "+iris,
    viewer.hasEyelids?"可控制眼睑开合":"未找到眼睑开合数据",
    depthOnly?"已找到虹膜网格。眼白可能包含在头模中。":badEye?"未配齐眼白和虹膜。部分头模直接绘制眼睛，请对照预览。":"已识别遮罩结构，实际遮挡效果请用睁眼和闭眼检查。"],badEye);
  add("发片遮挡",hair.length?hair.length+" 项需核对":hairCount+" 个发型材质",[
    ...hair,hair.length?"这些发片使用透明队列且不写深度。若出现穿透，请核对材质设置。":"未发现实色发片关闭深度写入的情况。"],hair.length>0);
  const r=report;
  add("材质编辑",settings.materials===false?"已关闭":r.total?r.matched+" / "+r.total+" 匹配":"无记录",
    ["其他状态或隐藏 "+r.inactive+" · 未定位 "+r.skipped,"材质 "+materials.size+" · 副本 "+copies+" · 绘制组 "+groups,
    ...r.rows.filter(x=>!x.inactive).map(x=>x.name+" × "+x.count+" · "+x.reason),
    ...r.rows.filter(x=>x.inactive).map(x=>x.name+" × "+x.count+" · "+x.reason)],r.skipped>0);
  const materialAudit={matched:r.matched,inactive:r.inactive,unresolved:r.skipped,total:r.total,
    truncated:r.rows.length>512,groups:r.rows.slice(0,512).map(x=>({
      object:x.object,slot:x.slot,name:clean(x.name),reason:clean(x.reason),inactive:x.inactive,count:x.count,indices:x.indices,
      target:x.target?{id:x.target.id,guid:clean(x.target.guid),missing:!!x.target.missing}:undefined
    }))};
  const stats=viewer.compatStats||{},data=info.compatibility||{};
  const garmentCount=Object.keys(data.garments||{}).length,chainCount=data.accessoryPhysics?.length||0;
  const adapters=[];
  function check(label,total,count,enabled){
    if(total)adapters.push({label,total,count:enabled?count:0,enabled});
  }
  check("衣装叠图",garmentCount,stats.garmentLayers||0,settings.overlays!==false);
  check("饰品骨链",chainCount,stats.accessoryPhysics||0,settings.accessoryPhysics!==false);
  check("饰品挂点",data.parentCount,stats.parents||0,settings.parents!==false);
  if(adapters.length){
    const pending=adapters.filter(x=>x.enabled&&x.count<x.total);
    add("插件绑定",pending.length?pending.length+" 项待复核":"已检查 "+adapters.length+" 项",
      [...adapters.map(x=>x.label+" · "+(x.enabled?x.count+" / "+x.total:"已关闭")),
        "主贴图替换、衣装状态或缺少骨骼组件都可能使部分记录不参与当前绘制。"],pending.length>0);
  }
  const fallback=native?.fallback||[];
  const kkltBound=(native?.shaders||[]).filter(name=>name.startsWith("KKLT/"));
  const kkltMissing=fallback.filter(name=>name.startsWith("KKLT/"));
  if(kkltBound.length||kkltMissing.length)add("KKLT 着色器",kkltBound.length+" 种已绑定",[
    ...(info.kkltVersion?["NightOwlZzz.KKLT "+info.kkltVersion]:[]),
    ...kkltBound,...kkltMissing.map(name=>name+" · 兼容材质"),
    kkltMissing.length?"请检查 KK 的 NightOwlZzz.KKLT 和 MaterialEditor。":"",
    "统计载入角色时的 Unity 绑定，不含之后的临时试改。"],kkltMissing.length>0);
  const azBound=(native?.shaders||[]).filter(name=>name.startsWith("Az/"));
  const azMissing=fallback.filter(name=>name.startsWith("Az/"));
  if(azBound.length||azMissing.length)add("AZ 着色器",azBound.length+" 种已绑定",[
    ...azBound,...azMissing.map(name=>name+" · 兼容材质"),
    azMissing.length?"请检查对应游戏版本的 Az.Shader 模组及 MaterialEditor。旧版还需 StandardMigrationToV5。":"",
    "统计载入角色时的 Unity 绑定，不含之后的临时试改。"],azMissing.length>0);
  if(native?.recovered)add("上衣补载",native.recovered+" 个绘制层",[
    "基础网格解析后另行匹配 "+(native.topEdits?.length||0)+" 条材质属性。仅统计实际写入的属性。"
  ]);
  const draft=[...viewer.materialSession.groups.values()].some(g=>g.changes?.length);
  const routes={faceOutline:"保留脸部轮廓",layeredAlpha:"保留衣料透明层",cutoutHair:"保留发片裁剪",paintedHairTint:"保留发饰主色"};
  const automatic=(native?.alignedReasons||[]).map(reason=>routes[reason]).filter(Boolean);
  const assisted=[["contours","脸部描边"],["alphaRepairs","透明混合"],["cutouts","发片裁剪"],["maskDyes","遮罩染色"]]
    .filter(([key])=>native?.[key]>0).map(([key,label])=>label+" "+native[key]+" 组");
  const shaderValue=engine==="webgl"?"WebGL 兼容模式":engine==="error"?"Unity 启动失败":
    !native?engine==="starting"?"读取中":"未返回数据":draft?"材质试改中":native.bound+" / "+native.total+" 原生";
  add("着色器",shaderValue,[
    engine==="error"?notice:"",
    native?"自动选择 · 原生绑定 "+native.bound+" / "+native.total+" 个绘制组，含原版服装。":"",
    native?.requested?"指定着色器匹配 "+native.matched+" / "+native.requested+" 组":"",
    native?.bound?"已绑定 · "+names(native.shaders||[]):"",
    assisted.length?"原生材质辅助处理 · "+assisted.join("、"):"",
    automatic.length?"自动兼容 · "+automatic.join("、"):"",
    fallback.length?"沿用兼容材质 · "+names(fallback):"",
    unknown.length?"兼容材质近似 · "+names(list(unknown)):"",
    draft?"试改期间仅列出初始绑定。":"",
    "模型引用 · "+names([...shaders])],!!(engine==="error"||unknown.length||fallback.length));
  const entries=info.plugins||[],unmapped=entries.filter(e=>!recordSummary(e,info,viewer,settings));
  const live=engine==="ready"?Object.entries(layout?.plugins||{}):[];
  const failed=live.filter(([,status])=>fail(status));
  const reduced=native?.identity&&!(native.file&&native.reload&&native.coordinate);
  add("插件与存档",failed.length?failed.length+" 个加载失败":reduced?"事件回退":entries.length+" 条存档",[
    ...failed.map(([k,v])=>k+" · "+v),
    reduced?"游戏原生读卡或事件链未完成，部分依赖角色或衣装事件的插件可能不生效。":"",
    native?"游戏读卡 "+(native.file?"已绑定":"未确认")+" · 重载事件 "+(native.reload?"已收到":"未确认")+" · 衣装事件 "+(native.coordinate?"已收到":"未确认"):"",
    live.length?"预览模块 "+live.filter(([,v])=>v!=="off"&&v!=="unused"&&!fail(v)).length+" 个已载入":"",
    "仅识别存档 "+unmapped.length+" 条。此项不代表插件缺失。",
    ...unmapped.map(x=>x.id)],failed.length>0||!!reduced);
  add("资源提示",resources.length?resources.length+" 条需核对":"无缺失提示",resources.length?resources:["未收到读取失败或资源缺失提示。"],resources.length>0);
  return {schema:"onion.preview.v1",game:info.game,outfit:info.outfit,engine,
    rows,issues,bindings,bindingCount:groups,materialAudit,adapters,initialNative:native||null,warnings:warningsAll,
    plugins:live.map(([key,state])=>({key:clean(key),state:clean(state)}))};
}

export function displayDiagnostics(root,report){
  const el=(tag,value)=>{const node=document.createElement(tag);if(value!=null)window.onionI18n.present(node,()=>window.onionI18n.status(String(value)));return node;};
  const previous=new Set([...root.querySelectorAll("details[open]")].map(d=>d.dataset.section));
  const title=el("div");title.className="model-check-title";
  title.append(el("strong",report.issues.length?report.issues.length+" 项需核对":"未发现已知异常"),
    el("small",(report.game||"").toUpperCase()+" · "+(report.engine==="ready"?"Unity":report.engine==="webgl"?"WebGL":"准备状态")));
  const sections=report.rows.map(row=>{
    const block=el("details"),heading=el("summary");
    block.dataset.section=row.label;block.open=previous.has(row.label);
    block.dataset.review=String(row.review);
    heading.append(el("span",row.label),el("b",row.value));
    block.append(heading,...row.details.map(s=>el("p",s)));
    return block;
  });
  root.replaceChildren(title,...sections);
}
