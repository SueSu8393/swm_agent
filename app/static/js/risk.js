/* 魔方幻影 · 风险成熟度交互：手动/定时刷新、W02 回流登记、复核确认与报告打印 */
(() => {
  "use strict";

  const toast = (message, type) => {
    if (window.Phantom && typeof window.Phantom.toast === "function") {
      window.Phantom.toast(message, type);
    }
  };
  const jsonFetch = async (url, options = {}) => {
    const response = await fetch(url, {
      credentials: "same-origin",
      headers: { Accept: "application/json", ...(options.body ? { "Content-Type": "application/json" } : {}) },
      ...options,
    });
    let payload = {};
    try { payload = await response.json(); } catch (_) { payload = {}; }
    if (!response.ok) throw new Error(payload.detail || `请求失败（${response.status}）`);
    return payload;
  };

  /* ---------------------------------------------------------------- 刷新 */
  const refreshButtons = document.querySelectorAll("[data-rk-refresh], [data-rk-detail-refresh]");
  refreshButtons.forEach((button) => {
    button.addEventListener("click", async () => {
      if (button.dataset.busy === "1") return;
      button.dataset.busy = "1";
      const original = button.innerHTML;
      button.innerHTML = '<span class="rk-btn__spin is-spinning">↻</span>正在重算预测与预警…';
      button.setAttribute("aria-busy", "true");
      const msg = document.querySelector("[data-rk-refresh-msg]");
      try {
        const data = await jsonFetch("/api/risk/refresh", { method: "POST" });
        if (msg) msg.textContent = data.message || "刷新完成";
        toast(data.message || "刷新完成", data.summary && data.summary.alerts_invalidated ? "error" : "success");
        window.setTimeout(() => window.location.reload(), 850);
      } catch (error) {
        if (msg) msg.textContent = error.message;
        toast(error.message, "error");
        button.innerHTML = original;
        button.removeAttribute("aria-busy");
        button.dataset.busy = "0";
      }
    });
  });

  /* ---------------------------------------------------------------- 复核确认 */
  document.querySelectorAll("[data-rk-ack]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (button.dataset.busy === "1") return;
      button.dataset.busy = "1";
      button.disabled = true;
      const original = button.textContent;
      button.textContent = "提交复核…";
      try {
        const data = await jsonFetch(`/api/risk/alerts/${encodeURIComponent(button.dataset.enterpriseId)}/ack`, { method: "POST" });
        button.textContent = "已确认复核";
        toast(data.message || "已确认复核", "success");
        window.setTimeout(() => window.location.reload(), 500);
      } catch (error) {
        button.disabled = false;
        button.textContent = original;
        button.dataset.busy = "0";
        toast(error.message, "error");
      }
    });
  });

  /* ---------------------------------------------------------------- W02 回流弹窗 */
  const modal = document.getElementById("rk-feedback-modal");
  const form = document.getElementById("rk-feedback-form");
  if (modal && form) {
    const taskInput = document.getElementById("rk-feedback-task");
    const submit = document.getElementById("rk-feedback-submit");
    const enterpriseLabel = modal.querySelector("[data-rk-modal-enterprise]");
    const taskLabel = modal.querySelector("[data-rk-modal-task]");
    let lastFocus = null;
    const openModal = (trigger) => {
      lastFocus = trigger;
      taskInput.value = trigger.dataset.taskId || "";
      enterpriseLabel.textContent = trigger.dataset.enterpriseName || "—";
      taskLabel.textContent = trigger.dataset.taskTitle || "—";
      modal.hidden = false;
      modal.setAttribute("aria-hidden", "false");
      document.body.classList.add("rk-modal-open");
      window.setTimeout(() => { const first = form.querySelector("textarea"); if (first) first.focus(); }, 40);
    };
    const closeModal = () => {
      if (modal.hidden) return;
      modal.hidden = true;
      modal.setAttribute("aria-hidden", "true");
      document.body.classList.remove("rk-modal-open");
      if (lastFocus && lastFocus.isConnected) lastFocus.focus();
    };
    document.querySelectorAll("[data-feedback-open]").forEach((trigger) => {
      trigger.addEventListener("click", () => openModal(trigger));
    });
    modal.querySelectorAll("[data-rk-modal-close]").forEach((button) => button.addEventListener("click", closeModal));
    document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeModal(); });
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const data = new FormData(form);
      const taskId = String(data.get("task_id") || "");
      if (!taskId) return;
      const outcome = String(data.get("outcome") || "weak_signal");
      const body = {
        outcome,
        fact_description: String(data.get("fact_description") || ""),
        source_name: String(data.get("source_name") || ""),
        event_type: String(data.get("event_type") || ""),
      };
      if (submit.dataset.busy === "1") return;
      submit.dataset.busy = "1";
      submit.disabled = true;
      const original = submit.innerHTML;
      submit.innerHTML = "正在回流并重算…";
      try {
        const result = await jsonFetch(`/api/risk/tasks/${encodeURIComponent(taskId)}/feedback`, { method: "POST", body: JSON.stringify(body) });
        const hint = modal.querySelector(".rk-modal__hint");
        if (hint) hint.textContent = result.message || "回流成功";
        toast(result.message || "回流成功", outcome === "weak_signal" ? "success" : "info");
        window.setTimeout(() => window.location.reload(), 1100);
      } catch (error) {
        toast(error.message, "error");
        submit.disabled = false;
        submit.dataset.busy = "0";
        submit.innerHTML = original;
      }
    });
  }

  /* ---------------------------------------------------------------- 打印与复制 */
  document.querySelectorAll("[data-rk-print]").forEach((button) => {
    button.addEventListener("click", () => window.print());
  });
  document.querySelectorAll("[data-rk-copy]").forEach((button) => {
    button.addEventListener("click", async () => {
      const text = button.dataset.rkCopy || "";
      try {
        if (window.Phantom && typeof window.Phantom.copyText === "function") {
          await window.Phantom.copyText(text);
        } else {
          await navigator.clipboard.writeText(text);
          toast("追溯标识已复制");
        }
      } catch (_) { toast("复制失败，请手动选择追溯标识", "error"); }
    });
  });

  /* ---------------------------------------------------------------- 倒计时与定时刷新感知 */
  const app = document.querySelector("[data-risk-app], [data-risk-detail]");
  if (!app) return;
  const nextEl = document.querySelector("[data-rk-next]");
  const parseTime = (value) => { const d = new Date(value || ""); return Number.isNaN(d.getTime()) ? null : d; };
  const nextAt = parseTime(app.dataset.nextRefresh || "");
  if (nextEl && nextAt) {
    const tick = () => {
      const remain = Math.max(0, Math.round((nextAt.getTime() - Date.now()) / 1000));
      if (!remain) { nextEl.textContent = "即将自动刷新…"; return; }
      const minutes = Math.floor(remain / 60);
      const seconds = String(remain % 60).padStart(2, "0");
      nextEl.textContent = `约 ${minutes}:${seconds} 后（每 ${Math.round(Number(app.dataset.refreshSeconds || 300) / 60)} 分钟）`;
    };
    tick();
    window.setInterval(tick, 1000);
  }
  const lastKnown = app.dataset.lastRefresh || "";
  if (lastKnown) {
    window.setInterval(async () => {
      if (document.hidden) return;
      try {
        const status = await jsonFetch("/api/risk/status");
        if (status.last_refresh_at && status.last_refresh_at !== lastKnown) window.location.reload();
      } catch (_) { /* 后台轮询失败不影响当前内容 */ }
    }, 20000);
  }
})();
