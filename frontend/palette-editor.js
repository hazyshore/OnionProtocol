(() => {
  const themes = window.onionThemes;
  if (!themes) return;
  const {roles, modes, hex, valid, usable, derive, contrast, write} = window.onionPalette;
  const get = id => document.getElementById(id);
  const api = window.onionDesktopApp;
  const dialog = get("palette-editor"), preview = dialog.querySelector(".pe-preview");
  const base = get("pe-base"), name = get("pe-name"), notice = get("palette-notice");
  const message = get("pe-message"), sheet = get("pe-window"), history = [], fields = [];
  const defaults = {
    "new": "自定义配色",
    "edit": "编辑配色",
    "copy": "创建副本",
    "delete": "删除配色",
    "reset": "恢复默认主题",
    "import": "导入配色",
    "export": "导出配色",
    "save": "保存并应用",
    "cancel": "取消",
    "undo": "撤销",
    "revert": "还原配色",
    "name": "配色名称",
    "start": "起始配色",
    "preview": "实时预览",
    "more": "更多颜色",
    "hint": "修改强调色会联动按钮、悬停和选中颜色。",
    "local": "预览使用模拟桌面，保存后应用到所有窗口。",
    "load": "无法读取个人配色。",
    "confirm": "确认删除这套配色？",
    "after": "删除后改用冰川蓝，保留当前明暗和透明设置。",
    "invalid": "配色文件无效，请检查文件版本、颜色值和大小。",
    "failed": "操作失败，当前配色已保留。",
    "taken": "配色名称已存在，请换一个名称。",
    "renamed": "同名配色已存在，已为副本建议新名称。",
    "badname": "请输入 1 到 40 个字符的配色名称。",
    "badhex": "请输入六位十六进制色值。",
    "minimum": "最低对比度",
    "low": "对比度不足，请调整至 4.5 ∶ 1 或以上。",
    "exported": "配色文件已导出。",
    "saved": "已保存并应用配色。",
    "accent-dark": "强调色",
    "canvas": "窗口背景",
    "surface": "内容面板",
    "ink": "正文",
    "muted": "辅助文字",
    "paper": "次级面板",
    "sunken": "侧栏",
    "stage": "预览底色",
    "line": "分隔线",
    "control-line": "控件边框",
    "accent": "焦点",
    "accent-hover": "悬停",
    "accent-soft": "选中背景",
    "accent-line": "选中边框",
    "scroll-thumb": "滚动条",
    "on-accent": "按钮文字",
    "cards": "全部卡片",
    "star": "我的收藏",
    "check": "检查依赖",
    "ready": "已安装",
    "missing": "缺少 Mod",
    "old": "版本过低"
  };
  const text = key => window.onionI18n?.lookup(`settings.studio.${key}`) || defaults[key];
  const modeName = m => get("settings-themes").querySelector('input[value="' + m + '"]').nextElementSibling.nextElementSibling.textContent;
  const compare = value => value.trim().toLowerCase();
  let data, baseline, editing, blendTimer, busy = false;

  function status(key = "", bad = false) {
    const target = dialog.open ? message : notice;
    target.textContent = key ? text(key) : "";
    target.classList.toggle("pe-error", bad);
    if (target === notice) {
      target.hidden = !key;
      target.toggleAttribute("data-saved", key === "saved");
    }
  }

  function taken(candidate, except) {
    return themes.entries().some(([id, label]) => id !== except && compare(label) === compare(candidate));
  }
  function unique(label) {
    let candidate = label, n = 1;
    while (taken(candidate)) {
      const suffix = " (" + (++n) + ")";
      candidate = [...label].slice(0, 40 - suffix.length).join("") + suffix;
    }
    return candidate;
  }

  function builtInOrCopy(id) {
    const doc = themes.documentFor(id);
    doc.name = unique(doc.name);
    return doc;
  }

  function remember() {
    history.push({data:structuredClone(data), origin:base.dataset.origin});
    if (history.length > 60) history.shift();
  }

  const scores = new WeakMap();
  function showScore(score, mode, value) {
    const last = scores.get(score);
    if (last?.frame) cancelAnimationFrame(last.frame);
    const start = performance.now();
    const from = dialog.hasAttribute("data-blend") && dialog.open ? last?.value : value;
    const label = modeName(mode);
    const draw = current => {
      const t = Math.min(1, Math.max(0, current - start) / 185);
      const n = !dialog.open || from == null ? value : value + (from - value) * (1 - t) ** 3;
      score.textContent = label + " " + n.toFixed(2) + " ∶ 1";
      scores.set(score, {value:n, frame:n !== value ? requestAnimationFrame(draw) : 0});
    };
    draw(start);
  }

  function validate() {
    let issue = "";
    if (!valid(data)) issue = text("badname");
    else if (taken(data.name, editing)) issue = text("taken");
    for (const mode of modes) {
      const {a,b,value} = contrast(data[mode]);
      const score = get("pe-" + mode + "-score");
      showScore(score, mode, value);
      score.classList.toggle("pe-error", value < 4.5);
      if (!issue && value < 4.5) issue = modeName(mode) + " · " + text(a) + " / " + text(b) + " " + text("low");
    }
    if (fields.some(item => item.input.getAttribute("aria-invalid") === "true")) issue = text("badhex");
    message.textContent = issue;
    message.classList.toggle("pe-error", !!issue);
    get("pe-save").disabled = get("pe-export").disabled = !!issue;
    get("pe-caption").textContent = data.name;
    return !issue;
  }

  function localBlend(enabled) {
    clearTimeout(blendTimer);
    dialog.toggleAttribute("data-blend", enabled);
    if (enabled) blendTimer = setTimeout(() => dialog.removeAttribute("data-blend"), 290);
  }

  function render(animate = false) {
    localBlend(animate);
    name.value = data.name;
    for (const {input,picker,key,mode} of fields) {
      const color = data[mode][key];
      picker.value = color;
      picker.style.backgroundColor = color;
      input.value = color.toUpperCase();
      input.removeAttribute("aria-invalid");
    }
    write(preview, data);
    get("pe-undo").disabled = !history.length;
    validate();
  }

  function setMode(value) {
    sheet.dataset.theme = value.endsWith("dark") ? "dark" : "light";
    sheet.dataset.material = value.startsWith("glass") ? "glass" : "solid";
  }

  function populateModes() {
    const container = get("pe-modes");
    container.replaceChildren();
    const current = document.documentElement.dataset.appearance;
    for (const item of get("settings-themes").children) {
      const clone = item.cloneNode(true);
      clone.style.removeProperty("--choice-x");
      clone.style.removeProperty("--choice-y");
      const radio = clone.querySelector("input");
      radio.name = "pe-mode";
      radio.checked = radio.value === current;
      container.append(clone);
    }
    setMode(current);
  }
  get("pe-modes").onchange = event => {
    const current = (sheet.dataset.material === "glass" ? "glass-" : "") + sheet.dataset.theme;
    window.onionThemeMotion.choose(event.target, current);
    localBlend(true);
    setMode(event.target.value);
  };

  function populateFields() {
    fields.length = 0;
    const basic = get("pe-basic"), advanced = get("pe-advanced");
    basic.replaceChildren();
    advanced.replaceChildren();
    for (const [i,key] of roles.entries()) {
      const row = i < 5 ? basic : advanced;
      const label = document.createElement("span");
      label.textContent = text(key);
      row.append(label);
      for (const mode of modes) {
        const box = document.createElement("div"), picker = document.createElement("input"), input = document.createElement("input");
        box.className = "pe-color";
        picker.type = "color";
        input.type = "text";
        input.maxLength = 7;
        input.spellcheck = false;
        input.autocomplete = "off";
        input.id = "pe-" + mode + "-" + key;
        const caption = modeName(mode) + " · " + text(key);
        picker.setAttribute("aria-label", caption);
        input.setAttribute("aria-label", caption + " HEX");
        box.append(picker, input);
        row.append(box);
        fields.push({mode,key,picker,input});

        function update(value) {
          const color = value.toLowerCase();
          if (color === data[mode][key].toLowerCase()) {
            input.removeAttribute("aria-invalid");
            input.value = color.toUpperCase();
            validate();
            return;
          }
          remember();
          data[mode][key] = color;
          if (key === "accent-dark") derive(data[mode], mode);
          render();
        }
        picker.oninput = () => update(picker.value);
        input.onfocus = () => input.select();
        input.oninput = () => {
          const color = "#" + input.value.trim().replace(/^#/, "");
          if (hex.test(color)) update(color);
          else {
            input.setAttribute("aria-invalid", "true");
            validate();
          }
        };
        input.onkeydown = e => {
          if (e.key === "Enter") input.blur();
          if (e.key === "Escape" && input.hasAttribute("aria-invalid")) {
            e.preventDefault();
            update(data[mode][key]);
          }
        };
      }
    }
  }

  function openEditor(kind, imported) {
    editing = kind === "edit" ? themes.current() : "";
    const id = themes.current();
    data = imported || (editing ? themes.documentFor(id) : builtInOrCopy(id));
    const rename = imported && taken(data.name);
    if (rename) data.name = unique(data.name);
    baseline = structuredClone(data);
    base.replaceChildren(...themes.entries().map(([key,label]) => new Option(label,key)));
    base.value = base.dataset.origin = id;
    get("pe-origin").hidden = !!editing || !!imported;
    get("pe-title").textContent = text(kind);
    get("pe-more").open = false;
    history.length = 0;
    populateModes();
    populateFields();
    render();
    dialog.showModal();
    if (rename && !get("pe-save").disabled) status("renamed");
    dialog.querySelector(".pe-content").scrollTop = 0;
    dialog.querySelector(".pe-controls").scrollTop = 0;
    name.focus();
    name.select();
  }

  name.oninput = () => { data.name = name.value; validate(); };
  base.onchange = () => {
    remember();
    const customName = data.name !== builtInOrCopy(base.dataset.origin).name;
    base.dataset.origin = base.value;
    const next = builtInOrCopy(base.value);
    if (customName) next.name = data.name;
    data = next;
    render(true);
  };
  get("pe-undo").onclick = () => {
    const previous = history.pop();
    if (!previous) return;
    data = previous.data;
    base.value = base.dataset.origin = previous.origin;
    render(true);
  };
  get("pe-revert").onclick = () => {
    remember();
    data = structuredClone(baseline);
    base.value = base.dataset.origin = themes.current();
    render(true);
  };
  get("pe-cancel").onclick = () => dialog.close();
  dialog.addEventListener("close", () => {
    if (dialog.open) return;
    // Keep the preview intact during fade-out. populateModes rebuilds it on open.
    fields.length = history.length = 0;
    data = baseline = null;
  });
  dialog.addEventListener("cancel", e => { if (busy) e.preventDefault(); });

  async function perform(task) {
    if (busy) return;
    busy = true;
    const editor = dialog.open;
    const focused = document.activeElement;
    const region = editor ? dialog : get("settings-palettes").closest(".settings-controls");
    region.setAttribute("aria-busy", "true");
    const disabled = [...region.querySelectorAll("button:enabled,input:enabled,select:enabled")];
    for (const el of disabled) el.disabled = true;
    try {
      await themes.idle();
      await task();
    } catch (err) {
      const code = String(err?.message || err);
      status(code.includes("palette_name_taken") ? "taken" : code.includes("invalid_palette") ? "invalid" : "failed", true);
    } finally {
      busy = false;
      for (const el of disabled) el.disabled = false;
      region.removeAttribute("aria-busy");
      if (editor && dialog.open && focused?.isConnected) focused.focus({preventScroll:true});
    }
  }

  for (const kind of ["new","edit"]) {
    get("palette-" + kind).onclick = async () => {
      await themes.idle();
      status();
      openEditor(kind === "new" && themes.current().startsWith("custom-") ? "copy" : kind);
    };
  }
  get("pe-save").onclick = () => {
    if (!validate()) return;
    const doc = structuredClone(data);
    doc.name = doc.name.trim();
    perform(async () => {
      await themes.save(editing, doc);
      dialog.close();
      status("saved");
    });
  };
  const confirm = get("palette-confirm");
  get("palette-delete").onclick = async () => {
    await themes.idle();
    const id = themes.current();
    if (!id.startsWith("custom-")) return;
    get("pe-delete-name").textContent = themes.documentFor(id).name;
    confirm.returnValue = "";
    confirm.showModal();
    confirm.addEventListener("close", () => {
      if (confirm.returnValue === "delete") perform(async () => {
        await themes.remove(id);
        status();
      });
    }, {once:true});
  };

  function importText(raw) {
    if (!raw) return;
    let doc;
    try { doc = JSON.parse(raw); } catch { /* invalid file */ }
    if (!valid(doc)) { status("invalid", true); return; }
    doc.name = doc.name.trim();
    openEditor("import", doc);
  }
  const file = get("palette-file");
  get("palette-import").onclick = () => {
    status();
    if (themes.preview) file.click();
    else perform(async () => importText(await api.SettingsImportPalette()));
  };
  file.onchange = () => {
    const selected = file.files[0];
    file.value = "";
    if (selected) perform(async () => {
      if (selected.size > 32768 || !selected.size) throw Error("invalid_palette");
      importText(await selected.text());
    });
  };

  function exportDoc(doc) {
    if (!usable(doc)) throw Error("invalid_palette");
    const raw = JSON.stringify({...doc, name:doc.name.trim()}, null, 2);
    if (!themes.preview) return api.SettingsExportPalette(raw);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([raw], {type:"application/json"}));
    a.download = doc.name.replace(/[^\p{L}\p{N}_-]/gu, "_") + ".opalette.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1500);
    return true;
  }
  get("palette-export").onclick = () => perform(async () => {
    if (await exportDoc(themes.documentFor(themes.current()))) status("exported");
  });
  get("pe-export").onclick = () => {
    if (validate()) perform(async () => { if (await exportDoc(data)) status("exported"); });
  };

  function updateActions() {
    const action = themes.current().startsWith("custom-") ? "copy" : "new";
    const label = get("palette-new").firstElementChild;
    label.dataset.i18n = "settings.studio." + action;
    label.textContent = text(action);
  }
  window.addEventListener("onion:theme", updateActions);
  window.addEventListener("onion:locale", updateActions);
  updateActions();
})();
