// Match the exact zero-based ME scope, including extended slots. A renderer
// may have several sub-materials and a material can bind to several renderers.
export function slotRows({objects,groups},slot){
 const rows=[];
 for(const target of objects.values()){
  if(target.object!==2||target.slot!==slot)continue;
  for(const key of target.materials){
   const group=groups.get(key);
   if(group?.object===2&&group.slot===slot)rows.push({target,group});
  }
  if(!target.materials.size&&target.dormant)rows.push({target,group:null});
 }
 return rows;
}
export function slotColors(source){
 const hair=/hair/i.test(source.shader)||source.hairComponent?.strand;
 const labels=hair?["发色","发根","发梢"]:["主色","副色","第三色"];
 const options=[["_BaseColor","基色"],["_Color",labels[0]],["_Color2",labels[1]],["_Color3",labels[2]],["_Color4","第四色"],
  ["_LineColor","描边"],["_linecolor","描边"],["_ShadowColor","阴影"],["_shadowcolor","阴影"]];
 const painted=hair&&source.edited?.has("_MainTex")&&
  !source.textures?.some(t=>t.property==="_ColorMask"&&t.texture);
 const colors=options.filter(([k])=>source.colors?.[k]?.length===4&&
  !(painted&&(k==="_Color2"||k==="_Color3")));
 // For shaders declaring both casings favour the one used by the card.
 return colors.filter(([key])=>!colors.some(([other])=>other!==key&&other.toLowerCase()===key.toLowerCase()&&
  (source.edited?.has(other)&&!source.edited?.has(key)||!!source.edited?.has(other)===!!source.edited?.has(key)&&other<key))).slice(0,5);
}

export function accessoryLink({session,inspector,readonly,locked,current,update,hex}){
 return function link(slot){
  const rows=slotRows(session,slot);
  if(!rows.length)return null;
  const {object,active}=current();
  // A renderer hidden by the card has no material. Keep that explicit
  // object selection even when another renderer in the same slot is visible.
  const row=rows.find(r=>r.target===object&&(r.group===active||!r.group))||
   rows.find(r=>r.target===object)||rows.find(r=>r.group&&r.group===active)||
   rows.find(r=>!r.target.hidden)||rows[0];
  const choose=r=>inspector.choose(r.target,r.group?.key);
  if(locked())return null;
  if(row.target!==object||row.group&&row.group!==active&&!readonly)choose(row);
  const {target,group}=row;
  const state=()=>current();
  const valid=()=>!readonly&&!locked()&&state().object===target&&state().active===group;
  const source=group&&state().source;
  return {
   rows,row,readonly,
   choose:i=>{if(!locked()&&rows[i])choose(rows[i])},
   toggle:()=>{if(!locked()&&!readonly)inspector.toggle(target)},
   shader:source?.shader,
   colors:source&&!readonly?slotColors(source).map(([key,label])=>{
    const original=source.colors[key];
    const edit=()=>state().delta("color",key);
    const value=()=>edit()?.value??original;
    return {key,label,get value(){return hex(value())},get changed(){return !!edit()},
     set(text){
      if(!valid()||!/^#[0-9a-f]{6}$/i.test(text))return;
      const rgba=[...text.slice(1).match(/../g).map(n=>parseInt(n,16)/255),value()[3]];
      update(key,text.toLowerCase()===hex(original)&&rgba[3]===original[3]?null:{value:rgba,original});
     },
     reset(){if(valid())update(key,null)}
    };
   }):[]
  };
 };
}
