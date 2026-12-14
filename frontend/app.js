(() => {
  const get = id => document.getElementById(id);
  const page = get("cards-page");
  const api = window.onionDesktopApp;
  const grid = get("grid");
  const results = get("results");
  const inspector = get("inspector");
  const selected = new Map();
  const expanded = new Set(["."]);
  const kinds = {character:"角色卡", coordinate:"服装卡", scene:"场景卡"};
  const sortNames = {name:"按文件名", modified:"按修改时间", size:"按文件大小"};
  const densities = [7, 6, 5, 4, 3];
  const mixedHeights = [112, 128, 144, 168, 196];
  let scan = {root:"", revision:-1};
  let listing = {cards:[], counts:{}, page:1, pages:1, total:0};
  let folders = [];
  let filter = "all";
  let folder = "";
  let sort = "name";
  let descending = false;
  let recursive = false;
  let multiple = false;
  let focusedCard;
  let anchor;
  let request = 0;
  let loading = false;
  let pollTimer;
  let searchTimer;
  let sidebarWidth = 260;
  let contextFile = "";
  let contextFolder = "";
  let contextCard;
  let clipboardCheck = 0;
  let folderPreferences = {marks:{}, recent:[]};
  let duplicateGroups = [];
  let showingDuplicates = false;
  let copiesOnly = false;
  let previousListing;
  let tagSettings = {counts:{}, groups:[], favorites:[], tagged:0};
  let selectedTagGroup = "all";

  const media = (kind, card) => `/media/${kind}/${encodeURIComponent(card.id)}`;
  const currentName = (root = scan.root) => root.split(/[\\/]/).filter(Boolean).at(-1) || root;
  const filename = card => card.file.split("/").at(-1);
  function absolute(relative = "", base = scan.root) {
    const divider = relative.indexOf("|");
    if (divider !== -1) { base = relative.slice(0, divider); relative = relative.slice(divider + 1); }
    const root = base.replace(/[\\/]+$/, "");
    if (!root) return "";
    return relative && relative !== "." ? `${root}\\${relative.replaceAll("/", "\\")}` : base;
  }
  const cardPath = card => absolute(card.file, card.root || scan.root);
  const folderName = key => {
    const path = absolute(key);
    return currentName(path);
  };
  const selectedIDs = () => [...selected.keys()];
  const cardTile = id => grid.querySelector(`[data-id="${CSS.escape(id || "")}"]`);
  const registeredRoot = key => key === "." || key.endsWith("|.");
  const folderPathKey = path => path.replaceAll("\\", "/").toLowerCase();
  const favoriteFolders = () => Object.values(folderPreferences.marks).filter(mark => mark.favorite).map(mark => mark.path).slice(0, 12);
  const parentFolderKey = card => scan.roots?.length ? `${card.root || scan.root}|${parentOf(card.file)}` : parentOf(card.file);

  function parentOf(file) {
    const index = file.lastIndexOf("/");
    return index < 0 ? "." : file.slice(0, index);
  }

  function tell(text) { get("rb-feedback").textContent = text; }

  async function run(action) {
    try { await action(); }
    catch (error) { tell(error?.message || String(error)); }
  }

  function showDialog(title, text) {
    get("rb-dialog-title").textContent = title;
    get("rb-dialog-text").textContent = text;
    if (!get("rb-dialog").open) get("rb-dialog").showModal();
  }

  function showToolEntry(title) {
    showDialog(title, "此入口目前提供界面预览。");
  }

  function adjustDensity() {
    const available = grid.clientWidth - 6;
    if (available < 1) return;
    const density = Number(get("rb-density").value);
    const target = densities[density] || 5;
    const gap = 12;
    const columns = Math.max(1, Math.min(target, Math.floor((available + gap) / (96 + gap))));
    const width = Math.max(96, Math.min(220, Math.floor((available - (columns - 1) * gap) / columns)));
    const scenes = listing.cards.some(card => card.kind === "scene");
    const portraits = listing.cards.some(card => card.kind !== "scene");
    const height = scenes && portraits ? mixedHeights[density] || 144 : scenes ? Math.max(72, Math.round(width * 9 / 16)) : Math.floor(width * 1.42);
    page.style.setProperty("--rb-thumb-height", `${height}px`);
    get("rb-density").title = `${columns} 列 · 缩略图宽 ${width} 像素`;

    const tiles = Array.from(grid.querySelectorAll(".rb-tile"));
    if (!tiles.length) return;
    const active = document.activeElement;
    const rows = [];
    let row = [];
    let used = 0;
    for (const tile of tiles) {
      const measured = Number(tile.dataset.aspect);
      const aspect = Number.isFinite(measured) && measured > 0 ? Math.max(.18, Math.min(4.8, measured)) : 1 / 1.42;
      const tileWidth = Math.min(available, Math.max(48, Math.min(Math.max(120, Math.floor(available * .52)), Math.round(height * aspect))));
      const next = row.length ? used + gap + tileWidth : tileWidth;
      if (row.length && next > available) {
        rows.push(row);
        row = [];
        used = 0;
      }
      used += (row.length ? gap : 0) + tileWidth;
      tile.style.width = `${tileWidth}px`;
      row.push(tile);
    }
    if (row.length) rows.push(row);
    grid.replaceChildren(...rows.map((items, index) => {
      const line = document.createElement("div");
      line.className = "rb-grid-row";
      line.dataset.justify = String(index < rows.length - 1 && items.length > 1);
      line.append(...items);
      return line;
    }));
    if (tiles.includes(active)) active.focus({preventScroll:true});
  }

  function makeFolder(row) {
    const node = document.createElement("div");
    node.className = "rb-folder-node";
    const wrapper = document.createElement("div");
    wrapper.className = "rb-folder-row";
    wrapper.dataset.open = String(expanded.has(row.path));
    const arrow = document.createElement("button");
    arrow.type = "button";
    arrow.className = "rb-folder-arrow";
    const pointer = document.createElement("span");
    pointer.className = "rb-folder-chevron";
    pointer.textContent = "▸";
    pointer.setAttribute("aria-hidden", "true");
    arrow.append(pointer);
    arrow.disabled = !row.children.length;
    arrow.setAttribute("aria-label", `${expanded.has(row.path) ? "折叠" : "展开"} ${row.name}`);
    arrow.setAttribute("aria-expanded", String(expanded.has(row.path)));
    arrow.onclick = () => {
      const before = getComputedStyle(pointer).transform;
      if (expanded.has(row.path)) expanded.delete(row.path);
      else expanded.add(row.path);
      renderFolders();
      const next = get("rb-folders").querySelector(`[data-folder-id="${CSS.escape(row.path)}"] .rb-folder-arrow`);
      next?.focus({preventScroll:true});
      const chevron = next?.firstElementChild;
      if (chevron && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
        chevron.animate([{transform:before}, {transform:getComputedStyle(chevron).transform}], {
          duration:128, easing:"cubic-bezier(.215, .61, .355, 1)"
        });
      }
    };
    wrapper.dataset.folderId = row.path;
    const select = document.createElement("button");
    select.type = "button";
    select.className = "rb-tree-row drop-feedback";
    select.classList.toggle("active", folder === row.path);
    select.setAttribute("aria-pressed", String(folder === row.path));
    select.title = absolute(row.path);
    const mark = folderPreferences.marks[folderPathKey(select.title)];
    if (mark?.text_color || mark?.bg_color) {
      select.dataset.marked = "";
      if (mark.text_color) select.style.setProperty("--folder-text", mark.text_color);
      if (mark.bg_color) select.style.setProperty("--folder-background", mark.bg_color);
    }
    const label = document.createElement("span");
    const icon = document.createElement("i");
    const name = document.createElement("span");
    const count = document.createElement("span");
    icon.className = "rb-folder-icon";
    icon.setAttribute("aria-hidden", "true");
    name.className = "rb-folder-name";
    name.textContent = mark?.favorite ? `★ ${row.name}` : row.name;
    count.textContent = row.count;
    label.append(icon, name);
    select.append(label, count);
    select.onclick = () => run(() => openBrowserFolder(row.path));
    select.oncontextmenu = event => showContext(event, absolute(row.path), row.path);
    const root = row.path.endsWith("|.") ? row.path.split("|")[0] : "";
    select.draggable = Boolean(root || !registeredRoot(row.path));
    if (select.draggable) {
      select.ondragstart = event => {
        event.dataTransfer.effectAllowed = root ? "move" : "copyMove";
        event.dataTransfer.setData(root ? "application/onion-browser-root" : "application/onion-browser-folder", root || row.path);
      };
    }
    select.ondragover = event => {
      const types = event.dataTransfer.types;
      if (!types.some(type => type === "application/onion-browser-cards" || type === "application/onion-browser-folder") &&
          !(root && types.includes("application/onion-browser-root"))) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = event.ctrlKey && !types.includes("application/onion-browser-root") ? "copy" : "move";
      select.classList.add("is-drop-target");
    };
    select.ondragleave = event => {
      if (!select.contains(event.relatedTarget)) select.classList.remove("is-drop-target");
    };
    select.ondrop = event => {
      select.classList.remove("is-drop-target");
      const dragged = event.dataTransfer.getData("application/onion-browser-root");
      const cards = event.dataTransfer.getData("application/onion-browser-cards");
      const source = event.dataTransfer.getData("application/onion-browser-folder");
      const forced = event.ctrlKey || event.shiftKey;
      const move = !event.ctrlKey;
      if (root && dragged && api?.ReorderCardBrowserRoots) {
        event.preventDefault();
        const rect = select.getBoundingClientRect();
        const after = event.clientY >= rect.top + rect.height / 2;
        void run(async () => {
          if (api.PlaceCardBrowserRoot) await api.PlaceCardBrowserRoot(dragged, root, after);
          else await api.ReorderCardBrowserRoots(dragged, root);
          await updateScan();
        });
      } else if (cards && api?.PreviewCardBrowserOperation) {
        event.preventDefault();
        void run(async () => {
          const action = await chooseDropAction(move, forced);
          if (action) await fileOperation(action, {ids:JSON.parse(cards),destination:row.path});
        });
      } else if (source && api?.PreviewCardBrowserFolderTransfer) {
        event.preventDefault();
        if (source === row.path) return;
        void run(async () => {
          const action = await chooseDropAction(move, forced);
          if (action) await commitPlan(await api.PreviewCardBrowserFolderTransfer(source, row.path, action === "move"));
        });
      }
    };
    wrapper.append(arrow, select);
    node.append(wrapper);
    if (expanded.has(row.path) && row.children.length) {
      const children = document.createElement("div");
      children.className = "rb-folder-children";
      children.append(...row.children.map(makeFolder));
      node.append(children);
    }
    return node;
  }

  function renderFolders() {
    const actualRoots = scan.roots?.length ? scan.roots : scan.root ? [scan.root] : [];
    const multipleRoots = Boolean(scan.roots?.length);
    const nodes = new Map();
    const roots = actualRoots.map(root => {
      const key = multipleRoots ? `${root}|.` : ".";
      const top = {path:key, name:currentName(root), count:0, children:[]};
      if (!nodes.has(key) && !renderedRoots.has(key)) expanded.add(key);
      renderedRoots.add(key);
      nodes.set(key, top);
      return top;
    });
    for (const entry of folders) {
      const prefix = multipleRoots ? `${entry.root || actualRoots[0]}|` : "";
      const key = prefix + entry.path;
      if (entry.path === ".") {
        if (nodes.has(key)) nodes.get(key).count = entry.count;
        continue;
      }
      nodes.set(key, {...entry, path:key, parent:prefix+parentOf(entry.path), name:entry.path.split("/").at(-1), children:[]});
    }
    for (const node of nodes.values()) if (node.parent) nodes.get(node.parent)?.children.push(node);
    get("rb-folder-count").textContent = `文件夹 (${nodes.size})`;
    const tree = get("rb-folders");
    const active = document.activeElement;
    const focused = tree.contains(active) && active.closest("[data-folder-id]")?.dataset.folderId;
    tree.replaceChildren(...roots.map(makeFolder));
    if (focused) {
      const selector = active.classList.contains("rb-folder-arrow") ? ".rb-folder-arrow" : ".rb-tree-row";
      tree.querySelector(`[data-folder-id="${CSS.escape(focused)}"] ${selector}`)?.focus({preventScroll:true});
    }
  }

  const renderedRoots = new Set();

  function pushDetails(rows) {
    get("detail-fields").replaceChildren(...rows.flatMap(([label, value]) => {
      const dt = document.createElement("dt");
      const dd = document.createElement("dd");
      dt.textContent = label;
      dd.textContent = value;
      return [dt, dd];
    }));
  }

  function formatBytes(size) {
    if (size >= 1048576) return `${(size / 1048576).toFixed(2)} MB`;
    return size >= 1024 ? `${(size / 1024).toFixed(2)} KB` : `${size} B`;
  }

  function repaintSelection(open = false) {
    for (const button of grid.querySelectorAll(".rb-tile")) {
      const active = selected.has(button.dataset.id);
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    }
    if (open) inspector.classList.add("is-open");
    const items = [...selected.values()];
    const card = items.length === 1 ? items[0] : null;
    const isFolder = !items.length && Boolean(folder);
    const tags = filter === "tags";
    const preview = get("preview");
    const placeholder = get("preview-placeholder");
    const name = get("detail-name");
    const clear = get("rb-clear");
    clear.disabled = !items.length;
    clear.hidden = !items.length;
    get("rb-import").disabled = !items.length;
    get("rb-send").hidden = !items.length;
    const locate = get("rb-locate");
    locate.hidden = !card;
    locate.disabled = !card || !cardTile(card.id);
    locate.title = card && locate.disabled ? "当前卡片不在筛选结果中" : "";
    get("rb-open-folder").disabled = !scan.root;
    get("rb-open-folder").hidden = tags;
    get("rb-detail-tags").hidden = !card;
    get("details").hidden = !items.length && !isFolder && !tags;
    get("rb-detail-title").textContent = items.length > 1 ? "多选信息" : "基本信息";
    get("rb-card-info").hidden = !card || card.kind !== "character";
    get("rb-edit-card").hidden = !card || card.kind !== "character";
    get("send-card-to-editor").hidden = !items.some(item => item.kind === "character");
    get("send-card-to-plugins").hidden = !items.length;
    get("send-card-to-scene").hidden = !card || card.kind !== "scene";
    get("rb-send-share").hidden = !items.length;
    get("rb-send-mods").hidden = !items.length;
    get("preview-stage").hidden = tags;
    get("rb-palette").hidden = tags;
    get("preview-stage").dataset.landscape = String(card?.kind === "scene");
    if (card) {
      const source = media("preview", card);
      if (preview.getAttribute("src") !== source) {
        get("rb-palette").replaceChildren();
        preview.hidden = true;
        placeholder.hidden = false;
        placeholder.textContent = "读取中…";
        preview.alt = card.name;
        preview.src = source;
      }
      name.value = card.name;
      name.title = cardPath(card);
      const tagsHost = get("rb-current-tags");
      tagsHost.replaceChildren(...(card.tags || []).map(tag => {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = tag + " ×";
        button.setAttribute("aria-label", `移除标签 ${tag}`);
        button.onclick = () => run(() => editSelectedTag(tag, false));
        return button;
      }));
      if (!tagsHost.childNodes.length) tagsHost.textContent = "未添加标签";
      const type = [card.game?.toUpperCase(), kinds[card.kind]].filter(Boolean).join(" ");
      pushDetails([["类型", type], ["尺寸", `${card.width} × ${card.height}`], ["文件大小", formatBytes(card.bytes)],
        ["修改日期", new Date(card.modified).toLocaleString("sv-SE").slice(0, 16).replaceAll("-", "/")]]);
    } else {
      preview.hidden = true;
      preview.removeAttribute("src");
      get("rb-palette").replaceChildren();
      placeholder.hidden = false;
      placeholder.textContent = items.length > 1 ? `已选 ${items.length} 张卡片` : isFolder ? "文件夹" : "选择资源";
      name.value = isFolder ? folderName(folder) : items.length > 1 ? `选中 ${items.length} 项` : "-";
      name.title = isFolder ? absolute(folder) : "";
      if (tags) {
        const count = Object.keys(tagSettings.counts).length;
        name.value = `标签管理 (${count})`;
        pushDetails([["标签数", String(count)], ["已标记资源", String(tagSettings.tagged)], ["未标记资源", String(Math.max(0,(listing.counts.all || 0)-tagSettings.tagged))]]);
      } else if (items.length > 1) {
        pushDetails([["已选资源", `${items.length} 项`], ["文件大小", formatBytes(items.reduce((sum, item) => sum + item.bytes, 0))]]);
      } else if (isFolder) {
        pushDetails([["文件夹", name.value], ["资源数", `${listing.total} 项`]]);
      }
    }
  }

  function selectCard(card, event = {}) {
    const extend = multiple || event.ctrlKey || event.metaKey || event.shiftKey;
    if (!extend) selected.clear();
    const start = listing.cards.findIndex(item => item.id === anchor);
    const end = listing.cards.findIndex(item => item.id === card.id);
    if (event.shiftKey && start >= 0 && end >= 0) {
      if (!event.ctrlKey && !event.metaKey) selected.clear();
      for (const item of listing.cards.slice(Math.min(start, end), Math.max(start, end) + 1)) selected.set(item.id, item);
    } else {
      if (extend && selected.has(card.id)) selected.delete(card.id);
      else selected.set(card.id, card);
      anchor = card.id;
    }
    focusedCard = card.id;
    repaintSelection(!multiple);
  }

  function makeCard(card) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "rb-tile";
    button.dataset.id = card.id;
    button.dataset.kind = card.kind;
    button.dataset.aspect = card.height > 0 ? card.width / card.height : card.kind === "scene" ? 16 / 9 : 1 / 1.42;
    if (showingDuplicates) {
      const group = duplicateGroups.find(item => item.cards.some(entry => entry.id === card.id));
      if (group) button.dataset.duplicate = group.keep === card.id ? "keep" : "copy";
    }
    button.title = card.file;
    button.draggable = true;
    button.ondragstart = event => {
      if (!selected.has(card.id)) selectCard(card);
      if (api?.DragCardBrowserFiles) {
        event.preventDefault();
        const drag = {ids:selectedIDs(), paths:new Set([...selected.values()].map(card => folderPathKey(cardPath(card))))};
        window.onionNativeCardDrag = drag;
        void run(() => api.DragCardBrowserFiles(drag.ids)).finally(() => {
          setTimeout(() => { if (window.onionNativeCardDrag === drag) window.onionNativeCardDrag = undefined; }, 800);
        });
        return;
      }
      event.dataTransfer.effectAllowed = "copyMove";
      event.dataTransfer.setData("application/onion-browser-cards", JSON.stringify(selectedIDs()));
    };
    button.onclick = event => selectCard(card, event);
    button.oncontextmenu = event => {
      if (!selected.has(card.id)) selectCard(card);
      showContext(event, cardPath(card), "", card);
    };
    const art = document.createElement("span");
    art.className = "rb-tile-art";
    const image = new Image();
    image.loading = "lazy";
    image.decoding = "async";
    image.alt = "";
    image.src = media("thumb", card);
    image.onerror = () => { art.textContent = "预览不可用"; };
    art.append(image);
    const name = document.createElement("span");
    name.className = "rb-tile-name";
    name.textContent = card.name;
    button.append(art, name);
    return button;
  }

  function renderListing(resetScroll) {
    for (const count of get("filters").querySelectorAll("[data-count]")) count.textContent = listing.counts[count.dataset.count] || 0;
    for (const button of get("filters").querySelectorAll("[data-filter]")) {
      const active = !folder && button.dataset.filter === filter;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    }
    get("rb-tags-panel").hidden = filter !== "tags";
    grid.hidden = filter === "tags";
    if (resetScroll) {
      grid.replaceChildren(...listing.cards.map(makeCard));
      results.scrollTop = 0;
    }
    renderFolders();
    repaintSelection();
    adjustDensity();
  }

  function sortArgument() {
    if (sort === "name") return descending ? "name-desc" : "name";
    return descending ? sort : `${sort}-asc`;
  }

  async function fetchPage(number) {
    if (!api?.Browse) return null;
    const args = [get("search").value, filter, sortArgument(), number];
    return api.BrowseCardFolder ? api.BrowseCardFolder(...args, folder, recursive) : api.Browse(...args);
  }

  async function reload(autoSelect = false) {
    const revision = ++request;
    loading = false;
    if (filter === "tags") {
      await refreshTagSettings();
      renderListing();
      return;
    }
    if (showingDuplicates) { renderDuplicates(); return; }
    const response = await fetchPage(1);
    if (!response || revision !== request || response.revision < scan.revision) return;
    const retained = new Set([...selected.values()].map(cardPath));
    selected.clear();
    for (const card of response.cards) if (retained.has(cardPath(card))) selected.set(card.id, card);
    if (response.folders) folders = response.folders;
    else if (api.BrowseCardFolder) folders = [];
    listing = response;
    if (autoSelect && !selected.size && listing.cards.length) {
      const first = listing.cards[0];
      selected.set(first.id, first);
      focusedCard = first.id;
    }
    renderListing(true);
  }

  function clearSelection() {
    selected.clear();
    anchor = null;
    repaintSelection();
  }

  async function selectFilter(next, nextFolder = "") {
    if (showingDuplicates) leaveDuplicates();
    filter = next;
    folder = nextFolder;
    clearSelection();
    tell("");
    await reload();
  }

  async function reloadFolderPreferences() {
    if (!api?.CardBrowserFolders) return;
    const state = await api.CardBrowserFolders();
    folderPreferences = {marks:state.marks || {}, recent:state.recent || []};
  }

  async function openBrowserFolder(key) {
    await selectFilter("all", key);
    await api?.RememberCardBrowserFolder?.(key);
    await reloadFolderPreferences();
    renderFolders();
  }

  async function updateScan() {
    if (!api?.Status) return;
    const response = await api.Status();
    if (response.revision < scan.revision) return;
    const changedRoot = response.root !== scan.root;
    const switchingCollection = !response.roots?.length && !scan.roots?.length;
    const changedRevision = response.revision !== scan.revision;
    scan = response;
    if (changedRoot && switchingCollection) {
      clearSelection();
      filter = "all";
      folder = "";
      folders = [];
      expanded.clear();
      renderedRoots.clear();
      expanded.add(".");
      get("search").value = "";
      tell("");
    }
    const status = get("card-browser-title-status");
    status.textContent = scan.running ? "正在扫描" : scan.error ? "扫描失败" : "卡片浏览器";
    status.dataset.state = scan.running ? "busy" : scan.error ? "error" : "idle";
    status.title = scan.root || status.textContent;
    get("refresh").disabled = !scan.root || scan.running;
    get("scan-notice").hidden = !scan.running;
    get("scan-text").textContent = `已检查 ${scan.scanned || 0} · 已识别 ${scan.found || 0}`;
    if (scan.error || scan.warning) tell(scan.error || scan.warning);
    else if (scan.canceled) tell("扫描已停止");
    if (changedRevision) {
      await reloadFolderPreferences();
      if (folder && scan.roots?.length && !scan.roots.some(root => folderPathKey(root) === folderPathKey(folder.split("|")[0]))) folder = "";
      await reload(changedRoot || !scan.running && !selected.size && filter === "all" && !folder);
    }
    clearTimeout(pollTimer);
    if (!page.hidden) pollTimer = setTimeout(() => run(updateScan), scan.running ? 300 : 1200);
  }

  window.addEventListener("onion:page", ({detail}) => {
    clearTimeout(pollTimer);
    if (detail === "cards") void run(updateScan);
    else for (const menu of page.querySelectorAll(".rb-popover:popover-open")) menu.hidePopover();
  });

  page.addEventListener("dragend", () => {
    get("rb-folders").querySelectorAll(".is-drop-target").forEach(target => target.classList.remove("is-drop-target"));
  });

  results.addEventListener("scroll", () => run(async () => {
    if (loading || filter === "tags" || listing.page >= listing.pages || results.scrollHeight - results.scrollTop - results.clientHeight > 220) return;
    const revision = request;
    loading = true;
    try {
      const response = await fetchPage(listing.page + 1);
      if (!response || revision !== request || response.revision !== listing.revision || response.page <= listing.page) return;
      grid.append(...response.cards.map(makeCard));
      listing = {...response, cards:listing.cards.concat(response.cards)};
      repaintSelection();
      adjustDensity();
    } finally { if (revision === request) loading = false; }
  }), {passive:true});

  function openCurrentFolder(card) {
    return api?.ShareOpenFolder?.(card ? absolute(parentOf(card.file), card.root || scan.root) : absolute(folder));
  }

  function copy(text) {
    if (window.runtime?.ClipboardSetText) return window.runtime.ClipboardSetText(text);
    return navigator.clipboard.writeText(text);
  }

  function placeMenu(menu, x, y) {
    menu.style.left = `${Math.max(4, Math.min(x, innerWidth - menu.offsetWidth - 4))}px`;
    menu.style.top = `${Math.max(4, Math.min(y, innerHeight - menu.offsetHeight - 4))}px`;
  }

  function showContext(event, file, key = "", card = undefined) {
    event.preventDefault();
    contextFile = file;
    contextFolder = key;
    contextCard = card;
    const isFolder = Boolean(key);
    const menu = get("rb-context-menu");
    menu.dataset.folder = String(isFolder);
    get("rb-context-open").textContent = isFolder ? "打开文件夹" : "打开所在文件夹";
    for (const control of menu.querySelectorAll("[data-rb-context]")) control.hidden = control.dataset.rbContext !== (isFolder ? "folder" : "card");
    get("rb-context-bulk-rename").disabled = selected.size < 2;
    get("rb-context-rename").disabled = selected.size !== 1;
    get("rb-context-copy").disabled = !api?.SetCardBrowserClipboard || (isFolder && registeredRoot(key));
    get("rb-context-cut").disabled = get("rb-context-copy").disabled;
    const paste = get("rb-context-paste");
    paste.disabled = true;
    const revision = ++clipboardCheck;
    if (api?.CardBrowserHasClipboardFiles) {
      void run(async () => {
        const available = await api.CardBrowserHasClipboardFiles();
        if (revision === clipboardCheck) paste.disabled = !available;
      });
    }
    get("rb-context-keep").hidden = isFolder || !showingDuplicates;
    get("rb-context-remove-root").hidden = !isFolder || !key.endsWith("|.");
    get("rb-context-rename-folder").disabled = key === "." || key.endsWith("|.");
    get("rb-context-delete-folder").disabled = key === "." || key.endsWith("|.");
    get("rb-context-new-sibling").disabled = !api?.CreateCardBrowserFolder || registeredRoot(key);
    const mark = folderPreferences.marks[folderPathKey(file)];
    get("rb-context-favorite").textContent = mark?.favorite ? "设置收藏文字颜色…" : "收藏文件夹…";
    get("rb-context-favorite").disabled = !api?.SetCardBrowserFolderMark;
    get("rb-context-unfavorite").hidden = !isFolder || !mark?.favorite;
    get("rb-context-background").disabled = !api?.SetCardBrowserFolderMark;
    get("rb-context-clear-color").disabled = !mark?.text_color && !mark?.bg_color;
    get("rb-context-favorites").disabled = !favoriteFolders().length;
    get("rb-context-recent").disabled = !folderPreferences.recent.length;
    if (!menu.matches(":popover-open")) menu.showPopover();
    placeMenu(menu, event.clientX, event.clientY);
  }

  function useNative(control, action) {
    get(control).addEventListener("click", () => run(action));
  }

  get("filters").addEventListener("click", event => {
    const button = event.target.closest("[data-filter]");
    if (button) void run(() => selectFilter(button.dataset.filter));
  });
  useNative("pick", async () => { if (await api?.ChooseFolder?.()) await updateScan(); });
  useNative("refresh", async () => { tell(""); if (api?.RefreshCardBrowserRoot) await api.RefreshCardBrowserRoot(folder); else await api?.Refresh?.(); await updateScan(); });
  useNative("cancel", async () => { await api?.Cancel?.(); await updateScan(); });
  useNative("rb-clear", clearSelection);
  useNative("rb-open-folder", () => openCurrentFolder([...selected.values()][0]));
  get("rb-locate").onclick = () => {
    if (selected.size !== 1) return;
    const tile = cardTile(selected.keys().next().value);
    if (!tile) return;
    inspector.classList.remove("is-open");
    tile.scrollIntoView({block:"nearest", inline:"nearest"});
    tile.focus({preventScroll:true});
  };
  get("rb-multi").onclick = () => {
    multiple = !multiple;
    get("rb-multi").setAttribute("aria-pressed", String(multiple));
    get("rb-multi").textContent = multiple ? "退出多选" : "多选";
  };
  get("rb-recursive").onclick = () => run(async () => {
    recursive = !recursive;
    get("rb-recursive").setAttribute("aria-pressed", String(recursive));
    if (folder) { clearSelection(); await reload(); }
  });
  page.addEventListener("onion:card-browser-drop", ({detail}) => run(async () => {
    const paths = Array.isArray(detail) ? detail : detail?.paths;
    if (!paths?.length) return;
    const nativeDrag = window.onionNativeCardDrag;
    if (nativeDrag && paths.length === nativeDrag.paths.size && paths.every(path => nativeDrag.paths.has(folderPathKey(path)))) {
      window.onionNativeCardDrag = undefined;
      if (detail.destination) {
        const action = await chooseDropAction(!detail.control, detail.forced);
        if (action) await fileOperation(action, {ids:nativeDrag.ids,destination:detail.destination});
      }
      return;
    }
    if (detail.destination && api?.PreviewCardBrowserDrop) {
      const action = await chooseDropAction(detail.move, detail.forced);
      if (action) await commitPlan(await api.PreviewCardBrowserDrop(paths, detail.destination, action === "move"));
      return;
    }
    if (api?.AddCardFolders) await api.AddCardFolders(paths);
    else if (api?.OpenCardFolder) await api.OpenCardFolder(paths[0]);
    else return;
    await updateScan();
  }));
  for (const [button, menuID] of [["sort", "rb-sort-menu"], ["rb-cleanup", "rb-cleanup-menu"], ["rb-send", "rb-send-menu"]]) {
    const menu = get(menuID);
    menu.addEventListener("toggle", event => {
      if (event.newState !== "open") return;
      const origin = get(button).getBoundingClientRect();
      const top = origin.bottom + menu.offsetHeight + 7 <= innerHeight ? origin.bottom + 3 : origin.top - menu.offsetHeight - 3;
      placeMenu(menu, origin.right - menu.offsetWidth, top);
    });
  }
  function renderSort() {
    get("rb-sort-mark").innerHTML = sort === "name" ? (descending ? "Z<br>A" : "A<br>Z") : sort === "modified" ? "◷" : "≡";
    get("rb-sort-direction").textContent = descending ? "↑" : "↓";
    get("sort").title = `${sortNames[sort]} · ${descending ? "降序" : "升序"}`;
    for (const option of get("rb-sort-menu").children) {
      const value = option.dataset.rbSort;
      const order = value === sort ? descending : value !== "name";
      option.textContent = `${sortNames[value]}（${order ? "降序" : "升序"}）`;
      option.setAttribute("aria-pressed", String(value === sort));
    }
  }
  for (const option of get("rb-sort-menu").children) {
    option.onclick = () => run(async () => {
      const value = option.dataset.rbSort;
      descending = value === sort ? !descending : value !== "name";
      sort = value;
      get("rb-sort-menu").hidePopover();
      renderSort();
      await reload();
    });
  }
  renderSort();

  const search = get("search");
  search.addEventListener("input", event => {
    clearTimeout(searchTimer);
    if (!event.isComposing) searchTimer = setTimeout(() => run(() => reload()), 140);
  });
  search.addEventListener("compositionend", () => { clearTimeout(searchTimer); void run(() => reload()); });

  const density = get("rb-density");
  density.oninput = adjustDensity;
  for (const [button, delta] of [["rb-thumb-smaller", -1], ["rb-thumb-larger", 1]]) {
    get(button).onclick = () => { density.value = Math.max(0, Math.min(4, Number(density.value) + delta)); adjustDensity(); };
  }
  new ResizeObserver(adjustDensity).observe(results);
  const splitter = get("rb-splitter");
  function resizeSidebar(width) {
    sidebarWidth = Math.max(180, Math.min(560, width));
    page.style.setProperty("--rb-sidebar", `${sidebarWidth}px`);
    splitter.setAttribute("aria-valuenow", String(sidebarWidth));
  }
  splitter.onpointerdown = event => splitter.setPointerCapture(event.pointerId);
  splitter.onpointermove = event => {
    if (splitter.hasPointerCapture(event.pointerId)) resizeSidebar(Math.round(event.clientX - page.getBoundingClientRect().left));
  };
  splitter.onkeydown = event => {
    const delta = {ArrowLeft:-12, ArrowRight:12}[event.key];
    if (delta) { event.preventDefault(); resizeSidebar(sidebarWidth + delta); }
  };

  const preview = get("preview");
  preview.onload = () => {
    preview.hidden = false;
    get("preview-placeholder").hidden = true;
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 32;
    const ctx = canvas.getContext("2d", {willReadFrequently:true});
    if (!ctx) return;
    ctx.drawImage(preview, 0, 0, 32, 32);
    const data = ctx.getImageData(0, 0, 32, 32).data;
    const colors = new Map();
    for (let i = 0; i < data.length; i += 4) {
      if (data[i + 3] < 168) continue;
      const key = `#${(data[i] >> 4).toString(16)}${(data[i + 1] >> 4).toString(16)}${(data[i + 2] >> 4).toString(16)}`;
      colors.set(key, (colors.get(key) || 0) + 1);
    }
    get("rb-palette").replaceChildren(...Array.from(colors).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([hex]) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.style.backgroundColor = hex;
      chip.title = hex;
      chip.setAttribute("aria-label", `复制颜色 ${hex}`);
      chip.onclick = () => run(() => copy(hex));
      return chip;
    }));
  };
  preview.onerror = () => {
    if (!preview.hasAttribute("src")) return;
    preview.hidden = true;
    get("preview-placeholder").hidden = false;
    get("preview-placeholder").textContent = "预览不可用";
  };

  useNative("rb-context-open", () => {
    const menu = get("rb-context-menu");
    menu.hidePopover();
    return api?.ShareOpenFolder?.(menu.dataset.folder === "true" ? contextFile : contextFile.slice(0, contextFile.lastIndexOf("\\")));
  });
  useNative("copy-path", () => { get("rb-context-menu").hidePopover(); return copy(contextFile); });
  useNative("rb-context-refresh", async () => {
    get("rb-context-menu").hidePopover();
    if (api?.RefreshCardBrowserRoot) await api.RefreshCardBrowserRoot(contextFolder);
    else await api?.Refresh?.();
    await updateScan();
  });
  get("rb-context-plugin").onclick = () => { get("rb-context-menu").hidePopover(); get("send-card-to-plugins").click(); };
  const actionNames = {import:"导入到游戏", copy:"复制", move:"移动", rename:"重命名", delete:"移入回收站", undo:"撤销"};
  function ask(title, text, fields = [], confirm = "确定") {
    const dialog = get("rb-input-dialog");
    const host = get("rb-input-content");
    get("rb-input-title").textContent = title;
    get("rb-input-confirm").textContent = confirm;
    host.replaceChildren();
    if (text) {
      const description = document.createElement("p");
      description.textContent = text;
      host.append(description);
    }
    const controls = [];
    const dependent = [];
    for (const field of fields) {
      const row = document.createElement("label");
      row.textContent = field.label;
      const control = document.createElement(field.options ? "select" : "input");
      if (field.options) {
        for (const [value, label] of field.options) control.add(new Option(label, value));
      } else {
        control.type = field.type || "text";
        control.required = Boolean(field.required);
        if (field.min !== undefined) control.min = field.min;
        if (field.max !== undefined) control.max = field.max;
        if (field.type === "checkbox") control.checked = Boolean(field.value);
      }
      if (field.type !== "checkbox" && (!field.options || field.value !== undefined)) control.value = field.value ?? "";
      row.append(control);
      controls.push(control);
      if (field.when) dependent.push({row, control, when:field.when});
      host.append(row);
    }
    if (dependent.length) {
      const update = () => {
        for (const {row, control, when} of dependent) {
          row.hidden = controls[0].value !== when;
          control.disabled = row.hidden;
        }
      };
      controls[0].onchange = update;
      update();
    }
    dialog.returnValue = "";
    dialog.showModal();
    if (controls[0]) controls[0].focus();
    return new Promise(resolve => dialog.addEventListener("close", () => {
      const values = controls.map(control => control.type === "checkbox" ? control.checked : control.value);
      resolve(dialog.returnValue === "accept" ? values : null);
    }, {once:true}));
  }

  async function chooseDropAction(move, forced) {
    const preferred = move ? "move" : "copy";
    if (forced) return preferred;
    const choice = await ask("文件拖放", "", [{label:"操作", value:preferred, options:[["copy", "复制到这里"], ["move", "移动到这里"]]}], "继续");
    return choice?.[0];
  }

  async function executePlan(id) {
    if (!api.CardBrowserOperationProgress || !api.CancelCardBrowserOperation) return api.ExecuteCardBrowserOperation(id);
    const dialog = get("rb-operation-dialog");
    const progress = get("rb-operation-progress");
    const current = get("rb-operation-file");
    const cancel = get("rb-operation-cancel");
    progress.removeAttribute("value");
    current.textContent = "";
    cancel.disabled = false;
    async function requestCancel() {
      if (cancel.disabled) return;
      cancel.disabled = true;
      current.textContent = "正在取消…";
      await api.CancelCardBrowserOperation();
    }
    cancel.onclick = () => run(requestCancel);
    dialog.oncancel = event => { event.preventDefault(); void run(requestCancel); };
    dialog.showModal();
    const timer = setInterval(() => run(async () => {
      const status = await api.CardBrowserOperationProgress();
      if (!dialog.open || cancel.disabled || !status.total) return;
      progress.max = status.total;
      progress.value = status.current;
      current.textContent = `${status.current}/${status.total} · ${status.file}`;
    }), 350);
    try {
      return await api.ExecuteCardBrowserOperation(id);
    } finally {
      clearInterval(timer);
      dialog.close();
    }
  }

  async function commitPlan(plan) {
    let conflicts = plan.items.filter(item => item.conflict);
    while (conflicts.length) {
      const options = conflicts.map(item => ({
        label: item.target,
        value: "rename",
        options: [["rename", "自动重命名"], ["skip", "跳过"], ...(item.canReplace ? [["overwrite", "替换"]] : [])]
      }));
      const choices = await ask("处理同名项目", "选择每个同名文件或文件夹的处理方式。", options, "继续");
      if (!choices) return null;
      plan = await api.ResolveCardBrowserTransferConflicts(plan.id, Object.fromEntries(conflicts.map((item, index) => [item.source, choices[index]])));
      conflicts = plan.items.filter(item => item.conflict);
    }
    const ready = plan.items.filter(item => !item.skip);
    const lines = plan.items.slice(0, 18).map(item => [item.source, item.skip || item.target, item.overwrite && "替换同名项目"].filter(Boolean).join("  →  "));
    if (plan.items.length > lines.length) lines.push(`其余 ${plan.items.length-lines.length} 项`);
    const title = actionNames[plan.action] || "卡片操作";
    if (!ready.length) {
      showDialog(title, lines.join("\n") || "没有可处理的文件或文件夹。");
      return null;
    }
    const replacements = ready.filter(item => item.overwrite).length;
    const replacing = replacements ? `\n其中 ${replacements} 项会替换已有的文件或文件夹。` : "";
    const approved = await ask(title, `将处理 ${ready.length} 项。${replacing}\n\n${lines.join("\n")}`, [], replacements ? "确认替换" : title);
    if (!approved) return null;
    tell("正在处理文件…");
    const result = await executePlan(plan.id);
    if (showingDuplicates) leaveDuplicates();
    clearSelection();
    await updateScan();
    const summary = `完成 ${result.count} 项，跳过 ${result.skipped} 项。`;
    tell(summary);
    if (result.issues?.length) showDialog(title, `${summary}\n\n${result.issues.join("\n")}`);
    return result;
  }

  async function fileOperation(action, values = {}) {
    if (!api?.PreviewCardBrowserOperation) { showToolEntry(actionNames[action]); return null; }
    return commitPlan(await api.PreviewCardBrowserOperation({action, ids:selectedIDs(), ...values}));
  }

  useNative("rb-import", async () => {
    const options = await ask("导入到游戏", "卡片会复制到对应的游戏目录。识别不到游戏时使用所选目标。", [
      {label:"默认游戏", options:[["kk", "KK"], ["kks", "KKS"]], value:"kk"},
      {label:"导入前检查缺失 Mod", type:"checkbox", value:false}
    ], "预览导入");
    if (options) await fileOperation("import", {game:options[0], checkMods:options[1]});
  });

  function closeContext() { get("rb-context-menu").hidePopover(); }
  async function renameCards() {
    closeContext();
    const cards = [...selected.values()];
    const result = await ask("重命名", "", cards.map(card => ({label:filename(card), value:filename(card), required:true})), "预览重命名");
    if (result) await fileOperation("rename", {names:Object.fromEntries(cards.map((card, index) => [card.id, result[index]]))});
  }
  useNative("rb-context-rename", renameCards);
  useNative("rb-context-bulk-rename", async () => {
    closeContext();
    const values = await ask("批量重命名", "模板支持 {stem} 原名、{name} 原文件名、{n} 编号和 {number} 补零编号。", [
      {label:"方式", value:"template", options:[["template", "按模板编号"], ["replace", "查找替换"], ["affix", "添加前后缀"], ["case", "大小写转换"]]},
      {label:"命名模板", value:"{stem}_{n}", required:true, when:"template"},
      {label:"起始编号", type:"number", value:1, min:0, max:999999, required:true, when:"template"},
      {label:"编号步长", type:"number", value:1, min:1, max:999999, required:true, when:"template"},
      {label:"补零位数", type:"number", value:0, min:0, max:12, required:true, when:"template"},
      {label:"查找", required:true, when:"replace"}, {label:"替换为", when:"replace"},
      {label:"前缀", when:"affix"}, {label:"后缀", when:"affix"},
      {label:"转换方式", value:"lower", options:[["lower", "小写"], ["upper", "大写"], ["title", "单词首字母大写"]], when:"case"}
    ], "预览重命名");
    if (!values) return;
    const [mode, template, start, step, pad, find, replace, prefix, suffix, letterCase] = values;
    await fileOperation("rename", {batch:{mode, template, start:Number(start), step:Number(step), pad:Number(pad), find, replace, prefix, suffix, case:letterCase}});
  });
  useNative("rb-context-delete", async () => { closeContext(); await fileOperation("delete"); });
  async function copyBrowserSelection(cut, key = "") {
    if (!api?.SetCardBrowserClipboard) return;
    const ids = key ? [] : selectedIDs();
    if (!key && !ids.length) return;
    await api.SetCardBrowserClipboard(ids, key, cut);
    tell(`已${cut ? "剪切" : "复制"}${key ? "文件夹" : ` ${ids.length} 张卡片`}。`);
  }

  async function pasteBrowserSelection(key) {
    if (key && api?.PreviewCardBrowserPaste) await commitPlan(await api.PreviewCardBrowserPaste(key));
  }

  for (const [button, cut] of [["rb-context-copy", false], ["rb-context-cut", true]]) {
    useNative(button, async () => {
      closeContext();
      await copyBrowserSelection(cut, contextFolder);
    });
  }
  useNative("rb-context-paste", async () => {
    closeContext();
    await pasteBrowserSelection(contextFolder || (contextCard && parentFolderKey(contextCard)));
  });
  useNative("rb-context-remove-root", async () => {
    closeContext();
    const root = contextFolder.split("|")[0];
    if (root && api?.RemoveCardBrowserRoot && await ask("移出浏览器", `将此文件夹移出卡片浏览器。\n${root}`, [], "移出")) {
      await api.RemoveCardBrowserRoot(root);
      await updateScan();
      await selectFilter("all");
    }
  });
  async function createBrowserFolder(sibling) {
    closeContext();
    const divider = contextFolder.indexOf("|");
    const prefix = divider < 0 ? "" : contextFolder.slice(0, divider + 1);
    const key = sibling ? prefix + parentOf(contextFolder.slice(divider + 1)) : contextFolder;
    const value = await ask(sibling ? "创建同级文件夹" : "创建文件夹", absolute(key), [{label:"新文件夹名", required:true}], "创建");
    if (value && api?.CreateCardBrowserFolder) { await api.CreateCardBrowserFolder(key, value[0]); await updateScan(); }
  }
  useNative("rb-context-new-folder", () => createBrowserFolder(false));
  useNative("rb-context-new-sibling", () => createBrowserFolder(true));
  for (const [id, action] of [["favorite", "favorite"], ["unfavorite", "unfavorite"], ["background", "background"], ["clear-color", "clear"]]) {
    useNative(`rb-context-${id}`, async () => {
      closeContext();
      if (!api?.SetCardBrowserFolderMark) return;
      const key = contextFolder;
      const mark = folderPreferences.marks[folderPathKey(contextFile)] || {};
      let color = "";
      if (action === "favorite" || action === "background") {
        const favorite = action === "favorite";
        const title = favorite ? "设置收藏文字颜色" : "设置背景颜色";
        const value = await ask(title, contextFile, [{label:"颜色", type:"color", value:(favorite ? mark.text_color : mark.bg_color) || (favorite ? "#f6c85f" : "#314259")}], "保存");
        if (!value) return;
        color = value[0];
      }
      await api.SetCardBrowserFolderMark(key, action, color);
      await reloadFolderPreferences();
      renderFolders();
    });
  }
  for (const [id, title, locations] of [["favorites", "收藏夹", favoriteFolders], ["recent", "最近位置", () => folderPreferences.recent.slice(0, 12)]]) {
    useNative(`rb-context-${id}`, async () => {
      closeContext();
      const paths = locations();
      if (!paths.length) return;
      const value = await ask(title, "", [{label:"文件夹", options:paths.map(path => [path, path])}], "打开");
      if (!value) return;
      const path = value[0];
      const target = folderPathKey(path);
      const roots = scan.roots?.length ? scan.roots : [scan.root].filter(Boolean);
      const root = roots.filter(value => target === folderPathKey(value) || target.startsWith(folderPathKey(value).replace(/\/$/, "") + "/")).sort((a, b) => b.length - a.length)[0];
      if (!root) {
        if (!api?.AddCardFolders) return;
        await api.AddCardFolders([path]);
        await updateScan();
        await openBrowserFolder(`${path}|.`);
        return;
      }
      const prefix = scan.roots?.length ? `${root}|` : "";
      const relative = path.slice(root.length).replace(/^[\\/]+/, "").replaceAll("\\", "/") || ".";
      expanded.add(prefix + ".");
      for (let parent = relative; parent !== "."; parent = parentOf(parent)) expanded.add(prefix + parent);
      await openBrowserFolder(prefix + relative);
    });
  }
  useNative("rb-context-rename-folder", async () => {
    closeContext();
    const key = contextFolder;
    const reply = await ask("重命名文件夹", contextFile, [{label:"新名称",value:folderName(key),required:true}], "重命名");
    if (reply && api?.EditCardBrowserFolder) {
      await api.EditCardBrowserFolder(key,reply[0],false);
      await selectFilter("all");
      await updateScan();
    }
  });
  useNative("rb-context-delete-folder", async () => {
    closeContext();
    const key = contextFolder;
    if (api?.EditCardBrowserFolder && await ask("删除文件夹", `将此文件夹移入回收站。\n${contextFile}`, [], "移入回收站")) {
      await api.EditCardBrowserFolder(key,"",true);
      await selectFilter("all");
      await updateScan();
    }
  });
  useNative("rb-context-history", async () => {
    closeContext();
    const history = await api?.CardBrowserHistory?.() || [];
    const summary = item => `${new Date(item.date*1000).toLocaleString()} · ${actionNames[item.action]} · 完成 ${item.count} 项，跳过 ${item.skipped} 项`;
    const text = history.map(item => summary(item) + (item.issues?.length ? `\n${item.issues.join("\n")}` : "")).join("\n") || "暂无文件操作记录。";
    const options = history.flatMap(item => [
      ...(item.retryable && api?.PreviewCardBrowserRetry ? [[`retry|${item.id}`, `重试失败项 · ${summary(item)}`]] : []),
      ...(item.undoable && api?.UndoCardBrowserOperation ? [[`undo|${item.id}`, `撤销 · ${summary(item)}`]] : [])
    ]);
    if (options.length) {
      const choice = await ask("最近操作", text, [{label:"选择操作", options}], "继续");
      if (!choice) return;
      const [action, id] = choice[0].split("|");
      if (action === "retry") await commitPlan(await api.PreviewCardBrowserRetry(id));
      else if (await ask("撤销文件操作", "还原移动和改名，或将复制的文件移入回收站。", [], "确认撤销")) {
        const result = await api.UndoCardBrowserOperation(id);
        await updateScan();
        showDialog("撤销文件操作", [`已撤销 ${result.count} 项。`, ...(result.issues || [])].join("\n"));
      }
    } else showDialog("最近操作", text);
  });
  useNative("rb-context-deps", async () => {
    closeContext();
    const card = contextCard;
    if (!card || !api?.CompletionCheck) return;
    const report = await api.CompletionCheck([{path:cardPath(card), name:card.name, kind:card.kind, game:card.game}]);
    const rows = report.rows.map(row => `${row.name || row.guid} · ${row.local}`);
    showDialog("查看依赖", [...rows, ...(report.warnings || [])].join("\n") || "未发现需要检查的依赖。");
  });

  function renderDuplicates() {
    const cards = duplicateGroups.flatMap(group => group.cards.filter(card => !copiesOnly || group.keep !== card.id));
    const search = get("search").value.trim().toLowerCase();
    listing = {...previousListing, cards:cards.filter(card => !search || card.file.toLowerCase().includes(search)), page:1, pages:1};
    get("rb-duplicate-count").textContent = `重复组 ${duplicateGroups.length} · 建议副本 ${duplicateGroups.reduce((sum, group) => sum + group.cards.length - 1, 0)} 张`;
    renderListing(true);
  }
  function leaveDuplicates() {
    showingDuplicates = false;
    copiesOnly = false;
    listing = previousListing;
    previousListing = null;
    get("rb-duplicate-bar").hidden = true;
    get("rb-duplicate-only").setAttribute("aria-pressed", "false");
  }
  useNative("rb-duplicates", async () => {
    get("rb-cleanup-menu").hidePopover();
    if (!api?.FindCardBrowserDuplicates) { showToolEntry("查找重复卡片"); return; }
    tell("正在校验卡片内容…");
    duplicateGroups = await api.FindCardBrowserDuplicates({query:get("search").value,filter,folder,recursive}) || [];
    tell("");
    if (!duplicateGroups.length) { showDialog("查找重复卡片", "未找到完全相同的卡片。"); return; }
    if (!showingDuplicates) previousListing = listing;
    showingDuplicates = true;
    clearSelection();
    get("rb-duplicate-bar").hidden = false;
    renderDuplicates();
  });
  get("rb-duplicate-only").onclick = () => {
    copiesOnly = !copiesOnly;
    get("rb-duplicate-only").setAttribute("aria-pressed", String(copiesOnly));
    clearSelection();
    renderDuplicates();
  };
  useNative("rb-duplicate-exit", async () => { leaveDuplicates(); clearSelection(); await reload(); });
  useNative("rb-duplicate-delete", async () => {
    if (api?.PreviewCardBrowserDuplicateRemoval) await commitPlan(await api.PreviewCardBrowserDuplicateRemoval());
  });
  useNative("rb-context-keep", async () => {
    closeContext();
    if (!contextCard) return;
    const group = duplicateGroups.find(item => item.cards.some(card => card.id===contextCard.id));
    if (group && api?.SetCardBrowserDuplicateKeep) {
      await api.SetCardBrowserDuplicateKeep(group.id, contextCard.id);
      group.keep = contextCard.id;
      renderDuplicates();
    }
  });

  async function editSelectedTag(name, add) {
    if (!api?.SetCardBrowserTag) { showToolEntry("卡片标签"); return; }
    await api.SetCardBrowserTag(selectedIDs(), name, add);
    await reload();
    await refreshTagSettings();
  }
  useNative("rb-tag-card", async () => {
    const value = await ask("添加标签", "", [{label:"标签名称", required:true}], "添加");
    if (value) await editSelectedTag(value[0], true);
  });
  useNative("rb-add-tag-group", async () => {
    const value = await ask("新建分组", "", [{label:"分组名称", required:true}, {label:"说明"}], "新建");
    if (value && api?.SetCardBrowserTagGroup) {
      await api.SetCardBrowserTagGroup("", {name:value[0],description:value[1],tags:[]});
      await refreshTagSettings();
    }
  });

  async function refreshTagSettings() {
    if (api?.CardBrowserTags) {
      const state = await api.CardBrowserTags();
      tagSettings = {counts:state.counts || {}, groups:state.groups || [], favorites:state.favorites || [], tagged:state.tagged || 0};
    }
    get("rb-tag-count").textContent = Object.keys(tagSettings.counts).length;
    renderTagItems();
  }

  function renderTagItems() {
    const labels = Object.keys(tagSettings.counts).sort((a,b)=>a.localeCompare(b,"zh-CN"));
    get("rb-tags-title").textContent = `标签树 (${labels.length})`;
    for (const item of get("rb-tags-panel").querySelectorAll("[data-rb-tag-filter]")) {
      item.classList.toggle("active", item.dataset.rbTagFilter === selectedTagGroup);
      item.setAttribute("aria-pressed", String(item.dataset.rbTagFilter === selectedTagGroup));
      item.lastElementChild.textContent = item.dataset.rbTagFilter === "all" ? labels.length : tagSettings.favorites.length;
      item.onclick = () => { selectedTagGroup=item.dataset.rbTagFilter; renderTagItems(); };
    }
    get("rb-tag-groups").replaceChildren(...tagSettings.groups.map(group => {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "rb-tree-row";
      row.classList.toggle("active", selectedTagGroup === group.name);
      const name = document.createElement("span"), count = document.createElement("span");
      name.textContent = group.name;
      count.textContent = group.tags?.length || 0;
      row.append(name, count);
      row.onclick = () => { selectedTagGroup=group.name; renderTagItems(); };
      row.oncontextmenu = event => {
        event.preventDefault();
        void run(async () => {
          const value = await ask("编辑标签分组", "", [{label:"分组名称", value:group.name, required:true},
            {label:"说明",value:group.description || ""}, {label:"删除此分组", type:"checkbox"}], "保存");
          if (!value) return;
          await api.SetCardBrowserTagGroup(group.name, {name:value[2] ? "" : value[0],description:value[1],tags:group.tags || []});
          selectedTagGroup = "all";
          await refreshTagSettings();
        });
      };
      return row;
    }));
    const group = tagSettings.groups.find(item => item.name === selectedTagGroup);
    const scope = selectedTagGroup === "common" ? tagSettings.favorites : group?.tags || labels;
    const query = get("rb-tag-search").value.trim().toLowerCase();
    const visible = scope.filter(name => name.toLowerCase().includes(query));
    get("rb-tag-empty").hidden = visible.length > 0;
    get("rb-tag-empty").textContent = query ? "没有匹配的标签" : "还没有标签。选中资源后，在详情标签区域添加标签。";
    get("rb-tag-items").replaceChildren(...visible.map(name => {
      const cell = document.createElement("div");
      cell.className = "rb-tag-item";
      const button = document.createElement("button"), favorite = document.createElement("button");
      const active = tagSettings.favorites.includes(name);
      button.type = favorite.type = "button";
      button.textContent = `${name} (${tagSettings.counts[name] || 0})`;
      favorite.textContent = active ? "★" : "☆";
      favorite.setAttribute("aria-label", `${active ? "取消收藏" : "收藏"} ${name}`);
      button.onclick = () => run(() => selectFilter(`tag:${name}`));
      favorite.onclick = () => run(async () => { await api.SetCardBrowserFavoriteTag(name, !active); await refreshTagSettings(); });
      button.oncontextmenu = event => {
        event.preventDefault();
        void run(async () => {
          const options = [["rename","重命名标签"], ["delete","删除标签"]];
          if (tagSettings.groups.length) options.push(["group","添加到分组"]);
          const action = await ask("标签操作", name, [{label:"操作",options}]);
          if (!action) return;
          if (action[0] === "rename") {
            const replacement = await ask("重命名标签", name, [{label:"新标签名称",value:name,required:true}], "重命名");
            if (replacement) { await api.EditCardBrowserTag(name,replacement[0]); await refreshTagSettings(); }
            return;
          }
          if (action[0] === "delete") {
            if (await ask("删除标签", `从已有卡片中移除标签「${name}」。`, [], "删除")) {
              await api.EditCardBrowserTag(name,"");
              await refreshTagSettings();
            }
            return;
          }
          const choice = await ask("添加标签到分组", name, [{label:"分组",options:tagSettings.groups.map(item=>[item.name,item.name])}], "添加");
          if (!choice) return;
          const target = tagSettings.groups.find(item => item.name === choice[0]);
          if (target) {
            await api.SetCardBrowserTagGroup(target.name, {...target,tags:[...new Set([...(target.tags || []),name])]});
            await refreshTagSettings();
          }
        });
      };
      cell.append(button, favorite);
      return cell;
    }));
  }
  get("rb-tag-search").oninput = renderTagItems;
  get("rb-card-info").onclick = () => {
    const card = [...selected.values()][0];
    if (card) showDialog("角色卡详细信息", `${filename(card)}\n${cardPath(card)}\n${card.width} × ${card.height} · ${formatBytes(card.bytes)}`);
  };

  function navigate(name) { document.querySelector(`[data-module="${name}"]`).click(); }
  const paths = (kind) => [...selected.values()].filter(card => !kind || card.kind === kind).map(cardPath);
  useNative("rb-edit-card", async () => {
    if (window.onionEditorNative && paths("character").length) {
      await window.onionEditorNative.load(paths("character")[0]);
      navigate("editor");
    }
  });
  useNative("send-card-to-editor", async () => {
    if (window.onionEditorNative && await window.onionEditorNative.enqueue(paths("character"))) navigate("editor");
  });
  useNative("send-card-to-plugins", () => {
    if (!window.onionPluginUI) return;
    for (const path of paths()) window.onionPluginUI.enqueueCard(path);
    navigate("plugins");
  });
  useNative("send-card-to-scene", () => {
    const scene = paths("scene")[0];
    if (!scene) return;
    get("scenes-page").dispatchEvent(new CustomEvent("onion:scene-select", {detail:scene}));
    navigate("scenes");
  });
  useNative("rb-send-share", async () => {
    if (!api?.ShareInspectQueue || !window.onionShareUI) return;
    await window.onionShareUI.addCards(paths());
    navigate("share");
  });
  useNative("rb-send-mods", () => {
    if (!window.onionCompletionNative) return;
    get("completion-page").dispatchEvent(new CustomEvent("onion:completion-drop", {detail:paths()}));
    navigate("completion");
  });
  const sendMenu = get("rb-send-menu");
  sendMenu.addEventListener("click", event => {
    if (event.target.closest("button") && sendMenu.matches(":popover-open")) sendMenu.hidePopover();
  });

  get("close-detail").onclick = () => {
    inspector.classList.remove("is-open");
    cardTile(focusedCard)?.focus();
  };
  document.addEventListener("keydown", event => {
    if (page.hidden) return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "f") { event.preventDefault(); search.focus(); }
    if (event.ctrlKey && !event.altKey && !event.repeat && !document.querySelector("dialog[open]") &&
        !event.target.closest?.("input, textarea, select, [contenteditable]") && !window.getSelection()?.toString()) {
      const key = event.key.toLowerCase();
      const focusedFolder = event.target.closest?.("[data-folder-id]")?.dataset.folderId || "";
      const card = selected.get(focusedCard) || selected.values().next().value;
      if ((key === "c" || key === "x") && api?.SetCardBrowserClipboard &&
          (focusedFolder ? !registeredRoot(focusedFolder) : selected.size)) {
        event.preventDefault();
        void run(() => copyBrowserSelection(key === "x", focusedFolder));
      }
      if (key === "v" && api?.PreviewCardBrowserPaste) {
        const target = focusedFolder || (card && parentFolderKey(card)) || folder || (scan.root && (scan.roots?.length ? `${scan.root}|.` : "."));
        if (target) {
          event.preventDefault();
          void run(() => pasteBrowserSelection(target));
        }
      }
    }
    if (event.key === "Escape" && !page.querySelector(".rb-popover:popover-open") &&
        inspector.classList.contains("is-open") && get("close-detail").getClientRects().length) get("close-detail").click();
  });

  get("pick").disabled = !api?.ChooseFolder;
  if (api?.Status) void run(updateScan);
})();
