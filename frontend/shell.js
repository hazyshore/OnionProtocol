(() => {
  const pages = [
    ["cards", "卡片浏览器", "浏览 KK / KKS 的角色卡、服装卡和场景卡"],
    ["launcher", "游戏启动台", "启动 KK / KKS，调整显示设置或检查插件快捷键"],
    ["model", "角色预览", "用游戏模型查看角色，切换镜头和动作"],
    ["editor", "角色卡编辑", "低风险字段安全写回，默认另存为并支持覆盖前自动备份"],
    ["share", "分享整理导入", "生成分享包、整理文件、导入恢复"],
    ["repository", "Mod 仓库", "扫描本地 Mod manifest，生成 GUID、版本和路径索引"],
    ["completion", "Mod 缺失补全", "检查卡片依赖，并从本地仓库或云端补齐缺失 Mod"],
    ["upgrade", "Mod 升级", "读取 KKManager 官方清单，预览并安全更新 Modpack"],
    ["plugins", "插件管理器", "静态扫描 BepInEx 插件，检查依赖并安全安装、启停和归档"],
    ["scenes", "场景卡工具", "分析 KK/KKS Studio 场景卡与 Timeline，提取内嵌角色"],
    ["unpack", "解包 / 打包", "解包、伪装打包与分卷处理"],
    ["logs", "运行日志", "查看环境检测、目录变更、任务进度与输出验证记录"],
    ["settings", "软件设置", "管理游戏路径和应用偏好"],
    ["about", "关于", "洋葱协议版本信息"],
  ];
  const get = (id) => document.getElementById(id);
  const navigation = get("module-navigation");
  const shell = get("app-shell");
  const toggle = get("navigation-toggle");
  const compact = matchMedia("(max-width: 1020px)");
  let collapsed = compact.matches;
  let activePage;
  let navigationRequest = 0;
  let logsFromRepository = false;
  const pageKeys = {launcher:"launcher", unpack:"unpack_pack", cards:"card_browser", model:"model", editor:"koi_editor", share:"koi_share", repository:"koi_zipmod",
    completion:"mod_completion", upgrade:"mod_upgrade", plugins:"plugin_manager", scenes:"koi_scene", logs:"log", settings:"settings", about:"about"};
  const pageText = (id, part, fallback) => window.onionI18n?.lookup(`page.${pageKeys[id]}.${part}`) || fallback;

  document.addEventListener("click", (event) => {
    const target = event.target;
    if (!(target instanceof Element)) return;
    const label = target.closest("label");
    if (!(label?.control instanceof HTMLSelectElement)) return;
    // Keep the accessible label, but suppress forwarding clicks from the surrounding row.
    if (!target.closest("select, input, button, textarea, a[href]")) event.preventDefault();
  }, {capture:true});

  function setCollapsed(next) {
    collapsed = next;
    shell.classList.toggle("navigation-collapsed", collapsed);
    const action = window.onionI18n?.lookup(collapsed ? "nav.expand" : "nav.toggle") || (collapsed ? "展开" : "收起");
    toggle.setAttribute("aria-expanded", String(!collapsed));
    toggle.setAttribute("aria-label", window.onionI18n?.lookup(collapsed ? "nav.expand_label" : "nav.collapse_label") || action + "功能导航");
    toggle.title = toggle.getAttribute("aria-label");
    toggle.querySelector(".module-name").textContent = action;
  }

  function positionModuleMarker() {
    const item = navigation.querySelector('[aria-current="page"]');
    if (item) navigation.style.setProperty("--module-marker-center", `${item.offsetTop + item.offsetHeight / 2}px`);
  }

  async function showPage(id) {
    const request = ++navigationRequest;
    const canLeave = window.onionDesktopApp?.CanLeaveModRepository;
    const fromRepository = activePage === "repository" || activePage === "logs" && logsFromRepository;
    if (fromRepository && id !== "repository" && id !== "logs" && canLeave) {
      if (!(await canLeave()) || request !== navigationRequest) return;
    }
    if (activePage && activePage !== id) shell.classList.add("has-switched-module");
    logsFromRepository = id === "logs" && fromRepository;
    activePage = id;
    shell.dataset.activeModule = id;
    const [, title, subtitle] = pages.find(([key]) => key === id);
    get("page-title").textContent = pageText(id, "title", title);
    get("page-subtitle").textContent = pageText(id, "subtitle", subtitle);
    get("unpack-page").hidden = id !== "unpack";
    get("cards-page").hidden = id !== "cards";
    get("launcher-page").hidden = id !== "launcher";
    get("model-page").hidden = id !== "model";
    get("card-browser-titlebar").hidden = id !== "cards";
    get("page-heading").hidden = id === "cards";
    get("editor-page").hidden = id !== "editor";
    get("share-page").hidden = id !== "share";
    get("repository-page").hidden = id !== "repository";
    get("completion-page").hidden = id !== "completion";
    get("upgrade-page").hidden = id !== "upgrade";
    get("plugins-page").hidden = id !== "plugins";
    get("scenes-page").hidden = id !== "scenes";
    get("logs-page").hidden = id !== "logs";
    get("repository-settings").hidden = id !== "settings";
    get("about-page").hidden = id !== "about";
    get("pending-page").hidden = pages.some(([key]) => key === id);
    get("pending-name").textContent = title;
    for (const item of navigation.children) {
      if (item.dataset.module === id) item.setAttribute("aria-current", "page");
      else item.removeAttribute("aria-current");
    }
    positionModuleMarker();
    window.dispatchEvent(new CustomEvent("onion:page", { detail: id }));
  }

  for (const [id, title] of pages) {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "module-link";
    item.dataset.module = id;
    item.title = title;
    item.setAttribute("aria-label", title);
    const icon = document.createElement("span");
    icon.className = "module-icon";
    icon.setAttribute("aria-hidden", "true");
    const name = document.createElement("span");
    name.className = "module-name";
    name.textContent = title;
    item.append(icon, name);
    item.addEventListener("click", () => showPage(id));
    navigation.append(item);
  }
  new ResizeObserver(positionModuleMarker).observe(navigation);
  document.addEventListener("DOMContentLoaded", () => {
    if (!activePage) void showPage("cards");
  }, {once:true});
  window.addEventListener("onion:locale", () => {
    setCollapsed(collapsed);
    for (const [id, title] of pages) {
      const button = navigation.querySelector(`[data-module="${id}"]`);
      const name = pageText(id, "title", title);
      button.title = name;
      button.setAttribute("aria-label", name);
      button.querySelector(".module-name").textContent = name;
    }
    positionModuleMarker();
    const [id, title, subtitle] = pages.find(([key]) => key === activePage) || pages[0];
    get("page-title").textContent = pageText(id, "title", title);
    get("page-subtitle").textContent = pageText(id, "subtitle", subtitle);
  });
  setCollapsed(collapsed);
  toggle.addEventListener("click", () => setCollapsed(!collapsed));
  compact.addEventListener("change", (event) => setCollapsed(event.matches));

  const desktop = window.runtime;
  const drafts = new Set();
  const closeDialog = get("unsaved-close");
  const host = window.onionCardWindow ? null : window.onionDesktopApp;
  let sync = Promise.resolve();
  function setDraft(key, pending) {
    const wasDirty = drafts.size > 0;
    if (pending) drafts.add(key);
    else drafts.delete(key);
    const dirty = drafts.size > 0;
    if (wasDirty === dirty || !host?.SetPendingEdits) return;
    // Preserve ordering on quick edit / undo / save sequences.
    sync = sync.then(() => host.SetPendingEdits(dirty)).catch(() => {});
  }
  function confirmClose(previewOnly) {
    if (closeDialog.open) return false;
    const labels = [];
    if (drafts.has("model") || drafts.has("materials")) labels.push(pageText("model", "title", "角色预览"));
    if (!previewOnly && drafts.has("editor")) labels.push(pageText("editor", "title", "角色卡编辑"));
    if (!labels.length) return true;
    const pages = new Intl.ListFormat(document.documentElement?.lang || "zh-CN").format(labels);
    const t = window.onionI18n?.t ?? ((_key, _args, fallback) => fallback.replace("{pages}", () => pages));
    get("unsaved-description").textContent = previewOnly
      ? t("shell.unsaved_preview", {pages}, "「{pages}」中有未保存的修改。结束预览后，这些修改会丢失。")
      : t("shell.unsaved", {pages}, "「{pages}」中有未保存的修改。退出后，这些修改会丢失。");
    get("unsaved-discard").textContent = previewOnly
      ? t("shell.discard_preview", {}, "放弃修改并结束预览") : t("shell.discard", {}, "放弃修改并退出");
    closeDialog.returnValue = "cancel";
    closeDialog.showModal();
    return new Promise(resolve => closeDialog.addEventListener("close",
      () => resolve(closeDialog.returnValue === "discard"), {once:true}));
  }
  window.onionDrafts = {set:setDraft, confirmPreview:()=>confirmClose(true), requestExit};
  async function requestExit(beforeQuit) {
    if (!await confirmClose(false)) return;
    if (typeof beforeQuit==="function") await beforeQuit();
    if (host?.QuitAfterEditConfirmation) await host.QuitAfterEditConfirmation();
    else desktop.Quit();
  }
  const maximize = get("window-maximize");
  if (!desktop) {
    document.querySelectorAll(".window-control").forEach((button) => { button.disabled = true; });
    return;
  }

  async function updateMaximizeButton() {
    const maximized = await desktop.WindowIsMaximised();
    const action = maximized ? "还原窗口" : "最大化";
    maximize.setAttribute("aria-label", action);
    maximize.title = action;
    maximize.classList.toggle("is-maximized", maximized);
  }
  function toggleMaximize() { desktop.WindowToggleMaximise(); }
  get("window-minimize").addEventListener("click", () => desktop.WindowMinimise());
  get("window-close").addEventListener("click", requestExit);
  desktop.EventsOn?.("onion:confirm-window-close", requestExit);
  maximize.addEventListener("click", toggleMaximize);
  document.querySelectorAll(".drag-region").forEach((region) => region.addEventListener("dblclick", toggleMaximize));
  let resizeTimer;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(updateMaximizeButton, 80);
  });
  updateMaximizeButton();
})();
