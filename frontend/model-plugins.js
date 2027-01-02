// Recognise fixed data formats. Card-supplied names never select a script or DLL.
export const defaults=Object.freeze({materials:true,overlays:true,faceUnder:true,bodyUnder:true,objects:true,bones:true,hair:true,maker:false,
  clothingHides:true,externalCoat:false,
  heels:true,extra:true,parents:true,dynamics:true,accessoryPhysics:true,hairShadows:true,coverage:true,shape:null,fit:true,breathing:null,shoulders:null});

const adapters=new Map([
  ["com.deathweasel.bepinex.materialeditor","MaterialEditor"],
  ["ksox","KSOX"],
  ["madevil.kk.wtf","KK_WTFix · 按方案解析饰品来源"],
  ["madevil.kk.whateverthefuck","KK_WTFix · 按方案解析饰品来源"],
  ["org.njaecha.plugins.objimport","ObjImport"],
  ["kkabmplugin.abmdata","ABMX"],
  ["com.deathweasel.bepinex.hairaccessorycustomizer","HairAccessoryCustomizer"],
  ["com.deathweasel.bepinex.moreoutfits","MoreOutfits · 方案名称"],
  ["com.bepis.sideloader.universalautoresolver","Sideloader · 资源映射"]
]);

export function preparePreview(info,state) {
  const data=info.compatibility||{};
  const overlays=info.overlays&&{...info.overlays};
  if(overlays){
    if(state.faceUnder===false)delete overlays.FaceUnder;
    if(state.bodyUnder===false)delete overlays.BodyUnder;
  }
  const ik=data.ik?{...data.ik,BreathingEnabled:state.breathing??data.ik.BreathingEnabled,
    ShoulderRotatorEnabled:state.shoulders??data.ik.ShoulderRotatorEnabled}:null;
  const compatibility={hideExtra:state.extra===false,parents:state.parents===false?null:data.parents,
    hairShadows:data.hairShadows&&state.hairShadows!==false,
    bodyMasks:state.coverage===false?null:data.bodyMasks,
    coverage:state.coverage===false?null:data.coverage,
    fullBraMask:state.coverage!==false&&data.fullBraMask===true,
    garments:state.overlays===false?null:data.garments,
    accessoryPhysics:state.accessoryPhysics===false?null:data.accessoryPhysics,boneRoots:data.boneRoots,
    dynamics:state.dynamics===false?null:data.dynamics,shape:(state.shape??data.shape?.enabled)?data.shape:null,
    ik:ik?.BreathingEnabled||ik?.ShoulderRotatorEnabled?ik:null};
  return {...info,overlays,heel:state.heels===false?null:info.heel,notes:[...(info.notes||[])],useOverlays:state.overlays,
    clothingHides:state.clothingHides,externalCoat:state.externalCoat,
    maker:state.materials && state.maker===true ? info.maker : null,
    compatibility,
    objImport:state.objects?info.objImport:null,
    hairAccessories:state.hair?info.hairAccessories:null};
}

export function pluginRows(info,viewer,state) {
  const clothes=Object.keys(info.compatibility?.garments||{}).length;
  const layers=Object.keys(info.overlays||{}).length+clothes;
  const meshes=info.objImport?.meshes?.length||0;
  const hair=Object.keys(info.hairAccessories||{}).length;
  const bones=info.boneCount||0;
  const report=viewer.materialReport;
  const data=info.compatibility||{},stats=viewer.compatStats||{};
  const skin=[];
  if(state.overlays!==false){
    for(const [key,slot,title] of [["faceUnder","FaceUnder","面部底层纹理"],["bodyUnder","BodyUnder","身体底层纹理"]]){
      if(!info.overlays?.[slot])continue;
      const binding=stats.skinUnderlays?.[slot];
      const detail=binding==="atlas"?"已在肤色与妆容前合成":binding==="layer"?"已叠加到皮肤":"当前材质未使用";
      skin.push([key,title,true,"KSOX",detail]);
    }
  }
  const rows=[
    ["materials","MaterialEditor",info.hasMaterialEdits,"材质与贴图",`匹配 ${report.matched} / ${report.total} 条`],
    ["overlays",clothes?"KSOX / KCOX":"KSOX",layers,"覆盖贴图",`读取 ${layers} 层`+(clothes?` · 衣装匹配 ${stats.garmentLayers||0} / ${clothes}`:"")],
    ...skin,
    ["objects","ObjImport",meshes,"自定义模型",`加载 ${viewer.objStats.meshes} / ${meshes} 个网格`],
    ["bones","ABMX",bones,"骨骼调整",info.boneFallback?"载入失败，已回退":`读取 ${bones} 条骨骼数据`],
    ["hair","HairAccessoryCustomizer",hair,"发饰配色、高光和描边",`匹配 ${viewer.hairSlots} / ${hair} 个槽位`]
  ];
  if(state.materials&&report.clothingHides?.length)
    rows.push(["clothingHides","按卡内设置隐藏服装部件",true,report.clothingHides.slice(0,4).join("、"),"已启用"]);
  if(report.externalCoat)
    rows.push(["externalCoat","显示外部仓库外套",true,"手套槽的附加外套","已显示",false]);
  if(info.heel){
    const source={local:"本机配置",archive:"鞋包配置",kk:"KK 同款配置",kks:"KKS 同款配置"}[info.heel.source];
    rows.push(["heels","Stiletto · 高跟鞋",true,source||"鞋型配置",info.heel.name+" · 高度 "+info.heel.height.toFixed(3)]);
  }
  if(info.maker?.length&&state.materials)rows.push(["maker","游戏材质采样",true,"历史队列和阴影参数",`匹配 ${report.maker||0} 个材质实例`,false]);
  if(data.extra)rows.push(["extra","MoreAccessories",true,"扩展饰品",`载入 ${stats.extra} / ${data.extra} 个槽位`]);
  if(data.hairShadows&&report.frontPasses)rows.push(["hairShadows","Hair Shadows Fix",true,"前发材质队列",`${report.frontPasses} 个材质 · 存档覆盖优先`]);
  if(data.fit)rows.push(["fit","Pushup",true,"衣装体型",data.fit.source+(data.fit.applied?(data.fit.advanced?" · 高级":" · 基础"):" · 未应用")]);
  if(data.coverage||data.bodyMasks)rows.push(["coverage","衣装遮罩",true,"身体与内搭",`已解析 ${Object.keys(data.coverage||{}).length+Object.keys(data.bodyMasks||{}).length} 张`]);
  if(data.parentCount)rows.push(["parents","饰品挂点",true,"自定义父骨骼",`匹配 ${stats.parents} / ${data.parentCount} 个`]);
  if(data.accessoryPhysics?.length)rows.push(["accessoryPhysics","Dynamic Bone Editor",true,"饰品骨链",
    `匹配 ${stats.accessoryPhysics||0} / ${data.accessoryPhysics.length} 条`]);
  if(data.dynamics?.length){
    const total=data.dynamics.length;
    const targets=new Set(data.dynamics.map(edit=>edit.slot+"/"+edit.path));
    const repeated=targets.size<total && stats.dynamics<total;
    rows.push(["dynamics","DBDE",true,"动态骨骼",`匹配 ${stats.dynamics} / ${total} 条`+(repeated?" · 含同路径记录":"")]);
  }
  if(data.shape)rows.push(["shape","PregnancyPlus",true,"腹部形变近似",`调整 ${stats.shape} 个网格`,data.shape.enabled===true]);
  if(data.ik){
    const bpm=Math.max(2,Math.min(80,data.ik.BreathingBPM??15));
    rows.push(["breathing","AdvIK · 呼吸",true,"跟随动作播放",`每分钟 ${bpm} 次`,!!data.ik.BreathingEnabled]);
    rows.push(["shoulders","AdvIK · 肩部",true,"抬臂联动","姿势近似",!!data.ik.ShoulderRotatorEnabled]);
  }
  return rows.map(([key,name,available,label,detail,saved])=>{
    const fallback=key==="bones" && info.boneFallback || key==="fit"&&state.fit!==false&&!data.fit.applied;
    const active=!!available && (state[key]??saved??true) && !fallback;
    const status=fallback ? detail : !available ? "当前方案无数据" : active ? detail :
      saved===false&&state[key]==null?(key==="shape"?"默认关闭，可手动开启":"卡内关闭"):"已关闭";
    return {key,name,active,available:!!available,fallback,label:label+" · "+status};
  });
}

export function renderPlugins(info,viewer,state,change) {
  const get=id=>document.getElementById("model-addon-"+id);
  const list=get("list");
  const rows=pluginRows(info,viewer,state);
  list.replaceChildren(...rows.filter(row=>row.available||row.fallback).map(row=>{
    const label=document.createElement("label"), text=document.createElement("span");
    const title=document.createElement("strong"), note=document.createElement("small");
    window.onionI18n.present(title, () => window.onionI18n.status(row.name));
    window.onionI18n.present(note, () => window.onionI18n.status(row.label));
    text.append(title,note);
    const toggle=document.createElement("input");
    toggle.type="checkbox";
    toggle.checked=row.active;
    toggle.disabled=!row.available;
    toggle.dataset.adapter=row.key;
    toggle.onchange=()=>{
      const on=toggle.checked;
      toggle.checked=row.active;
      change({...state,[row.key]:on},row.key);
    };
    label.append(text,toggle);
    return label;
  }));
  if(!list.childElementCount) {
    const note=document.createElement("p");
    note.className="model-addon-note";
    note.textContent="当前方案没有可切换的插件效果。";
    list.append(note);
  }
  const entries=info.plugins||[];
  const {bind, t, text:translate} = window.onionI18n;
  bind(get("summary"),"model.plugin_count",{count:entries.length},"卡内插件记录 · {count}");
  get("details").hidden=!entries.length;
  get("records").replaceChildren(...entries.map(entry=>{
    const item=document.createElement("div"), sub=document.createElement("small");
    const supported=recordSummary(entry,info,viewer,state);
    item.dataset.onionLiteral="";
    item.textContent=entry.id;
    window.onionI18n.present(sub, () => [translate(entry.coordinate?"试穿卡":"角色卡"),window.onionI18n.status(supported||"仅识别记录"),
      t("model.plugin_local",{state:translate(entry.local)},"本机状态：{state}")].join(" · "));
    if (entry.version) item.title=t("model.plugin_version",{version:entry.version},"存档格式版本 {version}");
    item.append(sub);
    return item;
  }));
  get("reset").disabled=Object.keys(defaults).every(k=>state[k]===defaults[k]);
  get("reset").onclick=()=>change({...defaults},"reset");
}

export function recordSummary(entry,info,viewer,state) {
  const id=entry.id.toLowerCase(), data=info.compatibility||{};
  const stats=viewer.compatStats||{};
  const applies=!!info.trialName===!!entry.coordinate;
  const scope=(key,name,total,count)=>{
    if (!applies)return name+" · 试穿时使用服装卡";
    if(!total)return name+" · 当前方案无设置";
    return name+" · "+(state[key]===false?"已关闭":`匹配 ${count} / ${total}`);
  };
  switch(id) {
    case "madevil.kk.ppcam":
      if(!applies)return "PPCAM · 试穿时使用服装卡";
      if(data.coverage?.BodyMask!=="coverage-ppcam-top")return "PPCAM · 当前上衣未使用此遮罩";
      return "PPCAM · 上衣身体遮罩"+(state.coverage===false?"已关闭":"已载入");
    case "kcox":{
      if(!applies)return "KCOX · 试穿时使用服装卡";
      const masks=Object.values(data.coverage||{}).filter(id=>id!=="coverage-ppcam-top").length-(data.recoveredMasks?.length||0);
        const count=Object.keys(data.garments||{}).length;
        if(count)return "KCOX · "+(state.overlays===false?"衣装叠图已关闭":`衣装叠图 ${stats.garmentLayers||0} / ${count}`)+
          (masks>0?(state.coverage===false?" · 遮罩已关闭":` · ${masks} 张遮罩`):"");
      return masks>0?"KCOX · "+(state.coverage===false?"已关闭":`${masks} 张遮罩`):"KCOX · 当前方案无独立遮罩";
    }
    case "com.deathweasel.bepinex.dynamicboneeditor":return scope("accessoryPhysics","饰品骨链",data.accessoryPhysics?.length,stats.accessoryPhysics||0);
    case "com.deathweasel.bepinex.pushup":return !applies?"Pushup · 试穿时使用服装卡":
      !data.fit?"Pushup · 当前方案未启用":state.fit===false?"Pushup · 已关闭":
      "Pushup · "+data.fit.source+(data.fit.applied?"已应用":"未应用");
    case "moreaccessories":return scope("extra","扩展饰品",data.extra,stats.extra);
    case "aaaaaaaaaaaa_data":return scope("parents","饰品挂点",data.parentCount,stats.parents);
    case "org.njaecha.plugins.dbde":return scope("dynamics","动态骨骼",data.dynamics?.length,stats.dynamics);
    case "orange.spork.advikplugin":{
      if(!data.ik||entry.coordinate)return "AdvIK · 未读取到姿势设置";
      const on=[];
      if(state.breathing??data.ik.BreathingEnabled)on.push("呼吸");
      if(state.shoulders??data.ik.ShoulderRotatorEnabled)on.push("肩部");
      const hints=!!data.ik.SpineStiffness||Object.keys(data.ik).some(k=>k.startsWith("Enable")&&data.ik[k]);
      return "AdvIK · "+(on.length?on.join("、")+"近似":"呼吸和肩部关闭")+(hints?" · 其他 IK 提示未复现":"");
    }
    default:return entry.detail||adapters.get(id);
  }
}
