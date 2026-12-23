(() => {
  const page = document.getElementById("about-page");
  const get = id => document.getElementById(id);
  const api = window.onionDesktopApp;
  const native = Boolean(api?.AboutInformation && api?.AboutUpdateStatus);
  const check = get("about-update-check");
  const download = get("about-update-download");
  const skip = get("about-update-skip");
  const versionLabel = get("product-version");
  const dialog = get("about-update-dialog");
  const release = get("about-update-release");
  let information;
  let library;
  let libraryRevision = 0;
  let scanTimer;
  let update;
  let updateRevision = 0;
  let informationRevision = 0;
  let actionBusy = false;

  function message(key, fallback, values = {}) {
    return (window.onionSettingText?.(key) || fallback).replace(/\{(\w+)\}/g, (match, id) => values[id] ?? match);
  }

  function channelName(channel) {
    if (channel === "dev") return message("about.app.dev_channel", "开发预览");
    return channel ? message(`release.channel.${channel}`, channel) : message("release.channel.unknown", "未知通道");
  }

  function refresh() {
    const locale = document.documentElement.lang;
    const channel = locale === "zh-CN" || locale === "zh-TW" ? "afdian" : "kofi";
    for (const item of page.querySelectorAll("[data-about-channel]")) {
      item.hidden = item.dataset.aboutChannel !== channel;
    }
  }

  function localize() {
    for (const node of page.querySelectorAll("[data-about-text]")) {
      const text = window.onionSettingText?.(node.dataset.aboutText);
      if (text) node.textContent = text;
    }
    const name = message("app.display_name", "洋葱协议（OnionProtocol）").replace(/\s*[（(]OnionProtocol[）)]$/i, "");
    get("about-app-title").textContent = name;
    get("about-app-wordmark").hidden = name.toLowerCase() === "onionprotocol";
    for (const control of page.querySelectorAll(".about-copy")) {
      const toolName = control.closest("[data-about-tool]").querySelector("h3").textContent;
      control.setAttribute("aria-label", `${control.textContent} (${toolName})`);
    }
    refresh();
    if (information) paintInformation(information);
    if (library) paintLibrary(library);
    if (update) paintUpdate(update);
  }

  function paintInformation(value) {
    information = value;
    get("about-build-version").textContent = `V${value.version.replace(/^v/i, "")}`;
    get("about-build-channel").textContent = channelName(value.channel);
    get("about-date").hidden = !value.releaseDate;
    get("about-release-date").textContent = value.releaseDate || "";
    get("about-environment").textContent = [value.environment || "—", value.distributionId].filter(Boolean).join(" · ");
    for (const row of page.querySelectorAll("[data-about-tool]")) {
      const tool = value.tools[row.dataset.aboutTool];
      if (!tool) continue;
      const status = row.querySelector(".about-status");
      const version = row.querySelector("[data-version]");
      const detail = row.querySelector(".about-tool-warning");
      const path = row.querySelector(".about-tool-path");
      status.dataset.tone = tool.status === "ok" ? "ok" : tool.status === "missing" ? "bad" : "warn";
      version.textContent = tool.version;
      version.hidden = !tool.version || tool.status === "missing";
      path.querySelector("code").textContent = tool.path;
      path.hidden = !tool.path || tool.status === "missing";
      let label;
      let warning = "";
      if (tool.status === "missing") {
        label = message("common.not_detected", "未检测到");
        warning = message("about.tools.restricted", "功能受限，请安装后重启软件。");
      } else if (tool.status === "unknown") {
        label = message("about.tools.version_unknown", "无法读取");
        warning = message("report.detect_tool_version.text_1c87b75114", "无法读取 {value1} 版本", {value1:tool.name});
      } else if (tool.status === "old") {
        label = message("about.tools.recommended", "建议更新");
        warning = message("report.detect_tool_version.text_3f26602c0a", "{value1} 版本偏旧：{value2}，建议至少更新到 {value3} 或更新版本", {
          value1:tool.name, value2:tool.version, value3:tool.minimum
        });
      } else {
        label = message("about.tools.ready", "正常");
      }
      status.lastElementChild.textContent = label;
      detail.textContent = warning;
      detail.hidden = !warning;
    }
  }

  function paintLibrary(value) {
    library = value;
    const locale = document.documentElement.lang;
    const number = new Intl.NumberFormat(locale);
    const date = new Intl.DateTimeFormat(locale, {dateStyle:"medium", timeStyle:"medium", hour12:false});
    const roots = value.roots || [];
    const scan = value.scan;
    const units = ["B", "KiB", "MiB", "GiB", "TiB"];
    let size = value.bytes;
    let unit = 0;
    while (size >= 1024 && unit < units.length - 1) {
      size /= 1024;
      unit++;
    }
    get("about-scanning").hidden = !value.scanning;
    get("about-cards").textContent = number.format(value.cards);
    get("about-size").textContent = size.toLocaleString(locale, {maximumFractionDigits:2}) + " " + units[unit];
    const scanRoot = roots.length > 1 && value.scanRoot ? " · " + value.scanRoot : "";
    get("about-scanned").textContent = scan ? date.format(scan.completed) + scanRoot : "—";
    get("about-duration").textContent = scan ? (scan.elapsedMs / 1000).toLocaleString(locale, {
      style:"unit", unit:"second", maximumFractionDigits:3
    }) : "—";
    get("about-added").textContent = scan ? number.format(scan.added) : "—";
    get("about-mods").textContent = value.modCount == null ? "—" : number.format(value.modCount);
    get("about-mod-updated").textContent = value.modUpdated ? date.format(value.modUpdated * 1000) : "—";
    get("about-roots").textContent = roots.join("\n") || "—";
    get("about-index-dir").textContent = value.modIndexDir || "—";
    get("about-data-dir").textContent = value.dataDir || "—";
  }

  async function loadLibrary() {
    const revision = ++libraryRevision;
    try {
      const value = await api.AboutLibraryStatus();
      if (revision !== libraryRevision) return;
      get("about-library-error").textContent = "";
      paintLibrary(value);
      if (value.scanning) scanTimer = setTimeout(loadLibrary, 1500);
    } catch (error) {
      if (revision === libraryRevision) get("about-library-error").textContent = error?.message || String(error);
    }
  }

  function paintUpdate(state) {
    if (state.version !== update?.version) release.open = false;
    update = state;
    const version = state.displayVersion || state.version;
    let text = message("about.update.current", "当前版本");
    let detail = "";
    let tone = "info";
    const releaseLines = [];
    switch (state.status) {
      case "checking":
        text = message("about.update.checking", "正在检查");
        detail = message("about.update.connecting", "正在连接更新清单…");
        break;
      case "disabled":
        text = message("about.update.disabled", "已关闭");
        detail = message("about.update.disabled_detail", "配置中已关闭更新检查。");
        tone = "warn";
        break;
      case "unconfigured":
        text = message("about.update.unconfigured", "未配置更新源");
        detail = message("about.update.unconfigured_detail", "在 V3 的 update-check.json 中填写 manifest_url 后可检查更新。");
        tone = "warn";
        break;
      case "error":
        text = message("about.update.failed", "检查失败");
        detail = state.error || message("about.update.failed_detail", "暂时无法检查更新。");
        tone = "bad";
        break;
      case "up_to_date":
        text = message("about.update.latest", "已是最新");
        tone = "ok";
        break;
      case "available":
      case "ignored": {
        const ignored = state.status === "ignored";
        text = message(ignored ? "about.update.ignored" : "about.update.available", ignored ? "已忽略 {version}" : "发现新版 {version}", {version});
        tone = ignored ? "ok" : state.mandatory ? "warn" : "info";
        const notes = state.notes || [];
        const lines = [state.title];
        if (state.mandatory) lines.push(message("about.update.mandatory", "这是必要更新。"));
        if (ignored) lines.push(message("about.update.ignore_note", "已设置为不再提醒这个版本，手动检查仍会显示。"));
        detail = lines.filter(Boolean).join("\n") || message("about.update.version_pair", "当前 {current}，最新 {latest}。", {current:state.current, latest:version});
        if (state.releaseDate) releaseLines.push(message("about.update.release_date", "发布日期：{date}", {date:state.releaseDate}));
        releaseLines.push(...notes.map(note => `- ${note}`));
        if (state.sha256) releaseLines.push("SHA256 · " + state.sha256);
        break;
      }
    }
    const status = get("about-update-status");
    status.hidden = !state.status || state.status === "current";
    status.lastElementChild.textContent = text;
    status.dataset.tone = tone;
    get("about-update-detail").textContent = detail;
    get("about-update-release-detail").textContent = releaseLines.join("\n");
    release.hidden = !releaseLines.length;
    if (release.hidden) release.open = false;
    const checking = state.status === "checking";
    check.setAttribute("aria-disabled", String(checking || actionBusy));
    check.setAttribute("aria-busy", String(checking));
    check.lastElementChild.textContent = checking ? message("about.update.checking_button", "检查中…") : message("about.update.check", "检查更新");
    download.hidden = !state.canDownload;
    download.disabled = actionBusy;
    skip.hidden = !state.canSkip;
    skip.disabled = actionBusy;
    if (state.status !== "checking") {
      const alert = state.status === "available";
      versionLabel.toggleAttribute("data-update-alert", alert);
      versionLabel.title = alert ? message("update.alert.tooltip", "发现新版 {version}，请到关于页查看软件更新。", {version}) : "";
    }
  }

  function showUpdateDialog(title, text, question = false) {
    get("about-dialog-title").textContent = title;
    get("about-dialog-message").textContent = text;
    get("about-dialog-no").textContent = message("dialog.button.no", "否");
    get("about-dialog-no").hidden = !question;
    const confirm = get("about-dialog-yes");
    confirm.textContent = question ? message("dialog.button.yes", "是") : message("dialog.button.ok", "确定");
    dialog.returnValue = "";
    dialog.showModal();
    confirm.focus();
    return new Promise(resolve => dialog.addEventListener("close", () => resolve(dialog.returnValue === "yes"), {once:true}));
  }

  async function showManualResult(state) {
    if (state.status === "available" || state.status === "ignored") {
      const version = state.displayVersion || state.version;
      const lines = [message("update.message.latest", "发现新版本：{version}", {version}),
        message("update.message.current", "当前版本：{version}", {version:state.current})];
      if (state.releaseDate) lines.push(message("update.message.release_date", "发布日期：{date}", {date:state.releaseDate}));
      if (state.mandatory) lines.push(message("update.message.mandatory", "这是必要更新，建议尽快安装。"));
      const notes = state.notes || [];
      if (notes.length) lines.push("", ...notes.slice(0, 6).map(note => `- ${note}`));
      if (notes.length > 6) lines.push("…");
      lines.push("", state.canDownload
        ? message("update.message.open_download", "是否打开下载页面？")
        : message("update.message.no_download", "此版本清单没有提供下载地址。"));
      const confirmed = await showUpdateDialog(message("update.title.available", "发现新版本"), lines.join("\n"), state.canDownload);
      if (confirmed && state.canDownload) await api.AboutOpenUpdate(state.version);
      return;
    }

    const title = message("update.title.check", "检查更新");
    if (state.status === "up_to_date") {
      const channel = channelName(state.channel);
      await showUpdateDialog(title, message("update.message.up_to_date", "当前已是最新版本。\n当前版本：{version}\n通道：{channel}", {version:state.current, channel}));
    } else if (state.status === "disabled") {
      await showUpdateDialog(title, message("update.message.disabled", "配置中已关闭更新检查。"));
    } else if (state.status === "unconfigured") {
      const text = message("update.message.unconfigured", "还没有配置更新清单地址。\n\n请在 OnionProtocol_config.json 中设置 update_check.manifest_url。");
      await showUpdateDialog(title, text.replace("OnionProtocol_config.json", "V3/update-check.json").replace("update_check.manifest_url", "manifest_url"));
    } else if (state.status === "error") {
      await showUpdateDialog(message("update.title.failed", "检查更新失败"), state.error || message("update.message.failed", "暂时无法检查更新。"));
    }
  }

  function feedback(control, text) {
    control.closest(".about-feedback-group").querySelector(".about-feedback").textContent = text;
  }

  for (const control of page.querySelectorAll(".about-copy")) {
    control.addEventListener("click", async () => {
      const path = control.closest(".about-tool-path").querySelector("code");
      feedback(control, "");
      try {
        if (window.runtime?.ClipboardSetText) {
          if ((await window.runtime.ClipboardSetText(path.textContent)) === false) throw new Error("Clipboard write failed");
        } else {
          await navigator.clipboard.writeText(path.textContent);
        }
        feedback(control, message("about.tools.path_copied", "已复制路径。"));
      } catch {
        const range = document.createRange();
        range.selectNodeContents(path);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        feedback(control, message("about.tools.copy_fallback", "已选中路径，按 Ctrl+C 复制。"));
      }
    });
  }

  function publishUpdate(state) {
    updateRevision++;
    paintUpdate(state);
  }

  async function loadUpdate() {
    const revision = updateRevision;
    try {
      const state = await api.AboutUpdateStatus();
      if (revision === updateRevision) paintUpdate(state);
    } catch (error) { feedback(check, error?.message || String(error)); }
  }

  async function loadInformation() {
    const revision = ++informationRevision;
    try {
      const value = await api.AboutInformation();
      if (informationRevision === revision) paintInformation(value);
    } catch (error) { feedback(get("about-tools-title"), error?.message || String(error)); }
  }

  if (native) {
    for (const control of page.querySelectorAll("[data-about-link]")) {
      control.onclick = async () => {
        feedback(control, "");
        try { await api.AboutOpenLink(control.dataset.aboutLink); }
        catch (error) { feedback(control, error?.message || String(error)); }
      };
    }
    const runUpdate = async (control, action) => {
      if (actionBusy) return;
      actionBusy = true;
      feedback(control, "");
      try { await action(); }
      catch (error) { feedback(control, error?.message || String(error)); }
      finally {
        actionBusy = false;
        if (update) paintUpdate(update);
      }
    };
    check.onclick = () => {
      if (check.getAttribute("aria-disabled") === "true") return;
      return runUpdate(check, async () => {
        const current = update?.current || information?.version || "V3";
        const channel = update?.channel || information?.channel || "dev";
        publishUpdate({status:"checking", current, channel});
        const revision = updateRevision;
        let state;
        try {
          state = await api.AboutCheckUpdate();
        } catch (error) {
          state = {status:"error", current, channel, error:error?.message || String(error)};
        }
        if (state.status !== "checking" || revision === updateRevision || update?.status === "checking") publishUpdate(state);
        if (state.status !== "checking") await showManualResult(state);
      });
    };
    skip.onclick = () => runUpdate(skip, async () => {
      if (update) paintUpdate(update);
      publishUpdate(await api.AboutSkipUpdate(update.version));
      check.focus();
    });
    download.onclick = () => runUpdate(download, async () => {
      if (update) paintUpdate(update);
      await api.AboutOpenUpdate(update.version);
    });
    window.runtime?.EventsOn?.("about:update", publishUpdate);
    void loadUpdate();
  } else {
    for (const control of page.querySelectorAll("[data-about-preview]")) {
      control.addEventListener("click", () => feedback(control, message("about.preview.unavailable", "请在桌面应用中使用此功能。")));
    }
  }
  window.addEventListener("onion:locale", localize);
  window.addEventListener("onion:page", ({detail}) => {
    clearTimeout(scanTimer);
    libraryRevision++;
    if (detail === "about") {
      refresh();
      if (api?.AboutLibraryStatus) void loadLibrary();
      if (native) {
        void loadUpdate();
        void loadInformation();
      }
    }
  });
  void Promise.resolve(window.onionSettingsLocaleReady).then(localize);
})();
