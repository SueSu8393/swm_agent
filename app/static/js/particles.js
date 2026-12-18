/* 魔方幻影 · 粒子网络背景（Canvas 2D，轻量、尊重 reduced-motion） */
(() => {
  const canvas = document.getElementById("bg-particles");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const colors = ["34,211,238", "45,212,191", "167,139,250"];
  let width = 0;
  let height = 0;
  let dpr = 1;
  let particles = [];
  let raf = 0;
  let running = false;
  const mouse = { x: -999, y: -999, active: false };

  const resize = () => {
    width = window.innerWidth;
    height = window.innerHeight;
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const count = Math.min(110, Math.max(38, Math.round((width * height) / 24000)));
    particles = Array.from({ length: count }, () => ({
      x: Math.random() * width,
      y: Math.random() * height,
      vx: (Math.random() - 0.5) * 0.18,
      vy: (Math.random() - 0.5) * 0.18,
      r: 0.6 + Math.random() * 1.3,
      color: colors[Math.floor(Math.random() * colors.length)],
    }));
  };

  const draw = (time) => {
    ctx.clearRect(0, 0, width, height);
    const linkDistance = width < 760 ? 100 : 150;
    for (let i = 0; i < particles.length; i += 1) {
      const p = particles[i];
      if (!reduce) {
        p.x += p.vx;
        p.y += p.vy;
        if (p.x < -20) p.x = width + 20;
        if (p.x > width + 20) p.x = -20;
        if (p.y < -20) p.y = height + 20;
        if (p.y > height + 20) p.y = -20;
      }
      for (let j = i + 1; j < particles.length; j += 1) {
        const q = particles[j];
        const dx = p.x - q.x;
        const dy = p.y - q.y;
        const dist = Math.hypot(dx, dy);
        if (dist < linkDistance) {
          const alpha = (1 - dist / linkDistance) * 0.13;
          ctx.strokeStyle = `rgba(103,232,249,${alpha})`;
          ctx.lineWidth = 0.5;
          ctx.beginPath();
          ctx.moveTo(p.x, p.y);
          ctx.lineTo(q.x, q.y);
          ctx.stroke();
        }
      }
      if (mouse.active) {
        const dx = p.x - mouse.x;
        const dy = p.y - mouse.y;
        const dist = Math.hypot(dx, dy);
        if (dist < 160) {
          ctx.strokeStyle = `rgba(34,211,238,${(1 - dist / 160) * 0.22})`;
          ctx.lineWidth = 0.6;
          ctx.beginPath();
          ctx.moveTo(p.x, p.y);
          ctx.lineTo(mouse.x, mouse.y);
          ctx.stroke();
        }
      }
      const pulse = 0.5 + Math.sin(time * 0.0012 + i) * 0.2;
      ctx.fillStyle = `rgba(${p.color},${pulse})`;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fill();
    }
  };

  const tick = (time) => {
    if (!running) return;
    draw(time);
    raf = window.requestAnimationFrame(tick);
  };

  const start = () => {
    if (running || reduce) return;
    running = true;
    raf = window.requestAnimationFrame(tick);
  };
  const stop = () => {
    running = false;
    window.cancelAnimationFrame(raf);
  };

  resize();
  draw(0);
  start();

  window.addEventListener("resize", () => {
    window.clearTimeout(resize._timer);
    resize._timer = window.setTimeout(() => {
      resize();
      draw(0);
    }, 160);
  });
  window.addEventListener("mousemove", (event) => {
    mouse.x = event.clientX;
    mouse.y = event.clientY;
    mouse.active = true;
  });
  window.addEventListener("mouseleave", () => {
    mouse.active = false;
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
    else start();
  });
})();
