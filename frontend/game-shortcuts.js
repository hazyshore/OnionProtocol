window.onionGameShortcuts = (get, save, reveal) => {
  const {t, text:translate} = window.onionI18n;
  const labels = {
    Escape:"Esc", BackQuote:"`", Minus:"-", Equals:"=", Backspace:"退格", LeftBracket:"[", RightBracket:"]",
    Backslash:"\\", CapsLock:"Caps", Semicolon:";", Quote:"'", Return:"Enter", Comma:",", Period:".", Slash:"/",
    LeftShift:"左 Shift", RightShift:"右 Shift", LeftControl:"左 Ctrl", RightControl:"右 Ctrl",
    LeftAlt:"左 Alt", RightAlt:"右 Alt", LeftWindows:"左 Win", RightWindows:"右 Win", Space:"空格", Menu:"菜单",
    LeftArrow:"←", DownArrow:"↓", RightArrow:"→", UpArrow:"↑", Insert:"Ins", Delete:"Del", PageUp:"PgUp",
    PageDown:"PgDn", Print:"PrtSc", ScrollLock:"ScrLk", Numlock:"Num", KeypadDivide:"/", KeypadMultiply:"*",
    KeypadMinus:"-", KeypadPlus:"+", KeypadEnter:"Enter", KeypadPeriod:".",
  };
  const main = [
    "Escape _:0.9 F1 F2 F3 F4 _:0.55 F5 F6 F7 F8 _:0.55 F9 F10 F11 F12",
    "BackQuote Alpha1 Alpha2 Alpha3 Alpha4 Alpha5 Alpha6 Alpha7 Alpha8 Alpha9 Alpha0 Minus Equals Backspace:2",
    "Tab:1.5 Q W E R T Y U I O P LeftBracket RightBracket Backslash:1.5",
    "CapsLock:1.75 A S D F G H J K L Semicolon Quote Return:2.25",
    "LeftShift:2.25 Z X C V B N M Comma Period Slash RightShift:2.75",
    "LeftControl:1.3 LeftWindows:1.2 LeftAlt:1.3 Space:6.2 RightAlt:1.3 RightWindows:1.2 Menu:1.2 RightControl:1.3",
  ];
  const navigation = ["Print ScrollLock Pause", "Insert Home PageUp", "Delete End PageDown", "_", "_ UpArrow _", "LeftArrow DownArrow RightArrow"];
  const pad = ["Numlock KeypadDivide KeypadMultiply KeypadMinus", "Keypad7 Keypad8 Keypad9 KeypadPlus",
    "Keypad4 Keypad5 Keypad6", "Keypad1 Keypad2 Keypad3 KeypadEnter", "Keypad0 KeypadPeriod"];
  const modifiers = ["LeftControl","RightControl","LeftShift","RightShift","LeftAlt","RightAlt","LeftWindows","RightWindows"];
  const label = key => translate(labels[key]) || key.replace(/^(Alpha|Keypad)(\d)$/, "$2");
  const display = key => key.startsWith("Keypad") ? t("launcher.numpad", {key:label(key)}, "小键盘 {key}") : label(key);
  const parse = value => !value || value === "None" ? [] : value.split(/\s*\+\s*/);
  const signature = keys => [...keys].sort().join("+");
  const pretty = keys => keys.length ? [...keys.slice(1).sort(), keys[0]].map(display).join(" + ") : translate("未绑定");
  const title = row => row.plugin + " · " + row.name;
  const node = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  const buttons = new Map();
  let rows = [], groups = new Map(), selected = "", group = "";
  function buildBoard(lines, cls) {
    const block = node("div", "", cls);
    for (const line of lines) {
      const row = node("div");
      for (const token of line.split(" ")) {
        const [code, size = 1] = token.split(":");
        const element = node(code === "_" ? "span" : "button");
        if (code !== "_") {
          element.append(node("span", label(code)), node("small"));
          buttons.set(code, element);
          element.onclick = () => selectKey(code);
        }
        element.style.flexGrow = size;
        row.append(element);
      }
      block.append(row);
    }
    get("keyboard").append(block);
  }
  buildBoard(main, "gl-main");
  buildBoard(navigation, "gl-nav");
  buildBoard(pad, "gl-pad");

  // Follow the physical layout, including gaps and double-height keypad keys.
  get("keyboard").onkeydown = event => {
    if (!event.key.startsWith("Arrow")) return;
    event.preventDefault();
    const vertical = ["ArrowUp","ArrowDown"].includes(event.key);
    const direction = ["ArrowUp","ArrowLeft"].includes(event.key) ? -1 : 1;
    const center = button => {
      const rect = button.getBoundingClientRect();
      return [rect.x + rect.width / 2, rect.y + rect.height / 2];
    };
    const [x,y] = center(event.target);
    let best, distance = Infinity;
    for (const button of buttons.values()) {
      const [bx,by] = center(button);
      const along = (vertical ? by - y : bx - x) * direction;
      const across = Math.abs(vertical ? bx - x : by - y);
      const score = along + across * 2;
      if (along > 12 && score < distance) { best = button; distance = score; }
    }
    best?.focus();
  };

  function selectKey(code) {
    selected = selected === code ? "" : code;
    group = "";
    render(true);
  }
  function showMap(next) {
    if (get("board").inert === !next) return;
    get("map").setAttribute("aria-pressed", next);
    get("list").setAttribute("aria-pressed", !next);
    get("board").inert = !next;
    get("shortcuts").classList.toggle("gl-list", !next);
    if (!next && selected) {
      selected = "";
      render(true);
    }
  }
  function clear() {
    selected = group = get("search").value = get("plugin").value = "";
    get("conflict").checked = false;
  }
  get("clear").onclick = () => { clear(); render(true); };
  get("map").onclick = () => showMap(true);
  get("list").onclick = () => showMap(false);
  get("extra").onchange = e => selectKey(e.target.value);
  for (const id of ["plugin","search","conflict","disabled"]) {
    get(id).oninput = () => { group = ""; render(id !== "search"); };
  }

  let lastData;
  window.addEventListener("onion:locale", () => {
    for (const [code, button] of buttons) button.firstChild.textContent = label(code);
    if (lastData) load(lastData, false);
    if (dialog.open && !recording) setDraft(draft);
  });
  function load(data, reset) {
    lastData = data;
    if (reset) { clear(); get("disabled").checked = false; }
    rows = data.rows.map(row => {
      const keys = parse(row.value);
      return {...row, keys, combo:signature(keys), search:[title(row), row.section, row.file, row.value, pretty(keys)]
        .join(" ").toLowerCase().replace(/\s/g, "")};
    });
    const all = new Map();
    for (const row of rows) {
      if (row.disabled || !row.combo) continue;
      if (!all.has(row.combo)) all.set(row.combo, []);
      all.get(row.combo).push(row);
    }
    groups = new Map([...all].filter(([,items]) => items.length > 1).sort((a,b) =>
      b[1].length - a[1].length || pretty(a[1][0].keys).localeCompare(pretty(b[1][0].keys),"zh-CN",{numeric:true})));
    if (!groups.has(group)) group = "";
    const plugins = [...new Set(rows.map(row => row.plugin))].sort((a,b) => a.localeCompare(b));
    const filter = get("plugin");
    const last = filter.value;
    filter.replaceChildren(new Option(t("launcher.all_plugins", {}, "全部插件"),""), ...plugins.map(p => new Option(p,p)));
    filter.value = plugins.includes(last) ? last : "";
    get("disabled").disabled = !rows.some(row => row.disabled);
    if (get("disabled").disabled) get("disabled").checked = false;
    get("note").textContent = [translate(data.problem), translate(data.inventory ? "已停用插件不参与冲突比对。" : "插件启停状态未核实，按配置文件比对。"),
      data.skipped?.length ? t("launcher.skipped",{files:data.skipped.join(", ")},"无法读取：{files}") : ""].filter(Boolean).join(" ");
    const count = rows.filter(r => !r.disabled && r.combo).length;
    get("stats").textContent = data.problem || t("launcher.bindings", {count,groups:groups.size}, "{count} 条已绑定 · {groups} 组可能冲突");
    renderGroups();
    render();
  }

  function render(animate = false) {
    const plugin = get("plugin").value;
    const search = get("search").value.toLowerCase().replace(/\s/g,"");
    const conflict = row => !row.disabled && groups.has(row.combo);
    const filtered = rows.filter(row => (!row.disabled || get("disabled").checked)
      && (!plugin || row.plugin === plugin) && row.search.includes(search)
      && (!get("conflict").checked || conflict(row)));
    const counts = new Map();
    const warnings = new Set();
    for (const row of filtered) {
      for (const key of row.keys) counts.set(key,(counts.get(key) || 0) + 1);
      if (conflict(row)) warnings.add(row.keys[0]);
    }
    const chord = group ? groups.get(group)[0].keys : [];
    for (const [code,btn] of buttons) {
      const count = counts.get(code) || 0;
      const warning = warnings.has(code);
      btn.classList.toggle("bound", count > 0);
      btn.classList.toggle("collision", warning);
      btn.classList.toggle("gl-chord", chord.includes(code));
      btn.setAttribute("aria-pressed", code === selected);
      btn.lastChild.textContent = count ? count + (warning ? " !" : "") : "";
      btn.title = t("launcher.key_title",{key:display(code),count},"{key} · {count} 条绑定") + (warning ? " · " + t("launcher.conflict",{},"可能冲突") : "");
      btn.setAttribute("aria-label", btn.title);
    }
    const extra = [...counts.keys()].filter(key => !buttons.has(key));
    get("extra").replaceChildren(new Option(t("launcher.extra",{count:extra.length},"其他按键 ({count})"), ""),
      ...extra.map(key => new Option(display(key) + " · " + counts.get(key), key)));
    get("extra").value = extra.includes(selected) ? selected : "";
    get("extra").disabled = !extra.length;

    const visible = group ? groups.get(group) : filtered.filter(row => !selected || row.keys.includes(selected));
    const heading = group ? t("launcher.conflicts_for",{keys:pretty(visible[0].keys)},"{keys} · 全部冲突项") : selected ? display(selected) : t("launcher.shortcut",{},"快捷键");
    get("count").textContent = t("launcher.count",{heading,count:visible.length},"{heading} · {count} 条");
    const items = document.createDocumentFragment();
    for (const row of visible) {
      const item = node("div","","gl-row");
      const text = node("div");
      const action = node("b", title(row));
      action.dataset.onionLiteral = "";
      const info = node("small", (row.disabled ? translate("已停用 · ") : "") + "[" + row.section + "]  " + row.file + ":" + row.line);
      info.dataset.onionLiteral = "";
      text.append(action,info);
      const key = node("kbd", pretty(row.keys) + (conflict(row) ? "  !" : ""), conflict(row) ? "collision" : "");
      const edit = node("button", "编辑");
      edit.setAttribute("aria-label",t("launcher.edit",{action:title(row)},"编辑 {action}"));
      edit.onclick = () => openEditor(row);
      item.append(text, key, edit);
      items.append(item);
    }
    if (!visible.length) items.append(node("p",rows.length ? "没有匹配的绑定，试试清除筛选。" : "未读取到 BepInEx 快捷键。"));
    get("rows").replaceChildren(items);
    get("rows").scrollTop = 0;
    for (const button of get("duplicates").querySelectorAll("button")) {
      button.setAttribute("aria-pressed", button.dataset.combo === group);
    }
    if (animate) reveal(get("rows"), "0 4px");
  }

  function renderGroups() {
    get("groups").textContent = t("launcher.groups",{count:groups.size},"可能冲突 · {count} 组");
    const duplicates = get("duplicates");
    duplicates.replaceChildren();
    for (const [key, same] of groups) {
      const btn = node("button");
      btn.append(node("b",pretty(same[0].keys)),node("span",t("launcher.binding_count",{count:same.length},"绑定数：{count}")));
      btn.dataset.combo = key;
      btn.onclick = () => {
        const next = group === key ? "" : key;
        clear();
        group = next;
        render(true);
        get("count").scrollIntoView({block:"nearest"});
      };
      duplicates.append(btn);
    }
    if (!groups.size) duplicates.append(node("p","没有相同组合"));
  }

  const dialog = get("editor");
  const primary = get("primary");
  const record = get("record");
  let editing, draft, recording, saving;
  const toggles = new Map();
  for (const code of modifiers) {
    const button = node("button",display(code));
    button.onclick = () => {
      setDraft(draft.includes(code) ? draft.filter(k => k !== code) : [...draft,code]);
    };
    toggles.set(code,button);
    get("modifiers").append(button);
  }
  function openEditor(row) {
    editing = row;
    get("action").textContent = title(row);
    get("file").textContent = "[" + row.section + "]  " + row.file + ":" + row.line +
      (row.kind === "KeyCode" ? " · " + translate("仅支持单键") : "");
    const choices = new Set([...buttons.keys(), ...Array.from({length:7},(_,i) => "Mouse"+i),
      "F13","F14","F15", ...rows.flatMap(r => r.keys), ...parse(row.default)]);
    primary.replaceChildren(new Option("未绑定",""),...[...choices].map(key => new Option(display(key),key)));
    get("default").disabled = row.default == null;
    get("default").title = row.default == null ? "配置中未提供默认值" : pretty(parse(row.default));
    get("modifiers").hidden = row.kind === "KeyCode";
    setDraft(row.keys);
    dialog.showModal();
  }
  function setDraft(keys) {
    const captured = recording && keys !== draft;
    recording = false;
    draft = keys;
    primary.value = keys[0] || "";
    record.textContent = t("launcher.record",{keys:pretty(keys)},"{keys} · 点击录制");
    record.setAttribute("aria-pressed",false);
    for (const [key,btn] of toggles) {
      btn.disabled = !keys.length || keys[0] === key;
      btn.setAttribute("aria-pressed",keys.slice(1).includes(key));
    }
    const candidate = signature(keys);
    const matches = rows.filter(r => r !== editing && !r.disabled && r.combo && r.combo === candidate);
    const warning = get("warning");
    warning.replaceChildren();
    warning.hidden = !matches.length;
    if (matches.length) {
      warning.append(node("b",t("launcher.conflicting",{count:matches.length},"可能与以下 {count} 项冲突")));
      for (const match of matches) {
        const action = node("div",title(match));
        action.dataset.onionLiteral = "";
        warning.append(action);
      }
      if (dialog.open) reveal(warning, "0 -4px");
    }
    if (captured) reveal(record, "0 3px");
    get("error").textContent = "";
    get("commit").disabled = keys.join("+") === editing.keys.join("+");
    get("commit").textContent = matches.length ? "仍然保存" : "保存快捷键";
  }
  primary.onchange = () => setDraft(primary.value ? [primary.value,...draft.slice(1).filter(k => k !== primary.value)] : []);
  get("unbind").onclick = () => setDraft([]);
  get("default").onclick = () => setDraft(parse(editing.default));
  get("cancel").onclick = () => dialog.close();
  dialog.oncancel = event => { if (saving) event.preventDefault(); };
  dialog.onclose = () => { recording = false; };
  get("commit").onclick = async () => {
    saving = dialog.inert = true;
    dialog.setAttribute("aria-busy", true);
    try {
      await save(editing, draft.join(" + "));
      dialog.close();
    } catch(e) {
      get("error").textContent = String(e?.message || e);
    } finally {
      saving = dialog.inert = false;
      dialog.removeAttribute("aria-busy");
    }
  };
  const browserKeys = {ControlLeft:"LeftControl", ControlRight:"RightControl", ShiftLeft:"LeftShift", ShiftRight:"RightShift",
    AltLeft:"LeftAlt", AltRight:"RightAlt", MetaLeft:"LeftWindows", MetaRight:"RightWindows",
    Enter:"Return", Backquote:"BackQuote", Equal:"Equals", BracketLeft:"LeftBracket", BracketRight:"RightBracket",
    ArrowLeft:"LeftArrow", ArrowRight:"RightArrow", ArrowUp:"UpArrow", ArrowDown:"DownArrow", ContextMenu:"Menu",
    NumLock:"Numlock", NumpadAdd:"KeypadPlus", NumpadSubtract:"KeypadMinus", NumpadDecimal:"KeypadPeriod", PrintScreen:"Print"};
  const held = new Set();
  record.onclick = () => {
    if (recording) return setDraft(draft);
    held.clear();
    recording = true;
    record.textContent = "按下快捷键 · Esc 取消录制";
    record.setAttribute("aria-pressed",true);
  };
  record.onblur = () => { if (recording) setDraft(draft); };
  record.onkeydown = event => {
    if (!recording) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.repeat) return;
    const key = browserKeys[event.code] || event.code.replace(/^Key([A-Z])$/, "$1").replace(/^Digit/,"Alpha").replace(/^Numpad/,"Keypad");
    if (key === "Escape") return setDraft(draft);
    if (modifiers.includes(key)) {
      held.add(key);
      record.textContent = [...held].map(display).join(" + ") + " + …";
      for (const [code, button] of toggles) button.setAttribute("aria-pressed", held.has(code));
      return;
    }
    if (![...primary.options].some(o => o.value === key)) {
      record.textContent = "无法识别，请用下方列表选择";
      return;
    }
    if (editing.kind === "KeyCode" && held.size) {
      setDraft(draft);
      get("error").textContent = "该项只接受单键";
      return;
    }
    setDraft([key,...held]);
  };
  record.onkeyup = event => {
    const code = browserKeys[event.code];
    if (recording && held.has(code)) setDraft(editing.kind === "KeyCode" ? [code] : [code,...[...held].filter(k => k !== code)]);
  };
  return {load};
};
