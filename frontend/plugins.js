(() => {
  const get = id => document.getElementById(id);
  const page = get("plugins-page");
  const game = get("plugin-game");
  const workspaceStatus = get("plugin-workspace-status");
  const tabs = Array.from(page.querySelectorAll('[role="tab"]'));
  const submissionDirectory = get("plugin-submission-directory");
  const submissionDetail = get("plugin-submission-detail");
  const requirements = new Map();
  const native = Boolean(window.onionDesktopApp?.PluginScan);

  function selectTab(tab, focus = false) {
    for (const candidate of tabs) {
      const selected = candidate === tab;
      candidate.setAttribute("aria-selected", String(selected));
      candidate.tabIndex = selected ? 0 : -1;
      get(candidate.getAttribute("aria-controls")).hidden = !selected;
    }
    if (focus) tab.focus();
    page.dispatchEvent(new CustomEvent("onion:plugin-tab",{detail:tab.id}));
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => selectTab(tab));
    tab.addEventListener("keydown", event => {
      const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
      const next = event.key === "Home" ? tabs[0] : event.key === "End" ? tabs.at(-1)
        : step ? tabs[(index + step + tabs.length) % tabs.length] : undefined;
      if (next) {
        event.preventDefault();
        selectTab(next, true);
      }
    });
  });

  const submissionHint = "扫描后，这里会逐项显示识别到的插件 GUID 和版本。";
  const workspaceHint = workspaceStatus.textContent;
  const gameName = () => game.value.toUpperCase();
  if (!native) {
  game.addEventListener("change", () => {
    get("plugin-path").textContent = "尚未读取 " + gameName() + " 的 BepInEx 目录。";
    workspaceStatus.textContent = workspaceHint;
    if (submissionDirectory.value) {
      submissionDirectory.value = "";
      submissionDetail.firstElementChild.textContent = submissionHint;
      get("plugin-submission-status").textContent = "游戏已切换，请重新选择插件目录。";
    }
  });
  get("plugin-scan").addEventListener("click", () => {
    workspaceStatus.textContent = gameName() + " 插件扫描将在后端接入后可用。";
  });
  get("plugin-open-dir").addEventListener("click", () => {
    workspaceStatus.textContent = "接入后端后可打开 " + gameName() + " 的插件目录。";
  });
  get("plugin-history-open").addEventListener("click", () => get("plugin-history").showModal());
  get("plugin-cloud-refresh").addEventListener("click", () => {
    get("plugin-cloud-status").textContent = "云端索引刷新将在后端接入后可用。";
  });
  get("plugin-submission-recheck").addEventListener("click", () => {
    get("plugin-submission-status").textContent = "上传服务状态检查将在后端接入后可用。";
  });
  }

  const directoryPicker = get("plugin-directory-picker");
  if (!native) get("plugin-submission-choose").addEventListener("click", () => directoryPicker.click());
  directoryPicker.addEventListener("change", () => {
    const folder = directoryPicker.files[0]?.webkitRelativePath.split("/")[0];
    if (folder) {
      submissionDirectory.value = folder;
      submissionDetail.firstElementChild.textContent = "已选择目录。接入后端后可扫描插件并查看 GUID 和版本。";
    }
    directoryPicker.value = "";
  });

  const packagePicker = get("plugin-package-picker");
  const preview = get("plugin-install-preview");
  const packageExtension = /(?:\.dll\.disabled|\.dll|\.dl_|\.zip|\.7z|\.rar)$/i;
  function showPackage(paths) {
    const name = paths.map(path => path.split(/[\\/]/).pop()).find(name => packageExtension.test(name));
    if (!name) {
      workspaceStatus.textContent = "请选择 DLL、ZIP、7z 或 RAR 插件包。";
      return;
    }
    get("plugin-install-source").textContent = gameName() + " · " + name;
    if (!preview.open) preview.showModal();
  }
  if (!native) get("plugin-install").addEventListener("click", () => packagePicker.click());
  packagePicker.addEventListener("change", () => {
    if (packagePicker.files.length) showPackage(Array.from(packagePicker.files, file => file.name));
    packagePicker.value = "";
  });
  if (!native) page.addEventListener("onion:plugin-package-drop", ({ detail }) => showPackage(detail));
  page.addEventListener("dragover", event => {
    if (Array.from(event.dataTransfer?.types || []).includes("Files")) event.preventDefault();
  });
  page.addEventListener("drop", event => {
    if (!Array.from(event.dataTransfer?.types || []).includes("Files")) return;
    event.preventDefault();
    if (!window.runtime?.OnFileDrop) showPackage(Array.from(event.dataTransfer.files, file => file.name));
  });

  const requirementStatus = get("plugin-requirements-status");
  function updateRequirements() {
    const count = requirements.size;
    get("plugin-requirements-count").textContent = "队列中有 " + count + " 张卡片";
    get("plugin-requirements-check").disabled = count === 0;
    get("plugin-requirements-clear").disabled = count === 0;
  }
  function enqueueCard(path) {
    const key = path.replaceAll("/", "\\").toLowerCase();
    const isNew = !requirements.has(key);
    requirements.set(key,path);
    selectTab(get("plugin-tab-requirements"));
    updateRequirements();
    requirementStatus.textContent = isNew ? "已加入 " + path.split(/[\\/]/).pop() : "这张卡片已在队列中。";
    if (isNew) page.dispatchEvent(new Event("onion:plugin-queue"));
  }
  if (!native) get("plugin-requirements-check").addEventListener("click", () => {
    requirementStatus.textContent = "接入后端后可检查队列中的插件依赖。";
  });
  get("plugin-requirements-clear").addEventListener("click", () => {
    requirements.clear();
    updateRequirements();
    requirementStatus.textContent = "队列已清空。";
    page.dispatchEvent(new Event("onion:plugin-queue"));
  });
  window.onionPluginUI = { enqueueCard, paths:()=>Array.from(requirements.values()), removeCards(paths) {
    for (const path of paths) requirements.delete(path.replaceAll("/", "\\").toLowerCase());
    updateRequirements();
    page.dispatchEvent(new Event("onion:plugin-queue"));
  }};

  function onDrag(handle, start, move) {
    let pointer;
    handle.addEventListener("pointerdown", event => {
      if (event.button !== 0) return;
      event.preventDefault();
      pointer = event.pointerId;
      start(event);
      handle.setPointerCapture(pointer);
      page.classList.add("is-resizing");
    });
    handle.addEventListener("pointermove", event => {
      if (event.pointerId === pointer) move(event);
    });
    handle.addEventListener("lostpointercapture", () => {
      pointer = undefined;
      page.classList.remove("is-resizing");
    });
  }

  for (const handle of page.querySelectorAll(".plugin-split-grip")) {
    const split = handle.parentElement;
    const update = value => {
      const width = Math.min(72, Math.max(40, Math.round(value)));
      split.style.setProperty("--plugin-split", width + "%");
      handle.setAttribute("aria-valuenow", String(width));
    };
    let startX, startWidth, available;
    onDrag(handle, event => {
      startX = event.clientX;
      startWidth = Number(handle.getAttribute("aria-valuenow"));
      available = split.getBoundingClientRect().width;
    }, event => update(startWidth + 100 * (event.clientX - startX) / available));
    handle.addEventListener("keydown", event => {
      const delta = { ArrowLeft: -2, ArrowRight: 2 }[event.key];
      if (!delta) return;
      event.preventDefault();
      update(Number(handle.getAttribute("aria-valuenow")) + delta);
    });
  }

  const widths = {
    local: [88, 120, 220, 260, 92, 110, 110, 180, 170, 300],
    cloud: [240, 100, 100, 100, 100, null],
    requirements: ["74%", "7%", "8%", "11%"]
  };
  for (const table of page.querySelectorAll("[data-plugin-table]")) {
    const cols = Array.from(table.querySelectorAll("col"));
    const headers = Array.from(table.tHead.rows[0].cells);
    const preferred = widths[table.dataset.pluginTable];
    preferred.forEach((width, i) => {
      if (width) cols[i].style.width = typeof width === "number" ? width + "px" : width;
    });
    const minimum = table.dataset.pluginTable === "local" ? preferred.reduce((total, width) => total + width, 0)
      : table.dataset.pluginTable === "cloud" ? 740 : 600;
    table.style.setProperty("--plugin-table-width", minimum + "px");
    for (const [i, header] of headers.entries()) {
      header.firstElementChild?.addEventListener("click", () => {
        const order = header.getAttribute("aria-sort") === "ascending" ? "descending" : "ascending";
        for (const other of headers) other.removeAttribute("aria-sort");
        header.setAttribute("aria-sort", order);
      });
      const grip = document.createElement("span");
      grip.className = "plugin-column-grip";
      grip.setAttribute("aria-hidden", "true");
      header.append(grip);
      let startX, startingWidths;
      onDrag(grip, event => {
        startX = event.clientX;
        startingWidths = headers.map(cell => Math.round(cell.getBoundingClientRect().width));
        startingWidths.forEach((width, column) => { cols[column].style.width = width + "px"; });
      }, event => {
        const width = Math.max(56, startingWidths[i] + event.clientX - startX);
        cols[i].style.width = width + "px";
        const total = startingWidths.reduce((sum, value) => sum + value, 0);
        table.style.setProperty("--plugin-table-width", total + width - startingWidths[i] + "px");
      });
    }
  }
})();
