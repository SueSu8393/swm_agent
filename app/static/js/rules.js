/* 魔方幻影 · 规则工坊（参考建木 rule-studio 的编辑 / 校验 / 试运行 / 发布） */
(() => {
  const Phantom = window.Phantom;
  const bootNode = document.getElementById("rules-bootstrap");
  if (!bootNode) return;
  const boot = JSON.parse(bootNode.textContent);
  const esc = Phantom.escape;
  const rules = boot.rules || [];
  const ontologies = boot.ontologies || [];
  const categories = boot.categories || {};
  let current = rules[0] || null;
  let targetClasses = [];

  const form = document.getElementById("rule-form");
  const empty = document.getElementById("rule-empty");
  const list = document.getElementById("rule-list");
  const status = document.getElementById("rule-status");
  const result = document.getElementById("rule-result");
  const resultBody = document.getElementById("rule-result-body");
  const resultMeta = document.getElementById("rule-result-meta");
  const ontologySelect = document.getElementById("rule-ontology");
  const targetSelect = document.getElementById("r-target");

  const setStatus = (message, type = "") => {
    status.textContent = message;
    status.className = `form-status ${type ? `is-${type}` : ""}`;
  };

  const fmt = (value) => JSON.stringify(value, null, 2);

  const loadClasses = async (ontologyId, selected = "") => {
    targetSelect.innerHTML = '<option value="">加载目标类…</option>';
    try {
      const data = await Phantom.api(`/api/ontologies/${encodeURIComponent(ontologyId)}/classes`);
      targetClasses = data.items || [];
      targetSelect.innerHTML = targetClasses
        .map(
          (item) =>
            `<option value="${esc(item.iri)}" ${item.iri === selected ? "selected" : ""}>${esc(item.label)} · ${esc(item.iri.split("#").pop())}</option>`,
        )
        .join("");
      renderFieldHints();
    } catch (error) {
      targetSelect.innerHTML = '<option value="">目标类加载失败</option>';
    }
  };

  const renderFieldHints = () => {
    const target = targetSelect.value;
    const local = (target.split("#").pop() || "").split("/").pop();
    const hints = {
      Equipment: ["maxLoadRate", "maxTemperatureC", "defectCount", "highSeverityDefectCount", "overdueWorkOrderCount", "supplierCredit", "status"],
      Transformer: ["maxLoadRate", "ratedCapacityMva", "defectCount", "maxTemperatureC"],
      WorkOrder: ["overdueDays", "status", "plannedEnd", "costYuan", "equipment"],
      Defect: ["severity", "status", "causeCategory", "equipment"],
      Supplier: ["creditRating"],
      Complaint: ["priority", "category", "responseMinutes", "satisfactionScore", "relatedAsset"],
    }[local] || ["label", "status"];
    document.getElementById("field-hints").innerHTML =
      `<span class="hint">可用字段：</span>` +
      hints.map((field) => `<button type="button" class="fh" data-field="${field}">${field}</button>`).join("");
    document.querySelectorAll(".fh").forEach((button) => {
      button.addEventListener("click", () => {
        const textarea = document.getElementById("r-when");
        textarea.value = textarea.value.replace(/\}\s*$/, `, "${button.dataset.field}": ""}`).replace(/\{\s*,/, "{");
        textarea.focus();
      });
    });
  };

  const fill = (rule) => {
    current = rule;
    empty.hidden = true;
    form.hidden = false;
    document.getElementById("rule-eyebrow").textContent = rule?.id ? `RULE · ${rule.id}` : "NEW RULE";
    document.getElementById("rule-title").textContent = rule?.name || "新建规则";
    document.getElementById("rule-state").textContent = rule?.id ? "已保存" : "未保存";
    document.getElementById("delete-rule").hidden = !rule?.id;
    document.getElementById("r-code").value = rule?.code || "";
    document.getElementById("r-name").value = rule?.name || "";
    document.getElementById("r-category").value = rule?.category || "risk";
    document.getElementById("r-severity").value = rule?.severity || "中";
    document.getElementById("r-priority").value = rule?.priority ?? 50;
    document.getElementById("r-enabled").value = rule?.enabled === false ? "0" : "1";
    document.getElementById("r-description").value = rule?.description || "";
    document.getElementById("r-source").value = rule?.source || "";
    document.getElementById("r-when").value = fmt(rule?.when || { field: "maxLoadRate", op: "gte", value: 0.85 });
    document.getElementById("r-then").value = fmt(rule?.then || { type: "risk_level", field: "riskLevel", value: "高", reason: "最大负载率 {maxLoadRate} ≥ 0.85" });
    document.getElementById("r-evidence").value = fmt(rule?.evidence || [{ label: "最大负载率", field: "maxLoadRate" }]);
    result.hidden = true;
    setStatus("");
    const ontologyId = rule?.ontology_id || boot.current_ontology?.id || ontologies[0]?.id;
    if (ontologyId) {
      ontologySelect.value = ontologyId;
      loadClasses(ontologyId, rule?.target || "");
    }
  };

  const newRule = () => {
    const ontologyId = boot.current_ontology?.id || ontologies[0]?.id;
    fill({
      ontology_id: ontologyId,
      category: "risk",
      severity: "中",
      priority: 50,
      enabled: true,
      when: { field: "maxLoadRate", op: "gte", value: 0.85 },
      then: { type: "risk_level", field: "riskLevel", value: "高", reason: "最大负载率 {maxLoadRate} ≥ 0.85" },
      evidence: [{ label: "最大负载率", field: "maxLoadRate" }],
    });
  };

  document.querySelectorAll(".rule-item").forEach((item) => {
    item.addEventListener("click", () => {
      const rule = rules.find((entry) => entry.id === item.dataset.id);
      if (!rule) return;
      document.querySelectorAll(".rule-item").forEach((node) => node.classList.toggle("is-active", node === item));
      fill(rule);
    });
  });

  document.getElementById("new-rule").addEventListener("click", newRule);
  document.getElementById("rule-search").addEventListener("input", (event) => {
    const query = event.target.value.trim().toLowerCase();
    document.querySelectorAll(".rule-item").forEach((item) => {
      const rule = rules.find((entry) => entry.id === item.dataset.id);
      const text = `${rule?.name || ""} ${rule?.code || ""}`.toLowerCase();
      item.style.display = !query || text.includes(query) ? "" : "none";
    });
  });
  ontologySelect.addEventListener("change", () => {
    window.location.href = `/rules?ontology_id=${encodeURIComponent(ontologySelect.value)}`;
  });
  targetSelect.addEventListener("change", renderFieldHints);

  const parseJson = (id) => JSON.parse(document.getElementById(id).value || "{}");

  const payload = () => ({
    id: current?.id || null,
    ontology_id: ontologySelect.value,
    code: document.getElementById("r-code").value.trim().toUpperCase(),
    name: document.getElementById("r-name").value.trim(),
    category: document.getElementById("r-category").value,
    target: targetSelect.value,
    severity: document.getElementById("r-severity").value,
    priority: Number(document.getElementById("r-priority").value || 50),
    enabled: document.getElementById("r-enabled").value === "1",
    description: document.getElementById("r-description").value,
    source: document.getElementById("r-source").value,
    when: parseJson("r-when"),
    then: parseJson("r-then"),
    evidence: JSON.parse(document.getElementById("r-evidence").value || "[]"),
  });

  document.getElementById("validate-rule").addEventListener("click", async () => {
    let data;
    try {
      data = payload();
    } catch (error) {
      setStatus(`JSON 格式无效：${error.message}`, "error");
      return;
    }
    setStatus("校验中…");
    try {
      const outcome = await Phantom.api("/api/rules/validate", {
        method: "POST",
        body: JSON.stringify(data),
      });
      setStatus(outcome.ok ? "校验通过" : outcome.problems.join("；"), outcome.ok ? "ok" : "error");
    } catch (error) {
      setStatus(error.message, "error");
    }
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    let data;
    try {
      data = payload();
    } catch (error) {
      setStatus(`JSON 格式无效：${error.message}`, "error");
      return;
    }
    setStatus("保存中…");
    try {
      await Phantom.api("/api/rules", { method: "POST", body: JSON.stringify(data) });
      Phantom.toast("规则已保存");
      window.location.reload();
    } catch (error) {
      setStatus(error.message, "error");
    }
  });

  document.getElementById("delete-rule").addEventListener("click", async () => {
    if (!current?.id) return;
    if (!window.confirm(`删除规则「${current.name}」？`)) return;
    try {
      await Phantom.api(`/api/rules/${encodeURIComponent(current.id)}`, { method: "DELETE" });
      Phantom.toast("规则已删除");
      window.location.reload();
    } catch (error) {
      Phantom.toast(error.message, "error");
    }
  });

  document.getElementById("evaluate-rule").addEventListener("click", async () => {
    if (!current?.id) {
      setStatus("请先保存规则，再试运行", "error");
      return;
    }
    result.hidden = false;
    resultBody.innerHTML = '<div class="empty empty--sm"><span class="spinner"></span> 正在物化事实上试运行…</div>';
    setStatus("试运行中…");
    try {
      const outcome = await Phantom.api(`/api/rules/${encodeURIComponent(current.id)}/evaluate`, { method: "POST" });
      const item = outcome.results?.[0];
      resultMeta.textContent = `${outcome.duration_ms} ms · ${item?.count || 0} 条命中`;
      if (!item || !item.count) {
        resultBody.innerHTML = '<div class="empty empty--sm">没有命中实例。检查条件字段、算子或映射数据。</div>';
        setStatus("试运行完成：0 条命中", "ok");
        return;
      }
      resultBody.innerHTML = `
        <div class="rule-hit-list">
          ${item.hits
            .slice(0, 30)
            .map(
              (hit) => `
            <div class="rule-hit">
              <div class="rule-hit__head"><strong>${esc(hit.target_label)}</strong><span>${esc(hit.target_iri)}</span></div>
              <div class="rule-hit__effect">${esc(hit.effect.title || hit.effect.reason || hit.effect.tag || JSON.stringify(hit.effect))}</div>
              <div class="rule-hit__evidence">${(hit.evidence || [])
                .map((entry) => `<span>${esc(entry.label)}：${esc(entry.value)}</span>`)
                .join("")}</div>
            </div>`,
            )
            .join("")}
        </div>`;
      setStatus(`试运行完成：${item.count} 条命中`, "ok");
    } catch (error) {
      resultBody.innerHTML = `<div class="empty empty--sm">${esc(error.message)}</div>`;
      setStatus(error.message, "error");
    }
  });

  document.getElementById("publish-rules").addEventListener("click", async () => {
    const ontologyId = ontologySelect.value || boot.current_ontology?.id;
    if (!ontologyId) return;
    try {
      const outcome = await Phantom.api("/api/rules/publish", {
        method: "POST",
        body: JSON.stringify({ ontology_id: ontologyId }),
      });
      Phantom.toast(`已发布 ${outcome.rules} 条规则（${outcome.triples} 三元组）`);
    } catch (error) {
      Phantom.toast(error.message, "error");
    }
  });

  if (current) {
    fill(current);
  } else {
    empty.hidden = false;
    form.hidden = true;
  }
})();
