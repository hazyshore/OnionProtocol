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
  let preferencesLoaded = false;
  let loadingPreferences = false;
  let saveTimer;
  let savedPreferences = Promise.resolve();
  const resultTimers = new Map();
  let working = "";
  let passwordRequest = null;
  let answeredPassword = "";
  const passwordActions = ["password-cancel-task", "password-skip", "password-submit"].map(field);

  function status(mode, message) {
    field(mode + "-status").textContent = (mode === "pack" ? "伪装进度" : "解包进度") + "：" + message;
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

  function addEntries(queue, rows) {
    for (const item of rows || []) {
      if (!item.path || (queue.mode === "pack" && !item.directory)) continue;
      const id = item.path.replaceAll("/", "\\").toLowerCase();
      if (!queue.entries.has(id)) queue.entries.set(id, item);
    }
    renderQueue(queue);
  }

  function renderQueue(queue) {
    const fragment = document.createDocumentFragment();
    for (const [key, item] of queue.entries) {
      const row = document.createElement("li");
      row.title = item.path;
      const name = document.createElement("span");
      name.textContent = item.path;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "archive-remove";
      remove.textContent = "×";
      remove.setAttribute("aria-label", "移除 " + item.name);
      remove.onclick = () => {
        queue.entries.delete(key);
        renderQueue(queue);
        queue.element.querySelector("[data-pick-archive]").focus();
      };
      row.append(remove, name);
      fragment.append(row);
    }
    queue.list.replaceChildren(fragment);
  }

  async function loadQueue(queue, load, reportEmpty = false) {
    const revision = queue.revision;
    try {
      const rows = await load();
      if (revision !== queue.revision) return;
      if (rows?.length) {
        addEntries(queue, rows);
        status(queue.mode, "等待任务");
      } else if (reportEmpty) {
        status(queue.mode, queue.mode === "pack" ? "请拖入待打包的文件夹。" : "没有可加入解包队列的文件或文件夹。");
      }
    } catch (error) {
      if (revision === queue.revision) status(queue.mode, error?.message || String(error));
    }
  }

  for (const element of page.querySelectorAll("[data-archive-queue]")) {
    const mode = element.dataset.archiveQueue;
    const queue = {mode, element, list:element.querySelector(".archive-list"), entries:new Map(), revision:0};
    queues.set(mode, queue);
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
          return {path:name, name, directory:folder};
        });
        addEntries(queue, rows);
        picker.value = "";
      };
    }
    element.addEventListener("dragover", event => {
      if (!event.dataTransfer.types.includes("Files")) return;
      event.preventDefault();
      element.classList.add("is-dragging");
    });
    element.addEventListener("dragleave", event => {
      if (!element.contains(event.relatedTarget)) element.classList.remove("is-dragging");
    });
    element.addEventListener("drop", event => {
      event.preventDefault();
      element.classList.remove("is-dragging");
      if (nativeDrop) return;
      const rows = Array.from(event.dataTransfer.items).map(item => {
        const entry = item.webkitGetAsEntry?.();
        if (entry) return {path:entry.fullPath, name:entry.name, directory:entry.isDirectory};
        const file = item.getAsFile();
        return file ? {path:file.name, name:file.name, directory:false} : null;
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
      renderQueue(queue);
      status(queue.mode, "等待任务");
    };
  }

  for (const button of page.querySelectorAll("[data-archive-output]")) {
    button.onclick = async () => {
      if (!api?.ArchiveOpenOutput) {
        notice("打开输出目录", "输出目录将在接入后端后由设置提供。");
        return;
      }
      try { await api.ArchiveOpenOutput(button.dataset.archiveOutput); }
      catch (error) { notice("打开输出目录失败", error?.message || String(error)); }
    };
  }
  for (const button of page.querySelectorAll("[data-archive-help]")) {
    button.onclick = () => {
      const pack = button.dataset.archiveHelp === "pack";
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
    const motion = matchMedia("(prefers-reduced-motion: reduce)");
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
      if (!amount || motion.matches) {
        draw(0);
        return;
      }
      const previous = amount;
      const time = performance.now();
      const tick = now => {
        if (motion.matches) { draw(0); return; }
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
      if (!motion.matches) {
        const tick = now => {
          if (timer === undefined || motion.matches) return;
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
    window.addEventListener("onion:page", ({detail}) => {if (detail !== "unpack") stop(true);});
  }

  const settingsButton = field("settings");
  const settingsDialog = field("settings-dialog");
  const settingsError = field("settings-error");
  const location = kind => field("dir-" + kind);
  settingsButton.hidden = !nativeJobs;
  function settingsMessage(message = "") {
    settingsError.hidden = !message;
    settingsError.textContent = message;
  }
  settingsButton.onclick = async () => {
    try {
      const current = await api.ArchiveGetSettings();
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
      await api.ArchiveSaveSettings({
        out_unpack:location("unpack").value, out_pack:location("pack").value,
        media_pool:location("media").value, unpack_output_to_source:location("source").checked
      });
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
    window.addEventListener("onion:page", ({detail}) => {if (detail === "unpack") void restorePreferences();});
    for (const form of page.querySelectorAll(".archive-keys, .archive-options, .archive-rules")) {
      form.addEventListener("change", event => {if (event.target.type !== "file") scheduleRemember();});
    }
  }

  function percentage(mode, value) {
    const task = field(mode+"-status").parentElement;
    task.querySelector("progress").value = value;
    task.querySelector(".archive-progress span").textContent = value + "%";
  }

  function showResult(mode, state, summary) {
    const button = page.querySelector('[data-archive-start="' + mode + '"]');
    const title = button.querySelector(".archive-start-title span");
    const initial = mode === "pack" ? "开始伪装" : "开始解包";
    clearTimeout(resultTimers.get(mode));
    button.dataset.result = state;
    title.textContent = summary;
    resultTimers.set(mode, setTimeout(() => {
      if (button.dataset.result === state) {
        title.textContent = initial;
        delete button.dataset.result;
      }
    }, state === "success" ? 3000 : 4200));
  }

  async function execute(mode) {
    if (working) return;
    const parameters = request(mode);
    const pendingSave = remember();
    working = mode;
    const cancel = page.querySelector('[data-archive-cancel="' + mode + '"]');
    const controls = Array.from(page.querySelectorAll("button,input,textarea,select"), node => [node,node.disabled]);
    for (const [node] of controls) node.disabled = true;
    cancel.disabled = false;
    cancel.hidden = false;
    percentage(mode, 0);
    status(mode, "正在准备任务");
    let polling = false;
    let active = true;
    const timer = setInterval(async () => {
      if (polling) return;
      polling = true;
      try {
        const current = await api.ArchiveProgress();
        if (active && current.mode === mode && current.running) {
          const progress = current.total ? Math.floor(current.current * 100 / current.total) : 0;
          percentage(mode, progress);
          status(mode, current.password ? "等待输入解包密码" : current.phase);
          if (mode === "unpack" && api.ArchiveAnswerPassword) showPasswordRequest(current.password);
        }
      } catch {} finally {polling = false;}
    }, 300);
    try {
      await pendingSave;
      const result = await api.ArchiveExecute(parameters);
      const rows = result.items || [];
      const state = result.status || (result.cancelled ? "cancelled" : !result.completed ? "failed" : result.completed < rows.length ? "partial" : "success");
      if (!result.cancelled) percentage(mode, 100);
      const summary = "完成 " + result.completed + " / " + rows.length + " 项";
      status(mode, result.cancelled ? "已取消，" + summary : summary);
      if (mode === "unpack" && field("clear-when-done").checked && ["success","partial"].includes(state)) {
        queues.get(mode).entries.clear();
        renderQueue(queues.get(mode));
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
      for (const [node, old] of controls) node.disabled = old;
      cancel.hidden = true;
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
