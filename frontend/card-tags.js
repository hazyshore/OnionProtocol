// One tag picker moves between the gallery and the active preview. Never
// mount controls on individual thumbnails or retain a second list of cards.
window.createCardTags = function({get,api,run,tell,ask,selection,write,undo,pin,shortcut,filter,save,finish,step}) {
  const page=get("cards-page"), dialog=get("rb-focus"), panel=get("rt-panel");
  const input=get("rt-input"), list=get("rt-list"), tree=get("rt-choices");
  const message=get("rt-message"), sidebar=get("rt-sidebar");
  panel.tabIndex=-1;
  const history=[], expanded=new Set(["常用标签","我的筛选"]);
  let settings={counts:{},favorites:[],recent:[],groups:[],filters:{}};
  let stats, setting=false, assign="";
  let rule={include:[],exclude:[]}, shortcuts=[], busy=false, total=0, targetID;
  const unique=values=>[...new Set(values.filter(Boolean))];
  const tags=()=>unique([...(settings.shortcuts||[]),...settings.favorites,...settings.groups.flatMap(g=>g.tags||[]),...Object.keys(settings.counts)]);
  const named=(el,name)=>{el.dataset.onionLiteral="";el.textContent=name;el.title=name;return el};
  function element(type,css,text) {
    const el=document.createElement(type);
    el.className=css;
    if(type==="button")el.type="button";
    if(text!=null)el.textContent=text;
    return el;
  }
  function task(fn) {
    return ()=>run(fn);
  }
  function notify(text){
    if(panel.hidden)tell(text);
    else message.textContent=text;
  }
  function summary(tags) {
    return {include:tags?.include||[],exclude:tags?.exclude||[],any:!!tags?.any,untagged:!!tags?.untagged};
  }
  function toggle(name,exclude=false) {
    const next=summary(rule);
    next.untagged=false;
    const key=exclude?"exclude":"include";
    const present=next[key].includes(name);
    next.include=next.include.filter(t=>t!==name);
    next.exclude=next.exclude.filter(t=>t!==name);
    if(!present)next[key].push(name);
    return filter(next);
  }
  function drawRule() {
    const bar=get("rt-filterbar");
    bar.hidden=!rule.untagged&&!rule.include.length&&!rule.exclude.length;
    get("rt-rule").textContent=rule.untagged?"未打标签":rule.include.length>1?(rule.any?"任意满足":"同时满足"):"标签筛选";
    get("rt-conditions").replaceChildren();
    for(const name of [...rule.include,...rule.exclude]){
      const negative=rule.exclude.includes(name);
      const chip=named(element("button",negative?"rt-negative":""),(negative?"排除 ":"")+name+" ×");
      chip.onclick=task(()=>toggle(name,negative));
      get("rt-conditions").append(chip);
    }
    for(const btn of sidebar.querySelectorAll("[data-rt-mode]")){
      const any=btn.dataset.rtMode==="any";
      btn.setAttribute("aria-pressed",String(any===!!rule.any));
      btn.onclick=task(()=>filter({...rule,any}));
    }
  }
  function renderTree(){
    drawRule();
    const search=get("rt-find").value.trim().toLowerCase();
    const keep=name=>name.toLowerCase().includes(search);
    const scroll=tree.scrollTop;
    const fragment=document.createDocumentFragment();
    function row(name,count){
      const item=element("div","rt-choice");
      const button=element("button","rt-name");
      button.append(named(element("span",""),name),element("small","",count?.toLocaleString()));
      item.append(button);
      return item;
    }
    function tagRow(name){
      const item=row(name,settings.counts[name]||0);
      item.dataset.tagDrop=name;
      const include=rule.include.includes(name), exclude=rule.exclude.includes(name);
      const button=item.firstChild;
      button.setAttribute("aria-pressed",String(include));
      button.title="点击组合筛选，拖入卡片添加「"+name+"」";
      button.onclick=task(()=>toggle(name));
      const minus=element("button","rt-exclude","−");
      minus.setAttribute("aria-pressed",String(exclude));
      minus.title=(exclude?"取消排除":"排除")+"「"+name+"」";
      minus.onclick=task(()=>toggle(name,true));
      item.append(minus);
      return item;
    }
    function group(label,names,make=tagRow,open=false){
      if(!names.length)return;
      const details=element("details","rt-group");
      details.open=!!search||open||expanded.has(label);
      const head=element("summary","",label+" · "+names.length);
      details.append(head);
      const populate=()=>{
        if(!details.open||details.children.length>1)return;
        let offset=0;
        function more(){
          for(const name of names.slice(offset,offset+60))details.append(make(name));
          offset+=60;
          if(offset<names.length){
            const btn=element("button","rt-more","显示更多");
            btn.onclick=()=>{btn.remove();more()};
            details.append(btn);
          }
        }
        more();
      };
      head.onclick=()=>{
        if(details.open)expanded.delete(label);else expanded.add(label);
      };
      details.ontoggle=populate;
      populate();
      fragment.append(details);
    }
    if(!search){
      const item=row("未打标签",Math.max(0,total-(settings.tagged||0)));
      item.firstChild.setAttribute("aria-pressed",String(!!rule.untagged));
      item.firstChild.onclick=task(()=>filter({untagged:!rule.untagged,include:[],exclude:[]}));
      fragment.append(item);
    }
    group("我的筛选",Object.keys(settings.filters).filter(keep),name=>{
      const item=row(name);
      item.firstChild.onclick=task(()=>filter(summary(settings.filters[name])));
      const del=element("button","rt-exclude","×");
      del.title="删除已保存的筛选";
      del.onclick=task(async()=>{
        if(await ask("删除筛选",name,[],"删除"))await save(name,{},true);
      });
      item.append(del);
      return item;
    });
    group("常用标签",settings.favorites.filter(keep));
    const grouped=new Set(settings.favorites);
    for(const g of settings.groups){
      group(g.name,(g.tags||[]).filter(keep));
      for(const name of g.tags||[])grouped.add(name);
    }
    const rest=tags().filter(name=>!grouped.has(name)&&keep(name)).sort((a,b)=>a.localeCompare(b,"zh-CN"));
    group("其他标签",rest,tagRow,!settings.favorites.length&&!settings.groups.length);
    if(!fragment.childElementCount||!tags().length)fragment.append(element("p","rt-empty",search?"没有匹配标签":"选中卡片后按 T 新建标签"));
    tree.replaceChildren(fragment);
    tree.scrollTop=scroll;
  }

  get("rt-expand").onclick=e=>{
    const box=get("rt-tree");
    box.hidden=!box.hidden;
    e.currentTarget.setAttribute("aria-expanded",String(!box.hidden));
  };
  get("rt-find").oninput=renderTree;
  get("rt-clear").onclick=task(()=>filter({include:[],exclude:[]}));
  get("rt-save").onclick=task(async()=>{
    const answer=await ask("保存标签筛选","可在左侧「我的筛选」中再次使用。",[{label:"筛选名称",required:true}],"保存");
    const name=answer?.[0]?.trim();
    if(!name)return;
    if(Object.hasOwn(settings.filters,name)&&!await ask("覆盖已有筛选",name,[],"覆盖"))return;
    expanded.add("我的筛选");
    await save(name,rule,false);
  });

  function numbers(previous=[]){
    const fixed=settings.shortcuts||[];
    const auto=unique([...previous,...settings.favorites,...settings.recent,...Object.keys(settings.counts)]).filter(t=>!fixed.includes(t));
    return Array.from({length:9},(_,i)=>fixed[i]||auto.shift()||"");
  }
  function configure(name){
    setting=true;
    assign=name;
    drawPanel();
    list.scrollTop=0;
    panel.focus({preventScroll:true});
  }
  get("rt-keys").onclick=()=>{
    if(setting){setting=false;assign="";drawPanel()}
    else configure("");
  };
  async function bind(key,name){
    if(busy)return;
    busy=true;
    try {
      await shortcut(key,name);
      shortcuts=numbers();
      message.textContent=name?"已绑定 "+key+" · "+name:"快捷键已恢复自动分配";
      setting=false;
      assign="";
    }catch(err){notify(err?.message||String(err))}
    finally{busy=false;drawPanel()}
  }
  function drawPanel(){
    if(panel.hidden)return;
    const {counts,size,first}=stats ||= selection();
    if(targetID!==first){message.textContent="";targetID=first}
    get("rt-target").textContent="已选 "+size.toLocaleString()+" 张";
    const mixed=[...counts.values()].some(value=>value!==size);

    get("rt-undo").disabled=!history.length||busy;
    get("rt-add").disabled=busy||!size||!input.value.trim();
    panel.setAttribute("aria-busy",String(busy));
    const search=input.value.trim().toLowerCase(), oldTop=list.scrollTop;
    const fragment=document.createDocumentFragment();
    const shown=new Set();
    get("rt-keys").setAttribute("aria-pressed",String(setting));
    get("rt-keys").textContent=setting?"完成":"键位";
    if(setting){
      const label=element("h4","",assign?"为「"+assign+"」选择数字键":"选择下方标签，再指定数字键");
      fragment.append(label);
      if(assign){
        const keys=element("div","rt-bindings");
        shortcuts.forEach((name,i)=>{
          const key=element("button","",String(i+1));
          key.title=name?"当前为「"+name+"」":"未分配";
          key.disabled=busy;
          key.setAttribute("aria-pressed",String(settings.shortcuts?.[i]===assign));
          key.onclick=()=>bind(i+1,assign);
          keys.append(key);
        });
        fragment.append(keys);
        const fixed=settings.shortcuts?.indexOf(assign)??-1;
        if(fixed>=0){
          const clear=element("button","rt-reset","取消固定 "+(fixed+1));
          clear.onclick=()=>bind(fixed+1,"");
          fragment.append(clear);
        }
      }
    }
    function chip(name,index){
      const n=counts.get(name)||0;
      const full=n>0&&n===size, partial=n>0&&!full;
      const cell=element("div","rt-chip");
      cell.dataset.state=full?"all":partial?"some":"none";
      const button=element("button","rt-toggle");
      button.disabled=!size||busy;
      button.setAttribute("aria-pressed",partial?"mixed":String(full));
      button.title=(full?"移除":partial?"补齐":"添加")+"「"+name+"」";
      if(index>=0)button.append(element("kbd","",index+1));
      button.append(named(element("span",""),name));
      if(n)button.append(element("small","",partial?n+"/"+size:"✓"));
      if(setting)button.title="指定快捷键";
      button.onclick=()=>setting?configure(name):change([name],!full);
      button.oncontextmenu=e=>{e.preventDefault();configure(name)};
      cell.append(button);
      if(partial&&!setting){
        const minus=element("button","rt-minus","−");
        minus.title="从已有的 "+n+" 张卡片移除「"+name+"」";
        minus.disabled=busy;
        minus.onclick=()=>change([name],false);
        cell.append(minus);
      }
      const favorite=settings.favorites.includes(name);
      const star=element("button","rt-star",favorite?"★":"☆");
      star.setAttribute("aria-pressed",String(favorite));
      star.title=favorite?"取消常用":"设为常用";
      star.disabled=busy;
      star.onclick=task(async()=>{await pin(name,!favorite);shortcuts=numbers();drawPanel()});
      cell.append(star);
      return cell;
    }
    function group(label,names,numbered=false){
      const values=unique(names).filter(name=>!shown.has(name)&&name.toLowerCase().includes(search));
      if(!values.length)return;
      const host=element("div","rt-chips");
      fragment.append(element("h4","",label),host);
      for(const name of values.slice(0,80)){
        shown.add(name);
        host.append(chip(name,numbered?shortcuts.indexOf(name):-1));
      }
      if(values.length>80)host.append(element("span","rt-empty","另有 "+(values.length-80)+" 个，可搜索查找"));
    }
    group(mixed?"虚线标签点按补齐，− 移除":"快捷键 · 常用优先",shortcuts,true);
    group("已添加",[...counts.keys()]);
    group("常用标签",settings.favorites);
    group("最近使用",settings.recent);
    for(const g of settings.groups)group(g.name,g.tags||[]);
    group("其他标签",Object.keys(settings.counts));
    if(!shown.size)fragment.append(element("p","rt-empty",search?"按 Enter 添加或创建标签":"输入标签名称，按 Enter 添加。可一次输入多个。"));
    if(list.contains(document.activeElement))panel.focus({preventScroll:true});
    list.replaceChildren(fragment);
    list.scrollTop=oldTop;
  }
  async function change(names,add,ids,undoToken){
    if(busy)return;
    if(!undoToken && !ids)ids=selection(true).ids;
    if(!undoToken && !ids.length){notify("请先选择卡片");return}
    busy=true;
    notify(undoToken?"正在撤销…":"正在保存…");
    drawPanel();
    try{
      const result=undoToken?await undo(undoToken):await write(ids,names,add);
      if(undoToken)history.pop();
      else if(result.token){
        history.push(result.token);
        if(history.length>20)history.shift();
      }
      shortcuts=numbers(panel.hidden?[]:shortcuts);
      notify(!result.changed?"标签没有变化":(undoToken?"已撤销":add?"已添加":"已移除")+" "+result.changed.toLocaleString()+" 个标记");
      return true;
    }catch(err){notify(err?.message||String(err));return false}
    finally{busy=false;drawPanel()}
  }
  const revert=()=>history.length&&change([],false,null,history.at(-1));
  function hide(){
    if(panel.hidden)return;
    if(dialog.open && panel.contains(document.activeElement))get("cf-close").focus({preventScroll:true});
    panel.hidden=true;
    setting=false;assign="";
    dialog.classList.remove("rt-editing");
    page.append(panel);
    input.value="";
    void run(finish);
  }
  function show(focusInput=false){
    if(!(stats ||= selection()).size){tell("请先选择卡片");return}
    if(dialog.open){
      dialog.querySelector(".cf-right").append(panel);
      dialog.classList.add("rt-editing");
    }
    if(panel.hidden){
      shortcuts=numbers();
      message.textContent="";
      panel.hidden=false;
      list.scrollTop=0;
    }
    drawPanel();
    if(focusInput){input.focus();input.select()}
    else panel.focus({preventScroll:true});
  }
  get("rt-quick").onclick=get("rb-tag-card").onclick=get("rb-tag-selected").onclick=()=>show(true);
  get("rt-context").onclick=()=>{get("rb-context-menu").hidePopover();show(true)};
  get("cf-tag").onclick=()=>show(false);
  get("rt-close").onclick=hide;
  get("rt-undo").onclick=revert;
  dialog.addEventListener("close",()=>{if(!dialog.open){hide();void run(finish)}});
  panel.onclick=e=>e.stopPropagation();
  input.oninput=()=>{list.scrollTop=0;drawPanel()};
  get("rt-form").onsubmit=async e=>{
    e.preventDefault();
    const names=unique(input.value.split(/[,，、;；\n]+/).map(v=>v.trim()));
    if(names.length&&await change(names,true)){
      input.value="";
      drawPanel();
      input.focus();
    }
  };
  document.addEventListener("keydown",e=>{
    if(page.hidden||dialog.hasAttribute("data-comparing")||e.isComposing||document.querySelector("dialog[open]:not(#rb-focus)")||page.classList.contains("rb-dragging"))return;
    const typing=e.target.closest("input,textarea,select,[contenteditable]");
    const command=e.ctrlKey||e.metaKey||e.altKey;
    if(dialog.open && panel.hidden && !command && !e.shiftKey && /^[1-5]$/.test(e.key))return;
    const binding=window.onionKeys.action(e,dialog.open?"preview":"cards");
    let action;
    if(e.key==="Escape"&&setting)action=()=>get("rt-keys").click();
    else if(e.key==="Escape"&&!panel.hidden) action=hide;
    else if(dialog.open&&!panel.hidden&&["prevCard","nextCard"].includes(binding)&&(!typing||e.target===input&&!input.value)){
      action=task(()=>step(binding==="prevCard"?-1:1));
    }
    else if(typing && (e.target!==input || input.value || !command))return;
    else if(binding==="tagUndo"&&history.length)action=revert;
    else if(binding==="tag")action=()=>show(!dialog.open);
    else if(!command&&/^[1-9]$/.test(e.key)&&(dialog.open||!panel.hidden)){
      if(setting){
        if(assign){e.preventDefault();void bind(Number(e.key),assign)}
        return;
      }
      const name=(panel.hidden?numbers():shortcuts)[Number(e.key)-1];
      if(name)action=()=>{
        if(panel.hidden)show();
        const {size,counts}=selection();
        change([name],counts.get(name)!==size);
      };
    }
    if(action){e.preventDefault();e.stopImmediatePropagation();if(!e.repeat)action()}
  },true);
  return {
    hide,change,selectionChanged(){stats=null;drawPanel()},
    opened:()=>!panel.hidden,
    settings(value,count){
      settings=value;
      total=count;
      sidebar.hidden=false;
      shortcuts=numbers(panel.hidden?[]:shortcuts);
      renderTree();
      drawPanel();
    },
    rule(value){rule=summary(value);renderTree()},
    preview(){if(!panel.hidden)show()}
  };
};
