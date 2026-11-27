(() => {
  const uiAttributes = ["title", "aria-label", "placeholder", "alt"];
  const literalData = "script, style, template, pre, code, [data-onion-literal], .rb-folder-name, .rb-tile-name, #detail-name, #detail-fields dd";
  const chinese = /[\u3400-\u9fff]/u;
  const escape = value => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const clean = value => value.trim().replace(/\s+/gu, " ");
  const token = /\{v(\d+)\}/g;

  function templateMatcher(source, target) {
    const matches = [...source.matchAll(token)];
    if (!matches.length) return null;
    let cursor = 0;
    let pattern = "^";
    for (const match of matches) {
      pattern += escape(source.slice(cursor, match.index)).replace(/ /g, "\\s+") + "(.+?)";
      cursor = match.index + match[0].length;
    }
    pattern += escape(source.slice(cursor)).replace(/ /g, "\\s+") + "$";
    return {regex:new RegExp(pattern, "su"), keys:matches.map(match => match[1]), target};
  }

  function localizeCatalog(messages) {
    const templates = Object.entries(messages)
      .filter(([source]) => /\{v\d+\}/u.test(source))
      .sort(([a], [b]) => b.replace(token, "").length - a.replace(token, "").length)
      .map(([source, target]) => templateMatcher(source, target)).filter(Boolean);
    const memo = new Map();
    const renderedText = new WeakMap();
    const renderedAttributes = new WeakMap();

    function translate(value) {
      if (!value || !chinese.test(value)) return value;
      const trimmed = value.trim();
      if (memo.has(value)) return memo.get(value);
      let result = messages[clean(trimmed)];
      if (result == null && trimmed.length <= 1400) {
        for (const {regex, keys, target} of templates) {
          const match = regex.exec(trimmed);
          if (!match) continue;
          result = target.replace(token, (_token, key) => match[keys.indexOf(key) + 1]);
          break;
        }
      }
      const localized = result == null ? value : value.replace(trimmed, () => result);
      if (memo.size > 1400) memo.clear();
      memo.set(value, localized);
      return localized;
    }

    function updateText(node) {
      if (!node.parentElement || node.parentElement.closest(literalData + ",textarea")) return;
      if (renderedText.get(node) === node.nodeValue) return;
      const result = translate(node.nodeValue);
      if (result !== node.nodeValue) {
        renderedText.set(node, result);
        node.nodeValue = result;
      }
    }
    function updateAttribute(element, attribute) {
      if (element.closest(literalData)) return;
      const value = element.getAttribute(attribute);
      if (!value) return;
      let rendered = renderedAttributes.get(element);
      if (rendered?.[attribute] === value) return;
      const result = translate(value);
      if (result !== value) {
        if (!rendered) renderedAttributes.set(element, rendered = {});
        rendered[attribute] = result;
        element.setAttribute(attribute, result);
      }
    }
    function updateTree(root) {
      if (root.nodeType === Node.TEXT_NODE) {
        updateText(root);
        return;
      }
      if (root.nodeType !== Node.ELEMENT_NODE || root.closest(literalData)) return;
      for (const attribute of uiAttributes) updateAttribute(root, attribute);
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, node =>
        node.nodeType === Node.ELEMENT_NODE && node.matches(literalData) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        if (node.nodeType === Node.TEXT_NODE) updateText(node);
        else for (const attribute of uiAttributes) updateAttribute(node, attribute);
      }
    }
    updateTree(document.body);
    updateTree(document.querySelector("title"));
    const observer = new MutationObserver(records => {
      for (const record of records) {
        if (record.type === "attributes") updateAttribute(record.target, record.attributeName);
        else if (record.type === "characterData") updateText(record.target);
        else for (const node of record.addedNodes) updateTree(node);
      }
    });
    observer.observe(document.body, {subtree:true, childList:true, characterData:true, attributes:true, attributeFilter:uiAttributes});
    window.onionModuleText = translate;
  }

  void Promise.resolve(window.onionSettingsLocaleReady).then(async () => {
    const locale = document.documentElement.lang;
    if (!locale || locale === "zh-CN") return;
    const response = await fetch("module-locales.json");
    if (!response.ok) return;
    const messages = (await response.json())[locale];
    if (messages) localizeCatalog(messages);
  }).catch(() => {});
})();
