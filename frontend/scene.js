(() => {
  const get = id => document.getElementById(id);
  const page = get("scenes-page");
  const api = window.onionDesktopApp;
  const choose = get("scene-choose");
  const analyze = get("scene-analyze");
  const picker = get("scene-file");
  const cover = get("scene-image");
  const dropzone = get("scene-dropzone");
  const expand = get("scene-expand");
  const feedback = get("scene-feedback");
  const progressRow = get("scene-progress-row");
  const progress = get("scene-progress");
  const progressLabel = get("scene-progress-label");
  const extractDialog = get("scene-extract-dialog");
  const tabs = [...page.querySelectorAll('[role="tab"]')];
  const svg = {
    scene: '<path d="M3 10h18v10H3zM3 10 2 5l17-4 1 5-17 4m3-6 3 4m4-6 3 4M3 14h18"/>',
    scan: '<path d="M8 3H4a1 1 0 0 0-1 1v4m13-5h4a1 1 0 0 1 1 1v4m0 8v4a1 1 0 0 1-1 1h-4M3 16v4a1 1 0 0 0 1 1h4M3 12h18"/>',
    folder: '<path d="M3 20h16l3-10H7l-4 10V5h7l3 3h6v2"/>',
    layers: '<path d="m12 3 9 5-9 5-9-5 9-5zm-9 9 9 5 9-5m-18 4 9 5 9-5"/>',
    image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.4"/><path d="m21 15-5-5L5 21"/>',
    expand: '<path d="M9 4H4v5m11-5h5v5m0 6v5h-5M4 15v5h5"/>',
    upload: '<path d="M6 16H4v5h16v-5h-2M8 8l4-4 4 4m-4-4v12"/>',
    timeline: '<path d="M3 5v14h18M7 14l3-4 4 2 5-6"/><circle cx="19" cy="6" r="1"/>',
    people: '<circle cx="9" cy="8" r="3"/><path d="M3 20v-2a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v2m1-15a3 3 0 0 1 0 6m1 3a4 4 0 0 1 4 4v2"/>',
    report: '<path d="M6 3h8l4 4v14H6zM14 3v5h4M9 12h6m-6 4h6"/>',
    right: '<path d="m9 6 6 6-6 6"/>',
    box: '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9L12 3zm-8 4.5 8 4.5 8-4.5M12 12v9"/>',
    camera: '<rect x="3" y="6" width="13" height="12" rx="2"/><path d="m16 10 5-3v10l-5-3"/>',
    light: '<path d="M9 18h6m-5 3h4M9 15c0-2-3-2.5-3-6a6 6 0 1 1 12 0c0 3.5-3 4-3 6"/>',
    download: '<path d="M5 16v4h14v-4m-7-13v12m-4-4 4 4 4-4"/>',
    copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3"/>'
  };
  const icon = name => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + svg[name] + '</svg>';
  const symbol = name => '<span aria-hidden="true" data-scene-icon="' + name + '">' + icon(name) + '</span>';
  page.querySelectorAll("[data-scene-icon]").forEach(element => {
    element.setAttribute("aria-hidden", "true");
    element.innerHTML = icon(element.dataset.sceneIcon);
  });
  const text = value => window.onionModuleText?.(value) || value;
  const escape = value => String(value).replace(/[&<>"']/g, char => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[char]);
  const details = () => result?.details;
  const characters = () => details()?.characters || [];
  const pageSize = 40;
  let source, result, pendingBrowser, pendingExtraction;
  let busy = false;
  let checked = new Set();
  let activeCharacter = 0;
  let characterPage = 0;

  function notify(message = "", kind = "") {
    feedback.textContent = message;
    feedback.dataset.kind = kind;
    feedback.hidden = !message;
  }

  function showDialog(title, message) {
    const dialog = get("scene-dialog");
    if (page.hidden || dialog.open) return;
    get("scene-dialog-title").textContent = title;
    get("scene-dialog-note").textContent = message;
    dialog.showModal();
  }

  function controls() {
    choose.disabled = dropzone.disabled = busy;
    analyze.disabled = busy || !source?.path || !api?.SceneAnalyze;
    get("scene-analyze-label").textContent = result ? "重新分析" : "分析场景";
    for (const button of page.querySelectorAll("[data-scene-operation]")) button.disabled = busy;
  }

  async function run(work, errorTitle) {
    if (busy) return;
    busy = true;
    controls();
    try {
      await work();
    } catch (error) {
      notify(text(errorTitle) + " · " + (error?.message || String(error)), "error");
    } finally {
      busy = false;
      controls();
      if (pendingBrowser) {
        const next = pendingBrowser;
        pendingBrowser = undefined;
        void run(() => selectPath(next, "卡片浏览器"), "无法选择场景卡");
      }
    }
  }

  function selectTab(index, focus = false) {
    for (const [at, tab] of tabs.entries()) {
      tab.setAttribute("aria-selected", String(at === index));
      tab.tabIndex = at === index ? 0 : -1;
      get(tab.getAttribute("aria-controls")).hidden = at !== index;
    }
    if (focus) tabs[index].focus();
  }

  function resetCharacters() {
    checked = new Set();
    activeCharacter = characterPage = 0;
  }

  function formatSize(size) {
    if (size >= 1048576) return (size / 1048576).toFixed(2) + " MiB";
    if (size >= 1024) return (size / 1024).toFixed(1) + " KiB";
    return size + " B";
  }

  function fields(items, mono = false) {
    return items.map(([label, value, literal, wide]) =>
      '<div' + (wide ? ' class="scene-wide"' : "") + '><dt>' + escape(label) + '</dt><dd' +
      (mono ? ' class="scene-mono"' : "") + (literal ? ' data-onion-literal' : "") + '>' +
      escape(value === "" || value == null ? "—" : value) + "</dd></div>").join("");
  }

  function metrics(items) {
    return '<dl class="scene-metrics">' + fields(items) + '</dl>';
  }

  function empty(iconName, title, caption, action = "") {
    return '<div class="scene-empty">' + symbol(iconName) + '<h2>' + title + '</h2><p>' + caption + '</p>' + action + '</div>';
  }

  function awaiting(iconName, action = "") {
    if (source?.localURL) return empty(iconName, "场景卡预览", "请在桌面客户端分析和提取场景内容。");
    if (!progressRow.hidden) return empty("scan", "正在分析场景", "分析进度显示在文件操作区。");
    if (source) return empty(iconName, "等待分析", "点击「分析场景」查看当前文件的结果。", action);
    return empty(iconName, "尚未导入场景卡", "拖入场景卡或点击「选择场景卡」。");
  }

  async function selectPath(path, origin) {
    const next = await api.SceneSource(path);
    setSource({...next, origin});
  }

  function setSource(next) {
    if (source?.localURL) URL.revokeObjectURL(source.localURL);
    source = next;
    result = undefined;
    resetCharacters();
    notify();
    selectTab(0);
    renderSource();
    renderResults();
    controls();
  }

  function updateCover(available) {
    cover.hidden = !available;
    dropzone.hidden = available;
    expand.disabled = !available;
    get("scene-drop-label").textContent = source ? "无法预览场景卡" : "拖入场景卡";
  }

  function renderSource() {
    const name = get("scene-filename");
    name.toggleAttribute("data-onion-literal", Boolean(source));
    name.textContent = source?.name || "未选择场景卡。";
    get("scene-source-hint").textContent = !source ? "选择或拖入一张 KK/KKS Studio 场景卡 PNG。" :
      source.origin === "卡片浏览器" ? "已从卡片浏览器接收场景卡。" : "KK/KKS Studio · PNG";
    const previewURL = source?.previewUrl || source?.localURL;
    if (previewURL) {
      cover.src = previewURL;
    } else {
      cover.removeAttribute("src");
    }
    updateCover(Boolean(previewURL));
    get("scene-preview-foot").hidden = !source;
    get("scene-file-info").hidden = !source;
    get("scene-size").textContent = source?.width ? source.width + " × " + source.height : "";
    get("scene-file-meta").innerHTML = source ? fields([
      ["来源", source.origin], ["文件大小", formatSize(source.size), true],
      ["文件路径", source.path || source.name, true, true]
    ], true) : "";
  }

  function renderResults() {
    const count = get("scene-character-count");
    count.hidden = !details()?.isScene;
    count.textContent = characters().length;
    renderOverview();
    renderTimeline();
    renderCharacters();
    renderReport();
    controls();
  }

  function objectTree(objects) {
    const roots = [];
    const parents = [];
    for (const object of objects) {
      const node = {object, children: []};
      const parent = parents[object.depth - 1];
      (parent ? parent.children : roots).push(node);
      parents.length = object.depth;
      parents.push(node);
    }
    const icons = ["people", "box", "light", "folder", "timeline", "camera", "box", "report"];
    function tree(nodes) {
      return '<ul>' + nodes.map(({object, children}) => {
        const row = '<span class="scene-object-row">' + (children.length ? symbol("right") : "<span></span>") +
          symbol(icons[object.kind] || "box") + '<span data-onion-literal>' + escape(object.name) + '</span><small>' +
          escape(object.type.split(" / ").at(-1)) + '</small></span>';
        return '<li>' + (children.length ? '<details' + (object.depth === 0 ? ' open' : '') + '><summary>' +
          row + '</summary>' + tree(children) + '</details>' : row) + '</li>';
      }).join("") + '</ul>';
    }
    return tree(roots).replace("<ul>", '<ul class="scene-object-list">');
  }

  function renderOverview() {
    const panel = get("scene-overview");
    const info = details();
    if (!info) { panel.innerHTML = awaiting("layers"); return; }
    const warnings = (info.warnings || []).map(escape).join("&#10;");
    const note = warnings ? '<p class="scene-warning">' + warnings + '</p>' : "";
    if (!info.isScene) {
      panel.innerHTML = empty("scene", "未识别为场景卡", "请确认文件是 KK/KKS Studio 保存的场景卡 PNG。") + note;
      return;
    }
    const objects = info.objects || [];
    const guids = info.modGuids || [];
    const environment = info.mapId >= 0 || info.background || info.frame
      ? '<details class="scene-disclosure"><summary>场景全局设置</summary><dl class="scene-fields">' +
        fields([["地图 ID", info.mapId >= 0 ? info.mapId : null], ["背景", info.background, true], ["画框", info.frame, true]]) + '</dl></details>' : "";
    panel.innerHTML = '<div class="scene-panel-head"><div><h2>场景摘要</h2><p>' + escape(info.game) +
      '</p></div><span class="scene-tag">已完成分析</span></div>' +
      metrics([["场景版本", info.version], ["声明对象", info.objectCount >= 0 ? info.objectCount : null],
        ["内嵌角色", characters().length], ["角色 Mod 线索", info.modCount]]) +
      '<div class="scene-section-head"><h3>Studio 对象树</h3></div>' +
      (objects.length ? '<div class="scene-tree-scroll">' + objectTree(objects) + '</div>' : '<p class="scene-note">未展开 Studio 对象树。</p>') +
      (info.parsedObjectCount > objects.length ? '<p class="scene-note">仅显示前 ' + objects.length + ' 个对象。完整结果可导出 JSON。</p>' : "") +
      (guids.length ? '<details class="scene-disclosure"><summary>查看角色 Mod 依赖线索</summary><ul class="scene-mono" data-onion-literal>' +
        guids.map(guid => '<li>' + escape(guid) + '</li>').join("") + '</ul>' +
        (info.modCount > guids.length ? '<p class="scene-note">仅显示前 ' + guids.length + ' 条线索。</p>' : '') + '</details>' : '') +
      environment + note;
  }

  function timecode(seconds, digits = 0) {
    const minutes = Math.floor(seconds / 60);
    let remainder = seconds % 60;
    if (digits) remainder = Math.min(59.99, remainder).toFixed(digits);
    else remainder = String(Math.floor(remainder));
    return String(minutes).padStart(2, "0") + ":" + remainder.padStart(digits ? digits + 3 : 2, "0");
  }

  function trackPlot(rows, duration, declared) {
    const ruler = duration > 0 ? '<div></div><div class="scene-ruler" aria-hidden="true">' +
      [0, .25, .5, .75, 1].map(mark => '<span>' + timecode(duration * mark, duration < 60 && mark !== 0 ? 2 : 0) + '</span>').join("") +
      '</div>' : "";
    return '<div class="scene-track-scroll"><div class="scene-trackplot" id="scene-trackplot"' + (duration > 0 ? ' data-scrub' : '') + '>' + ruler +
      rows.map(row => '<span class="scene-track-label" data-onion-literal>' + escape(row.name) + '</span><div class="scene-track-lane" aria-label="' +
        escape(String(row.keyframes) + " 个关键帧") + '">' +
        (duration > 0 ? (row.times || []).filter(at => at <= duration).map(at => '<span aria-hidden="true" class="scene-keyframe" data-time="' +
          at + '"></span>').join("") : '<span class="scene-mono">' + row.keyframes + '</span>') +
        '</div>').join("") +
      (duration > 0 ? '<input class="scene-scrub" id="scene-scrub" type="range" min="0" max="1000" value="0" aria-label="时间游标" aria-valuetext="00:00.00">' : "") +
      '</div></div>' + (!declared && duration > 0 ? '<p class="scene-note">时间轴范围取自已读取的关键帧。</p>' : "");
  }

  function renderTimeline() {
    const panel = get("scene-timeline");
    const info = details();
    if (!info) { panel.innerHTML = awaiting("timeline"); return; }
    if (!info.isScene) { panel.innerHTML = empty("timeline", "没有 Timeline 数据", "当前文件未识别为场景卡。"); return; }
    const data = info.timeline;
    const rows = info.timelineTracks || [];
    const classification = {static:"未使用 Timeline", dynamic:"非角色动态", animation:"角色动画", unknown:"未知"};
    const confidence = {low:"低", medium:"中", high:"高"};
    let last = 0;
    let hasTimes = false;
    for (const row of rows) {
      for (const at of row.times || []) {
        hasTimes = true;
        last = Math.max(last, at);
      }
    }
    const hasDuration = data.duration_known && data.duration_seconds > 0;
    const scale = hasTimes ? (hasDuration ? data.duration_seconds : last) : 0;
    const warnings = [data.parse_error, ...(data.warnings || [])].filter(Boolean).map(escape).join("&#10;");
    panel.innerHTML = '<div class="scene-panel-head"><h2>Timeline 动画信息</h2><span class="scene-tag">' + classification[data.classification] + '</span></div>' +
      metrics([["总时长", data.duration_known ? timecode(data.duration_seconds, 2) : null], ["动画轨道", data.interpolable_count],
        ["关键帧", data.keyframe_count], ["角色轨道", data.character_motion_track_count]]) +
      (rows.length ? '<div class="scene-section-head"><h3>轨道与关键帧</h3>' +
        (scale > 0 ? '<output class="scene-timeline-time" id="scene-time" for="scene-scrub">00:00.00</output>' : '') +
        '</div>' + trackPlot(rows, scale, hasDuration) : "") +
      (data.interpolable_count > rows.length ? '<p class="scene-note">仅显示前 ' + rows.length + ' 条轨道。</p>' : "") +
      '<dl class="scene-fields scene-timeline-fields">' + fields([
        ["Timeline", data.timeline_present ? "已识别" : data.parse_error ? "无法读取" : "未检出"],
        ["SFX 线索", data.sfx_detected ? "有" : "无"],
        ["分类置信度", confidence[data.classification_confidence]],
        ["Studio 预设引用", data.studio_animation_reference_count]
      ]) + '</dl>' + (warnings ? '<p class="scene-warning">' + warnings + '</p>' : "");
    for (const keyframe of panel.querySelectorAll(".scene-keyframe")) {
      keyframe.style.left = Math.min(99.5, Math.max(.5, Number(keyframe.dataset.time) / scale * 100)) + "%";
    }
    get("scene-scrub")?.addEventListener("input", event => {
      const value = event.target.valueAsNumber / 1000;
      const label = timecode(value * scale, 2);
      get("scene-trackplot").style.setProperty("--cursor", value * 100 + "%");
      get("scene-time").textContent = label;
      event.target.setAttribute("aria-valuetext", label);
    });
  }

  function portrait(card, lazy = false) {
    return '<span class="scene-portrait" aria-hidden="true">' + symbol("people") + (card.previewUrl ?
      '<img alt="" ' + (lazy ? 'loading="lazy" ' : '') + 'src="' + escape(card.previewUrl) + '">' : '') + '</span>';
  }

  function renderCharacters() {
    const panel = get("scene-characters");
    const cards = characters();
    if (!result) {
      const direct = source?.path && api?.SceneExtractSelected ?
        '<button class="scene-button" type="button" id="scene-extract-direct" data-scene-operation>' + symbol("download") + '提取全部角色</button>' : "";
      panel.innerHTML = awaiting("people", direct);
      get("scene-extract-direct")?.addEventListener("click", () => confirmExtraction(true));
      return;
    }
    if (!cards.length) { panel.innerHTML = empty("people", "没有可提取的内嵌角色", "分析结果未发现可提取的角色卡。"); return; }
    const first = characterPage * pageSize;
    const last = Math.min(first + pageSize, cards.length);
    panel.innerHTML = '<div class="scene-panel-head"><h2>内嵌角色</h2><span class="scene-note scene-tabular">' + cards.length + ' 张</span></div>' +
      '<div class="scene-character-scroll"><ul class="scene-character-list">' +
      cards.slice(first, last).map((card, index) => {
        const at = first + index;
        return '<li class="scene-character-row"><input type="checkbox" data-scene-check="' + at + '" aria-label="' +
          escape((at + 1) + " · " + card.name) + '"><button class="scene-character-button" type="button" data-scene-character="' + at +
          '" aria-pressed="false">' + portrait(card, true) + '<strong data-onion-literal>' + escape(card.name) + '</strong></button></li>';
      }).join("") + '</ul></div>' + (cards.length > pageSize ? '<div class="scene-section-head"><span class="scene-note scene-tabular">' +
      (first + 1) + '–' + last + ' / ' + cards.length + '</span><div class="scene-actions"><button type="button" class="scene-button" ' +
      'data-scene-page="-1" ' + (first === 0 ? 'disabled' : '') + '>上一页</button><button type="button" class="scene-button" data-scene-page="1" ' +
      (last === cards.length ? 'disabled' : '') + '>下一页</button></div></div>' : '') +
      '<div class="scene-character-detail" id="scene-character-detail"></div><div class="scene-extract-bar">' +
      '<label><input type="checkbox" id="scene-check-all">全选</label><button type="button" class="scene-button scene-primary" data-scene-operation id="scene-extract">' +
      symbol("download") + '<span id="scene-extract-label"></span></button></div>';
    showCharacter();
    updateSelection();
    panel.querySelectorAll("[data-scene-character]").forEach(button => button.addEventListener("click", () => {
      activeCharacter = Number(button.dataset.sceneCharacter);
      showCharacter();
    }));
    panel.querySelectorAll("[data-scene-check]").forEach(box => box.addEventListener("change", () => {
      const index = Number(box.dataset.sceneCheck);
      if (box.checked) checked.add(index);
      else checked.delete(index);
      updateSelection();
    }));
    panel.querySelectorAll("[data-scene-page]").forEach(button => button.addEventListener("click", () => {
      characterPage += Number(button.dataset.scenePage);
      activeCharacter = characterPage * pageSize;
      renderCharacters();
      const equivalent = panel.querySelector('[data-scene-page="' + button.dataset.scenePage + '"]:not(:disabled)');
      (equivalent || panel.querySelector("[data-scene-character]"))?.focus();
      controls();
    }));
    get("scene-check-all").addEventListener("change", event => {
      checked = new Set(event.target.checked ? cards.keys() : []);
      updateSelection();
    });
    get("scene-extract").addEventListener("click", () => confirmExtraction(false));
  }

  function showCharacter() {
    const card = characters()[activeCharacter];
    const panel = get("scene-characters");
    panel.querySelectorAll("[data-scene-character]").forEach(button => {
      button.setAttribute("aria-pressed", String(Number(button.dataset.sceneCharacter) === activeCharacter));
    });
    get("scene-character-detail").innerHTML = portrait(card) + '<div><h3 data-onion-literal>' + escape(card.name) + '</h3>' +
      '<dl class="scene-fields">' + fields([["卡片版本", card.version, true], ["嵌入顺序", activeCharacter + 1],
        ["KKEx Mod 线索", card.modCount], ["卡片标识", card.header, true, true]]) + '</dl></div>';
  }

  function updateSelection() {
    const count = characters().length;
    get("scene-check-all").checked = checked.size === count;
    get("scene-check-all").indeterminate = checked.size > 0 && checked.size < count;
    for (const box of get("scene-characters").querySelectorAll("[data-scene-check]")) {
      box.checked = checked.has(Number(box.dataset.sceneCheck));
    }
    get("scene-extract-label").textContent = checked.size ? "提取所选（" + checked.size + "）" : "提取全部（" + count + "）";
  }

  function confirmExtraction(direct) {
    const count = checked.size || characters().length;
    pendingExtraction = {source, id: result?.id, indices: [...checked], direct};
    get("scene-extract-note").textContent = direct ? "读取当前场景并提取其中的全部角色卡。" : "将提取 " + count + " 张角色卡为 PNG。";
    const files = get("scene-extract-files");
    const selected = checked.size ? pendingExtraction.indices.map(at => characters()[at]) : characters();
    files.hidden = !selected.length;
    files.innerHTML = selected.slice(0, 10).map(card => '<li data-onion-literal>' + escape(card.name) + '</li>').join("") +
      (count > 10 ? '<li>另有 ' + (count - 10) + ' 张角色卡</li>' : "");
    extractDialog.returnValue = "";
    extractDialog.showModal();
  }

  function renderReport() {
    const panel = get("scene-report-panel");
    if (!result) { panel.innerHTML = awaiting("report"); return; }
    panel.innerHTML = '<div class="scene-panel-head"><h2 id="scene-report-title">场景分析结果</h2><div class="scene-actions">' +
      '<button type="button" id="scene-copy" class="scene-button">' + symbol("copy") + '复制报告</button>' +
      '<button type="button" id="scene-export" class="scene-button" data-scene-operation>' + symbol("download") +
      '导出场景 JSON</button></div></div><textarea class="scene-report scene-mono" id="scene-report" aria-labelledby="scene-report-title" spellcheck="false" readonly></textarea>';
    const report = get("scene-report");
    report.value = result.report;
    get("scene-copy").addEventListener("click", async () => {
      try {
        if (window.runtime?.ClipboardSetText) await window.runtime.ClipboardSetText(report.value);
        else await navigator.clipboard.writeText(report.value);
        notify("已复制分析报告。");
      } catch {
        report.select();
        notify("已选中报告，可按 Ctrl+C 复制。", "warning");
      }
    });
    get("scene-export").addEventListener("click", () => void run(async () => {
      const target = await api.SceneChooseOutput(result.id, false);
      if (!target) return;
      await api.SceneExport(result.id, target);
      showDialog("完成", text("已导出：") + "\n" + target);
    }, "导出失败"));
  }

  async function analyzeScene() {
    result = undefined;
    resetCharacters();
    notify();
    progress.value = 0;
    progressLabel.textContent = "正在准备场景分析…";
    progressRow.hidden = false;
    renderResults();
    let polling = false;
    let active = true;
    const timer = setInterval(async () => {
      if (polling || !api.SceneProgress) return;
      polling = true;
      try {
        const next = await api.SceneProgress();
        if (active && next?.phase) {
          progress.value = next.current;
          progressLabel.textContent = text(next.phase) + " · " + next.current + "%";
        }
      } catch {} finally { polling = false; }
    }, 150);
    try {
      result = await api.SceneAnalyze(source.path);
      if (!details()?.isScene) notify("当前文件未识别为场景卡。", "warning");
    } finally {
      active = false;
      clearInterval(timer);
      progressRow.hidden = true;
      renderResults();
    }
  }

  async function extractCharacters(request) {
    if (!request || request.source !== source) return;
    const output = request.direct ? await api.SceneExtractSelected(source.path) :
      await api.SceneExtractCharacters(request.id, request.indices);
    if (output.cancelled) return;
    const files = output.files || [];
    if (!files.length) { notify(output.warning || "未发现可提取的内嵌角色卡。", "warning"); return; }
    const count = files.length;
    const caption = text("已提取 " + count + " 张角色卡。");
    showDialog("提取完成", [caption, output.folder, output.warning].filter(Boolean).join("\n"));
    notify([caption, output.warning].filter(Boolean).join(" "), output.warning ? "warning" : "");
    try { await api.ShareOpenFolder(output.folder); }
    catch (error) { notify([caption, output.warning, error?.message || String(error)].filter(Boolean).join(" "), "warning"); }
  }

  choose.addEventListener("click", async () => {
    if (!api?.SceneChooseCard) { picker.click(); return; }
    await run(async () => {
      const path = await api.SceneChooseCard();
      if (path) await selectPath(path, "本地导入");
    }, "无法选择场景卡");
    if (!page.hidden) choose.focus();
  });
  dropzone.addEventListener("click", () => choose.click());
  analyze.addEventListener("click", async () => {
    await run(async () => {
      source = {...await api.SceneSource(source.path), origin:source.origin};
      renderSource();
      await analyzeScene();
    }, "分析失败");
    if (!page.hidden && document.activeElement === document.body) analyze.focus();
  });
  cover.addEventListener("load", () => {
    get("scene-size").textContent = cover.naturalWidth + " × " + cover.naturalHeight;
  });
  cover.addEventListener("error", () => updateCover(false));
  page.addEventListener("error", event => {
    if (event.target.matches?.(".scene-portrait img")) event.target.hidden = true;
  }, true);
  expand.addEventListener("click", () => {
    get("scene-zoom-title").textContent = source.name;
    get("scene-zoom-image").src = cover.src;
    get("scene-zoom").showModal();
  });
  extractDialog.addEventListener("close", () => {
    const request = pendingExtraction;
    pendingExtraction = undefined;
    if (extractDialog.returnValue === "extract") void run(() => extractCharacters(request), "提取失败");
  });
  for (const [index, tab] of tabs.entries()) {
    tab.addEventListener("click", () => selectTab(index));
    tab.addEventListener("keydown", event => {
      const keys = {ArrowLeft:(index + tabs.length - 1) % tabs.length, ArrowRight:(index + 1) % tabs.length, Home:0, End:tabs.length - 1};
      if (!Object.hasOwn(keys, event.key)) return;
      event.preventDefault();
      selectTab(keys[event.key], true);
    });
  }

  function validDrop(files, name) {
    if (files.length === 1 && /\.png$/i.test(name)) return true;
    notify("每次请拖入一张 PNG 场景卡。", "error");
    return false;
  }

  function previewLocal(files) {
    if (!files.length || !validDrop(files, files[0]?.name)) return;
    const file = files[0];
    setSource({name:file.name, size:file.size, origin:"本地导入", localURL:URL.createObjectURL(file)});
  }

  picker.addEventListener("change", () => {
    previewLocal(picker.files);
    picker.value = "";
  });
  page.addEventListener("onion:scene-select", event => {
    if (!event.detail) return;
    if (busy) pendingBrowser = event.detail;
    else void run(() => selectPath(event.detail, "卡片浏览器"), "无法选择场景卡");
  });
  page.addEventListener("onion:scene-drop", event => {
    page.classList.remove("is-drop-active");
    const paths = event.detail || [];
    if (busy || !validDrop(paths, paths[0])) return;
    void run(async () => {
      await selectPath(paths[0], "本地导入");
      await analyzeScene();
    }, "分析失败");
  });
  page.addEventListener("dragover", event => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    if (!busy) page.classList.add("is-drop-active");
  });
  page.addEventListener("dragleave", event => {
    if (!page.contains(event.relatedTarget)) page.classList.remove("is-drop-active");
  });
  page.addEventListener("drop", event => {
    event.preventDefault();
    page.classList.remove("is-drop-active");
    if (!busy && !window.runtime?.OnFileDrop) previewLocal(event.dataTransfer.files);
  });
  renderResults();
})();
