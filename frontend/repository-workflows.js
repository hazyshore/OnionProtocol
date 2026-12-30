(() => {
  const { el, dom, api, words, button, dialog, closeButton, confirm, run, during, resultNotice, dataTable, paged, browse, actions, workspace, startWorkspace, humanModBytes, factList, thumbnailPreview } = window.modRepositoryUI;
  const stateName = {ok:"正常",warning:"存在兼容性警告",critical:"存在严重问题",unavailable:"不可用"};
  const issueName = {scan_unavailable:"无法判断",suspicious_path:"路径异常",invalid_zipmod:"索引/manifest 异常",game_mismatch:"游戏标记不匹配",mixed_content:"内容类型混合",studio_csv_invalid:"Studio CSV 格式异常",duplicate_guid:"重复 GUID"};
  const itemState = {movable:"可整理",unreferenced:"未发现引用",referenced:"已发现引用",protected:"受保护",unknown:"无法判断",index_error:"文件不可用"};
  const categories = {Characters:"角色",Maps:"地图",Studio:"场景",Animations:"动画 / 姿势",Shaders:"Shader",protected:"受保护",mixed:"混合资源",unknown:"未知"};
  const archiveState = {complete:"已归档",partial:"部分归档",cancelled:"已取消",restored:"已恢复",restore_partial:"部分恢复",restore_cancelled:"恢复已取消",pending:"未完成"};
  const date = new Intl.DateTimeFormat("zh-CN", { dateStyle:"short", timeStyle:"medium" });
  const planCount = new Intl.NumberFormat("zh-CN");
  const planTabs = new Map();
  let planTabsRevision = 0;

  function clearPlanTabs() {
    ++planTabsRevision;
    planTabs.clear();
  }

  function leavePlanTabs() {
    if ([...planTabs.values()].some(({content}) => content[0].isConnected)) actions.back();
    else clearPlanTabs();
  }

  function invalidatePlanPreviews() {
    for (const tab of planTabs.values()) tab.invalidate();
  }

  el("repository-page").addEventListener("onion:mod-workspace-closed", clearPlanTabs);
  window.addEventListener("onion:mod-index-changed", leavePlanTabs);
  window.addEventListener("onion:mod-sources-changed", leavePlanTabs);
  window.addEventListener("onion:page", ({detail}) => {
    if (detail !== "repository" && detail !== "logs") leavePlanTabs();
  });

  function transparentBlock() {
    const element = dom("div");
    element.style.display = "contents";
    return element;
  }

  function input(type, placeholder, value) {
    const element = dom("input");
    element.type = type;
    if (placeholder) element.placeholder = placeholder;
    if (value !== undefined) element.value = value;
    return element;
  }

  function selectBox(entries, label) {
    const select = dom("select");
    select.setAttribute("aria-label", label);
    for (const [key, title] of entries) {
      const option = dom("option", title);
      option.value = key;
      select.append(option);
    }
    return select;
  }

  function duplicateGroupPicker(groups, initial, onSelect) {
    const rowHeight=32;
    const names=groups.map(group=>`${group.source} · ${group.guid}（${group.files.length} 个候选）`);
    const row=dom("div",undefined,"mod-dialog-toolbar mod-duplicate-picker");
    const label=dom("span","重复组：");
    label.id="mod-duplicate-label";
    const trigger=dom("button",undefined,"mod-duplicate-trigger");
    trigger.type="button";
    trigger.title="滚轮切换重复组";
    trigger.setAttribute("aria-haspopup","listbox");
    trigger.setAttribute("aria-expanded","false");
    trigger.setAttribute("aria-labelledby","mod-duplicate-label mod-duplicate-value");
    const value=dom("span",names[initial]);
    value.id="mod-duplicate-value";
    trigger.append(value);
    const list=dom("div",undefined,"mod-duplicate-list");
    list.id="mod-duplicate-list";
    list.popover="auto";
    list.tabIndex=-1;
    list.setAttribute("role","listbox");
    list.setAttribute("aria-labelledby",label.id);
    trigger.setAttribute("popovertarget",list.id);
    trigger.setAttribute("aria-controls",list.id);
    const items=dom("div",undefined,"mod-duplicate-items");
    items.style.blockSize=`${groups.length*rowHeight}px`;
    items.style.setProperty("--mod-duplicate-row-height",`${rowHeight}px`);
    list.append(items);
    row.append(label,trigger,list);
    let selected=initial, active=initial, frame, painted="", typed="", typedAt=0;

    function paintWindow() {
      const first=Math.floor(list.scrollTop/rowHeight);
      const from=Math.max(0,first-2);
      const to=Math.min(groups.length,first+Math.ceil(list.clientHeight/rowHeight)+3);
      const state=`${from}:${to}:${active}:${selected}`;
      if (painted===state) return;
      painted=state;
      const visible=document.createDocumentFragment();
      for (let index=from; index<to; index++) {
        const option=dom("div",names[index],"mod-duplicate-option");
        option.id=`mod-duplicate-option-${index}`;
        option.dataset.groupIndex=String(index);
        option.title=names[index];
        option.style.insetBlockStart=`${index*rowHeight}px`;
        option.setAttribute("role","option");
        option.setAttribute("aria-selected",String(index===selected));
        option.setAttribute("aria-posinset",String(index+1));
        option.setAttribute("aria-setsize",String(groups.length));
        option.toggleAttribute("data-active",index===active);
        visible.append(option);
      }
      items.replaceChildren(visible);
      if (active>=from && active<to) list.setAttribute("aria-activedescendant",`mod-duplicate-option-${active}`);
      else list.removeAttribute("aria-activedescendant");
    }

    function focusAt(index) {
      active=Math.max(0,Math.min(groups.length-1,index));
      const height=active*rowHeight;
      if (height<list.scrollTop) list.scrollTop=height;
      else if (height+rowHeight>list.scrollTop+list.clientHeight) list.scrollTop=height+rowHeight-list.clientHeight;
      paintWindow();
    }

    function select(index) {
      if (index===selected || index<0 || index>=groups.length) return;
      selected=index;
      value.textContent=names[index];
      onSelect(index);
    }

    function close() {
      list.hidePopover();
      trigger.focus({preventScroll:true});
    }

    list.addEventListener("toggle",event=>{
      const open=event.newState==="open";
      trigger.setAttribute("aria-expanded",String(open));
      if (!open) return;
      typed="";
      list.scrollTop=selected*rowHeight-(list.clientHeight-rowHeight)/2;
      focusAt(selected);
      list.focus({preventScroll:true});
    });
    list.addEventListener("scroll",()=>{
      if (frame) return;
      frame=requestAnimationFrame(()=>{
        frame=undefined;
        if (list.matches(":popover-open")) paintWindow();
      });
    },{passive:true});
    list.addEventListener("click",event=>{
      const option=event.target.closest("[data-group-index]");
      if (!option) return;
      select(Number(option.dataset.groupIndex));
      close();
    });
    list.addEventListener("keydown",event=>{
      const key=event.key;
      const step=Math.max(1,Math.floor(list.clientHeight/rowHeight)-1);
      const next={ArrowUp:active-1,ArrowDown:active+1,Home:0,End:groups.length-1,PageUp:active-step,PageDown:active+step}[key];
      if (next!==undefined) {
        event.preventDefault();
        focusAt(next);
      } else if (key==="Enter" || key===" ") {
        event.preventDefault();
        select(active);
        close();
      } else if (key==="Escape" || key==="Tab") {
        if (key==="Escape") event.preventDefault();
        close();
      } else if (key.length===1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
        event.preventDefault();
        const now=performance.now();
        typed=(now-typedAt<700 ? typed : "")+key.toLowerCase();
        typedAt=now;
        const match=groups.findIndex((group,index)=>group.guid.toLowerCase().startsWith(typed) || names[index].toLowerCase().startsWith(typed));
        if (match>=0) focusAt(match);
      }
    });
    trigger.addEventListener("keydown",event=>{
      if (event.key!=="ArrowDown" && event.key!=="ArrowUp") return;
      if (list.matches(":popover-open")) return;
      event.preventDefault();
      trigger.click();
    });
    trigger.addEventListener("wheel",event=>{
      if (event.ctrlKey || event.metaKey || event.shiftKey || !event.deltaY || Math.abs(event.deltaX)>Math.abs(event.deltaY) || list.matches(":popover-open")) return;
      const index=selected+Math.sign(event.deltaY);
      if (index<0 || index>=groups.length) return;
      event.preventDefault();
      select(index);
    },{passive:false});
    return {row,select};
  }

  function renderDuplicateGroups(container, groups, preferred) {
    if (!groups.length) {
      container.replaceChildren(dom("p", "暂无重复 GUID。", "mod-hint"));
      return;
    }
    const requested=groups.findIndex(group=>group.guid===preferred?.guid &&
      (preferred.fromCard ? group.files[0]?.source : group.source)===preferred.source);
    if(preferred?.fromCard && requested<0){
      container.replaceChildren(dom("p","此重复组已不在当前索引中，请重新打开卡片核对。","mod-hint"));
      return;
    }
    const initial=Math.max(0,requested);
    const picker=duplicateGroupPicker(groups,initial,showGroup);
    const comparison = transparentBlock();
    container.replaceChildren(picker.row,comparison);
    function showGroup(position) {
      const group=groups[position];
      const options=group.files.map((file,index)=>[String(index),`${index+1}. ${file.name || file.path} ${file.version || ""}`]);
      const selectors=[selectBox(options,"左侧候选"),selectBox(options,"右侧候选")];
      selectors[1].selectedIndex=1;
      const columns=dom("div",undefined,"mod-compare");
      const panes=[];
      for (const [side,select] of selectors.entries()) {
        const column=dom("section",undefined,"mod-compare-column");
        const label=dom("label",side===0?"左侧候选：":"右侧候选：");
        label.append(select);
        const candidate=dom("div",undefined,"mod-candidate");
        const heading=dom("header",undefined,"mod-candidate-heading");
        const preview=dom("div",undefined,"mod-candidate-preview");
        preview.hidden=true;
        const title=dom("h3");
        const detail=dom("div",undefined,"mod-candidate-detail");
        heading.append(preview,title);
        candidate.append(heading,detail);
        panes.push({title,preview,detail});
        column.append(label,candidate);
        columns.append(column);
      }
      const recommendation = dom("p", "正在比较候选文件…", "mod-hint");
      recommendation.setAttribute("role","status");
      const actionsRow=dom("div",undefined,"mod-dialog-toolbar mod-compare-actions");
      const files=()=>selectors.map((select)=>group.files[Number(select.value)]);
      let advice={};
      let revision=0;
      let deepMatch;
      const chooseArchive=(side,useAdvice)=>{
        const pair=files();
        const chosen=pair[side];
        const guidance=useAdvice?"当前比对建议归档此候选。":"你正在手动归档此候选。";
        confirm("重复 Mod 归档",`${guidance}\n${chosen.path}\n归档后可从历史恢复。`,async()=>{
          const result=await during("重复 Mod 归档",()=>{
            return window.modComparison.archive(api,group.guid,pair,chosen,useAdvice,deepMatch);
          });
          await browse();
          await actions.review(2,group);
          resultNotice("重复 Mod 归档",result,(value)=>`已归档 ${value.count} 个 Mod。`);
        },"归档");
      };
      const advised=button("归档推荐项",()=>chooseArchive(advice.side==="left"?0:1,true),true);
      advised.disabled=true;
      const leftArchive=button("归档左侧 Mod",()=>chooseArchive(0,false));
      const rightArchive=button("归档右侧 Mod",()=>chooseArchive(1,false));
      const next=button("下一个重复组",()=>picker.select(position+1));
      next.disabled=position+1>=groups.length;
      const describe=(pane,file,result={},list=[])=>{
        const title=file.name || file.relative || group.guid;
        pane.title.textContent=title;
        if (pane.previewID!==file.preview_id) {
          const preview=thumbnailPreview({id:file.preview_id},title);
          pane.preview.replaceChildren(...(preview ? [preview] : []));
          pane.preview.hidden=!preview;
          pane.previewID=file.preview_id;
        }
        const total=file.uncompressed||0;
        const facts = [
          ["版本", file.version], ["作者", file.author], ["来源", file.label || file.source], ["GUID", group.guid],
          ["SHA256", result.sha256 || file.sha256 || "未记录"], ["压缩包大小", humanModBytes(file.size)],
          ["解压后大小", total ? humanModBytes(total) : "—"],
          ["压缩率", total ? (file.size / total * 100).toFixed(1) + "%" : "—"],
          ["目标游戏", file.game], ["内容类型", file.flags?.join(", ")], ["相对路径", file.relative], ["完整路径", file.path],
        ];
        if (result.zip) facts.push(["ZIP 内容指纹", result.zip]);
        if (result.deep || result.unity) facts.push(["Unity 对象", `${result.objects} 个`], ["内容指纹", result.deep || result.unity]);
        pane.detail.replaceChildren(factList(facts));
        const error = result.deepError || result.error;
        if (error) pane.detail.append(dom("p", error, "mod-hint"));
        if (list?.length) pane.detail.append(dom("pre", list.join("\n")));
      };
      function paint(results=[]) {
        const lists=[advice.leftList,advice.rightList];
        for (const [index,file] of files().entries()) describe(panes[index],file,results[index],lists[index]);
      }
      async function refreshAdvice() {
        const id=++revision;
        advice={};
        deepMatch=undefined;
        advised.disabled=true;
        const pair=files();
        paint();
        const distinct=pair[0].path!==pair[1].path;
        leftArchive.disabled=rightArchive.disabled=deep.disabled=!distinct;
        recommendation.textContent=distinct?"正在比较候选文件…":"请选择不同的左右候选。";
        if (!distinct) return;
        await new Promise(resolve => setTimeout(resolve, 140));
        if (id!==revision || !columns.isConnected) return;
        const value=await api.ModRepositoryRecommend(...pair);
        if (id!==revision || !columns.isConnected) return;
        advice=value;
        paint();
        recommendation.textContent=window.modComparison.describe(value);
        advised.disabled=!value.side;
      }
      const deep=button("深度分析",()=>run(async()=>{
        const id=revision;
        const result=await during("重复 Mod 深度分析",(signal)=>window.modComparison.compareUnity(api,files(),signal));
        if (!result||id!==revision||!columns.isConnected) return;
        paint(result);
        const outcome=window.modComparison.deepAdvice(result,advice);
        advice=outcome.advice;
        deepMatch=outcome.matches;
        advised.disabled=!advice.side;
        recommendation.textContent=outcome.message;
      }));
      for (const select of selectors) select.addEventListener("change",()=>run(refreshAdvice));
      actionsRow.append(deep,button("打开左侧位置",()=>run(()=>api.ModRepositoryRevealFromSource(files()[0].source,files()[0].path))),leftArchive,next,rightArchive,button("打开右侧位置",()=>run(()=>api.ModRepositoryRevealFromSource(files()[1].source,files()[1].path))),button("重复 Mod 归档历史",()=>run(()=>history(true))),advised);
      comparison.replaceChildren(columns,recommendation,actionsRow);
      run(refreshAdvice);
    }
    showGroup(initial);
  }

  function compatibilityIssues(reports) {
    const labels = ["级别", "问题类型", "来源", "GUID", "Mod 名称", "作者", "相对路径", "详情"];
    const widths = [120, 140, 120, 220, 180, 140, 360, 260];
    const issues = reports.flatMap((source) => (source.issues || [])
      .filter(({severity}) => severity === "critical" || severity === "warning")
      .map((issue) => {
        const severity = issue.severity === "critical" ? "存在严重问题" : "存在兼容性警告";
        return {source, issue, cells: [severity, issueName[issue.code] || issue.code,
          source.source_label, issue.guid, issue.name, issue.author, issue.relative_path || issue.path, issue.details]};
      }));
    const panel = dom("div", undefined, "mod-issues-panel");
    if (!issues.length) {
      panel.append(dom("p", "当前索引没有严重问题或兼容性警告。", "mod-hint"));
      return panel;
    }
    const filter = selectBox([["","全部级别"],["critical","存在严重问题"],["warning","存在兼容性警告"]], "按级别筛选");
    const toolbar = dom("label", "按级别筛选：", "mod-dialog-toolbar");
    toolbar.append(filter);
    const table = dataTable(labels, []);
    const grid = table.firstElementChild;
    grid.classList.add("mod-issues-table");
    const columns = dom("colgroup");
    const heading = Array.from(grid.tHead.rows[0].cells);
    const body = grid.tBodies[0];
    const menu = dom("div", undefined, "mod-issue-menu");
    menu.setAttribute("popover", "auto");
    menu.setAttribute("role", "menu");
    let menuRow;
    let selected;
    let sortColumn = 0;
    let ascending = false;
    const open = button("打开 Mod 所在位置", () => {
      if (!selected) return;
      const {source, issue} = selected;
      menu.hidePopover();
      run(() => api.ModRepositoryRevealFromSource(source.source_key, issue.path));
    });
    open.setAttribute("role", "menuitem");
    menu.append(open);
    menu.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        menu.hidePopover();
        menuRow?.focus();
      }
    });

    function selectIssue(row, item) {
      body.querySelector('[aria-selected="true"]')?.removeAttribute("aria-selected");
      row.setAttribute("aria-selected", "true");
      selected = item;
    }

    function showMenu(event, row, item, keyboard = false) {
      event.preventDefault();
      selectIssue(row, item);
      if (menu.matches(":popover-open")) menu.hidePopover();
      menuRow = row;
      open.disabled = !/^(?:[a-z]:[\\/]|\\\\)/i.test(item.issue.path || "");
      menu.showPopover();
      const bounds = row.getBoundingClientRect();
      menu.style.left = Math.max(0, Math.min(keyboard ? bounds.left : event.clientX, innerWidth - menu.offsetWidth)) + "px";
      menu.style.top = Math.max(0, Math.min(keyboard ? bounds.bottom : event.clientY, innerHeight - menu.offsetHeight)) + "px";
      if (!open.disabled) open.focus();
    }

    function render() {
      if (menu.matches(":popover-open")) menu.hidePopover();
      const visible = issues.filter(({issue}) => !filter.value || issue.severity === filter.value);
      visible.sort((a, b) => {
        const left = a.cells[sortColumn] || "-";
        const right = b.cells[sortColumn] || "-";
        const order = left < right ? -1 : left > right ? 1 : 0;
        return ascending ? order : -order;
      });
      body.replaceChildren();
      const rows = document.createDocumentFragment();
      for (const item of visible) {
        const row = dom("tr");
        row.tabIndex = 0;
        if (item === selected) row.setAttribute("aria-selected", "true");
        for (const value of item.cells) {
          const cell = row.insertCell();
          cell.textContent = value || "-";
          cell.title = cell.textContent;
        }
        row.addEventListener("click", () => selectIssue(row, item));
        row.addEventListener("contextmenu", (event) => showMenu(event, row, item, !event.clientX && !event.clientY));
        row.addEventListener("keydown", (event) => {
          if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) showMenu(event, row, item, true);
          if (event.key === "Enter") selectIssue(row, item);
        });
        rows.append(row);
      }
      body.append(rows);
    }

    heading.forEach((cell, index) => {
      const column = dom("col");
      column.style.width = widths[index] + "px";
      columns.append(column);
      const sort = button(labels[index], () => {
        ascending = sortColumn === index ? !ascending : true;
        sortColumn = index;
        for (const other of heading) other.removeAttribute("aria-sort");
        cell.setAttribute("aria-sort", ascending ? "ascending" : "descending");
        render();
        table.scrollTop = 0;
      });
      sort.setAttribute("aria-label", labels[index]);
      const handle = dom("span", undefined, "mod-resize");
      handle.addEventListener("pointerdown", (event) => {
        if (event.button !== 0) return;
        event.preventDefault();
        const start = event.clientX;
        const width = cell.getBoundingClientRect().width;
        handle.setPointerCapture(event.pointerId);
        handle.onpointermove = (move) => { column.style.width = Math.max(56, width + move.clientX - start) + "px"; };
        handle.onlostpointercapture = () => { handle.onpointermove = null; };
      });
      cell.replaceChildren(sort, handle);
    });
    heading[0].setAttribute("aria-sort", "descending");
    grid.prepend(columns);
    filter.addEventListener("change", () => {
      render();
      table.scrollTop = 0;
    });
    panel.append(toolbar, table, menu);
    render();
    return panel;
  }

  actions.review = async (tabIndex=0, group) => {
    const ticket = startWorkspace();
    const overview = dom("div", undefined, "mod-review-overview");
    const countsLabel = dom("p", "", "mod-hint");
    const help = button("?", () => run(async () => {
      const t = await words;
      dialog("mod-notice", t["compatibility_review.help_title"], [
        dom("p", t["compatibility_review.help_intro"]), dom("pre", t["compatibility_review.help_body"]),
      ], [closeButton("mod-notice", "知道了")], "help");
    }));
    help.setAttribute("aria-label", "兼容性检查帮助");
    help.title = "兼容性检查帮助";
    overview.append(countsLabel, help);

    const tabs = dom("div", undefined, "mod-dialog-tabs");
    tabs.setAttribute("role", "tablist");
    tabs.setAttribute("aria-label", "索引与兼容性");
    const contents = dom("div", undefined, "mod-review-tab-panel");
    contents.id = "mod-review-panel";
    contents.setAttribute("role", "tabpanel");
    let summaryRequest;
    let detailsRequest;
    let detailedResult;
    let issuePanel;
    let revision = 0;

    function loadSummary() {
      if (detailedResult) return Promise.resolve(detailedResult.reports);
      return summaryRequest ??= api.ModRepositoryReviewSummary().catch((error) => {
        summaryRequest = undefined;
        throw error;
      });
    }

    function loadDetails() {
      return detailsRequest ??= api.ModRepositoryReview().then((result) => {
        detailedResult = result;
        return result;
      }).catch((error) => {
        detailsRequest = undefined;
        throw error;
      });
    }

    function showCounts(reports, duplicateCount) {
      const counts = {kk: 0, kks: 0, repository: 0, critical: 0, warning: 0};
      for (const source of reports) {
        const game = source.source_key === "kk_mods" ? "kk" : source.source_key === "kks_mods" ? "kks" : source.game;
        counts[game === "kk" || game === "kks" ? game : "repository"] += source.valid_mods;
        counts.critical += source.severe_count;
        counts.warning += source.warning_count;
      }
      const total = counts.kk + counts.kks + counts.repository;
      const sources = `索引 Mod：共 ${planCount.format(total)} · KK：${planCount.format(counts.kk)} · KKS：${planCount.format(counts.kks)} · 仓库：${planCount.format(counts.repository)}`;
      const issues = `严重问题：${planCount.format(counts.critical)} · 警告：${planCount.format(counts.warning)}`;
      countsLabel.textContent = sources + "\n" + issues + (duplicateCount === undefined ? "" : ` · 重复 GUID 组：${planCount.format(duplicateCount)}`);
    }

    const show = async (index) => {
      const id = ++revision;
      for (const [i, tab] of Array.from(tabs.children).entries()) {
        tab.setAttribute("aria-selected", String(i === index));
        tab.tabIndex = i === index ? 0 : -1;
      }
      contents.setAttribute("aria-labelledby", tabs.children[index].id);
      const loading = dom("p", ["正在读取索引来源…", "正在读取问题 Mod…", "正在读取重复 GUID…"][index], "mod-review-feedback mod-hint");
      loading.setAttribute("role", "status");
      contents.replaceChildren(loading);
      contents.setAttribute("aria-busy", "true");
      try {
        const result = index === 0 ? null : await loadDetails();
        const reports = result ? result.reports : await loadSummary();
        if (id !== revision || !contents.isConnected) return;
        showCounts(reports, detailedResult?.duplicates?.length);
        if (index === 0) {
          const summary = reports.map((source) => [source.source_label, source.game.toUpperCase(), stateName[source.status] || source.status,
            source.valid_mods, source.severe_count, source.warning_count, source.duplicate_guid_count, source.root]);
          const table = summary.length ? dataTable(["来源", "游戏", "状态", "有效 Mod", "严重问题", "警告", "重复 GUID", "完整路径"], summary)
            : dom("p", "索引中尚无兼容性记录。建立全局索引后，可查看各来源的扫描状态。", "mod-hint");
          const settings = dom("div", undefined, "mod-actions");
          settings.append(button("来源设置", () => document.querySelector('[data-module="settings"]')?.click()));
          contents.replaceChildren(settings, table);
        } else if (index === 1) {
          issuePanel ??= compatibilityIssues(reports);
          contents.replaceChildren(issuePanel);
        } else {
          renderDuplicateGroups(contents, result.duplicates || [], group);
        }
      } catch (error) {
        if (id !== revision || !contents.isConnected) return;
        const controls = dom("div", undefined, "mod-actions");
        const message = dom("p", `读取兼容性数据失败：${error?.message || error}`, "mod-hint");
        message.setAttribute("role", "alert");
        controls.append(button("重试", () => show(index)));
        contents.replaceChildren(message, controls);
      } finally {
        if (id === revision) contents.removeAttribute("aria-busy");
      }
    };
    for (const [index, title] of ["索引来源", "问题 Mod", "重复 GUID 对比"].entries()) {
      const tab = button(title, () => show(index));
      tab.className = "";
      tab.id = `mod-review-tab-${index}`;
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-controls", contents.id);
      tab.addEventListener("keydown", (event) => {
        const count = tabs.children.length;
        const next = {ArrowLeft: (index + count - 1) % count, ArrowRight: (index + 1) % count, Home: 0, End: count - 1}[event.key];
        if (next === undefined) return;
        event.preventDefault();
        show(next);
        tabs.children[next].focus();
      });
      tabs.append(tab);
    }
    if (workspace(ticket, "索引与兼容性", [
      overview, dom("p", "以下内容来自全局索引缓存，只用于查看问题，不会删除或移动 Mod。", "mod-hint"), tabs, contents,
    ])) await show(tabIndex);
  };

  actions.settings = async () => {
    const sources = await api.ModRepositorySources();
    el("settings-mod-overrides").hidden = !sources.some(source => source.key === "kk_mods" || source.key === "kks_mods");
    for (const source of sources) {
      const path = el("settings-source-" + source.key);
      if (!path) continue;
      path.value = source.root || "";
      path.readOnly = true;
      path.closest(".settings-row").querySelector('[data-path-action="choose"]').onclick = () => run(async () => {
        const result = await api.ModRepositoryChooseSource(source.key);
        if (result) {
          path.value = result;
          window.dispatchEvent(new Event("onion:mod-sources-changed"));
        }
      });
    }
  };

  function manageNavigation(current) {
    const navigation = dom("nav", undefined, "mod-dialog-tabs mod-manage-tabs");
    navigation.setAttribute("aria-label", "整理与归档");
    for (const [name, title, action] of [
      ["author", "按作者整理", () => configurePlan("author")],
      ["unused", "未引用 Mod", () => configurePlan("unused")],
      ["history", "归档历史", () => history()],
    ]) {
      const tab = button(title, () => { if (name !== current) run(action); });
      tab.className = "";
      if (name === current) tab.setAttribute("aria-current", "page");
      navigation.append(tab);
    }
    return navigation;
  }

  async function history(duplicate = false) {
    const ticket = duplicate ? null : startWorkspace();
    const batches = await (duplicate ? api.ModRepositoryDuplicateHistory() : api.ModRepositoryHistory());
    let selected;
    const restore = button("恢复选中批次", () => {
      if (!selected) return;
      if (duplicate) el("mod-notice").close();
      confirm("恢复归档批次", `将批次 ${selected.batch_id} 的 Mod 恢复到原位置？`, async () => {
        let result;
        try {
          result = await during("恢复归档批次", () => duplicate ? api.ModRepositoryRestoreDuplicate(selected.batch_id) : api.ModRepositoryRestore(selected.batch_id));
        } finally {
          invalidatePlanPreviews();
        }
        await browse();
        if (!duplicate) await history();
        resultNotice("恢复归档批次", result, (r) => `已恢复 ${r.count} 个 Mod。`);
      }, "恢复");
    }, true);
    restore.disabled = true;
    const values = batches.map((batch) => [batch.batch_id,archiveState[batch.status] || batch.status,date.format(new Date(batch.created_at * 1000)),batch.items?.length || 0,batch.manifest_path]);
    const table = dataTable(["批次", "状态", "创建时间", "文件数量", "归档清单"], values, (index) => {
      selected = batches[index];
      restore.disabled = !selected.items?.some((item) => ["archived", "restore_failed", "restore_conflict", "pending"].includes(item.status));
    });
    if (duplicate) {
      dialog("mod-notice", "重复 Mod 归档历史", [table], [restore, closeButton("mod-notice")], "wide");
    } else {
      const content = [manageNavigation("history")];
      if (batches.length) {
        const heading = dom("div", undefined, "mod-history-heading");
        heading.append(dom("h3", "归档批次"), dom("span", `${planCount.format(batches.length)} 批`, "mod-count"));
        table.classList.add("mod-history-table");
        content.push(heading, table);
      } else {
        const empty = dom("div", undefined, "mod-history-empty");
        empty.append(dom("h3", "暂无归档批次"), dom("p", "归档未引用 Mod 后，可在这里查看批次并恢复文件。", "mod-hint"),
          button("扫描未引用 Mod", () => run(() => configurePlan("unused"))));
        content.push(empty);
      }
      workspace(ticket, "整理与归档", content, batches.length ? [restore] : []);
    }
  }

  async function previewEmptyFolders(folder,rules) {
    const plan = await during("查找空文件夹",()=>api.ModRepositoryPreviewEmptyFolders(folder,rules));
    if (!plan) return;
    const folders = plan.folders || [];
    const warnings = (plan.warnings || []).map(text=>dom("p",text,"mod-hint mod-dialog-footer-text"));
    if (!folders.length) {
      dialog("mod-notice","清理空文件夹",[dom("p","当前范围没有可清理的空文件夹。"),...warnings],[closeButton("mod-notice")]);
      return;
    }
    const selected = new Set();
    const all = input("checkbox");
    const summary = dom("span");
    const toggle = dom("label",undefined,"mod-dialog-toolbar");
    toggle.append(all,dom("strong","全选空文件夹"),summary);
    const list = dom("div",undefined,"mod-empty-folders");
    const pages = dom("div",undefined,"mod-plan-pagination");
    const remove = button("清理所选",()=>{
      const ids = [...selected];
      el("mod-dialog").close();
      confirm("确认清理空文件夹",`将删除选中的 ${ids.length} 个空文件夹。不会删除文件，仍有内容或已变化的文件夹会跳过。`,async()=>{
        const done = await during("清理空文件夹",()=>api.ModRepositoryRemoveEmptyFolders(plan.id,ids));
        if (!done) return;
        invalidatePlanPreviews();
        resultNotice("清理空文件夹",done,r=>`已清理 ${r.count} 个空文件夹。`);
      },"确认清理");
    },true);
    function sync() {
      summary.textContent = `已选 ${selected.size} / ${folders.length}`;
      all.checked = selected.size===folders.length;
      all.indeterminate = selected.size>0 && !all.checked;
      remove.disabled = !selected.size;
      for (const box of list.querySelectorAll("input")) box.checked=selected.has(Number(box.value));
    }
    all.onchange=()=>{
      selected.clear();
      if (all.checked) folders.forEach((_,i)=>selected.add(i));
      sync();
    };
    paged(list,pages,folders.map((path,i)=>({path,i})),entries=>{
      const group=dom("div");
      for (const {path,i} of entries) {
        const label=dom("label");
        const box=input("checkbox",null,i);
        box.checked=selected.has(i);
        box.onchange=()=>{if(box.checked)selected.add(i);else selected.delete(i);sync();};
        const name=dom("span",path);
        name.setAttribute("data-onion-literal","");
        label.append(box,name);
        group.append(label);
      }
      return group;
    });
    sync();
    dialog("mod-dialog","清理空文件夹",[
      dom("p",folder || "全部已配置的游戏 Mods 与仓库目录","mod-dialog-footer-text"),
      dom("p","列表也包含清空子目录后会变空的父目录。保留扫描根目录、官方包、兼容目录、归档和受保护路径。","mod-hint"),
      ...warnings,toggle,list,pages
    ],[closeButton("mod-dialog","取消"),remove],"help");
  }

  async function configurePlan(kind) {
    const ticket = startWorkspace();
    const cached = planTabs.get(kind);
    if (cached) {
      workspace(ticket, "整理与归档", cached.content, cached.footer);
      return;
    }
    const revision = planTabsRevision;
    const t = await words;
    const author = kind === "author";
    const title = author ? t["author_organize.title"] : "扫描未引用 Mod";
    const sources = await api.ModRepositorySources();
    let rules = await api.ModRepositoryRules(kind);
    rules.protected ||= [];
    const globalRules = rules;
    const folderRules = author ? structuredClone(rules) : null;
    const extra = [];
    const checked = new Set();
    const controls = dom("div", undefined, "mod-dialog-toolbar");
    const toolbar = dom("div", undefined, "mod-dialog-toolbar");
    const summary = dom("div", undefined, "mod-plan-filters");
    summary.setAttribute("role", "group");
    summary.setAttribute("aria-label", "按预览状态筛选");
    const pending = dom("p", "", "mod-hint");
    pending.setAttribute("role", "status");
    const notes = dom("p", "", "mod-hint mod-dialog-footer-text");
    const unavailable = dom("div", undefined, "mod-plan-unavailable");
    const unavailableText = dom("p");
    const rebuild = button(author ? "重建索引并刷新预览" : "重建索引并重新扫描", () => run(async () => {
      invalidatePlanPreviews();
      const total = await during("重新建立全局索引", () => api.ModRepositoryBuild());
      if (total === undefined) return;
      await browse(0);
      scan.click();
    }));
    unavailable.append(unavailableText, rebuild);
    const search = input("search", "搜索名称、GUID、作者或路径");
    search.setAttribute("aria-label", "搜索预览结果");
    const results = transparentBlock();
    const pagination = dom("div", undefined, "mod-plan-pagination");
    const columns = [
      ["state", "状态"], ["identity", "Mod 名称 / GUID"], ["author", "作者"],
      ["source", "来源 / 类别"], ["path", "相对路径 / 去向或说明"],
    ];
    if (!author) columns.unshift(["select", "选择"]);
    let plan;
    let selectedRow;
    let status = "all";
    let unusedView;
    let folderMode = author;
    let folder = "";
    let outputRoot = "";
    let showOutput;

    const scan = button(author ? t["author_organize.refresh_preview"] : "开始扫描", () => run(async () => {
      if (folderMode && !folder) return;
      invalidate();
      plan = await during(title, () => folderMode
        ? api.ModRepositoryPlanFolder(folder, rules)
        : api.ModRepositoryPlan(kind, rules, extra));
      if (!plan) return;
      if (folderMode && showOutput) {
        outputRoot = plan.outputRoot || folder;
        showOutput.hidden = outputRoot === folder;
        showOutput.title = outputRoot;
      }
      feedback.textContent = "";
      tools.hidden = false;
      renderStatusFilters();
      const skipped = plan.counts.index_error || 0;
      unavailable.hidden = skipped === 0;
      rebuild.hidden = folderMode;
      unavailableText.textContent = `已跳过 ${planCount.format(skipped)} 个文件。原路径下找不到或无法读取文件，请核对位置和读取权限。` +
        (folderMode ? "检查后刷新预览。" : "如果移动、改名或删除过文件，请重建索引。");
      notes.textContent = (plan.warnings || []).slice(0, 6).join("\n");
      notes.hidden = !notes.textContent;
      pending.hidden = true;
      if (unusedView) {
        unusedView.setup.open = false;
        unusedView.results.hidden = false;
        unusedView.selection.hidden = false;
        unusedView.empty.hidden = true;
        apply.hidden = false;
        scan.textContent = "重新扫描";
      }
      render();
    }), !author);
    const apply = button(author ? t["author_organize.start"] : "归档选中 Mod", () => {
      if (!plan) return;
      const amount = author ? plan.counts.movable : checked.size;
      const planID = plan.id;
      const selectedIDs = [...checked];
      const scope = folderMode ? `仅扫描以下文件夹及其子目录\n${folder}\n\n整理到以下位置的 Sideloader Modpack 系列目录\n${plan.outputRoot || folder}\n\n` :
        author ? "整理范围为全部已索引来源，分别写入各来源下的 Sideloader Modpack 系列目录。\n\n" : "";
      const operation = author
        ? `将处理全部 ${planCount.format(amount)} 个「可整理」的 Mod，包括被搜索或筛选隐藏的项目。其他状态的文件会跳过。\n\n确认后会移动文件。目标目录已有完全相同的文件时，原重复件会送入回收站。`
        : `即将归档 ${amount} 个 Mod。确认后会移动文件。`;
      confirm(title, scope + operation, async () => {
        let result;
        try {
          result = await during(title, () => api.ModRepositoryApply(planID, selectedIDs));
        } finally {
          invalidatePlanPreviews();
        }
        await browse();
        resultNotice(title, result, (r) => `已处理 ${r.count} 个 Mod。${r.recycled ? `已将 ${r.recycled} 个重复件送入回收站。` : ""}`);
      }, author ? "开始整理" : "归档");
    }, true);
    const reveal = button("在文件夹中显示", () => run(async () => {
      if (selectedRow) await api.ModRepositoryRevealPlanItem(plan.id, selectedRow.id);
    }));
    const details = button("查看详情", () => {
      const item = selectedRow;
      if (!item) return;
      dialog("mod-notice", item.name || item.guid || "Mod 整理详情", [factList([
        ["状态", itemState[item.status]], ["来源", item.source], ["GUID", item.guid], ["作者", item.author],
        ["资源类别", categories[item.category] || item.category], ["相对路径", item.relative],
        ["原文件", item.path], ["目标路径", item.destination], ["说明", item.reason],
      ])], [closeButton("mod-notice")]);
    });

    function selectPlanRow(item) {
      selectedRow = item;
      reveal.disabled = !item?.path || item.status === "index_error";
      details.disabled = !item;
    }

    function invalidate() {
      plan = undefined;
      tools.hidden = author;
      unavailable.hidden = true;
      selectPlanRow();
      checked.clear();
      updateApply();
      summary.replaceChildren();
      summary.hidden = true;
      pending.hidden = false;
      pending.textContent = !author ? "等待扫描" : folderMode && !folder
        ? "选择文件夹后自动生成预览，无需建立全局索引。"
        : "请刷新预览，核对文件去向后再开始整理。";
      if (unusedView) {
        unusedView.results.hidden = true;
        unusedView.selection.hidden = true;
        unusedView.empty.hidden = false;
        apply.hidden = true;
        scan.textContent = "开始扫描";
      }
      notes.hidden = true;
      notes.textContent = "";
      pagination.replaceChildren();
      pagination.hidden = true;
      results.replaceChildren();
    }

    function renderStatusFilters() {
      if (status !== "all" && !plan.counts[status]) status = "all";
      const primary = author ? "movable" : "unreferenced";
      const keys = [primary, ...Object.keys(itemState).filter((key) => key !== primary)];
      const counts = [["all", "全部", plan.items.length],
        ...keys.filter((key) => plan.counts[key]).map((key) => [key, itemState[key], plan.counts[key]])];
      summary.replaceChildren(...counts.map(([key, label, count]) => {
        const filter = button(`${label} ${planCount.format(count)}`, () => {
          status = key;
          for (const entry of summary.children) entry.setAttribute("aria-pressed", String(entry === filter));
          render();
        });
        filter.dataset.status = key;
        filter.setAttribute("aria-pressed", String(key === status));
        return filter;
      }));
      summary.hidden = false;
    }

    function visibleItems() {
      const needle = search.value.trim().toLowerCase();
      const visible = (plan?.items || []).filter((item) => (status === "all" || status === item.status) &&
        (!needle || [item.name, item.author, item.guid, item.relative, item.destination].join(" ").toLowerCase().includes(needle)));
      if (status === "all") {
        const actionable = author ? "movable" : "unreferenced";
        visible.sort((a, b) => Number(b.status === actionable) - Number(a.status === actionable));
      }
      return visible;
    }

    function updateApply() {
      const amount = author ? plan?.counts.movable || 0 : checked.size;
      const label = author ? (amount ? "整理全部可整理项" : t["author_organize.start"]) : "归档选中 Mod";
      apply.disabled = !amount;
      apply.textContent = amount ? `${label}（${planCount.format(amount)}）` : label;
      if (unusedView) {
        unusedView.selected.textContent = `已选 ${planCount.format(amount)} 个`;
        unusedView.clear.disabled = amount === 0;
      }
    }

    function stackedCell(primary, secondary, mono = false) {
      const cell = dom("div", undefined, "mod-plan-cell");
      const first = dom("span", primary || "—");
      cell.append(first);
      first.title = first.textContent;
      if (secondary) {
        const second = dom(mono ? "code" : "small", secondary);
        second.title = secondary;
        cell.append(second);
      }
      return cell;
    }

    function planRow(item) {
      const state = dom("span", itemState[item.status] || item.status, "mod-plan-state");
      state.dataset.status = item.status;
      const values = [
        state,
        stackedCell(item.name || item.guid, item.guid, true),
        stackedCell(item.author),
        stackedCell(item.source, categories[item.category] || item.category),
        stackedCell(item.relative, item.destination ? `去向 · ${item.destination}` : item.reason),
      ];
      if (author) return values;
      const box = input("checkbox");
      box.disabled = item.status !== "unreferenced";
      box.checked = checked.has(item.id);
      box.setAttribute("aria-label", `选择 ${item.name}`);
      box.addEventListener("change", () => {
        if (box.checked) checked.add(item.id); else checked.delete(item.id);
        updateApply();
      });
      return [box, ...values];
    }

    function render() {
      updateApply();
      if (!plan) return;
      const visible = visibleItems();
      if (unusedView) unusedView.selectAll.disabled = !visible.some((item) => item.status === "unreferenced");
      paged(results, pagination, visible, (items) => {
        selectPlanRow();
        if (!items.length) return dom("p", "没有符合当前条件的 Mod。", "mod-hint mod-plan-empty");
        const holder = dataTable(columns.map(([,label]) => label), items.map(planRow), (index) => selectPlanRow(items[index]));
        holder.classList.add("mod-plan-frame");
        const grid = holder.firstElementChild;
        grid.setAttribute("aria-label", author ? "Mod 整理预览" : "未引用 Mod 扫描结果");
        const colgroup = dom("colgroup");
        for (const [key] of columns) colgroup.append(dom("col", undefined, `mod-plan-col-${key}`));
        grid.prepend(colgroup);
        return holder;
      });
    }

    function option(label, key) {
      const wrap = dom("label");
      const box = input("checkbox");
      box.dataset.rule = key;
      box.checked = rules[key];
      box.addEventListener("change", () => { rules[key] = box.checked; invalidate(); });
      wrap.append(box, dom("span", label));
      return wrap;
    }
    controls.append(option(author ? t["author_organize.protect_sideloader"] : "保护 Sideloader Modpack 目录", "sideloader"));
    if (author) controls.append(option(t["author_organize.protect_compatibility"], "compatibility"));
    const configured = sources.filter((s) => s.root);
    const src = selectBox([["all", "全部来源"], ...configured.map((s) => [s.key, s.label])], "保护规则的来源");
    const advanced = dom("details");
    const ruleTitle = dom("summary");
    const ruleHint = dom("p", "", "mod-hint");
    const rulePath = input("text", "例如 私人收藏/服装");
    rulePath.setAttribute("aria-label", "要保护的相对路径");
    const ruleList = dom("div", undefined, "mod-dialog-toolbar mod-protected-list");
    const ruleBar = dom("div", undefined, "mod-dialog-toolbar mod-protected-tools");
    const feedback = dom("p", "", "mod-hint mod-rule-feedback");
    feedback.setAttribute("role", "status");
    const normalizePath = (path) => path.trim().replace(/[\\/]+/g, "/").replace(/\/$/, "");
    const showRules = (message = "") => {
      feedback.textContent = message;
      ruleTitle.textContent = (author ? "保护文件夹" : "保护文件夹与扫描设置") +
        (rules.protected.length ? "（" + rules.protected.length + "）" : "");
      ruleHint.textContent = folderMode
        ? "所选文件夹内，受保护的目录及子目录会跳过。本次修改不影响全局设置。"
        : "受保护的目录及子目录会跳过。选择文件夹会自动识别来源，也可手动输入相对路径。" +
          (author ? "刷新预览时保存规则。" : "开始扫描时保存规则。");
      ruleList.replaceChildren(...rules.protected.map((rule, index) => {
        const source = sources.find((s) => s.key === rule.source_key);
        const label = source?.label || (rule.game && rule.game !== "both" ? rule.game.toUpperCase() :
          folderMode ? "当前文件夹" : "全部来源");
        const text = label + " · " + rule.path;
        const remove = button(text + " ×", () => {
          rules.protected.splice(index, 1);
          showRules("已移除保护，文件保留在原位置。");
          invalidate();
        });
        remove.title = "移除保护 · " + text;
        remove.setAttribute("aria-label", remove.title);
        return remove;
      }));
    };
    const addProtection = (value, key) => {
      const path = normalizePath(value);
      if (!path || path.startsWith("/") || path.includes(":") || path.split("/").some((part) => part === "." || part === "..")) {
        feedback.textContent = "请填写来源内的相对路径，例如 私人收藏/服装，或直接选择文件夹。";
        rulePath.focus();
        return;
      }
      if (rules.protected.some((rule) => normalizePath(rule.path).toLowerCase() === path.toLowerCase() &&
        (rule.source_key || "all") === key && (!rule.game || rule.game === "both"))) {
        feedback.textContent = "这个路径已在保护列表中。";
        return;
      }
      rules.protected.push({source_key:key, path});
      rulePath.value = "";
      showRules(author ? "已添加保护，请刷新预览查看结果。" : "已添加保护，请开始扫描查看结果。");
      invalidate();
    };
    const pickProtection = button("选择并保护文件夹", () => run(async () => {
      if (folderMode && !folder) {
        feedback.textContent = "请先在上方选择要整理的文件夹。";
        return;
      }
      const picked = await api.ModRepositoryChooseFolder();
      if (!picked) return;
      const path = normalizePath(picked);
      const candidates = folderMode ? [{key:"all",root:folder}] :
        configured.filter((s) => src.value === "all" || src.value === s.key);
      const match = candidates.filter((s) => path.toLowerCase().startsWith(normalizePath(s.root).toLowerCase() + "/"))
        .sort((a,b) => b.root.length - a.root.length)[0];
      if (!match) {
        feedback.textContent = folderMode ? "请选择整理范围内的子文件夹。" : "请选择对应 Mod 来源目录内的子文件夹。";
        return;
      }
      addProtection(path.slice(normalizePath(match.root).length + 1), match.key);
    }));
    ruleBar.append(src, pickProtection, rulePath, button("添加保护", () => addProtection(rulePath.value, src.value)));
    rulePath.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.isComposing) {
        event.preventDefault();
        addProtection(rulePath.value, src.value);
      }
    });
    if (author) ruleBar.append(button("导入未引用归档保护规则", () => run(async () => {
      const count = rules.protected.length;
      rules.protected = await api.ModRepositoryImportArchiveRules(rules.protected);
      showRules("已新增 " + (rules.protected.length - count) + " 条保护规则。");
      if (count !== rules.protected.length) invalidate();
    })));
    showRules();
    search.addEventListener("input", render);
    toolbar.classList.add("mod-plan-toolbar");
    toolbar.append(search, details, reveal);
    advanced.append(ruleTitle, ruleHint, ruleBar, ruleList, feedback);
    const roots = dom("details");
    roots.append(dom("summary", "查看来源目录"), dom("p", sources.filter((s) => s.root).map((s) => `${s.label}：${s.root}`).join("\n") || "尚未配置来源目录。", "mod-dialog-footer-text"));
    const settings = dom("div", undefined, "mod-plan-settings");
    settings.append(controls, roots, advanced);
    const main = dom("div", undefined, "mod-plan-main");
    const tools = dom("div", undefined, "mod-plan-tools");
    tools.append(summary, toolbar);
    const footer = [pagination, apply];
    if (!author) {
      const limits = await api.ModRepositoryWorkerLimits();
      rules.cardTypes ||= ["character","coordinate","scene"];
      const cardTypes = [["character","角色卡"],["coordinate","服装卡"],["scene","场景卡"]];
      const scope = dom("span", "", "mod-hint mod-unused-scope");
      const updateScope = () => {
        const labels = cardTypes.filter(([type]) => rules.cardTypes.includes(type)).map(([,label]) => label);
        if (extra.length) labels.push(`${planCount.format(extra.length)} 个附加目录`);
        scope.textContent = labels.join(" · ");
      };
      for (const [type,label] of cardTypes) {
        const checkbox=input("checkbox");
        checkbox.checked=rules.cardTypes.includes(type);
        checkbox.addEventListener("change", () => {
          if (checkbox.checked) rules.cardTypes.push(type);
          else if (rules.cardTypes.length>1) rules.cardTypes=rules.cardTypes.filter((entry) => entry!==type);
          else {checkbox.checked=true;return;}
          updateScope();
          invalidate();
        });
        const labelNode=dom("label");
        labelNode.append(checkbox,dom("span",label));
        controls.append(labelNode);
      }
      const workers = dom("div", undefined, "mod-dialog-toolbar");
      for (const [index,key,label] of [[0,"workers","普通卡并发数"],[1,"sceneWorkers","场景卡并发数"]]) {
        const labelNode=dom("label",label);
        const available=Array.from({length:limits[index]},(_,i)=>[String(i+1),String(i+1)]);
        const select=selectBox(available,label);
        select.value=String(rules[key]);
        select.addEventListener("change",()=>{rules[key]=Number(select.value);invalidate();});
        labelNode.append(select);
        workers.append(labelNode);
      }
      advanced.append(workers);
      const extraBar = dom("div", undefined, "mod-dialog-toolbar mod-unused-folders");
      const extraRoots = dom("div", undefined, "mod-dialog-toolbar mod-unused-added");
      const game = selectBox([["both","KK / KKS"],["kk","KK"],["kks","KKS"]], "附加卡片目录的游戏");
      const renderRoots = () => {
        extraRoots.replaceChildren(...extra.map((entry, index) => {
          const remove = button(`${entry.path} ×`, () => { extra.splice(index, 1); renderRoots(); invalidate(); });
          remove.title = entry.path;
          remove.setAttribute("aria-label", `移除卡片目录 ${entry.path}`);
          return remove;
        }));
        extraRoots.hidden = !extra.length;
        updateScope();
      };
      extraBar.append(dom("span", "附加卡片目录", "mod-hint"), game, button("添加卡片目录", () => run(async () => {
        const path = await api.ModRepositoryChooseFolder();
        if (path) { extra.push({path, game:game.value}); renderRoots(); invalidate(); }
      })), extraRoots);
      renderRoots();
      const selectAll = button("全选可归档结果", () => {
        for (const item of visibleItems()) if (item.status === "unreferenced") checked.add(item.id);
        render();
      });
      const clear = button("清除选择", () => { checked.clear(); render(); });
      const selected = dom("span", "", "mod-hint");
      selected.setAttribute("role", "status");
      const selection = dom("div", undefined, "mod-unused-selection");
      selection.append(selected, selectAll, clear);
      const setup = dom("details", undefined, "mod-unused-options");
      setup.open = true;
      const setupHeading = dom("summary");
      setupHeading.append(dom("strong", "扫描范围"), scope);
      setup.append(setupHeading, settings, extraBar);
      const setupPanel = dom("section", undefined, "mod-unused-setup");
      setupPanel.append(setup, scan);
      const empty = dom("div", undefined, "mod-unused-pending");
      pending.className = "";
      empty.append(pending, dom("p", "选择卡片范围后开始扫描。结果会按引用状态分组，勾选未发现引用的 Mod 后即可归档。", "mod-hint"));
      const resultPanel = dom("section", undefined, "mod-unused-results");
      resultPanel.append(dom("h3", "扫描结果"), tools, unavailable, notes, results);
      unusedView = {setup, results:resultPanel, selection, selected, selectAll, clear, empty};
      footer.splice(1, 0, selection);
      main.append(setupPanel, empty, resultPanel);
    } else {
      const scope = dom("section", undefined, "mod-author-scope");
      const row = dom("div", undefined, "mod-dialog-toolbar");
      const modes = dom("div", undefined, "mod-filter-tabs");
      modes.setAttribute("role", "group");
      modes.setAttribute("aria-label", "整理范围");
      const single = button("指定文件夹", () => setScope(true));
      const all = button("全部已索引来源", () => setScope(false));
      all.disabled = !sources.some((source) => source.root && source.valid);
      if (all.disabled) all.title = "请先建立全局索引";
      modes.append(single, all);
      const path = dom("strong", "", "mod-author-path");
      const hint = dom("p", "", "mod-hint");
      const choose = button("选择文件夹", () => run(async () => {
        const picked = await api.ModRepositoryChooseFolder();
        if (!picked) return;
        folder = picked;
        setScope(true);
      }), true);
      const open = button("打开文件夹", () => run(() => api.ShareOpenFolder(folder)));
      const clean = button("清理空文件夹", () => run(() => previewEmptyFolders(folderMode ? folder : "",rules)));
      showOutput = button("打开目标目录", () => run(() => api.ShareOpenFolder(outputRoot)));
      function setScope(singleFolder) {
        folderMode = singleFolder;
        rules = folderMode ? folderRules : globalRules;
        for (const box of controls.querySelectorAll("[data-rule]")) box.checked = rules[box.dataset.rule];
        src.hidden = folderMode;
        src.value = "all";
        rulePath.value = "";
        showRules();
        single.setAttribute("aria-pressed", String(folderMode));
        all.setAttribute("aria-pressed", String(!folderMode));
        choose.hidden = !folderMode;
        choose.textContent = folder ? "更换文件夹" : "选择文件夹";
        open.hidden = path.hidden = !folderMode || !folder;
        showOutput.hidden = true;
        outputRoot = "";
        path.textContent = folder;
        roots.hidden = folderMode;
        scan.hidden = folderMode && !folder;
        clean.hidden = scan.hidden;
        hint.textContent = folderMode
          ? "只扫描所选文件夹及子目录。文件会归入所属游戏 Mods 或仓库根目录下对应的 Sideloader Modpack。独立文件夹则在原目录内整理。"
          : "按全局索引预览，分别整理到各来源下对应的 Sideloader Modpack。优先使用匹配的官方清单路径。";
        status = "all";
        search.value = "";
        invalidate();
        if (!scan.hidden) scan.click();
      }
      row.append(dom("strong", "整理范围"), modes, choose, open, showOutput, scan, clean);
      scope.append(row, path, hint);
      main.append(scope, settings, tools, unavailable, pending, notes, results);
      setScope(true);
    }
    invalidate();
    const content = [manageNavigation(kind), main];
    if (revision !== planTabsRevision || !workspace(ticket, "整理与归档", content, footer)) return;
    planTabs.set(kind, {content, footer, invalidate});
  }

  actions.author = () => configurePlan("author");
  actions.unused = () => configurePlan("unused");
})();
