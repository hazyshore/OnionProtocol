(() => {
  const {t, text} = window.onionI18n;
  const get = id => document.getElementById("gl-" + id);
  const api = window.onionDesktopApp;
  const page = document.getElementById("launcher-page");
  const game = get("game");
  const finder = window.onionGameSearch(get("search-games"), "launcher", async selected => {
    game.value = selected;
    switchView("home");
    await reload(window.onionI18n.t("launcher.configured", {game:selected.toUpperCase()}, "{game} 游戏目录已设置。"));
  });
  const banner = get("banner");
  const scenery = get("scenery");
  const motion = get("motion");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let bannerRequest = 0;

  // Use negative delays so the lights are already scattered on first paint.
  for (let i = 0; i < 15; i++) {
    const light = document.createElement("i");
    light.style.left = (8 + (i * 37) % 89) + "%";
    light.style.top = (15 + (i * 53) % 80) + "%";
    light.style.animationDelay = -(i * 1.73) + "s";
    light.style.animationDuration = (5 + i % 5) + "s";
    get("lights").append(light);
  }
  function centerBanner() {
    banner.style.removeProperty("--look-x");
    banner.style.removeProperty("--look-y");
  }
  banner.onpointermove = event => {
    if (!banner.dataset.scene || reduced.matches || banner.classList.contains("is-paused") || event.pointerType === "touch") return;
    const rect = banner.getBoundingClientRect();
    banner.style.setProperty("--look-x", (0.5 - (event.clientX - rect.left) / rect.width) * 2 + "%");
    banner.style.setProperty("--look-y", (0.5 - (event.clientY - rect.top) / rect.height) * 4 + "%");
  };
  banner.onpointerleave = centerBanner;
  reduced.addEventListener("change", centerBanner);
  motion.onclick = () => {
    const paused = banner.classList.toggle("is-paused");
    motion.ariaLabel = motion.title = paused ? "播放横幅动效" : "暂停横幅动效";
    centerBanner();
  };

  async function showBanner(url, scene) {
    const request = ++bannerRequest;
    const previous = scenery.lastElementChild;
    if (url && previous?.getAttribute("src") === url) return;
    const photo = new Image();
    photo.alt = "";
    photo.dataset.game = scene;
    if (url) {
      photo.src = url;
      try { await photo.decode(); } catch { url = ""; }
    }
    // The user can change games or directories while the PNG is decoding.
    if (request !== bannerRequest) return;
    if (!url) {
      scenery.replaceChildren();
      delete banner.dataset.scene;
      motion.hidden = true;
      return;
    }
    banner.dataset.scene = scene;
    motion.hidden = false;
    scenery.append(photo);
    if (previous && !reduced.matches && !banner.classList.contains("is-paused") && banner.getClientRects().length) {
      const fade = photo.animate([{opacity:0},{opacity:1}], {duration:460, easing:"ease-in-out"});
      await fade.finished.catch(() => {});
    }
    previous?.remove();
  }
  const presets = ["1280x720","1366x768","1600x900","1920x1080","1920x1200","2560x1440","2560x1600","3440x1440","3840x2160"];
  let menu, loading = false, current = "kk", dirty = false;
  // Only replay a transition on the content that changed. Quick successive
  // selections replace the previous animation instead of queuing effects.
  const reveals = new WeakMap();
  function reveal(element, offset = "0 5px") {
    if (reduced.matches || page.hidden || !element.getClientRects().length) return;
    reveals.get(element)?.cancel();
    reveals.set(element, element.animate([
      {opacity: .55, translate: offset}, {opacity: 1, translate: "0 0"}
    ], {duration: 205, easing: "cubic-bezier(.2,.75,.25,1)"}));
  }
  const shortcuts = window.onionGameShortcuts(get, saveShortcut, reveal);
  const reason = error => String(error?.message || error);
  const message = (value = "", problem = false) => {
    const changed = get("message").textContent !== value;
    get("message").textContent = value;
    get("message").parentElement.hidden = !value;
    get("message").parentElement.classList.toggle("gl-alert", problem);
    get("path").hidden = !!menu;
    if (changed && value) reveal(get("message"), "0 -4px");
  };
  let busyAction;
  function lock(value, action = get("refresh")) {
    loading = value;
    get("content").setAttribute("aria-busy", value);
    busyAction?.removeAttribute("aria-busy");
    busyAction = value ? action : null;
    busyAction?.setAttribute("aria-busy", "true");
    get("content").inert = value;
    game.disabled = get("refresh").disabled = value;
  }
  const tools = window.onionLauncherTools(get, () => ({menu, current, loading, dirty}), {
    lock, message, reload, refreshOptions, readDraft, reveal
  });
  const tabs = get("tabs"), buttons = [...tabs.children];
  function alignTab() {
    const active = tabs.querySelector("[aria-pressed=true]");
    if (reduced.matches || !active?.offsetWidth) {
      tabs.removeAttribute("data-slider");
      return;
    }
    // Layout coordinates remain stable during the press and panel animations.
    const {offsetLeft:x, offsetTop:y, offsetWidth:w, offsetHeight:h} = active;
    tabs.style.setProperty("--gl-tab-position", x + "px " + y + "px");
    tabs.style.setProperty("--gl-tab-width", w + "px");
    tabs.style.setProperty("--gl-tab-height", h + "px");
    tabs.toggleAttribute("data-slider", true);
  }
  const tabSizes = new ResizeObserver(alignTab);
  for (const el of [tabs,...buttons]) tabSizes.observe(el);
  reduced.addEventListener("change", () => {
    alignTab();
    if (reduced.matches) {
      for (const animation of page.getAnimations({subtree:true})) animation.cancel();
    }
  });
  function switchView(view) {
    const from = buttons.findIndex(btn => btn.getAttribute("aria-pressed") === "true");
    const direction = Math.sign(buttons.indexOf(get(view)) - from);
    if (direction) get("content").style.setProperty("--gl-slide", direction * 10 + "px");
    for (const [id, panel] of Object.entries({home:"launch", keys:"shortcuts", presets:"profiles", health:"diagnostics"})) {
      get(id).setAttribute("aria-pressed", id === view);
      get(panel).hidden = id !== view;
    }
    page.scrollTop = 0;
    alignTab();
    if (view === "health") tools.inspect();
    if (view === "presets") tools.profiles();
  }
  for (const btn of buttons) btn.onclick = () => switchView(btn.id.slice(3));
  get("overview").onclick = () => switchView("keys");
  get("summary").onclick = () => switchView("health");
  get("path").onclick = () => document.querySelector('[data-module="settings"]').click();
  get("folder").onclick = () => api.ShareOpenFolder(menu.root).catch(e => message(reason(e), true));
  get("backups").onclick = () => api.ShareOpenFolder(menu.backups).catch(e => message(reason(e), true));

  function populate(d, monitors) {
    get("problem").hidden = !!d;
    const setupError = "无法读取 UserData/setup.xml，请先打开原启动器保存一次设置。";
    const problem = menu.problem || "";
    if (problem.startsWith(setupError)) {
      window.onionI18n.present(get("problem"), () => t("launcher.game_config",
        {reason:text(problem.slice(setupError.length))}, setupError + "{reason}"));
    } else get("problem").textContent = problem;
    get("fields").hidden = !d;
    if (d) {
      get("width").value = d.width;
      get("height").value = d.height;
      const size = d.width + "x" + d.height;
      get("resolution").replaceChildren(...presets.map(v => new Option(v.replace("x", " × "), v)), new Option("自定义", ""));
      get("resolution").value = presets.includes(size) ? size : "";
      get("custom").hidden = !!get("resolution").value;
      get("mode").value = Number(d.fullScreen);
      get("quality").value = d.quality;
      get("monitor").replaceChildren(...Array.from({length: Math.max(1, monitors, d.display + 1)},
        (_, i) => new Option(t("launcher.monitor", {number:i + 1}, "显示器 {number}"), i)));
      get("monitor").value = d.display;
    }
    updateDraft();
  }
  function readDraft() {
    return {width: +get("width").value, height: +get("height").value,
      quality: +get("quality").value, display: +get("monitor").value,
      fullScreen: get("mode").value === "1", revision: menu.settings.revision};
  }
  function updateDraft() {
    const draft = menu.settings && readDraft();
    const changed = key => !!draft && draft[key] !== menu.settings[key];
    dirty = !!draft && Object.keys(draft).some(changed);
    get("resolution").closest("label").classList.toggle("gl-changed", changed("width") || changed("height"));
    get("mode").closest("label").classList.toggle("gl-changed", changed("fullScreen"));
    get("quality").closest("label").classList.toggle("gl-changed", changed("quality"));
    get("monitor").closest("label").classList.toggle("gl-changed", changed("display"));
    get("reset").disabled = get("save").disabled = !dirty;
    for (const btn of get("targets").children) {
      btn.querySelector("b").textContent = dirty && ["main","studio"].includes(btn.dataset.target)
        ? t(btn.dataset.target === "main" ? "launcher.save_main" : "launcher.save_studio", {}, "保存并" + btn.dataset.name) : text(btn.dataset.name);
    }
  }
  get("resolution").onchange = () => {
    const size = get("resolution").value;
    get("custom").hidden = !!size;
    if (size) [get("width").value, get("height").value] = size.split("x");
    updateDraft();
  };
  get("form").oninput = updateDraft;
  get("reset").onclick = () => {
    populate(menu.settings, get("monitor").length);
    reveal(get("fields"));
  };
  get("form").onsubmit = event => {
    event.preventDefault();
    void saveOrLaunch();
  };
  for (const button of get("manuals").children) {
    button.onclick = async () => {
      if (loading) return;
      lock(true, button);
      try {
        await api.OpenGameManual(current, menu.root, button.dataset.manual);
      } catch (e) {
        message(t("launcher.manual_failed", {error:text(reason(e))}), true);
      } finally { lock(false); }
    };
  }
  function renderOptions() {
    const options = menu.options || {};
    get("options").hidden = !menu.canScan && !Object.keys(options).length;
    get("scan").hidden = !menu.canScan;
    for (const button of get("switches").children) {
      const option = options[button.dataset.option];
      button.hidden = !option;
      const protectedOption = option?.enabled && option.locked;
      button.disabled = !!menu.busy || !!protectedOption;
      if (protectedOption) button.title = t("plugins.guard.lockedHint");
      else if (button.hasAttribute("data-protected")) button.removeAttribute("title");
      button.toggleAttribute("data-protected", !!protectedOption);
      button.setAttribute("aria-checked", !!option?.enabled);
    }
  }
  // Options are saved independently. Keep the display draft and its original
  // revision even if the plugin manager refreshes the shortcut inventory.
  async function refreshOptions() {
    const [updated, bindings] = await Promise.all([
      api.GameMenu(current), api.GameShortcuts(current).catch(e => ({rows:[], problem:reason(e)})),
    ]);
    if (updated.root !== menu.root) throw new Error(text("游戏目录已改变，请重新读取"));
    menu.options = updated.options;
    menu.canScan = updated.canScan;
    menu.busy = updated.busy;
    menu.backups = updated.backups;
    get("backups").hidden = !menu.backups;
    renderOptions();
    shortcuts.load(bindings, false);
    tools.refresh();
  }
  async function changeOption(button) {
    if (loading) return;
    const id = button.dataset.option;
    const option = menu.options?.[id];
    if (id === "experimental" && !option.enabled && !window.confirm(t("launcher.experimental_confirm"))) return;
    const confirm = !!(option?.enabled && option.depends);
    if (confirm && !window.confirm(t("launcher.dependency_confirm", {name:button.textContent}))) return;
    lock(true, button);
    let saved = false;
    try {
      if (id) {
        await api.SaveGameOption(current, menu.root, id, option.revision, !option.enabled, confirm);
        saved = true;
      } else await api.PluginScan(current);
      await refreshOptions();
      message(menu.busy ? text(menu.busy) : "", !!menu.busy);
    } catch (e) {
      message(saved ? t("launcher.option_reload_failed", {error:text(reason(e))}) : reason(e), true);
    } finally { lock(false); }
  }
  for (const button of [...get("switches").children, get("scan")]) {
    button.onclick = () => changeOption(button);
  }
  function renderLaunch(monitors) {
    void showBanner(menu.banner, current);
    get("title").textContent = current === "kk" ? "恋活" : "恋活 Sunshine";
    get("folder").textContent = menu.root;
    get("backups").hidden = !menu.backups;
    for (const button of get("manuals").children) button.hidden = !menu.manuals?.[button.dataset.manual];
    get("manuals").hidden = !get("manuals").querySelector("button:not([hidden])");
    renderOptions();
    get("targets").replaceChildren();
    const labels = {main:"启动游戏",studio:"启动工作室",vr:"启动 VR",theater:"VR 剧场",init:"打开原启动器"};
    for (const [id, name] of Object.entries(labels)) {
      const exe = menu.targets[id];
      if (!exe && ["vr","theater"].includes(id)) continue;
      const btn = document.createElement("button");
      btn.dataset.target = id;
      btn.dataset.name = name;
      btn.disabled = !exe;
      btn.classList.toggle("gl-primary", id === "main");
      btn.append(document.createElement("b"), document.createElement("small"));
      btn.lastChild.textContent = exe || "未找到程序";
      btn.onclick = () => saveOrLaunch(id);
      get("targets").append(btn);
    }
    populate(menu.settings, monitors);
  }

  async function reload(notice = "") {
    if (loading) return;
    finder.hide();
    lock(true);
    const changed = game.value !== current;
    current = game.value;
    if (!menu) message("正在读取游戏配置…");
    try {
      if (!api?.GameMenu) throw new Error("请使用洋葱协议桌面端读取游戏配置");
      const [next, screens, bindings] = await Promise.all([
        api.GameMenu(current), window.runtime?.ScreenGetAll?.().catch(() => []),
        api.GameShortcuts(current).catch(e => ({rows:[], problem:reason(e)})),
      ]);
      menu = next;
      renderLaunch(screens?.length || 1);
      shortcuts.load(bindings, changed);
      get("content").hidden = false;
      tools.refresh();
      if (!menu.targets.main) finder.show();
      const busy = menu.busy && t("launcher.before_changes",{error:text(menu.busy)},"修改设置前请先处理以下问题：{error}");
      message([notice, busy].filter(Boolean).join("　"), !!busy);
      if (changed) {
        const offset = current === "kk" ? "-9px 0" : "9px 0";
        const areas = !get("launch").hidden ? ["title","folder","targets","manuals","fields","options","stats"] :
          !get("profiles").hidden ? ["profile-list","profile-detail"] : ["keyboard","rows","duplicates"];
        for (const id of areas) reveal(get(id), offset);
      }
    } catch (error) {
      tools.reset();
      void showBanner("", current);
      menu = null;
      dirty = false;
      get("content").hidden = get("backups").hidden = true;
      message(reason(error), true);
      finder.show();
    } finally { lock(false); }
  }
  async function saveOrLaunch(target) {
    if (loading) return;
    const save = dirty && (!target || target === "main" || target === "studio");
    if (save && !get("form").reportValidity()) return;
    lock(true, target ? get("targets").querySelector(`[data-target="${target}"]`) : get("save"));
    let notice = "";
    try {
      if (save) {
        await api.SaveGameDisplay(current, readDraft());
        notice = "设置已保存，原文件已备份。";
        dirty = false;
      }
      if (target) {
        await api.LaunchGame(current, menu.root, target);
        notice = [text(notice), t("launcher.start", {file:menu.targets[target]}, "已启动 {file}")].filter(Boolean).join(" ");
      }
    } catch (e) {
      if (!notice) return message(reason(e), true);
      notice = text(notice) + " " + t("launcher.launch_failed",{error:text(reason(e))},"启动失败：{error}");
    } finally { lock(false); }
    if (!dirty) await reload(notice);
    else message(notice + " " + text("当前显示设置尚未保存。"));
  }
  async function saveShortcut(row, value) {
    await api.SaveGameShortcut(current, row.file, row.revision, row.line, value);
    // Editing shortcuts must not discard pending display changes.
    if (!dirty) return reload("快捷键已保存，原文件已备份。");
    try {
      await refreshOptions();
      message("快捷键已保存，原文件已备份。");
    } catch (e) {
      message(t("launcher.shortcut_reload_failed",{error:text(reason(e))},"快捷键已保存，重新读取失败：{error}"), true);
    }
  }
  window.addEventListener("onion:locale", () => {
    if (!menu?.settings) return;
    for (const option of get("monitor").options) {
      option.text = t("launcher.monitor", {number:Number(option.value)+1});
    }
    updateDraft();
  });
  function requestReload() {
    if (dirty && !window.confirm(text("放弃尚未保存的显示设置并重新读取？"))) {
      game.value = current;
      return;
    }
    void reload();
  }
  game.onchange = get("refresh").onclick = requestReload;
  window.addEventListener("onion:page", ({detail}) => {
    if (detail !== "launcher") return;
    get("content").style.removeProperty("--gl-slide");
    alignTab();
    if (!dirty) void reload();
  });
  window.runtime?.EventsOn?.("onion:plugin-startup-scan", id => {
    if (page.hidden || id !== current || get("editor").open || loading) return;
    if (!dirty) void reload();
    else {
      lock(true);
      refreshOptions().catch(e => message(reason(e), true)).finally(() => lock(false));
    }
  });
})();
