(() => {
  const get=(id)=>document.getElementById(id);
  const page=get("completion-page");
  const queue=get("completion-queue");
  const rows=get("completion-queue-items");
  const feedback=get("completion-queue-feedback");
  const files=get("completion-files");
  const folder=get("completion-folder");
  const native=Boolean(window.onionDesktopApp?.CompletionCheck);
  const pending=new Map();
  const format=new Intl.NumberFormat("zh-CN");
  let revision=0;

  function render() {
    const fragment=document.createDocumentFragment();
    for (const [key,card] of pending) {
      const {name}=card;
      const item=document.createElement("li");
      item.className="completion-item";
      const label=document.createElement("span");
      label.textContent=card.game ? name+"  ·  "+card.game.toUpperCase()+"  "+({character:"角色卡",coordinate:"服装卡",scene:"场景卡"}[card.kind] || "") : name;
      label.title=card.path || name;
      const remove=document.createElement("button");
      remove.type="button";
      remove.className="completion-button completion-remove";
      remove.textContent="×";
      remove.setAttribute("aria-label","移除 "+name);
      remove.addEventListener("click",()=>{
        pending.delete(key);
        render();
        queueChanged();
        (rows.querySelector("button") || get("completion-add-files")).focus();
      });
      item.append(label,remove);
      fragment.append(item);
    }
    rows.replaceChildren(fragment);
    rows.hidden=!pending.size;
    get("completion-empty-queue").hidden=Boolean(pending.size);
    get("completion-count").textContent="队列："+format.format(pending.size)+" 张卡片";
    get("completion-clear").disabled=!pending.size;
  }
  function queueChanged(){page.dispatchEvent(new Event("onion:completion-queuechange"));}

  function addNativeCards(result) {
    let count=0;
    for (const card of result.cards) {
      const key=card.path.toLowerCase();
      if (pending.has(key)) continue;
      pending.set(key,card);
      count++;
    }
    render();
    if (count) queueChanged();
    feedback.textContent=[
      count ? "已加入 "+format.format(count)+" 张卡片。" : "没有新的可识别卡片。",
      ...(result.warnings || []).slice(0,3)
    ].join("\n");
  }

  function add(candidates) {
    let count=0;
    let ignored=0;
    for (const {file,path} of candidates) {
      if (!file || !/\.png$/i.test(file.name)) {ignored++;continue;}
      const name=(path || file.webkitRelativePath || file.name).replace(/^\/+/,"");
      const key=[name.toLowerCase(),file.size,file.lastModified].join("\u0000");
      if (pending.has(key)) continue;
      pending.set(key,{name});
      count++;
    }
    render();
    if (count) feedback.textContent="已加入 "+format.format(count)+" 张 PNG。";
    else feedback.textContent=ignored===candidates.length ? "没有找到 PNG 文件。" : "这些 PNG 已在队列中。";
  }

  for (const [button,input] of [["completion-add-files",files],["completion-add-folder",folder]]) {
    get(button).addEventListener("click",()=>{
      if (native) void window.onionCompletionNative.choose(input===folder);
      else input.click();
    });
    input.addEventListener("change",()=>{
      const candidates=Array.from(input.files,(file)=>({file}));
      if (candidates.length) add(candidates);
      input.value="";
    });
  }
  get("completion-clear").addEventListener("click",()=>{
    revision++;
    pending.clear();
    render();
    queueChanged();
    feedback.textContent="队列已清空。";
  });

  function hasFileDrop(event) {
    return Array.from(event.dataTransfer?.types || []).includes("Files");
  }
  page.addEventListener("dragover",(event)=>{
    if (!hasFileDrop(event)) return;
    event.preventDefault();
    if (!native) event.stopPropagation();
    event.dataTransfer.dropEffect="copy";
    queue.classList.add("is-drop-target");
  });
  page.addEventListener("dragleave",(event)=>{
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

  page.addEventListener("drop",(event)=>{
    if (!hasFileDrop(event)) return;
    event.preventDefault();
    queue.classList.remove("is-drop-target");
    if (native) return;
    event.stopPropagation();
    const transfer=event.dataTransfer;
    const droppedFiles=Array.from(transfer.files,(file)=>({file}));
    const entries=Array.from(transfer.items || [])
      .filter((item)=>item.kind==="file")
      .map((item)=>item.webkitGetAsEntry?.())
      .filter(Boolean);
    if (!entries.some((item)=>item.isDirectory)) {
      if (droppedFiles.length) add(droppedFiles);
      return;
    }
    const stamp=revision;
    feedback.textContent="正在收集所选文件夹中的 PNG…";
    get("completion-clear").disabled=false;
    void (async()=>{
      const output=[];
      let failed=false;
      for (const entry of entries) {
        try {await collect(entry,output,stamp);}
        catch {failed=true;}
      }
      if (stamp!==revision) return;
      add(output);
      if (failed) feedback.textContent+=" 部分目录无法读取。";
    })();
  });

  get("completion-settings").addEventListener("click",()=>document.querySelector('[data-module="settings"]').click());
  const help=get("completion-help");
  get("completion-show-help").addEventListener("click",()=>help.showModal());
  get("completion-close-help").addEventListener("click",()=>help.close());

  const source=get("completion-game-source");
  const menu=get("completion-source-menu");
  const choices=Array.from(menu.querySelectorAll('[role="menuitem"]'));
  function placeMenu() {
    const bounds=source.getBoundingClientRect();
    menu.style.left=Math.max(4,Math.min(bounds.left,innerWidth-menu.offsetWidth-4))+"px";
    menu.style.top=Math.max(4,Math.min(bounds.bottom+4,innerHeight-menu.offsetHeight-4))+"px";
  }
  menu.addEventListener("toggle",()=>{
    const open=menu.matches(":popover-open");
    source.setAttribute("aria-expanded",String(open));
    if (open) {placeMenu();choices[0].focus();}
  });
  window.addEventListener("resize",()=>{if (menu.matches(":popover-open")) placeMenu();});
  for (const option of choices) option.addEventListener("click",()=>{
    menu.hidePopover();
    source.focus();
    if (native) void window.onionCompletionNative.addConfigured(option.dataset.game,option.dataset.kind);
    else feedback.textContent=option.textContent+"目录将在接入后端后读取软件设置。";
  });
  menu.addEventListener("keydown",(event)=>{
    const index=choices.indexOf(event.target);
    const next={ArrowDown:(index+1)%choices.length,ArrowUp:(index+choices.length-1)%choices.length,
      Home:0,End:choices.length-1}[event.key];
    if (next===undefined) return;
    event.preventDefault();
    choices[next].focus();
  });

  const table=page.querySelector(".completion-table");
  const headings=Array.from(table.tHead.rows[0].cells);
  const columns=Array.from(table.querySelectorAll("col"));
  for (const [index,heading] of headings.entries()) {
    heading.querySelector("button").addEventListener("click",()=>{
      const direction=heading.getAttribute("aria-sort")==="ascending" ? "descending" : "ascending";
      table.querySelector("[aria-sort]")?.removeAttribute("aria-sort");
      heading.setAttribute("aria-sort",direction);
      page.dispatchEvent(new CustomEvent("onion:completion-sort",{detail:{index,direction}}));
    });
    const grip=heading.querySelector(".completion-column-grip");
    grip.addEventListener("pointerdown",(event)=>{
      if (event.button!==0) return;
      event.preventDefault();
      const start=event.clientX;
      const widths=headings.map((item)=>item.getBoundingClientRect().width);
      const total=widths.reduce((sum,width)=>sum+width,0);
      columns.forEach((col,i)=>{col.style.width=widths[i]+"px";});
      grip.setPointerCapture(event.pointerId);
      grip.onpointermove=(move)=>{
        const width=Math.max(70,widths[index]+move.clientX-start);
        columns[index].style.width=width+"px";
        table.style.width=total-widths[index]+width+"px";
      };
    });
    grip.addEventListener("lostpointercapture",()=>{grip.onpointermove=null;});
  }
  window.onionCompletionUI={get,page,feedback,addNativeCards,cards:()=>Array.from(pending.values()).filter(card=>card.path)};
})();

