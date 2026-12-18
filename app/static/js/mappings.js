/* 魔方幻影 · 映射工作室 */
(() => {
  const Phantom = window.Phantom;
  const bootNode = document.getElementById("mapping-bootstrap");
  if (!bootNode) return;
  const boot = JSON.parse(bootNode.textContent);
  const esc = Phantom.escape;
  const mappings = boot.mappings || [];
  const ontologies = boot.ontologies || [];
  const tables = new Map((boot.tables || []).map((table) => [table.name, table]));

  const form = document.getElementById("mapping-form");
  const empty = document.getElementById("editor-empty");
  const previewPanel = document.getElementById("preview-panel");
  const previewCode = document.getElementById("preview-code");
  const previewStats = document.getElementById("preview-stats");
  const formStatus = document.getElementById("form-status");
  const editorState = document.getElementById("editor-state");
  const propRows = document.getElementById("prop-rows");
  const unmapped = document.getElementById("unmapped");
  const deleteButton = document.getElementById("delete-mapping");
  const materializeButton = document.getElementById("materialize-mapping");
  let editing = null;
  let isNew = true;

  const setStatus = (message, type = "") => {
    formStatus.textContent = message;
    formStatus.className = `form-status ${type ? `is-${type}` : ""}`;
  };

  const currentTable = () => tables.get(document.getElementById("f-table").value);
  const columnsOf = (tableName) => (tables.get(tableName)?.columns || []);

  const optionHtml = (items, selected) =>
    items
      .map((item) => {
        const value = typeof item === "string" ? item : item.name;
        const label = typeof item === "string" ? item : `${item.name}（${item.rows} 行）`;
        return `<option value="${esc(value)}" ${value === selected ? "selected" : ""}>${esc(label)}</option>`;
      })
      .join("");

  const datatypeOptions = ["xsd:string", "xsd:integer", "xsd:decimal", "xsd:double", "xsd:boolean", "xsd:date", "xsd:dateTime"];

  const renderExtra = (row, property) => {
    const extra = row.querySelector(".p-extra");
    const kind = row.querySelector(".p-kind").value;
    if (kind === "iri") {
      extra.innerHTML = `<input class="p-template" type="text" placeholder="https://phantom.example/data/table/{value}" value="${esc(property.object_template || "")}"><button type="button" class="btn btn--ghost btn--sm p-map" title="编辑值映射">枚举</button>`;
      extra.querySelector(".p-map").addEventListener("click", () => {
        const current = row.dataset.valueMap || "{}";
        const next = window.prompt("值映射 JSON（数据库值 → 本体 IRI）", current);
        if (next === null) return;
        try {
          JSON.parse(next);
          row.dataset.valueMap = next;
          Phantom.toast("值映射已更新");
        } catch {
          Phantom.toast("JSON 格式无效", "error");
        }
      });
    } else {
      extra.innerHTML = `<select class="p-datatype">${datatypeOptions
        .map((type) => `<option value="${type}" ${type === (property.datatype || "xsd:string") ? "selected" : ""}>${type.replace("xsd:", "")}</option>`)
        .join("")}</select>`;
    }
  };

  const addPropertyRow = (property = {}) => {
    const row = document.createElement("div");
    row.className = "prop-row";
    row.dataset.valueMap = JSON.stringify(property.value_map || {});
    row.innerHTML = `
      <select class="p-col">${optionHtml(currentTable()?.columns || [], property.column || "")}</select>
      <input class="p-pred" type="text" placeholder="https://...#property" value="${esc(property.predicate || "")}">
      <select class="p-kind">
        <option value="literal" ${property.kind !== "iri" ? "selected" : ""}>literal</option>
        <option value="iri" ${property.kind === "iri" ? "selected" : ""}>iri</option>
      </select>
      <div class="p-extra"></div>
      <button type="button" class="icon-btn p-del" aria-label="删除">×</button>`;
    propRows.appendChild(row);
    renderExtra(row, property);
    row.querySelector(".p-kind").addEventListener("change", () => renderExtra(row, {}));
    row.querySelector(".p-del").addEventListener("click", () => row.remove());
  };

  const collectConfig = () => {
    let classMap = {};
    const rawClassMap = document.getElementById("f-class-map").value.trim();
    if (rawClassMap) classMap = JSON.parse(rawClassMap);
    const properties = [];
    propRows.querySelectorAll(".prop-row").forEach((row) => {
      const column = row.querySelector(".p-col").value;
      const predicate = row.querySelector(".p-pred").value.trim();
      if (!column || !predicate) return;
      const kind = row.querySelector(".p-kind").value;
      const item = { column, predicate, kind };
      if (kind === "iri") {
        const template = row.querySelector(".p-template")?.value.trim();
        if (template) item.object_template = template;
        try {
          const valueMap = JSON.parse(row.dataset.valueMap || "{}");
          if (Object.keys(valueMap).length) item.value_map = valueMap;
        } catch {
          // ignore invalid
        }
      } else {
        item.datatype = row.querySelector(".p-datatype")?.value || "xsd:string";
      }
      properties.push(item);
    });
    const used = new Set([
      document.getElementById("f-id-col").value.trim(),
      document.getElementById("f-label-col").value.trim(),
      document.getElementById("f-class-col").value.trim(),
      ...properties.map((item) => item.column),
    ]);
    return {
      database: currentTable()?.database || "",
      id_column: document.getElementById("f-id-col").value.trim() || "id",
      label_column: document.getElementById("f-label-col").value.trim(),
      class_column: document.getElementById("f-class-col").value.trim(),
      class_map: classMap,
      subject_template: document.getElementById("f-subject").value.trim(),
      class_iri: document.getElementById("f-class").value.trim(),
      properties,
      unmapped_columns: (currentTable()?.columns || []).filter((column) => !used.has(column)),
    };
  };

  const fillEditor = (mapping) => {
    editing = mapping;
    isNew = !mapping.id;
    empty.hidden = true;
    form.hidden = false;
    editorState.textContent = isNew ? "未保存" : "已保存";
    deleteButton.hidden = isNew;
    materializeButton.hidden = isNew;
    document.getElementById("editor-eyebrow").textContent = isNew ? "NEW MAPPING" : `MAPPING · ${mapping.id}`;
    document.getElementById("editor-title").textContent = mapping.name || mapping.table_name || "新建映射";
    document.getElementById("f-ontology").value = mapping.ontology_id || ontologies[0]?.id || "";
    document.getElementById("f-table").value = mapping.table_name || boot.tables[0]?.name || "";
    document.getElementById("f-name").value = mapping.name || "";
    document.getElementById("f-class").value = mapping.class_iri || mapping.config?.class_iri || "";
    const config = mapping.config || {};
    document.getElementById("f-id-col").value = config.id_column || "id";
    document.getElementById("f-label-col").value = config.label_column || "";
    document.getElementById("f-class-col").value = config.class_column || "";
    document.getElementById("f-subject").value = config.subject_template || "";
    document.getElementById("f-class-column").value = config.class_column || "";
    document.getElementById("f-class-map").value = config.class_map && Object.keys(config.class_map).length
      ? JSON.stringify(config.class_map, null, 2)
      : "";
    propRows.innerHTML = "";
    (config.properties || []).forEach(addPropertyRow);
    renderUnmapped(config.unmapped_columns || []);
    previewPanel.hidden = true;
    setStatus("");
  };

  const renderUnmapped = (items) => {
    if (!items || !items.length) {
      unmapped.innerHTML = "";
      return;
    }
    unmapped.innerHTML = `<span>未映射字段：</span>${items.map((item) => `<span class="chip">${esc(item)}</span>`).join("")}`;
  };

  const blankMapping = () => {
    const table = tables.values().next().value;
    return {
      id: null,
      ontology_id: boot.ontology_filter || ontologies[0]?.id || "",
      name: "",
      table_name: table?.name || "",
      class_iri: "",
      config: {
        id_column: "id",
        label_column: "",
        subject_template: "",
        properties: [],
        unmapped_columns: table?.columns || [],
      },
    };
  };

  const findMapping = (id) => mappings.find((item) => item.id === id);

  document.querySelectorAll(".mapping-item").forEach((item) => {
    item.addEventListener("click", () => {
      const mapping = findMapping(item.dataset.id);
      if (!mapping) return;
      document.querySelectorAll(".mapping-item").forEach((node) => node.classList.toggle("is-active", node === item));
      fillEditor(mapping);
    });
  });

  document.getElementById("new-mapping").addEventListener("click", () => {
    document.querySelectorAll(".mapping-item").forEach((node) => node.classList.remove("is-active"));
    fillEditor(blankMapping());
    setStatus("选择数据表后可点击「自动建议」", "");
  });

  document.getElementById("f-table").addEventListener("change", () => {
    const columns = currentTable()?.columns || [];
    propRows.querySelectorAll(".p-col").forEach((select) => {
      const previous = select.value;
      select.innerHTML = optionHtml(columns, previous);
    });
  });

  document.getElementById("add-property").addEventListener("click", () => addPropertyRow());

  const suggest = async () => {
    const table = document.getElementById("f-table").value;
    const ontologyId = document.getElementById("f-ontology").value;
    if (!table || !ontologyId) return;
    setStatus("正在分析表结构并匹配本体…");
    try {
      const suggestion = await Phantom.api("/api/mappings/suggest", {
        method: "POST",
        body: JSON.stringify({
          table,
          ontology_id: ontologyId,
          database: currentTable()?.database || "",
        }),
      });
      fillEditor({
        id: editing?.id || null,
        ontology_id: ontologyId,
        name: suggestion.name,
        table_name: suggestion.table_name,
        class_iri: suggestion.class_iri,
        config: suggestion.config,
      });
      setStatus("已生成映射建议，请检查后保存", "ok");
      Phantom.toast("映射建议已生成");
    } catch (error) {
      setStatus(error.message, "error");
    }
  };
  document.getElementById("suggest-mapping").addEventListener("click", suggest);

  document.getElementById("preview-mapping").addEventListener("click", async () => {
    let config;
    try {
      config = collectConfig();
    } catch (error) {
      setStatus(`类型映射 JSON 无效：${error.message}`, "error");
      return;
    }
    setStatus("正在物化预览…");
    try {
      const result = await Phantom.api("/api/mappings/preview", {
        method: "POST",
        body: JSON.stringify({
          table: document.getElementById("f-table").value,
          ontology_id: document.getElementById("f-ontology").value,
          config,
        }),
      });
      previewPanel.hidden = false;
      previewStats.innerHTML = `<span>行 <b>${result.rows}</b></span><span>三元组 <b>${result.triples}</b></span>`;
      previewCode.textContent = result.sample.join("\n");
      setStatus("预览完成（尚未保存）", "ok");
    } catch (error) {
      setStatus(error.message, "error");
    }
  });

  document.getElementById("close-preview").addEventListener("click", () => {
    previewPanel.hidden = true;
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    let config;
    try {
      config = collectConfig();
    } catch (error) {
      setStatus(`类型映射 JSON 无效：${error.message}`, "error");
      return;
    }
    const payload = {
      id: editing?.id || null,
      ontology_id: document.getElementById("f-ontology").value,
      name: document.getElementById("f-name").value.trim() || document.getElementById("f-table").value,
      table_name: document.getElementById("f-table").value,
      class_iri: document.getElementById("f-class").value.trim() || config.class_iri,
      config,
      enabled: true,
    };
    if (!payload.class_iri) {
      setStatus("请填写目标类 IRI，或先使用「自动建议」", "error");
      return;
    }
    setStatus("保存中…");
    try {
      const saved = await Phantom.api("/api/mappings", { method: "POST", body: JSON.stringify(payload) });
      Phantom.toast("映射已保存");
      window.location.href = `/mappings?id=${encodeURIComponent(saved.id)}`;
    } catch (error) {
      setStatus(error.message, "error");
    }
  });

  deleteButton.addEventListener("click", async () => {
    if (!editing?.id) return;
    if (!window.confirm(`删除映射「${editing.name}」？`)) return;
    try {
      await Phantom.api(`/api/mappings/${encodeURIComponent(editing.id)}`, { method: "DELETE" });
      Phantom.toast("映射已删除");
      window.location.href = "/mappings";
    } catch (error) {
      Phantom.toast(error.message, "error");
    }
  });

  materializeButton.addEventListener("click", async () => {
    if (!editing?.id) return;
    Phantom.setBusy(materializeButton, true, "物化中…");
    try {
      const result = await Phantom.api(`/api/mappings/${encodeURIComponent(editing.id)}/materialize`, { method: "POST" });
      Phantom.toast(`已物化 ${result.triples} 条三元组到 ${result.path.split("\\").pop()}`);
      previewPanel.hidden = false;
      previewStats.innerHTML = `<span>行 <b>${result.rows}</b></span><span>三元组 <b>${result.triples}</b></span>`;
      previewCode.textContent = result.sample.join("\n");
    } catch (error) {
      Phantom.toast(error.message, "error");
    } finally {
      Phantom.setBusy(materializeButton, false);
      materializeButton.textContent = "物化并保存 TTL";
    }
  });

  if (boot.current) {
    fillEditor(boot.current);
  } else if (mappings.length) {
    fillEditor(mappings[0]);
  } else {
    empty.hidden = false;
    form.hidden = true;
  }
})();
