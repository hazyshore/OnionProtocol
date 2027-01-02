import {partPicker} from "./model-assembly-parts.js";
import {partThumbnails} from "./model-assembly-media.js";
// A closet selection always describes a source, never a mesh or a transient
// Unity instance ID. The same slot numbers are used by the card writer.
const labels=["上衣","下装","内搭","底裤","手套","裤袜","袜子","室内鞋","室外鞋"];
export {labels as garmentLabels};
const groups=[["衣物",[0,1,4]],["贴身衣物",[2,3,5]],["鞋袜",[6,7,8]]];
const by=id=>document.getElementById("as-"+id);
const fileName=path=>path.split(/[\\/]/).pop().replace(/\.png$/i,"");
const label=i=>i<0?"整套衣装":labels[i];
function btn(text,click){
 const b=document.createElement("button");
 b.type="button";b.textContent=text;b.onclick=click;return b;
}
export function garmentChanges(outfit){
 return (outfit||[]).filter(Boolean).map(({index,id,guid,path,token})=>
  path?{index,id,path,token}:guid?{index,id,guid}:{index,id});
}
export function garmentFromCard(path,{ids,token},index){
 if(ids?.length!==9||!token)throw Error("服装卡的衣装槽不完整。");
 if(index>=0&&!ids[index])throw Error("这张卡没有"+label(index)+"，已保留原部件。");
 return ids.flatMap((id,i)=>index<0||i===index?[{index:i,id,token,path}]:[]);
}
export function assemblyPanel(api,change,actions){
 const closet=document.getElementById("model-closet");
 let active=false,mods=false,target=-1,info,base,items=[],names=[],results=[],serial=0,reading=false;
 let feedback="",status="",stamp="",searched=false,appliedNames=[],applied=[];
 let pages=[],currentPage=0,nextPage=0,browseQuery="";
 const buttons=new Map(),thumbs=partThumbnails();
 const picker=partPicker({...actions,error:text=>{feedback=text;paint()}},()=>{feedback="";paint();showResults()});
 const clothing=()=>picker.group==="garment";
 function category(kind){
  if(reading)return;
  picker.setGroup(kind);
  serial++;results=[];searched=false;pages=[];nextPage=0;thumbs.reset();
  by("items").replaceChildren();
  setSource(false);
 }
 for(const b of by("kinds").children)b.onclick=()=>category(b.dataset.kind);
 async function readSource(path,outfit=0){
  if(!active||reading||!info||!path)return;
  const request=++serial;
  reading=true;closet.inert=true;feedback="正在读取部件…";paint();
  try{
   const data=await api.ModelPartSource(info.id,path,outfit);
   if(request!==serial)return;
   picker.source(path,data);setSource(false);
  }catch(e){if(request===serial){feedback=String(e);paint()}}
  finally{if(request===serial){reading=false;closet.inert=false}}
 }
 by("open").onclick=async()=>{
  const owner=info;
  try{
   const file=await api.ModelChoosePartCard();
   if(owner===info)await readSource(file);
  }catch(e){feedback=String(e);paint()}
 };
 by("set").onchange=()=>readSource(picker.path,Number(by("set").value));
 function choose(i){
  target=i;feedback="";paint();showResults();
 }
 function add(i,parent){
  const b=btn(label(i),()=>choose(i)),name=document.createElement("span");
  b.dataset.garment=i;
  b.append(name);buttons.set(i,b);parent.append(b);
 }
 add(-1,by("targets"));
 for(const [name,indices] of groups){
  const branch=document.createElement("details"),summary=document.createElement("summary");
  summary.textContent=name;branch.open=true;branch.append(summary);
  for(const i of indices)add(i,branch);
  by("targets").append(branch);
 }
 function paint(){
  if(!active)return;
  for(const [i,b] of buttons){
   b.setAttribute("aria-pressed",String(target===i));
   const item=items[i];
   const source=item?.path?fileName(item.path):item?.name;
   const current=item&&applied.find(x=>x.index===i);
   const loaded=current&&item.id===current.id&&item.guid===current.guid&&item.token===current.token;
   const name=i<0?"":item?(!item.id?"空":(loaded&&appliedNames[i])||source):names[i];
   b.lastChild.textContent=name;
   b.title=[label(i),name,source!==name&&source].filter(Boolean).join(" · ");
   b.toggleAttribute("data-edited",!!item);
  }
  const restore=by("reset");
  restore.textContent=target<0?"还原整套":"还原部件";
  restore.disabled=target<0?!items.some(Boolean):!items[target];
  by("clear").hidden=target<0;
  by("clear").disabled=!(items[target]?.id??base?.[target]);
  const dyeHint=target===7||target===8?"原鞋为纯白且无图案时，新鞋采用 Mod 默认配色。":"单件沿用原卡配色，应用后可在「材质」调整。";
  by("status").textContent=feedback||status||(!clothing()?picker.hint():mods?dyeHint:
   target<0?"选择服装卡替换九个衣装槽，保留原发型和饰品。":"选择服装卡只取"+label(target)+"，其余部位保持不变。");
  by("status").title=by("status").textContent;
  document.getElementById("model-file").textContent=target<0?"从文件选整套":"从文件选"+label(target);
  by("library").querySelector("h3").textContent=target<0?"整套 · 保留原饰品":"只取"+label(target);
 }
 function setSource(on){
  mods=on;feedback="";
  by("cards").setAttribute("aria-pressed",String(!mods));
  by("mods").setAttribute("aria-pressed",String(mods));
  by("library").hidden=mods||!clothing();
  by("donor").hidden=mods||clothing();
  by("catalog").hidden=!mods;
  if(mods)by("query").focus();
  paint();showResults();
  if(mods&&!searched)void browse(0,[]);
 }
 function toggle(on){
  active=on;
  closet.toggleAttribute("data-compose",active);
  for(const id of ["tree","switch","footer","undo","redo"])by(id).hidden=!active;
  by("compose").setAttribute("aria-pressed",String(active));
  by("trial").setAttribute("aria-pressed",String(!active));
  if(!active){
   category("garment");
   by("library").querySelector("h3").textContent="服装卡";
   document.getElementById("model-file").textContent="选择服装卡";
  }
  paint();
 }
 by("compose").onclick=()=>toggle(true);
 by("trial").onclick=()=>toggle(false);
 by("cards").onclick=()=>setSource(false);
 by("mods").onclick=()=>setSource(true);
 by("reset").onclick=()=>commit(target<0?labels.map((_,index)=>({index})): [{index:target}]);
 by("clear").onclick=()=>commit([{index:target,id:0}]);
 for(const id of ["undo","redo","apply","save"])by(id).onclick=()=>{
  feedback="";document.getElementById("sc-"+id).click();
 };
 function commit(edits){
  feedback="";change(edits);
 }
 function showResults(){
  if(!mods)return;
  by("pages").hidden=!pages.length&&!nextPage;
  by("next").disabled=!nextPage;by("prev").disabled=!pages.length;
  const list=by("items");
  list.replaceChildren();
  thumbs.reset();
  const filtered=results.filter(x=>clothing()?target<0||x.type===105+Math.min(target,7):picker.matches(x));
  const title=clothing()?label(target):picker.group==="hair"?"发型":"饰品";
  by("result").textContent=!searched?"按已启用的 Mod 文件名或 GUID 查找。":filtered.length?
   title+" · "+filtered.length+" 件":"没有匹配的"+title+"，请换个部位或包名。";
  let start=0;
  const more=by("more");
  more.onclick=()=>{
   for(const x of filtered.slice(start,start+32)){
    const indices=!clothing()?[null]:x.type===112&&target<0?[7,8]:[x.type===112?target:x.type-105];
    for(const i of indices){
     const b=btn("",()=>i==null?picker.chooseMod(x):commit([{index:i,id:x.id,guid:x.guid,name:x.name}]));
     const art=document.createElement("span"),title=document.createElement("strong"),origin=document.createElement("small");
     art.textContent=i==null?picker.title(x):label(i);
     title.textContent=x.name;origin.textContent=x.guid+" · "+x.id;
     b.title=art.textContent+" · "+title.textContent+" · "+origin.textContent;
     b.append(art,title,origin);list.append(b);thumbs.observe(art,x);
    }
   }
   start+=32;more.hidden=start>=filtered.length;
  };
  more.onclick();
 }
 by("form").onsubmit=e=>{e.preventDefault();void browse(0,[])};
 by("next").onclick=()=>browse(nextPage,[...pages,currentPage],browseQuery);
 by("prev").onclick=()=>browse(pages.at(-1),pages.slice(0,-1),browseQuery);
 window.addEventListener("onion:mods-indexed",({detail})=>{
  if(!info||detail.game!==info.game)return;
  searched=false;
  if(active&&mods&&!reading)void browse(currentPage,pages,browseQuery,true);
  else {results=[];nextPage=0;pages=[];thumbs.reset()}
 });
 async function browse(offset,history,q=by("query").value.trim(),refresh=false){
  if(!active||!mods||reading)return;
  const request=++serial;
  if(!refresh){
   by("more").hidden=by("pages").hidden=true;by("result").textContent="正在读取部件列表…";
   by("items").replaceChildren();thumbs.reset();
  }
  try{
   const page=await api.ModelBrowseParts(info.id,q,picker.group,offset);
   if(request!==serial)return;
   if(refresh&&offset&&offset>=page.total)return browse(0,[],q,true);
   pages=history;currentPage=offset;nextPage=page.next;browseQuery=q;
   const scroll=by("catalog").parentElement.scrollTop;
   results=page.items||[];searched=true;showResults();
   by("catalog").parentElement.scrollTop=refresh?scroll:0;
  }catch(e){if(request===serial){results=[];by("result").textContent=String(e)}}
 }
 return {
  active:()=>active,
  open(){category("garment");toggle(true);choose(-1)},
  acceptPartDrop(path){
   if(!active||clothing())return false;
   void readSource(path);return true;
  },
  async importCard(path){
   if(!active||reading||!info)return;
   const request=++serial,i=target;
   reading=true;closet.inert=true;feedback="正在读取服装卡…";paint();
   try{
    const src=await api.ModelGarmentSource(info.id,path);
    if(request===serial){
     const edits=garmentFromCard(path,src,i);
     setSource(false);
     commit(edits);
     return true;
    }
   }catch(e){if(request===serial){feedback=String(e);paint()}}
   finally{if(request===serial){reading=false;closet.inert=false}}
  },
  clear(){
   serial++;reading=false;closet.inert=false;picker.clear();toggle(false);
   target=-1;items=[];names=[];appliedNames=[];info=base=null;results=[];searched=false;
   feedback=status=stamp="";by("query").value="";by("items").replaceChildren();
   for(const d of by("targets").querySelectorAll("details"))d.open=true;
  },
  load(next,preview,keep){
   info=next;
   by("outfit").textContent=next.outfitNames?.[next.outfit]||"方案 "+(next.outfit+1);
   if(keep){
    appliedNames=labels.map((_,i)=>{
     const part=preview.parts.find(x=>x.role==="clothes"&&x.index===i);
     return part?.name||part?.asset;
    });
    return;
   }
   picker.load(next,preview);
   base=next.sculpt?.garments;
   by("compose").disabled=!base;
   by("compose").title=base?"编辑当前角色，另存为新卡":"此卡的衣装槽无法安全编辑。";
   if(!base)return;
   names=base.map((id,i)=>{
    const part=preview.parts.find(x=>x.role==="clothes"&&x.index===i);
    return id?part?.name||part?.asset||"#"+id:"空";
   });
  },
  sync(state,message,shown,exportable){
   picker.sync(state);by("export").disabled=by("cover-preview").disabled=!exportable;
   items=state.outfit;status=message;applied=shown||[];
   for(const id of ["undo","redo","apply","save"])
    by(id).disabled=document.getElementById("sc-"+id).disabled;
   const key=JSON.stringify([items,status,applied]);
   if(stamp!==key){stamp=key;feedback="";paint()}
  }
 };
}
