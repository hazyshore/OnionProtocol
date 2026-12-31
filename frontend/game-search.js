// Settings, the launcher and preview recovery share one validated picker.
window.onionGameSearch = (host, page, onUse) => {
  const api = window.onionDesktopApp;
  const element = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const header = element("div", "", "game-search-header");
  const status = element("p");
  status.setAttribute("role", "status");
  const results = element("div", "", "game-search-results");
  const quick = element("button", "重新搜索", "share-button");
  const deep = element("button", "深度搜索", "share-button");
  const stop = element("button", "停止搜索", "share-button");
  const searchHint = "先检查已保存的路径、注册表和常用安装位置。深度搜索仅在点击后扫描本地固定磁盘。";
  const hint = element("p", searchHint);
  header.append(element("h3", "自动搜索游戏"), quick, deep, stop);
  host.append(header, hint, status, results);
  let request = "", applying = false, count = 0;
  const errorText = error => String(error?.message || error);

  function controls() {
    quick.hidden = deep.hidden = !!request;
    stop.hidden = !request;
    quick.disabled = deep.disabled = applying;
    results.inert = applying;
  }

  function cancel() {
    if (!request) return;
    const id = request;
    request = "";
    void api.CancelGameSearch(id).catch(() => {});
    controls();
  }
  function hide() {
    cancel();
    host.hidden = true;
  }

  async function use(item) {
    if (applying) return;
    cancel();
    host.hidden = false;
    applying = true;
    controls();
    status.textContent = "正在校验并保存游戏目录…";
    try {
      await api.UseGameInstall(item.game, item.path, item.previous);
    } catch (error) {
      status.textContent = errorText(error);
      return;
    } finally {
      applying = false;
      controls();
    }
    hide();
    window.dispatchEvent(new Event("onion:mod-sources-changed"));
    window.dispatchEvent(new Event("onion:upgrade-options-changed"));
    window.dispatchEvent(new CustomEvent("onion:game-installed", {detail:page}));
    void window.onionCompletionNative?.refreshCardSources().catch(() => {});
    if (document.getElementById("app-shell").dataset.activeModule === page) await onUse(item.game);
  }

  function render(data, done) {
    // Append only new matches so a progress update never steals keyboard focus.
    for (const item of data.matches.slice(count)) {
      const row = element("div", "", "game-search-match");
      const description = element("div");
      const name = element("b", item.game.toUpperCase() + " · " + item.exe);
      const path = element("p", item.path);
      path.dataset.onionLiteral = "";
      description.append(name, path);
      row.append(description);
      if (item.problem) {
        description.append(element("p", item.problem, "game-search-problem"));
      } else {
        const choose = element("button", item.previous ? "替换失效路径" : "使用此目录", "share-button share-primary");
        choose.title = item.previous ? window.onionI18n.t("launcher.replace",{path:item.previous},"替换 {path}") : item.path;
        choose.onclick = () => use(item);
        row.append(choose);
      }
      results.append(row);
    }
    count = data.matches.length;
    const summary = count ? window.onionI18n.t("launcher.found", {count}, "找到 {count} 个候选目录") : "未找到游戏";
    if (data.stopped) status.textContent = window.onionI18n.t("launcher.stopped",{summary:window.onionI18n.text(summary)},"搜索已停止 · {summary}");
    else if (done) status.textContent = count ? summary : "未找到游戏，可手动选择包含游戏主程序的文件夹。";
    else if (data.drive) status.textContent = window.onionI18n.t("launcher.searching", {drive:data.drive, count:data.visited.toLocaleString(document.documentElement.lang)}, "正在搜索 {drive} · 已检查 {count} 个目录");
  }

  async function search(full) {
    if (request || applying) return;
    const id = page + "-" + performance.now();
    request = id;
    count = 0;
    hint.textContent = searchHint;
    results.replaceChildren();
    status.textContent = full ? "正在搜索本地磁盘…" : "正在查找 KK 和 KKS…";
    controls();
    try {
      const data = await api.SearchGameInstalls(id, full);
      if (request === id) render(data, true);
    } catch (error) {
      if (request === id) status.textContent = errorText(error);
    } finally {
      if (request === id) { request = ""; controls(); }
    }
  }

  window.runtime?.EventsOn?.("onion:game-search", (id, data) => {
    if (id === request) render(data, false);
  });
  window.addEventListener("onion:page", ({detail}) => {
    if (detail !== page) hide();
  });
  quick.onclick = () => search(false);
  deep.onclick = () => search(true);
  stop.onclick = () => {
    cancel();
    status.textContent = "搜索已停止，已找到的目录仍可选择。";
  };
  return {
    hide, use,
    suggest(matches, message) {
      if (applying || !matches?.length) return;
      cancel();
      count = 0;
      results.replaceChildren();
      host.hidden = false;
      hint.textContent = message;
      controls();
      render({matches}, true);
    },
    show(refresh=false) {
      if (!api?.SearchGameInstalls || (!host.hidden&&!refresh) || document.getElementById("app-shell").dataset.activeModule !== page) return;
      host.hidden = false;
      void search(false);
    },
  };
};
