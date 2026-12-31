(() => {
  const get = (id) => document.getElementById(id);
  const page = get("editor-page");
  const native = Boolean(window.onionDesktopApp?.EditorRead);
  const form = get("editor-form");
  const queue = new Map();
  const queueStatus = new Map();
  const queueRows = new Map();
  const queueSearch = get("editor-queue-search");
  const queueShortcuts = get("editor-queue-shortcuts");
  const cardImage = get("editor-card-image");
  const newImage = get("editor-new-image");
  const contextImage = get("editor-context-image");
  const cardFiles = get("editor-card-files");
  const previewFile = get("editor-preview-file");
  const cropDialog = get("editor-crop-dialog");
  const cropStage = get("editor-crop-stage");
  const cropImage = get("editor-crop-image");
  const cropFrame = get("editor-crop-frame");
  const cropRange = get("editor-crop-range");
  const imageExtensions = /\.(png|jpe?g|webp|bmp)$/i;
  const pngSignature = [137, 80, 78, 71, 13, 10, 26, 10];
  const reveals = new WeakMap();
  let selected;
  let current;
  let loadVersion = 0;
  let cropVersion = 0;
  let crop;
  let stagedImage;
  let replaceAfterCrop = false;
  let droppedImage;

  function reveal(element, from) {
    if (element.closest("[hidden]")) return;
    reveals.get(element)?.cancel();
    reveals.set(element, element.animate([from, {opacity:1, translate:"none"}], {
      duration: 165, easing: getComputedStyle(page).getPropertyValue("--motion-out-cubic").trim()
    }));
  }

  for (const image of [cardImage, newImage, contextImage]) {
    image.addEventListener("load", () => reveal(image, {opacity:.45}));
  }

  function chooseTab(tab) {
    const changed = tab.getAttribute("aria-selected") !== "true";
    const list = tab.closest('[role="tablist"]');
    for (const other of list.querySelectorAll('[role="tab"]')) {
      const active = tab === other;
      other.setAttribute("aria-selected", String(active));
      other.tabIndex = active ? 0 : -1;
      get(other.getAttribute("aria-controls")).hidden = !active;
    }
    if (changed) {
      reveal(get(tab.getAttribute("aria-controls")), {opacity:.78, translate:"0 3px"});
      page.dispatchEvent(new CustomEvent("onion:editor-tab", {detail:tab.id}));
    }
  }

  for (const list of page.querySelectorAll('[role="tablist"]')) {
    const tabs = Array.from(list.querySelectorAll('[role="tab"]'));
    list.addEventListener("click", (event) => {
      const tab = event.target.closest('[role="tab"]');
      if (tab) chooseTab(tab);
    });
    list.addEventListener("keydown", (event) => {
      const index = tabs.indexOf(event.target);
      if (index < 0) return;
      const target = {ArrowRight: (index + 1) % tabs.length, ArrowLeft: (index + tabs.length - 1) % tabs.length,
        Home: 0, End: tabs.length - 1}[event.key];
      if (target === undefined) return;
      event.preventDefault();
      chooseTab(tabs[target]);
      tabs[target].focus();
    });
  }

  function report(text, show = true) {
    const feedback = get("editor-report-text");
    window.onionI18n.present(feedback, () => window.onionReportText(text));
    feedback.hidden = false;
    get("editor-reading").hidden = true;
    const firstLine = text.trim().split("\n", 1)[0];
    const message = get("editor-feedback-text");
    const banner = get("editor-feedback");
    const newMessage = banner.hidden || message.textContent !== firstLine;
    message.textContent = firstLine;
    banner.hidden = !firstLine;
    if (newMessage) reveal(banner, {opacity:.6, translate:"0 2px"});
    if (show) chooseTab(get("editor-tab-report"));
  }

  function showReport() {
    const tab = get("editor-work-tab-inspect");
    chooseTab(tab);
    chooseTab(get("editor-tab-report"));
    tab.focus();
  }

  function validateForm() {
    if (get("editor-fields").hidden && !form.checkValidity()) chooseTab(get("editor-work-tab-fields"));
    return form.reportValidity();
  }

  for (const id of ["editor-context-report", "editor-feedback-report"]) {
    get(id).addEventListener("click", showReport);
  }
  get("editor-context-preview").addEventListener("click", () => {
    const tab = get("editor-work-tab-preview");
    chooseTab(tab);
    tab.focus();
  });

  async function initOptions() {
    const response = await fetch("editor-options.json");
    if (!response.ok) throw new Error("无法加载角色字段选项。");
    const data = await response.json();
    for (const select of form.querySelectorAll("[data-editor-options]")) {
      const group = select.dataset.editorOptions;
      for (const [id, text] of data[group]) {
        const option = new Option(text, id);
        if (group !== "blood") option.dataset.i18n = "editor.options." + group + "." + id;
        select.add(option);
      }
    }
    for (const box of form.querySelectorAll("[data-editor-checks]")) {
      const group = box.dataset.editorChecks;
      for (const [id, text] of data[group]) {
        const label = document.createElement("label");
        label.title = text;
        label.dataset.i18nTitle = "editor.options." + group + "." + id;
        const control = document.createElement("input");
        control.type = "checkbox";
        control.name = group + "." + id;
        control.dataset.editorLabel = text;
        control.disabled = !current;
        const caption = document.createElement("span");
        caption.textContent = text;
        caption.dataset.i18n = label.dataset.i18nTitle;
        label.append(control, caption);
        box.append(label);
      }
    }
  }
  const optionsReady = initOptions().catch((error) => report(error.message, false));

  const fullname = () => {
    get("editor-fullname").value = [get("editor-lastname").value.trim(), get("editor-firstname").value.trim()].filter(Boolean).join(" ");
  };
  for (const id of ["editor-lastname", "editor-firstname"]) get(id).addEventListener("input", fullname);
  form.addEventListener("submit", (event) => event.preventDefault());

  const primaryLabels = {lastname:"姓",firstname:"名",nickname:"昵称",personality:"性格",comment:"备注",blood:"血型",
    club:"社团",birth_month:"生日月",birth_day:"生日日",weak_point:"敏感部位"};
  get("editor-preview-diff").addEventListener("click", () => {
    if (!validateForm()) return;
    showReport();
    if (native && window.onionEditorNative?.hasCard()) {
      void window.onionEditorNative.diff();
      return;
    }
    const fields = [];
    for (const control of form.elements) {
      const input = control.type === "checkbox";
      if (!control.name || control.disabled || (input ? !control.checked : !control.value.trim())) continue;
      const label = control.dataset.editorLabel || primaryLabels[control.name];
      const value = input ? "已勾选" : control.selectedOptions?.[0]?.text || control.value.trim();
      fields.push(label + "  " + value);
    }
    if (newImage.getAttribute("src")) fields.push("预览图  已准备新的裁剪预览");
    report(fields.length ? ["界面草稿预览", "这些改动只在当前页面显示。", "", ...fields].join("\n") : "当前没有草稿改动。");
  });
  get("editor-show-json").addEventListener("click", () => {
    if (native && window.onionEditorNative?.hasCard()) void window.onionEditorNative.inspectJSON();
    else chooseTab(get("editor-tab-json"));
  });

  async function looksLikePNG(file) {
    if (!/\.png$/i.test(file.name)) return false;
    try {
      const header = new Uint8Array(await file.slice(0, pngSignature.length).arrayBuffer());
      return pngSignature.every((value, index) => header[index] === value);
    } catch {
      return false;
    }
  }

  function imagePreview(img, placeholder, url, filename) {
    const old = img.getAttribute("src");
    if (old) URL.revokeObjectURL(old);
    img.hidden = !url;
    get(placeholder).hidden = Boolean(url);
    if (url) {
      img.src = url;
      img.title = filename;
    } else {
      img.removeAttribute("src");
      img.removeAttribute("title");
    }
  }

  function showCardPreview(url, {name, width, height, game}) {
    imagePreview(cardImage, "editor-card-placeholder", url, name);
    if (url) contextImage.src = url;
    else contextImage.removeAttribute("src");
    contextImage.hidden = !url;
    get("editor-context-empty").hidden = Boolean(url);
    const filename = get("editor-context-filename");
    filename.setAttribute("data-onion-literal", "");
    filename.dataset.onionLiteral = "";
    filename.textContent = filename.title = name;
    get("editor-context-size").textContent = width + " × " + height;
    const format = get("editor-context-game");
    format.textContent = game?.toUpperCase() || "";
    format.hidden = !game;
  }

  function fileKey(file) {
    if (file.path) return file.path.toLowerCase();
    return [file.name.toLowerCase(), file.size, file.lastModified].join("\n");
  }

  async function loadCard(file) {
    if (native && file.path) {
      await window.onionEditorNative.load(file.path);
      return;
    }
    const version = ++loadVersion;
    if (!await looksLikePNG(file)) {
      if (version === loadVersion) report("请选择有效的 PNG 文件。");
      return;
    }
    const url = URL.createObjectURL(file);
    const probe = new Image();
    probe.src = url;
    try { await probe.decode(); }
    catch {
      URL.revokeObjectURL(url);
      if (version === loadVersion) report("无法读取所选 PNG 的图片预览。");
      return;
    }
    if (version !== loadVersion) {
      URL.revokeObjectURL(url);
      return;
    }
    const key = fileKey(file);
    if (current?.key !== key) {
      form.reset();
      stagedImage = undefined;
      imagePreview(newImage, "editor-image-placeholder");
    }
    current = {key, width: probe.naturalWidth, height: probe.naturalHeight};
    showCardPreview(url, {...current, name:file.name});
    get("editor-summary-title").dataset.onionLiteral = "";
    get("editor-summary-title").textContent = file.name.replace(/\.png$/i, "");
    get("editor-summary-meta").textContent = "PNG 图片预览";
    get("editor-summary-detail").textContent = probe.naturalWidth + " × " + probe.naturalHeight + " · 角色字段未解析";
    for (const checkbox of form.querySelectorAll('[type="checkbox"]')) checkbox.disabled = false;
    renderQueue();
    report("已打开 " + file.name + " 的图片预览。\n角色字段可以试填。");
  }

  function selectQueue(key) {
    selected = key;
    updateQueueSelection();
    queueRows.get(key)?.focus();
  }

  function updateQueueSelection() {
    for (const [key, row] of queueRows) {
      row.setAttribute("aria-selected", String(selected === key));
      row.tabIndex = selected === key ? 0 : -1;
    }
    const visibleSelection = queueRows.has(selected);
    if (!visibleSelection && queueRows.size) queueRows.values().next().value.tabIndex = 0;
    get("editor-queue-load").disabled = !visibleSelection;
    get("editor-queue-remove").disabled = !visibleSelection;
  }

  function renderQueue(focus) {
    const body = get("editor-queue-rows");
    const query = queueSearch.value.trim().toLowerCase();
    const keys = Array.from(queue.keys()).filter(key => queue.get(key).name.toLowerCase().includes(query));
    if (!focus && body.contains(document.activeElement)) focus = selected;
    const shortcutFocus = queueShortcuts.contains(document.activeElement) ? document.activeElement.dataset.queueKey : undefined;
    let nextShortcutFocus;
    queueRows.clear();
    body.replaceChildren();
    queueShortcuts.replaceChildren();
    for (const [index, key] of keys.entries()) {
      const file = queue.get(key);
      const game = file.game?.toUpperCase() || "PNG";
      const row = body.insertRow();
      queueRows.set(key, row);
      const status = queueStatus.get(key) || (current?.key === key ? (native ? "编辑中" : "已预览") : "待处理");
      for (const text of [file.name, game, status]) {
        const cell = row.insertCell();
        cell.textContent = text;
        cell.title = text;
      }
      row.addEventListener("click", () => selectQueue(key));
      row.addEventListener("dblclick", () => loadCard(file));
      row.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          void loadCard(file);
        } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          const next = index + (event.key === "ArrowDown" ? 1 : -1);
          if (keys[next]) {
            event.preventDefault();
            selectQueue(keys[next]);
          }
        } else if (event.key === " ") {
          event.preventDefault();
          selectQueue(key);
        }
      });

      const item = document.createElement("li");
      const shortcut = document.createElement("button");
      shortcut.type = "button";
      shortcut.dataset.queueKey = key;
      shortcut.title = file.name;
      if (current?.key === key) shortcut.setAttribute("aria-current", "true");
      const name = document.createElement("span");
      name.className = "editor-shortcut-name";
      name.setAttribute("data-onion-literal", "");
      name.dataset.onionLiteral = "";
      name.textContent = file.name;
      const type = document.createElement("span");
      type.className = "editor-shortcut-type";
      type.textContent = game;
      shortcut.append(name, type);
      shortcut.addEventListener("click", () => {
        if (current?.key !== key) void loadCard(file);
      });
      item.append(shortcut);
      queueShortcuts.append(item);
      if (shortcutFocus === key) nextShortcutFocus = shortcut;
    }
    updateQueueSelection();
    if (focus) (queueRows.get(focus) || queueRows.values().next().value || queueSearch).focus();
    if (shortcutFocus) (nextShortcutFocus || queueSearch).focus();
    get("editor-queue-clear").disabled = !queue.size;
    get("editor-queue-count").textContent = queue.size;
    get("editor-context-queue-count").textContent = query ? keys.length + " / " + queue.size : queue.size;
    const noMatch = Boolean(queue.size && query && !keys.length);
    get("editor-queue-no-match").hidden = !noMatch;
    const empty = get("editor-queue-shortcuts-empty");
    empty.hidden = Boolean(keys.length);
    empty.textContent = noMatch ? "没有符合搜索词的卡片" : "队列为空";
    const chooser = get("editor-add-to-queue");
    chooser.classList.toggle("has-items", Boolean(queue.size));
    chooser.textContent = queue.size ? "添加 PNG" : "将 PNG 拖入队列，或点击添加";
    page.dispatchEvent(new Event("onion:editor-queue"));
  }

  queueSearch.addEventListener("input", () => renderQueue());

  async function addFiles(files) {
    let added = 0;
    for (const file of files) {
      if (!queue.has(fileKey(file)) && await looksLikePNG(file)) {
        queue.set(fileKey(file), file);
        added++;
      }
    }
    renderQueue();
    report(added ? "已将 " + added + " 张 PNG 加入编辑队列。" : "没有新的有效 PNG 加入编辑队列。");
  }

  get("editor-queue-load").addEventListener("click", () => {
    const file = queue.get(selected);
    if (file) void loadCard(file);
  });
  get("editor-queue-remove").addEventListener("click", () => {
    if (!queue.delete(selected)) return;
    queueStatus.delete(selected);
    queueRows.delete(selected);
    selected = queueRows.keys().next().value;
    renderQueue(selected);
  });
  get("editor-queue-clear").addEventListener("click", () => {
    queue.clear();
    queueStatus.clear();
    selected = undefined;
    renderQueue();
    if (native) report("编辑队列已清空。");
  });

  let queuePicker = false;
  function chooseCards(queueMode) {
    if (native) {
      void window.onionEditorNative.chooseCards(queueMode);
      return;
    }
    queuePicker = queueMode;
    cardFiles.click();
  }
  get("editor-choose-card").addEventListener("click", () => chooseCards(false));
  get("editor-open-card").addEventListener("click", () => chooseCards(false));
  get("editor-add-to-queue").addEventListener("click", () => chooseCards(true));
  cardFiles.addEventListener("change", () => {
    const files = Array.from(cardFiles.files);
    if (files.length) void (queuePicker || files.length > 1 ? addFiles(files) : loadCard(files[0]));
    cardFiles.value = "";
  });
  get("editor-replace-image").addEventListener("click", () => {
    replaceAfterCrop = native && window.onionEditorNative?.hasCard();
    if (replaceAfterCrop && stagedImage) void window.onionEditorNative.commitPreview(stagedImage);
    else previewFile.click();
  });
  get("editor-choose-image").addEventListener("click", () => {
    replaceAfterCrop = false;
    previewFile.click();
  });
  previewFile.addEventListener("change", () => {
    if (previewFile.files.length) void startCrop(previewFile.files[0], replaceAfterCrop);
    replaceAfterCrop = false;
    previewFile.value = "";
  });

  function hasFiles(event) { return Array.from(event.dataTransfer?.types || []).includes("Files"); }
  function clearDropTargets() { page.querySelectorAll(".is-drop-target").forEach((node) => node.classList.remove("is-drop-target")); }
  page.addEventListener("dragover", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    if (!native || event.target.closest('[data-editor-drop="image"]')) event.stopPropagation();
    event.dataTransfer.dropEffect = "copy";
    const target = event.target.closest("[data-editor-drop]");
    if (!target?.classList.contains("is-drop-target")) {
      clearDropTargets();
      target?.classList.add("is-drop-target");
    }
  });
  page.addEventListener("dragleave", (event) => {
    if (!page.contains(event.relatedTarget)) clearDropTargets();
  });
  page.addEventListener("drop", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    clearDropTargets();
    const files = Array.from(event.dataTransfer.files);
    if (!files.length) return;
    const target = event.target.closest("[data-editor-drop]")?.dataset.editorDrop;
    if (native && target !== "image" && files.some((file) => /\.png$/i.test(file.name))) {
      droppedImage = files.length === 1 ? files[0] : undefined;
      return;
    }
    event.stopPropagation();
    if (target === "image") void startCrop(files[0]);
    else if (target === "queue" || files.length > 1) void addFiles(files);
    else if (target === "card" || /\.png$/i.test(files[0].name)) void loadCard(files[0]);
    else void startCrop(files[0]);
  });

  function installSplitter(handleId, layoutId, axis, first, second) {
    const handle = get(handleId);
    const layout = get(layoutId);
    const low = Number(handle.getAttribute("aria-valuemin"));
    const high = Number(handle.getAttribute("aria-valuemax"));
    let position = Number(handle.getAttribute("aria-valuenow"));
    const move = (value) => {
      position = Math.round(Math.max(low, Math.min(high, value)));
      handle.setAttribute("aria-valuenow", String(position));
      layout.style.setProperty(first, position + "fr");
      layout.style.setProperty(second, (100 - position) + "fr");
    };
    handle.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      handle.setPointerCapture(event.pointerId);
      handle.onpointermove = (next) => {
        const bounds = layout.getBoundingClientRect();
        move(axis === "x" ? 100 * (next.clientX - bounds.left) / bounds.width : 100 * (next.clientY - bounds.top) / bounds.height);
      };
    });
    handle.addEventListener("lostpointercapture", () => {handle.onpointermove = null;});
    handle.addEventListener("keydown", (event) => {
      const map = axis === "x" ? {ArrowLeft:position-3,ArrowRight:position+3} : {ArrowUp:position-3,ArrowDown:position+3};
      const value = {Home:low,End:high,...map}[event.key];
      if (value !== undefined) {event.preventDefault();move(value);}
    });
  }
  installSplitter("editor-splitter","editor-layout","x","--editor-left","--editor-right");
  installSplitter("editor-kkex-splitter","editor-kkex-layout","y","--editor-kkex-top","--editor-kkex-bottom");

  async function startCrop(file, commit = false) {
    if (current?.readOnlyReason) { report(current.readOnlyReason); return; }
    const version = ++cropVersion;
    if (!imageExtensions.test(file.name)) {report("请选择 PNG、JPG、BMP 或 WebP 图片。");return;}
    const url = URL.createObjectURL(file);
    const probe = new Image();
    probe.src = url;
    try {await probe.decode();}
    catch {
      URL.revokeObjectURL(url);
      if (version === cropVersion) report("无法读取选择的图片。");
      return;
    }
    if (version !== cropVersion) {URL.revokeObjectURL(url);return;}
    if (crop) URL.revokeObjectURL(crop.url);
    crop = {url, file, probe, commit, x: .5, y: .5, targetWidth: current?.width || 252, targetHeight: current?.height || 352};
    cropImage.src = url;
    cropRange.value = "100";
    get("editor-crop-apply").disabled = false;
    if (!cropDialog.open) cropDialog.showModal();
    updateCrop();
  }

  function cropBox() {
    const iw = crop.probe.naturalWidth;
    const ih = crop.probe.naturalHeight;
    const ratio = crop.targetWidth / crop.targetHeight;
    const width = Math.min(iw, ih * ratio) * Number(cropRange.value) / 100;
    const height = width / ratio;
    const left = Math.max(0, Math.min(iw - width, crop.x * iw - width / 2));
    const top = Math.max(0, Math.min(ih - height, crop.y * ih - height / 2));
    return {iw,ih,width,height,left,top};
  }

  function updateCrop() {
    if (!crop || !cropDialog.open) return;
    const box = cropBox();
    const width = cropStage.clientWidth;
    const height = cropStage.clientHeight;
    const fit = Math.min(width / box.iw, height / box.ih);
    cropFrame.style.left = (width - box.iw * fit) / 2 + box.left * fit + "px";
    cropFrame.style.top = (height - box.ih * fit) / 2 + box.top * fit + "px";
    cropFrame.style.width = box.width * fit + "px";
    cropFrame.style.height = box.height * fit + "px";
    get("editor-crop-hint").textContent = "模板比例 " + crop.targetWidth + " × " + crop.targetHeight +
      "。拖动粉色框或用方向键移动，滑条和滚轮可调整裁剪范围。";
  }

  cropRange.addEventListener("input", updateCrop);
  new ResizeObserver(updateCrop).observe(cropStage);

  cropStage.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || !crop || event.target !== cropFrame) return;
    const start = cropBox();
    crop.x = (start.left + start.width / 2) / start.iw;
    crop.y = (start.top + start.height / 2) / start.ih;
    const initial = {x: crop.x, y: crop.y, left: event.clientX, top: event.clientY};
    const fit = Math.min(cropStage.clientWidth / start.iw, cropStage.clientHeight / start.ih);
    cropStage.setPointerCapture(event.pointerId);
    cropStage.onpointermove = (move) => {
      crop.x = initial.x + (move.clientX - initial.left) / (fit * start.iw);
      crop.y = initial.y + (move.clientY - initial.top) / (fit * start.ih);
      updateCrop();
    };
  });
  cropStage.addEventListener("lostpointercapture", () => {cropStage.onpointermove = null;});
  cropStage.addEventListener("wheel", (event) => {
    if (!crop) return;
    event.preventDefault();
    cropRange.value = String(Number(cropRange.value) + (event.deltaY > 0 ? 5 : -5));
    updateCrop();
  }, {passive:false});
  cropStage.addEventListener("keydown", (event) => {
    const offset = {ArrowLeft:[-.025,0],ArrowRight:[.025,0],ArrowUp:[0,-.025],ArrowDown:[0,.025]}[event.key];
    if (!crop || !offset) return;
    event.preventDefault();
    crop.x = Math.max(0, Math.min(1, crop.x + offset[0]));
    crop.y = Math.max(0, Math.min(1, crop.y + offset[1]));
    updateCrop();
  });

  get("editor-crop-cancel").addEventListener("click", () => cropDialog.close());
  cropDialog.addEventListener("close", () => {
    if (crop) URL.revokeObjectURL(crop.url);
    crop = undefined;
    cropImage.removeAttribute("src");
  });
  get("editor-crop-apply").addEventListener("click", () => {
    if (!crop) return;
    const candidate = crop;
    const box = cropBox();
    if (box.width * box.height > 16000000) {
      get("editor-crop-hint").textContent = "裁剪后的图片尺寸过大，请缩小裁剪范围。";
      return;
    }
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(box.width));
    canvas.height = Math.max(1, Math.round(box.height));
    const context = canvas.getContext("2d");
    context.drawImage(crop.probe,box.left,box.top,box.width,box.height,0,0,canvas.width,canvas.height);
    get("editor-crop-apply").disabled = true;
    canvas.toBlob((result) => {
      if (crop !== candidate || !cropDialog.open) return;
      if (result) {
        stagedImage = result;
        imagePreview(newImage, "editor-image-placeholder", URL.createObjectURL(result), candidate.file.name);
        chooseTab(get("editor-work-tab-preview"));
        report("已准备 " + candidate.file.name + " 的新预览图。");
      } else {
        report("无法生成裁剪预览。");
      }
      cropDialog.close();
      if (result && candidate.commit) void window.onionEditorNative.commitPreview(result);
    }, "image/png");
  });

  function encodedURL(data, type) {
    return URL.createObjectURL(new Blob([Uint8Array.from(atob(data), (value) => value.charCodeAt(0))], {type}));
  }

  async function showNativeCard(view) {
    await optionsReady;
    form.reset();
    const readOnly = Boolean(view.readOnlyReason);
    current = {key: view.path.toLowerCase(), width:view.width, height:view.height, readOnlyReason:view.readOnlyReason};
    const warning = get("editor-readonly-warning");
    warning.textContent = view.readOnlyReason || "";
    warning.hidden = !readOnly;
    const queued = queue.get(current.key);
    if (queued) {
      selected = current.key;
      if (queued.game !== view.game) {
        queued.game = view.game;
        queueStatus.delete(current.key);
      }
    }
    stagedImage = undefined;
    imagePreview(newImage, "editor-image-placeholder");
    const name = view.path.split(/[\\/]/).at(-1);
    showCardPreview(view.preview ? encodedURL(view.preview, "image/png") : null, {name, width:view.width, height:view.height, game:view.game});
    get("editor-summary-title").dataset.onionLiteral = "";
    get("editor-summary-title").textContent=view.title;
    get("editor-summary-meta").textContent=(view.game==="kks" ? "KKS / Koikatsu Sunshine" : "KK / Koikatu")+"  ·  "+view.version;
    get("editor-summary-detail").dataset.onionLiteral="";
    get("editor-summary-detail").textContent=view.width+" × "+view.height+" · "+name;
    const personality=get("editor-personality");
    personality.replaceChildren(new Option("保持原值", ""));
    for (const {label, id} of view.personalities) {
      const option = new Option(label, String(id));
      option.dataset.i18n = "editor.options.personality." + id;
      personality.add(option);
    }
    for (const field of form.elements) {
      if (!field.name) continue;
      if (field.type === "checkbox") {
        const [group,key] = field.name.split(".");
        const supported = key in (view.fields[group] || {});
        field.disabled = readOnly || !supported;
        if (group === "attributes") field.closest("label").hidden = !supported;
        field.checked = view.fields[group]?.[key] === true;
      } else {
        field.disabled = readOnly;
        const value = view.fields[field.name];
        if (field.tagName === "SELECT" && value != null && !Array.from(field.options).some((option) => option.value === String(value))) {
          field.add(new Option(String(value), String(value)));
        }
        const birth=field.name==="birth_month" || field.name==="birth_day";
        field.value = birth && value!=null ? (value>0 ? Math.min(Number(field.max),value) : "") : value ?? "";
        if (field.name === "comment") field.readOnly = value == null;
      }
    }
    fullname();
    if (view.fullname || !get("editor-fullname").value) get("editor-fullname").value=view.fullname || view.title;
    for (const [id, value] of [["editor-detail", view.details], ["editor-face", view.face]]) {
      window.onionI18n.present(get(id).querySelector("p"), () => window.onionReportText(value));
    }
    get("editor-json").querySelector("p").textContent="点击 JSON 查看当前角色卡的解析结果。";
    renderQueue();
    report(view.report);
  }

  function addNativeQueue(items) {
    let added=0;
    const failed=[];
    for (const file of items) {
      if (file.error) failed.push(file.name+" · "+file.error);
      else if (!queue.has(fileKey(file))) {queue.set(fileKey(file),file);added++;}
    }
    renderQueue();
    report(["已加入编辑队列 "+added+" 张。",...failed.slice(0,12)].join("\n"));
    return added;
  }

  window.onionEditorUI={get,form,page,report,chooseTab,validateForm,encodedURL,showNativeCard,addNativeQueue,
    setQueueStatus:(path,status)=>{
      const key=path.toLowerCase();
      if (queue.has(key)) {
        queueStatus.set(key,status);
        const row=queueRows.get(key);
        if (row) row.cells[2].textContent=status;
      }
    },
    showDroppedImage:()=>{
      const image=droppedImage;
      droppedImage=undefined;
      if (!image) return false;
      void startCrop(image);
      return true;
    },
    clearDroppedImage:()=>{droppedImage=undefined;},
    paths:()=>Array.from(queue.values(),(file)=>file.path).filter(Boolean)};
})();

