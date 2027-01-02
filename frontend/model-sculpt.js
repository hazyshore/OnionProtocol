import {coverControls,coverSession,previewCover} from "./model-cover.js";
import {partLibrary} from "./model-part-library.js";
import {assemblyPanel,garmentChanges} from "./model-assembly.js";
// Game indices are stable across KK and KKS. Display percentages, but
// keep authored float32 values untouched until a field is actually edited.
export const sections={
 face:[
  ["整体","面部宽度 上脸前后 上脸上下 上脸大小 下脸前后 下脸宽度"],
  ["下颌","下颌底部上下 下颌底部前后 下颌上下 下颌宽度 下颌前后 下巴尖上下 下巴尖前后 下巴尖宽度"],
  ["脸颊","颧骨宽度 颧骨前后 脸颊宽度 脸颊前后 脸颊上下"],
  ["眉毛","眉毛上下 眉毛横向位置 眉毛角度 眉毛内侧形状 眉毛外侧形状"],
  ["眼睑","上眼睑形状Ⅰ 上眼睑形状Ⅱ 上眼睑形状Ⅲ 下眼睑形状Ⅰ 下眼睑形状Ⅱ 下眼睑形状Ⅲ"],
  ["眼型","眼睛上下 眼睛横向位置 眼睛前后 眼睛角度 眼睛高度 眼睛宽度 内眼角左右 外眼角上下"],
  ["鼻子","鼻尖高度 鼻子上下 鼻梁高度"],
  ["嘴巴","嘴巴上下 嘴巴宽度 嘴巴前后 上唇形状 下唇形状 嘴角形状"],
  ["耳朵","耳朵大小 耳朵角度·Y 耳朵角度·Z 耳朵上部形状 耳朵下部形状"]
 ],
 body:[
  ["整体","身高 头部大小 颈部宽度 颈部厚度"],
  ["胸部","胸部大小 上下位置 左右张角 左右位置 上下角度 前伸程度 胸部形状 乳晕隆起 乳头宽度 乳头高度"],
  ["躯干","肩部宽度 肩部厚度 上身宽度 上身厚度 下身宽度 下身厚度 腰线位置 腹部"],
  ["腰臀","腰部上宽 腰部上厚 腰部下宽 腰部下厚 臀部大小 臀部角度"],
  ["腿部","大腿上宽 大腿上厚 大腿下宽 大腿下厚 膝下宽度 膝下厚度 小腿围 脚踝宽度 脚踝厚度"],
  ["肩臂","肩宽 肩厚 上臂宽度 上臂厚度 肘部宽度 肘部厚度 前臂"]
 ]
};
const categories=["无","发饰","头饰","面饰","颈胸","背部","腰部","腿部","肩臂","手持","其他"];
const anchors={head:"头上",hair_pin:"发夹",headtop:"头顶",headside:"头侧",headflont:"额前",headback:"后脑",megane:"眼镜",neck:"颈部",bust:"胸前",back:"背部",waist:"腰部",ear_L:"左耳",ear_R:"右耳",hand_L:"左手",hand_R:"右手",shoulder_L:"左肩",shoulder_R:"右肩"};
const clone=x=>structuredClone(x);
const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
function empty(index){
 return {index,source:-1,type:120,id:0,parent:"",move:Array.from({length:6},(_,i)=>Array(3).fill(i%3===2?1:0)),
  color:Array.from({length:4},()=>[1,1,1,1]),hide:0,noShake:false};
}
function slotValue(s,i){
 const x=empty(i);
 if(!s||s.type===120)return x;
 for(const k of ["source","type","id","parent","hide","noShake"])x[k]=s[k];
 for(const k of ["move","color"])x[k].forEach((v,j)=>{if(s[k]?.[j]?.length===v.length)x[k][j]=s[k][j].slice()});
 return x;
}
export function sculptChanges(base,state){
 const shapes=[],slots=[];
 for(const area of ["face","body"])state[area]?.forEach((value,index)=>{
  if(value!==base[area][index])shapes.push({area,index,value});
 });
 state.slots.forEach((s,i)=>{if(!equal(s,base.slots[i]??empty(i)))slots.push(s)});
 const garments=garmentChanges(state.outfit);
 const hair=hairChanges(state);
 return {shapes,slots,...(garments.length?{garments}:{}),...(hair.length?{hair}:{})};
}
function hairChanges(state){
 return (state?.hairEdits||[]).filter(Boolean).map(({label,...edit})=>edit);
}
const by=id=>document.getElementById("sc-"+id);
function el(tag,className="",text=""){
 const e=document.createElement(tag);e.className=className;e.textContent=text;return e;
}
function button(label,click,tip=""){
 const b=el("button","share-button",label);
 b.type="button";b.onclick=click;
 if(tip){b.title=tip;b.setAttribute("aria-label",tip)}
 return b;
}
function select(title,rows,value,change){
 const input=el("select");
 input.setAttribute("aria-label",title);
 for(const [id,name] of rows)input.add(new Option(name,id));
 input.value=String(value);
 input.onchange=()=>change(input.value);
 return input;
}
function field(title,...controls){
 const row=el("div","sc-field");row.append(el("span","",title),...controls);return row;
}
function number(title,value,min,max,step,update){
 const input=el("input");input.type="number";input.setAttribute("aria-label",title);
 Object.assign(input,{min,max,step,value});
 input.onchange=()=>{
  const n=input.valueAsNumber;
  if(!Number.isFinite(n))input.value=value;
  else {value=Math.min(max,Math.max(min,n));input.value=value;update(value)}
 };
 return input;
}
const percent=n=>Math.round(n*10000)/100;
const hex=c=>"#"+c.slice(0,3).map(v=>Math.min(255,Math.max(0,Math.round(v*255))).toString(16).padStart(2,"0")).join("");
const code=i=>String(i+1).padStart(2,"0");

export function sculptPanel(api,view,apply,present,editor=()=>null){
 const style=coverControls(null,()=>run("preview"));
 document.getElementById("as-footer").prepend(style.node);
 const fields=by("fields"),scroll=by("scroll"),work=by("work");
 let base,state,applied,saved,info,file,mode,group,index,handle,source,catalog,parents,names;
 let history=[],future=[],busy=false,notice="",revision=0;
 let query="",matches=[],retainMove=false,retainColor=false,lookup=0;
 let expanded=false,showSettings=false;
 const panel=document.getElementById("model-material"),host=by("slots");
 const meButton=id=>document.getElementById("me-"+id);
 let drawing=false,transformOpen=false,slotSync=null;
 const editingSlots=()=>!!base&&index>=0;
 const replacing=i=>{
  const a=state.slots[i]??empty(i),b=applied.slots.find(x=>x.index===i)??base.slots[i]??empty(i);
  return a.source!==b.source||a.type!==b.type||a.id!==b.id||a.guid!==b.guid||!equal(a.import,b.import);
 };
 const nothing={shapes:[],slots:[]};
 const changes=()=>sculptChanges(base,state);
 let parts=[];
 const library=partLibrary(api,()=>base&&!busy?{base,state,info,parts,pending:!equal(changes(),applied)}:null,
  (asset,target)=>run(false,{asset,target}));
 meButton("add-object").addEventListener("click",()=>library.open());
 const assembly=assemblyPanel(api,edits=>{
  if(!base||busy)return;
  edit(()=>{for(const entry of edits)state.outfit[entry.index]=entry.id==null?null:entry});
 },{
  hair(entries){
   if(!base||busy)return;
   edit(()=>{for(const x of entries)state.hairEdits[x.index]=x.id==null?null:x});
  },
  slot(i,part){
   if(!base||busy||i<0||i>state.slots.length||i>=512)return;
   edit(()=>{
    const item=part&&clone(part);
    state.slots[i]=item===undefined?clone(base.slots[i]??empty(i)):item?
     {...empty(i),...item,...(item.import?slotValue(item,i):{}),index:i,source:-1}:empty(i);
   });
  },
  transform(i){
   transformOpen=true;
   document.getElementById("model-tab-material").click();
   chooseSlot(i);
   host.querySelector(".sc-transform")?.scrollIntoView({block:"nearest"});
  }
 });
 const dirty=()=>base&&!equal(changes(),saved);
 function materialStep(redoing){
  const step=editor()?.history?.(redoing);
  const latest=(redoing?future:history).at(-1);
  if(step&&step.stamp>=(latest?.stamp??0))return step;
 }
 // At most one sampler request in flight. A late response from the previous
 // outfit must never animate the current card or supersede an undo.
 let live=false,queued=null,reading=false,signature="",timer;
 function preview(shapes){
  if(!live||busy)return;
  const key=JSON.stringify(shapes);
  if(key===signature)return;
  signature=key;
  const fields=new Map(shapes.map(e=>[e.area+e.index,e]));
  for(const {area,index} of applied.shapes){
   if(!fields.has(area+index))fields.set(area+index,{area,index,value:base[area][index]});
  }
  queued={owner:info.id,values:[...fields.values()]};
  if(!reading&&!timer)timer=requestAnimationFrame(sample);
 }
 async function sample(){
  timer=0;
  if(!queued||reading)return;
  const {owner,values}=queued;queued=null;reading=true;
  try{
   const pose=values.length?await api.ModelSculptPose(owner,values):{};
   if(owner===info?.id&&!busy&&(!queued||queued.values.length))present(pose);
  }catch{
   if(owner===info?.id&&!busy){live=false;notice="实时调整暂不可用，点「应用到预览」查看效果。";refresh()}
  }finally{
   reading=false;
   if(queued&&!timer)timer=requestAnimationFrame(sample);
  }
 }
 function refresh(){
  if(!base)return;
  const draft=changes(),pending=!equal(applied,draft),n=draft.shapes.length,m=draft.slots.length;
  window.onionDrafts?.set("model",!equal(draft,saved));
  const clothes=draft.garments?.length||0,hair=draft.hair?.length||0;
  const summary=[n&&"形态 "+n+" 项",hair&&"发型 "+hair+" 项",m&&"饰品 "+m+" 槽",clothes&&"衣装 "+clothes+" 槽"].filter(Boolean).join(" · ")||"恢复原卡";
  const me=editor(),materials=me?.count||0;
  meButton("add-object").disabled=busy||!!me?.locked||!!me?.pendingPreview;
  preview(draft.shapes);
  for(const key of ["undo","redo"]){
   const stack=key==="undo"?history:future;
   const step=materialStep(key==="redo");
   by(key).disabled=busy||!stack.length;
   meButton(key).disabled=busy||!!me?.locked||!step&&!stack.length;
   meButton(key).title=(key==="undo"?"撤销":"重做")+(step?(step.slot==null?"材质改动":"槽位 "+code(step.slot)+" 的材质改动"):"形态与槽位调整");
  }
  by("reset").textContent="还原形态";
  by("reset").disabled=!n;
  by("apply").disabled=busy||!pending;
  by("save").disabled=busy||pending||(materials?!me.canSave:!info.editableTrial&&!n&&!m&&!clothes&&!hair);
  meButton("save").disabled=by("save").disabled||!!me?.locked;
  meButton("apply").hidden=!pending;
  meButton("apply").disabled=busy||!!me?.locked;
  meButton("reset").hidden=pending;
  const note=meButton("draft");
  note.textContent=pending?(notice||summary+"待应用"):!materials?notice:"";
  note.hidden=!note.textContent;
  assembly.sync(state,notice||(pending?summary+" · 待应用":clothes||hair||m?"已应用 · "+summary:""),
   applied.garments,!busy&&!pending&&!me?.locked&&(!materials||me.canSave));
  by("status").textContent=notice||((n||m||clothes||hair||pending||materials)?
   summary+" · 材质 "+materials+" 项"+(pending?" · 待应用":""):
   (live?"形态可实时预览，确认调整后点「应用到预览」。":"调整后点「应用到预览」，另存保留原卡面。"));
  for(const b of by("modes").children){
   b.setAttribute("aria-pressed",String(mode===b.dataset.mode));
   b.disabled=!base[b.dataset.mode];
  }
 }
 function remember(previous=state){
  history.push({state:clone(previous),stamp:performance.now()});if(history.length>40)history.shift();
  editor()?.forgetRedo();
  future=[];notice="";
 }
 function edit(fn,render=true){
  remember();fn();
  if(render)draw();else refresh();
 }
 function travel(from,to){
  const step=!panel.hidden&&materialStep(from===future);
  if(step){
   step.run();
   if(step.slot!=null&&step.slot!==index)chooseSlot(step.slot);
   else if(step.slot!=null)drawSlots();
   return;
  }
  if(!from.length)return;
  to.push({state,stamp:performance.now()});state=from.pop().state;notice="";draw();
 }
 by("undo").onclick=()=>travel(history,future);
 by("redo").onclick=()=>travel(future,history);
 by("reset").onclick=()=>edit(()=>{state.face=clone(base.face);state.body=clone(base.body)});
 for(const b of by("modes").children)b.onclick=()=>{
  if(mode===b.dataset.mode)return;
  mode=b.dataset.mode;group=0;scroll.scrollTop=0;draw();view();
 };
 function shapes(){
  const groups=sections[mode],values=state[mode],initial=base[mode];
  const tabs=el("div","sc-groups");
  let offset=0;
  groups.forEach(([name,labels],g)=>{
   const count=labels.split(" ").length;
   const b=button(name,()=>{group=g;draw()});
   b.setAttribute("aria-pressed",String(g===group));
   b.toggleAttribute("data-edited",values.slice(offset,offset+count).some((x,j)=>x!==initial[offset+j]));
   tabs.append(b);offset+=count;
  });
  fields.append(tabs);
  offset=groups.slice(0,group).reduce((n,x)=>n+x[1].split(" ").length,0);
  const heading=el("div","sc-head");heading.append(el("strong","",groups[group][0]),
   button("还原本组",()=>edit(()=>{for(let j=0;j<labels.length;j++)values[offset+j]=initial[offset+j]})));
  fields.append(heading);
  const labels=groups[group][1].split(" ");
  labels.forEach((name,j)=>{
   const i=offset+j,start=initial[i],row=el("div","sc-shape"),track=el("div","sc-track"),bar=el("input");
   const wide=base.unlocked,lo=Math.min(0,Math.floor(percent(start))),hi=Math.max(100,Math.ceil(percent(start)));
   Object.assign(bar,{type:"range",min:lo,max:hi,step:.1,value:percent(values[i])});
   bar.setAttribute("aria-label",name);bar.dataset.shape=mode+i;
   const reset=button("↺",()=>edit(()=>values[i]=start),"还原"+name+"到 "+percent(start));
   function update(v){
    values[i]=v/100;
    reset.disabled=values[i]===start;
    row.toggleAttribute("data-edited",!reset.disabled);
    bar.min=Math.min(lo,v);bar.max=Math.max(hi,v);bar.value=v;
    track.style.setProperty("--origin-factor",((percent(start)-Number(bar.min))/(bar.max-bar.min)));
    refresh();
   }
   const num=number(name+"数值",percent(values[i]),wide?-500:0,wide?500:100,.1,n=>edit(()=>update(n),false));
   let dragging=false;
   bar.oninput=()=>{
    if(!dragging){remember();dragging=true}
    num.value=bar.value;update(Number(bar.value));
   };
   bar.onchange=bar.onblur=()=>{dragging=false};
   // Do not quantize the original float when drawing or resetting.
   reset.disabled=values[i]===start;
   row.toggleAttribute("data-edited",!reset.disabled);
   bar.min=Math.min(lo,percent(values[i]));bar.max=Math.max(hi,percent(values[i]));bar.value=percent(values[i]);
   track.style.setProperty("--origin-factor",((percent(start)-Number(bar.min))/(bar.max-bar.min)));
   track.append(bar);row.append(el("span","",name),track,num,reset);fields.append(row);
  });
  fields.append(el("p","sc-note","短线标记原卡数值。"+(base.unlocked?"数字框可输入超出 0–100 的值。":"")+"脸型与体型由所有衣装共用。"));
  if(mode==="body"&&group===1&&info.compatibility?.fit?.applied)fields.append(el("p","sc-note","当前衣装的 Pushup 会进一步调整预览体型。"));
 }
 function materialBlock(){
  const box=el("section","sc-material");
  const me=editor();
  if(replacing(index)){
   panel.setAttribute("data-unbound-slot","");
   box.append(el("p","","应用饰品更换后，可编辑新饰品的材质。"));return box;
  }
  const link=me?.link(index);
  if(!link){
   panel.setAttribute("data-unbound-slot","");
   box.append(el("p","",me?"当前槽没有可编辑的材质。":"正在读取材质…"));return box;
  }
  const {row,rows}=link,{target,group:mat}=row;
  const heading=el("div","sc-head");
  const hinge=button(target.hidden?"显示":"隐藏",()=>{
   notice="";link.toggle();draw();
  });
  hinge.id="sc-visibility";hinge.disabled=link.readonly;
  hinge.title=(target.hidden?"显示":"隐藏")+"渲染器 "+target.name;
  const label=el("strong","",mat?.name||target.name);
  label.title=target.name;
  heading.append(label,hinge);
  box.append(heading);
  if(rows.length>1){
   const options=rows.map(({target,group},i)=>[i,(group?.name||"未载入")+" · "+target.name]);
   box.append(select("渲染器与材质",options,rows.indexOf(row),i=>{link.choose(+i);draw()}));
  }
  if(target.dormant||link.readonly||!mat){
   box.append(el("p","",link.readonly?"请在衣装中开启「应用卡内材质」。":"卡内隐藏的渲染器需设为显示后另存并重开。"));return box;
  }
  const colors=el("div","sc-swatches");
  const syncs=[];
  for(const prop of link.colors){
   const input=el("input"),cell=el("div"),name=el("label","",prop.label);
   input.type="color";input.value=prop.value;input.dataset.meColor=prop.key;
   input.setAttribute("aria-label","材质"+prop.label);
   const reset=button("↺",()=>{notice="";prop.reset();input.value=prop.value;sync()},"还原材质"+prop.label);
   const sync=()=>{
    reset.disabled=!prop.changed;cell.toggleAttribute("data-edited",prop.changed);
    name.title=prop.key+" · "+prop.value;
   };
   input.oninput=()=>{notice="";prop.set(input.value);sync()};
   input.onchange=()=>{if(input.value!==prop.value)input.oninput()};
   syncs.push(()=>{if(input.value!==prop.value)input.value=prop.value;sync()});
   sync();name.prepend(input);cell.append(name,reset);colors.append(cell);
  }
  slotSync=()=>{
   if(me.selected!==target||me.selectedMaterial!==mat)return;
   if(link.shader!==me.shader){drawSlots();return}
   hinge.textContent=target.hidden?"显示":"隐藏";
   for(const sync of syncs)sync();
  };
  if(colors.childElementCount)box.append(colors);
  if(new Set(mat.bindings.map(b=>b.renderer)).size>1)box.append(el("p","","同槽多个渲染器共用此材质。"));
  return box;
 }
 function slots(){
  const fields=host;
  const list=state.slots;
  index=Math.min(index,list.length-1);
  const s=list[index],occupied=s&&s.type!==120;
  const name=x=>x.type===120?"空槽":x.guid||x.import?x.label:(x.source>=0&&names.get(x.source))||
    catalog.find(a=>a.type===x.type&&a.id===x.id)?.name||"类型 "+x.type+" · "+x.id;
  const head=el("div","sc-head");
  const items=list.map((x,i)=>[i,code(i)+" · "+name(x)]);
  const used=items.filter(([i])=>list[i].type!==120);
  const choicesByUse=[[-1,"饰品槽 · 已用 "+used.length],...used,...items.filter(([i])=>list[i].type===120)];
  const picker=select("当前饰品槽",choicesByUse,index,i=>chooseSlot(+i));
  picker.id="sc-slot-picker";
  picker.title=picker.selectedOptions[0]?.textContent||"选择饰品槽";
  const gridToggle=button(expanded?"收起":"全部 "+list.length,()=>{expanded=!expanded;drawSlots()});
  gridToggle.setAttribute("aria-expanded",String(expanded));
  head.append(picker,gridToggle);
  for(const n of [1,10]){
   const b=button("+"+n,()=>edit(()=>{
    index=list.length;
    for(let j=0;j<n;j++)list.push(empty(list.length));
   }),"增加 "+n+" 个饰品槽");
   b.disabled=list.length+n>512;head.append(b);
  }
  fields.append(head);
  const grid=el("div","sc-slots");
  list.forEach((x,i)=>{
   const b=button(code(i),()=>chooseSlot(i),"槽位 "+code(i)+" · "+name(x));
   b.dataset.slot=i;
   b.setAttribute("aria-pressed",String(i===index));
   b.toggleAttribute("data-filled",x.type!==120);
   b.toggleAttribute("data-edited",!equal(x,base.slots[i]??empty(i)));
   grid.append(b);
  });
  grid.hidden=!expanded;fields.append(grid);
  if(!s)return;
  if(!occupied)panel.setAttribute("data-unbound-slot","");
  const title=el("div","sc-head"),label=el("strong","","槽位 "+code(index)+" · "+name(s));
  label.title=label.textContent;
  const clear=button("清空",()=>edit(()=>list[index]=empty(index)));clear.disabled=!occupied;
  const reset=button("还原",()=>edit(()=>list[index]=clone(base.slots[index]??empty(index))));
  reset.disabled=equal(s,base.slots[index]??empty(index));title.append(label,clear,reset);
  if(occupied)fields.append(materialBlock());
  const settings=el("details","sc-more sc-settings");
  settings.open=showSettings||!occupied;
  settings.ontoggle=()=>{if(settings.isConnected&&occupied)showSettings=settings.open};
  settings.append(el("summary","",occupied?"更换、复制与基础染色":"添加饰品"),title);
  fields.append(settings);
  const kinds=categories.map((label,i)=>[120+i,label]).filter(([k])=>k===120||catalog.some(x=>x.type===k));
  if(!kinds.some(([k])=>k===s.type))kinds.push([s.type,"卡内类型 "+s.type]);
  function setAsset(x){
   edit(()=>{
    const next=empty(index);
    if(x){
     Object.assign(next,{type:x.type,id:x.id,parent:x.parent||""});
     if(x.guid)Object.assign(next,{guid:x.guid,label:x.name});
     if(retainMove)next.move=clone(s.move);
     if(retainColor)next.color=clone(s.color);
    }
    list[index]=next;
   });
  }
  const more=el("details","sc-more");
  more.append(el("summary","","从 Mod 添加 · 替换选项"));
  const form=el("form","sc-transfer"),search=el("input");
  search.placeholder="Mod 包名或 GUID";search.value=query;search.maxLength=256;
  search.type="search";search.setAttribute("aria-label","Mod 包名或 GUID");
  const find=button("查找");find.type="submit";form.append(search,find);
  const results=el("div");
  function show(){
   results.replaceChildren();
   if(matches.length)results.append(select("Mod 饰品",[["","选择饰品 · "+matches.length+" 项"],...matches.map((x,i)=>[i,x.name+" · "+x.guid+" #"+x.id])],"",i=>{
    if(i!=="")setAsset(matches[+i]);
   }));
  }
  show();
  form.onsubmit=async e=>{
   e.preventDefault();
   query=search.value.trim();if(!query)return;
   const token=++lookup;find.disabled=true;results.textContent="正在读取饰品列表…";
   try{
    const rows=await api.ModelSculptSearch(info.id,query);
    if(token!==lookup)return;
    matches=rows||[];show();
    if(!matches.length)results.textContent="没有找到含饰品的已启用 Mod。";
   }catch(e){results.textContent=String(e)}
   finally{find.disabled=false}
  };
  more.append(form,results);
  const flags=el("div","sc-transfer");
  for(const [key,label,on] of [["move","保留变换",retainMove],["color","保留颜色",retainColor]]){
   const box=el("input"),line=el("label","sc-shake",label);
   box.type="checkbox";box.checked=on;
   box.onchange=()=>{if(key==="move")retainMove=box.checked;else retainColor=box.checked};
   line.prepend(box);flags.append(line);
  }
  more.append(flags);settings.append(more);
  settings.append(field("类型",select("饰品类型",kinds,s.type,k=>setAsset(catalog.find(x=>x.type===+k)))));
  if(occupied){
   const options=catalog.filter(x=>x.type===s.type).map(x=>[x.id,x.name+" · "+x.id]);
   if(s.source>=0||s.guid||s.import)options.unshift(["original",(s.guid?"Mod":"卡内")+" · "+name(s)+" · "+s.id]);
   settings.append(field("饰品",select("饰品",options,s.source>=0||s.guid||s.import?"original":s.id,id=>setAsset(catalog.find(x=>x.type===s.type&&x.id===+id)))));
  }
  const choices=list.map((x,i)=>[i,code(i)+" · "+name(x)]).filter(([i])=>i!==index);
  if(!choices.some(([i])=>i===source))source=choices.find(([i])=>list[i].type!==120)?.[0]??choices[0][0];
  const transfer=el("div","sc-transfer");
  const copy=button("复制到此",()=>edit(()=>list[index]={...clone(list[source]),index}));
  copy.disabled=list[source].type===120;
  transfer.append(select("来源槽位",choices,source,i=>{source=+i;copy.disabled=list[source].type===120}),copy,
   button("交换",()=>edit(()=>{
    const a=list[index];list[index]={...list[source],index};list[source]={...a,index:source};
   })));
  settings.append(field("来源槽",transfer));
  if(index>=20)settings.append(el("p","sc-note","游戏中需要 MoreAccessories。只保存用到的扩展槽。"));
  if(!occupied){fields.append(el("p","sc-note","选择类型添加游戏内饰品，或从其他槽复制。复制包含挂点、变换和颜色，插件设置留在原槽。"));return}
  const transform=el("details","sc-more sc-transform");
  transform.open=transformOpen;
  transform.ontoggle=()=>{if(transform.isConnected)transformOpen=transform.open};
  transform.append(el("summary","","位置、旋转与缩放"));
  fields.append(transform);
  const keys=[...new Set(["",s.parent,...parents])];
  transform.append(field("挂点",select("挂点",keys.map(k=>[k,k?((anchors[k.slice(4)]||"")+" "+k).trim():"跟随饰品默认挂点"]),s.parent,k=>edit(()=>s.parent=k))));
  const toggles=el("div","sc-tabs");
  for(let i=0;i<2;i++){
   const b=button("调整 "+(i+1),()=>{handle=i;draw()});b.setAttribute("aria-pressed",String(handle===i));toggles.append(b);
  }
  transform.append(toggles);
  const xyz=el("div","sc-xyz");
  xyz.append(el("span"),...["X","Y","Z"].map(k=>el("span","",k)));
  ["位置","旋转","缩放"].forEach((key,j)=>{
   xyz.append(el("span","",key));
   const values=s.move[handle*3+j];
   values.forEach((v,k)=>xyz.append(number(key+"XYZ"[k],+v.toFixed(4),-10000,10000,j===1?1:.01,n=>edit(()=>values[k]=n,false))));
  });
  transform.append(xyz);
  const colors=el("div","sc-colors");
  s.color.forEach((rgb,j)=>{
   const input=el("input");input.type="color";input.value=hex(rgb);
   input.setAttribute("aria-label","颜色 "+(j+1));
   input.onchange=()=>edit(()=>rgb.splice(0,3,...input.value.slice(1).match(/../g).map(h=>parseInt(h,16)/255)),false);
   colors.append(input);
  });
  settings.append(field("基础色",colors));
  const stop=el("label","sc-shake","停止摇晃");
  const check=el("input");check.type="checkbox";check.checked=s.noShake;
  check.onchange=()=>edit(()=>s.noShake=check.checked,false);
  stop.prepend(check);transform.append(stop);
  settings.append(el("p","sc-note","基础色只对支持染色的饰品生效。材质参数可能覆盖它。"));
 }
 function drawSlots(preserveScroll=true){
  if(drawing||!base||!editor())return;
  drawing=true;
  const top=preserveScroll?meButton("scroll").scrollTop:0;
  try{
   slotSync=null;
   host.replaceChildren();
   panel.removeAttribute("data-unbound-slot");
   slots();
   panel.toggleAttribute("data-slot",editingSlots());
   if(panel.hasAttribute("data-unbound-slot")&&editor().selected)editor().clearSlot();
   const grid=host.querySelector(".sc-slots"),selected=grid?.querySelector('[aria-pressed=true]');
   if(expanded&&selected)grid.scrollTop=selected.offsetTop-grid.offsetTop-grid.clientHeight/2+selected.offsetHeight/2;
   editor().outline();
  }finally{drawing=false;if(preserveScroll)meButton("scroll").scrollTop=top}
 }
 function draw(){
  if(!base)return;
  const top=scroll.scrollTop;
  fields.replaceChildren();shapes();scroll.scrollTop=top;
  drawSlots();
  refresh();
 }
 async function run(save,addition=null){
  if(!base||busy)return;
  if(!save&&document.getElementById("model-page").hasAttribute("data-mmd-playing")){
   notice="请先结束 MMD 播放，再应用角色调整。";refresh();return;
  }
  const previous=state;
  let accepted=false,shoes;
  if(addition){
   const {asset:{name,type,id,guid,parent},target:{slot,object}}=addition;
   state=clone(previous);
   if(object===2)state.slots[slot]={...empty(slot),type,id,guid,parent:parent||"",label:name};
   else if(object===3)state.hairEdits[slot]={index:slot,id,guid,label:name};
   else {
    state.outfit[slot]={index:slot,id,guid,name};
    if(type===112)shoes=slot-7;
   }
  }
  busy=true;work.inert=panel.inert=document.getElementById("model-closet").inert=true;notice=save?"选择另存位置…":"正在重建角色…";refresh();
  const owner=revision;
  try{
   if(save==="coordinate"||save==="preview"){
    const target=save==="coordinate"?await api.EditorChooseOutput(file,"coordinate"):"";
    if(owner!==revision)return;
    notice="";
    if(save==="coordinate"&&!target)return;
    notice=window.onionI18n.t("model.cover.wait");refresh();
    const changes=await editor().outfitRecords();
    if(owner!==revision)return;
    const camera=coverSession(style,api,info,editor().coverViewer,()=>changes);
    let cover;
    try{cover=await camera.capture();}finally{await camera.dispose();}
    if(owner!==revision)return;
    if(save==="preview"){notice="";previewCover(cover);return;}
    notice="正在写入并校验服装卡…";refresh();
    const result=await api.ModelExportCoordinate(info.id,target,cover,changes);
    if(!result.verified)throw Error("服装卡校验失败");
    notice="已导出衣装与饰品 · "+result.output;
    window.onionModelControls?.refreshWardrobe();
   }else if(save){
    if(editor()?.hasDrafts()){
     const output=await editor().save();
     notice=output?"已另存角色与材质 · "+output:output===false?document.getElementById("me-status").textContent:"";
     return;
    }
    const target=await api.EditorChooseOutput(file,"card");
    if(owner!==revision)return;
    notice="";
    if(!target)return;
    const result=await api.ModelSaveSculpt(info.id,target);
    if(!result.verified)throw Error("角色卡校验失败");
    saved=clone(applied);notice="已另存，卡面沿用原图 · "+result.output;
   }else{
    const draft=clone(changes());
    if(await apply(draft,shoes)){
     if(owner!==revision)return;
     accepted=true;
     if(addition){
      remember(previous);
      index=addition.target.object===2?addition.target.slot:-1;
      handle=0;expanded=showSettings=false;
     }
     applied=draft;signature=JSON.stringify(draft.shapes);notice="";draw();
    }else notice=addition?"未添加，已保留原搭配。":"未应用，已保留调整。";
   }
  }catch(e){notice=String(e)}
  finally{
   if(owner===revision){
    busy=false;work.inert=panel.inert=document.getElementById("model-closet").inert=false;
    if(addition){
     if(!accepted){state=previous;draw()}
     else{
      const {object,slot,label}=addition.target;
      const found=editor()?.focusPart(object,slot);
      notice=found?label+" · "+addition.asset.name+" 已应用":label+" 已写入草稿，未找到可见网格，请检查 Mod 依赖。";
      if(object===2)drawSlots(false);
     }
    }
    refresh();
   }
  }
 }
 document.getElementById("as-export").onclick=()=>run("coordinate");
 by("apply").onclick=()=>run(false);
 by("save").onclick=()=>run(true);
 function chooseSlot(i,fromEditor=false){
  if(!base||!Number.isInteger(i)||i< -1||i>=state.slots.length||busy||drawing)return;
  if(index!==i)handle=0;
  index=i;notice="";
  if(!fromEditor&&i<0){editor()?.clearSlot();return}
  if(!fromEditor)meButton("scroll").scrollTop=0;
  drawSlots(false);refresh();
 }
 function clear(){
  library.reset();parts=[];meButton("add-object").disabled=true;
  window.onionDrafts?.set("model",false);
  assembly.clear();
  host.hidden=true;host.replaceChildren();slotSync=null;
  meButton("apply").hidden=meButton("draft").hidden=true;
  meButton("reset").hidden=false;
  panel.removeAttribute("data-slot");panel.removeAttribute("data-unbound-slot");
  expanded=showSettings=transformOpen=false;query="";matches=[];lookup++;retainMove=retainColor=false;
  queued=null;signature="[]";live=false;
  revision++;busy=false;work.inert=false;notice="";
  base=state=info=names=source=null;catalog=parents=[];history=[];future=[];
  mode="face";index=-1;group=handle=0;
  applied=saved=nothing;fields.replaceChildren();
 }
 return {
  appliedDraft:()=>base?clone(applied):null,
  assembling:assembly.active,addGarment:assembly.importCard,acceptPartDrop:assembly.acceptPartDrop,
  replacingHair:i=>!equal(hairChanges(state).find(x=>x.index===i),applied.hair?.find(x=>x.index===i)),
  canAssemble:()=>!!base?.garments,
  enterCloset(){if(base?.garments&&dirty()&&!assembly.active())assembly.open()},
  openAssembly:assembly.open,
  replacingGarment:i=>!equal(garmentChanges([state?.outfit?.[i]])[0],applied.garments?.find(x=>x.index===i)),
  lastEdit:()=>history.at(-1)?.stamp??0,
  materialEdited(){future=[];notice=""},
  available:()=>!!base,busy:()=>busy,replacing,run,
  travel:redo=>redo?travel(future,history):travel(history,future),
  bindMaterials(){
   host.hidden=!base;
   if(base){drawSlots();refresh()}
  },
  fromMaterial(i,keep){
   if(!base||drawing||index===(i??-1)&&(keep||i==null))return;
   chooseSlot(i??-1,true);
  },
  syncMaterials(){
   if(!base||busy||!editor())return;
   if(!drawing&&!editor().locked)slotSync?.();
   refresh();
  },
  pending:()=>!!base&&!equal(changes(),applied),
  markSaved(){saved=clone(applied);if(base&&equal(applied,changes())&&!equal(applied,nothing)){notice="已随材质另存为新卡。";refresh()}},
  clear,closeUp:()=>!!base&&mode==="face",
  load(next,path,preview,keep){
   if(!keep)clear();
   info=next;file=path;
   parts=preview.parts;
   live=!!preview.sculptPose&&!!api.ModelSculptPose;
   queued=null;
   assembly.load(info,preview,keep&&!!base);
   if(keep&&base)return;
   work.hidden=!info.sculpt;by("unavailable").hidden=!!info.sculpt;
   if(!info.sculpt){
    by("unavailable").textContent=info.trialName?"此服装卡的槽位数据不完整，仅支持试穿。":"此卡的形态数据无法安全编辑。";return;
   }
   base={...info.sculpt,outfit:Array(9).fill(null),hairEdits:Array(4).fill(null),slots:info.sculpt.slots.map(slotValue)};state=clone(base);
   catalog=preview.accessoryCatalog||[];parents=preview.accessoryParents||[];
   names=new Map(preview.parts.filter(x=>x.role==="accessory").map(x=>[x.index,x.name||x.asset]));
   mode=base.face?"face":"body";index=-1;draw();
  },
  async canLeave(){
   if(busy)return false;
   if(!dirty())return true;
   const dialog=by("confirm");
   if(dialog.open)return false;
   dialog.returnValue="cancel";dialog.showModal();
   return new Promise(resolve=>dialog.addEventListener("close",()=>resolve(dialog.returnValue==="discard"),{once:true}));
  }
 };
}
