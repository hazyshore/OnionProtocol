(() => {
  const host = document.getElementById("wallpaper-host");
  const content = host.parentElement;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const easing = {linear:"linear", out_cubic:"cubic-bezier(.215,.61,.355,1)", in_out_cubic:"cubic-bezier(.645,.045,.355,1)"};
  const fit = {contain:"contain", "100% 100%":"fill", auto:"none", cover:"cover"};
  let request = 0;
  let current;
  let effects = [];
  let motionFrame = 0;
  let targetX = 0, targetY = 0, x = 0, y = 0, phase = 0, lastFrame = 0;

  function stopMotion() {
    cancelAnimationFrame(motionFrame);
    motionFrame = 0;
    lastFrame = 0;
  }

  function finishTransition() {
    for (const animation of effects) animation.cancel();
    effects = [];
    for (const layer of Array.from(host.children)) {
      if (layer !== current?.layer) layer.remove();
    }
  }

  function moveImage() {
    if (!current) return;
    const config = current.settings.motion;
    const zoom = !reduced.matches && config ? config.zoom : 1;
    current.image.style.transform = `translate(${x}px, ${y}px) scale(${zoom})`;
  }

  function queueMotion() {
    if (motionFrame || !current?.settings.motion || reduced.matches || document.hidden || effects.length) return;
    motionFrame = requestAnimationFrame(animateMotion);
  }

  function animateMotion(time) {
    motionFrame = 0;
    const config = current?.settings.motion;
    if (!config || reduced.matches || document.hidden || effects.length) return;
    const dt = lastFrame ? Math.min((time - lastFrame) / 1000, .06) : .016;
    lastFrame = time;
    if (config.type === "slow_drift") {
      phase += dt * config.speed;
      targetX = Math.sin(phase) * config.amount;
      targetY = Math.cos(phase * .7) * config.amount;
    }
    const speed = 1 - Math.pow(1 - config.smooth, dt / .016);
    x += (targetX - x) * speed;
    y += (targetY - y) * speed;
    moveImage();
    if (config.type === "slow_drift" || Math.hypot(targetX - x, targetY - y) > .1) queueMotion();
    else lastFrame = 0;
  }

  function direction(config) {
    const distance = config.distance;
    switch (config.direction) {
      case "from_left": case "to_right": return [-distance, 0];
      case "from_top": case "to_bottom": return [0, -distance];
      case "from_bottom": case "to_top": return [0, distance];
      default: return [distance, 0];
    }
  }

  function show(settings, image) {
    stopMotion();
    finishTransition();
    const previous = current;
    const layer = document.createElement("div");
    const tint = document.createElement("span");
    layer.className = "wallpaper-layer";
    tint.className = "wallpaper-tint";
    tint.style.backgroundColor = settings.tint;
    image.style.objectFit = fit[settings.fit] || "cover";
    layer.append(image, tint);
    host.append(layer);
    current = {layer, image, settings};
    content.classList.add("has-wallpaper-layer");
    x = y = targetX = targetY = phase = 0;
    moveImage();

    const config = settings.transition || {type:"crossfade", durationMs:280, easing:"out_cubic"};
    if (!previous || reduced.matches) {
      previous?.layer.remove();
      queueMotion();
      return;
    }
    const [dx, dy] = config.type === "slide_fade" ? direction(config) : [0, 0];
    const zoom = config.type === "zoom_fade" ? 1.04 : 1;
    const transform = (a, b, scale) => `translate(${a}px, ${b}px) scale(${scale})`;
    const timing = {duration:config.durationMs, easing:easing[config.easing] || easing.out_cubic, fill:"both"};
    effects = [
      previous.layer.animate([{opacity:1, transform:transform(0, 0, 1)}, {opacity:0, transform:transform(-dx * .6, -dy * .6, zoom)}], timing),
      layer.animate([{opacity:0, transform:transform(dx, dy, zoom)}, {opacity:1, transform:transform(0, 0, 1)}], timing)
    ];
    const transition = effects;
    void Promise.allSettled(effects.map(animation => animation.finished)).then(() => {
      if (effects !== transition) return;
      finishTransition();
      queueMotion();
    });
  }

  async function setWallpaper(settings) {
    const id = ++request;
    if (!settings.url) {
      stopMotion();
      current = undefined;
      finishTransition();
      content.classList.remove("has-wallpaper-layer");
      return;
    }
    if (settings.url === current?.settings.url) return;
    const image = new Image();
    image.alt = "";
    image.src = settings.url;
    try {
      await image.decode();
    } catch {
      if (id === request) {
        stopMotion();
        current = undefined;
        finishTransition();
        content.classList.remove("has-wallpaper-layer");
      }
      return;
    }
    if (id === request) show(settings, image);
  }

  content.addEventListener("pointermove", event => {
    const config = current?.settings.motion;
    if (config?.type !== "mouse_parallax" || reduced.matches) return;
    const rect = host.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    targetX = ((event.clientX - rect.x) / rect.width - .5) * config.amount;
    targetY = ((event.clientY - rect.y) / rect.height - .5) * config.amount;
    queueMotion();
  }, {passive:true});
  content.addEventListener("pointerleave", () => {
    if (current?.settings.motion?.type === "mouse_parallax") {
      targetX = targetY = 0;
      queueMotion();
    }
  });
  reduced.addEventListener("change", () => {
    stopMotion();
    finishTransition();
    x = y = targetX = targetY = 0;
    moveImage();
    queueMotion();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stopMotion();
    else queueMotion();
  });
  window.onionSetWallpaper = setWallpaper;
})();
