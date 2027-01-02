(() => {
  const api = window.onionDesktopApp;
  if (!api?.SettingsRead) return;
  const {get, page, feedback, syncSourceOutput, fillWorkers} = window.onionSettingsUI;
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
  const loadError = get("settings-load-error");
  let current;
  let settingsRead = 0;
  let writePending = Promise.resolve();
  const cardDirs = [["female","女性角色卡"], ["male","男性角色卡"], ["coordinate","服装卡"], ["scene","场景卡"]];
  const setupNav = document.querySelector('#module-navigation [data-module="settings"]');
  const setupHint = document.createElement("p");
  setupHint.id = "settings-setup-hint";
  setupHint.hidden = true;
  get("settings-group-game").after(setupHint);
  window.onionI18n.bind(setupHint, "settings.setup_hint", {}, "请先选择游戏目录");
  let setupRequest = 0;
  const finder = window.onionGameSearch(get("settings-search-games"), "settings", async game => {
    const prompt = !setupHint.hidden;
    showSetupHint(false);
    feedback(get("upgrade-game-settings"), window.onionI18n.t("launcher.configured", {game:game.toUpperCase()}, "{game} 游戏目录已设置。"));
    await readSettings(prompt ? game : "");
  });
  const findOther=get("settings-find-other-game");
  findOther.onclick=()=>{findOther.hidden=true;finder.show()};
  const errorMessage = error => error?.message || String(error);
  const settingText = (key, fallback, values) => window.onionI18n.t(key, values, fallback);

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
    const overview = get("settings-path-overview");
    overview.hidden = !current?.pathExists;
    if (overview.hidden) return;
    const textLine = (text) => {
      const line = document.createElement("div");
      line.textContent = text;
      return line;
    };
    const empty = settingText("common.not_set", "未设置");
    const pathLine = (key, label) => {
      const path = current.paths[key];
      const exists = current.pathExists[key];
      const status = path ? exists ? settingText("path.status.found", "已找到") : settingText("path.status.missing", "未找到") : empty;
      const separator = /^(zh|ja)/.test(document.documentElement.lang) ? "：" : ": ";
      const line = textLine(label + separator + status);
      if (path) {
        const link = document.createElement("a");
        link.className = "settings-path-link";
        link.dataset.onionLiteral = "";
        link.href = "#";
        link.textContent = path;
        link.onclick = event => {
          event.preventDefault();
          void save(summary, () => api.SettingsOpenPath(key));
        };
        line.append(" · ", link);
      }
      return line;
    };
    const groups = [];
    for (const game of ["kk", "kks"]) {
      const group = document.createElement("div");
      group.className = "settings-path-group";
      const title = document.createElement("h3");
      const name = game.toUpperCase();
      const status = current.gameStatus?.[game] || empty;
      title.textContent = status === name ? name : `${name} · ${status}`;
      group.append(title);
      for (const [subdir, label] of [["mods","Mods"], ["bepinex","BepInEx"], ...cardDirs]) {
        group.append(pathLine(`${game}_${subdir}`, settingText(`settings.paths.${subdir}`, label)));
      }
      groups.push(group);
    }
    const shared = document.createElement("div");
    shared.className = "settings-path-shared";
    for (const [key, label] of [["mod_repository","外部 Mod 仓库"], ["mod_repository_2","外部 Mod 仓库 2"],
      ["zipmod_index_dir","Mod 索引目录"], ["resource_browser_cache_dir","资源浏览器缓存目录"]]) {
      if (key === "resource_browser_cache_dir" && !current.paths[key]) {
        shared.append(textLine(settingText("settings.paths.cache_default", "资源浏览器缓存目录：默认 | %LOCALAPPDATA%\\OnionProtocol\\CardBrowser\\cache")));
      } else {
        const id = Object.keys(paths).find(field => paths[field] === key);
        shared.append(pathLine(key, get(id)?.labels[0]?.textContent || label));
      }
    }
    const [scan, regular, scene] = current.workers;
    shared.append(
      textLine(settingText("settings.paths.scan_line", "资源浏览器扫描线程数：{count} | 下次扫描生效", {count:scan})),
      textLine(settingText("settings.paths.regular_workers", "普通卡检查并发数：{count} | 本机系统上限 {limit}", {count:regular, limit:current.workerLimits[1]})),
      textLine(settingText("settings.paths.scene_workers", "场景卡进程上限：{count} | 本机系统上限 {limit}", {count:scene, limit:current.workerLimits[2]})),
      pathLine("koi_scene_extract_dir", settingText("settings.paths.scene_extract_dir", "场景角色输出目录"))
    );
    summary.replaceChildren(...groups, shared);
  }

  function showGameStatus() {
    for (const game of ["kk", "kks"]) {
      const mark = get(`settings-${game}-status`);
      const status = current.gameStatus?.[game];
      const configured = Boolean(current.paths[game + "_root"]);
      const valid = status === game.toUpperCase();
      mark.dataset.state = valid ? "ready" : configured ? "warning" : "empty";
      mark.textContent = valid ? settingText("settings.status.ready", "目录正常")
        : configured ? status || settingText("path.status.missing", "未找到")
        : settingText("common.not_set", "未设置");
    }
  }

  function showSetupHint(active) {
    // A successful save takes precedence over any pending startup check.
    setupRequest++;
    setupHint.hidden = !active;
    setupNav.classList.toggle("need-set", active);
    if (active) setupNav.setAttribute("aria-describedby", setupHint.id);
    else setupNav.removeAttribute("aria-describedby");
  }

  async function refreshSetupHint() {
    const request = ++setupRequest;
    try {
      const needed = await api.SettingsNeedsGameSetup();
      if (request === setupRequest) showSetupHint(needed);
    } catch {
      if (request === setupRequest) showSetupHint(false);
    }
  }

  function standardDirsDialog() {
    let dialog = get("settings-standard-dirs");
    if (dialog) return dialog;
    dialog = document.createElement("dialog");
    dialog.id = "settings-standard-dirs";
    dialog.className = "share-dialog settings-dialog";
    dialog.setAttribute("aria-labelledby", "settings-standard-dirs-title");
    dialog.innerHTML = `<form method="dialog">
      <header><h2 id="settings-standard-dirs-title"></h2></header>
      <div class="share-dialog-body">
        <p id="settings-standard-dirs-hint"></p>
        <div id="settings-standard-dirs-list"></div>
      </div>
      <footer>
        <button type="submit" class="share-button" id="settings-standard-dirs-skip" value="no"></button>
        <button type="submit" class="share-button share-primary" id="settings-standard-dirs-add" value="yes"></button>
      </footer>
    </form>`;
    document.body.append(dialog);
    return dialog;
  }

  function promptStandardDirs(game, snapshot) {
    if (snapshot.gameStatus?.[game] !== game.toUpperCase() || !api.AddCardFolders) return;
    const control = get("upgrade-game-settings");
    const none = settingText("settings.standard_dirs.none", "没有可添加的标准目录。");
    const paths = new Set();
    const entries = [];
    for (const [subdir, fallback] of cardDirs) {
      const key = `${game}_${subdir}`;
      const path = snapshot.paths[key];
      if (!path || !snapshot.pathExists?.[key]) continue;
      const normalized = path.replaceAll("\\", "/").replace(/\/+$/, "").toLowerCase();
      if (paths.has(normalized)) continue;
      paths.add(normalized);
      entries.push({path, label:settingText(`settings.paths.${subdir}`, fallback)});
    }
    if (!entries.length) {
      feedback(control, none);
      return;
    }
    const dialog = standardDirsDialog();
    get("settings-standard-dirs-title").textContent = settingText("settings.standard_dirs.title", "标准目录");
    get("settings-standard-dirs-hint").textContent = settingText("settings.standard_dirs.hint", "已检测到以下标准目录，是否添加到卡片浏览器？");
    get("settings-standard-dirs-skip").textContent = settingText("settings.standard_dirs.skip", "先不添加");
    const add = get("settings-standard-dirs-add");
    add.textContent = settingText("settings.standard_dirs.add", "帮我添加");
    add.disabled = false;
    const list = get("settings-standard-dirs-list");
    list.replaceChildren(...entries.map(entry => {
      const line = document.createElement("label");
      const check = document.createElement("input");
      check.type = "checkbox";
      check.checked = true;
      check.value = entry.path;
      const path = document.createElement("span");
      path.dataset.onionLiteral = "";
      path.textContent = entry.path;
      line.append(check, entry.label, path);
      return line;
    }));
    list.onchange = () => { add.disabled = !list.querySelector(":checked"); };
    dialog.returnValue = "";
    dialog.showModal();
    dialog.addEventListener("close", () => {
      if (dialog.returnValue !== "yes") return;
      const selected = Array.from(list.querySelectorAll(":checked"), input => input.value);
      if (!selected.length) return;
      void save(control, async () => {
        try {
          const added = await api.AddCardFolders(selected);
          feedback(control, added ? settingText("settings.standard_dirs.added", "已添加 {count} 个目录到卡片浏览器。", {count:added}) : none);
        } catch (error) {
          feedback(control, settingText("settings.standard_dirs.add_failed", "添加失败：{error}", {error:errorMessage(error)}));
        }
      });
    }, {once:true});
  }

  function showLocalizedSettings(snapshot, keepValues = false) {
    syncSourceOutput();
    for (const [i, [, select]] of workerFields.entries()) {
      fillWorkers(select, keepValues ? Number(select.value) : snapshot.workers[i], snapshot.workerLimits[i], window.onionI18n?.lookup("settings.workers.default_suffix"));
      const label = select.closest("label");
      const caption = Array.from(label.childNodes).find(node => node.nodeType === Node.TEXT_NODE && node.textContent.trim());
      const keys = ["scan", "regular", "scene"];
      const fallback = ["扫描线程数", "普通卡检查并发数（系统上限 {limit}）", "场景卡进程上限（系统上限 {limit}）"];
      if (caption) caption.textContent = settingText(`settings.workers.${keys[i]}`, fallback[i], {limit:snapshot.workerLimits[i]}) + " ";
    }
    showGameStatus();
    showToolDetails();
    showPathSummary();
  }

  async function readSettings(promptGame = "") {
    const id = ++settingsRead;
    try {
      await writePending;
      await window.onionI18n.ready;
      const snapshot = await api.SettingsRead();
      if (id !== settingsRead || page.hidden) return;
      current = snapshot;
      loadError.hidden = true;
      for (const [field, key] of Object.entries(paths)) {
        const input = get(field);
        if (input !== document.activeElement) input.value = snapshot.paths[key] || "";
      }
      source.checked = snapshot.unpackToSource;
      showLocalizedSettings(snapshot);
      if (snapshot.paths.kk_root || snapshot.paths.kks_root) showSetupHint(false);
      else void refreshSetupHint();
      language.value = snapshot.language;
      const missing=["kk","kks"].filter(game=>snapshot.gameStatus?.[game]!==game.toUpperCase());
      const optional=missing.length===1&&!snapshot.paths[missing[0]+"_root"];
      findOther.hidden=!optional||!api.SearchGameInstalls;
      if(optional)window.onionI18n.bind(findOther,"launcher.find_game",{game:missing[0].toUpperCase()},"查找 {game}");
      if(missing.length&&!optional)finder.show();
      else finder.hide();
      if (promptGame) promptStandardDirs(promptGame, snapshot);
    } catch (error) {
      if (id === settingsRead && !page.hidden) {
        loadError.hidden = false;
        loadError.textContent = `${settingText("settings.status.read_failed", "无法读取设置")} · ${errorMessage(error)}`;
        if (!current) {
          for (const game of ["kk", "kks"]) get(`settings-${game}-status`).textContent = settingText("settings.paths.not_loaded", "路径设置未加载");
        }
      }
    }
  }

  for (const [field, key] of Object.entries(paths)) {
    const input = get(field);
    const row = input.closest(".settings-row");
    async function commit(value) {
      const previous = current?.paths[key] || "";
      const draft = input.value;
      const promptGame = !setupHint.hidden && value ? row.dataset.gameRoot : "";
      let normalized;
      try {
        if(row.dataset.gameRoot && value && api.InspectGamePath){
          const item=await api.InspectGamePath(row.dataset.gameRoot,value);
          if(item.adjusted&&!await confirmSetting("使用上级游戏目录？",
            "所选文件夹位于游戏目录内。确认后将使用 "+item.path+" 并重新设置对应的 Mod 和角色卡路径。","使用此目录","取消")){
            if(input.value===draft)input.value=previous;
            return;
          }
          value=item.path;
        }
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
      if (row.dataset.gameRoot) {
        finder.hide();
        if (normalized) showSetupHint(false);
      }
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
        void readSettings(normalized && promptGame);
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
          if(normalized)window.dispatchEvent(new CustomEvent("onion:game-installed",{detail:"settings"}));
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
    const exe=row.querySelector('[data-path-action="exe"]');
    if(exe)exe.onclick=()=>save(row,async()=>{
      const path=await api.ChooseGamePath(row.dataset.gameRoot,true);
      if(path)await commit(path);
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
        if (api.SettingsChangeLanguage) {
          const locale = await api.SettingsChangeLanguage(next);
          if (current) current.language = next;
          await window.onionI18n.activate(locale);
          feedback(language, settingText("settings.language.applied", "已切换至 {language}", {language:language.selectedOptions[0].text}));
          if (current) showLocalizedSettings(current, true);
        } else {
          await api.SettingsSetLanguage(next);
          if (current) current.language = next;
          feedback(language, settingText("settings.language.current_pending", "已选择 {language}，重启后生效。", {language:selected}));
        }
      } catch (error) {
        language.value = current?.language || "zh-CN";
        throw error;
      }
    });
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
      memberStatus.dataset.checked = "true";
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
    }
  });
  get("settings-mod-overrides").hidden = false;
  window.addEventListener("onion:game-installed", ({detail}) => {
    // The settings picker consumes its own hint in the finder callback.
    if (detail !== "settings" || page.hidden) showSetupHint(false);
  });
  window.addEventListener("onion:browser-roots-changed", ({detail}) => {
    if (detail) showSetupHint(false);
    else void refreshSetupHint();
  });
  if (!window.onionCardWindow) void refreshSetupHint();
})();
