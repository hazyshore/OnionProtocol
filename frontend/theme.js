(() => {
  const root = document.documentElement, {dataset} = root;
  const motion = window.onionThemeMotion;
  const get = id => document.getElementById(id);
  const group = get("settings-themes"), palettes = get("settings-palettes");
  const fallback = get("settings-theme-fallback"), error = get("settings-theme-error");
  const api = window.onionDesktopApp, colors = window.onionPalette;
  const preview = !dataset.appearance && !api?.SettingsSetAppearance && !window.onionCardWindow;
  const modeKey = "onion.preview.appearance", paletteKey = "onion.preview.palette";
  const libraryKey = "onion.preview.customPalettes";
  const builtin = [...palettes.querySelectorAll("input")];
  const choices = [...group.querySelectorAll("input")];
  const library = new Map();
  let saved = {
    appearance: dataset.appearance || "light",
    palette: dataset.palette || "glacier",
    applied: (dataset.material === "glass" ? "glass-" : "") + (dataset.theme || "light")
  };
  if (colors.initial) library.set(saved.palette, colors.initial);

  function loadLibrary(items) {
    for (const [id, doc] of Object.entries(items || {})) {
      if (/^custom-[a-z0-9-]+$/i.test(id) && colors.usable(doc)) library.set(id, doc);
    }
  }
  if (preview) {
    dataset.preview = "";
    try {
      loadLibrary(JSON.parse(localStorage.getItem(libraryKey)));
      const appearance = localStorage.getItem(modeKey), palette = localStorage.getItem(paletteKey);
      if (choices.some(el => el.value === appearance)) saved.appearance = saved.applied = appearance;
      if (builtin.some(el => el.value === palette) || library.has(palette)) saved.palette = palette;
    } catch { /* Preview storage may be disabled. */ }
  }

  function showLibrary() {
    for (const label of palettes.querySelectorAll("[data-custom-choice]")) label.remove();
    for (const [id, doc] of library) {
      const label = document.createElement("label"), radio = document.createElement("input");
      label.className = "palette-choice";
      label.dataset.customChoice = "";
      radio.type = "radio";
      radio.name = "palette";
      radio.value = id;
      radio.style.setProperty("--light-accent", doc.light["accent-dark"]);
      radio.style.setProperty("--dark-accent-dark", doc.dark["accent-dark"]);
      const name = document.createElement("span");
      name.dataset.onionLiteral = "";
      name.textContent = doc.name;
      name.title = doc.name;
      label.append(radio, name);
      palettes.append(label);
    }
  }
  function render() {
    const {appearance, palette, applied} = saved;
    dataset.appearance = appearance;
    dataset.palette = palette;
    dataset.theme = applied.endsWith("dark") ? "dark" : "light";
    dataset.material = applied.startsWith("glass-") ? "glass" : "solid";
    colors.write(root, library.get(palette));
    for (const radio of choices) radio.checked = radio.value === appearance;
    for (const radio of palettes.querySelectorAll("input")) radio.checked = radio.value === palette;
    fallback.hidden = appearance === applied;
    get("palette-edit").hidden = get("palette-delete").hidden = !library.has(palette);
    window.dispatchEvent(new Event("onion:theme"));
  }
  showLibrary();
  render();
  window.runtime?.EventsOn?.("onion:appearance", (appearance, applied, palette, raw) => {
    const custom = raw && colors.parse(raw);
    if (custom) library.set(palette, custom);
    saved = {appearance, applied, palette};
    motion.swap(applied, render);
  });
  if (window.onionCardWindow) return;

  let revision = 0, pending = Promise.resolve();
  if (api?.SettingsPalettes) {
    pending = api.SettingsPalettes().then(items => {
      loadLibrary(items);
      showLibrary();
      if (!revision) render();
    }).catch(() => { get("palette-load-error").hidden = false; });
  }
  function persistPreview() {
    try {
      localStorage.setItem(libraryKey, JSON.stringify(Object.fromEntries(library)));
      localStorage.setItem(modeKey, saved.appearance);
      localStorage.setItem(paletteKey, saved.palette);
    } catch { /* Session only in a standalone preview. */ }
  }

  // Serialize mode, palette and library writes. A queued selection includes both axes.
  function select(appearance, palette) {
    const id = ++revision;
    error.hidden = true;
    get("palette-notice").hidden = true;
    pending = pending.then(async () => {
      if (id !== revision) return;
      try {
        const applied = preview ? appearance : await api.SettingsSetAppearance(appearance, palette);
        saved = {appearance, palette, applied};
        if (preview) persistPreview();
      } catch {
        if (id === revision) error.hidden = false;
      }
      if (id !== revision) return;
      if (!error.hidden) return render();
      await motion.swap(saved.applied, () => {
        if (id === revision) render();
      });
    });
  }
  function change(event) {
    const control = event.target;
    if (control.name === "appearance") motion.choose(control, saved.appearance);
    select(group.querySelector("input:checked").value, palettes.querySelector("input:checked").value);
  }
  group.addEventListener("change", change);
  palettes.addEventListener("change", change);
  get("palette-reset").onclick = () => select("light", "glacier");

  function documentFor(id) {
    if (library.has(id)) return structuredClone(library.get(id));
    const input = builtin.find(el => el.value === id);
    const style = getComputedStyle(input);
    const doc = {format:"onion-palette", version:1, name:input.nextElementSibling.textContent};
    for (const mode of colors.modes) {
      doc[mode] = Object.fromEntries(colors.roles.map(key =>
        [key, style.getPropertyValue("--" + mode + "-" + key).trim()]));
    }
    return doc;
  }
  function commit(task) {
    const job = pending.then(async () => {
      await task();
      if (preview) persistPreview();
      motion.library(palettes, () => {
        showLibrary();
        error.hidden = true;
        motion.blend(render);
      });
    });
    pending = job.catch(() => {});
    return job;
  }
  window.onionThemes = {
    preview, documentFor, idle: () => pending, current: () => saved.palette,
    entries: () => [...builtin.map(el => [el.value, el.nextElementSibling.textContent]),
      ...Array.from(library, ([id, doc]) => [id, doc.name])],
    save: (id, doc) => commit(async () => {
      const key = preview ? id || "custom-" + crypto.randomUUID()
        : await api.SettingsSavePalette(id, JSON.stringify(doc));
      library.set(key, structuredClone(doc));
      saved.palette = key;
    }),
    remove: id => commit(async () => {
      if (!preview) await api.SettingsDeletePalette(id);
      library.delete(id);
      if (saved.palette === id) saved.palette = "glacier";
    })
  };
})();
