(() => {
  const api = window.onionDesktopApp;
  if (!api?.SettingsActiveLanguage) return;
  const {get, page} = window.onionSettingsUI;
  const lookup = key => window.onionI18n.lookup(key);
  function text(node, key) {
    const value = lookup(`settings.${key}`);
    if (node && value) node.textContent = value;
  }

  function checkbox(id, key) {
    const label = get(id).closest("label");
    const caption = Array.from(label.childNodes).find(node => node.nodeType === Node.TEXT_NODE && node.textContent.trim());
    if (caption && lookup(`settings.${key}`)) caption.textContent = lookup(`settings.${key}`);
  }

  window.addEventListener("onion:locale", () => {
    const locale = document.documentElement.lang;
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
      const exe = row.querySelector('[data-path-action="exe"]');
      if (exe) {
        text(exe, "path.exe");
        exe.setAttribute("aria-label", window.onionI18n.t("settings.path.exe_label", {game:row.dataset.gameRoot.toUpperCase()}));
      }
      const input = row.querySelector("input");
      if (input.id === "settings-media-pool") input.placeholder = lookup("settings.output.media_placeholder") || input.placeholder;
      if (!row.dataset.placeholder) input.placeholder = lookup("settings.path.not_set") || input.placeholder;
      if (row.dataset.placeholder === "自动检测") input.placeholder = lookup("settings.path.auto_detect") || input.placeholder;
    }
    text(get("settings-path-overview-label"), "paths.overview");
    const member = get("settings-member-status");
    if (!member.dataset.checked) text(member, "cloud.unchecked");
    const buttons = {"settings-cloud-paste":"cloud.paste", "settings-cloud-clear":"cloud.clear", "settings-cloud-member":"cloud.check",
      "settings-unpack-source-hint":"output.source_tooltip"};
    for (const [id, key] of Object.entries(buttons)) text(get(id), key);
    checkbox("settings-unpack-to-source", "output.source");
    checkbox("completion-cloud-enabled", "cloud.enable");
    checkbox("settings-cloud-advanced", "cloud.advanced");
    text(get("settings-cloud-claim"), locale === "zh-CN" || locale === "zh-TW" ? "cloud.afdian" : "cloud.kofi");
  });
})();
