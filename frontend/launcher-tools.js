// Diagnostics run independently of the display draft. Ignore responses from
// previous requests or installations, including after switching KK/KKS.
window.onionLauncherTools = (get, state, {lock, message, reload, refreshOptions, readDraft, reveal}) => {
  const api = window.onionDesktopApp;
  const {bind, text, t} = window.onionI18n;
  const tr = (key, args) => t("launcher." + key, args);
  const errorText = e => text(String(e?.message || e));
  const node = (tag, value, cls) => {
    const el = document.createElement(tag);
    el.textContent = value;
    if (cls) el.className = cls;
    return el;
  };
  const number = value => value.toLocaleString(document.documentElement.lang);
  const size = bytes => {
    const unit = bytes >= 2**30 ? 3 : bytes >= 2**20 ? 2 : bytes >= 1024 ? 1 : 0;
    return number(Math.round(10 * bytes / 1024**unit) / 10) + " " + ["B","KiB","MiB","GiB"][unit];
  };
  const date = time => new Date(time).toLocaleString(document.documentElement.lang);
  for (const el of document.querySelectorAll("#launcher-page [data-gl-label]")) {
    bind(el, "launcher." + el.dataset.glLabel);
  }
  function row(label, value, status = "") {
    const line = node("div", "", "gl-fact");
    line.dataset.status = status;
    line.append(node("span", label), node("b", value));
    return line;
  }
  let health, log, checksRequest = 0, logRequest = 0;
  function renderChecks() {
    if (!health) return;
    const d = health;
    const good = tr("ok"), bad = tr("missing"), unknown = tr("unknown");
    const facts = [];
    function check(label, value, ok) {
      facts.push(row(label, value, ok == null ? "unknown" : ok ? "ok" : "warn"));
    }
    check(tr("program"), d.executable || bad, !!d.executable);
    if (d.version) facts.push(row(tr("file_version"), d.version));
    check("UserData / setup.xml", d.display ? good : tr("unreadable"), d.display);
    check("BepInEx", d.bepinex || (d.core ? good : bad), d.core);
    check("Sideloader", !d.scanned ? unknown : d.sideloader ? good : tr("not_active"), d.scanned ? d.sideloader : null);
    const plugins = d.scanned ? tr("plugin_total", {active:d.enabled,total:d.plugins}) : unknown;
    check(tr("plugin_dll"), plugins, d.scanned ? !d.issues.length : null);
    if (d.scanned) facts.push(row(tr("plugin_issues"),number(d.issues.length)));
    const mods = d.mods ? tr("mod_total",{count:number(d.mods.files),size:size(d.mods.bytes)}) : tr("no_index");
    check(tr("indexed"), !d.folders.mods ? bad : mods, !d.folders.mods ? false : d.mods ? true : null);
    if (d.mods) {
      check(tr("mod_issues"), tr("mod_counts",{dup:number(d.mods.duplicate),bad:number(d.mods.bad)}), !d.mods.duplicate && !d.mods.bad);
      facts.push(row(tr("index_time"),date(d.mods.updated * 1000)));
    }
    const low = d.free != null && d.free < 5 * 2**30;
    check(tr("disk"), d.free == null ? unknown : size(d.free) + (low ? " · " + tr("low") : ""), d.free == null ? null : !low);
    get("checks").replaceChildren(...facts);
    get("issues").replaceChildren(...d.issues.map(issue => {
      const item = node("details", "");
      const label = node("summary", issue.name);
      label.dataset.onionLiteral = "";
      item.append(label);
      if (issue.failed) item.append(node("p", tr("failed_load")));
      for (const reason of issue.reasons || []) item.append(node("p", text(reason)));
      return item;
    }));
    const summary = get("summary");
    const warn = facts.filter(f => f.dataset.status === "warn").length;
    const pending = facts.some(f => f.dataset.status === "unknown");
    summary.dataset.state = warn ? "warn" : pending ? "unknown" : "ok";
    summary.querySelector("b").textContent = warn ? tr("attention",{count:warn}) : pending ? tr("incomplete") : tr("healthy");
    summary.querySelector("span").textContent = [
      d.bepinex && "BepInEx " + d.bepinex, d.scanned && plugins, mods, d.free != null && tr("available",{size:size(d.free)})
    ].filter(Boolean).join("   ·   ");
    const links = [];
    for (const id of ["root","user","female","male","outfits","scenes","screens","mods","plugins"]) {
      const path = d.folders[id];
      const button = node("button", tr("folder_"+id));
      button.disabled = !path;
      button.title = path || bad;
      button.onclick = () => api.ShareOpenFolder(path).catch(e => message(errorText(e),true));
      links.push(button);
    }
    get("folders").replaceChildren(...links);
    get("tools").hidden = false;
  }
  function checking(id, busy) {
    const button = get(id);
    button.disabled = busy;
    button.setAttribute("aria-busy", busy);
  }
  async function checkHealth(animate = false) {
    const {current,menu} = state();
    if (!menu || !api?.GameDiagnostics) return;
    const request = ++checksRequest;
    checking("recheck", true);
    try {
      const data = await api.GameDiagnostics(current,menu.root);
      if (request !== checksRequest || state().menu !== menu) return;
      health = data;
      renderChecks();
      if (animate) reveal(get("checks"));
    } catch (e) {
      if (request !== checksRequest) return;
      health = null;
      get("tools").hidden = true;
      get("issues").replaceChildren();
      get("checks").textContent = errorText(e);
    } finally { if (request === checksRequest) checking("recheck", false); }
  }
  function renderLog() {
    if (!log) return;
    get("log-file").textContent = log.file ? date(log.updated) + " · " + log.file : "";
    get("log-actions").hidden = !log.file;
    get("log-count").textContent = !log.file ? tr("no_log") :
      tr("log_count",{errors:number(log.errors),warnings:number(log.warnings)}) + " · " + tr(log.tail ? "log_tail" : "log_limit");
    const entries = log.entries.filter(e => !get("errors-only").checked || !e.warning);
    get("log-lines").replaceChildren(...entries.map(e => {
      const line = node("div","","gl-record");
      line.dataset.level = e.warning ? "warn" : "error";
      line.append(node("strong",(e.warning ? tr("warning") : tr("error")) + (e.source ? " · " + e.source : "") + (e.count > 1 ? " × " + number(e.count) : "")));
      line.append(node("code",e.line));
      return line;
    }));
  }
  function revealLog() {
    reveal(get("log-lines").childElementCount ? get("log-lines") : get("log-count"));
  }
  async function readLog(animate = false) {
    const {current,menu} = state();
    if (!menu || !api?.GameLatestLog) return;
    const request = ++logRequest;
    checking("log-refresh", true);
    try {
      const data = await api.GameLatestLog(current,menu.root);
      if (request !== logRequest || state().menu !== menu) return;
      log = data;
      renderLog();
      if (animate) revealLog();
    } catch (e) {
      if (request !== logRequest) return;
      log = null;
      get("log-count").textContent = errorText(e);
      get("log-file").textContent = "";
      get("log-actions").hidden = true;
      get("log-lines").replaceChildren();
    } finally { if (request === logRequest) checking("log-refresh", false); }
  }
  get("log-refresh").onclick = () => readLog(true);
  get("errors-only").onchange = () => {renderLog();revealLog();};
  get("log-folder").onclick = () => api.ShareOpenFolder(log.file.replace(/[/\\][^/\\]+$/,"")).catch(e => message(errorText(e),true));
  get("recheck").onclick = () => checkHealth(true);
  get("rescan").onclick = async () => {
    if (state().loading) return;
    lock(true,get("rescan"));
    try {
      await api.PluginScan(state().current);
      await refreshOptions();
    } catch (e) { message(errorText(e),true); }
    finally { lock(false); }
  };
  for (const btn of get("diagnostics").querySelectorAll("[data-module-link]")) {
    btn.onclick = () => {
      const target = btn.dataset.moduleLink;
      document.querySelector('[data-module="' + target + '"]').click();
      const destination = document.getElementById(target+"-page");
      if (!destination.hidden) destination.dispatchEvent(new CustomEvent("onion:launcher-review", {
        detail:{game:state().current, issues:!!health?.issues.length}
      }));
    };
  }

  const switches = ["console","rim","autosave","post"];
  const fields = ["width","height","quality","display","fullScreen"];
  const storageKey = () => "onion.launcher.profiles.v1." + state().current;
  const profile = (name, display, options) => ({
    name, game:state().current, display:Object.fromEntries(fields.map(k => [k,display[k]])), options
  });
  function valid(p) {
    const d = p?.display;
    const integer = (n,low,high) => Number.isInteger(n) && n>=low && n<=high;
    return p?.game === state().current && typeof p.name === "string" && p.name.trim() && p.name.length<=64 &&
      d && integer(d.width,640,16384) && integer(d.height,360,16384) && integer(d.quality,0,2) &&
      integer(d.display,0,63) && typeof d.fullScreen === "boolean" &&
      p.options && typeof p.options === "object" && !Array.isArray(p.options) &&
      Object.entries(p.options).every(([k,v]) => switches.includes(k) && typeof v === "boolean");
  }
  function snapshot(name,display) {
    const options = state().menu.options || {};
    return profile(name,display,Object.fromEntries(switches.filter(k => options[k]).map(k => [k,options[k].enabled])));
  }
  function saved() {
    const data = JSON.parse(localStorage.getItem(storageKey()) || '{"items":[]}');
    if (!Array.isArray(data.items) || !data.items.every(valid) || (data.previous && !valid(data.previous))) throw Error(tr("invalid"));
    return data;
  }
  function persist(data) {localStorage.setItem(storageKey(), JSON.stringify(data));}
  let selected = "daily", selectedProfile, customIndex;
  const note = value => {get("profile-note").textContent = value;};
  function profiles() {
    const {menu} = state();
    if (!menu || get("profiles").hidden) return;
    get("profiles").querySelectorAll("button, input").forEach(el => el.disabled = true);
    get("profile-list").replaceChildren();
    get("profile-detail").replaceChildren();
    get("selected").textContent = "";
    note("");
    if (!menu.settings) return note(text(menu.problem));
    let data;
    try { data = saved(); } catch (e) { return note(errorText(e)); }
    get("profiles").querySelectorAll("button, input").forEach(el => el.disabled = false);
    const preset = (id,width,height,quality,options) => [id,profile(tr(id),{
      ...menu.settings,width,height,quality,fullScreen:id === "debug" ? false : menu.settings.fullScreen
    },Object.fromEntries(Object.entries(options).filter(([key]) => menu.options?.[key])))];
    const list = [
      preset("daily",1920,1080,1,{console:false,autosave:true}),
      preset("maker",2560,1440,2,{autosave:true,rim:true}),
      preset("studio",3840,2160,2,{autosave:true,post:true}),
      preset("light",1280,720,0,{post:false,rim:false}),
      preset("debug",1280,720,0,{console:true,post:false}),
      ...data.items.map((p,i) => ["custom"+i,p])
    ];
    if (data.previous && data.root === menu.root) list.push(["previous",{...data.previous,name:tr("previous")}]);
    if (!list.some(([id]) => id === selected)) selected = "daily";
    for (const [id,p] of list) {
      const btn = node("button","");
      btn.dataset.onionLiteral = "";
      btn.setAttribute("aria-pressed",id === selected);
      btn.append(node("b",p.name),node("small",p.display.width+" × "+p.display.height));
      btn.onclick = () => {
        if (selected === id) return;
        // Keep the focused button and the list's scroll position during selection.
        get("profile-list").querySelector("[aria-pressed=true]")?.setAttribute("aria-pressed", false);
        btn.setAttribute("aria-pressed", true);
        selected = id;
        selectedProfile = p;
        profileDetails();
        reveal(get("selected"), "0 4px");
        reveal(get("profile-detail"), "7px 0");
      };
      get("profile-list").append(btn);
      if (id === selected) selectedProfile = p;
    }
    profileDetails();
  }
  function profileDetails() {
    const {menu,dirty} = state();
    get("profile-detail").replaceChildren();
    customIndex = selected.startsWith("custom") ? Number(selected.slice(6)) : -1;
    get("delete-profile").hidden = customIndex < 0;
    get("selected").textContent = selectedProfile.name;
    const d = selectedProfile.display;
    const line = (label,old,next) => {
      const changed = old !== next;
      get("profile-detail").append(row(label,changed ? old + " → " + next : next,changed ? "changed" : ""));
    };
    const sizeLabel = x => x.width+" × "+x.height;
    line(text("分辨率"),sizeLabel(menu.settings),sizeLabel(d));
    for (const [key,id,label] of [["quality","quality","画质"],["fullScreen","mode","显示模式"],["display","monitor","显示器"]]) {
      const value = n => get(id).options[Number(n)]?.textContent || tr("missing");
      line(text(label),value(menu.settings[key]),value(d[key]));
    }
    const on = b => tr(b ? "on" : "off");
    let missing = d.display >= get("monitor").options.length, protectedChange = false;
    for (const [key,value] of Object.entries(selectedProfile.options)) {
      const current = menu.options?.[key];
      missing ||= !current;
      protectedChange ||= !value && current?.enabled && current.locked;
      line(tr(key),current ? on(current.enabled) : tr("missing"),on(value));
    }
    const same = !get("profile-detail").querySelector("[data-status=changed]");
    get("apply").disabled = !!menu.busy || missing || dirty || same || !!protectedChange;
    note(protectedChange ? t("plugins.guard.lockedHint") : missing ? tr("unavailable") : dirty ? tr("draft") : same ? tr("active") : "");
  }
  function add(p) {
    const data = saved();
    if (!valid(p)) throw Error(tr("invalid"));
    if (data.items.some(item => item.name === p.name)) throw Error(tr("exists"));
    data.items.push(profile(p.name,p.display,p.options));
    persist(data);
    selected = "custom" + (data.items.length-1);
    get("name").value = "";
    profiles();
    const active = get("profile-list").querySelector("[aria-pressed=true]");
    if (active) {
      active.scrollIntoView({block:"nearest"});
      reveal(active);
      reveal(get("profile-detail"), "7px 0");
    }
  }
  get("create-profile").onsubmit = event => {
    event.preventDefault();
    try { add(snapshot(get("name").value.trim(),readDraft())); } catch(e) {note(errorText(e));}
  };
  get("copy-profile").onclick = () => {
    try {
      let n = 2;
      const data = saved();
      const base = selectedProfile.name.slice(0,56);
      while (data.items.some(p => p.name === base+" ("+n+")")) n++;
      add({...selectedProfile,name:base+" ("+n+")"});
    } catch (e) {note(errorText(e));}
  };
  get("delete-profile").onclick = () => {
    try {
      if (customIndex < 0 || !confirm(tr("delete_confirm",{name:selectedProfile.name}))) return;
      const data = saved();
      data.items.splice(customIndex,1);
      persist(data);
      selected = "daily";
      profiles();
    } catch(e) {note(errorText(e));}
  };
  get("import").onclick = () => get("import-file").click();
  get("import-file").onchange = async event => {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    try {
      if (file.size>16384) throw Error();
      const p = JSON.parse(await file.text());
      if (!valid(p)) throw Error();
      add(p);
    } catch(e) {note(e.message === tr("exists") ? e.message : tr("invalid"));}
  };
  get("export").onclick = async () => {
    try { if (await api.ExportGameProfile(selectedProfile)) note(tr("exported")); }
    catch(e) {note(errorText(e));}
  };
  get("apply").onclick = async () => {
    const {menu,current,loading,dirty} = state();
    if (loading || dirty || !selectedProfile) return;
    const p = selectedProfile;
    const keys = Object.keys(p.options);
    const dependencies = keys.filter(key => !p.options[key] && menu.options[key].enabled && menu.options[key].depends);
    const depends = !!dependencies.length;
    const warning = depends ? "\n"+tr("dependency_confirm",{name:dependencies.map(key => tr(key)).join(", ")}) : "";
    if (!confirm(tr("confirm_profile",{name:p.name}) + warning)) return;
    lock(true,get("apply"));
    try {
      const data = saved();
      const old = {...data};
      if (selected !== "previous") {
        data.root = menu.root;
        data.previous = snapshot(tr("previous"),menu.settings);
        persist(data);
      }
      try {
        await api.ApplyGameProfile(menu.root,{...p,game:current,display:{...p.display,revision:menu.settings.revision}},
          Object.fromEntries(keys.map(k => [k,menu.options[k].revision])),depends);
      } catch(e) {persist(old);throw e;}
      if (selected === "previous") {
        delete data.previous;
        persist(data);
        selected = "daily";
      }
    } catch(e) {note(errorText(e));return;}
    finally {lock(false);}
    await reload(tr("applied",{name:p.name}));
  };

  function reset() {
    ++checksRequest;
    ++logRequest;
    checking("recheck", false);
    checking("log-refresh", false);
    health = log = null;
    get("tools").hidden = true;
    get("checks").replaceChildren();
    get("issues").replaceChildren();
    get("log-lines").replaceChildren();
    get("log-actions").hidden = true;
    get("log-count").textContent = get("log-file").textContent = "";
    selected = "daily";
    get("name").value = "";
  }
  function inspect() {void checkHealth();void readLog();}
  let lastRoot;
  function refresh() {
    const {menu} = state();
    if (lastRoot !== menu.root) {reset();lastRoot = menu.root;}
    const diagnosing = !get("diagnostics").hidden;
    void checkHealth(diagnosing);
    if (diagnosing) void readLog(true);
    profiles();
  }
  window.addEventListener("onion:locale", () => {renderChecks();renderLog();profiles();});
  window.addEventListener("onion:mods-indexed", () => {
    if (!get("content").hidden && !document.getElementById("launcher-page").hidden) void checkHealth();
  });
  return {refresh,reset,inspect,profiles};
};
