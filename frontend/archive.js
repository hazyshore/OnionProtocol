(() => {
  const get = id => document.getElementById(id);
  const field = name => get("archive-" + name);
  const page = get("unpack-page");
  const dialog = get("archive-dialog");
  const passwordDialog = field("password-dialog");
  const api = window.onionDesktopApp;
  const nativeJobs = Boolean(api?.ArchiveExecute);
  const nativeDrop = typeof window.runtime?.OnFileDrop === "function";
  const queues = new Map();
  const images = new Map();
  const imageControls = new Map();
  const tabs = [...page.querySelectorAll("[data-archive-tab]")];
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const reveals = new WeakMap();
  let selectedMode = "unpack";
  let archiveSettings;
  let preferencesLoaded = false;
  let loadingPreferences = false;
  let saveTimer;
  let savedPreferences = Promise.resolve();
  const resultTimers = new Map();
  let working = "";
  let passwordRequest = null;
  let answeredPassword = "";
  const passwordActions = ["password-cancel-task", "password-skip", "password-submit"].map(field);

  function reveal(element, from) {
    if (reduceMotion.matches || element.closest("[hidden]")) return;
    reveals.get(element)?.cancel();
    reveals.set(element, element.animate([from, {opacity:1, translate:"none"}], {
      duration: 165, easing: getComputedStyle(page).getPropertyValue("--motion-out-cubic").trim()
    }));
  }

  function status(mode, message) {
    const node = field(mode + "-status");
    const text = window.onionModuleText?.(message) || message;
    if (node.textContent !== text) node.textContent = text;
  }

  function selectMode(mode) {
    if (working || selectedMode === mode) return;
    selectedMode = mode;
    selectTab(tabs, tabs.find(tab => tab.dataset.archiveTab === mode));
    page.scrollTop = 0;
    page.dispatchEvent(new Event("archive:mode"));
  }

  function selectTab(group, active) {
    const changed = active.getAttribute("aria-selected") !== "true";
    for (const tab of group) {
      const selected = tab === active;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      get(tab.getAttribute("aria-controls")).hidden = !selected;
    }
    if (changed) reveal(get(active.getAttribute("aria-controls")), {opacity:.8, translate:"0 3px"});
  }

  function bindTabs(group, activate) {
    for (const [index, tab] of group.entries()) {
      tab.onclick = () => activate(tab);
      tab.onkeydown = event => {
        const {key} = event;
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(key)) return;
        event.preventDefault();
        const step = key === "ArrowLeft" ? -1 : 1;
        const next = key === "Home" ? 0 : key === "End" ? group.length - 1 : (index + step + group.length) % group.length;
        activate(group[next]);
        group[next].focus();
      };
    }
  }

  bindTabs(tabs, tab => selectMode(tab.dataset.archiveTab));
  for (const group of page.querySelectorAll(".archive-setting-tabs")) {
    const options = [...group.querySelectorAll("button")];
    bindTabs(options, selected => selectTab(options, selected));
  }

  function notice(title, message) {
    get("archive-dialog-title").textContent = title;
    get("archive-dialog-note").textContent = message;
    if (!dialog.open) dialog.showModal();
  }

  function showPasswordRequest(request) {
    if (request?.id === answeredPassword || request?.id === passwordRequest?.id) return;
    passwordRequest = request || null;
    const input = field("temporary-password");
    input.value = "";
    if (!request) {
      if (passwordDialog.open) passwordDialog.close();
      return;
    }
    field("password-file").textContent = request.input;
    const message = field("password-message");
    message.hidden = !request.retry;
    message.textContent = request.retry ? "密码不正确，请重试。" : "";
    for (const action of passwordActions) action.disabled = false;
    if (!passwordDialog.open) passwordDialog.showModal();
    input.focus();
  }

  async function answerPassword(action) {
    const request = passwordRequest;
    if (!request || field("password-submit").disabled) return;
    for (const control of passwordActions) control.disabled = true;
    const input = field("temporary-password");
    try {
      if (action === "cancel") await api.ArchiveCancel();
      else await api.ArchiveAnswerPassword(request.id, action === "submit" ? input.value : "", action === "skip");
      answeredPassword = request.id;
      if (passwordRequest === request) showPasswordRequest(null);
    } catch (error) {
      if (passwordRequest !== request) return;
      const message = field("password-message");
      message.textContent = error?.message || String(error);
      message.hidden = false;
      for (const control of passwordActions) control.disabled = false;
      input.focus();
    }
  }

  field("password-form").addEventListener("submit", event => {
    event.preventDefault();
    void answerPassword("submit");
  });
  field("password-skip").onclick = () => answerPassword("skip");
  field("password-cancel-task").onclick = () => answerPassword("cancel");
  passwordDialog.addEventListener("cancel", event => {
    event.preventDefault();
    void answerPassword("skip");
  });

  function fill(select, values) {
    select.replaceChildren(...values.map(item => {
      const [value, label] = Array.isArray(item) ? item : [item, item];
      return new Option(label, value);
    }));
  }

  function valueOf(select) {
    return select.disabled ? select.dataset.previous : select.value;
  }

  function setValue(select, value) {
    if (select.disabled) select.dataset.previous = value;
    else select.value = value;
  }

  function disabledDisplay(select, disabled) {
    if (select.disabled === disabled) return;
    if (disabled) {
      select.dataset.previous = select.value;
      select.prepend(new Option("-", ""));
      select.value = "";
    } else {
      select.querySelector('option[value=""]')?.remove();
      select.value = select.dataset.previous;
      delete select.dataset.previous;
    }
    select.disabled = disabled;
  }

  const onion = field("onion");
  const key = field("key-mode");
  const password = field("pack-password");
  const layers = field("pack-layers");
  const packImage = page.querySelector('[data-archive-key="pack"]');
  function syncKeyMode() {
    const mode = valueOf(key);
    disabledDisplay(key, !onion.checked);
    disabledDisplay(layers, onion.checked);
    packImage.hidden = !onion.checked || (mode !== "image" && mode !== "image+password");
    password.disabled = onion.checked && (mode === "image" || mode === "builtin");
    const placeholders = {password:"Onion 密码", image:"图片密钥模式", "image+password":"附加 Onion 密码", builtin:"无用户密码"};
    password.placeholder = onion.checked ? placeholders[mode] : "普通模式为压缩密码";
  }
  onion.addEventListener("change", syncKeyMode);
  key.addEventListener("change", syncKeyMode);
  syncKeyMode();

  const method = field("pack-method");
  const dictionary = field("pack-dictionary");
  const word = field("pack-word");
  const solid = field("pack-solid");
  const threads = field("pack-threads");
  const level = field("pack-level");
  const levelText = {0:"仅存储",1:"极速压缩",3:"快速压缩",5:"标准压缩",7:"最大压缩",9:"极限压缩"};
  fill(level, Array.from({length:10}, (_, i) => [i, levelText[i] ? i + " - " + levelText[i] : String(i)]));
  fill(dictionary, [
    "64 KB","256 KB",
    ...[1,2,3,4,6,8,12,16,24,32,48,64,96,128,192,256,384,512,768].map(n => n + " MB"),
    "1 GB","1536 MB","2 GB","2048 MB","3072 MB","3840 MB","4 GB","6 GB","8 GB","12 GB","16 GB"
  ]);
  fill(word, [8,12,16,24,32,48,64,96,128,192,256,273]);
  fill(solid, [["non_solid","非固实"], ...[1,2,4,8,16,32,64,128,256,512].map(n => n + " MB"), ...[1,2,4,8,16,32,64].map(n => n + " GB"), ["solid","固实"]]);
  const threadLimit = {LZMA2:512, LZMA:2, PPMd:1, BZip2:64};
  const presets = [
    null, ["256 KB",32,"64 MB",20], ["1 MB",32,"256 MB",20], ["4 MB",32,"1 GB",20],
    ["16 MB",32,"4 GB",20], ["32 MB",32,"8 GB",20], ["64 MB",32,"16 GB",20],
    ["128 MB",64,"16 GB",20], ["256 MB",64,"16 GB",18], ["256 MB",64,"16 GB",16]
  ];

  function refreshThreads(preferred) {
    const hardware = Math.max(1, navigator.hardwareConcurrency || 1);
    const count = Math.min(hardware * 2, threadLimit[valueOf(method)] || threadLimit.LZMA2);
    fill(threads, Array.from({length:count}, (_, i) => i + 1));
    const requested = Number(preferred);
    threads.value = requested >= 1 && requested <= count ? String(requested) : String(Math.min(20, count));
  }

  function syncCompression() {
    const stored = level.value === "0";
    const lzma = !stored && ["LZMA","LZMA2"].includes(valueOf(method));
    disabledDisplay(method, stored);
    disabledDisplay(dictionary, !lzma);
    disabledDisplay(word, !lzma);
    disabledDisplay(solid, stored);
  }

  function applyPreset() {
    const preset = presets[Number(level.value)];
    if (preset) {
      setValue(method, "LZMA2");
      setValue(dictionary, preset[0]);
      setValue(word, preset[1]);
      setValue(solid, preset[2]);
    }
    refreshThreads(preset?.[3] || 20);
    syncCompression();
  }
  method.addEventListener("change", () => {refreshThreads(threads.value);syncCompression();});
  level.addEventListener("change", applyPreset);
  level.value = "5";
  applyPreset();

  for (const group of page.querySelectorAll("[data-archive-key]")) {
    const chooser = group.querySelector('input[type="file"]');
    const name = group.querySelector("input[readonly]");
    const preview = group.querySelector("img");
    const fingerprint = group.querySelector(".archive-image-heading span");
    const mode = group.dataset.archiveKey;
    let url;
    function clearImage() {
      chooser.value = "";
      name.value = "";
      images.delete(mode);
      fingerprint.textContent = "SHA256: -";
      fingerprint.title = "";
      if (url) URL.revokeObjectURL(url);
      url = undefined;
      preview.hidden = true;
      preview.removeAttribute("src");
    }
    function displayImage(chosen) {
      clearImage();
      images.set(mode, chosen.path);
      name.value = chosen.name;
      fingerprint.textContent = "SHA256: " + chosen.fingerprint.slice(0, 16);
      fingerprint.title = chosen.fingerprint;
      if (chosen.preview) {
        url = URL.createObjectURL(new Blob([Uint8Array.from(atob(chosen.preview), character => character.charCodeAt(0))]));
        preview.src = url;
        preview.hidden = false;
      }
    }
    imageControls.set(mode, displayImage);
    const pick = group.querySelector('[data-image-action="choose"]');
    pick.onclick = async () => {
      if (!api?.ArchiveChooseImage) {
        chooser.click();
        return;
      }
      pick.disabled = true;
      try {
        const chosen = await api.ArchiveChooseImage();
        if (!chosen) return;
        displayImage(chosen);
        scheduleRemember();
      } catch (error) {
        status(mode, error?.message || String(error));
      } finally {
        pick.disabled = Boolean(working);
      }
    };
    group.querySelector('[data-image-action="clear"]').onclick = () => {
      clearImage();
      scheduleRemember();
    };
    chooser.onchange = () => {
      const file = chooser.files[0];
      if (!file) return;
      clearImage();
      name.value = file.name;
      url = URL.createObjectURL(file);
      preview.src = url;
      preview.hidden = false;
    };
    preview.onerror = () => {
      preview.hidden = true;
      if (url) URL.revokeObjectURL(url);
      url = undefined;
    };
  }

  const entryKey = path => path.replaceAll("/", "\\").toLowerCase();
  const entryStates = {idle:"待处理", working:"处理中", processed:"已处理", done:"已完成", partial:"部分完成", failed:"失败", skipped:"未处理"};

  function formatSize(bytes) {
    const units = ["B", "KB", "MB", "GB", "TB"];
    const unit = bytes > 0 ? Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1) : 0;
    return (bytes / 1024 ** unit).toLocaleString(document.documentElement.lang, {maximumFractionDigits:unit ? 1 : 0}) + " " + units[unit];
  }

  function queueIcon(name) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "archive-icon");
    svg.setAttribute("aria-hidden", "true");
    const use = document.createElementNS(ns, "use");
    use.setAttribute("href", "#archive-icon-" + name);
    svg.append(use);
    return svg;
  }

  function setEntryState(row, state) {
    if (!row || row.dataset.state === state) return;
    row.dataset.state = state;
    const icon = {
      idle:"clock", working:"clock", processed:"check", done:"check",
      partial:"warning", failed:"warning", skipped:"clock"
    };
    row.querySelector(".archive-entry-state").replaceChildren(queueIcon(icon[state]), entryStates[state]);
  }

  function entryType(item) {
    if (item.directory) return "文件夹";
    if (/\.(?:\d{3,}|[rz]\d{2,3}|part\d+\.rar)$/i.test(item.name)) return "分卷";
    const suffix = item.name.match(/\.([a-z0-9]{1,8})$/i)?.[1].toLowerCase();
    if (suffix === "onion") return "洋葱包";
    return suffix === "7z" ? suffix : suffix?.toUpperCase() || "文件";
  }

  function selectQueueEntry(queue, key) {
    const changed = queue.selected !== key || queue.selection.hidden;
    const previous = queue.rows.get(queue.selected);
    if (previous) {
      previous.removeAttribute("data-selected");
      previous.querySelector(".archive-entry").setAttribute("aria-pressed", "false");
    }
    queue.selected = key;
    const item = queue.entries.get(key);
    queue.selection.hidden = !item;
    if (!item) return;
    const row = queue.rows.get(key);
    row.dataset.selected = "true";
    row.querySelector(".archive-entry").setAttribute("aria-pressed", "true");
    const fields = queue.selectionFields;
    fields.name.textContent = item.name;
    fields.name.title = item.name;
    fields.size.textContent = Number.isFinite(item.size) ? formatSize(item.size) : "—";
    fields.type.textContent = entryType(item);
    fields.path.textContent = item.path;
    fields.state.textContent = entryStates[row.dataset.state];
    queue.selection.querySelector(".archive-entry-icon").replaceChildren(queueIcon(item.directory ? "folder" : "file"));
    if (changed) reveal(fields.name.parentElement, {opacity:.65, translate:"0 2px"});
  }

  function filterQueue(queue) {
    const term = queue.search.value.trim().toLowerCase();
    let firstMatch;
    for (const [key, row] of queue.rows) {
      row.hidden = !queue.entries.get(key).name.toLowerCase().includes(term);
      if (!row.hidden) firstMatch ??= key;
    }
    queue.searchEmpty.hidden = Boolean(firstMatch);
    const selected = queue.rows.get(queue.selected);
    selectQueueEntry(queue, selected && !selected.hidden ? queue.selected : firstMatch);
  }

  function resetQueueResult(queue) {
    for (const item of queue.entries.values()) delete item.result;
    percentage(queue.mode, 0);
    status(queue.mode, "等待任务");
    field(queue.mode + "-status").removeAttribute("title");
  }

  function addEntries(queue, rows) {
    let added = false;
    for (const item of rows || []) {
      if (!item.path || (queue.mode === "pack" && !item.directory)) continue;
      const id = entryKey(item.path);
      if (queue.entries.has(id)) continue;
      queue.entries.set(id, item);
      added = true;
    }
    if (added) {
      queue.search.value = "";
      resetQueueResult(queue);
      renderQueue(queue);
    }
    return added;
  }

  function renderQueue(queue) {
    const fragment = document.createDocumentFragment();
    queue.rows.clear();
    const scrollTop = queue.list.scrollTop;
    let bytes = 0;
    let knownSizes = 0;
    for (const [key, item] of queue.entries) {
      const row = document.createElement("li");
      row.title = item.path;
      const entry = document.createElement("button");
      entry.type = "button";
      entry.className = "archive-entry";
      entry.setAttribute("aria-pressed", "false");
      entry.onclick = () => selectQueueEntry(queue, key);
      const icon = document.createElement("span");
      icon.className = "archive-entry-icon";
      icon.append(queueIcon(item.directory ? "folder" : "file"));
      const copy = document.createElement("span");
      copy.className = "archive-entry-copy";
      const name = document.createElement("strong");
      name.textContent = item.name;
      name.dataset.onionLiteral = "";
      const type = document.createElement("small");
      type.textContent = entryType(item);
      copy.append(name, type);
      entry.append(icon, copy);
      const size = document.createElement("span");
      size.className = "archive-entry-size";
      size.textContent = "—";
      if (Number.isFinite(item.size)) {
        knownSizes++;
        bytes += item.size;
        size.textContent = formatSize(item.size);
      }
      const state = document.createElement("span");
      state.className = "archive-entry-state";
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "archive-remove";
      remove.textContent = "×";
      remove.setAttribute("aria-label", "移除 " + item.name);
      remove.disabled = Boolean(working);
      remove.onclick = () => {
        queue.entries.delete(key);
        resetQueueResult(queue);
        renderQueue(queue);
        queue.element.querySelector("[data-pick-archive]").focus();
      };
      row.append(entry, size, state, remove);
      setEntryState(row, item.result || "idle");
      queue.rows.set(key, row);
      fragment.append(row);
    }
    queue.list.replaceChildren(fragment);
    queue.list.scrollTop = scrollTop;
    const count = queue.entries.size;
    queue.count.textContent = `${count} 项`;
    if (count && knownSizes === count) queue.count.append(" · " + formatSize(bytes));
    const badge = queue.tab.querySelector(".archive-tab-count");
    if (badge.textContent !== String(count)) {
      badge.textContent = count;
      reveal(badge, {opacity:.55, translate:"0 2px"});
    }
    queue.table.hidden = !count;
    if (!count) queue.search.value = "";
    queue.search.disabled = !count || Boolean(working);
    queue.element.classList.toggle("has-items", Boolean(count));
    filterQueue(queue);
    syncQueueControls(queue);
  }

  function syncQueueControls(queue) {
    queue.clear.disabled = Boolean(working) || !queue.entries.size;
    queue.start.disabled = queue.clear.disabled;
    for (const row of queue.rows.values()) row.querySelector(".archive-remove").disabled = Boolean(working);
  }

  async function loadQueue(queue, load, reportEmpty = false) {
    const revision = queue.revision;
    try {
      const rows = await load();
      if (working || revision !== queue.revision) return;
      if (rows?.length) addEntries(queue, rows);
      else if (reportEmpty) {
        status(queue.mode, queue.mode === "pack" ? "请拖入待打包的文件夹。" : "没有可加入解包队列的文件或文件夹。");
      }
    } catch (error) {
      if (!working && revision === queue.revision) status(queue.mode, error?.message || String(error));
    }
  }

  for (const element of page.querySelectorAll("[data-archive-queue]")) {
    const mode = element.dataset.archiveQueue;
    const selection = field("panel-" + mode).querySelector(".archive-selection");
    const queue = {
      mode, element, list:element.querySelector(".archive-list"), table:element.querySelector(".archive-queue-table"),
      search:element.querySelector('input[type="search"]'), searchEmpty:element.querySelector(".archive-search-empty"),
      selection, selectionFields:Object.fromEntries([...selection.querySelectorAll("[data-selection]")].map(node => [node.dataset.selection, node])),
      count:page.querySelector('[data-archive-count="' + mode + '"]'), tab:field("tab-" + mode),
      start:page.querySelector('[data-archive-start="' + mode + '"]'), clear:page.querySelector('[data-clear-archive="' + mode + '"]'),
      entries:new Map(), rows:new Map(), revision:0
    };
    queues.set(mode, queue);
    renderQueue(queue);
    queue.search.oninput = () => filterQueue(queue);
    for (const button of element.querySelectorAll("[data-pick-archive]")) {
      const picker = element.querySelector('[data-archive-picker="' + button.dataset.pickArchive + '"]');
      const folder = button.dataset.pickArchive === "folder";
      button.onclick = () => {
        if (api?.ArchiveChooseEntries) void loadQueue(queue, () => api.ArchiveChooseEntries(mode, folder));
        else picker.click();
      };
      picker.onchange = () => {
        const rows = Array.from(picker.files, file => {
          const name = folder ? file.webkitRelativePath.split("/")[0] : file.name;
          return {path:name, name, directory:folder, size:folder ? undefined : file.size};
        });
        addEntries(queue, rows);
        picker.value = "";
      };
    }
    element.addEventListener("dragover", event => {
      if (!event.dataTransfer.types.includes("Files")) return;
      event.preventDefault();
      if (!working) element.classList.add("is-dragging");
    });
    element.addEventListener("dragleave", event => {
      if (!element.contains(event.relatedTarget)) element.classList.remove("is-dragging");
    });
    element.addEventListener("drop", event => {
      event.preventDefault();
      element.classList.remove("is-dragging");
      if (nativeDrop || working) return;
      const rows = Array.from(event.dataTransfer.items).map(item => {
        const entry = item.webkitGetAsEntry?.();
        const file = item.getAsFile();
        if (entry) return {path:entry.fullPath, name:entry.name, directory:entry.isDirectory, size: entry.isFile ? file?.size : undefined};
        return file ? {path:file.name, name:file.name, directory:false, size:file.size} : null;
      }).filter(Boolean);
      addEntries(queue, rows);
    });
  }

  page.addEventListener("onion:archive-drop", ({detail}) => {
    if (working) return;
    const queue = queues.get(detail.mode);
    if (queue && api?.ArchivePreviewEntries) void loadQueue(queue, () => api.ArchivePreviewEntries(detail.mode, detail.paths), true);
  });
  for (const button of page.querySelectorAll("[data-clear-archive]")) {
    button.onclick = () => {
      const queue = queues.get(button.dataset.clearArchive);
      queue.revision++;
      queue.entries.clear();
      resetQueueResult(queue);
      renderQueue(queue);
      queue.element.querySelector("[data-pick-archive]").focus();
    };
  }

  for (const button of page.querySelectorAll("[data-archive-output]")) {
    button.onclick = async () => {
      if (!api?.ArchiveOpenOutput) {
        notice("打开输出目录", "输出目录将在接入后端后由设置提供。");
        return;
      }
      try {
        const mode = button.dataset.archiveOutput;
        if (mode === "unpack" && archiveSettings?.unpack_output_to_source) {
          const parents = [...queues.get(mode).entries.values()].map(item => item.path.replace(/[^/\\]+$/, ""));
          if (parents[0] && parents.every(path => entryKey(path) === entryKey(parents[0]))) {
            await api.ShareOpenFolder(parents[0]);
          } else {
            notice("输出位置", "解包结果将写入各源文件所在的文件夹。");
          }
          return;
        }
        await api.ArchiveOpenOutput(mode);
      } catch (error) { notice("打开输出目录失败", error?.message || String(error)); }
    };
  }
  for (const button of page.querySelectorAll("[data-archive-help]")) {
    button.onclick = () => {
      const pack = selectedMode === "pack";
      const steps = pack
        ? "1. 选择或拖入要打包的文件夹。\n2. 按需选择密钥方式、分卷和压缩等级。\n3. 长按「开始伪装」确认。"
        : "1. 选择或拖入待解包的文件或文件夹。\n2. 按需填写密码或选择原始图片密钥。\n3. 长按「开始解包」确认。";
      notice(pack ? "打包使用教程" : "解包使用教程", steps + (nativeJobs
        ? "\n\n在目录设置中选择输出目录。需要媒体封装时，选择素材池。任务进度和输出结果可在运行日志中查看。"
        : "\n\n当前可以预览队列和选项。文件处理将在接入后端后可用。"));
    };
  }

  for (const button of page.querySelectorAll("[data-archive-start]")) {
    const holdMS = 850;
    const hint = button.querySelector(".archive-start-hint");
    const idle = hint.textContent;
    let timer;
    let frame;
    let amount = 0;
    let startTime = 0;
    function draw(value) {
      amount = value;
      button.style.setProperty("--hold-progress", String(value));
      hint.textContent = value <= .02 ? idle : `${Math.floor(value * 100)}%`;
    }
    function rewind() {
      cancelAnimationFrame(frame);
      if (!amount || reduceMotion.matches) {
        draw(0);
        return;
      }
      const previous = amount;
      const time = performance.now();
      const tick = now => {
        if (reduceMotion.matches) { draw(0); return; }
        draw(Math.max(0, previous - (now - time) * .075 / 16));
        if (amount > 0) frame = requestAnimationFrame(tick);
      };
      frame = requestAnimationFrame(tick);
    }
    function stop(immediate = false) {
      if (timer === undefined && !immediate) return;
      clearTimeout(timer);
      timer = undefined;
      button.classList.remove("is-holding");
      if (immediate) {
        cancelAnimationFrame(frame);
        draw(0);
      } else rewind();
    }
    function start() {
      if (timer !== undefined || button.disabled) return;
      cancelAnimationFrame(frame);
      draw(0);
      startTime = performance.now();
      button.classList.add("is-holding");
      if (!reduceMotion.matches) {
        const tick = now => {
          if (timer === undefined || reduceMotion.matches) return;
          draw(Math.min(.99, (now - startTime) / holdMS));
          frame = requestAnimationFrame(tick);
        };
        frame = requestAnimationFrame(tick);
      }
      timer = setTimeout(() => {
        cancelAnimationFrame(frame);
        timer = undefined;
        button.classList.remove("is-holding");
        const mode = button.dataset.archiveStart;
        if (!queues.get(mode).entries.size) {
          rewind();
          status(mode, mode === "pack" ? "请先添加待打包文件夹。" : "请先添加待解包文件或文件夹。");
          return;
        }
        draw(0);
        if (nativeJobs) void execute(mode);
        else notice("任务预览", "队列和选项已就绪。实际处理将在接入后端后可用。");
      }, holdMS);
    }
    button.addEventListener("pointerdown", event => {if (event.button === 0) start();});
    for (const name of ["pointerup", "pointercancel", "pointerleave", "blur"]) button.addEventListener(name, () => stop());
    button.addEventListener("keydown", event => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      if (!event.repeat) start();
    });
    button.addEventListener("keyup", event => {
      if (event.key === "Enter" || event.key === " ") {event.preventDefault();stop();}
    });
    window.addEventListener("blur", () => stop());
    page.addEventListener("archive:mode", () => stop(true));
    window.addEventListener("onion:page", ({detail}) => {if (detail !== "unpack") stop(true);});
  }

  const settingsButton = field("settings");
  const settingsDialog = field("settings-dialog");
  const settingsError = field("settings-error");
  const location = kind => field("dir-" + kind);
  settingsButton.hidden = !nativeJobs;
  let settingsRevision = 0;

  function showOutputLocations(current) {
    archiveSettings = current;
    for (const mode of queues.keys()) {
      const source = mode === "unpack" && current.unpack_output_to_source;
      const path = !source && current["out_" + mode];
      const label = field(mode + "-output");
      label.toggleAttribute("data-onion-literal", Boolean(path));
      label.textContent = source ? "源文件所在位置" : (path || "未设置");
      label.title = path || "";
    }
  }

  async function readArchiveSettings() {
    const revision = ++settingsRevision;
    const current = await api.ArchiveGetSettings();
    if (revision === settingsRevision) showOutputLocations(current);
    return current;
  }

  function settingsMessage(message = "") {
    settingsError.hidden = !message;
    settingsError.textContent = message;
  }
  settingsButton.onclick = async () => {
    try {
      const current = await readArchiveSettings();
      location("unpack").value = current.out_unpack;
      location("pack").value = current.out_pack;
      location("media").value = current.media_pool;
      location("source").checked = current.unpack_output_to_source;
      settingsMessage();
      if (!page.hidden && !settingsDialog.open) settingsDialog.showModal();
    } catch (error) {
      notice("读取目录设置失败", error?.message || String(error));
    }
  };
  field("settings-close").onclick = () => settingsDialog.close();
  for (const button of settingsDialog.querySelectorAll("[data-archive-location]")) {
    button.onclick = async () => {
      const kind = button.dataset.archiveLocation;
      try {
        const chosen = await api.ArchiveChooseLocation(kind, location(kind).value);
        if (chosen) location(kind).value = chosen;
      } catch (error) { settingsMessage(error?.message || String(error)); }
    };
  }
  field("settings-form").onsubmit = async event => {
    event.preventDefault();
    const save = settingsDialog.querySelector('[type="submit"]');
    if (save.disabled) return;
    save.disabled = true;
    try {
      const saved = await api.ArchiveSaveSettings({
        out_unpack:location("unpack").value, out_pack:location("pack").value,
        media_pool:location("media").value, unpack_output_to_source:location("source").checked
      });
      settingsRevision++;
      showOutputLocations(saved);
      settingsDialog.close();
    } catch (error) {
      settingsMessage(error?.message || String(error));
    } finally {
      save.disabled = false;
    }
  };

  function request(mode) {
    const check = name => field(name).checked;
    const entries = [...queues.get(mode).entries.values()];
    return {
      mode, paths:entries.map(item => item.path), image:images.get(mode) || "",
      relative_parents:Object.fromEntries(entries.filter(item => item.relative).map(item => [item.path, item.relative])),
      unpack:{
        passwords:field("unpack-passwords").value.split(/\r?\n/).filter(Boolean),
        delete_source:check("delete-source"), keep_temp:check("keep-temp"), preserve:check("preserve-paths")
      },
      pack:{
        password:password.value.trim(), onion:onion.checked, key_mode:valueOf(key), layers:Number(valueOf(layers)),
        volume:field("pack-volume").value, level:Number(level.value), method:valueOf(method), dictionary:valueOf(dictionary),
        word:Number(valueOf(word)), solid:valueOf(solid), threads:Number(threads.value), use_media_name:check("use-media-name"),
        plain_copy:check("plain-copy"), remove_media:check("remove-media")
      }
    };
  }

  function remember() {
    if (!preferencesLoaded || !api?.ArchiveSavePreferences) return Promise.resolve();
    clearTimeout(saveTimer);
    const current = request("pack");
    const prefs = {
      unpack:current.unpack, pack:current.pack,
      unpack_image:images.get("unpack") || "", pack_image:images.get("pack") || "",
      clear_queue:field("clear-when-done").checked
    };
    savedPreferences = savedPreferences.then(() => api.ArchiveSavePreferences(prefs))
      .catch(error => status("pack",error?.message || "无法保存解包 / 打包选项。"));
    return savedPreferences;
  }

  function scheduleRemember() {
    clearTimeout(saveTimer);
    if (preferencesLoaded && !working) saveTimer = setTimeout(remember, 300);
  }

  async function restorePreferences() {
    if (preferencesLoaded || loadingPreferences || !api?.ArchiveGetPreferences) return;
    loadingPreferences = true;
    try {
      const prefs = await api.ArchiveGetPreferences();
      const u = prefs.unpack;
      const p = prefs.pack;
      field("unpack-passwords").value = (u.passwords || []).join("\n");
      field("keep-temp").checked = u.keep_temp;
      field("preserve-paths").checked = u.preserve;
      field("clear-when-done").checked = prefs.clear_queue;
      password.value = p.password || "";
      onion.checked = p.onion;
      setValue(key, p.key_mode);
      setValue(layers, String(p.layers));
      field("plain-copy").checked = p.plain_copy;
      field("remove-media").checked = p.remove_media;
      field("use-media-name").checked = p.use_media_name;
      const selectValue = (control, value) => {
        if (Array.from(control.options).some(option=>option.value === String(value))) setValue(control, String(value));
      };
      selectValue(field("pack-volume"), p.volume);
      selectValue(level, p.level);
      applyPreset();
      selectValue(method, p.method);
      selectValue(dictionary, p.dictionary);
      selectValue(word, p.word);
      selectValue(solid, p.solid);
      refreshThreads(p.threads);
      syncCompression();
      syncKeyMode();
      for (const [mode, file] of [["unpack",prefs.unpack_image],["pack",prefs.pack_image]]) {
        if (!file || !api?.ArchiveImageInfo) continue;
        try { imageControls.get(mode)(await api.ArchiveImageInfo(file)); }
        catch (error) { status(mode,error?.message || "已保存的图片密钥不可用。"); }
      }
      preferencesLoaded = true;
    } catch (error) {
      status("pack", error?.message || "无法读取解包 / 打包选项。");
    } finally {
      loadingPreferences = false;
    }
  }

  if (nativeJobs) {
    window.addEventListener("onion:page", ({detail}) => {
      if (detail !== "unpack") return;
      void restorePreferences();
      void readArchiveSettings().catch(() => {});
    });
    for (const form of page.querySelectorAll(".archive-inspector")) {
      form.addEventListener("change", event => {if (event.target.type !== "file") scheduleRemember();});
    }
  }

  function percentage(mode, value) {
    const task = field(mode+"-status").parentElement;
    task.querySelector("progress").value = value;
    task.querySelector("span").textContent = value + "%";
  }

  function showResult(mode, state, summary) {
    const button = page.querySelector('[data-archive-start="' + mode + '"]');
    const title = button.querySelector(".archive-start-title");
    const initial = mode === "pack" ? "开始伪装" : "开始解包";
    clearTimeout(resultTimers.get(mode));
    button.title = summary;
    button.dataset.result = state;
    const labels = {success:"已完成", partial:"部分完成", failed:"任务失败", cancelled:"任务已取消"};
    title.textContent = labels[state];
    resultTimers.set(mode, setTimeout(() => {
      if (button.dataset.result === state) {
        title.textContent = initial;
        delete button.dataset.result;
        button.removeAttribute("title");
      }
    }, state === "success" ? 3000 : 4200));
  }

  async function execute(mode) {
    if (working) return;
    const queue = queues.get(mode);
    resetQueueResult(queue);
    renderQueue(queue);
    const parameters = request(mode);
    const pendingSave = remember();
    working = mode;
    const cancel = page.querySelector('[data-archive-cancel="' + mode + '"]');
    const returnFocus = page.contains(document.activeElement);
    const controls = Array.from(page.querySelectorAll("button,input,textarea,select"), node => [node,node.disabled]);
    for (const [node] of controls) node.disabled = true;
    for (const item of queues.values()) item.revision++;
    status(mode, "正在准备任务");
    let polling = false;
    let active = true;
    let activeKeys = new Set();
    const timer = setInterval(async () => {
      if (polling) return;
      polling = true;
      try {
        const current = await api.ArchiveProgress();
        if (active && current.mode === mode && current.running) {
          const progress = current.total ? Math.floor(current.current * 100 / current.total) : 0;
          percentage(mode, progress);
          status(mode, current.password ? "等待输入解包密码" : current.phase);
          const nextKeys = new Set((current.paths || []).map(entryKey));
          for (const key of activeKeys) {
            if (!nextKeys.has(key)) setEntryState(queue.rows.get(key), "processed");
          }
          for (const key of nextKeys) {
            const row = queue.rows.get(key);
            setEntryState(row, "working");
            if (row && !row.hidden && !page.hidden && !activeKeys.has(key)) {
              const bounds = queue.list.getBoundingClientRect();
              const item = row.getBoundingClientRect();
              if (item.bottom > bounds.bottom) queue.list.scrollTop += item.bottom - bounds.bottom;
            }
          }
          activeKeys = nextKeys;
          const selected = queue.rows.get(queue.selected);
          if (selected) {
            const state = entryStates[selected.dataset.state];
            const label = window.onionModuleText?.(state) || state;
            if (queue.selectionFields.state.textContent !== label) queue.selectionFields.state.textContent = label;
          }
          if (mode === "unpack" && api.ArchiveAnswerPassword) showPasswordRequest(current.password);
        }
      } catch {} finally {polling = false;}
    }, 300);
    try {
      await pendingSave;
      const processing = api.ArchiveExecute(parameters);
      cancel.disabled = false;
      cancel.hidden = false;
      if (returnFocus && !page.hidden) cancel.focus();
      const result = await processing;
      active = false;
      const rows = result.items || [];
      const state = result.status || (result.cancelled ? "cancelled" : !result.completed ? "failed" : result.completed < rows.length ? "partial" : "success");
      if (!result.cancelled) percentage(mode, 100);
      const summary = "完成 " + result.completed + " / " + rows.length + " 项";
      status(mode, result.cancelled ? "已取消，" + summary : summary);
      for (const item of queue.entries.values()) item.result = "skipped";
      for (const row of rows) {
        const outcome = row.error ? "failed" : row.partial ? "partial" : "done";
        for (const path of row.paths || []) {
          const item = queue.entries.get(entryKey(path));
          if (item) item.result = outcome;
        }
      }
      if (mode === "unpack" && field("clear-when-done").checked && ["success","partial"].includes(state)) {
        queue.entries.clear();
      }
      const detail = rows.map(item => [item.input, item.output, item.warning, item.error].filter(Boolean).join(" · ")).join("\n");
      const titles = mode === "unpack"
        ? {success:"解包完成：已检测到输出", partial:"部分完成：请查看日志", failed:"解包失败：请查看日志", cancelled:"解包已取消：任务未完成"}
        : {success:"伪装完成：已生成输出", partial:"部分完成：请查看日志", failed:"伪装失败：请查看日志", cancelled:"伪装已取消：任务未完成"};
      showResult(mode, state, titles[state]);
      field(mode+"-status").title = detail;
      const preserved = rows.filter(item => item.error && item.output && item.warning);
      if (!page.hidden && preserved.length) {
        notice("已保留未能解包的文件", preserved.map(item => item.warning).join("\n"));
      }
    } catch (error) {
      status(mode, "任务失败");
      showResult(mode, "failed", "任务失败");
      if (!page.hidden) notice("任务失败", error?.message || String(error));
    } finally {
      active = false;
      clearInterval(timer);
      working = "";
      showPasswordRequest(null);
      answeredPassword = "";
      const restoreFocus = document.activeElement === cancel;
      for (const [node, old] of controls) node.disabled = old;
      renderQueue(queue);
      cancel.hidden = true;
      if (restoreFocus && !page.hidden) (queue.start.disabled ? queue.element.querySelector("[data-pick-archive]") : queue.start).focus();
    }
  }

  for (const button of page.querySelectorAll("[data-archive-cancel]")) {
    button.onclick = async () => {
      button.disabled = true;
      status(button.dataset.archiveCancel, "正在取消任务");
      try { await api.ArchiveCancel(); }
      catch (error) { status(button.dataset.archiveCancel, error?.message || String(error)); }
    };
  }
})();
