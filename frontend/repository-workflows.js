(() => {
  const { el, dom, api, words, button, dialog, closeButton, confirm, run, during, resultNotice, dataTable, paged, browse, actions, askWorker } = window.modRepositoryUI;
  const stateName = {ok:"正常",warning:"存在兼容性警告",critical:"存在严重问题",unavailable:"不可用"};
  const issueName = {scan_unavailable:"无法判断",suspicious_path:"路径异常",invalid_zipmod:"索引/manifest 异常",game_mismatch:"游戏标记不匹配",mixed_content:"内容类型混合",studio_csv_invalid:"Studio CSV 格式异常",duplicate_guid:"重复 GUID"};
  const itemState = {movable:"可整理",unreferenced:"未发现引用",referenced:"已发现引用",protected:"受保护",unknown:"无法判断",index_error:"索引异常"};
  const categories = {Characters:"角色",Maps:"地图",Studio:"场景",Animations:"动画 / 姿势",Shaders:"Shader",protected:"受保护",mixed:"混合资源",unknown:"未知"};
  const archiveState = {complete:"已归档",partial:"部分归档",cancelled:"已取消",restored:"已恢复",restore_partial:"部分恢复",restore_cancelled:"恢复已取消",pending:"未完成"};
  const date = new Intl.DateTimeFormat("zh-CN", { dateStyle:"short", timeStyle:"medium" });
  const close = () => closeButton("mod-dialog");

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

  async function compareUnity(files,signal) {
    const records = await api.ModRepositoryFingerprints(files);
    try {
      for (const file of records) {
        if (file.error) continue;
        const results = (file.entries || []).map((entry)=>[entry.name,entry.kind,entry.digest]);
        let objects = 0;
        try {
          for (const entry of file.bundles || []) {
            if (!entry.url) throw new Error("资源包超过分析上限");
            const worker = new Worker("vendor/modthumb/worker.js", {type:"module"});
            try {
              const timeout = 30_000 + Math.ceil(entry.size/(8*1024*1024))*1000;
              const result = await askWorker(worker,{url:entry.url,size:entry.size,mode:"fingerprint"},timeout,signal);
              if (!result?.digest) throw new Error(result?.error || `无法解析 ${entry.name}`);
              results.push([entry.name,"unity",result.digest]);
              objects += result.objects;
            } finally {worker.terminate();}
          }
          results.sort((a,b) => JSON.stringify(a).localeCompare(JSON.stringify(b)));
          const digest = await crypto.subtle.digest("SHA-256",new TextEncoder().encode(JSON.stringify(results)));
          file.logical = Array.from(new Uint8Array(digest),(value) => value.toString(16).padStart(2,"0")).join("");
          file.deep = file.logical;
          file.objects = objects;
          file.deepEntries=results;
        } catch (error) {
          if (signal.aborted) throw signal.reason;
          file.deepError = String(error?.message || error);
        }
      }
      if (records.length===2&&records.every((record)=>record.logical)) {
        await api.ModRepositorySaveDeepComparison(files,records.map((record)=>({digest:record.logical,size:record.size,stamp:record.stamp,objects:record.objects,total:record.uncompressed})));
      }
      return records;
    } finally { await api.ModRepositoryFinishDeepComparison(); }
  }

  function renderDuplicateGroups(container, groups, preferred) {
    if (!groups.length) {
      container.replaceChildren(dom("p", "暂无重复 GUID。", "mod-hint"));
      return;
    }
    const chooser = selectBox(groups.map((group,index) => [String(index), `${group.source} · ${group.guid}（${group.files.length} 个候选）`]),"重复组");
    if (preferred) {
      const index=groups.findIndex((group)=>group.guid===preferred.guid&&group.source===preferred.source);
      if (index>=0) chooser.value=String(index);
    }
    const groupRow = dom("label", "重复组：", "mod-dialog-toolbar");
    groupRow.append(chooser);
    const comparison = transparentBlock();
    container.replaceChildren(groupRow,comparison);
    const showGroup = () => {
      const position=Number(chooser.value);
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
        const candidate=dom("pre","","mod-candidate");
        panes.push(candidate);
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
            if (!useAdvice) return api.ModRepositoryArchiveDuplicate(group.guid,chosen.path);
            if (deepMatch) return api.ModRepositoryArchiveDeepMatch(group.guid,...pair,...deepMatch,chosen.path);
            return api.ModRepositoryArchiveRecommended(group.guid,...pair,chosen.path);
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
      const next=button("下一个重复组",()=>{chooser.selectedIndex=position+1;showGroup();});
      next.disabled=position+1>=groups.length;
      const describe=(file,result={},list=[])=>{
        const total=file.uncompressed||0;
        const lines=[`Mod 名称：${file.name || "-"}`,`版本：${file.version || "-"}`,`作者：${file.author || "-"}`,`GUID：${group.guid}`,
          `SHA256：${result.sha256||file.sha256||"未记录"}`,`压缩包大小：${humanModBytes(file.size)}`,`解压后大小：${total?humanModBytes(total):"-"}`,
          `压缩率：${total?(file.size/total*100).toFixed(1)+"%":"-"}`,`目标游戏：${file.game||"-"}`,`内容类型：${file.flags?.join(", ")||"-"}`,
          `相对路径：${file.relative||"-"}`,`完整路径：${file.path}`];
        if (result.zip) lines.push(`ZIP 内容指纹：${result.zip}`);
        if (result.deep || result.unity) lines.push(`Unity 对象：${result.objects} 个`,`内容指纹：${result.deep || result.unity}`);
        if (result.deepError || result.error) lines.push(result.deepError || result.error);
        if (list?.length) lines.push("",...list);
        return lines.join("\n");
      };
      function paint(results=[]) {
        const lists=[advice.leftList,advice.rightList];
        for (const [index,file] of files().entries()) panes[index].textContent=describe(file,results[index],lists[index]);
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
        const value=await api.ModRepositoryRecommend(...pair);
        if (id!==revision || !columns.isConnected) return;
        advice=value;
        paint();
        const reason={identical_contents:"ZIP 条目一致",older_chalist_subset:"旧版本的 ChaList 条目被新版本包含",same_chalist_content_differs:"ChaList 相同，ZIP 内容有差异",different_chalist:"ChaList 条目有差异",content_unavailable:"无法读取候选内容",deep_logically_identical:"已缓存的深度指纹一致",deep_fingerprint_differs:"已缓存的深度指纹有差异"};
        const text=reason[value.reason]||"证据不足";
        recommendation.textContent=value.side?`${text}。建议归档${value.side==="left"?"左侧":"右侧"} Mod。`:`${text}，请手动核对。`;
        advised.disabled=!value.side;
      }
      const deep=button("深度分析",()=>run(async()=>{
        const id=revision;
        const result=await during("重复 Mod 深度分析",(signal)=>compareUnity(files(),signal));
        if (!result||id!==revision||!columns.isConnected) return;
        paint(result);
        if (result.every((entry)=>entry.logical)) {
          const counts=deepEntrySummary(result[0].deepEntries,result[1].deepEntries);
          if (result[0].logical!==result[1].logical) {
            advice={leftList:advice.leftList,rightList:advice.rightList};
            deepMatch=undefined;
            advised.disabled=true;
            recommendation.textContent=`深度指纹有差异，请手动核对。${counts}`;
          } else {
            const [left,right]=result;
            advice.side=left.size>right.size||left.size===right.size&&left.uncompressed>right.uncompressed?"left":"right";
            deepMatch=result.map((record)=>({digest:record.logical,size:record.size,stamp:record.stamp,objects:record.objects,total:record.uncompressed}));
            advised.disabled=false;
            recommendation.textContent=`深度指纹一致。建议归档${advice.side==="left"?"左侧":"右侧"} Mod。${counts}`;
          }
        }
      }));
      for (const select of selectors) select.addEventListener("change",()=>run(refreshAdvice));
      actionsRow.append(deep,button("打开左侧位置",()=>run(()=>api.ModRepositoryRevealFromSource(files()[0].source,files()[0].path))),leftArchive,next,rightArchive,button("打开右侧位置",()=>run(()=>api.ModRepositoryRevealFromSource(files()[1].source,files()[1].path))),button("重复 Mod 归档历史",()=>run(()=>history(true))),advised);
      comparison.replaceChildren(columns,recommendation,actionsRow);
      run(refreshAdvice);
    };
    chooser.addEventListener("change",showGroup);
    showGroup();
  }

  function humanModBytes(value) {
    if (!value) return "0 B";
    const unit=Math.min(3,Math.floor(Math.log(value)/Math.log(1024)));
    return `${(value/1024**unit).toFixed(unit?2:0)} ${["B","KB","MB","GB"][unit]}`;
  }

  function deepEntrySummary(left,right) {
    const a=new Map(left.map(([name,kind,digest])=>[name,`${kind}:${digest}`]));
    const b=new Map(right.map(([name,kind,digest])=>[name,`${kind}:${digest}`]));
    let same=0,diff=0,onlyLeft=0,onlyRight=0;
    for (const [name,value] of a) {
      if (!b.has(name)) onlyLeft++;
      else if (b.get(name)===value) same++;
      else diff++;
    }
    for (const name of b.keys()) if (!a.has(name)) onlyRight++;
    return ` 条目一致 ${same}，差异 ${diff}，左侧独有 ${onlyLeft}，右侧独有 ${onlyRight}。`;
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
    const result = await api.ModRepositoryReview();
    const t=await words;
    const reports = result.reports;
    const summary = reports.map((s) => [s.source_label, s.game.toUpperCase(), stateName[s.status] || s.status, s.valid_mods, s.severe_count, s.warning_count, s.duplicate_guid_count, s.root]);
    const counts = {kk: 0, kks: 0, repository: 0, critical: 0, warning: 0};
    for (const source of reports) {
      const game = source.source_key === "kk_mods" ? "kk" : source.source_key === "kks_mods" ? "kks" : source.game;
      counts[game === "kk" || game === "kks" ? game : "repository"] += source.valid_mods;
      for (const issue of source.issues || []) {
        if (issue.severity === "critical" || issue.severity === "warning") counts[issue.severity]++;
      }
    }
    const tabs = dom("div", undefined, "mod-dialog-tabs");
    const contents = transparentBlock();
    let issuePanel;
    const show = (index) => {
      for (const [i, tab] of Array.from(tabs.children).entries()) tab.setAttribute("aria-selected", String(i === index));
      if (index === 0) contents.replaceChildren(dataTable(["来源", "游戏", "状态", "有效 Mod", "严重问题", "警告", "重复 GUID", "完整路径"], summary));
      if (index === 1) {
        issuePanel ??= compatibilityIssues(reports);
        contents.replaceChildren(issuePanel);
      }
      if (index === 2) renderDuplicateGroups(contents,result.duplicates || [],group);
    };
    for (const [index, title] of ["索引来源", "问题 Mod", "重复 GUID 对比"].entries()) {
      const tab = dom("button", title);
      tab.type = "button";
      tab.addEventListener("click", () => show(index));
      tabs.append(tab);
    }
    const help=button("?",()=>dialog("mod-notice",t["compatibility_review.help_title"],[dom("p",t["compatibility_review.help_intro"]),dom("pre",t["compatibility_review.help_body"])],[closeButton("mod-notice","知道了")],"help"));
    help.setAttribute("aria-label",t["compatibility_review.help_button_tooltip"]);
    help.title = t["compatibility_review.help_button_tooltip"];
    const overview = dom("div", undefined, "mod-review-overview");
    const countText = "索引 Mod：共 " + (counts.kk + counts.kks + counts.repository) + " · KK：" + counts.kk + " · KKS：" + counts.kks + " · 仓库：" + counts.repository;
    const issueText = "严重问题：" + counts.critical + " · 警告：" + counts.warning + " · 重复 GUID 组：" + result.duplicates.length;
    overview.append(dom("p", countText + "\n" + issueText, "mod-hint"), help);
    dialog("mod-dialog", "全局索引状态与 Mod 兼容性体检", [
      overview, dom("p", "以下内容来自全局索引缓存，只用于查看问题，不会删除或移动 Mod。", "mod-hint"), tabs, contents,
    ], [close()], "review");
    show(tabIndex);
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

  async function history(duplicate = false) {
    const batches = await (duplicate ? api.ModRepositoryDuplicateHistory() : api.ModRepositoryHistory());
    let selected;
    const restore = button("恢复选中批次", () => {
      if (!selected) return;
      el("mod-notice").close();
      confirm("恢复归档批次", `将批次 ${selected.batch_id} 的 Mod 恢复到原位置？`, async () => {
        const result = await during("恢复归档批次", () => duplicate ? api.ModRepositoryRestoreDuplicate(selected.batch_id) : api.ModRepositoryRestore(selected.batch_id));
        await browse();
        resultNotice("恢复归档批次", result, (r) => `已恢复 ${r.count} 个 Mod。`);
      }, "恢复");
    }, true);
    restore.disabled = true;
    const values = batches.map((batch) => [batch.batch_id,archiveState[batch.status] || batch.status,date.format(new Date(batch.created_at * 1000)),batch.items?.length || 0,batch.manifest_path]);
    const table = dataTable(["批次", "状态", "创建时间", "文件数量", "归档清单"], values, (index) => {
      selected = batches[index];
      restore.disabled = !selected.items?.some((item) => ["archived", "restore_failed", "restore_conflict", "pending"].includes(item.status));
    });
    dialog("mod-notice", duplicate ? "重复 Mod 归档历史" : "未引用 Mod 归档历史", [table], [restore, closeButton("mod-notice")], "wide");
  }

  async function configurePlan(kind) {
    const t = await words;
    const author = kind === "author";
    const title = author ? t["author_organize.title"] : "扫描未引用 Mod";
    const sources = await api.ModRepositorySources();
    const rules = await api.ModRepositoryRules(kind);
    rules.protected ||= [];
    const extra = [];
    const checked = new Set();
    const controls = dom("div", undefined, "mod-dialog-toolbar");
    const toolbar = dom("div", undefined, "mod-dialog-toolbar");
    const summary = dom("p", "", "mod-hint");
    const notes = dom("p", "", "mod-hint mod-dialog-footer-text");
    const filter = selectBox(Object.entries({all:"全部状态",...itemState}), "状态筛选");
    const search = input("search", "搜索 Mod 名称、GUID、作者或路径");
    const results = transparentBlock();
    const cells = ["状态", "来源", "Mod 名称", "GUID", "作者", "资源类别", "相对路径", "目标路径 / 说明"];
    if (!author) cells.unshift("选择");
    let plan;
    let selectedRow;

    const scan = button(author ? t["author_organize.refresh_preview"] : "开始扫描", () => run(async () => {
      invalidate();
      plan = await during(title, () => api.ModRepositoryPlan(kind, rules, extra));
      if (!plan) return;
      summary.textContent = Object.entries(plan.counts).map(([key, n]) => `${itemState[key] || key} ${n}`).join(" · ");
      notes.textContent = (plan.warnings || []).slice(0, 6).join("\n");
      render();
    }));
    const apply = button(author ? t["author_organize.start"] : "归档选中 Mod", () => {
      if (!plan) return;
      const amount = author ? plan.counts.movable : checked.size;
      confirm(title, `即将${author ? "整理" : "归档"} ${amount} 个 Mod。确认后会移动文件。${author ? "目标目录已有完全相同的文件时，原重复件会送入回收站。" : ""}`, async () => {
        const result = await during(title, () => api.ModRepositoryApply(plan.id, [...checked]));
        invalidate();
        await browse();
        resultNotice(title, result, (r) => `已处理 ${r.count} 个 Mod。${r.recycled ? `已将 ${r.recycled} 个重复件送入回收站。` : ""}`);
      }, author ? "开始整理" : "归档");
    }, true);
    const reveal = button("在文件夹中显示", () => run(async () => {
      if (selectedRow) await api.ModRepositoryRevealFromSource(selectedRow.sourceKey, selectedRow.path);
    }));
    reveal.disabled = true;

    function invalidate() {
      plan = undefined;
      selectedRow = undefined;
      checked.clear();
      apply.disabled = true;
      reveal.disabled = true;
      summary.textContent = author ? t["author_organize.preview_pending"] : "等待扫描";
      notes.textContent = "";
      results.replaceChildren(dataTable(cells, []));
    }

    function visibleItems() {
      const needle = search.value.trim().toLowerCase();
      return (plan?.items || []).filter((item) => (filter.value === "all" || filter.value === item.status) && (!needle || [item.name,item.author,item.guid,item.relative].join(" ").toLowerCase().includes(needle)));
    }

    function render() {
      apply.disabled = !plan || (author ? !plan.counts.movable : !checked.size);
      paged(results, visibleItems(), (items) => dataTable(cells, items.map((item) => {
        const values = [itemState[item.status],item.source,item.name,item.guid,item.author,categories[item.category],item.relative,item.destination || item.reason];
        if (author) return values;
        const box = input("checkbox");
        box.disabled = item.status !== "unreferenced";
        box.checked = checked.has(item.id);
        box.setAttribute("aria-label", `选择 ${item.name}`);
        box.addEventListener("change", () => {
          if (box.checked) checked.add(item.id); else checked.delete(item.id);
          apply.disabled = !checked.size;
        });
        return [box, ...values];
      }), (index) => { selectedRow = items[index]; reveal.disabled = false; }));
    }

    function option(label, key) {
      const wrap = dom("label");
      const box = input("checkbox");
      box.checked = rules[key];
      box.addEventListener("change", () => { rules[key] = box.checked; invalidate(); });
      wrap.append(box, dom("span", label));
      return wrap;
    }
    controls.append(option(author ? t["author_organize.protect_sideloader"] : "保护 Sideloader Modpack 目录", "sideloader"));
    if (author) controls.append(option(t["author_organize.protect_compatibility"], "compatibility"));
    const src = selectBox([["all", "全部来源"], ...sources.filter((s) => s.root).map((s) => [s.key, s.label])], "保护规则的来源");
    const rulePath = input("text", "来源目录中的相对路径");
    const ruleList = dom("div", undefined, "mod-dialog-toolbar");
    const ruleBar = dom("div", undefined, "mod-dialog-toolbar");
    const showRules = () => ruleList.replaceChildren(...rules.protected.map((rule, index) => button(`${rule.path} ×`, () => {
      rules.protected.splice(index, 1);
      showRules();
      invalidate();
    })));
    ruleBar.append(src, rulePath, button("浏览目录", () => run(async () => {
      const source = sources.find((s) => s.key === src.value);
      if (!source) throw new Error("请先选择来源");
      const path = await api.ModRepositoryChooseFolder();
      if (!path) return;
      const root = source.root.replace(/[\\/]+$/, "");
      if (!path.toLowerCase().startsWith(`${root.toLowerCase()}\\`)) throw new Error("目录必须在所选来源内");
      rulePath.value = path.slice(root.length + 1);
    })), button("新增 / 更新规则", () => {
      const path = rulePath.value.trim();
      if (!path) return;
      if (!rules.protected.some((rule) => rule.path === path && rule.source_key === src.value)) rules.protected.push({source_key:src.value, path});
      rulePath.value = "";
      showRules();
      invalidate();
    }));
    if (author) ruleBar.append(button(t["author_organize.import_archive"], () => run(async () => {
      rules.protected = await api.ModRepositoryImportArchiveRules(rules.protected);
      showRules();
      invalidate();
    })));
    showRules();
    filter.addEventListener("change", render);
    search.addEventListener("input", render);
    toolbar.append(filter, search, reveal);
    const extraBar = dom("div", undefined, "mod-dialog-toolbar");
    if (!author) {
      const limits = await api.ModRepositoryWorkerLimits();
      rules.cardTypes ||= ["character","coordinate","scene"];
      for (const [type,label] of [["character","角色卡"],["coordinate","服装卡"],["scene","场景卡"]]) {
        const checkbox=input("checkbox");
        checkbox.checked=rules.cardTypes.includes(type);
        checkbox.addEventListener("change", () => {
          if (checkbox.checked) rules.cardTypes.push(type);
          else if (rules.cardTypes.length>1) rules.cardTypes=rules.cardTypes.filter((entry) => entry!==type);
          else {checkbox.checked=true;return;}
          invalidate();
        });
        const labelNode=dom("label");
        labelNode.append(checkbox,dom("span",label));
        controls.append(labelNode);
      }
      for (const [index,key,label] of [[0,"workers","普通卡并发数"],[1,"sceneWorkers","场景卡并发数"]]) {
        const labelNode=dom("label",label);
        const available=Array.from({length:limits[index]},(_,i)=>[String(i+1),String(i+1)]);
        const select=selectBox(available,label);
        select.value=String(rules[key]);
        select.addEventListener("change",()=>{rules[key]=Number(select.value);invalidate();});
        labelNode.append(select);
        extraBar.append(labelNode);
      }
      const roots = dom("div", undefined, "mod-dialog-toolbar");
      const game = selectBox([["both","KK / KKS"],["kk","KK"],["kks","KKS"]], "附加卡片目录的游戏");
      const renderRoots = () => roots.replaceChildren(...extra.map((entry, index) => button(`${entry.path} ×`, () => { extra.splice(index, 1); renderRoots(); invalidate(); })));
      extraBar.append(game, button("添加卡片目录", () => run(async () => {
        const path = await api.ModRepositoryChooseFolder();
        if (path) { extra.push({path, game:game.value}); renderRoots(); invalidate(); }
      })), roots, button("归档历史", () => run(history)));
      toolbar.append(button("全选筛选结果", () => {
        for (const item of visibleItems()) if (item.status === "unreferenced") checked.add(item.id);
        render();
      }), button("清除选择", () => { checked.clear(); render(); }));
    }
    invalidate();
    dialog("mod-dialog", title, [dom("p", sources.filter((s) => s.root).map((s) => `${s.label}：${s.root}`).join("\n"), "mod-dialog-footer-text"), controls, ruleBar, ruleList, extraBar, toolbar, summary, notes, results], [scan, apply, close()]);
    if (author) scan.click();
  }

  actions.author = () => configurePlan("author");
  actions.unused = () => configurePlan("unused");
})();
