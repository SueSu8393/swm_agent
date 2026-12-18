/* 魔方幻影 · 多源事实接入（网页 / API / SQLite） */
(() => {
  const Phantom = window.Phantom;
  const bootNode = document.getElementById("sources-bootstrap");
  if (!bootNode) return;
  const boot = JSON.parse(bootNode.textContent);
  const sources = boot.sources || [];
  const ontologies = boot.ontologies || [];
  let current = sources[0] || null;
  const ontologyFilter = boot.ontology_filter || "";

  const form = document.getElementById("source-form");
  const empty = document.getElementById("source-empty");
  const result = document.getElementById("source-result");
  const resultBody = document.getElementById("source-result-body");
  const resultMeta = document.getElementById("source-result-meta");
  const status = document.getElementById("source-status");
  const openLink = document.getElementById("open-source");

  const setStatus = (text, type = "") => {
    status.textContent = text;
    status.className = `form-status ${type ? `is-${type}` : ""}`;
  };
  const pretty = (value) => JSON.stringify(value || {}, null, 2);
  const esc = Phantom.escape;

  const renderOpenLink = () => {
    const url = document.getElementById("s-url").value.trim();
    if (url.startsWith("/")) {
      openLink.href = new URL(url, window.location.origin).href;
      openLink.style.display = "";
    } else if (url.startsWith("http")) {
      openLink.href = url;
      openLink.style.display = "";
    } else {
      openLink.style.display = "none";
    }
  };

  const fill = (source) => {
    current = source;
    empty.hidden = true;
    form.hidden = false;
    document.getElementById("source-eyebrow").textContent = source?.id ? `SOURCE · ${source.id}` : "NEW SOURCE";
    document.getElementById("source-title").textContent = source?.name || "新建数据源";
    document.getElementById("source-state").textContent = source?.id ? "已保存" : "未保存";
    document.getElementById("delete-source").hidden = !source?.id;
    document.getElementById("s-name").value = source?.name || "";
    document.getElementById("s-ontology").value = source?.ontology_id || ontologies[0]?.id || "";
    document.getElementById("s-kind").value = source?.kind || "web";
    document.getElementById("s-enabled").value = source?.enabled === false ? "0" : "1";
    document.getElementById("s-url").value = source?.url || "/mock/web/power-outages";
    document.getElementById("s-method").value = source?.method || "GET";
    document.getElementById("s-config").value = pretty(source?.config || { table_index: 0 });
    document.getElementById("s-mapping").value = pretty(
      source?.mapping || {
        table_name: "web-records",
        class_iri: "https://phantom.example/ontology/power#OutageNotice",
        id_column: "编号",
        subject_template: "https://phantom.example/data/outage/{id}",
        label_column: "编号",
        properties: [],
      },
    );
    result.hidden = true;
    setStatus(source?.last_error || "");
    renderOpenLink();
    if (source?.records?.length) renderRecords(source.records, `${source.last_count || source.records.length} 条缓存记录 · ${source.last_triples || 0} 三元组`);
  };

  const renderRecords = (records, metaText) => {
    if (!records || !records.length) {
      resultBody.innerHTML = '<div class="empty empty--sm">没有记录。</div>';
      return;
    }
    result.hidden = false;
    resultMeta.textContent = metaText || `${records.length} 条记录`;
    const columns = Object.keys(records[0]).slice(0, 10);
    resultBody.innerHTML = `
      <div class="table-wrap"><table>
        <thead><tr>${columns.map((column) => `<th>${esc(column)}</th>`).join("")}</tr></thead>
        <tbody>${records
          .slice(0, 50)
          .map((row) => `<tr>${columns.map((column) => `<td>${esc(row[column] ?? "")}</td>`).join("")}</tr>`)
          .join("")}</tbody>
      </table></div>`;
  };

  const payload = () => ({
    id: current?.id || null,
    ontology_id: document.getElementById("s-ontology").value,
    name: document.getElementById("s-name").value.trim(),
    kind: document.getElementById("s-kind").value,
    url: document.getElementById("s-url").value.trim(),
    method: document.getElementById("s-method").value,
    enabled: document.getElementById("s-enabled").value === "1",
    config: JSON.parse(document.getElementById("s-config").value || "{}"),
    mapping: JSON.parse(document.getElementById("s-mapping").value || "{}"),
  });

  document.querySelectorAll(".source-item").forEach((item) => {
    item.addEventListener("click", () => {
      const source = sources.find((entry) => entry.id === item.dataset.id);
      if (!source) return;
      document.querySelectorAll(".source-item").forEach((node) => node.classList.toggle("is-active", node === item));
      fill(source);
    });
  });

  document.getElementById("new-source").addEventListener("click", () => {
    document.querySelectorAll(".source-item").forEach((node) => node.classList.remove("is-active"));
    fill({
      ontology_id: ontologyFilter || ontologies[0]?.id,
      kind: "web",
      enabled: true,
      url: "/mock/web/power-outages",
      method: "GET",
      config: { table_index: 0 },
      mapping: {
        table_name: "web-records",
        class_iri: "https://phantom.example/ontology/power#OutageNotice",
        id_column: "编号",
        subject_template: "https://phantom.example/data/outage/{id}",
        label_column: "编号",
        properties: [],
      },
      records: [],
    });
  });

  document.getElementById("source-search").addEventListener("input", (event) => {
    const query = event.target.value.trim().toLowerCase();
    document.querySelectorAll(".source-item").forEach((item) => {
      const source = sources.find((entry) => entry.id === item.dataset.id);
      const text = `${source?.name || ""} ${source?.url || ""}`.toLowerCase();
      item.style.display = !query || text.includes(query) ? "" : "none";
    });
  });
  document.getElementById("source-kind-filter").addEventListener("change", (event) => {
    const kind = event.target.value;
    document.querySelectorAll(".source-item").forEach((item) => {
      item.style.display = !kind || item.dataset.kind === kind ? "" : "none";
    });
  });
  document.getElementById("s-url").addEventListener("input", renderOpenLink);
  document.getElementById("s-kind").addEventListener("change", renderOpenLink);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    setStatus("保存中…");
    try {
      const data = payload();
      const saved = await Phantom.api("/api/sources", { method: "POST", body: JSON.stringify(data) });
      Phantom.toast("数据源已保存");
      window.location.reload();
    } catch (error) {
      setStatus(error.message, "error");
    }
  });

  document.getElementById("preview-source").addEventListener("click", async () => {
    setStatus("抓取中…");
    result.hidden = false;
    resultBody.innerHTML = '<div class="empty empty--sm"><span class="spinner"></span> 正在抓取…</div>';
    try {
      const data = payload();
      const endpoint = data.id ? `/api/sources/${encodeURIComponent(data.id)}/preview` : "/api/sources/preview-draft";
      const outcome = await Phantom.api(endpoint, { method: "POST", body: JSON.stringify(data) });
      renderRecords(outcome.records, `${outcome.count} 条记录 · ${outcome.meta?.tables ?? ""}`);
      setStatus("抓取成功", "ok");
    } catch (error) {
      resultBody.innerHTML = `<div class="empty empty--sm">${esc(error.message)}</div>`;
      setStatus(error.message, "error");
    }
  });

  document.getElementById("sync-source").addEventListener("click", async () => {
    if (!current?.id) {
      setStatus("请先保存数据源，再同步", "error");
      return;
    }
    setStatus("同步并映射中…");
    result.hidden = false;
    resultBody.innerHTML = '<div class="empty empty--sm"><span class="spinner"></span> 正在抓取并映射为 RDF…</div>';
    try {
      const outcome = await Phantom.api(`/api/sources/${encodeURIComponent(current.id)}/sync`, { method: "POST" });
      resultMeta.textContent = `${outcome.records} 条记录 → ${outcome.triples} 三元组`;
      resultBody.innerHTML = `<pre class="code-block">${esc(outcome.sample.join("\n"))}</pre>`;
      setStatus(`同步完成：${outcome.records} 条 / ${outcome.triples} 三元组`, "ok");
      Phantom.toast("数据源已同步，事实进入本体合并图");
    } catch (error) {
      resultBody.innerHTML = `<div class="empty empty--sm">${esc(error.message)}</div>`;
      setStatus(error.message, "error");
    }
  });

  document.getElementById("delete-source").addEventListener("click", async () => {
    if (!current?.id) return;
    if (!window.confirm(`删除数据源「${current.name}」？`)) return;
    try {
      await Phantom.api(`/api/sources/${encodeURIComponent(current.id)}`, { method: "DELETE" });
      Phantom.toast("数据源已删除");
      window.location.reload();
    } catch (error) {
      Phantom.toast(error.message, "error");
    }
  });

  if (current) fill(current);
})();
