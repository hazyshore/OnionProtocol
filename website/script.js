const header = document.querySelector("[data-header]");
const scene = document.querySelector("[data-scene]");
const magicCanvas = document.querySelector("[data-magic-canvas]");
const revealItems = document.querySelectorAll(
  ".feature-card, .workflow-list li, .doc-links a, .download-note, .docs-list article"
);
const tiltItems = document.querySelectorAll(".feature-card, .workflow-list li, .doc-links a");
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function updateHeader() {
  if (!header) return;
  header.classList.toggle("is-scrolled", window.scrollY > 12);
}

window.addEventListener("scroll", updateHeader, { passive: true });
updateHeader();

if (scene) {
  window.addEventListener(
    "pointermove",
    (event) => {
      if (window.matchMedia("(max-width: 1080px)").matches) return;
      const x = (event.clientX / window.innerWidth - 0.5) * 22;
      const y = (event.clientY / window.innerHeight - 0.5) * 16;
      scene.style.setProperty("--mx", `${x}px`);
      scene.style.setProperty("--my", `${y}px`);
    },
    { passive: true }
  );
}

if ("IntersectionObserver" in window) {
  revealItems.forEach((item) => item.classList.add("reveal-item"));
  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        entry.target.classList.add("is-visible");
        observer.unobserve(entry.target);
      });
    },
    { rootMargin: "0px 0px -12% 0px", threshold: 0.12 }
  );
  revealItems.forEach((item) => observer.observe(item));
} else {
  revealItems.forEach((item) => item.classList.add("is-visible"));
}

if (!reduceMotion) {
  tiltItems.forEach((item) => {
    item.addEventListener("pointermove", (event) => {
      const rect = item.getBoundingClientRect();
      const px = (event.clientX - rect.left) / rect.width - 0.5;
      const py = (event.clientY - rect.top) / rect.height - 0.5;
      item.style.setProperty("--rx", `${(-py * 5).toFixed(2)}deg`);
      item.style.setProperty("--ry", `${(px * 6).toFixed(2)}deg`);
    });
    item.addEventListener("pointerleave", () => {
      item.style.setProperty("--rx", "0deg");
      item.style.setProperty("--ry", "0deg");
    });
  });
}

if (magicCanvas && !reduceMotion) {
  const ctx = magicCanvas.getContext("2d");
  const particles = [];
  const pointer = { x: -9999, y: -9999 };
  let width = 0;
  let height = 0;
  let rafId = 0;

  function resizeCanvas() {
    const rect = magicCanvas.getBoundingClientRect();
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    width = rect.width;
    height = rect.height;
    magicCanvas.width = Math.max(1, Math.floor(width * ratio));
    magicCanvas.height = Math.max(1, Math.floor(height * ratio));
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    const targetCount = width < 760 ? 34 : 68;
    particles.length = 0;
    for (let i = 0; i < targetCount; i += 1) {
      particles.push({
        x: Math.random() * width,
        y: Math.random() * height,
        vx: (Math.random() - 0.5) * 0.18,
        vy: (Math.random() - 0.5) * 0.18,
        size: 1 + Math.random() * 2.2,
        glow: 0.25 + Math.random() * 0.65,
      });
    }
  }

  function drawParticles() {
    ctx.clearRect(0, 0, width, height);
    particles.forEach((p, index) => {
      const dx = pointer.x - p.x;
      const dy = pointer.y - p.y;
      const dist = Math.hypot(dx, dy);
      if (dist < 160) {
        p.vx -= dx * 0.000008;
        p.vy -= dy * 0.000008;
      }
      p.x += p.vx;
      p.y += p.vy;
      p.vx *= 0.996;
      p.vy *= 0.996;
      if (p.x < -20) p.x = width + 20;
      if (p.x > width + 20) p.x = -20;
      if (p.y < -20) p.y = height + 20;
      if (p.y > height + 20) p.y = -20;

      for (let j = index + 1; j < particles.length; j += 1) {
        const other = particles[j];
        const lineDist = Math.hypot(other.x - p.x, other.y - p.y);
        if (lineDist > 118) continue;
        const alpha = (1 - lineDist / 118) * 0.23;
        ctx.strokeStyle = `rgba(144, 217, 238, ${alpha})`;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(p.x, p.y);
        ctx.lineTo(other.x, other.y);
        ctx.stroke();
      }

      const gradient = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, p.size * 7);
      gradient.addColorStop(0, `rgba(255, 255, 255, ${0.76 * p.glow})`);
      gradient.addColorStop(0.36, `rgba(255, 166, 218, ${0.28 * p.glow})`);
      gradient.addColorStop(1, "rgba(255, 255, 255, 0)");
      ctx.fillStyle = gradient;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.size * 7, 0, Math.PI * 2);
      ctx.fill();
    });
    rafId = requestAnimationFrame(drawParticles);
  }

  magicCanvas.closest(".hero")?.addEventListener(
    "pointermove",
    (event) => {
      const rect = magicCanvas.getBoundingClientRect();
      pointer.x = event.clientX - rect.left;
      pointer.y = event.clientY - rect.top;
    },
    { passive: true }
  );
  magicCanvas.closest(".hero")?.addEventListener("pointerleave", () => {
    pointer.x = -9999;
    pointer.y = -9999;
  });
  window.addEventListener("resize", resizeCanvas, { passive: true });
  resizeCanvas();
  rafId = requestAnimationFrame(drawParticles);
}
