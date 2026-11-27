(() => {
  const api = window.onionDesktopApp;
  if (!api?.SettingsRead) return;
  const {get, page, feedback, syncSourceOutput, fillWorkers} = window.onionSettingsUI;
  const theme = get("settings-theme");
  const language = get("settings-language");
  const source = get("settings-unpack-to-source");
  const paths = {
    "upgrade-kk-root":"kk_root", "upgrade-kks-root":"kks_root", "settings-source-kk_mods":"kk_mods",
    "settings-source-kks_mods":"kks_mods", "settings-source-mod_repository":"mod_repository",
    "settings-source-mod_repository_2":"mod_repository_2", "settings-scene-output":"koi_scene_extract_dir",
    "settings-winrar":"winrar", "settings-sevenzip":"sevenzip", "settings-unpack-output":"out_unpack",
    "settings-pack-output":"out_pack", "settings-media-pool":"media_pool", "settings-index-folder":"zipmod_index_dir",
    "settings-browser-cache":"resource_browser_cache_dir"
  };
  const workerFields = ["scan", "card", "scene"].map(group => [group, get(`settings-${group}-workers`)]);
  const themeVars = {
    canvas:["--canvas"], sidebar:["--theme-sidebar"], panel:["--white", "--paper", "--theme-panel"],
    field:["--theme-field"], text:["--ink"], muted:["--muted"], border:["--line"],
    accent:["--accent", "--accent-dark"], accentSoft:["--accent-soft"], button:["--pink-soft"],
    buttonText:["--pink-ink"], pink:["--pink", "--pink-line"]
  };
  let current;
  let loadedTheme;
  let themeStamp = 0;
  let themeFont;
  let settingsRead = 0;
  let writePending = Promise.resolve();
  const errorMessage = error => error?.message || String(error);
  const settingText = (key, fallback, values = {}) => {
    const source = window.onionSettingText?.(key) || fallback;
    return source.replace(/\{(\w+)\}/g, (match, name) => values[name] ?? match);
  };

  function confirmSetting(title, note, accepted = "是", rejected = "否") {
    const dialog = get("settings-confirm");
    get("settings-confirm-title").textContent = title;
    get("settings-confirm-note").textContent = note;
    get("settings-confirm-yes").textContent = accepted;
    get("settings-confirm-no").textContent = rejected;
    get("settings-confirm-no").hidden = !rejected;
    dialog.returnValue = "";
    dialog.showModal();
    get(rejected ? "settings-confirm-no" : "settings-confirm-yes").focus();
    return new Promise(resolve => dialog.addEventListener("close", () => resolve(dialog.returnValue === "yes"), {once:true}));
  }

  function save(control, callback) {
    const job = writePending.then(callback).catch(error => feedback(control, errorMessage(error)));
    writePending = job;
    return job;
  }

  function showToolDetails() {
    if (!current) return;
    const output = get("settings-tools-live");
    const texts = [["WinRAR", "winrar"], ["7-Zip", "sevenzip"]].map(([label, key]) => {
      const detected = current.detectedTools[key];
      const configured = current.paths[key];
      const manual = current.manualTools?.[key];
      const missing = settingText("common.not_detected", "未检测到");
      const valid = detected && (!manual || configured.replaceAll("/", "\\").toLowerCase() === detected.replaceAll("/", "\\").toLowerCase());
      const status = manual
        ? valid ? settingText("common.available", "可用") : settingText(detected ? "settings.tools.status.invalid_fallback" : "settings.tools.status.invalid", detected ? "路径失效，已尝试自动检测" : "路径失效")
        : detected ? settingText("settings.tools.status.detected", "已检测到") : missing;
      const mode = manual ? settingText("settings.tools.mode.manual", "手动") : settingText("settings.tools.mode.auto", "自动");
      const path = manual && !valid && detected ? `${configured} → ${detected}` : configured || detected || settingText("common.not_set", "未设置");
      return settingText("settings.tools.status_line", "{tool}：{status}（{mode}） | {path}", {tool:label, status, mode, path});
    });
    output.textContent = texts.join("\n");
  }

  function showPathSummary() {
    const summary = get("settings-path-summary");
    if (!current?.pathExists) return;
    const heading = (str, className) => {
      const line = document.createElement("div");
      if (className) line.className = className;
      line.textContent = str;
      return line;
    };
    const lines = [];
    const empty = settingText("common.not_set", "未设置");
    const lineFor = (key, label, item = false) => {
      const path = current.paths[key];
      const exists = current.pathExists[key];
      const status = path ? exists ? settingText("path.status.found", "已找到") : settingText("path.status.missing", "未找到") : empty;
      const line = heading(`${item ? "- " : ""}${label}：${status} | `, item ? "settings-derived-path" : "");
      if (path) {
        const link = document.createElement("a");
        link.className = "settings-path-link";
        link.href = "#";
        link.textContent = path;
        link.onclick = event => {
          event.preventDefault();
          void save(summary, () => api.SettingsOpenPath(key));
        };
        line.append(link);
      } else line.append(empty);
      lines.push(line);
    };
    for (const game of ["kk", "kks"]) {
      lines.push(heading(`${game.toUpperCase()}：${current.gameStatus?.[game] || empty}`));
      for (const [subdir, label] of [["mods","Mods"], ["bepinex","BepInEx"], ["female","女性角色卡"], ["male","男性角色卡"], ["coordinate","服装卡"], ["scene","场景卡"]]) {
        lineFor(`${game}_${subdir}`, settingText(`settings.paths.${subdir}`, label), true);
      }
    }
    for (const [key, label] of [["mod_repository","外部 Mod 仓库"], ["mod_repository_2","外部 Mod 仓库 2"],
      ["zipmod_index_dir","Mod 索引目录"], ["resource_browser_cache_dir","资源浏览器缓存目录"]]) {
      if (key === "resource_browser_cache_dir" && !current.paths[key]) {
        lines.push(heading(settingText("settings.paths.cache_default", "资源浏览器缓存目录：默认 | 所选文件夹下 .onion_resource_cache")));
      } else {
        const id = Object.keys(paths).find(field => paths[field] === key);
        lineFor(key, get(id)?.labels[0]?.textContent || label);
      }
    }
    const [scan, regular, scene] = current.workers;
    lines.push(heading(settingText("settings.paths.scan_line", "资源浏览器扫描线程数：{count} | 下次扫描生效", {count:scan})));
    lines.push(heading(settingText("settings.paths.regular_workers", "普通卡检查并发数：{count} | 本机系统上限 {limit}", {count:regular, limit:current.workerLimits[1]})));
    lines.push(heading(settingText("settings.paths.scene_workers", "场景卡进程上限：{count} | 本机系统上限 {limit}", {count:scene, limit:current.workerLimits[2]})));
    lineFor("koi_scene_extract_dir", settingText("settings.paths.scene_extract_dir", "场景角色输出目录"));
    summary.replaceChildren(...lines);
    summary.hidden = false;
  }

  async function readSettings() {
    const id = ++settingsRead;
    try {
      await writePending;
      await window.onionSettingsLocaleReady;
      const snapshot = await api.SettingsRead();
      if (id !== settingsRead || page.hidden) return;
      current = snapshot;
      for (const [field, key] of Object.entries(paths)) {
        const input = get(field);
        if (input !== document.activeElement) input.value = snapshot.paths[key] || "";
      }
      source.checked = snapshot.unpackToSource;
      syncSourceOutput();
      for (const [i, [, select]] of workerFields.entries()) {
        fillWorkers(select, snapshot.workers[i], snapshot.workerLimits[i], window.onionSettingText?.("settings.workers.default_suffix"));
        const label = select.closest("label");
        const caption = Array.from(label.childNodes).find(node => node.nodeType === Node.TEXT_NODE && node.textContent.trim());
        const keys = ["scan", "regular", "scene"];
        const fallback = ["扫描线程数", "普通卡检查并发数（系统上限 {limit}）", "场景卡进程上限（系统上限 {limit}）"];
        if (caption) caption.textContent = settingText(`settings.workers.${keys[i]}`, fallback[i], {limit:snapshot.workerLimits[i]}) + " ";
      }
      language.value = snapshot.language;
      showToolDetails();
      showPathSummary();
    } catch (error) {
      if (id === settingsRead) feedback(language, errorMessage(error));
    }
  }

  for (const [field, key] of Object.entries(paths)) {
    const input = get(field);
    const row = input.closest(".settings-row");
    async function commit(value) {
      const previous = current?.paths[key] || "";
      const draft = input.value;
      let normalized;
      try {
        if (key.startsWith("mod_repository") && value && api.SettingsRepositoryRisk) {
          const risk = await api.SettingsRepositoryRisk(key, value);
          if (risk) {
            const label = input.labels[0].textContent;
            const reasons = {drive_root:"磁盘根目录", desktop:"桌面", downloads:"下载目录", documents:"文档目录"};
            const approved = await confirmSetting(settingText("settings.paths.confirm_repository_title", "确认 Mod 仓库目录"),
              settingText("settings.paths.confirm_repository", "{label} 位于{reason}。\n{path}\n仍要继续吗？", {
                label, reason:settingText(`settings.paths.risky.${risk}`, reasons[risk]), path:value
              }), settingText("dialog.button.yes", "是"), settingText("dialog.button.no", "否"));
            if (!approved) {
              if (input.value === draft) input.value = previous;
              return;
            }
          }
        }
        normalized = await api.SettingsSetPath(key, value);
      } catch (error) {
        if (input.value === draft) input.value = previous;
        throw error;
      }
      if (current) current.paths[key] = normalized;
      if (input.value === draft) input.value = normalized;
      feedback(row, "设置已保存。");
      if (key === "winrar" || key === "sevenzip") {
        const snapshot = await api.SettingsRead();
        if (current) {
          current.detectedTools = snapshot.detectedTools;
          current.manualTools = snapshot.manualTools;
          current.paths[key] = snapshot.paths[key];
        }
        if (input.value === normalized) input.value = snapshot.paths[key] || "";
        showToolDetails();
      } else {
        void readSettings();
      }
      if (key === "zipmod_index_dir") {
        if (current) current.indexActive = normalized;
        get("settings-index-live").textContent = `当前 Mod 索引目录：${normalized}`;
        window.dispatchEvent(new Event("onion:mod-index-changed"));
      }
      if (/^(kk|kks)_(root|mods)$|^mod_repository/.test(key)) {
        window.dispatchEvent(new Event("onion:mod-sources-changed"));
        window.dispatchEvent(new Event("onion:upgrade-options-changed"));
        if (key.endsWith("_root")) {
          await window.onionCompletionNative?.refreshCardSources();
        }
      }
    }
    const manual = () => {
      const value = input.value.trim();
      if (!value && row.dataset.gameRoot) {
        input.value = current?.paths[key] || "";
        return;
      }
      if (value !== (current?.paths[key] || "")) void save(row, () => commit(value));
    };
    input.addEventListener("change", manual);
    input.addEventListener("keydown", event => {
      if (event.key === "Enter") {
        event.preventDefault();
        input.blur();
      }
    });
    row.querySelector('[data-path-action="choose"]').onclick = () => save(row, async () => {
      const path = await api.SettingsChoosePath(key);
      if (path) await commit(path);
    });
    row.querySelector('[data-path-action="reset"]').onclick = () => save(row, async () => {
      if (row.dataset.gameRoot && (current?.paths[key] || input.value)) {
        const game = row.dataset.gameRoot.toUpperCase();
        if (!(await confirmSetting(settingText("settings.paths.clear_game_title", "清除 {game} 游戏目录", {game}),
          settingText("settings.paths.clear_game_confirm", "确定清除 {game} 游戏目录配置吗？只会移除软件中保存的路径，不会删除游戏目录或 Mod 文件。", {game}),
          settingText("dialog.button.yes", "是"), settingText("dialog.button.no", "否")))) return;
      }
      await commit("");
    });
    row.querySelector('[data-path-action="open"]').onclick = () => save(row, () => api.SettingsOpenPath(key));
  }

  source.addEventListener("change", () => {
    const checked = source.checked;
    void save(source, async () => {
      try {
        await api.SettingsSetUnpackSource(checked);
        if (current) current.unpackToSource = checked;
        feedback(source, "设置已保存。");
      } catch (error) {
        source.checked = current?.unpackToSource ?? !checked;
        syncSourceOutput();
        throw error;
      }
    });
  });

  for (const [index, [group, select]] of workerFields.entries()) {
    select.addEventListener("change", () => {
      const count = Number(select.value);
      void save(select, async () => {
        try {
          await api.SettingsSetWorkers(group, count);
          if (current) current.workers[index] = count;
          showPathSummary();
          feedback(select, "已保存，下次扫描时生效。");
        } catch (error) {
          select.value = current?.workers[index] || select.dataset.default;
          throw error;
        }
      });
    });
  }

  language.addEventListener("change", () => {
    const next = language.value;
    const selected = language.selectedOptions[0].text;
    void save(language, async () => {
      try {
        await api.SettingsSetLanguage(next);
        if (current) current.language = next;
        const target = await window.onionSettingsMessages?.(next);
        const template = target?.["settings.language.current_pending"] || "已选择 {language}，重启后生效。";
        feedback(language, template.replace("{language}", selected));
        await confirmSetting(target?.["common.restart_required.title"] || "需要重启", target?.["common.restart_required.message"] || "语言设置已保存，重启 OnionProtocol 后生效。", target?.["dialog.button.ok"] || "确定", "");
      } catch (error) {
        language.value = current?.language || "zh-CN";
        throw error;
      }
    });
  });

  const backgroundPages = {unpack:"unpack_pack", cards:"card_browser", editor:"koi_editor", share:"koi_share",
    repository:"koi_zipmod", completion:"mod_completion", upgrade:"mod_upgrade", plugins:"plugin_manager",
    scenes:"koi_scene", checkin:"checkin", logs:"log", settings:"settings", about:"about"};
  const originalTitles = new WeakMap();

  function styleTitleSegment(element, segment) {
    const style = element.style;
    if (segment.color) style.color = segment.color;
    if (segment.weight) style.fontWeight = segment.weight;
    if (segment.italic) style.fontStyle = "italic";
    if (segment.underline) style.textDecoration = "underline";
    if (segment.outline?.color) style.webkitTextStroke = `${segment.outline.width}px ${segment.outline.color}`;
    if (segment.glow?.color) style.textShadow = `0 0 ${segment.glow.radius}px color-mix(in srgb, ${segment.glow.color} ${segment.glow.alpha * 100}%, transparent)`;
    if (segment.gradient?.from && segment.gradient.to) {
      const angle = {vertical:180, diagonal:135, horizontal:90}[segment.gradient.direction] || 90;
      style.backgroundImage = `linear-gradient(${angle}deg, ${segment.gradient.from}, ${segment.gradient.to})`;
      style.backgroundClip = "text";
      style.color = "transparent";
    }
    if (segment.animation) {
      const {type, speed, intensity} = segment.animation;
      element.dataset.animation = type;
      style.setProperty("--title-motion-period", `${(type === "breath" ? Math.PI * 2 : 1.6) / speed}s`);
      style.setProperty("--title-motion-opacity", Math.max(.2, 1 - intensity));
      style.setProperty("--title-motion-brightness", 1 + intensity);
      style.setProperty("--title-motion-offset", `${intensity * 6}px`);
    }
  }

  function applyThemeTitles(theme, module) {
    for (const part of ["title", "subtitle"]) {
      const element = get(`page-${part}`);
      const active = element.firstElementChild?.classList.contains("theme-title-segment");
      if (!active) originalTitles.set(element, element.textContent);
      const segments = theme.richTitles?.[`page.${backgroundPages[module]}.${part}`];
      if (!segments?.length) {
        if (active) element.textContent = originalTitles.get(element);
        continue;
      }
      element.replaceChildren(...segments.map(segment => {
        const piece = document.createElement("span");
        piece.className = "theme-title-segment";
        piece.setAttribute("data-onion-literal", "");
        piece.textContent = segment.text;
        styleTitleSegment(piece, segment);
        return piece;
      }));
    }
  }

  function applyThemeBackground(theme, module) {
    const root = document.documentElement;
    const key = backgroundPages[module];
    const specific = theme.pageBackgrounds?.[key];
    const value = specific || theme;
    const suffix = specific ? `&page=${encodeURIComponent(key)}` : "";
    const url = value.wallpaper ? `/settings/theme-asset/wallpaper?v=${themeStamp}${suffix}` : "";
    root.style.setProperty("--theme-wallpaper", url ? `url("${url}")` : "none");
    root.style.setProperty("--theme-wallpaper-fit", value.fit || "cover");
    const overlay = value.overlay ? `color-mix(in srgb, ${value.overlay} ${100 * (value.overlayOpacity || 0)}%, transparent)` : "transparent";
    root.style.setProperty("--theme-wallpaper-tint", overlay);
    root.style.setProperty("--theme-panel-opacity", `${100 * (value.panelOpacity ?? .92)}%`);
    void window.onionSetWallpaper?.({url, fit:value.fit, tint:overlay, motion:value.motion, transition:value.transition});
  }

  window.addEventListener("onion:page", ({detail}) => {
    if (loadedTheme) {
      applyThemeBackground(loadedTheme, detail);
      applyThemeTitles(loadedTheme, detail);
    }
  });
  window.addEventListener("onion:locale", () => {
    if (loadedTheme) applyThemeTitles(loadedTheme, get("app-shell").dataset.activeModule);
  });

  function applyTheme(value) {
    const root = document.documentElement;
    const stamp = ++themeStamp;
    const asset = kind => `/settings/theme-asset/${kind}?v=${stamp}`;
    loadedTheme = value;
    root.classList.toggle("custom-theme", Boolean(value.colors));
    for (const [key, properties] of Object.entries(themeVars)) {
      for (const prop of properties) {
        const color = value.colors?.[key];
        if (color) root.style.setProperty(prop, color);
        else root.style.removeProperty(prop);
      }
    }
    applyThemeBackground(value, get("app-shell").dataset.activeModule);
    applyThemeTitles(value, get("app-shell").dataset.activeModule);
    root.style.removeProperty("--theme-font");
    if (themeFont) document.fonts.delete(themeFont);
    themeFont = undefined;
    if (value.font) {
      const font = new FontFace("Onion Theme", `url("${asset("font")}")`);
      void font.load().then(loaded => {
        if (stamp !== themeStamp) return;
        themeFont = loaded;
        document.fonts.add(loaded);
        root.style.setProperty("--theme-font", '"Onion Theme"');
      }).catch(() => { if (stamp === themeStamp) feedback(theme, "主题颜色已应用，字体无法加载。"); });
    }
    const name = themeName(value);
    if (!Array.from(theme.options).some(option => option.value === value.ref)) theme.add(new Option(name, value.ref));
    theme.value = value.ref;
    const summary = window.onionSettingText?.("settings.theme.current") || "当前外观：{name}";
    feedback(theme, summary.replace("{name}", name) + (value.description ? "\n" + value.description : ""));
  }

  const themeName = item => window.onionSettingText?.(`theme.${item.ref.replace("builtin:", "")}.name`) || item.name;

  async function refreshThemes() {
    const themes = await api.SettingsThemes();
    const selected = loadedTheme?.ref || theme.value;
    theme.replaceChildren(...themes.map(item => new Option(themeName(item), item.ref)));
    if (Array.from(theme.options).some(option => option.value === selected)) theme.value = selected;
  }

  theme.addEventListener("change", () => {
    const next = theme.value;
    void save(theme, async () => {
      try { applyTheme(await api.SettingsSetTheme(next)); }
      catch (error) {
        theme.value = loadedTheme?.ref || "builtin:mahiro_rust_pastel";
        throw error;
      }
    });
  });
  get("settings-themes-refresh").onclick = () => save(theme, refreshThemes);
  get("settings-themes-folder").onclick = () => save(theme, () => api.SettingsOpenThemeFolder());
  get("settings-theme-import").onclick = () => save(theme, async () => {
    const imported = await api.SettingsImportTheme();
    if (imported) {
      applyTheme(imported);
      await refreshThemes();
    }
  });

  const member = get("settings-cloud-member");
  const memberStatus = get("settings-member-status");
  const tierNames = {free:"普通用户", paid:"月费会员", lifetime:"永久会员", pioneer:"先锋测试者", admin:"管理员"};
  function bytes(size) {
    const unit = size > 0 ? Math.max(0, Math.min(4, Math.floor(Math.log(size) / Math.log(1024)))) : 0;
    return `${(size / (1024 ** unit)).toFixed(unit ? 1 : 0)}${["B", "KB", "MB", "GB", "TB"][unit]}`;
  }
  member.onclick = async () => {
    member.disabled = true;
    memberStatus.textContent = settingText("settings.cloud.checking_status", "会员状态：正在检查…");
    try {
      await window.onionCompletionNative.saveCloudSettings();
      const status = await api.SettingsCloudMember();
      if (status.failure) {
        const error = settingText(`settings.cloud.error.${status.failure}`, "暂时无法完成会员检查。", {attempts:status.attempts});
        memberStatus.textContent = settingText("settings.cloud.check_failed", "会员状态：检查失败\n{error}", {error});
        return;
      }
      const tier = status.effective_tier || status.tier;
      const remaining = status.remaining_bytes_today ?? Math.max(0, status.quota_bytes_day - status.downloaded_bytes_today);
      const epoch = Number(status.expires_at);
      const expiration = epoch > 0 ? new Date(epoch * 1000).toLocaleString("sv-SE").slice(0, 16) : "";
      const actualTier = settingText(`settings.cloud.tier.${tier}`, tierNames[tier] || tier || "未知");
      const previousTier = settingText(`settings.cloud.tier.${status.tier}`, tierNames[status.tier] || status.tier || "未知");
      const remoteStatus = status.status && status.status !== "active" ? status.status : settingText("settings.cloud.active", "正常");
      memberStatus.textContent = [
        settingText("settings.cloud.tier.current", "当前档位：{tier}", {tier:actualTier}) +
          (status.tier && status.tier !== tier ? settingText("settings.cloud.tier.original", "（原档位：{tier}）", {tier:previousTier}) : ""),
        settingText("settings.cloud.quota", "今日额度：{used} / {quota}（剩余 {remaining}）", {used:bytes(status.downloaded_bytes_today), quota:bytes(status.quota_bytes_day), remaining:bytes(remaining)}),
        settingText("settings.cloud.expires", "到期时间：{time}", {time:expiration || settingText("settings.cloud.permanent", "永久")}),
        settingText("settings.cloud.devices", "绑定设备：{bound} / {maximum}", {bound:status.bound_devices, maximum:status.max_devices || settingText("settings.cloud.unlimited", "不限制")}),
        settingText("settings.cloud.status", "状态：{status}", {status:remoteStatus}),
        status.label ? settingText("settings.cloud.note", "备注：{label}", {label:status.label}) : ""
      ].filter(Boolean).join("\n");
    } catch (error) {
      memberStatus.textContent = settingText("settings.cloud.check_failed", "会员状态：检查失败\n{error}", {error:errorMessage(error)});
    } finally {
      member.disabled = false;
    }
  };
  get("settings-cloud-claim").onclick = () => save(member, () => api.SettingsOpenCloudClaim());

  window.addEventListener("onion:page", ({detail}) => {
    if (detail === "settings") {
      void readSettings();
      void refreshThemes().catch(error => feedback(theme, errorMessage(error)));
    }
  });
  get("settings-mod-overrides").hidden = false;
  void Promise.all([api.SettingsActiveTheme(), window.onionSettingsLocaleReady]).then(([value]) => applyTheme(value))
    .catch(error => feedback(theme, errorMessage(error)));
})();
