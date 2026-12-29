const get=id=>document.getElementById("me-"+id);
function eye(button,hidden,compact=false){
  const text=hidden?"显示":"隐藏";
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 24 24");svg.setAttribute("aria-hidden","true");
  const line=document.createElementNS(svg.namespaceURI,"path");
  line.setAttribute("d","M2 12Q12 -3 22 12Q12 27 2 12ZM15 12A3 3 0 1 1 9 12A3 3 0 1 1 15 12"+(hidden?"M3 3L21 21":""));
  svg.append(line);button.replaceChildren(svg);
  if(!compact)button.append(text);
  button.title=text;button.setAttribute("aria-label",text+"物体");
}

// Renderers are scoped by outfit slot. Two slots can contain the same mesh
// name, and the face and body share a material scope but have distinct labels.
export function objectHierarchy(objects){
  const branches=new Map();
  for(const o of objects){
    const label=({1:"衣装",2:"饰品",3:"头发"})[o.object]||o.label;
    if(!branches.has(label))branches.set(label,[]);
    branches.get(label).push(o);
  }
  return [...branches].map(([label,items])=>({label,items:items.sort((a,b)=>a.slot-b.slot)}));
}
function control(label,cls,click){
  const b=document.createElement("button");
  b.type="button";b.className=cls;b.textContent=label;b.onclick=click;
  return b;
}

// Visibility is independent of the clothing-group switches. Persist the same
// renderer name and object/slot scope used by the MaterialEditor reader.
export function objectInspector(session,readonly,{read,write,focus}){
  const {objects,byMesh,groups}=session;
  let selected=null,hiddenOnly=false;
  const props=["hide","cast","receive","normals","offscreen"];
  const hidden=o=>!!o.hidden;
  const list=get("rows"),find=get("find"),fold=get("tree-fold");
  const entries=new Map(),branches=[],collapsed=new Set();
  const materials=document.createElement("div");
  materials.className="me-material-children";
  let materialOwner=null;
  function reveal(){
    const entry=entries.get(selected);
    if(!entry)return;
    if(entry.node.hidden){
      hiddenOnly=false;find.value="";filter();
    }
    expand(entry.branch,true);
    requestAnimationFrame(()=>{
      if(entry.node.isConnected&&selected===entry.object)
        entry.node.scrollIntoView({block:"nearest",inline:"nearest"});
    });
  }
  function choose(o,key,fromList=false){
    // Reset the old scroll position before changing the inspector layout.
    get("scroll").scrollTop=0;
    selected=o;
    if(o&&fromList)collapsed.delete(entries.get(o).branch.label);
    get("renderer").open=false;
    get("query").value="";
    get("query").hidden=!!o;
    focus(o,key);
    if(o&&(!fromList||o.materials.size>1))reveal();
  }
  function toggle(o){
    if(readonly)session.visibility(o,!hidden(o));
    else write(o,0,hidden(o)?1:0);
    refresh();
  }
  function expand(branch,on,remember=true){
    if(remember&&!find.value.trim()&&!hiddenOnly){
      if(on)collapsed.delete(branch.label);else collapsed.add(branch.label);
    }
    branch.children.hidden=!on;
    branch.header.setAttribute("aria-expanded",String(on));
    fold.textContent=branches.some(b=>!b.node.hidden&&b.children.hidden)?"展开":"收起";
  }
  function build(){
    const previous=new Set(branches.map(b=>b.label));
    entries.clear();branches.length=0;list.replaceChildren();materialOwner=null;
    for(const {label,items} of objectHierarchy(objects.values())){
      const node=document.createElement("div"),children=document.createElement("div");
      const header=control(label,"me-branch",()=>expand(branch,children.hidden));
      const count=document.createElement("small");
      const branch={label,node,children,header,count,items};
      header.append(count);children.className="me-children";
      node.append(header,children);list.append(node);branches.push(branch);
      if(!previous.has(label)&&items.length>8)collapsed.add(label);
      for(const o of items){
        const row=document.createElement("div"),name=document.createElement("span");
        row.className="me-leaf";
        const target=control("","me-node",()=>{
          const q=find.value.trim().toLowerCase();
          const key=q?[...o.materials].find(k=>groups.get(k)?.name.toLowerCase().includes(q)):undefined;
          choose(o,key,true);
        });
        const check=control("","me-eye",()=>toggle(o));
        if(label!==o.label){
          const tag=document.createElement("small");
          tag.textContent=o.object===2?String(o.slot+1).padStart(2,"0"):o.label;
          target.append(tag);
        }
        name.textContent=[...o.names].join(" / ")+(o.dormant?" · 卡内":"");
        target.append(name);
        target.title=[...new Set([label,o.label,o.name,...o.names,...[...o.materials].map(k=>groups.get(k)?.name||k)])].join(" · ");
        row.append(target,check);children.append(row);
        entries.set(o,{object:o,node:row,target,check,branch,search:target.title.toLowerCase()});
      }
    }
    filter();
  }
  function filter(){
    const q=find.value.trim().toLowerCase();
    let total=0;
    for(const b of branches){
      let shown=0;
      for(const o of b.items){
        const e=entries.get(o);
        e.node.hidden=hiddenOnly&&!hidden(o)||!e.search.includes(q);
        if(!e.node.hidden)shown++;
      }
      total+=shown;
      b.node.hidden=!shown;b.count.textContent=shown;
      expand(b,!!q||hiddenOnly||!collapsed.has(b.label),false);
    }
    get("hidden").setAttribute("aria-pressed",String(hiddenOnly));
    fold.disabled=!total;
    list.dataset.empty=total?"":hiddenOnly&&!q?"暂无隐藏物体":"没有匹配的物体";
  }
  function rows(){
    if(entries.size!==objects.size)build();
    if(materialOwner!==selected){
      materialOwner=selected;
      materials.remove();materials.replaceChildren();
      if(!readonly&&selected?.materials.size>1){
        for(const key of selected.materials){
          const mat=groups.get(key);
          if(!mat)continue;
          const b=control(mat.name,"me-submaterial",()=>choose(selected,key,true));
          b.title=mat.name;b.value=key;materials.append(b);
        }
        entries.get(selected).node.append(materials);
      }
    }
    for(const b of materials.children)b.setAttribute("aria-pressed",String(b.value===get("material").value));
    let changed=false;
    for(const [o,e] of entries){
      if(e.hidden!==hidden(o)){
        changed=true;e.hidden=hidden(o);
        eye(e.check,e.hidden,true);
        e.check.setAttribute("aria-label",e.check.title+" "+o.name);
        e.node.toggleAttribute("data-hidden",e.hidden);
      }
      if(e.selected!==(o===selected)){
        e.selected=o===selected;
        e.target.setAttribute("aria-pressed",String(e.selected));
      }
    }
    if(changed&&hiddenOnly)filter();
  }
  list.onkeydown=e=>{
    const target=e.target;
    if(!target.matches(".me-node,.me-branch,.me-submaterial"))return;
    const buttons=[...list.querySelectorAll(".me-node,.me-branch,.me-submaterial")].filter(b=>!b.closest("[hidden]"));
    const i=buttons.indexOf(target);
    let next;
    if(e.key==="ArrowDown")next=buttons[i+1];
    else if(e.key==="ArrowUp")next=buttons[i-1];
    else if(e.key==="Home")next=buttons[0];
    else if(e.key==="End")next=buttons.at(-1);
    else if(e.key==="ArrowLeft"||e.key==="ArrowRight"){
      const right=e.key==="ArrowRight";
      if(target.matches(".me-branch")){
        if(target.getAttribute("aria-expanded")!==String(right))target.click();
        else if(right)next=buttons[i+1];
      }else if(!right)next=target.matches(".me-submaterial")?target.closest(".me-leaf").querySelector(".me-node"):target.closest(".me-children").previousElementSibling;
      else if(target.matches(".me-node"))next=target.closest(".me-leaf").querySelector(".me-submaterial");
    }else return;
    e.preventDefault();next?.focus();
  };
  function refresh(){
    const n=[...objects.values()].filter(hidden).length;
    get("hidden").textContent="已隐藏 "+n;
    get("clear").setAttribute("aria-pressed",String(!selected));
    get("choice").hidden=!selected;
    get("hide").hidden=!selected;
    get("renderer").hidden=readonly||!selected||selected.dormant;
    const name=get("object");
    get("choice").toggleAttribute("data-selected",!!selected&&!hidden(selected));
    if(selected){
      const names=[...selected.names].join(" / ");
      name.title=selected.name+" · "+names;
      name.textContent=names;
      get("part").textContent=selected.label+" · "+selected.materials.size+" 个材质"+(hidden(selected)?" · 已隐藏":"");
      eye(get("hide"),hidden(selected));
      if(selected.dormant){
        get("part").textContent=selected.label+(hidden(selected)?" · 卡内隐藏，另存后重开可显示":" · 另存后重开显示");
        rows();return;
      }
      for(let i=1;i<props.length;i++){
        const value=read(selected,i);
        if(i===1)get("cast").value=String(value);
        else get(props[i]).checked=!!value;
      }
    }else{
      get("part").textContent=objects.size+" 个渲染器";
      name.title="其他面板中按住 Ctrl 单击可直接选取";
      name.textContent="单击模型选取物体，拖动旋转";
    }
    rows();
  }
  get("browse").onclick=()=>{
    const tree=get("tree");
    tree.hidden=!tree.hidden;
    get("browse").setAttribute("aria-expanded",String(!tree.hidden));
    if(!tree.hidden&&selected)reveal();
  };
  get("hidden").onclick=()=>{hiddenOnly=!hiddenOnly;filter();};
  fold.onclick=()=>{
    const open=branches.some(b=>!b.node.hidden&&b.children.hidden);
    for(const b of branches)if(!b.node.hidden)expand(b,open);
  };
  find.oninput=filter;
  get("clear").onclick=()=>choose(null);
  get("hide").onclick=()=>toggle(selected);
  for(let i=1;i<props.length;i++){
    get(props[i]).onchange=e=>write(selected,i,Number(i===1?e.target.value:e.target.checked));
  }
  find.value="";build();get("query").hidden=false;get("renderer").open=false;
  return {refresh,choose,toggle,dispose(){list.onkeydown=null;list.replaceChildren();},
    pick({mesh,index}){
      const hit=byMesh.get(mesh);
      if(!hit||!groups.has(hit.slots[index])&&!hit.target.materials.size)return false;
      const key=hit.slots[index];
      if(hit.target===selected&&(readonly||key===get("material").value)){focus(selected,key,true);reveal();}
      else choose(hit.target,key);
      return true;
    }};
}
