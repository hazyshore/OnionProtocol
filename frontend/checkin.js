(() => {
  const get = id => document.getElementById(id);
  const page = get("checkin-page");
  const tabs = [...page.querySelectorAll('[role="tab"]')];
  const log = get("checkin-log");
  const entries = get("checkin-log-entries");
  const placeholder = get("checkin-log-placeholder");
  const api = window.onionDesktopApp;
  const native = Boolean(api?.CheckinConfig);
  const save = get("checkin-save");
  const run = get("checkin-run");
  const clear = get("checkin-clear");
  const help = get("checkin-cookie-help");
  const progress = get("checkin-progress");
  const dialog = get("checkin-dialog");
  const force = get("checkin-force");
  const time = new Intl.DateTimeFormat("zh-CN", {hour:"2-digit", minute:"2-digit", second:"2-digit", hourCycle:"h23"});
  const sites = [
    {key:"zod",name:"ZODGame", enabled:get("checkin-zod-enabled")},
    {key:"mguawu",name:"麻瓜屋", enabled:get("checkin-mguawu-enabled")}
  ];
  const states = {idle:"待命", running:"运行中", success:"完成", error:"失败"};
  let activeTab = 0;
  let loaded = false;
  let saving = false;
  let busy = false;
  let runID, eventCount = 0, timer;
  let pollFailed = false;

  function selectTab(index, focus = false) {
    activeTab = index;
    tabs.forEach((tab, position) => {
      const selected = position === index;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      get(tab.getAttribute("aria-controls")).hidden = !selected;
    });
    if (focus) tabs[index].focus();
  }

  tabs.forEach((tab, index) => {
    tab.onclick = () => selectTab(index);
    tab.onkeydown = event => {
      const offset = {ArrowLeft:-1, ArrowRight:1}[event.key];
      const target = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 :
        offset ? (index + offset + tabs.length) % tabs.length : undefined;
      if (target === undefined) return;
      event.preventDefault();
      selectTab(target, true);
    };
  });

  function append(text, stamp = time.format(new Date())) {
    const line = document.createElement("p");
    line.textContent = "[" + stamp + "] " + text;
    entries.append(line);
    placeholder.hidden = true;
    log.scrollTop = log.scrollHeight;
  }

  function showDialog(title, body) {
    if (page.hidden || dialog.open) return;
    get("checkin-dialog-title").textContent = title;
    get("checkin-dialog-note").textContent = body;
    dialog.showModal();
  }

  const water = get("checkin-water-enabled");
  const waterSummary = () => {
    get("checkin-water-summary").textContent = water.checked ? "签到 · 水帖已启用" : "签到 · 水帖关闭";
  };
  water.onchange = waterSummary;
  help.onclick = () => {
    const site = sites[activeTab];
    if (!native) {
      append(site.name + " Cookie 配置\n此处可用测试内容预览填写方式。保存功能接入后再填写真实的登录 Cookie。");
    } else {
      const fallback = site.key === "zod" ? "https://zodgame.xyz" : "https://mguawu.org";
      let address = new URL(fallback);
      try {
        const configured = new URL(get("checkin-"+site.key+"-url").value);
        if (configured.protocol === "https:" && !configured.username && !configured.password) address = configured;
      } catch {}
      append([
        "如何获取 " + site.name + " Cookie",
        "适用于 Chrome / Edge 浏览器。",
        "",
        "1. 打开站点并登录自己的账号：" + address.origin + address.pathname.replace(/\/$/,""),
        "2. 按 F12 打开开发者工具，也可以右键网页后选择「检查」。",
        "3. 切换到「网络 / Network」，保持开发者工具打开并刷新页面。",
        "4. 选择 " + address.host + " 的主页文档请求（Document）。",
        "5. 在「标头 / Headers」的「请求标头 / Request Headers」中找到 Cookie。",
        "6. 复制 Cookie 的值，粘贴到签到助手的对应站点并点击「保存配置」。",
        "",
        "如果找不到 Cookie，确认当前网页已登录，再刷新并选择站点主页的文档请求。",
        "Cookie 等同登录凭证，请勿分享或公开。"
      ].join("\n"));
    }
    log.focus();
  };
  clear.onclick = () => {
    entries.replaceChildren();
    placeholder.hidden = false;
  };

  function form() {
    return {
      settings:{
        zod:{site_url:get("checkin-zod-url").value, mood:get("checkin-zod-mood").value, todaysay:get("checkin-zod-message").value},
        mguawu:{site_url:get("checkin-mguawu-url").value, water_post:{enabled:water.checked, url:get("checkin-water-url").value, content:get("checkin-water-content").value}}
      },
      cookies:Object.fromEntries(sites.map(site=>[site.key,get("checkin-"+site.key+"-cookie").value]))
    };
  }

  function setLastRun(last) {
    for (const site of sites) get("checkin-"+site.key+"-last").textContent = "上次：" + (last?.[site.key] || "从未运行");
  }

  function showConfig(config) {
    const {zod,mguawu} = config.settings;
    get("checkin-zod-url").value = zod.site_url;
    get("checkin-zod-mood").value = zod.mood;
    get("checkin-zod-message").value = zod.todaysay;
    get("checkin-mguawu-url").value = mguawu.site_url;
    water.checked = mguawu.water_post.enabled;
    get("checkin-water-url").value = mguawu.water_post.url;
    get("checkin-water-content").value = mguawu.water_post.content;
    waterSummary();
    setLastRun(config.last_run);
    for (const site of sites) {
      get("checkin-"+site.key+"-cookie").value = "";
      const state = get("checkin-"+site.key+"-cookie-state");
      const saved = Boolean(config.saved?.[site.key]);
      state.hidden = false;
      state.dataset.saved = String(saved);
      state.textContent = saved ? "Cookie 已保存" : "Cookie 未保存";
    }
  }

  function refreshControls() {
    for (const el of page.querySelectorAll(".checkin-form input,.checkin-form select,.checkin-form textarea")) {
      el.disabled = !loaded || saving;
    }
    save.disabled = run.disabled = !loaded || saving || busy;
    for (const control of [help,clear,force,...sites.map(site=>site.enabled)]) control.disabled = saving || busy;
  }

  function showSnapshot(next) {
    if (next.id !== runID) {runID = next.id;eventCount = 0;}
    const events = next.events || [];
    for (const evt of events.slice(eventCount)) {
      const name = sites.find(site=>site.key===evt.site)?.name;
      append((name ? name + ": ": "") + evt.message, evt.time);
    }
    eventCount = events.length;
    busy = next.busy;
    for (const site of sites) {
      const code = next.states?.[site.key] || "idle";
      const state = get("checkin-"+site.key+"-state");
      state.dataset.state = code;
      state.textContent = states[code];
    }
    setLastRun(next.last_run);
    progress.value = busy && next.total ? Math.floor(100 * (next.done || 0) / next.total) : 0;
    progress.hidden = !busy;
    refreshControls();
  }

  function schedulePoll() {
    clearTimeout(timer);
    if (busy) timer = setTimeout(poll, pollFailed ? 1200 : 240);
  }

  async function poll() {
    try {
      showSnapshot(await api.CheckinStatus());
      pollFailed = false;
    } catch (error) {
      if (!pollFailed) append("无法读取签到进度：" + (error?.message || error));
      pollFailed = true;
    }
    schedulePoll();
  }

  async function perform(action) {
    if (!loaded || saving || busy) return;
    saving = true;
    refreshControls();
    try { await action(); }
    catch (error) { append("配置保存失败：" + (error?.message || String(error))); }
    finally {saving = false;refreshControls();}
  }

  async function load() {
    if (loaded || saving) return;
    saving = true;
    refreshControls();
    try {
      const config = await api.CheckinConfig();
      const snapshot = await api.CheckinStatus();
      showConfig(config);
      showSnapshot(snapshot);
      loaded = true;
      schedulePoll();
    } catch (error) { append(error?.message || String(error)); }
    finally {saving = false;refreshControls();}
  }

  save.onclick = () => {
    if (!native) {append("当前为界面预览。保存配置将在接入后端后可用。");return;}
    void perform(async () => {
      showConfig(await api.CheckinSave(form()));
      append("配置已保存。");
      showDialog("已完成", "签到配置已保存。");
    });
  };
  run.onclick = () => {
    const selected = sites.filter(site => site.enabled.checked);
    if (!selected.length) {
      if (native) showDialog("提示", "请至少选择一个要运行的站点。");
      else append("请至少选择一个要运行的站点。");
      return;
    }
    if (!native) {
      const suffix = force.checked ? "，已勾选忽略今日已运行标记" : "";
      append("已选择 " + selected.map(site=>site.name).join("、") + suffix + "。运行功能将在接入后端后可用。");
      return;
    }
    void perform(async () => {
      const job = await api.CheckinStart({form:form(),sites:selected.map(site=>site.key),force:force.checked});
      showConfig(job.config);
      showSnapshot(job.snapshot);
      schedulePoll();
    });
  };
  if (native) {
    refreshControls();
    window.addEventListener("onion:page", ({detail}) => { if (detail==="checkin") void load(); });
  }
})();
