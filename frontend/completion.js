(() => {
  const get=id=>document.getElementById(id);
  const page=get("completion-page");
  const queue=get("completion-queue");
  const list=get("completion-queue-items");
  const feedback=get("completion-queue-feedback");
  const files=get("completion-files");
  const folder=get("completion-folder");
  const api=window.onionDesktopApp;
  const native=Boolean(api?.CompletionCheck);
  const pending=new Map();
  const number=new Intl.NumberFormat("zh-CN");
  const kinds={character:"角色卡",coordinate:"服装卡",scene:"场景卡"};
  const queueDialog=get("completion-queue-dialog");
  const dialogList=get("completion-queue-dialog-list");
  const dialogRows=get("completion-queue-dialog-rows");
  const thumbnailCards=new WeakMap();
  let thumbnailWork=Promise.resolve();
  const thumbnails=new IntersectionObserver(entries=>{
    for (const {target,isIntersecting} of entries) {
      if (!isIntersecting) continue;
      thumbnails.unobserve(target);
      thumbnailWork=thumbnailWork.then(()=>showThumbnail(target,thumbnailCards.get(target))).catch(()=>{});
    }
  },{root:dialogList});
  const quickLimit=12;
  const pageSize=25;
  const pathKey=path=>path.replaceAll("/","\\").toLowerCase();
  let revision=0;
  let queuePage=0;
  let cardFilter="";
  let missingByCard;
  let busy=false;

  function announce(text) {
    feedback.hidden=!text;
    feedback.textContent=text;
  }
  function queueChanged() {
    missingByCard=undefined;
    render();
    page.dispatchEvent(new Event("onion:completion-queuechange"));
  }
  function selectCard(key) {
    cardFilter=key;
    render();
    page.dispatchEvent(new Event("onion:completion-cardfilter"));
  }
  function removeCard(key) {
    if (busy) return;
    const card=pending.get(key);
    if (!card) return;
    pending.delete(key);
    if (cardFilter===key) cardFilter="";
    queueChanged();
    announce("已移除 "+card.name+"。");
    (queueDialog.open ? get("completion-queue-search") : pending.size>quickLimit ? get("completion-manage") : get("completion-add-files")).focus();
  }
  function button(text,className,callback) {
    const element=document.createElement("button");
    element.type="button";
    element.className=className;
    element.textContent=text;
    element.addEventListener("click",callback);
    return element;
  }
  function removeButton(key,name) {
    const element=button("×","completion-button completion-quiet completion-remove",()=>removeCard(key));
    element.setAttribute("aria-label","移除 "+name);
    element.disabled=busy;
    return element;
  }
  function quickCard([key,card]) {
    const item=document.createElement("li");
    item.className="completion-item";
    const select=button("","completion-card-filter",()=>{
      selectCard(key);
      list.querySelector('[aria-pressed="true"]')?.focus();
    });
    select.setAttribute("aria-pressed",String(cardFilter===key));
    select.title=card.path || card.name;
    const name=document.createElement("span");
    name.textContent=card.name;
    const meta=document.createElement("span");
    const missing=missingByCard?.get(key);
    meta.textContent=[card.game?.toUpperCase(),kinds[card.kind],missing===undefined?"":missing+" 项缺失"].filter(Boolean).join(" · ");
    select.append(name,meta);
    item.append(select,removeButton(key,card.name));
    return item;
  }
  function render() {
    const count=pending.size;
    const large=count>quickLimit;
    get("completion-count").textContent=number.format(count);
    get("completion-clear").disabled=busy || !count;
    get("completion-manage").hidden=!large;
    get("completion-queue-list").hidden=large;
    get("completion-queue-overview").hidden=!large;
    get("completion-empty-queue").hidden=Boolean(count);
    get("completion-all-cards").hidden=!count;
    get("completion-all-cards").setAttribute("aria-pressed",String(!cardFilter));
    list.hidden=large || !count;
    list.replaceChildren(...(large?[]:Array.from(pending,quickCard)));
    if (large) {
      const totals=new Map();
      for (const card of pending.values()) totals.set(card.kind,(totals.get(card.kind)||0)+1);
      get("completion-queue-breakdown").textContent=[...totals].map(([kind,size])=>(kinds[kind] || "PNG")+" "+number.format(size)).join(" · ");
      const name=pending.get(cardFilter)?.name;
      get("completion-queue-view").textContent=name?"正在查看 "+name:"当前查看全部卡片";
      get("completion-clear-card-filter").hidden=!name;
    }
    if (!native) get("completion-queue-status").textContent=count?number.format(count)+" 张 PNG 卡片已加入":"添加 PNG 卡片或包含卡片的文件夹。";
    if (queueDialog.open) renderQueuePage();
  }
  async function showThumbnail(thumb,card) {
    if (!thumb.isConnected || !queueDialog.open) return;
    let image=card.file;
    if (card.path) {
      const encoded=await api?.ShareCardThumbnail?.(card.path);
      if (!encoded || !thumb.isConnected || !queueDialog.open) return;
      const bytes=Uint8Array.from(atob(encoded),char=>char.charCodeAt(0));
      image=new Blob([bytes],{type:"image/png"});
    }
    if (!image) return;
    const url=URL.createObjectURL(image);
    const img=new Image();
    img.alt="";
    img.decoding="async";
    img.addEventListener("load",()=>{
      URL.revokeObjectURL(url);
      if (thumb.isConnected && queueDialog.open) thumb.replaceChildren(img);
    },{once:true});
    img.addEventListener("error",()=>URL.revokeObjectURL(url),{once:true});
    img.src=url;
  }
  function renderQueuePage() {
    const query=get("completion-queue-search").value.trim().toLowerCase();
    const game=get("completion-queue-game").value;
    const kind=get("completion-queue-kind").value;
    const missingOnly=Boolean(missingByCard && get("completion-queue-missing").checked);
    const matches=[...pending].filter(([key,card])=>(!game || card.game===game) && (!kind || card.kind===kind)
      && (!missingOnly || missingByCard.get(key)>0) && (!query || (card.name+" "+(card.path || "")).toLowerCase().includes(query)));
    const pages=Math.max(1,Math.ceil(matches.length/pageSize));
    queuePage=Math.min(queuePage,pages-1);
    const fragment=document.createDocumentFragment();
    thumbnails.disconnect();
    for (const [key,card] of matches.slice(queuePage*pageSize,(queuePage+1)*pageSize)) {
      const row=document.createElement("tr");
      const thumb=document.createElement("span");
      thumb.className="completion-queue-thumbnail";
      thumb.setAttribute("aria-hidden","true");
      thumb.textContent="—";
      row.insertCell().append(thumb);
      thumbnailCards.set(thumb,card);
      thumbnails.observe(thumb);
      const select=button(card.name,"completion-name",()=>{
        queueDialog.close();
        selectCard(key);
        (pending.size>quickLimit ? get("completion-manage") : get("completion-all-cards")).focus();
      });
      select.title=card.path || card.name;
      row.insertCell().append(select);
      row.insertCell().textContent=[card.game?.toUpperCase(),kinds[card.kind]].filter(Boolean).join(" · ") || "—";
      const missing=missingByCard?.get(key);
      row.insertCell().textContent=missing===undefined?(missingByCard?"无依赖记录":"待检查"):missing?missing+" 项缺失":"无缺失";
      row.insertCell().append(removeButton(key,card.name));
      fragment.append(row);
    }
    dialogRows.replaceChildren(fragment);
    get("completion-queue-missing-option").hidden=!missingByCard;
    get("completion-queue-no-matches").hidden=Boolean(matches.length);
    get("completion-queue-page-count").textContent="找到 "+number.format(matches.length)+" / "+number.format(pending.size)+" 张";
    get("completion-queue-page").textContent=(queuePage+1)+" / "+pages;
    get("completion-queue-prev").disabled=queuePage===0;
    get("completion-queue-next").disabled=queuePage+1===pages;
  }
  function openQueue() {
    queuePage=0;
    for (const id of ["completion-queue-search","completion-queue-game","completion-queue-kind"]) get(id).value="";
    get("completion-queue-missing").checked=false;
    renderQueuePage();
    queueDialog.showModal();
  }
  get("completion-manage").addEventListener("click",openQueue);
  for (const id of ["completion-queue-search","completion-queue-game","completion-queue-kind","completion-queue-missing"]) {
    get(id).addEventListener(id==="completion-queue-search"?"input":"change",()=>{
      queuePage=0;
      renderQueuePage();
    });
  }
  for (const [id,delta] of [["completion-queue-prev",-1],["completion-queue-next",1]]) {
    get(id).addEventListener("click",()=>{
      queuePage+=delta;
      dialogList.scrollTop=0;
      renderQueuePage();
    });
  }
  get("completion-all-cards").addEventListener("click",()=>selectCard(""));
  get("completion-clear-card-filter").addEventListener("click",()=>{
    selectCard("");
    get("completion-manage").focus();
  });
  const toggle=get("completion-toggle-queue");
  toggle.addEventListener("click",()=>{
    queue.hidden=!queue.hidden;
    toggle.setAttribute("aria-expanded",String(!queue.hidden));
    toggle.setAttribute("aria-label",queue.hidden?"展开卡片队列":"收起卡片队列");
  });

  function addNativeCards(result) {
    let count=0;
    for (const card of result.cards || []) {
      const key=pathKey(card.path);
      if (pending.has(key)) continue;
      pending.set(key,card);
      count++;
    }
    if (count) queueChanged();
    announce([count?"已加入 "+number.format(count)+" 张卡片。":"没有新的可识别卡片。",...(result.warnings || []).slice(0,3)].join("\n"));
  }
  function add(candidates) {
    let count=0;
    let ignored=0;
    for (const {file,path} of candidates) {
      if (!file || !/\.png$/i.test(file.name)) {ignored++;continue;}
      const name=(path || file.webkitRelativePath || file.name).replace(/^\/+/,"");
      const key=[name.toLowerCase(),file.size,file.lastModified].join("\u0000");
      if (pending.has(key)) continue;
      pending.set(key,{name,file});
      count++;
    }
    if (count) {
      queueChanged();
      announce("已加入 "+number.format(count)+" 张 PNG。");
    } else announce(ignored===candidates.length ? "没有找到 PNG 文件。" : "这些 PNG 已在队列中。");
  }
  function pick(directory) {
    if (busy) return;
    if (native) void window.onionCompletionNative.choose(directory);
    else (directory?folder:files).click();
  }
  for (const [id,directory] of [["completion-add-files",false],["completion-pick-files",false],["completion-add-folder",true]]) {
    get(id).addEventListener("click",()=>pick(directory));
  }
  for (const input of [files,folder]) input.addEventListener("change",()=>{
    const candidates=Array.from(input.files,file=>({file}));
    if (candidates.length) add(candidates);
    input.value="";
  });
  get("completion-clear").addEventListener("click",()=>{
    const confirmation=get("completion-clear-dialog");
    get("completion-clear-message").textContent="将从队列移除 "+number.format(pending.size)+" 张卡片，并清除当前检查结果。";
    confirmation.returnValue="cancel";
    confirmation.showModal();
  });
  get("completion-clear-dialog").addEventListener("close",event=>{
    if (event.target.returnValue!=="clear") return;
    revision++;
    pending.clear();
    cardFilter="";
    queueChanged();
    announce("队列已清空。");
    get("completion-add-files").focus();
  });

  function hasFileDrop(event) {
    return Array.from(event.dataTransfer?.types || []).includes("Files");
  }
  page.addEventListener("dragover",event=>{
    if (!hasFileDrop(event)) return;
    event.preventDefault();
    if (!native) event.stopPropagation();
    event.dataTransfer.dropEffect=busy?"none":"copy";
    queue.classList.toggle("is-drop-target",!busy);
  });
  page.addEventListener("dragleave",event=>{
    if (!page.contains(event.relatedTarget)) queue.classList.remove("is-drop-target");
  });
  async function collect(entry,output,stamp) {
    if (stamp!==revision) return;
    if (entry.isFile) {
      const file=await new Promise((accept,reject)=>entry.file(accept,reject));
      output.push({file,path:entry.fullPath});
      return;
    }
    if (!entry.isDirectory) return;
    const reader=entry.createReader();
    while (stamp===revision) {
      const group=await new Promise((accept,reject)=>reader.readEntries(accept,reject));
      if (!group.length) break;
      for (const item of group) await collect(item,output,stamp);
    }
  }
  page.addEventListener("drop",event=>{
    if (!hasFileDrop(event)) return;
    event.preventDefault();
    queue.classList.remove("is-drop-target");
    if (native || busy) return;
    event.stopPropagation();
    const transfer=event.dataTransfer;
    const dropped=Array.from(transfer.files,file=>({file}));
    const entries=Array.from(transfer.items || []).filter(item=>item.kind==="file").map(item=>item.webkitGetAsEntry?.()).filter(Boolean);
    if (!entries.some(item=>item.isDirectory)) {
      if (dropped.length) add(dropped);
      return;
    }
    const stamp=revision;
    announce("正在收集所选文件夹中的 PNG…");
    void (async()=>{
      const output=[];
      let failed=false;
      for (const entry of entries) {
        try {await collect(entry,output,stamp);}
        catch {failed=true;}
      }
      if (stamp!==revision) return;
      add(output);
      if (failed) announce(feedback.textContent+" 部分目录无法读取。");
    })();
  });

  get("completion-settings").addEventListener("click",()=>document.querySelector('[data-module="settings"]').click());
  const help=get("completion-help");
  get("completion-show-help").addEventListener("click",()=>help.showModal());
  get("completion-close-help").addEventListener("click",()=>help.close());

  for (const trigger of page.querySelectorAll("[popovertarget]")) {
    const menu=get(trigger.getAttribute("popovertarget"));
    function place() {
      const bounds=trigger.getBoundingClientRect();
      menu.style.left=Math.max(4,Math.min(bounds.left,innerWidth-menu.offsetWidth-4))+"px";
      const below=bounds.bottom+4;
      menu.style.top=Math.max(4,below+menu.offsetHeight<=innerHeight?below:bounds.top-menu.offsetHeight-4)+"px";
    }
    const options=()=>Array.from(menu.querySelectorAll("button:not([hidden]):not(:disabled)"));
    menu.addEventListener("toggle",()=>{
      const open=menu.matches(":popover-open");
      trigger.setAttribute("aria-expanded",String(open));
      if (open) {place();options()[0]?.focus();}
    });
    window.addEventListener("resize",()=>{if (menu.matches(":popover-open")) place();});
    menu.addEventListener("keydown",event=>{
      const choices=options();
      if (!choices.length) return;
      const index=choices.indexOf(event.target);
      const next={ArrowDown:(index+1)%choices.length,ArrowUp:(index+choices.length-1)%choices.length,Home:0,End:choices.length-1}[event.key];
      if (next===undefined) return;
      event.preventDefault();
      choices[next].focus();
    });
  }
  for (const option of get("completion-source-menu").querySelectorAll('[role="menuitem"]')) option.addEventListener("click",()=>{
    get("completion-source-menu").hidePopover();
    if (native) void window.onionCompletionNative.addConfigured(option.dataset.game,option.dataset.kind);
    else announce("桌面版会从软件设置读取 "+option.textContent+"目录。");
  });

  const table=get("completion-table");
  const headings=Array.from(table.tHead.rows[0].cells);
  const columns=Array.from(table.querySelectorAll("col"));
  for (const [index,heading] of headings.entries()) {
    const sorter=heading.querySelector("[data-sort]");
    if (!sorter) continue;
    sorter.addEventListener("click",()=>{
      const direction=heading.getAttribute("aria-sort")==="ascending"?"descending":"ascending";
      page.dispatchEvent(new CustomEvent("onion:completion-sort",{detail:{key:sorter.dataset.sort,direction}}));
    });
    const grip=heading.querySelector(".completion-column-grip");
    if (!grip) continue;
    grip.addEventListener("pointerdown",event=>{
      if (event.button!==0) return;
      event.preventDefault();
      const start=event.clientX;
      const widths=headings.map(item=>item.getBoundingClientRect().width);
      const total=widths.reduce((sum,width)=>sum+width,0);
      columns.forEach((col,i)=>{if (widths[i]) col.style.width=widths[i]+"px";});
      grip.setPointerCapture(event.pointerId);
      grip.onpointermove=move=>{
        const width=Math.max(70,widths[index]+move.clientX-start);
        columns[index].style.width=width+"px";
        table.style.width=total-widths[index]+width+"px";
      };
    });
    grip.addEventListener("lostpointercapture",()=>{grip.onpointermove=null;});
  }
  window.onionCompletionUI={
    get,page,addNativeCards,pathKey,cardFilter:()=>cardFilter,
    cards:()=>Array.from(pending.values()).filter(card=>card.path),
    setQueueStatus(checked,missing) {
      missingByCard=checked?missing:undefined;
      render();
    },
    setQueueBusy(value) {
      if (busy===value) return;
      busy=value;
      render();
    }
  };
  render();
})();
