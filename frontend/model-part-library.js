import {firstFreeSlot,accessoryLabels,hairLabels} from "./model-assembly-parts.js";
import {garmentLabels} from "./model-assembly.js";
import {partThumbnails} from "./model-assembly-media.js";

const categories={
 accessory:{first:121,labels:accessoryLabels},
 clothing:{first:105,labels:garmentLabels.slice(0,7)},
 hair:{first:101,labels:hairLabels},
 shoes:{first:112,labels:["鞋子"]}
};
const by=id=>document.getElementById("part-"+id);
const code=i=>String(i+1).padStart(2,"0");

// A native clothing/hair category only replaces its own slot. In particular,
// the two destinations of co_shoes are never accessory slots.
export function itemTarget(asset,shoe,{base,state,parts,info}){
 const type=asset.type;
 if(type>=121&&type<=130){
  const slot=firstFreeSlot(state.slots);
  if(slot<0)throw Error("饰品槽已满，请先移除一个饰品。");
  return {object:2,slot,label:"饰品槽 "+code(slot)};
 }
 const hair=type>=101&&type<=104;
 if(!hair&&(type<105||type>112))throw Error("此物体没有对应的游戏槽位。");
 if(type===112&&shoe!==7&&shoe!==8)throw Error("请选择室内鞋或室外鞋。");
 const slot=hair?type-101:type===112?shoe:type-105;
 const ids=hair?base.hair:base.garments;
 if(!Number.isInteger(ids?.[slot]))throw Error("此卡的部位数据不完整。");
 const entry=(hair?state.hairEdits:state.outfit)[slot];
 const current=entry?.id??ids[slot];
 const part=parts.find(p=>p.role===(hair?"hair":"clothes")&&p.index===slot);
 const loaded=info?.materialSlots?.[(hair?3:1)+"/"+slot];
 const oldName=entry?.name||entry?.label||(entry?.path&&entry.path.split(/[\\/]/).pop())||part?.name||part?.asset||loaded?.guid;
 const original=entry||loaded;
 return {object:hair?3:1,slot,label:(hair?hairLabels:garmentLabels)[slot],
  previous:current?(oldName||"编号 "+current):"",
  same:!!original?.guid&&original.guid.toLowerCase()===asset.guid?.toLowerCase()&&original.id===asset.id};
}

export function partLibrary(api,context,add){
 const dialog=by("library"),grid=by("grid"),filter=by("filter");
 const confirm=by("confirm"),query=by("query"),status=by("status");
 const thumbs=partThumbnails();
 let group="accessory",shoe=8,serial=0,queryText="",rows=[],pages=[],offset=0,next=0,page=0;
 const pageSize=20;
 const visible=()=>rows.filter(x=>!filter.value||x.type===Number(filter.value));
 const select=(root,key,value)=>{
  for(const b of by(root).children)b.setAttribute("aria-pressed",String(b.dataset[key]===String(value)));
 };
 function hint(){
  const ctx=context();
  const slot=firstFreeSlot(ctx.state.slots);
  let text;
  if(group==="accessory"){
   text=slot<0?"饰品槽已满":("自动添加到空槽 "+code(slot)+(slot>=20?" · 游戏需安装 MoreAccessories":""));
  }else if(group==="shoes"){
   const target=itemTarget({type:112},shoe,ctx);
   text="当前"+target.label+" · "+(target.previous||"空")+"。每套室内、室外各一双。";
  }else text=group==="hair"?"发型由所有衣装方案共享。":"衣装只替换当前方案的对应部位。";
  by("hint").textContent=text;
  by("hint").title=text;
 }
 function switchGroup(kind){
  group=kind;select("tabs","kind",kind);
  filter.hidden=kind==="shoes";
  by("shoes").hidden=kind!=="shoes";
  const {first,labels}=categories[group];
  filter.replaceChildren(new Option("全部部位",""),...labels.map((s,i)=>new Option(s,first+i)));
  hint();void search();
 }
 async function choose(asset){
  const ctx=context();
  if(!ctx||!dialog.open||confirm.open)return;
  let target;
  try{target=itemTarget(asset,shoe,ctx)}catch(e){status.textContent=String(e);return}
  if(target.same){status.textContent=target.label+"已使用这件素材。";return}
  if(target.previous){
   by("question").textContent="替换"+target.label+"？";
   by("replacement").textContent="将「"+target.previous+"」换成「"+asset.name+"」。"+
    (asset.type===112?"另一双鞋保持不变。":target.object===3?"所有衣装方案都会使用新发型。":"其他部位保持不变。");
   confirm.returnValue="cancel";confirm.showModal();
   await new Promise(done=>confirm.addEventListener("close",done,{once:true}));
   if(confirm.returnValue!=="replace"||!dialog.open||ctx.info!==context()?.info)return;
  }
  dialog.close();
  await add(asset,target);
 }
 function render(){
  thumbs.reset();grid.replaceChildren();grid.scrollTop=0;
  const items=visible();
  const {labels,first}=categories[group];
  const part=items.slice(page*pageSize,(page+1)*pageSize);
  for(const asset of part){
   const b=document.createElement("button"),art=document.createElement("span");
   const name=document.createElement("strong"),type=document.createElement("small");
   const category=labels[asset.type-first];
   b.type="button";b.title=asset.name+" · "+asset.guid+" #"+asset.id;
   art.className="part-art";art.setAttribute("aria-hidden","true");
   art.textContent=category;
   name.textContent=asset.name;type.textContent=category;
   b.append(art,name,type);b.onclick=()=>choose(asset);
   grid.append(b);thumbs.observe(art,asset);
  }
  if(!part.length){
   const p=document.createElement("p");
   p.textContent=next||pages.length?"这一批没有匹配项，请翻页或更换筛选条件。":"没有找到匹配的素材，请检查包名或 Mod 是否已启用。";
   grid.append(p);
  }
  by("prev").disabled=!page&&!pages.length;
  by("next").disabled=(page+1)*pageSize>=items.length&&!next;
  const batch=pages.length||next?"第 "+(pages.length+1)+" 批 · ":"";
  status.textContent=batch+(part.length?(page*pageSize+1)+"–"+(page*pageSize+part.length)+" / "+items.length:"0 项")+
    (context().pending?" · 会一并应用待预览的调整":"");
 }
 window.addEventListener("onion:mods-indexed",({detail})=>{
  if(dialog.open&&context()?.info.game===detail.game)void load(offset,pages,false,true);
 });
 async function load(start,history,last=false,refresh=false){
  const request=++serial,ctx=context();
  if(!ctx)return;
  if(!refresh){grid.replaceChildren();thumbs.reset()}
  status.textContent="正在读取本机 Mod…";
  by("prev").disabled=by("next").disabled=true;
  grid.setAttribute("aria-busy","true");
  try{
   const result=await api.ModelBrowseParts(ctx.info.id,queryText,group,start);
   if(request!==serial||!dialog.open)return;
   if(refresh&&start&&start>=result.total)return load(0,[]);
   rows=result.items||[];next=result.next;offset=start;pages=history;
   const count=visible().length;
   const end=Math.max(0,Math.ceil(count/pageSize)-1);
   page=last?end:refresh?Math.min(page,end):0;
   const scroll=grid.scrollTop;
   render();
   if(refresh)grid.scrollTop=scroll;
  }catch(e){if(request===serial)status.textContent=String(e)}
  finally{if(request===serial)grid.removeAttribute("aria-busy")}
 }
 function search(){queryText=query.value.trim();rows=[];next=0;pages=[];return load(0,[])}
 by("search").onsubmit=e=>{e.preventDefault();void search()};
 query.onsearch=()=>{if(!query.value&&queryText)void search()};
 by("close").onclick=()=>dialog.close();
 for(const b of by("tabs").children)b.onclick=()=>switchGroup(b.dataset.kind);
 for(const b of by("shoes").children)b.onclick=()=>{
  shoe=Number(b.dataset.slot);select("shoes","slot",shoe);hint();
 };
 filter.onchange=()=>{if(!grid.hasAttribute("aria-busy")){page=0;render()}};
 by("prev").onclick=()=>{
  if(page){page--;render()}else if(pages.length)void load(pages.at(-1),pages.slice(0,-1),true);
 };
 by("next").onclick=()=>{if((page+1)*pageSize<visible().length){page++;render()}
  else if(next)void load(next,[...pages,offset])};
 dialog.addEventListener("close",()=>{
  serial++;thumbs.reset();rows=[];grid.replaceChildren();grid.removeAttribute("aria-busy");
 });
 return {
  open(){
   const ctx=context();
   if(!ctx||dialog.open)return;
   const {info,base}=ctx;
   by("outfit").textContent=(info.game||"").toUpperCase()+" · "+(info.trialName||info.outfitNames?.[info.outfit]||"当前方案");
   shoe=info.shoes===0?7:8;select("shoes","slot",shoe);
   for(const b of by("tabs").children)b.disabled=b.dataset.kind==="hair"?!base.hair:b.dataset.kind!=="accessory"&&!base.garments;
   dialog.showModal();switchGroup("accessory");
  },
  reset(){
   if(confirm.open)confirm.close("cancel");
   if(dialog.open)dialog.close();
   query.value="";
  }
 };
}
