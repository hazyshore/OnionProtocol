(() => {
  const get = (id) => document.getElementById(id);
  const api = window.onionDesktopApp;
  const page = get("share-page");
  const tabbar = page.querySelector('[role="tablist"]');
  const tabs = Array.from(tabbar.querySelectorAll('[role="tab"]'));
  const queue = new Map();
  const queueList = get("share-queue-list");
  const queueChooser = get("share-choose-cards");
  const feedback = get("share-feedback");
  let currentCard;
  let queueRevision = 0;
  let thumbnailWork = Promise.resolve();

  function selectTab(tab) {
    for (const item of tabs) {
      const selected = item === tab;
      item.setAttribute("aria-selected", String(selected));
      item.tabIndex = selected ? 0 : -1;
      get(item.getAttribute("aria-controls")).hidden = !selected;
    }
    setFeedback("");
    page.scrollTop = 0;
  }

  tabbar.addEventListener("click", (event) => {
    const tab = event.target.closest('[role="tab"]');
    if (tab) selectTab(tab);
  });
  tabbar.addEventListener("keydown", (event) => {
    const index = tabs.indexOf(event.target);
    if (index < 0) return;
    const target = {ArrowRight: (index + 1) % tabs.length, ArrowLeft: (index + tabs.length - 1) % tabs.length,
      Home: 0, End: tabs.length - 1}[event.key];
    if (target === undefined) return;
    event.preventDefault();
    selectTab(tabs[target]);
    tabs[target].focus();
  });

  function setFeedback(message) {
    feedback.textContent = message;
    feedback.hidden = !message;
  }

  async function run(action) {
    setFeedback("");
    try {
      if (!api) throw new Error("请在洋葱协议 V3 桌面版中选择本地文件或文件夹。");
      await action();
    } catch (error) {
      const message = String(error?.message || error);
      setFeedback(message.includes("context canceled") ? "操作已取消。" : message);
    }
  }

  function updateQueue() {
    const count = queue.size;
    const card = queue.get(currentCard);
    get("share-queue-count").textContent = card
      ? count + " 张｜当前：" + card.name
      : "队列：" + count + " 张 PNG 卡片";
    queueChooser.hidden = count > 0;
    queueList.hidden = count === 0;
    get("share-package-generate").disabled = count === 0;
    page.dispatchEvent(new Event("onion:share-queue"));
  }

  function selectCard(key) {
    queue.get(currentCard)?.select.setAttribute("aria-pressed", "false");
    currentCard = key;
    queue.get(key)?.select.setAttribute("aria-pressed", "true");
    updateQueue();
  }

  async function showThumbnail(thumb, path) {
    if (!thumb.isConnected) return;
    const encoded = await api.ShareCardThumbnail(path);
    if (!encoded || !thumb.isConnected) return;
    const bytes = Uint8Array.from(atob(encoded), (char) => char.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], {type: "image/png"}));
    const img = document.createElement("img");
    img.alt = "";
    const release = () => URL.revokeObjectURL(url);
    img.addEventListener("load", release, {once: true});
    img.addEventListener("error", release, {once: true});
    img.src = url;
    thumb.replaceChildren(img);
  }

  const thumbnails = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      thumbnails.unobserve(entry.target);
      const card = queue.get(entry.target.dataset.pathKey);
      if (card) thumbnailWork = thumbnailWork.then(() => showThumbnail(entry.target, card.path)).catch(() => {});
    }
  }, {root: queueList});

  function addQueueItem(card, key) {
    const row = document.createElement("li");
    row.className = "share-queue-item";
    const select = document.createElement("button");
    select.type = "button";
    select.className = "share-queue-select";
    select.title = card.path;
    select.setAttribute("aria-pressed", "false");
    select.setAttribute("aria-label", card.name);
    select.addEventListener("click", () => selectCard(key));
    const thumb = document.createElement("span");
    thumb.className = "share-queue-thumb";
    thumb.dataset.pathKey = key;
    thumb.textContent = {character: "角色卡", coordinate: "服装卡", scene: "场景卡"}[card.kind] || "PNG";
    const name = document.createElement("span");
    name.className = "share-queue-name";
    name.textContent = card.name;
    select.append(thumb, name);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "share-button share-queue-remove";
    remove.textContent = "×";
    remove.setAttribute("aria-label", "从队列中移除 " + card.name);
    remove.addEventListener("click", () => {
      const next = row.nextElementSibling || row.previousElementSibling;
      thumbnails.unobserve(thumb);
      row.remove();
      queue.delete(key);
      if (currentCard === key) currentCard = undefined;
      updateQueue();
      (next?.firstElementChild || queueChooser).focus();
    });
    row.append(select, remove);
    queue.set(key, {...card, thumb, select});
    queueList.append(row);
    thumbnails.observe(thumb);
  }

  async function addCards(paths) {
    if (!paths?.length) return;
    const revision = queueRevision;
    setFeedback("正在识别卡片…");
    const cards = await api.ShareInspectQueue(paths);
    if (revision !== queueRevision) return;
    let added = 0;
    for (const card of cards) {
      const key = card.path.toLowerCase();
      if (!queue.has(key)) {
        addQueueItem(card, key);
        added++;
      }
    }
    updateQueue();
    if (!get("share-package").hidden) {
      setFeedback(added ? "" : cards.length ? "这些卡片已在队列中。" : "未找到可识别的 KK / KKS PNG 卡片。");
    }
  }

  queueChooser.addEventListener("click", () => run(async () => addCards(await api.ShareChooseFiles("cards"))));
  get("share-clear-queue").addEventListener("click", () => {
    queueRevision++;
    thumbnails.disconnect();
    queueList.replaceChildren();
    queue.clear();
    currentCard = undefined;
    setFeedback("");
    updateQueue();
  });

  async function selectImportSource(path) {
    const input = get("share-import-source");
    input.value = path;
    input.title = path;
    await window.onionShareWorkflows.refreshImport();
  }

  async function selectLedgerFiles(paths) {
    await window.onionShareWorkflows.loadLedgers(paths);
    const input = get("share-ledger-files");
    input.value = paths.length <= 2 ? paths.join("；") : "已选择 " + paths.length + " 个账本";
    input.title = paths.join("\n");
  }

  for (const button of page.querySelectorAll("[data-share-files]")) {
    button.addEventListener("click", () => run(async () => {
      const purpose = button.dataset.shareFiles;
      const paths = await api.ShareChooseFiles(purpose);
      if (!paths?.length) return;
      if (purpose === "baseline") {
        await api.ShareValidateBaseline(paths[0]);
        for (const id of ["share-package-baseline", "share-organize-baseline"]) {
          const input = get(id);
          input.value = paths[0];
          input.title = paths[0];
          input.dispatchEvent(new Event("change"));
        }
      } else if (purpose === "package") await selectImportSource(paths[0]);
      else await selectLedgerFiles(paths);
    }));
  }

  function updateFolderField(field, path) {
    if (field instanceof HTMLSelectElement) {
      const match = Array.from(field.options).find((option) => option.value.toLowerCase() === path.toLowerCase());
      match?.remove();
      field.add(new Option(path, path), 1);
      if (field.options.length > 11) field.remove(11);
    }
    field.value = path;
    field.title = path;
    field.dispatchEvent(new Event("change", {bubbles: true}));
  }

  for (const button of page.querySelectorAll("[data-share-folder]")) {
    button.addEventListener("click", () => run(async () => {
      const path = await api.ShareChooseFolder(button.getAttribute("aria-label") || button.textContent);
      if (!path) return;
      const id = button.dataset.shareFolder;
      if (id === "share-import-source") await selectImportSource(path);
      else updateFolderField(get(id), path);
    }));
  }

  for (const button of page.querySelectorAll("[data-share-open]")) {
    const field = get(button.dataset.shareOpen);
    const refresh = () => {
      delete button.dataset.recentOutput;
      button.disabled = !field.value.trim();
    };
    field.addEventListener("input", refresh);
    field.addEventListener("change", refresh);
    button.addEventListener("click", () => run(() => api.ShareOpenFolder(button.dataset.recentOutput || field.value)));
  }

  const cards = get("cards-page");
  let cardDrop;
  cards.addEventListener("drop", event => {
    if (!event.dataTransfer.types.includes("Files")) return;
    const target = event.target.closest(".rb-folder-row");
    cardDrop = {x:event.clientX, y:event.clientY, destination:target?.dataset.folderId, move:event.shiftKey, control:event.ctrlKey, forced:event.shiftKey || event.ctrlKey};
  }, {capture:true});
  window.runtime?.OnFileDrop?.((x, y, paths) => {
    if (!cards.hidden && paths?.length) {
      const sameDrop = cardDrop && cardDrop.x === x && cardDrop.y === y;
      const destination = document.elementFromPoint(x, y)?.closest(".rb-folder-row")?.dataset.folderId;
      const detail = sameDrop ? {...cardDrop, paths} : {paths, destination};
      cardDrop = undefined;
      cards.dispatchEvent(new CustomEvent("onion:card-browser-drop", {detail}));
      return;
    }
    const archive = get("unpack-page");
    if (!archive.hidden && paths?.length) {
      const queue = document.elementFromPoint(x, y)?.closest("[data-archive-queue]");
      if (queue) archive.dispatchEvent(new CustomEvent("onion:archive-drop", {detail:{mode:queue.dataset.archiveQueue, paths}}));
      return;
    }
    const scenes = get("scenes-page");
    if (!scenes.hidden && paths?.length) {
      scenes.dispatchEvent(new CustomEvent("onion:scene-drop", {detail: paths}));
      return;
    }
    const plugins = document.getElementById("plugins-page");
    if (!plugins.hidden && paths?.length) {
      plugins.dispatchEvent(new CustomEvent("onion:plugin-package-drop", {detail: paths}));
      return;
    }
    const completion = document.getElementById("completion-page");
    if (completion && !completion.hidden && paths?.length && window.onionCompletionNative) {
      completion.dispatchEvent(new CustomEvent("onion:completion-drop",{detail:paths}));
      return;
    }
    const editor = document.getElementById("editor-page");
    if (editor && !editor.hidden && paths?.length) {
      const target = document.elementFromPoint(x,y)?.closest("[data-editor-drop]")?.dataset.editorDrop;
      editor.dispatchEvent(new CustomEvent("onion:editor-file-drop",{detail:{paths,target}}));
      return;
    }
    const target = document.elementFromPoint(x, y)?.closest("[data-share-drop]");
    if (!target || page.hidden || target.hidden || !paths?.length) return;
    run(async () => {
      if (target.dataset.shareDrop === "cards") await addCards(paths);
      else await selectImportSource(await api.ShareFindImportSource(paths));
    });
  }, true);

  const importMode = get("share-import-mode");
  importMode.addEventListener("change", () => {
    const disabled = importMode.value !== "folder";
    const target = get("share-import-target");
    target.disabled = disabled;
    page.querySelector('[data-share-folder="share-import-target"]').disabled = disabled;
  });

  function buildTable(frame, columns, sortable, rows = []) {
    const table = document.createElement("table");
    table.className = "share-table";
    const colgroup = document.createElement("colgroup");
    table.append(colgroup);
    const header = table.createTHead().insertRow();
    const tbody = table.createTBody();
    const collator = new Intl.Collator("zh-CN", {numeric: true});
    let ascending = false;
    let sortIndex = 0;
    function render() {
      const ordered = sortable ? rows.slice().sort((a, b) =>
        collator.compare(String(a[sortIndex] ?? ""), String(b[sortIndex] ?? "")) * (ascending ? 1 : -1)) : rows;
      const fragment = document.createDocumentFragment();
      for (const values of ordered) {
        const row = document.createElement("tr");
        for (const value of values) {
          const cell = row.insertCell();
          cell.textContent = value ?? "";
          cell.title = cell.textContent;
        }
        fragment.append(row);
      }
      tbody.replaceChildren(fragment);
    }
    let active;
    for (const [index, [label, width]] of columns.entries()) {
      const column = document.createElement("col");
      column.style.width = width + "px";
      colgroup.append(column);
      const cell = document.createElement("th");
      cell.scope = "col";
      if (sortable) {
        const sorting = document.createElement("button");
        sorting.type = "button";
        sorting.textContent = label;
        sorting.setAttribute("aria-label", label);
        if (!active) {
          active = cell;
          cell.setAttribute("aria-sort", "descending");
        }
        sorting.addEventListener("click", () => {
          ascending = cell !== active || !ascending;
          sortIndex = index;
          active.removeAttribute("aria-sort");
          active = cell;
          cell.setAttribute("aria-sort", ascending ? "ascending" : "descending");
          render();
        });
        cell.append(sorting);
      } else cell.textContent = label;
      const grip = document.createElement("span");
      grip.className = "share-column-grip";
      grip.addEventListener("pointerdown", (event) => {
        if (event.button !== 0) return;
        event.preventDefault();
        const start = event.clientX;
        const initialWidth = cell.getBoundingClientRect().width;
        grip.setPointerCapture(event.pointerId);
        grip.onpointermove = (move) => { column.style.width = Math.max(55, initialWidth + move.clientX - start) + "px"; };
        grip.onlostpointercapture = () => { grip.onpointermove = null; };
      });
      cell.append(grip);
      header.append(cell);
    }
    render();
    frame.replaceChildren(table);
  }

  const organizeTables = {
    repository: [["文件名",250],["类型",96],["名称",190],["操作",140],["大小",90],["状态",130],["完整路径",440]],
    cleanup: [["文件",180],["类型",90],["游戏",80],["代际",90],["作者/角色",140],["分类依据",180],["目标路径",360],["大小",100],["状态",110],["错误/警告",260]]
  };
  const organizeMode = get("share-organize-mode");
  function changeOrganizeMode() {
    const mode = organizeMode.value;
    get("share-organize-repository").hidden = mode !== "repository";
    get("share-organize-cleanup").hidden = mode !== "cleanup";
    buildTable(get("share-organize-results"), organizeTables[mode], true);
  }
  organizeMode.addEventListener("change", changeOrganizeMode);
  changeOrganizeMode();
  const ledgerTotalColumns = [["状态",88],["GUID",190],["名称",220],["版本",86],["作者",130],["游戏",76],["持有人",260],["文件名",260]];
  const ledgerDiffColumns = [["差异 / 分组",210],["GUID",190],["名称",230],["版本",86],["持有人 / 来源",240],["文件名",230]];
  buildTable(get("share-total-results"), ledgerTotalColumns, true);
  buildTable(get("share-diff-results"), ledgerDiffColumns, false);

  const authorMode = get("share-author-grouping");
  const rulesButton = get("share-edit-author-rules");
  const rulesDialog = get("share-author-dialog");
  const authorEditor = get("share-author-editor");
  const authorError = get("share-author-error");
  let rules = "Yimeng\nNumb\nDecopong";
  authorMode.addEventListener("change", () => { rulesButton.hidden = authorMode.value !== "rules"; });
  rulesButton.addEventListener("click", () => {
    authorEditor.value = rules;
    authorError.hidden = true;
    rulesDialog.showModal();
    authorEditor.focus();
  });
  get("share-author-cancel").addEventListener("click", () => rulesDialog.close());

  function validateRules(value) {
    const aliases = new Map();
    const lines = value.split(/\r?\n/);
    const fold = (text) => text.normalize("NFKC").toLowerCase();
    for (const [index, line] of lines.entries()) {
      if (!line.trim()) continue;
      const parts = line.split("|").map((entry) => entry.trim());
      const name = parts[0];
      if (parts.some((entry) => !entry) || Array.from(name).length > 80 || /[<>:"/\\?*\x00-\x1f]|[. ]$/.test(name)
        || /^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?$/i.test(name)) return "第 " + (index + 1) + " 行格式或作者目录名无效。";
      for (const alias of parts) {
        const key = fold(alias);
        if (aliases.has(key) && aliases.get(key) !== fold(name)) return "别名「" + alias + "」属于多个作者，请修改。";
        aliases.set(key, fold(name));
      }
    }
    return "";
  }

  get("share-author-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const invalid = validateRules(authorEditor.value);
    authorError.textContent = invalid;
    authorError.hidden = !invalid;
    if (invalid) return;
    rules = authorEditor.value;
    rulesDialog.close();
    get("share-organize").dispatchEvent(new Event("onion:share-rules"));
  });

  const ledgerToggle = get("share-ledger-toggle");
  const ledgerPanes = get("share-ledger-panes");
  const ledgerDivider = get("share-ledger-divider");
  ledgerToggle.addEventListener("click", () => {
    const collapse = ledgerToggle.getAttribute("aria-expanded") === "true";
    ledgerToggle.setAttribute("aria-expanded", String(!collapse));
    ledgerToggle.textContent = collapse ? "› 显示总账本" : "‹ 隐藏总账本";
    ledgerPanes.dataset.collapsed = String(collapse);
    get("share-ledger-total").hidden = collapse;
    ledgerDivider.hidden = collapse;
  });

  let split = 51;
  function resizeLedger(percent) {
    split = Math.round(Math.max(25, Math.min(75, percent)));
    ledgerDivider.setAttribute("aria-valuenow", String(split));
    ledgerPanes.style.setProperty("--share-total-width", split + "fr");
    ledgerPanes.style.setProperty("--share-diff-width", (100 - split) + "fr");
  }
  ledgerDivider.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    ledgerDivider.setPointerCapture(event.pointerId);
    ledgerDivider.onpointermove = (move) => {
      const bounds = ledgerPanes.getBoundingClientRect();
      resizeLedger((move.clientX - bounds.left) * 100 / bounds.width);
    };
    ledgerDivider.onlostpointercapture = () => { ledgerDivider.onpointermove = null; };
  });
  ledgerDivider.addEventListener("keydown", (event) => {
    const next = {ArrowLeft: split - 5, ArrowRight: split + 5, Home: 25, End: 75}[event.key];
    if (next === undefined) return;
    event.preventDefault();
    resizeLedger(next);
  });
  window.onionShareUI = {get, api, run, setFeedback, buildTable, organizeTables, ledgerTotalColumns, addCards,
    ledgerDiffColumns, showThumbnail, updateFolderField, rules: () => rules,
    setRules: (value) => { rules = value; }, paths: () => Array.from(queue.values(), (card) => card.path),
    currentPath: () => queue.get(currentCard)?.path || queue.values().next().value?.path};
})();

