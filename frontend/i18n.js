// The main window and the independent card browser share the same catalogs.
// Only authored UI strings are translated. Never pass user data as a key.
(() => {
  const languages = new Set(["zh-CN", "zh-TW", "en-US", "ja-JP", "ko-KR", "ru-RU"]);
  const modules = ["shell", "settings", "about", "cards", "launcher", "model", "editor", "share",
    "repository", "completion", "upgrade", "plugins", "scenes", "unpack", "logs", "shortcuts"];
  const catalogs = new Map();
  const attrs = ["title", "aria-label", "aria-description", "placeholder", "alt", "data-tip", "data-empty"];
  const literal = "script,style,template,pre,code,textarea,option[lang],[data-onion-literal],.rb-folder-name,.rb-tile-name,#detail-name,#detail-fields dd,.settings-path-link";
  const originals = new WeakMap();
  const bindings = new WeakMap();
  // Remember declarative defaults before controllers start replacing their labels.
  const defaults = new WeakMap();
  for (const el of document.querySelectorAll("[data-i18n]")) {
    if (el.firstChild?.nodeType === Node.TEXT_NODE) defaults.set(el.firstChild, el.firstChild.nodeValue);
  }
  for (const attr of attrs) {
    for (const el of document.querySelectorAll("[data-i18n-" + attr + "]")) {
      const values = defaults.get(el) || {};
      values[attr] = el.getAttribute(attr);
      defaults.set(el, values);
    }
  }
  // Re-render only while the same label is displayed. Replacing it with a new
  // message or file name transfers ownership back to the module.
  function ownsLabel(element, entry) {
    return element.firstChild === entry.node && element[entry.property] === entry.value;
  }
  function present(element, render) {
    const property = element.matches("textarea[readonly]") ? "value" : "textContent";
    element[property] = render();
    element.dataset.i18nLive = "";
    bindings.set(element, {render, property, node:element.firstChild, value:element[property]});
  }
  function bind(element, key, args, fallback) {
    present(element, () => t(key, args, fallback));
  }
  function refreshBindings() {
    for (const el of document.querySelectorAll("[data-i18n-live]")) {
      const entry = bindings.get(el);
      if (entry && ownsLabel(el, entry)) {
        present(el, entry.render);
      } else {
        bindings.delete(el);
        delete el.dataset.i18nLive;
      }
    }
  }
  const chinese = /[\u3400-\u9fff]/u;
  const normalize = text => text.trim().replace(/\s+/gu, " ");
  const format = (template, args) => template.replace(/\{(\w+)\}/g, (match, id) =>
    Object.hasOwn(args, id) ? String(args[id]) : match);
  let source = {}, messages = {}, legacy = {}, templates = [], revision = 0;
  const t = (key, args = {}, fallback = key) => format(messages[key] ?? source[key] ?? fallback, args);

  async function read(locale, file) {
    try {
      const response = await fetch("locales/" + locale + "/" + file + ".json");
      if (!response.ok) throw Error(response.status + " " + response.url);
      return await response.json();
    } catch (error) {
      // Keep the remaining modules usable. Missing keys fall back to English,
      // then to the Chinese catalog or the original label in the document.
      console.warn("Unable to load locale module", locale, file, error);
      catalogs.delete(locale);
      return {};
    }
  }
  function load(locale) {
    if (!catalogs.has(locale)) {
      const files = modules.map(name => read(locale, name));
      const promise = Promise.all([Promise.all(files), locale === "zh-CN" ? {} : read(locale, "legacy")])
        .then(([groups, legacy]) => ({messages:Object.assign({}, ...groups), legacy}));
      catalogs.set(locale, promise);
    }
    return catalogs.get(locale);
  }

  // Compatibility for older modules which still render complete Chinese sentences.
  // Match longer fixed fragments first, and interpolate once without translating arguments.
  const token = /\{v(\d+)\}/g;
  const escape = value => value.replace(/[.*+?^$()|[\]\\{}]/g, "\\$&").replace(/ /g, "\\s+");
  function compile([key, target]) {
    const ids = [];
    const parts = key.split(/\{v\d+\}/g);
    for (const match of key.matchAll(token)) ids.push(match[1]);
    return {pathMessage:key.startsWith("{v0} · "), regex:new RegExp("^" + parts.map(escape).join("(.+?)") + "$", "su"),
      anchor:parts.flatMap(part => part.split(" ")).sort((a,b) => b.length-a.length)[0], ids, target};
  }
  const cache = new Map();
  // Only use this for application-generated status fragments. Values such as
  // arbitrary plugin IDs, file names, and external error details are opaque.
  function status(value) {
    if (!value || typeof value !== "string") return value;
    const direct = text(value);
    if (direct !== value || document.documentElement.lang === "zh-CN") return direct;
    return value.split(" · ").map(text).join(" · ");
  }
  function text(value) {
    if (typeof value !== "string" || !chinese.test(value) || document.documentElement.lang === "zh-CN") return value;
    if (cache.has(value)) return cache.get(value);
    const trimmed = value.trim();
    if (/^缺少必需目录 .+。无法读取子目录 /u.test(trimmed)) {
      return trimmed.split("。").map(text).join(" · ");
    }
    let target = legacy[normalize(trimmed)];
    const path = /^(?:[A-Za-z]:[\\/]|\\\\|https?:\/\/)/.test(trimmed);
    if (target == null && trimmed.length <= 1400 && (!path || trimmed.includes(" · "))) {
      for (const entry of templates) {
        if (!trimmed.includes(entry.anchor) || (path && !entry.pathMessage)) continue;
        const match = entry.regex.exec(trimmed);
        if (!match) continue;
        target = entry.target.replace(token, (_, id) => {
          const part = match[entry.ids.indexOf(id)+1];
          if (id === "0" && /完成 \d+ \/ \d+ 项$/.test(trimmed)) return legacy[part] ?? part;
          if (/^请选择包含 /.test(trimmed) && /\.exe 或 /i.test(part)) {
            return part.split(/ 或 /).join(" " + t("launcher.or") + " ");
          }
          return part;
        });
        break;
      }
    }
    const result = target == null ? value : value.replace(trimmed, () => target);
    if (cache.size >= 1600) cache.clear();
    cache.set(value, result);
    return result;
  }

  // Keep the original on the node, never infer it from a translated string.
  // A renderer replacing a label or an attribute takes ownership of the new value.
  function update(node, attr, value, key) {
    if (!value || !value.trim()) return;
    const state = originals.get(node);
    const old = state?.[attr];
    if (old?.rendered === value && old.revision === revision) return;
    const original = old?.rendered === value ? old.original : value;
    if (!key && !chinese.test(original)) return;
    const initial = defaults.get(node);
    const bound = key && (source[key] === original.trim() || (attr ? initial?.[attr] : initial) === original);
    const rendered = bound ? original.replace(original.trim(), () => t(key, {}, original.trim())) : text(original);
    if (rendered === value && !old) return;
    const next = state || {};
    next[attr] = {original, rendered, revision};
    if (!state) originals.set(node, next);
    if (value === rendered) return;
    if (attr) node.setAttribute(attr, rendered);
    else node.nodeValue = rendered;
  }
  function visit(node) {
    if (node.nodeType === Node.TEXT_NODE) {
      const parent = node.parentElement;
      if (!parent || parent.closest(literal)) return;
      const bound = bindings.get(parent);
      if (bound && ownsLabel(parent, bound)) return;
      update(node, "", node.nodeValue, parent.dataset?.i18n);
    } else if (node.nodeType === Node.ELEMENT_NODE) {
      for (const attr of attrs) {
        if (!node.hasAttribute(attr)) continue;
        const key = node.getAttribute("data-i18n-" + attr);
        if (key || !node.closest(literal)) update(node, attr, node.getAttribute(attr), key);
      }
    }
  }
  function scan(root) {
    visit(root);
    if (root.nodeType !== Node.ELEMENT_NODE || root.closest(literal)) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT,
      node => node.nodeType === Node.ELEMENT_NODE && node.matches(literal) ?
        NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT);
    while (walker.nextNode()) visit(walker.currentNode);
  }
  const observer = new MutationObserver(records => {
    for (const record of records) {
      if (!record.target.isConnected) continue;
      if (record.type === "childList") {
        for (const node of record.addedNodes) if (node.isConnected) scan(node);
      } else visit(record.target);
    }
  });

  async function activate(locale) {
    if (!languages.has(locale)) locale = "zh-CN";
    const [base, english, selected] = await Promise.all([load("zh-CN"),
      locale === "zh-CN" ? null : load("en-US"), load(locale)]);
    observer.disconnect();
    revision++;
    cache.clear();
    source = base.messages;
    i18n.personalityLabels = Object.fromEntries(Object.entries(source)
      .filter(([key]) => key.startsWith("editor.options.personality."))
      .map(([key, value]) => [key, value.replace(/^\d+ - /, "").replace(/ · 剧情专用$/, "")]));
    messages = {...source, ...english?.messages, ...selected.messages};
    legacy = {...english?.legacy, ...selected.legacy};
    templates = Object.entries(legacy).filter(([key]) => /\{v\d+\}/.test(key))
      .sort(([a],[b]) => b.replace(token,"").length - a.replace(token,"").length).map(compile);
    document.documentElement.lang = locale;
    // CSS-generated badges are not text nodes. Quote values as CSS strings.
    for (const key of ["cards.css_keep", "cards.css_copy", "model.css_package", "model.css_preview",
      "model.css_edited", "model.css_unity", "model.css_collapse"]) {
      if (messages[key]) document.documentElement.style.setProperty("--" + key.replace(".", "-"), JSON.stringify(messages[key]));
    }
    refreshBindings();
    scan(document.body);
    scan(document.querySelector("title"));
    // Literal elements can still have explicitly localized tooltips.
    for (const el of document.querySelectorAll("[data-onion-literal], textarea, code, pre")) visit(el);
    if (locale !== "zh-CN") observer.observe(document.body,
      {subtree:true, childList:true, characterData:true, attributes:true, attributeFilter:attrs});
    window.dispatchEvent(new Event("onion:locale"));
  }
  const i18n = window.onionI18n = {t, text, status, activate, bind, present, personalityLabels:{}, lookup:key => messages[key]};
  for (const el of document.querySelectorAll("[data-i18n-default]")) {
    bind(el, el.dataset.i18nDefault, {}, el.textContent);
  }
  const api = window.onionDesktopApp;
  async function init() {
    const locale = await api.SettingsActiveLanguage();
    if (revision && locale === document.documentElement.lang) return;
    await activate(locale);
  }
  if (api?.SettingsActiveLanguage) {
    i18n.ready = init().catch(error => console.warn("Language initialization failed", error));
    if (window.onionCardWindow) window.addEventListener("focus", () => void init().catch(console.warn));
  }
})();
