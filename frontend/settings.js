(() => {
  const get = id => document.getElementById(id);
  const page = get("repository-settings");
  const api = window.onionDesktopApp;
  const native = Boolean(api?.SettingsRead);
  const dialog = get("settings-path-dialog");
  const draft = get("settings-path-value");
  const rowTemplate = get("settings-path-template");
  let activePath;

  function feedback(control, text) {
    control.closest(".settings-card").querySelector("[data-settings-feedback]").textContent = text;
  }

  for (const row of page.querySelectorAll("[data-settings-path]")) {
    const {settingsPath, label, placeholder, reset, gameRoot, source} = row.dataset;
    row.classList.add("settings-row");
    row.append(rowTemplate.content.cloneNode(true));

    const input = row.querySelector("input");
    input.id = settingsPath;
    input.placeholder = placeholder || "未设置";
    input.readOnly = !native && Boolean((gameRoot && api?.UpgradeCheck && api?.UpgradeChooseGameRoot) ||
      (source && api?.ModRepositoryChooseSource));
    const caption = row.querySelector("label");
    caption.htmlFor = input.id;
    caption.textContent = label;

    if (gameRoot && native) {
      const status = document.createElement("span");
      status.id = `settings-${gameRoot}-status`;
      status.className = "settings-game-status";
      status.textContent = "正在检测…";
      caption.after(status);
      input.setAttribute("aria-describedby", status.id);
      if(api.ChooseGamePath){
        const exe=document.createElement("button");
        exe.type="button";
        exe.className="share-button";
        exe.dataset.pathAction="exe";
        exe.textContent="选 EXE";
        exe.setAttribute("aria-label","选择 "+gameRoot.toUpperCase()+" 游戏主程序");
        row.querySelector('[data-path-action="choose"]').after(exe);
      }
    }

    const choose = row.querySelector('[data-path-action="choose"]');
    choose.setAttribute("aria-label", "选择 " + label);
    if (gameRoot && !native) choose.dataset.upgradeRoot = gameRoot;
    choose.onclick = () => {
      activePath = input;
      draft.value = input.value;
      get("settings-path-dialog-title").textContent = "选择 " + label;
      dialog.showModal();
    };

    const resetButton = row.querySelector('[data-path-action="reset"]');
    if (reset) {
      resetButton.hidden = false;
      resetButton.textContent = reset;
      resetButton.setAttribute("aria-label", `${label} ${reset}`);
      resetButton.onclick = () => {
        if (input.readOnly) {
          feedback(row, "清除游戏目录将在第二步接入。");
          return;
        }
        input.value = "";
        feedback(row, reset === "自动" ? `${label} 已恢复自动检测选项。` : `${label} 已清除预览值。`);
      };
    }

    const open = row.querySelector('[data-path-action="open"]');
    open.setAttribute("aria-label", "打开 " + label);
    open.onclick = async () => {
      const path = input.value.trim();
      if (!path) {
        feedback(row, `请先设置${label}。`);
        return;
      }
      if (input.readOnly && api?.ShareOpenFolder) {
        try {
          await api.ShareOpenFolder(path);
        } catch (error) {
          feedback(row, error?.message || String(error));
        }
        return;
      }
      feedback(row, "打开路径将在第二步接入。");
    };
  }

  get("settings-path-form").addEventListener("submit", () => {
    activePath.value = draft.value.trim();
    feedback(activePath, "已更新预览路径。");
  });
  get("settings-path-cancel").onclick = () => dialog.close();

  const sourceOutput = get("settings-unpack-to-source");
  function syncSourceOutput() {
    sourceOutput.closest("label").title = get("settings-unpack-source-hint").textContent;
  }
  sourceOutput.addEventListener("change", syncSourceOutput);

  for (const select of page.querySelectorAll("[data-limit][data-default]")) {
    fillWorkers(select, Number(select.dataset.default), Number(select.dataset.limit));
  }
  function fillWorkers(select, count, limit, suffix = "（默认）") {
    select.replaceChildren();
    for (let value = 1; value <= limit; value += 1) {
      select.add(new Option(value + (Number(select.dataset.default) === value ? suffix : ""), value, false, count === value));
    }
  }

  const key = get("completion-cloud-token");
  const visibility = get("settings-cloud-visibility");
  const clearKey = get("completion-cloud-clear-token");
  const nativeCloud = Boolean(api?.CompletionCheck && api?.CompletionSaveCloud);
  function showKey(show) {
    if (!show && key.dataset.revealed) {
      key.value = "";
      delete key.dataset.revealed;
    }
    key.type = show ? "text" : "password";
    updateVisibilityLabel();
  }
  function updateVisibilityLabel() {
    const show = key.type === "text";
    const label = window.onionI18n?.lookup(show ? "settings.cloud.hide_key" : "settings.cloud.show_key") || (show ? "隐藏会员 Key" : "显示会员 Key");
    visibility.title = label;
    visibility.setAttribute("aria-label", label);
    visibility.setAttribute("aria-pressed", String(show));
  }
  window.addEventListener("onion:locale", updateVisibilityLabel);
  visibility.onclick = async () => {
    if (key.type === "text") {
      showKey(false);
      return;
    }
    try {
      if (!key.value && key.dataset.saved === "true" && !clearKey.checked && api?.SettingsRevealCloudKey) {
        visibility.disabled = true;
        const value = await api.SettingsRevealCloudKey();
        if (page.hidden || key.value || clearKey.checked) return;
        key.value = value;
        if (value) key.dataset.revealed = "true";
      }
      showKey(true);
    } catch (error) {
      feedback(key, error?.message || String(error));
    } finally {
      visibility.disabled = false;
    }
  };
  key.addEventListener("input", () => {
    if (key.dataset.revealed) delete key.dataset.revealed;
    if (key.value) clearKey.checked = false;
  });
  get("settings-cloud-clear").onclick = () => {
    key.value = "";
    showKey(false);
    clearKey.checked = true;
    if (api?.SettingsSaveCloud) {
      key.dispatchEvent(new Event("change", {bubbles:true}));
      return;
    }
    feedback(key, nativeCloud ? "保存后将清除已保存的会员 Key。" : "已清除预览中的会员 Key。");
  };
  get("settings-cloud-paste").onclick = async () => {
    try {
      const text = window.runtime?.ClipboardGetText
        ? await window.runtime.ClipboardGetText()
        : await navigator.clipboard.readText();
      if (!text.trim()) {
        feedback(key, "剪贴板为空。");
        return;
      }
      delete key.dataset.revealed;
      key.value = text.trim();
      clearKey.checked = false;
      showKey(false);
      key.focus();
      if (api?.SettingsSaveCloud) key.dispatchEvent(new Event("change", {bubbles:true}));
    } catch {
      key.focus();
      feedback(key, "请在会员 Key 输入框按 Ctrl+V 粘贴。");
    }
  };

  const advanced = get("settings-cloud-advanced");
  advanced.addEventListener("change", () => {
    get("settings-cloud-endpoint-row").hidden = !advanced.checked;
  });
  get("settings-cloud-save").hidden = !nativeCloud || Boolean(api?.SettingsSaveCloud);
  get("completion-cloud-form").addEventListener("submit", event => {
    if (!nativeCloud) event.preventDefault();
    showKey(false);
  });
  window.addEventListener("onion:page", ({detail}) => {
    if (detail !== "settings") showKey(false);
  });

  const language = get("settings-language");
  if (!native) language.addEventListener("change", () => {
    feedback(language, `已选择 ${language.selectedOptions[0].text} 作为预览语言。`);
  });
  for (const button of page.querySelectorAll("[data-settings-action]")) {
    button.onclick = () => feedback(button, button.dataset.settingsAction);
  }
  window.onionSettingsUI = {get, page, feedback, syncSourceOutput, fillWorkers};
})();
