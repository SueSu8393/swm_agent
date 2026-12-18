/* 魔方幻影 · 品牌魔方：3D 线框立方体 + 卫星数据点 */
(() => {
  const canvas = document.getElementById("brand-cube");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const teal = [45, 212, 191];
  const cyan = [34, 211, 238];
  const violet = [167, 139, 250];
  const vertices = [
    [-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
    [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1],
  ];
  const edges = [
    [0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 7], [7, 4],
    [0, 4], [1, 5], [2, 6], [3, 7],
  ];
  const satellites = [[-1.9, 0.2, 0.4], [1.8, -0.5, 0.7], [0.5, 1.9, -0.4], [-0.4, -1.7, -0.8]];
  let width = 0;
  let height = 0;
  let dpr = 1;
  let raf = 0;
  let running = false;

  const resize = () => {
    const rect = canvas.getBoundingClientRect();
    width = Math.max(1, rect.width);
    height = Math.max(1, rect.height);
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (reduce) draw(1200);
  };

  const rotate = (point, ax, ay, az) => {
    let [x, y, z] = point;
    let cos = Math.cos(ay);
    let sin = Math.sin(ay);
    [x, z] = [x * cos + z * sin, -x * sin + z * cos];
    cos = Math.cos(ax);
    sin = Math.sin(ax);
    [y, z] = [y * cos - z * sin, y * sin + z * cos];
    cos = Math.cos(az);
    sin = Math.sin(az);
    [x, y] = [x * cos - y * sin, x * sin + y * cos];
    return { x, y, z };
  };

  const project = (point, angles, scale) => {
    const rotated = rotate(point, angles.ax, angles.ay, angles.az);
    const perspective = 4.6 / (4.6 + rotated.z);
    return {
      x: width / 2 + rotated.x * scale * perspective,
      y: height / 2 + rotated.y * scale * perspective,
      z: rotated.z,
    };
  };

  const draw = (now) => {
    ctx.clearRect(0, 0, width, height);
    const scale = Math.min(width, height) * 0.3;
    const time = now * 0.001;
    const angles = {
      ax: 0.48 + Math.sin(time * 0.55) * 0.18,
      ay: time * 0.52,
      az: Math.sin(time * 0.33) * 0.22,
    };
    const glow = ctx.createRadialGradient(width / 2, height / 2, 0, width / 2, height / 2, width * 0.55);
    glow.addColorStop(0, "rgba(34,211,238,0.16)");
    glow.addColorStop(1, "rgba(34,211,238,0)");
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, width, height);

    const projected = vertices.map((point) => project(point, angles, scale));
    const sats = satellites.map((point) => project(point, angles, scale));

    sats.forEach((sat) => {
      let nearest = projected[0];
      let best = Infinity;
      projected.forEach((point) => {
        const distance = (sat.x - point.x) ** 2 + (sat.y - point.y) ** 2;
        if (distance < best) {
          best = distance;
          nearest = point;
        }
      });
      ctx.strokeStyle = `rgba(103,232,249,${0.12 + ((sat.z + 2) / 4) * 0.18})`;
      ctx.lineWidth = 0.7;
      ctx.beginPath();
      ctx.moveTo(sat.x, sat.y);
      ctx.lineTo(nearest.x, nearest.y);
      ctx.stroke();
    });

    edges.forEach(([aIndex, bIndex], index) => {
      const a = projected[aIndex];
      const b = projected[bIndex];
      const depth = (a.z + b.z) / 2;
      const alpha = 0.32 + (1 - (depth + 1.8) / 3.6) * 0.58;
      const color = index % 3 === 0 ? cyan : teal;
      ctx.strokeStyle = `rgba(${color[0]},${color[1]},${color[2]},${alpha})`;
      ctx.lineWidth = depth < 0 ? 1.35 : 0.9;
      ctx.shadowBlur = 5;
      ctx.shadowColor = `rgba(34,211,238,${alpha * 0.75})`;
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.stroke();
    });
    ctx.shadowBlur = 0;

    projected.forEach((point, index) => {
      const pulse = 0.72 + Math.sin(time * 2.1 + index * 0.8) * 0.28;
      const color = index % 4 === 0 ? violet : cyan;
      const alpha = (0.45 + (1 - (point.z + 1.8) / 3.6) * 0.5) * pulse;
      ctx.fillStyle = `rgba(${color[0]},${color[1]},${color[2]},${alpha * 0.22})`;
      ctx.beginPath();
      ctx.arc(point.x, point.y, 3.6, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = `rgba(${color[0]},${color[1]},${color[2]},${alpha})`;
      ctx.beginPath();
      ctx.arc(point.x, point.y, 1.35, 0, Math.PI * 2);
      ctx.fill();
    });

    sats.forEach((point, index) => {
      const alpha = 0.3 + Math.sin(time * 1.6 + index) * 0.18;
      ctx.fillStyle = `rgba(103,232,249,${alpha})`;
      ctx.beginPath();
      ctx.arc(point.x, point.y, 1.05, 0, Math.PI * 2);
      ctx.fill();
    });
  };

  const tick = (now) => {
    if (!running) return;
    draw(now);
    raf = window.requestAnimationFrame(tick);
  };

  resize();
  if (!reduce) {
    running = true;
    raf = window.requestAnimationFrame(tick);
  }
  window.addEventListener("resize", () => {
    window.clearTimeout(resize._timer);
    resize._timer = window.setTimeout(resize, 120);
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      running = false;
      window.cancelAnimationFrame(raf);
    } else if (!reduce && !running) {
      running = true;
      raf = window.requestAnimationFrame(tick);
    }
  });
})();
