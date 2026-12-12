(() => {
  const api = window.onionDesktopApp;
  if (!api?.SettingsActiveLanguage) return;
  const {get, page} = window.onionSettingsUI;
  let messages = {};
  window.onionSettingText = key => messages[key];
  let catalog;
  window.onionSettingsMessages = async locale => {
    catalog ||= fetch("settings-locales.json").then(response => response.ok ? response.json() : {});
    return (await catalog)[locale] || {};
  };

  function text(node, key) {
    const value = messages[`settings.${key}`];
    if (node && value) node.textContent = value;
  }

  function checkbox(id, key) {
    const label = get(id).closest("label");
    const caption = Array.from(label.childNodes).find(node => node.nodeType === Node.TEXT_NODE && node.textContent.trim());
    if (caption && messages[`settings.${key}`]) caption.textContent = messages[`settings.${key}`];
  }

  async function localize() {
    const locale = await api.SettingsActiveLanguage();
    messages = await window.onionSettingsMessages(locale);
    document.documentElement.lang = locale;
    if (locale === "zh-CN") return;
    for (const element of page.querySelectorAll("[data-settings-text]")) {
      text(element, element.dataset.settingsText);
    }
    for (const game of ["kk", "kks"]) text(get(`settings-${game}-status`), "status.checking");
    const sections = {paths:"paths", tools:"tools", output:"output", index:"index", cloud:"cloud", performance:"performance", language:"language"};
    for (const [id, key] of Object.entries(sections)) {
      const heading = get(`settings-${id}-title`);
      text(heading, `${key}.${id === "language" ? "card_title" : "title"}`);
      text(heading.nextElementSibling, `${key}.hint`);
    }
    text(get("settings-paths-title"), "section.roots_title");

    const fields = {
      "upgrade-kk-root":"paths.kk_root", "upgrade-kks-root":"paths.kks_root", "settings-source-mod_repository":"paths.mod_repository",
      "settings-source-mod_repository_2":"paths.mod_repository_2", "settings-scene-output":"paths.scene_extract_dir",
      "settings-unpack-output":"output.unpack", "settings-pack-output":"output.pack", "settings-media-pool":"output.media_pool",
      "settings-index-folder":"index.directory", "settings-browser-cache":"performance.cache", "settings-language":"language.label",
      "completion-cloud-token":"cloud.member_key"
    };
    for (const [id, key] of Object.entries(fields)) text(page.querySelector(`label[for="${id}"]`), key);
    for (const row of page.querySelectorAll("[data-settings-path]")) {
      const label = row.querySelector("label").textContent;
      for (const [action, key] of [["choose", "choose"], ["open", "open"], ["reset", row.dataset.reset === "自动" ? "auto" : "clear"]]) {
        const button = row.querySelector(`[data-path-action="${action}"]`);
        if (button.hidden) continue;
        text(button, `path.${key}`);
        button.setAttribute("aria-label", `${button.textContent} ${label}`);
      }
      const input = row.querySelector("input");
      if (!row.dataset.placeholder) input.placeholder = messages["settings.path.not_set"] || input.placeholder;
      if (row.dataset.placeholder === "自动检测") input.placeholder = messages["settings.path.auto_detect"] || input.placeholder;
    }
    text(get("settings-path-overview-label"), "paths.overview");
    const buttons = {"settings-cloud-paste":"cloud.paste", "settings-cloud-clear":"cloud.clear", "settings-cloud-member":"cloud.check",
      "settings-member-status":"cloud.unchecked", "settings-unpack-source-hint":"output.source_tooltip"};
    for (const [id, key] of Object.entries(buttons)) text(get(id), key);
    checkbox("settings-unpack-to-source", "output.source");
    checkbox("completion-cloud-enabled", "cloud.enable");
    checkbox("settings-cloud-advanced", "cloud.advanced");
    text(get("settings-cloud-claim"), locale === "zh-TW" ? "cloud.afdian" : "cloud.kofi");
    window.dispatchEvent(new Event("onion:locale"));
  }

  window.onionSettingsLocaleReady = localize().catch(() => {});
})();
