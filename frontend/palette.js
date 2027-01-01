// Also loaded by detached windows, before the first stylesheet.
(() => {
  const roles = "accent-dark canvas surface ink muted paper sunken stage line control-line accent accent-hover accent-soft accent-line scroll-thumb on-accent".split(" ");
  const modes = ["light", "dark"];
  const hex = /^#[0-9a-f]{6}$/i;
  const exact = (obj, keys) => obj && typeof obj === "object" && !Array.isArray(obj)
    && Object.keys(obj).length === keys.length && keys.every(k => Object.hasOwn(obj, k));

  function valid(p) {
    return exact(p, ["format", "version", "name", ...modes]) && p.format === "onion-palette" && p.version === 1
      && typeof p.name === "string" && p.name.trim() && [...p.name].length <= 40 && !/[\x00-\x1f\x7f-\x9f]/.test(p.name)
      && modes.every(m => exact(p[m], roles) && roles.every(k => typeof p[m][k] === "string" && hex.test(p[m][k])));
  }
  const rgb = value => value.slice(1).match(/../g).map(v => parseInt(v, 16));
  function mix(a, b, t) {
    const target = rgb(b);
    return "#" + rgb(a).map((x, i) => Math.round(x + (target[i] - x) * t).toString(16).padStart(2, "0")).join("");
  }
  function luminance(value) {
    return rgb(value).reduce((sum, v, i) => {
      const x = v / 255;
      return sum + [.2126, .7152, .0722][i] * (x <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4);
    }, .05);
  }
  function ratio(a, b) {
    const r = luminance(a) / luminance(b);
    return Math.max(r, 1 / r);
  }
  function derive(p, mode) {
    const a = p["accent-dark"], dark = mode === "dark";
    p.accent = mix(a, dark ? "#000000" : "#ffffff", .14);
    p["accent-hover"] = mix(a, dark ? "#ffffff" : "#000000", .2);
    p["accent-soft"] = mix(p.surface, a, dark ? .16 : .105);
    p["accent-line"] = mix(p.surface, a, .4);
    p["on-accent"] = ratio(a, "#ffffff") >= ratio(a, "#101218") ? "#ffffff" : "#101218";
  }
  // Keep the pairs in sync with decodePalette. The editor can show invalid
  // combinations, but they cannot become the user's application theme.
  const pairs = [["ink","canvas"], ["ink","surface"], ["muted","surface"], ["muted","paper"],
    ["accent-dark","surface"], ["accent-dark","accent-soft"], ["on-accent","accent-dark"], ["on-accent","accent-hover"]];
  function contrast(colors) {
    return pairs.map(([a,b]) => ({a,b,value:ratio(colors[a],colors[b])})).sort((a,b) => a.value - b.value)[0];
  }
  const usable = p => valid(p) && modes.every(mode => contrast(p[mode]).value >= 4.5);
  function write(el, p) {
    for (const m of modes) for (const k of roles) {
      const key = "--" + m + "-" + k;
      if (p) el.style.setProperty(key, p[m][k]);
      else el.style.removeProperty(key);
    }
  }
  function parse(raw) {
    try {
      const p = JSON.parse(raw);
      if (usable(p)) return p;
    } catch { /* Ignore an unavailable local preset. */ }
    return null;
  }
  const root = document.documentElement;
  const initial = root.dataset.custom ? parse(root.dataset.custom) : null;
  if (initial) write(root, initial);
  delete root.dataset.custom;
  window.onionPalette = {roles, modes, hex, valid, usable, derive, contrast, write, parse, initial};
})();
