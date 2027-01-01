// Theme changes animate the two window snapshots. Never walk the card grid or
// animate every element on every frame. The palette editor uses local effects.
(() => {
  const root = document.documentElement;
  const ease = "cubic-bezier(.2,.75,.25,1)";
  let active, blendTimer, snapshotsFailed = false;

  function interrupt() {
    active?.skipTransition();
  }
  document.addEventListener("pointerdown", interrupt, true);
  document.addEventListener("keydown", interrupt, true);
  window.addEventListener("onion:page", interrupt);
  window.addEventListener("resize", interrupt);
  window.addEventListener("wheel", interrupt, {passive:true});

  function blend(update) {
    clearTimeout(blendTimer);
    root.dataset.themeBlend = "";
    update();
    blendTimer = setTimeout(() => delete root.dataset.themeBlend, 310);
  }

  function swap(applied, update) {
    interrupt();
    if (document.hidden) return update();
    if (snapshotsFailed || !document.startViewTransition || document.querySelector("dialog[open]")) {
      return blend(update);
    }

    delete root.dataset.themeBlend;
    const glass = applied.startsWith("glass-");
    root.dataset.themeMotion = glass !== (root.dataset.material === "glass") ? "material" : "palette";
    let transition;
    try {
      transition = document.startViewTransition(update);
    } catch {
      delete root.dataset.themeMotion;
      return blend(update);
    }
    active = transition;
    // Chromium still runs the DOM update when a snapshot is skipped.
    transition.ready.catch(error => {
      // A user interruption is expected. A failed capture should fall back
      // to the local color transition on subsequent switches in this window.
      if (error.name !== "AbortError") snapshotsFailed = true;
    });
    const finish = () => {
      if (transition !== active) return;
      active = null;
      delete root.dataset.themeMotion;
    };
    transition.finished.then(finish, finish);
    return transition.updateCallbackDone;
  }

  // Both the settings page and editor use the same four browser miniatures.
  function choose(input, previous) {
    const card = input.closest(".theme-choice");
    const before = [...card.parentElement.querySelectorAll("input")].find(el => el.value === previous);
    const old = before?.nextElementSibling;
    const mini = input.nextElementSibling;
    if (!old || old === mini || !mini.animate) return;
    const dx = old.offsetLeft - mini.offsetLeft, dy = old.offsetTop - mini.offsetTop;
    card.style.setProperty("--choice-x", dx + "px");
    card.style.setProperty("--choice-y", dy + "px");
    mini.animate([{transform:"scale(.97)"},{transform:"scale(1.018)",offset:.55},{transform:"none"}],
      {duration:270,easing:ease});
  }

  function library(grid, update) {
    const rects = new Map();
    const labels = [...grid.querySelectorAll("[data-custom-choice]")];
    if (document.hidden || !grid.offsetWidth || !grid.animate) return update();
    for (const label of labels) rects.set(label.querySelector("input").value, label.getBoundingClientRect());
    update();
    const bounds = grid.getBoundingClientRect();
    for (const label of grid.querySelectorAll("[data-custom-choice]")) {
      const id = label.querySelector("input").value;
      const old = rects.get(id);
      rects.delete(id);
      if (!old) {
        label.animate([{opacity:0,transform:"scale(.88)"},{opacity:1,transform:"scale(1.025)",offset:.7},{opacity:1,transform:"none"}],
          {delay:90, duration:260, easing:ease, fill:"backwards"});
        continue;
      }
      const box = label.getBoundingClientRect();
      const dx = old.left-box.left, dy = old.top-box.top;
      if (dx || dy) label.animate([{transform:"translate("+dx+"px,"+dy+"px)"},{transform:"none"}],
        {delay:85, duration:235, easing:ease, fill:"backwards"});
    }
    for (const [id,box] of rects) {
      const ghost = labels.find(el => el.querySelector("input").value === id);
      ghost.removeAttribute("data-custom-choice");
      ghost.querySelector("input").removeAttribute("name");
      ghost.inert = true;
      Object.assign(ghost.style, {position:"absolute",left:box.left-bounds.left+"px",top:box.top-bounds.top+"px",
        width:box.width+"px",height:box.height+"px",pointerEvents:"none"});
      grid.append(ghost);
      const animation = ghost.animate([{opacity:1,transform:"none"},{opacity:0,transform:"scale(.87)"}],
        {duration:150, easing:"ease-out",fill:"forwards"});
      animation.finished.then(() => ghost.remove(), () => ghost.remove());
    }
  }
  window.onionThemeMotion = {swap, blend, choose, library};
})();
