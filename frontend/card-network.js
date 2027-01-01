// One compact dependency index per active listing. A new filter, scan or
// tab creates a new viewport and releases the old index with it.
window.createCardNetwork=function({get,api,media,networkScope}){
  const el=id=>get("cn-"+id), dialog=get("rb-network"), stage=el("stage");
  const cache=new WeakMap();
  let active=null, zoom=1, dx=0, dy=0, drag=null, frame=0, previewMods=new Map();
  const number=n=>n.toLocaleString();
  const nodeAt=(s,i)=>s.index.nodes.get(i);
  const title=(s,i)=>nodeAt(s,i)?.title||s.scope.card(i).name;
  function packages(rows){
    const result=new Map();
    for(const row of rows){
      const pack=row.packages?.find(p=>p.enabled)||row.packages?.[0];
      if(pack)result.set(row.guid.trim().toLowerCase(),{name:pack.name,thumbnail:pack.thumbnail});
    }
    return result;
  }
  const modName=(s,guid)=>s.packs.get(guid)?.name||guid;
  function describe(rows){
    previewMods=packages(rows);
    if(active && active.center===active.origin)updatePacks(active,previewMods);
  }
  function updatePacks(s,packs){
    s.packs=packs;
    for(const e of s.graph?.icons||[]){e.icon.remove();e.icon=null}
    s.graph?.icons.clear();
    details(s);summary(s);schedule();
  }
  async function loadPacks(s,i){
    try{
      const rows=await api.CardBrowserNetworkMods(s.scope.ids[i]);
      if(active===s && s.center===i)updatePacks(s,packages(rows||[]));
    }catch{
      // GUIDs and the package fallback remain usable without a Mod index.
    }
  }
  const guid=(s,m)=>s.index.guids[m];
  function indexNode(s,i,row){
    if(!row.mods){s.skipped++;return}
    const {keys,guids,lists,nodes}=s.index;
    const mods=row.mods.map(key=>{
      if(!keys.has(key)){
        keys.set(key,guids.length);
        guids.push(key);
        lists.push([]);
      }
      const m=keys.get(key);
      lists[m].push(i);
      return m;
    });
    nodes.set(i,{title:row.title,mods:Uint32Array.from(mods)});
  }
  function common(s,a,b){
    const keys=new Set(nodeAt(s,a)?.mods);
    return Array.from(nodeAt(s,b)?.mods||[]).filter(m=>keys.has(m));
  }
  function rebuild(s){
    s.pick=s.center;
    s.hover=null;
    s.epoch++;
    s.graph=null;
    clearTimeout(s.tipTimer);
    s.tipID=null;
    el("nodes").replaceChildren();
    el("icons").replaceChildren();
    el("tip").hidden=true;
    ctx.clearRect(0,0,canvas.width,canvas.height);
    s.key=null;
    render(s);
    details(s);
  }
  function center(s,i,filter=null){
    s.center=i;s.filter=filter;
    s.packs=i===s.origin?previewMods:new Map();
    if(i!==s.origin)void loadPacks(s,i);
    reset();
    rebuild(s);
  }
  function filterBy(s,m,i){
    if(s.filter===m)s.filter=null;
    else if(!nodeAt(s,s.center).mods.includes(m)){center(s,i,m);return}
    else s.filter=m;
    reset();
    rebuild(s);
  }
  function select(s,i){
    s.pick=i;
    s.hover=null;
    details(s);
    paint();
  }
  function details(s){
    const i=s.pick, card=s.scope.card(i), root=i===s.center;
    const p=s.graph?.byID.get(i);
    const via=p?.via??s.center;
    const mods=root?Array.from(nodeAt(s,i)?.mods||[]):common(s,via,i);
    el("art").src=media("tile",card);
    el("name").textContent=title(s,i);
    el("file").textContent=card.file;
    el("file").title=card.file;
    el("role").textContent=root?"中心卡片":via===s.center?"直接关联":"间接关联";
    el("center").disabled=root;
    el("preview").textContent=i===s.origin?"返回预览":"打开预览";
    const route=el("route");
    route.hidden=root;
    route.replaceChildren();
    if(!root){
      const path=[i];
      let q=p;
      while(q && q.i!==s.center){
        path.unshift(q.via);
        q=s.graph.byID.get(q.via);
      }
      for(const id of path){
        const button=document.createElement("button");
        button.textContent=button.title=title(s,id);
        button.onclick=()=>select(s,id);
        if(route.childElementCount)route.append(" → ");
        route.append(button);
      }
    }
    el("label").textContent=(root?"所需 Mod":via===s.center?"共同 Mod":"与上张卡共同的 Mod")+" · "+mods.length;
    mods.sort((a,b)=>s.index.lists[b].length-s.index.lists[a].length);
    const list=el("mods");
    list.replaceChildren(...mods.map(m=>{
      const item=document.createElement("button"), name=document.createElement("span"), count=document.createElement("b");
      const key=guid(s,m);
      item.dataset.key=m;
      name.textContent=modName(s,key);
      name.dataset.onionLiteral="";
      item.title=key+" · "+(s.index.lists[m].length-1)+" 张关联卡片";
      count.textContent=number(s.index.lists[m].length-1);
      item.append(name,count);
      item.setAttribute("aria-pressed",String(m===s.filter));
      item.onclick=()=>filterBy(s,m,i);
      return item;
    }));
    list.scrollTop=0;
  }

  // Expand shared GUIDs once each. Keep the predecessor so even an indirect
  // selection can show a concrete, navigable chain of shared dependencies.
  function neighborhood(s){
    const {nodes,lists}=s.index;
    const cards=[],seen=new Set(),used=new Set();
    function add(i,parent){
      if(seen.has(i))return;
      seen.add(i);
      cards.push({i,parent,mods:nodes.get(i).mods});
    }
    add(s.center,0);
    for(let j=0;j<cards.length && cards.length<=s.limit;j++){
      const keys=s.filter!=null?[s.filter]:Array.from(cards[j].mods);
      keys.sort((a,b)=>lists[a].length-lists[b].length);
      for(const m of keys){
        if(used.has(m))continue;
        used.add(m);
        for(const i of lists[m]){
          add(i,j);
          if(cards.length>s.limit)break;
        }
        if(cards.length>s.limit)break;
      }
    }
    s.more=cards.length>s.limit;
    if(s.more)cards.pop();
    return cards;
  }
  function summary(s){
    const count=s.graph?.points.length||1;
    el("count").textContent=(s.more?"展示 ":"")+number(count-1)+" 张关联卡 · "+number(s.graph?.edges.length||0)+" 条连线";
    el("count").title=s.more && s.limit>=3072?"当前显示上限为 3,072 张，可切换中心或按 Mod 筛选":"";
    el("more").hidden=!s.more || s.limit>=3072;
    el("more").disabled=s.busy;
    el("more").textContent=s.busy?"布局中…":"展开更多";
    el("origin").hidden=s.center===s.origin;
    el("filter").hidden=s.filter==null;
    const key=guid(s,s.filter);
    el("filter").textContent=key?modName(s,key)+"  ×":"";
    el("filter").title=key?"取消筛选 · "+key:"";
    const root=nodeAt(s,s.center);
    el("message").textContent=s.error || (!root ? (s.running?"正在读取中心卡片…":"无法读取中心卡片，请刷新列表后重试") :
      !root.mods.length?"这张卡没有检测到 Mod 依赖":count>1?"":s.busy?"正在布局关联网络…":s.running?"正在查找共同 Mod…":
      s.queue.length?"已读卡片中暂无关联，可继续扫描":"当前列表中没有符合条件的关联卡片");
  }
  function render(s){
    const key=s.epoch+"/"+s.index.nodes.size;
    if(s.busy){s.redraw=true;summary(s);return}
    if(nodeAt(s,s.center) && s.key!==key){
      s.key=key;
      const cards=neighborhood(s);
      const ids=cards.map(p=>p.i).join("/");
      if(ids!==s.graph?.ids){
        s.busy=true;
        const token=s.epoch;
        s.worker.onmessage=({data})=>{
          if(s!==active)return;
          s.busy=false;
          if(token===s.epoch){
            const points=cards.map(({i,parent},j)=>({...data.points[j],i,via:cards[parent].i,links:[]}));
            const byID=new Map(points.map(p=>[p.i,p]));
            const edges=data.edges.map(({a,b,weight})=>{
              const edge={a:points[a],b:points[b],weight};
              edge.a.links.push(edge);edge.b.links.push(edge);
              return edge;
            });
            s.graph={ids,points,byID,edges,shown:new Set(),icons:new Set()};
            if(!byID.has(s.pick))s.pick=s.center;
            s.hover=null;
            el("nodes").replaceChildren();
            el("icons").replaceChildren();
            details(s);summary(s);paint();
          }
          if(s.redraw){s.redraw=false;render(s)}
        };
        s.worker.postMessage({token,cards});
      }
    }
    summary(s);
    for(const item of el("mods").children){
      const m=+item.dataset.key;
      item.lastChild.textContent=number(s.index.lists[m].length-1);
      item.title=guid(s,m)+" · "+item.lastChild.textContent+" 张关联卡片";
    }
  }
  function progress(s){
    const total=s.scope.ids.length;
    const done=total-s.queue.length;
    el("progress").textContent="当前列表 · "+number(done)+" / "+number(total)+(s.skipped?" · 跳过 "+s.skipped:"");
    el("meter").style.width=(100*done/total)+"%";
    el("scan").hidden=!s.queue.length || s.noMods;
    el("scan").disabled=s.pausing;
    el("scan").textContent=s.pausing?"正在暂停…":s.running?"暂停":s.error?"重试":"扫描剩余";
  }
  async function scan(s,budget){
    if(s.running)return;
    s.running=true;s.error="";
    el("more").hidden=true;
    render(s);
    progress(s);
    let paint=0;
    try{
      while(active===s && s.queue.length && budget>0 && !s.pausing){
        const first=!nodeAt(s,s.center);
        const batch=s.queue.slice(-Math.min(first?1:32,budget)).reverse();
        const ids=batch.map(i=>s.scope.ids[i]);
        const rows=await api.CardBrowserNetwork(ids);
        if(active!==s)return;
        if(!rows?.length || rows.length>ids.length || rows.some((row,j)=>row.id!==ids[j]))throw new Error("读取关联卡片失败");
        if(first && !rows[0].mods)throw new Error("卡片已变化，请刷新列表后重试");
        for(const row of rows){
          const i=s.queue.pop();
          indexNode(s,i,row);
        }
        budget-=rows.length;
        if(first){
          rebuild(s);
          if(!nodeAt(s,s.center).mods.length){s.noMods=true;break}
        }else if(performance.now()>=paint){
          render(s);progress(s);
          paint=performance.now()+1200;
        }
        await new Promise(resolve=>setTimeout(resolve,12));
      }
    }catch(e){s.error=e?.message||String(e)}
    finally{
      if(active===s){
        s.running=false;s.pausing=false;
        render(s);
        progress(s);
      }
    }
  }
  function open(card){
    const scope=networkScope(), origin=scope.ids.indexOf(card.id);
    if(origin<0)return;
    if(!cache.has(scope.view))cache.set(scope.view,{keys:new Map(),nodes:new Map(),lists:[],guids:[]});
    const index=cache.get(scope.view), queue=[];
    for(let d=scope.ids.length-1;d>=0;d--){
      if(d && origin+d<scope.ids.length && !index.nodes.has(origin+d))queue.push(origin+d);
      if(origin>=d && !index.nodes.has(origin-d))queue.push(origin-d);
    }
    const s=active={scope,origin,index,queue,worker:new Worker("card-network-layout.js"),limit:768,epoch:0,packs:previewMods,center:origin,filter:null,skipped:0};
    s.worker.onerror=()=>{
      if(active!==s)return;
      s.busy=false;
      s.error="网络布局失败，请重新进入";
      summary(s);
    };
    dialog.showModal();
    reset();
    rebuild(s);
    s.noMods=nodeAt(s,origin)?.mods.length===0;
    progress(s);
    if((!s.noMods && index.nodes.size<768) || !nodeAt(s,origin))void scan(s,Math.max(1,768-index.nodes.size));
  }
  function close(){
    if(!active)return;
    clearTimeout(active.tipTimer);
    cancelAnimationFrame(frame);frame=0;
    spin(false);
    active.worker.terminate();
    active=null;drag=null;
    ctx.clearRect(0,0,canvas.width,canvas.height);
    el("tip").hidden=true;
    if(dialog.open)dialog.close();
    for(const id of ["icons","nodes","mods","route"])el(id).replaceChildren();
    el("art").removeAttribute("src");
  }
  dialog.oncancel=e=>{e.preventDefault();close()};
  dialog.onkeydown=e=>e.stopPropagation();
  el("back").onclick=close;
  el("scan").onclick=()=>{
    if(active.running){active.pausing=true;progress(active)}
    else void scan(active,Infinity);
  };
  el("origin").onclick=()=>center(active,active.origin);
  el("more").onclick=()=>{
    const s=active;
    s.limit=Math.min(3072,s.limit*2);
    s.epoch++;
    render(s);
  };
  el("center").onclick=()=>center(active,active.pick);
  el("filter").onclick=()=>{active.filter=null;rebuild(active)};
  el("preview").onclick=async()=>{
    const s=active;
    if(s.pick===s.origin){close();return}
    const i=s.pick;
    let card=s.scope.card(i);
    try{
      if(card.kind==="pending"){
        const [resolved]=await api.ResolveBrowserCards(s.scope.view.revision,[card.id])||[];
        if(s!==active || i!==s.pick)return;
        if(!resolved || resolved.kind==="pending")throw new Error("卡片仍在扫描，请稍后刷新列表");
        card={...resolved,tags:card.tags,rating:card.rating};
        s.scope.view.positions.set(card,i);
      }
      s.scope.preview(card,i);
    }catch(e){if(active===s)el("message").textContent=e?.message||String(e)}
  };
  const canvas=el("links"), ctx=canvas.getContext("2d");
  // Resolve once per theme, never during the animation loop.
  const graphTokens=["--accent","--accent-dark","--accent-hover","--scroll-thumb","--muted","--control-line"];
  function graphColors(){
    const style=getComputedStyle(document.documentElement);
    return graphTokens.map(key=>style.getPropertyValue(key).trim());
  }
  let colors=graphColors();
  let yaw=0,pitch=0,spinFrame=0;
  function project(s,w,h){
    const cy=Math.cos(yaw),sy=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch);
    const rx=Math.min(w*.46,h*.83),ry=Math.min(h*.445,w*.52);
    for(const p of s.graph.points){
      const u=p.x*cy-p.z*sy,v=p.z*cy+p.x*sy;
      const y=p.y*cp+v*sp;
      p.depth=v*cp-p.y*sp;
      const k=2.4/(2.4-p.depth);
      p.left=w/2+dx+u*k*rx*zoom;
      p.top=h/2+dy+y*k*ry*zoom;
      p.size=Math.max(1.55,Math.min(9,(2+Math.sqrt(p.links.length)*.75)*k*Math.sqrt(zoom)*Math.min(1,w/640)));
      p.visible=p.left>=0 && p.top>=0 && p.left<=w && p.top<=h;
      p.colorIndex=Math.abs(Math.floor((p.x+1)*4+p.z*2))%colors.length;
    }
  }
  function makeCard(s,p){
    const b=document.createElement("button"), img=new Image(), label=document.createElement("span");
    b.className="cn-node";
    b.dataset.index=p.i;
    img.src=media("tile",s.scope.card(p.i));img.alt="";
    label.textContent=title(s,p.i);label.dataset.onionLiteral="";
    b.title=label.textContent+" · "+p.links.length+" 条连线";
    b.setAttribute("aria-label",b.title);
    b.onclick=()=>{
      if(s.lastDot?.i===p.i && performance.now()-s.lastDot.time<400){
        s.lastDot=null;center(s,p.i);
      }else select(s,p.i);
    };
    b.ondblclick=()=>center(s,p.i);
    b.append(img,label);
    return b;
  }
  function makeIcon(s,e){
    const icon=document.createElement("button");
    const mods=common(s,e.a.i,e.b.i);
    const best=mods.reduce((a,b)=>{
      if(a===s.filter||b===s.filter)return s.filter;
      const art=m=>!!s.packs.get(guid(s,m))?.thumbnail;
      if(art(a)!==art(b))return art(a)?a:b;
      return s.index.lists[a].length<s.index.lists[b].length?a:b;
    });
    const key=guid(s,best),thumb=s.packs.get(key)?.thumbnail;
    icon.className="cn-icon";
    icon.dataset.guid=key;
    icon.title=modName(s,key)+" · "+title(s,e.a.i)+" ↔ "+title(s,e.b.i)+" · 点击筛选";
    icon.setAttribute("aria-label",icon.title);
    icon.setAttribute("aria-pressed",String(best===s.filter));
    if(thumb){
      const img=new Image();
      img.alt="";img.onerror=()=>img.remove();
      img.src="/mods/thumb/"+encodeURIComponent(thumb);
      icon.append(img);
    }
    icon.onclick=()=>filterBy(s,best,e.a.i);
    return icon;
  }
  // Keep every vertex inspectable. Only promote well-spaced vertices to
  // images and only label edges with room for a readable icon.
  function overlays(s,w,h,focus){
    const {points}=s.graph, occupied=[],shown=new Set(),icons=new Set();
    const small=w<530||h<380;
    const budget=Math.min(45,Math.max(5,Math.floor(w*h/36000)));
    const unit=Math.min(1.2,w/870,h/580);
    const near=points.filter(p=>p.visible).sort((a,b)=>b.size-a.size);
    const room=(x,y,bw,bh)=>x>=bw && x<=w-bw && y>=bh && y<=h-bh &&
      occupied.every(r=>Math.abs(x-r.x)>bw+r.bw || Math.abs(y-r.y)>bh+r.bh);
    const place=(b,x,y)=>{
      b.style.transform="translate3d("+x+"px,"+y+"px,0) translate(-50%,-50%)";
    };
    const main=focus;
    const root=points[0];
    const route=[];
    for(let p=main;p!==root;){
      const next=s.graph.byID.get(p.via);
      if(!p.pathEdge)p.pathEdge={a:next,b:p};
      route.push(p.pathEdge);
      p=next;
    }
    const order=[main,root,...route.map(e=>e.a),...near];
    for(const p of order){
      if(!p?.visible || shown.has(p))continue;
      const key=p===main||p===root;
      const base=points.length<=11?54:34;
      const size=key?Math.max(41,Math.round((p===main?83:64)*unit)):Math.round(Math.min(67,Math.max(23,(base+9*p.depth)*unit*Math.pow(zoom,.42))));
      const label=key || (zoom>1.65 && !small) || shown.size<Math.min(5,budget/2);
      const bw=label?Math.max(52,size*.72):size*.65, bh=size*.7+(label?15:5);
      const y=p.top+(label?10:0);
      if(!room(p.left,y,bw,bh) && !(p===main && p.visible))continue;
      occupied.push({x:p.left,y,bw:bw+6,bh:bh+5});
      shown.add(p);
      if(!p.button){p.button=makeCard(s,p);el("nodes").append(p.button)}
      const b=p.button;
      b.style.setProperty("--w",size+"px");
      b.classList.toggle("cn-root",p===root);
      b.setAttribute("aria-pressed",String(p===main));
      b.lastChild.hidden=!label;
      place(b,p.left,p.top);
      if(shown.size>=budget)break;
    }
    for(const p of s.graph.shown)if(!shown.has(p)){p.button.remove();p.button=null}
    s.graph.shown=shown;
    const edges=[...route,...focus.links,...(focus===root?[]:root.links)];
    for(const p of shown)edges.push(...p.links);
    for(const e of edges){
      if(icons.has(e) || (!e.a.visible && !e.b.visible))continue;
      const {a,b}=e;
      const r=small?12:15;
      for(const t of [.5,.36,.64,.24,.76]){
        const x=a.left+(b.left-a.left)*t,y=a.top+(b.top-a.top)*t;
        if(!room(x,y,r+4,r+4))continue;
        if(!e.icon){e.icon=makeIcon(s,e);el("icons").append(e.icon)}
        place(e.icon,x,y);
        occupied.push({x,y,bw:r+8,bh:r+8});
        icons.add(e);
        break;
      }
      if(icons.size>=(small?3:9))break;
    }
    for(const e of s.graph.icons)if(!icons.has(e)){e.icon.remove();e.icon=null}
    s.graph.icons=icons;
  }
  function paint(){
    const s=active;
    if(!s?.graph)return;
    const w=stage.clientWidth,h=stage.clientHeight,dpr=Math.min(2,devicePixelRatio);
    if(!w||!h)return;
    if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){
      canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);
    }
    ctx.setTransform(dpr,0,0,dpr,0,0);
    ctx.clearRect(0,0,w,h);
    project(s,w,h);
    const {points,edges,byID}=s.graph,focus=byID.get(s.hover) || byID.get(s.pick);
    const hot=s.hover!=null||s.pick!==s.center?new Set([focus]):null;
    const line=(e,color,width,alpha)=>{
      ctx.strokeStyle=color;ctx.lineWidth=width;ctx.globalAlpha=alpha;
      ctx.beginPath();ctx.moveTo(e.a.left,e.a.top);ctx.lineTo(e.b.left,e.b.top);ctx.stroke();
    };
    for(const e of edges){
      if((e.a.left<0 && e.b.left<0)||(e.a.left>w && e.b.left>w)||(e.a.top<0 && e.b.top<0)||(e.a.top>h && e.b.top>h))continue;
      const depth=(e.a.depth+e.b.depth)/2;
      line(e,colors[e.a.colorIndex],.55+e.weight*.64,hot ? .075:Math.max(.1,.25+depth*.18));
    }
    for(const e of focus.links){
      if(hot){hot.add(e.a);hot.add(e.b)}
      line(e,colors[0],1.65,.88);
    }
    for(let p=byID.get(s.pick);p!==points[0];){
      const next=byID.get(p.via);
      line({a:p,b:next},colors[2],2.4,.96);
      hot?.add(p);hot?.add(next);
      p=next;
    }
    for(const p of points){
      if(!p.visible)continue;
      ctx.globalAlpha=hot&&!hot.has(p) ? .32:Math.min(1,.81+p.depth*.36);
      ctx.fillStyle=colors[p.colorIndex];
      ctx.beginPath();ctx.arc(p.left,p.top,p.size,0,Math.PI*2);ctx.fill();
      ctx.strokeStyle="#ffffffcc";ctx.lineWidth=.9;ctx.stroke();
    }
    ctx.globalAlpha=1;
    overlays(s,w,h,byID.get(s.pick));
    const tip=el("tip");
    tip.hidden=s.hover==null || !!focus.button;
    if(s.tipID!==s.hover){
      s.tipID=s.hover;
      clearTimeout(s.tipTimer);
      tip.textContent=title(s,focus.i)+" · "+focus.links.length+" 条连线";
      if(!tip.hidden)s.tipTimer=setTimeout(()=>{
        if(active!==s || focus.i!==s.hover)return;
        const img=new Image();
        img.alt="";
        img.src=media("tile",s.scope.card(focus.i));
        tip.prepend(img);
      },150);
    }
    if(!tip.hidden){
      tip.style.left=Math.max(85,Math.min(w-85,focus.left))+"px";
      tip.style.top=(focus.top>129?focus.top-123:focus.top+14)+"px";
    }
  }
  window.addEventListener("onion:theme",()=>{colors=graphColors();schedule()});
  function schedule(){
    if(!frame)frame=requestAnimationFrame(()=>{frame=0;paint()});
  }
  function spin(on){
    cancelAnimationFrame(spinFrame);
    el("spin").setAttribute("aria-pressed",String(on));
    el("spin").textContent=on?"停止旋转":"自动旋转";
    spinFrame=0;
    if(!on)return;
    active.hover=null;
    let last=performance.now();
    function turn(t){
      yaw+=Math.min(50,t-last)*.00018;
      last=t;paint();
      spinFrame=requestAnimationFrame(turn);
    }
    spinFrame=requestAnimationFrame(turn);
  }
  el("spin").onclick=()=>spin(!spinFrame);
  function transform(){
    el("reset").textContent=Math.round(zoom*100)+"%";
    if(active)active.hover=null;
    schedule();
  }
  function reset(){
    spin(false);
    zoom=1;dx=dy=yaw=pitch=0;
    transform();
  }
  function scale(factor,x=0,y=0){
    const next=Math.max(.38,Math.min(14,zoom*factor));
    dx=x-(x-dx)*next/zoom;dy=y-(y-dy)*next/zoom;zoom=next;
    transform();
  }
  el("reset").onclick=reset;
  el("plus").onclick=()=>scale(1.2);
  el("minus").onclick=()=>scale(1/1.2);
  stage.onwheel=e=>{
    e.preventDefault();
    const rect=stage.getBoundingClientRect();
    scale(Math.exp(-e.deltaY*.0015),e.clientX-rect.x-rect.width/2,e.clientY-rect.y-rect.height/2);
  };
  function hit(e){
    if(!active?.graph)return null;
    const rect=stage.getBoundingClientRect();
    const x=e.clientX-rect.left,y=e.clientY-rect.top;
    let dist=11,id=null;
    for(const p of active.graph.points){
      if(!p.visible)continue;
      const d=Math.hypot(p.left-x,p.top-y);
      if(d<dist){dist=d;id=p.i}
    }
    return id;
  }
  stage.oncontextmenu=e=>e.preventDefault();
  stage.onpointerdown=e=>{
    if(!e.isPrimary || (e.button!==0 && e.button!==2))return;
    if(spinFrame)spin(false);
    if(e.button===0 && e.target.closest("button"))return;
    stage.setPointerCapture(e.pointerId);
    drag={x:e.clientX,y:e.clientY,dx,dy,yaw,pitch,pan:e.button===2||e.shiftKey,id:e.pointerId};
  };
  stage.onpointermove=e=>{
    if(!active)return;
    if(drag && drag.id===e.pointerId){
      const x=e.clientX-drag.x,y=e.clientY-drag.y;
      if(Math.hypot(x,y)<4 && !drag.moved)return;
      drag.moved=true;
      if(drag.pan){dx=drag.dx+x;dy=drag.dy+y}
      else{yaw=drag.yaw-x*.008;pitch=Math.max(-1.56,Math.min(1.56,drag.pitch+y*.007))}
      transform();
    }else if(!spinFrame){
      const id=e.target.closest(".cn-node")?.dataset.index;
      const hover=id!=null?Number(id):e.target.closest("button")?null:hit(e);
      if(hover!==active.hover){active.hover=hover;schedule()}
    }
  };
  stage.onpointerup=e=>{
    if(drag && !drag.pan && !drag.moved){
      const i=hit(e);
      if(i!=null){
        select(active,i);
        active.lastDot={i,time:performance.now()};
      }
    }
    drag=null;
  };
  stage.onlostpointercapture=()=>{drag=null};
  stage.onpointerleave=()=>{if(active){active.hover=null;schedule()}};
  new ResizeObserver(schedule).observe(stage);
  return {open,close,describe};
};
