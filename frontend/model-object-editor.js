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

// Visibility is independent of the clothing-group switches. Persist the same
// renderer name and object/slot scope used by the MaterialEditor reader.
export function objectInspector(session,readonly,{read,write,focus}){
  const {objects,byMesh,groups}=session;
  let selected=null,hiddenOnly=false;
  const props=["hide","cast","receive","normals","offscreen"];
  const hidden=o=>!!o.hidden;
  const pane=document.getElementById("model-material");
  function tree(open,only=false){
    hiddenOnly=only;
    get("tree").hidden=!open;
    get("browse").setAttribute("aria-expanded",String(open&&!only));
    get("hidden").setAttribute("aria-pressed",String(open&&only));
    get("find").value="";
    rows();
  }
  function choose(o,key){
    selected=o;
    tree(false);
    get("renderer").open=false;
    get("query").value="";
    get("query").hidden=!!o;
    focus(o,key);
    pane.scrollTop=0;
  }
  function toggle(o){
    if(readonly)session.visibility(o,!hidden(o));
    else write(o,0,hidden(o)?1:0);
    refresh();
  }
  function rows(){
    const list=get("rows");
    list.replaceChildren();
    if(get("tree").hidden)return;
    const q=get("find").value.trim().toLowerCase();
    for(const o of objects.values()){
      if(hiddenOnly&&!hidden(o))continue;
      const title=[o.label,o.name,...o.names,...o.materials].join(" · ");
      if(!title.toLowerCase().includes(q))continue;
      const row=document.createElement("div"),target=document.createElement("button"),check=document.createElement("button");
      target.type=check.type="button";
      target.textContent=o.label+" · "+[...o.names].join(" / ")+(o.dormant?" · 卡内":"");
      target.title=title;
      target.setAttribute("aria-pressed",String(o===selected));
      target.onclick=()=>choose(o);
      eye(check,hidden(o),true);
      check.setAttribute("aria-label",check.title+" "+o.name);
      check.onclick=()=>toggle(o);
      row.toggleAttribute("data-hidden",hidden(o));
      row.append(target,check);list.append(row);
    }
    if(!list.children.length)list.textContent=hiddenOnly&&!q?"暂无隐藏物体":"没有匹配的物体";
  }
  function refresh(){
    const n=[...objects.values()].filter(hidden).length;
    get("hidden").textContent="已隐藏 "+n;
    get("clear").disabled=!selected&&get("tree").hidden;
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
  get("browse").onclick=()=>tree(get("tree").hidden||hiddenOnly);
  get("hidden").onclick=()=>tree(get("tree").hidden||!hiddenOnly,true);
  get("find").oninput=rows;
  get("clear").onclick=()=>choose(null);
  get("hide").onclick=()=>toggle(selected);
  for(let i=1;i<props.length;i++){
    get(props[i]).onchange=e=>write(selected,i,Number(i===1?e.target.value:e.target.checked));
  }
  tree(false);get("query").hidden=false;get("renderer").open=false;
  return {refresh,choose,toggle,dispose(){get("rows").replaceChildren();},
    pick({mesh,index}){
      const hit=byMesh.get(mesh);
      if(!hit||!groups.has(hit.slots[index])&&!hit.target.materials.size)return false;
      const key=hit.slots[index];
      if(hit.target===selected&&(readonly||key===get("material").value))focus(selected,key,true);
      else choose(hit.target,key);
      return true;
    }};
}
