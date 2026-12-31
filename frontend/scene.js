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
  const {text, t, bind} = window.onionI18n;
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

  function objectDetails(object, data) {
    const vector = values => values.map(value => Number(value.toFixed(4))).join("  /  ");
    const rows = [["对象路径", data.path, true], ["直接子对象", data.children]];
    if (object.kind === 0) {
      rows.push(["IK", data.ik ? "开启" : "关闭"], ["FK", data.fk ? "开启" : "关闭"]);
    }
    const card = characters()[data.cardIndex];
    if (card) rows.push(["KKEx Mod 线索", card.modCount]);
    if (object.original) rows.push(["原始名称", object.original, true, true]);
    if (object.modName) rows.push(["Mod 名称", object.modName, true, true]);
    if (object.modGuid) rows.push(["Mod GUID", object.modGuid, true, true]);
    if (data.item) rows.push(["物件组 / 分类 / 编号", vector(data.item), true, true]);
    if (data.animation) rows.push(["动画组 / 分类 / 编号", vector(data.animation), true, true]);
    rows.push(["位置 XYZ", vector(data.position), true, true], ["旋转 XYZ", vector(data.rotation), true, true],
      ["缩放 XYZ", vector(data.scale), true, true]);
    const sourceCard = card ? '<button class="scene-button scene-quiet" type="button" data-card="' + data.cardIndex +
      '">' + symbol("people") + '<span data-onion-literal>' + escape(card.name) + '</span>' + symbol("right") + '</button>' : "";
    return '<div class="scene-object-info">' + sourceCard + '<dl class="scene-fields">' + fields(rows, true) + '</dl></div>';
  }

  function mountObjectTree(objects) {
    const tree = get("scene-object-tree");
    const search = get("scene-tree-query");
    const filter = get("scene-tree-kind");
    const toggle = get("scene-tree-toggle");
    const count = get("scene-tree-count");
    const icons = ["people", "box", "light", "folder", "timeline", "camera", "box", "report"];
    const kinds = new Map();
    const branches = new Set();
    const open = new Set();
    const batchSize = 200;
    let limit = batchSize;
    const nodes = objects.map((object, index) => {
      const type = object.type.split(" / ").at(-1);
      kinds.set(object.kind, type);
      if (objects[index + 1]?.depth > object.depth) {
        branches.add(index);
        if (!object.depth) open.add(index);
      }
      const terms = [object.name, object.original, object.type, object.modGuid, object.modName].join(" ").toLowerCase();
      return {object, type, terms};
    });
    for (const [kind, type] of kinds) filter.add(new Option(type, kind));

    function draw() {
      const query = search.value.trim().toLowerCase();
      const filtering = Boolean(query || filter.value);
      const matches = new Set();
      const included = new Set();
      if (filtering) {
        // Keep ancestors as context, even when they don't match the active filter.
        const parents = [];
        for (const [index, {object, terms}] of nodes.entries()) {
          parents.length = object.depth;
          const kindMatches = !filter.value || (filter.value === "hidden" ? !object.visible : String(object.kind) === filter.value);
          const nameMatches = /^#-?\d+$/.test(query) ? String(object.key) === query.slice(1) :
            !query || terms.includes(query) || String(object.key) === query;
          if (kindMatches && nameMatches) {
            matches.add(index);
            for (const parent of parents) included.add(parent);
            included.add(index);
          }
          parents.push(index);
        }
      }
      count.textContent = filtering ? matches.size + " / " + nodes.length : nodes.length;
      toggle.hidden = filtering || !branches.size;
      toggle.textContent = open.size === branches.size ? "全部折叠" : "全部展开";
      const rows = [];
      let skipDepth = Infinity;
      for (const [index, {object, type}] of nodes.entries()) {
        if (filtering ? !included.has(index) : object.depth > skipDepth) continue;
        if (rows.length >= limit) {
          rows.push('<button type="button" class="scene-button scene-quiet" id="scene-tree-more">显示更多</button>');
          break;
        }
        const branch = branches.has(index);
        const expanded = open.has(index);
        skipDepth = branch && !expanded ? object.depth : Infinity;
        const arrow = branch && !filtering ?
          '<button type="button" class="scene-tree-arrow" data-branch="' + index + '" aria-expanded="' + expanded +
          '" aria-label="' + escape(text(expanded ? "折叠" : "展开") + " " + object.name) + '">' + symbol("right") + '</button>' : "<span></span>";
        const label = '<span class="scene-node-label" data-onion-literal title="' + escape(object.name) + '">' + escape(object.name) + '</span>';
        const tracks = object.tracks ? '<button class="scene-node-tracks" type="button" data-tracks="' + index +
          '" title="查看关联轨道" aria-label="' + escape(text("查看关联轨道") + " · " + object.name) + '">' +
          symbol("timeline") + object.tracks + '</button>' : "";
        rows.push('<div class="scene-object-row' + (filtering && !matches.has(index) ? ' scene-ancestor' : '') +
          '">' + arrow +
          '<button type="button" class="scene-node" data-node="' + index + '" aria-expanded="false">' +
          symbol(icons[object.kind] || "box") + label + (!object.visible ? '<small>隐藏</small>' : '') +
          '<small class="scene-node-key">#' + object.key + '</small><small>' + escape(type) + '</small></button>' + tracks + '</div>');
      }
      tree.innerHTML = rows.join("") || '<p class="scene-note">没有匹配的对象</p>';
      for (const button of tree.querySelectorAll(".scene-node")) {
        button.parentElement.style.setProperty("--depth", objects[button.dataset.node].depth);
      }
    }

    function resetList() {
      limit = batchSize;
      tree.scrollTop = 0;
      draw();
    }
    search.addEventListener("input", resetList);
    filter.addEventListener("change", resetList);
    toggle.addEventListener("click", () => {
      if (open.size === branches.size) open.clear();
      else for (const index of branches) open.add(index);
      resetList();
    });
    tree.addEventListener("click", async event => {
      const button = event.target.closest("button");
      if (!button) return;
      if (button.hasAttribute("data-tracks")) {
        selectTab(1);
        const scope = get("scene-track-scope");
        if (scope.value !== button.dataset.tracks) {
          scope.value = button.dataset.tracks;
          scope.dispatchEvent(new Event("change"));
        }
        scope.focus();
        return;
      }
      if (button.hasAttribute("data-card")) {
        activeCharacter = Number(button.dataset.card);
        characterPage = Math.floor(activeCharacter / pageSize);
        selectTab(2);
        renderCharacters();
        controls();
        page.querySelector('[data-scene-character="' + activeCharacter + '"]').focus();
        return;
      }
      if (button.id === "scene-tree-more") {
        const previous = limit;
        limit += batchSize;
        draw();
        tree.querySelectorAll(".scene-node")[previous]?.focus({preventScroll:true});
        return;
      }
      if (button.hasAttribute("data-branch")) {
        const index = Number(button.dataset.branch);
        if (open.has(index)) open.delete(index);
        else open.add(index);
        draw();
        tree.querySelector('[data-branch="' + index + '"]').focus({preventScroll:true});
        return;
      }
      const selected = tree.querySelector('.scene-node[aria-expanded="true"]');
      selected?.setAttribute("aria-expanded", "false");
      tree.querySelector(".scene-object-info")?.remove();
      if (selected === button) return;
      const index = Number(button.dataset.node);
      button.setAttribute("aria-expanded", "true");
      try {
        const data = await api.SceneObjectDetails(result.id, index);
        if (!button.isConnected || button.getAttribute("aria-expanded") !== "true") return;
        button.parentElement.insertAdjacentHTML("afterend", objectDetails(objects[index], data));
        button.parentElement.nextElementSibling.scrollIntoView({block:"nearest"});
      } catch (error) {
        if (!button.isConnected) return;
        button.setAttribute("aria-expanded", "false");
        notify(error?.message || String(error), "error");
      }
    });
    tree.addEventListener("onion:locate-object", event => {
      const index = event.detail;
      filter.value = "";
      search.value = "#" + objects[index].key;
      resetList();
      const node = tree.querySelector('[data-node="' + index + '"]');
      node.focus();
      node.click();
    });
    draw();
  }

  function renderOverview() {
    const panel = get("scene-overview");
    const info = details();
    if (!info) { panel.innerHTML = awaiting("layers"); return; }
    const warnings = (info.warnings || []).map(line => escape(window.onionReportText(line))).join("&#10;");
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
      metrics([["场景版本", info.version], ["顶层对象", info.objectCount >= 0 ? info.objectCount : null],
        ["内嵌角色", characters().length], ["角色 Mod 线索", info.modCount]]) +
      '<div class="scene-section-head"><h3>Studio 对象树 <small id="scene-tree-count" aria-live="polite"></small></h3>' +
      '<button type="button" class="scene-button scene-quiet" id="scene-tree-toggle" hidden></button></div>' +
      (objects.length ? '<div class="scene-tree-tools"><input id="scene-tree-query" type="search" aria-label="搜索对象" placeholder="名称、#编号或 Mod GUID">' +
        '<select id="scene-tree-kind" aria-label="筛选对象"><option value="">全部类型</option><option value="hidden">仅隐藏对象</option></select></div>' +
        '<div class="scene-tree-scroll" id="scene-object-tree"></div>' : '<p class="scene-note">未展开 Studio 对象树。</p>') +
      (guids.length ? '<details class="scene-disclosure"><summary>查看角色 Mod 依赖线索</summary><ul class="scene-mono" data-onion-literal>' +
        guids.map(guid => '<li>' + escape(guid) + '</li>').join("") + '</ul>' +
        (info.modCount > guids.length ? '<p class="scene-note">' + escape(t("scenes.hints_limit",{count:guids.length},"仅显示前 {count} 条线索。")) + '</p>' : '') + '</details>' : '') +
      environment + note;
    if (objects.length) mountObjectTree(objects);
  }

  function timecode(seconds, digits = 0) {
    const minutes = Math.floor(seconds / 60);
    let remainder = seconds % 60;
    if (digits) remainder = Math.min(59.99, remainder).toFixed(digits);
    else remainder = String(Math.floor(remainder));
    return String(minutes).padStart(2, "0") + ":" + remainder.padStart(digits ? digits + 3 : 2, "0");
  }

  function trackScope(row) {
    if (row.target != null) return String(row.target);
    return row.reference == null ? "global" : "unresolved";
  }

  const trackNames = {
    guideObjectPos:"位置", guideObjectRot:"旋转", guideObjectScale:"缩放", objectEnabled:"可见性",
    characterMouthOpen:"张口幅度", characterMouth:"嘴型", characterEyebrows:"眉型",
    characterEyesOpen:"睁眼幅度", characterEyes:"眼型", timeScale:"时间倍率",
    cameraFOV:"相机视野", cameraPos:"相机位置", cameraRot:"相机旋转"
  };

  function trackLabel(row, index, objects) {
    const object = objects[row.target];
    const title = [row.name, row.id !== row.name ? row.id : "", row.path].filter(Boolean).join(" · ");
    const label = row.name === row.id && Object.hasOwn(trackNames, row.id) ? text(trackNames[row.id]) : row.name;
    const name = row.path ? label + " · " + row.path.split("/").at(-1) : label;
    let target = row.reference == null ? '<small>全局轨道</small>' :
      '<small>未关联 · ' + escape(row.reference) + '</small>';
    if (object) {
      const objectLabel = "#" + object.key + " " + object.name;
      target = '<button type="button" data-locate="' + row.target + '" title="在对象树中定位">' +
        '<span data-onion-literal>' + escape(objectLabel) + '</span>' + symbol("right") + '</button>';
    }
    return '<div class="scene-track-label"><input type="checkbox" data-track="' + index + '" aria-label="' +
      escape((index + 1) + " · " + title) + '"><div><span data-onion-literal title="' + escape(title) + '">' +
      escape(name) + '</span>' + (row.disabled ? '<small>已停用</small>' : '') + target + '</div></div>';
  }

  function mountTrackPlot(rows, objects, duration) {
    const scope = get("scene-track-scope");
    const plot = get("scene-trackplot");
    const all = get("scene-track-all");
    const save = get("scene-export-tracks");
    const pager = get("scene-track-pager");
    const selected = new Set();
    const scopes = new Map();
    for (const row of rows) {
      const key = trackScope(row);
      scopes.set(key, (scopes.get(key) || 0) + 1);
    }
    for (const [key, count] of scopes) {
      const object = objects[key];
      const label = object ? "#" + object.key + " " + object.name : text(key === "global" ? "全局轨道" : "未关联");
      const option = new Option(label + " · " + count, key);
      option.setAttribute("data-onion-literal", "");
      scope.add(option);
    }

    const pageLength = 48;
    let first = 0;
    let matches = [];
    function updateChecks() {
      all.checked = selected.size === matches.length;
      all.indeterminate = selected.size > 0 && !all.checked;
      for (const box of plot.querySelectorAll("[data-track]")) {
        box.checked = selected.has(Number(box.dataset.track));
      }
      save.hidden = !selected.size;
      get("scene-track-selected").textContent = selected.size;
    }

    function drawPage() {
      const end = Math.min(matches.length, first + pageLength);
      pager.hidden = matches.length <= pageLength;
      get("scene-track-range").textContent = (first + 1) + "–" + end + " / " + matches.length;
      get("scene-track-prev").disabled = first === 0;
      get("scene-track-next").disabled = end === matches.length;
      const ruler = duration > 0 ? '<div></div><div class="scene-ruler" aria-hidden="true">' +
        [0, .25, .5, .75, 1].map(mark => '<span>' + timecode(duration * mark, duration < 60 && mark !== 0 ? 2 : 0) + '</span>').join("") +
        '</div>' : "";
      plot.innerHTML = ruler + matches.slice(first, end).map(index => {
        const row = rows[index];
        const times = (row.times || []).filter(at => at <= duration);
        const keys = duration > 0 && times.length ? times.map(at =>
          '<span aria-hidden="true" class="scene-keyframe" data-time="' + at + '"></span>').join("") :
          '<span class="scene-mono">' + row.keyframes + '</span>';
        return trackLabel(row, index, objects) + '<div class="scene-track-lane" title="' + escape(t("scenes.keyframes", {count:row.keyframes}, "关键帧：{count}")) + '">' + keys + '</div>';
      }).join("");
      for (const keyframe of plot.querySelectorAll(".scene-keyframe")) {
        keyframe.style.left = Math.min(99.5, Math.max(.5, Number(keyframe.dataset.time) / duration * 100)) + "%";
      }
      plot.parentElement.scrollTop = 0;
      updateChecks();
    }

    function filterTracks() {
      selected.clear();
      first = 0;
      matches = [];
      rows.forEach((row, index) => {
        if (!scope.value || trackScope(row) === scope.value) matches.push(index);
      });
      drawPage();
    }
    scope.addEventListener("change", filterTracks);
    all.addEventListener("change", () => {
      selected.clear();
      if (all.checked) for (const index of matches) selected.add(index);
      updateChecks();
    });
    plot.addEventListener("change", event => {
      const box = event.target;
      const index = Number(box.dataset.track);
      if (box.checked) selected.add(index);
      else selected.delete(index);
      updateChecks();
    });
    plot.addEventListener("click", event => {
      const button = event.target.closest("[data-locate]");
      if (!button) return;
      selectTab(0);
      get("scene-object-tree").dispatchEvent(new CustomEvent("onion:locate-object", {detail:Number(button.dataset.locate)}));
    });
    get("scene-track-prev").addEventListener("click", () => { first -= pageLength; drawPage(); });
    get("scene-track-next").addEventListener("click", () => { first += pageLength; drawPage(); });
    save.addEventListener("click", () => void run(async () => {
      const target = await api.SceneExportTracks(result.id, [...selected]);
      if (target) showDialog("完成", text("已导出：") + "\n" + target);
    }, "导出失败"));
    filterTracks();
  }

  function renderTimeline() {
    const panel = get("scene-timeline");
    const info = details();
    if (!info) { panel.innerHTML = awaiting("timeline"); return; }
    if (!info.isScene) { panel.innerHTML = empty("timeline", "没有 Timeline 数据", "当前文件未识别为场景卡。"); return; }
    const data = info.timeline;
    const rows = info.timelineTracks || [];
    const characterTracks = rows.filter(row => info.objects?.[row.target]?.kind === 0).length;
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
    const warnings = [data.parse_error, ...(data.warnings || [])].filter(Boolean).map(line => escape(window.onionReportText(line))).join("&#10;");
    const canExport = data.timeline_present && !data.parse_error && data.interpolable_count > 0;
    panel.innerHTML = '<div class="scene-panel-head"><h2>Timeline 动画信息</h2><div class="scene-actions"><span class="scene-tag">' +
      classification[data.classification] + '</span>' + (canExport ?
        '<button type="button" class="scene-button scene-primary" id="scene-export-timeline" data-scene-operation>' +
        symbol("download") + '导出 Timeline XML</button>' : '') + '</div></div>' +
      metrics([["总时长", data.duration_known ? timecode(data.duration_seconds, 2) : null], ["动画轨道", data.interpolable_count],
        ["关键帧", data.keyframe_count], ["角色轨道", characterTracks]]) +
      (rows.length ? '<div class="scene-section-head"><h3>轨道与关键帧</h3>' +
        (scale > 0 ? '<output class="scene-timeline-time" id="scene-time" for="scene-scrub">00:00.00</output>' : '') +
        '</div><div class="scene-track-tools"><select id="scene-track-scope" aria-label="按对象筛选轨道">' +
        '<option value="">全部轨道</option></select><label><input type="checkbox" id="scene-track-all">全选</label>' +
        '<button class="scene-button" type="button" id="scene-export-tracks" data-scene-operation hidden>' +
        symbol("download") + '导出所选 <span id="scene-track-selected"></span></button></div>' +
        '<div class="scene-track-scroll"><div class="scene-trackplot" id="scene-trackplot"' + (scale > 0 ? ' data-scrub' : '') + '></div></div>' +
        (scale > 0 ? '<div class="scene-track-slider"><input class="scene-scrub" id="scene-scrub" type="range" min="0" max="1000" value="0" aria-label="时间游标" aria-valuetext="00:00.00"></div>' : '') +
        (!hasDuration && scale > 0 ? '<p class="scene-note">时间轴范围取自已读取的关键帧。</p>' : '') +
        '<div class="scene-section-head" id="scene-track-pager" hidden><span class="scene-note" id="scene-track-range"></span>' +
        '<div class="scene-actions"><button class="scene-button" type="button" id="scene-track-prev">上一页</button>' +
        '<button class="scene-button" type="button" id="scene-track-next">下一页</button></div></div>' : "") +
      (canExport && (data.interpolable_count > rows.length || rows.some(row => row.keyframes > (row.times?.length || 0))) ?
        '<p class="scene-note">预览仅显示部分轨道或关键帧，XML 包含完整数据。</p>' : "") +
      (!canExport && !data.parse_error ? '<p class="scene-note">没有可导出的 Timeline 轨道</p>' : '') +
      '<dl class="scene-fields scene-timeline-fields">' + fields([
        ["Timeline", data.timeline_present ? "已识别" : data.parse_error ? "无法读取" : "未检出"],
        ["SFX 线索", data.sfx_detected ? "有" : "无"],
        ["分类置信度", confidence[data.classification_confidence]],
        ["Studio 预设引用", data.studio_animation_reference_count]
      ]) + '</dl>' + (warnings ? '<p class="scene-warning">' + warnings + '</p>' : "");
    get("scene-export-timeline")?.addEventListener("click", () => void run(async () => {
      const target = await api.SceneExportTimeline(result.id);
      if (target) showDialog("完成", text("已导出：") + "\n" + target);
    }, "导出失败"));
    if (rows.length) mountTrackPlot(rows, info.objects || [], scale);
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
    panel.innerHTML = '<div class="scene-panel-head"><h2>内嵌角色</h2><span class="scene-note scene-tabular">' + escape(t("scenes.card_count", {count:cards.length}, "{count} 张")) + '</span></div>' +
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
    if (checked.size) bind(get("scene-extract-label"), "scenes.extract_selected", {count:checked.size}, "提取所选（{count}）");
    else bind(get("scene-extract-label"), "scenes.extract_all", {count}, "提取全部（{count}）");
  }

  function confirmExtraction(direct) {
    const count = checked.size || characters().length;
    pendingExtraction = {source, id: result?.id, indices: [...checked], direct};
    get("scene-extract-note").textContent = direct ? "读取当前场景并提取其中的全部角色卡。" : t("scenes.extract_note", {count}, "将提取 {count} 张角色卡为 PNG。");
    const files = get("scene-extract-files");
    const selected = checked.size ? pendingExtraction.indices.map(at => characters()[at]) : characters();
    files.hidden = !selected.length;
    files.innerHTML = selected.slice(0, 10).map(card => '<li data-onion-literal>' + escape(card.name) + '</li>').join("") +
      (count > 10 ? '<li>' + escape(t("scenes.more_cards", {count:count-10}, "另有 {count} 张角色卡")) + '</li>' : "");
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
    const raw = result.report;
    window.onionI18n.present(report, () => window.onionReportText(raw));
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
    const caption = t("scenes.extract_done",{count},"已提取 {count} 张角色卡。");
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
