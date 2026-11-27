(() => {
  const get = id => document.getElementById(id);
  const page = get("upgrade-page");
  const game = get("upgrade-game");
  const status = get("upgrade-status");
  const ready = status.textContent;
  const api = window.onionDesktopApp;
  const native = Boolean(api?.UpgradeCheck);

  if (!native) {
    game.addEventListener("change", () => { status.textContent = ready; });
    for (const [id, label] of [["upgrade-check", "检查更新"], ["upgrade-refresh", "重新获取清单"]]) {
      get(id).addEventListener("click", () => {
        const target = game.selectedOptions[0].textContent;
        status.textContent = target + " 的" + label + "将在后端接入后可用。";
      });
    }
    get("upgrade-history-open").addEventListener("click", () => get("upgrade-history").showModal());
  }
  for (const id of ["upgrade-p2p", "upgrade-only-changed", "upgrade-backup-extra"]) {
    if (native && id === "upgrade-p2p") continue;
    const button = get(id);
    button.addEventListener("click", () => {
      button.setAttribute("aria-pressed", String(button.getAttribute("aria-pressed") !== "true"));
    });
  }
  get("upgrade-help-open").addEventListener("click", () => get("upgrade-tutorial").showModal());

  const sources = get("upgrade-sources");
  const sourceList = get("upgrade-source-list");
  const sourceURL = get("upgrade-source-url");
  const removeSource = get("upgrade-source-remove");
  const sourceNote = get("upgrade-source-note");
  const sourceProtocols = new Set(["http:", "https:", "ftp:", "csb:", "mega:", "file:"]);
  const sourceMessage = native ? "清单来源保存在 V3 设置中。" : sourceNote.textContent;
  let savedSources = [];

  function setSourceNote(message, error = false) {
    sourceNote.textContent = message;
    sourceNote.classList.toggle("is-error", error);
  }

  function addSource() {
    const value = sourceURL.value.trim();
    if (!value) {
      sourceURL.focus();
      return;
    }
    let url;
    try { url = new URL(value); } catch { /* Show the same message for an incomplete address. */ }
    if (!url || !sourceProtocols.has(url.protocol) || (url.protocol !== "file:" && !url.hostname)) {
      setSourceNote("请输入有效的更新来源地址。", true);
      sourceURL.focus();
      return;
    }
    if (url.password || url.username && url.protocol !== "mega:") {
      setSourceNote("请从来源地址中移除用户名和密码。", true);
      sourceURL.focus();
      return;
    }
    const duplicate = Array.from(sourceList.options).find(option => option.value === value);
    if (duplicate) {
      sourceList.value = value;
      removeSource.disabled = false;
      setSourceNote("此来源已在列表中。", true);
      return;
    }
    sourceList.add(new Option(value, value, false, true));
    removeSource.disabled = false;
    sourceURL.value = "";
    setSourceNote(sourceMessage);
  }

  get("upgrade-sources-open").addEventListener("click", async () => {
    if (native) {
      try { savedSources = (await api.UpgradeSettings()).sources || []; }
      catch (error) { status.textContent = String(error?.message || error); return; }
    }
    sourceList.replaceChildren(...savedSources.map(value => new Option(value, value)));
    sourceList.selectedIndex = -1;
    removeSource.disabled = true;
    sourceURL.value = "";
    setSourceNote(sourceMessage);
    get("upgrade-mega-password").value = "";
    sources.returnValue = "cancel";
    sources.showModal();
    sourceURL.focus();
  });
  sources.addEventListener("cancel", () => { sources.returnValue = "cancel"; });
  sources.addEventListener("close", async () => {
    get("upgrade-mega-password").value = "";
    if (sources.returnValue !== "apply") return;
    const next = Array.from(sourceList.options, option => option.value);
    if (native) {
      try {
        await api.UpgradeSaveOptions(get("upgrade-node").value, next);
        status.textContent = "更新来源已保存。";
        window.dispatchEvent(new Event("onion:upgrade-options-changed"));
      } catch (error) { status.textContent = String(error?.message || error); return; }
    }
    savedSources = next;
  });
  if (native && api.UpgradeSaveMegaCredential) {
    const account = get("upgrade-mega-account");
    const password = get("upgrade-mega-password");
    const save = get("upgrade-mega-save");
    account.disabled = password.disabled = save.disabled = false;
    save.onclick = async () => {
      save.disabled = true;
      try {
        await api.UpgradeSaveMegaCredential(account.value, password.value);
        setSourceNote("MEGA 密码已保存到 Windows 凭据管理器。");
      } catch (error) { setSourceNote(String(error?.message || error), true); }
      finally { password.value = ""; save.disabled = false; }
    };
  }
  sourceList.addEventListener("change", () => { removeSource.disabled = sourceList.selectedIndex < 0; });
  sourceURL.addEventListener("keydown", event => {
    if (event.key === "Enter") {
      event.preventDefault();
      addSource();
    }
  });
  get("upgrade-source-add").addEventListener("click", addSource);
  removeSource.addEventListener("click", () => {
    if (sourceList.selectedIndex >= 0) sourceList.remove(sourceList.selectedIndex);
    removeSource.disabled = sourceList.selectedIndex < 0;
    setSourceNote(sourceMessage);
  });

  for (const table of page.querySelectorAll(".upgrade-table")) {
    const columns = Array.from(table.querySelectorAll("col:not(:last-child)"));
    const headers = Array.from(table.querySelectorAll("th:not(:last-child)"));
    headers.forEach((header, index) => {
      const grip = document.createElement("span");
      grip.className = "upgrade-column-grip";
      grip.setAttribute("aria-hidden", "true");
      header.append(grip);
      let start;
      grip.addEventListener("pointerdown", event => {
        if (event.button !== 0) return;
        event.preventDefault();
        start = {id: event.pointerId, x: event.clientX, width: header.getBoundingClientRect().width};
        grip.setPointerCapture(event.pointerId);
        table.classList.add("is-resizing");
      });
      grip.addEventListener("pointermove", event => {
        if (start?.id !== event.pointerId) return;
        columns[index].style.width = Math.max(72, start.width + event.clientX - start.x) + "px";
        const total = columns.reduce((width, column) => width + (Number.parseFloat(column.style.width) || 100), 100);
        table.style.setProperty("--upgrade-min-width", total + "px");
      });
      grip.addEventListener("lostpointercapture", () => {
        start = undefined;
        table.classList.remove("is-resizing");
      });
    });
  }
})();
