/* 魔方幻影 · 力导向本体图谱（Canvas 2D，无第三方依赖） */
(() => {
  const Phantom = (window.Phantom = window.Phantom || {});
  const COLORS = {
    class: "#22d3ee",
    individual: "#a78bfa",
    subclass: "rgba(45,212,191,.55)",
    object: "rgba(34,211,238,.34)",
    instance: "rgba(167,139,250,.42)",
    text: "#b9cde3",
    faint: "#5b718c",
    selected: "#fbbf24",
  };

  class OntologyGraph {
    constructor(canvas, options = {}) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.options = options;
      this.nodes = [];
      this.edges = [];
      this.byId = new Map();
      this.selected = null;
      this.hover = null;
      this.scale = 1;
      this.tx = 0;
      this.ty = 0;
      this.dpr = Math.min(window.devicePixelRatio || 1, 2);
      this.drag = null;
      this.panning = null;
      this.moved = false;
      this.reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      this.bind();
      this.resize();
    }

    resize() {
      const rect = this.canvas.getBoundingClientRect();
      this.width = Math.max(1, rect.width);
      this.height = Math.max(1, rect.height);
      this.dpr = Math.min(window.devicePixelRatio || 1, 2);
      this.canvas.width = Math.round(this.width * this.dpr);
      this.canvas.height = Math.round(this.height * this.dpr);
      this.ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      this.draw();
    }

    setData(payload) {
      this.meta = payload.meta || {};
      const old = new Map(this.nodes.map((node) => [node.id, node]));
      this.nodes = (payload.nodes || []).map((node, index) => {
        const previous = old.get(node.id);
        return {
          ...node,
          x: previous ? previous.x : Math.cos((index / Math.max(1, payload.nodes.length)) * Math.PI * 2) * 220,
          y: previous ? previous.y : Math.sin((index / Math.max(1, payload.nodes.length)) * Math.PI * 2) * 180,
          vx: 0,
          vy: 0,
          fx: null,
          fy: null,
          radius:
            node.kind === "individual"
              ? 4.2
              : Math.min(18, 7 + Math.log10((node.instance_count || 0) + 1) * 4 + Math.min(6, (node.degree || 0) * 0.4)),
        };
      });
      this.byId = new Map(this.nodes.map((node) => [node.id, node]));
      this.labelIds = new Set(
        this.nodes
          .filter((node) => node.kind === "class")
          .sort((a, b) => (b.degree || 0) - (a.degree || 0) || String(a.label).localeCompare(String(b.label)))
          .slice(0, 28)
          .map((node) => node.id),
      );
      this.edges = (payload.edges || [])
        .map((edge) => ({
          ...edge,
          sourceNode: this.byId.get(edge.source),
          targetNode: this.byId.get(edge.target),
        }))
        .filter((edge) => edge.sourceNode && edge.targetNode);
      this.selected = null;
      this.hover = null;
      this.layout(220);
      this.fit();
    }

    neighborSet(id) {
      const set = new Set([id]);
      this.edges.forEach((edge) => {
        if (edge.source === id) set.add(edge.target);
        if (edge.target === id) set.add(edge.source);
      });
      return set;
    }

    layout(iterations) {
      const nodes = this.nodes;
      if (!nodes.length) return;
      for (let iteration = 0; iteration < iterations; iteration += 1) {
        const alpha = 1 - iteration / iterations;
        for (let i = 0; i < nodes.length; i += 1) {
          const a = nodes[i];
          for (let j = i + 1; j < nodes.length; j += 1) {
            const b = nodes[j];
            let dx = a.x - b.x;
            let dy = a.y - b.y;
            let dist = Math.hypot(dx, dy) || 0.01;
            const minDist = a.radius + b.radius + 10;
            if (dist < minDist) {
              const push = ((minDist - dist) / dist) * 0.5;
              dx *= push;
              dy *= push;
              a.x += dx;
              a.y += dy;
              b.x -= dx;
              b.y -= dy;
              dist = minDist;
            }
            const force = (950 / (dist * dist)) * alpha;
            const fx = (dx / dist) * force;
            const fy = (dy / dist) * force;
            a.vx += fx;
            a.vy += fy;
            b.vx -= fx;
            b.vy -= fy;
          }
        }
        this.edges.forEach((edge) => {
          const a = edge.sourceNode;
          const b = edge.targetNode;
          const dx = b.x - a.x;
          const dy = b.y - a.y;
          const dist = Math.hypot(dx, dy) || 0.01;
          const desired = edge.kind === "instance" ? 42 : 72;
          const force = (dist - desired) * 0.014 * alpha;
          const fx = (dx / dist) * force;
          const fy = (dy / dist) * force;
          a.vx += fx;
          a.vy += fy;
          b.vx -= fx;
          b.vy -= fy;
        });
        nodes.forEach((node) => {
          node.vx -= node.x * 0.004 * alpha;
          node.vy -= node.y * 0.004 * alpha;
          node.x += node.vx;
          node.y += node.vy;
          node.vx *= 0.7;
          node.vy *= 0.7;
        });
      }
    }

    fit() {
      if (!this.nodes.length) {
        this.scale = 1;
        this.tx = this.width / 2;
        this.ty = this.height / 2;
        this.draw();
        return;
      }
      let minX = Infinity;
      let maxX = -Infinity;
      let minY = Infinity;
      let maxY = -Infinity;
      this.nodes.forEach((node) => {
        minX = Math.min(minX, node.x - 60);
        maxX = Math.max(maxX, node.x + 60);
        minY = Math.min(minY, node.y - 26);
        maxY = Math.max(maxY, node.y + 26);
      });
      const spanX = Math.max(1, maxX - minX);
      const spanY = Math.max(1, maxY - minY);
      this.scale = Math.min(this.width / spanX, this.height / spanY, 1.25);
      this.scale = Math.max(0.25, this.scale);
      this.tx = this.width / 2 - ((minX + maxX) / 2) * this.scale;
      this.ty = this.height / 2 - ((minY + maxY) / 2) * this.scale;
      this.draw();
    }

    toWorld(screenX, screenY) {
      return { x: (screenX - this.tx) / this.scale, y: (screenY - this.ty) / this.scale };
    }

    hitTest(screenX, screenY) {
      const world = this.toWorld(screenX, screenY);
      let best = null;
      let bestDist = Infinity;
      this.nodes.forEach((node) => {
        const distance = Math.hypot(node.x - world.x, node.y - world.y);
        if (distance < node.radius + 7 && distance < bestDist) {
          best = node;
          bestDist = distance;
        }
      });
      return best;
    }

    focus(iri) {
      this.selected = this.byId.get(iri) || null;
      if (this.selected) {
        this.tx = this.width / 2 - this.selected.x * this.scale;
        this.ty = this.height / 2 - this.selected.y * this.scale;
      }
      this.draw();
    }

    zoomBy(factor) {
      const cx = this.width / 2;
      const cy = this.height / 2;
      const world = this.toWorld(cx, cy);
      this.scale = Math.max(0.2, Math.min(3.2, this.scale * factor));
      this.tx = cx - world.x * this.scale;
      this.ty = cy - world.y * this.scale;
      this.draw();
    }

    zoomIn() {
      this.zoomBy(1.25);
    }

    zoomOut() {
      this.zoomBy(0.8);
    }

    setSelected(iri) {
      this.selected = this.byId.get(iri) || null;
      this.draw();
    }

    draw() {
      const ctx = this.ctx;
      if (!ctx) return;
      ctx.clearRect(0, 0, this.width, this.height);
      ctx.save();
      ctx.translate(this.tx, this.ty);
      ctx.scale(this.scale, this.scale);

      const hoverSet = this.hover ? this.neighborSet(this.hover.id) : null;
      const selectedSet = this.selected ? this.neighborSet(this.selected.id) : null;

      this.edges.forEach((edge) => {
        const a = edge.sourceNode;
        const b = edge.targetNode;
        let alpha = 1;
        if (selectedSet) alpha = selectedSet.has(edge.source) && selectedSet.has(edge.target) ? 1 : 0.12;
        else if (hoverSet) alpha = hoverSet.has(edge.source) && hoverSet.has(edge.target) ? 1 : 0.16;
        ctx.globalAlpha = alpha;
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        if (edge.kind === "subclass") {
          ctx.strokeStyle = COLORS.subclass;
          ctx.lineWidth = 1.15;
          ctx.setLineDash([]);
        } else if (edge.kind === "instance") {
          ctx.strokeStyle = COLORS.instance;
          ctx.lineWidth = 0.8;
          ctx.setLineDash([1.5, 3]);
        } else if (edge.kind === "object") {
          ctx.strokeStyle = COLORS.object;
          ctx.lineWidth = 1;
          ctx.setLineDash([5, 4]);
        } else {
          ctx.strokeStyle = "rgba(96,165,250,.3)";
          ctx.lineWidth = 0.8;
          ctx.setLineDash([2, 3]);
        }
        ctx.stroke();
        ctx.setLineDash([]);
        if (
          (selectedSet || hoverSet) &&
          this.scale > 0.85 &&
          edge.kind !== "instance" &&
          (selectedSet
            ? selectedSet.has(edge.source) && selectedSet.has(edge.target)
            : hoverSet.has(edge.source) && hoverSet.has(edge.target))
        ) {
          ctx.globalAlpha = alpha * 0.75;
          ctx.fillStyle = COLORS.faint;
          ctx.font = '8px "Cascadia Code", Consolas, monospace';
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          const midX = (a.x + b.x) / 2;
          const midY = (a.y + b.y) / 2 - 3;
          const label = edge.label || "";
          if (label.length < 22) ctx.fillText(label, midX, midY);
        }
      });

      this.nodes.forEach((node) => {
        const active =
          !selectedSet && !hoverSet
            ? true
            : (selectedSet && selectedSet.has(node.id)) || (hoverSet && hoverSet.has(node.id));
        const isSelected = this.selected && this.selected.id === node.id;
        const isHover = this.hover && this.hover.id === node.id;
        ctx.globalAlpha = active ? 1 : 0.3;
        const color = isSelected ? COLORS.selected : node.kind === "individual" ? COLORS.individual : COLORS.class;
        ctx.shadowBlur = isSelected || isHover ? 18 : 9;
        ctx.shadowColor = color;
        ctx.fillStyle = color;
        ctx.strokeStyle = "rgba(3,10,19,.9)";
        ctx.lineWidth = 1.2;
        if (node.kind === "individual") {
          ctx.beginPath();
          const r = node.radius + (isHover ? 1.2 : 0);
          ctx.moveTo(node.x, node.y - r);
          ctx.lineTo(node.x + r, node.y);
          ctx.lineTo(node.x, node.y + r);
          ctx.lineTo(node.x - r, node.y);
          ctx.closePath();
          ctx.fill();
          ctx.stroke();
        } else {
          ctx.beginPath();
          ctx.arc(node.x, node.y, node.radius + (isHover ? 1.5 : 0), 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
          ctx.globalAlpha = active ? 0.18 : 0.04;
          ctx.beginPath();
          ctx.arc(node.x, node.y, node.radius + 5, 0, Math.PI * 2);
          ctx.fill();
          ctx.globalAlpha = active ? 1 : 0.18;
        }
        ctx.shadowBlur = 0;
        const showLabel =
          node.kind === "class" &&
          (this.nodes.length <= 80 || this.labelIds.has(node.id) || isSelected || isHover);
        if (showLabel) {
          ctx.globalAlpha = active ? 1 : 0.25;
          const labelSize = Math.round(Math.min(16, Math.max(10, 10 / Math.max(this.scale, 0.42))));
          ctx.fillStyle = isSelected ? "#fde68a" : COLORS.text;
          ctx.font = `${isSelected ? "600 " : ""}${isSelected ? labelSize + 1 : labelSize}px "Segoe UI", "Microsoft YaHei", sans-serif`;
          ctx.textAlign = "center";
          ctx.textBaseline = "top";
          const text = node.label || node.local_name || "";
          ctx.fillText(text.length > 16 ? `${text.slice(0, 15)}…` : text, node.x, node.y + node.radius + 4);
        }
      });

      ctx.restore();
      ctx.globalAlpha = 1;
    }

    bind() {
      const canvas = this.canvas;
      canvas.addEventListener("mousedown", (event) => {
        const rect = canvas.getBoundingClientRect();
        const x = event.clientX - rect.left;
        const y = event.clientY - rect.top;
        const node = this.hitTest(x, y);
        this.moved = false;
        if (node) {
          this.drag = node;
          this.hover = node;
        } else {
          this.panning = { x, y, tx: this.tx, ty: this.ty };
        }
        canvas.classList.add("is-dragging");
      });

      window.addEventListener("mousemove", (event) => {
        const rect = canvas.getBoundingClientRect();
        const x = event.clientX - rect.left;
        const y = event.clientY - rect.top;
        if (this.drag) {
          const world = this.toWorld(x, y);
          this.drag.x = world.x;
          this.drag.y = world.y;
          this.moved = true;
          this.layout(6);
          this.draw();
          return;
        }
        if (this.panning) {
          this.tx = this.panning.tx + (x - this.panning.x);
          this.ty = this.panning.ty + (y - this.panning.y);
          this.moved = true;
          this.draw();
          return;
        }
        if (x < 0 || y < 0 || x > this.width || y > this.height) {
          if (this.hover) {
            this.hover = null;
            this.draw();
          }
          return;
        }
        const node = this.hitTest(x, y);
        if ((node && node.id) !== (this.hover && this.hover.id)) {
          this.hover = node;
          this.draw();
        }
        canvas.style.cursor = node ? "pointer" : "grab";
      });

      window.addEventListener("mouseup", (event) => {
        if (!this.drag && !this.panning) return;
        const rect = canvas.getBoundingClientRect();
        const x = event.clientX - rect.left;
        const y = event.clientY - rect.top;
        const node = this.drag;
        this.drag = null;
        this.panning = null;
        canvas.classList.remove("is-dragging");
        if (!this.moved && node && this.options.onSelect) {
          this.setSelected(node.id);
          this.options.onSelect(node);
        } else {
          this.draw();
        }
        if (x < 0 || y < 0 || x > this.width || y > this.height) {
          this.hover = null;
          this.draw();
        }
      });

      canvas.addEventListener(
        "wheel",
        (event) => {
          event.preventDefault();
          const rect = canvas.getBoundingClientRect();
          const x = event.clientX - rect.left;
          const y = event.clientY - rect.top;
          const world = this.toWorld(x, y);
          const factor = event.deltaY < 0 ? 1.12 : 0.89;
          this.scale = Math.max(0.2, Math.min(3.2, this.scale * factor));
          this.tx = x - world.x * this.scale;
          this.ty = y - world.y * this.scale;
          this.draw();
        },
        { passive: false },
      );

      canvas.addEventListener("dblclick", () => this.fit());
      const observer = new ResizeObserver(() => this.resize());
      observer.observe(canvas.parentElement || canvas);
    }
  }

  Phantom.OntologyGraph = OntologyGraph;
})();
