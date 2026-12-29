const hair=["后发","前发","侧发","附加发"];
const hairKeys=["HairBack","HairFront","HairSide","HairOption"];
const accessories=["发饰","头饰","面饰","颈胸","背部","腰部","腿部","肩臂","手持","其他"];
export {hair as hairLabels,accessories as accessoryLabels};
const by=id=>document.getElementById("as-"+id);
const slotCode=i=>String(i+1).padStart(2,"0");
const typeName=t=>accessories[t-121]||hair[t-101]||"转接饰品";
function button(label,click,detail=""){
 const b=document.createElement("button");
 b.type="button";b.textContent=label;b.onclick=click;
 if(detail){
  const span=document.createElement("span");span.textContent=detail;b.append(span);
  b.title=label+" · "+detail;
 }
 return b;
}
export function firstFreeSlot(slots){
 const i=slots.findIndex(s=>s.type===120);
 return i>=0?i:slots.length<512?slots.length:-1;
}
export function importedPart(path,source,index){
 return {path,token:source.token,outfit:source.outfit,index};
}
export function partPicker(actions,refresh){
 let group="garment",hairIndex=-1,slot=-1,donor,path="",state,base,selection="";
 const hairNames=[],slotNames=[];
 const target=()=>group==="hair"?hairIndex:slot;
 const setTarget=i=>{
  if(group==="hair")hairIndex=i;else slot=i;
  selection="";render();showDonor();refresh();
 };
 function render(){
  if(group==="garment"||!state)return;
  const host=by("parts"),isHair=group==="hair",top=host.scrollTop;
  host.replaceChildren();
  function row(i,title,value){
   const b=button(title,()=>setTarget(i),value);
   b.dataset.target=i;b.setAttribute("aria-pressed",String(i===target()));
   host.append(b);
  }
  if(isHair){
   row(-1,"全部发型");
   hair.forEach((title,i)=>{
    const edit=state.hairEdits[i];
    row(i,title,edit?edit.id?edit.label:"空":hairNames[i]);
   });
  }else{
   row(-1,"＋ 添加到空槽");
   for(const s of state.slots){
    if(s.type===120&&s.index!==slot)continue;
    const name=s.type===120?"空槽":s.label||slotNames[s.source]||typeName(s.type)+" #"+s.id;
    row(s.index,slotCode(s.index),name);
   }
  }
  const i=target();
  if(i>=0){
   const tools=document.createElement("div");tools.className="as-actions";
   const clear=button("移除",()=>isHair?actions.hair([{index:i,id:0}]):actions.slot(i,null));
   const reset=button("还原",()=>isHair?actions.hair([{index:i}]):actions.slot(i,undefined));
   clear.disabled=isHair?!(state.hairEdits[i]?.id??base.hair[i]):state.slots[i]?.type===120;
   tools.append(clear,reset);host.append(tools);
   if(!isHair&&state.slots[i]?.type!==120){
    const b=button("调整挂点与变换",()=>actions.transform(i));
    b.className="as-transform";host.append(b);
   }
  }else if(isHair){
   const reset=button("还原全部发型",()=>actions.hair(hair.map((_,index)=>({index}))));
   reset.disabled=!state.hairEdits.some(Boolean);host.append(reset);
  }
  host.scrollTop=top;
 }
 function useSlot(part){
  const i=slot>=0?slot:firstFreeSlot(state.slots);
  if(i<0){actions.error("饰品槽已满，请先选择要替换的槽位。");return}
  actions.slot(i,part);
 }
 function showDonor(){
  const node=by("choices");
  node.replaceChildren();
  const isHair=group==="hair";
  by("open").textContent=isHair?"选择角色卡":"选择角色卡或服装卡";
  by("name").textContent=path?path.split(/[\\/]/).pop():"也可以将来源卡拖到这里。";
  by("name").title=path;
  by("set").hidden=isHair||!donor?.outfits;
  if(!donor)return;
  if(isHair){
   if(!donor.hair){node.textContent="请选择带发型的角色卡。";return}
   const item=i=>({index:i,id:donor.hair[i],import:importedPart(path,donor,i),
    label:donor.mods["ChaFileHair."+hairKeys[i]]||hair[i]+" #"+donor.hair[i]});
   if(hairIndex===-1)node.append(button("取用全部发型",()=>actions.hair(hair.map((_,i)=>item(i))),"含空部位"));
   for(const [i,name] of hair.entries()){
    if(hairIndex>=0&&i!==hairIndex)continue;
    const part=item(i);
    const b=button(name,()=>actions.hair([part]),part.id?part.label:"空");
    b.disabled=!part.id;node.append(b);
   }
  }else{
   for(const s of donor.slots){
    if(s.type===120)continue;
    const key="accessory"+s.index+".ChaFileAccessory.PartsInfo.id";
    const title=donor.mods[key]||typeName(s.type)+" #"+s.id;
    const b=button(slotCode(s.index)+" "+typeName(s.type),()=>useSlot({...s,source:-1,
     label:title,import:importedPart(path,donor,s.index)}),title);
    if(s.parent)b.title+=" · "+s.parent;
    node.append(b);
   }
   if(!node.childElementCount)node.textContent="此方案没有饰品。";
  }
 }
 return {
  get group(){return group},
  hint(){
   if(group==="hair")return "发型由所有衣装方案共享。部分发型由饰品拼成，请在「饰品」中选取。";
   return slot<0?"点选来源饰品会放入第一个空槽，保留挂点和变换。":"将替换 "+slotCode(slot)+" 号槽。可在左侧继续调整挂点和变换。";
  },
  setGroup(next){
   group=next;selection="";
   const other=group!=="garment";
   by("parts").hidden=!other;by("targets").hidden=by("actions").hidden=other;
   by("cards").textContent=other?"来源卡":"服装卡";
   for(const b of by("kinds").children)b.setAttribute("aria-pressed",String(b.dataset.kind===group));
   if(other){render();showDonor()}
  },
  source(file,data){
   donor=data;path=file;
   by("set").replaceChildren(...(data.outfits||[]).map((s,i)=>new Option(s,i)));
   by("set").value=data.outfit;showDonor();
  },
  get path(){return path},
  matches:x=>group==="accessory"||hairIndex<0||x.type===101+hairIndex,
  title:x=>group==="hair"?hair[x.type-101]:typeName(x.type),
  chooseMod(x){
   if(group==="hair")actions.hair([{index:x.type-101,id:x.id,guid:x.guid,label:x.name}]);
   else useSlot({type:x.type,id:x.id,source:-1,parent:x.parent,guid:x.guid,label:x.name});
  },
  load(info,preview){
   base=info.sculpt;
   by("kinds").querySelector('[data-kind=hair]').disabled=!base?.hair;
   hairNames.length=slotNames.length=0;
   for(const [i,id] of (base?.hair||[]).entries())hairNames[i]=id?"#"+id:"空";
   for(const part of preview.parts){
    const name=part.name||part.asset;
    if(name&&part.role==="hair")hairNames[part.index]=name;
    if(name&&part.role==="accessory")slotNames[part.index]=name;
   }
  },
  sync(next){
   state=next;
   if(group==="garment")return;
   if(slot>=state.slots.length)slot=-1;
   const key=JSON.stringify([group,target(),state.hairEdits,state.slots.map(s=>[s.type,s.id,s.parent,s.source,s.label])]);
   if(selection===key)return;
   selection=key;render();showDonor();
  },
  clear(){
   hairIndex=slot=-1;donor=base=state=null;path=selection="";
   by("choices").replaceChildren();by("parts").replaceChildren();
  }
 };
}
