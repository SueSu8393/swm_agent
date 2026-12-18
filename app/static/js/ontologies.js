/* 魔方幻影 · 本体工作台交互：版本管理、语义网络与实体浏览 */
(() => {
  const Phantom = window.Phantom;
  const bootstrapNode = document.getElementById("ontology-bootstrap");
  if (!bootstrapNode) return;
  const boot = JSON.parse(bootstrapNode.textContent);
  const current = boot.current;
  const currentId = current ? current.id : "";
  const versions = Array.isArray(boot.versions) ? boot.versions : [];
  const activeVersionId = current ? current.active_version_id || "" : "";
  const esc = Phantom.escape;

  const el = (id) => document.getElementById(id);
  const openDialog = (dialog) => dialog && dialog.showModal && dialog.showModal();
  const closeDialog = (dialog) => dialog && dialog.close && dialog.close();
  const reloadSoon = (delay = 450) => window.setTimeout(() => window.location.reload(), delay);
  const kindLabels = {
    class: "概念类",
    object_property: "对象关系",
    datatype_property: "数据属性",
    annotation_property: "注解属性",
    individual: "个体",
    ontology: "本体",
  };
  const browserKind = {
    classes: "C",
    object_properties: "R",
    datatype_properties: "D",
    individuals: "I",
  };

  /* ------------------------------- 挂载新本体 ------------------------------- */

  const uploadDialog = el("upload-dialog");
  const uploadForm = el("upload-form");
  document.querySelectorAll("[data-close-dialog]").forEach((button) => {
    button.addEventListener("click", () => closeDialog(button.closest("dialog")));
  });
  ["open-upload", "open-upload-empty"].forEach((id) => {
    el(id)?.addEventListener("click", () => openDialog(uploadDialog));
  });

  if (uploadForm) {
    uploadForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const submit = uploadForm.querySelector('button[type="submit"]');
      const data = new FormData(uploadForm);
      if (!data.get("file") || !data.get("file").name) {
        Phantom.toast("请选择本体文件", "error");
        return;
      }
      Phantom.setBusy(submit, true, "解析中…");
      try {
        const result = await Phantom.api("/api/ontologies/upload", { method: "POST", body: data });
        Phantom.toast(`已挂载 ${result.name}：${result.triple_count} 条三元组，初始版本 ${result.active_version || "v1.0"}`);
        window.location.href = `/ontologies?id=${encodeURIComponent(result.id)}`;
      } catch (error) {
        Phantom.toast(error.message, "error");
        Phantom.setBusy(submit, false);
      }
    });
  }

  const deleteButton = el("delete-ontology");
  if (deleteButton) {
    deleteButton.addEventListener("click", async () => {
      if (!window.confirm(`确认移除本体「${current.name}」？该本体的所有版本、关联映射会一并删除。`)) return;
      try {
        await Phantom.api(`/api/ontologies/${encodeURIComponent(current.id)}`, { method: "DELETE" });
        Phantom.toast("本体已移除");
        window.location.href = "/ontologies";
      } catch (error) {
        Phantom.toast(error.message, "error");
      }
    });
  }

  /* ------------------------------- 动作对话框 ------------------------------- */

  const actionDialog = el("action-dialog");
  const actionForm = el("action-form");
  const actionSubmit = el("action-submit");
  const actionBody = el("action-body");
  const actionTitle = el("action-title");
  const actionEyebrow = el("action-eyebrow");
  const actionFooter = el("action-footer");
  document.querySelectorAll("[data-close-action]").forEach((button) => {
    button.addEventListener("click", () => closeDialog(actionDialog));
  });

  const openAction = ({ title, eyebrow = "ONTOLOGY VERSION", body, submitText = "保存", readOnly = false, onSubmit = null }) => {
    if (!actionDialog) return;
    actionTitle.textContent = title;
    actionEyebrow.textContent = eyebrow;
    actionBody.innerHTML = body;
    actionSubmit.hidden = readOnly;
    actionSubmit.disabled = false;
    actionSubmit.textContent = submitText;
    const cancel = actionFooter?.querySelector(".btn--ghost");
    if (cancel) cancel.textContent = readOnly ? "关闭" : "取消";
    actionForm.onsubmit = async (event) => {
      event.preventDefault();
      if (readOnly || !onSubmit) return;
      Phantom.setBusy(actionSubmit, true, "处理中…");
      try {
        await onSubmit();
      } catch (error) {
        Phantom.toast(error.message, "error");
        Phantom.setBusy(actionSubmit, false);
      }
    };
    openDialog(actionDialog);
  };

  const closeAction = () => closeDialog(actionDialog);
  const versionRow = (versionId) => versions.find((item) => item.id === versionId) || null;

  const findVersionRow = async (versionId) => {
    const cached = versionRow(versionId);
    if (cached) return cached;
    const data = await Phantom.api(`/api/ontologies/${encodeURIComponent(currentId)}/versions`);
    return (data.items || []).find((item) => item.id === versionId) || null;
  };

  const openNewVersion = () => {
    openAction({
      title: `上传新版本 · ${current.name}`,
      eyebrow: `NEW VERSION · ${current.id}`,
      submitText: "解析并上传",
      body: `
        <p class="hint">上传 .ttl / .turtle / .owl / .rdf / .xml / .nt / .n3 / .jsonld 文件。每个版本独立保存 TTL，勾选「创建后立即激活」会立即切换图谱、检索、SPARQL、推理、校验与智能体上下文。单文件不超过 12 MB。</p>
        <div class="form-grid form-grid--2">
          <label class="field"><span>版本号</span><input id="nv-version" placeholder="例如 v1.1"></label>
          <label class="field"><span>版本名称（可选）</span><input id="nv-name" placeholder="默认沿用当前本体名称"></label>
          <label class="field field--wide"><span>版本说明</span><textarea id="nv-notes" rows="3" placeholder="相对当前版本的主要变化"></textarea></label>
          <label class="field field--wide"><span>本体文件</span><input id="nv-file" type="file" accept=".ttl,.turtle,.owl,.rdf,.xml,.nt,.n3,.jsonld"></label>
        </div>
        <label class="check"><input type="checkbox" id="nv-activate" checked> 创建后立即激活</label>`,
      onSubmit: async () => {
        const version = el("nv-version").value.trim();
        const file = el("nv-file").files[0];
        if (!version) throw new Error("请填写版本号");
        if (!file) throw new Error("请选择本体文件");
        const form = new FormData();
        form.append("version", version);
        form.append("name", el("nv-name").value.trim());
        form.append("notes", el("nv-notes").value.trim());
        form.append("activate", el("nv-activate").checked ? "true" : "false");
        form.append("file", file);
        const result = await Phantom.api(
          `/api/ontologies/${encodeURIComponent(currentId)}/versions/upload`,
          { method: "POST", body: form },
        );
        Phantom.toast(`版本 ${result.version} 已上传`);
        closeAction();
        reloadSoon();
      },
    });
  };

  const openEditVersion = async (versionId) => {
    if (!versionId) return;
    let row = null;
    let content = "";
    try {
      [row, content] = await Promise.all([
        findVersionRow(versionId),
        Phantom.api(`/api/ontologies/${encodeURIComponent(currentId)}/versions/${encodeURIComponent(versionId)}/content`),
      ]);
    } catch (error) {
      Phantom.toast(error.message, "error");
      return;
    }
    if (!row) {
      Phantom.toast("版本不存在", "error");
      return;
    }
    const contentData = content.content || "";
    const isActive = Boolean(row.is_active);
    openAction({
      title: `编辑版本 · ${row.version || versionId}`,
      eyebrow: `EDIT VERSION · ${current.id}`,
      submitText: "保存修改",
      body: `
        <p class="hint">文件：<code>${esc(row.file_name || "")}</code>。保存会原地修改该版本；如需保留旧内容，请先使用「派生」。${isActive ? "当前为激活版本，保存后立即生效。" : ""}</p>
        <div class="form-grid form-grid--2">
          <label class="field"><span>版本号</span><input id="ev-version" value="${esc(row.version || "")}"></label>
          <label class="field"><span>版本名称</span><input id="ev-name" value="${esc(row.name || "")}"></label>
          <label class="field field--wide"><span>版本说明</span><input id="ev-notes" value="${esc(row.notes || "")}"></label>
          <label class="field field--wide"><span>描述</span><input id="ev-description" value="${esc(row.description || "")}"></label>
        </div>
        <label class="field"><span>Turtle / RDF 内容</span><textarea class="code-input" id="ev-content" rows="18" spellcheck="false">${esc(contentData)}</textarea></label>
        ${isActive ? "" : '<label class="check"><input type="checkbox" id="ev-activate"> 保存后立即激活</label>'}`,
      onSubmit: async () => {
        const version = el("ev-version").value.trim();
        const text = el("ev-content").value;
        if (!version) throw new Error("请填写版本号");
        if (!text.trim()) throw new Error("本体内容不能为空");
        const body = {
          version,
          name: el("ev-name").value.trim(),
          notes: el("ev-notes").value.trim(),
          description: el("ev-description").value.trim(),
          content: text,
        };
        if (el("ev-activate")) body.activate = el("ev-activate").checked;
        const result = await Phantom.api(
          `/api/ontologies/${encodeURIComponent(currentId)}/versions/${encodeURIComponent(versionId)}`,
          { method: "PUT", body: JSON.stringify(body) },
        );
        Phantom.toast(`版本 ${result.version} 已保存`);
        closeAction();
        reloadSoon();
      },
    });
  };

  const openCloneVersion = (versionId) => {
    const row = versionRow(versionId);
    if (!row) return;
    openAction({
      title: `从 ${row.version} 派生新版本`,
      eyebrow: `CLONE VERSION · ${current.id}`,
      submitText: "创建并保存",
      body: `
        <p class="hint">将复制 <code>${esc(row.file_name || row.version)}</code> 的内容为一个新版本，不会修改来源版本。</p>
        <div class="form-grid form-grid--2">
          <label class="field"><span>新版本号</span><input id="cv-version" placeholder="例如 v1.1"></label>
          <label class="field"><span>版本名称（可选）</span><input id="cv-name" placeholder="默认沿用当前本体名称"></label>
          <label class="field field--wide"><span>版本说明</span><textarea id="cv-notes" rows="3" placeholder="本次派生调整的内容说明"></textarea></label>
        </div>
        <label class="check"><input type="checkbox" id="cv-activate"> 创建后立即激活</label>`,
      onSubmit: async () => {
        const version = el("cv-version").value.trim();
        if (!version) throw new Error("请填写新版本号");
        const result = await Phantom.api(
          `/api/ontologies/${encodeURIComponent(currentId)}/versions/${encodeURIComponent(versionId)}/clone`,
          {
            method: "POST",
            body: JSON.stringify({
              version,
              name: el("cv-name").value.trim(),
              notes: el("cv-notes").value.trim(),
              activate: el("cv-activate").checked,
            }),
          },
        );
        Phantom.toast(`版本 ${result.version} 已派生`);
        closeAction();
        reloadSoon();
      },
    });
  };

  const renderCompare = (data) => {
    const labels = {
      classes: "概念类",
      object_properties: "对象关系",
      datatype_properties: "数据属性",
      individuals: "个体",
      relations: "关系断言",
    };
    let html = `<p class="hint">对比基准：<b>${esc(data.left.version)}</b>（${esc(data.left.file_name || "")}） → 当前激活：<b>${esc(data.right.version)}</b>（${esc(data.right.file_name || "")}）</p>`;
    html += '<div class="diff-grid">';
    Object.entries(data.groups || {}).forEach(([key, group]) => {
      const refSuffix = (item) =>
        key === "relations" ? "" : ` <span class="mono">${esc(item.iri.split("#").pop())}</span>`;
      const changes = [
        ...(group.added || []).map(
          (item) => `<div class="diff-line add">＋ ${esc(item.label)}${refSuffix(item)}</div>`,
        ),
        ...(group.removed || []).map(
          (item) => `<div class="diff-line remove">－ ${esc(item.label)}${refSuffix(item)}</div>`,
        ),
        ...(group.changed || []).map(
          (item) =>
            key === "relations"
              ? `<div class="diff-line">～ ${esc(item.left)} → ${esc(item.right)}</div>`
              : `<div class="diff-line">～ ${esc(item.iri.split("#").pop())}: ${esc(item.left)} → ${esc(item.right)}</div>`,
        ),
      ];
      html += `<div class="diff-box">
        <h4>${labels[key] || key} <span class="mono">${group.left} → ${group.right}</span></h4>
        ${changes.length ? changes.slice(0, 40).join("") : '<div class="diff-line">无新增、删除或标签变化</div>'}
        ${changes.length > 40 ? `<div class="diff-line">… 另有 ${changes.length - 40} 项</div>` : ""}
      </div>`;
    });
    html += "</div>";
    return html;
  };

  const openCompareVersion = async (versionId) => {
    try {
      const data = await Phantom.api(
        `/api/ontologies/${encodeURIComponent(currentId)}/versions/${encodeURIComponent(versionId)}/compare`,
      );
      openAction({
        title: `版本对比 · ${data.left.version} ↔ ${data.right.version}`,
        eyebrow: `COMPARE VERSION · ${current.id}`,
        readOnly: true,
        body: renderCompare(data),
      });
    } catch (error) {
      Phantom.toast(error.message, "error");
    }
  };

  const bindVersionActions = () => {
    document.querySelectorAll("[data-activate-version]").forEach((button) => {
      button.addEventListener("click", async () => {
        const label = button.dataset.versionLabel || "";
        if (!window.confirm(`将 ${label} 设为当前激活版本？图谱、检索、SPARQL、推理、校验与智能体上下文会切换到该版本。`)) return;
        button.disabled = true;
        try {
          await Phantom.api(
            `/api/ontologies/${encodeURIComponent(currentId)}/versions/${encodeURIComponent(button.dataset.activateVersion)}/activate`,
            { method: "POST" },
          );
          Phantom.toast("版本已激活");
          reloadSoon();
        } catch (error) {
          Phantom.toast(error.message, "error");
          button.disabled = false;
        }
      });
    });

    document.querySelectorAll("[data-delete-version]").forEach((button) => {
      button.addEventListener("click", async () => {
        const label = button.dataset.versionLabel || "";
        if (!window.confirm(`删除本体版本 ${label}？该操作会移除本地版本文件，且不可恢复。`)) return;
        try {
          await Phantom.api(
            `/api/ontologies/${encodeURIComponent(currentId)}/versions/${encodeURIComponent(button.dataset.deleteVersion)}`,
            { method: "DELETE" },
          );
          Phantom.toast("版本已删除");
          reloadSoon();
        } catch (error) {
          Phantom.toast(error.message, "error");
        }
      });
    });

    document.querySelectorAll("[data-compare-version]").forEach((button) => {
      button.addEventListener("click", () => openCompareVersion(button.dataset.compareVersion));
    });
    document.querySelectorAll("[data-clone-version]").forEach((button) => {
      button.addEventListener("click", () => openCloneVersion(button.dataset.cloneVersion));
    });
    document.querySelectorAll("[data-edit-version]").forEach((button) => {
      button.addEventListener("click", () => openEditVersion(button.dataset.editVersion));
    });
  };

  if (current) {
    bindVersionActions();
    el("edit-active-version")?.addEventListener("click", () => openEditVersion(activeVersionId));
    ["open-version-upload", "open-version-upload-top"].forEach((id) => {
      el(id)?.addEventListener("click", openNewVersion);
    });
    el("sync-seed-sources")?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        const result = await Phantom.api("/api/ontologies/sync-sources", { method: "POST" });
        Phantom.toast(result.changed.length ? `已同步 ${result.changed.length} 个版本文件` : "内置 TTL 与版本内容一致，无需同步");
        if (result.changed.length) reloadSoon(700);
      } catch (error) {
        Phantom.toast(error.message, "error");
      } finally {
        button.disabled = false;
      }
    });
  }

  if (!current) return;

  /* ------------------------------- 标签页 ------------------------------- */

  const tabs = document.querySelectorAll(".tab");
  const panels = document.querySelectorAll(".tab-panel");
  const activateTab = (key) => {
    tabs.forEach((tab) => tab.classList.toggle("is-active", tab.dataset.tab === key));
    panels.forEach((panel) => panel.classList.toggle("is-active", panel.dataset.panel === key));
    if (key === "graph" && graph) graph.resize();
    if (key === "concepts" && !entitiesLoaded) loadEntities();
  };
  tabs.forEach((tab) => tab.addEventListener("click", () => activateTab(tab.dataset.tab)));

  /* ------------------------------- 图谱 ------------------------------- */

  const canvas = el("onto-graph");
  let graph = null;
  let graphLoaded = false;
  let entitiesLoaded = false;
  const graphDetail = el("graph-detail");
  const graphLoading = el("graph-loading");
  const limitInput = el("graph-limit");
  const limitLabel = el("graph-limit-value");
  let graphFullscreen = false;

  const linkButton = (item) =>
    `<button type="button" class="pill-link" data-iri="${esc(item.iri)}">${esc(item.label || item.local_name || item.iri)}</button>`;

  const relationChips = (items) => {
    if (!items || !items.length) return "—";
    return items.map((item) => {
      const targets = item.ranges
        ? (Array.isArray(item.ranges) ? item.ranges : [item.ranges]).filter(Boolean)
        : item.range
          ? [item.range]
          : [];
      const suffix = targets.length
        ? ` → ${targets.map((value) => esc(String(value).split("#").pop())).join("、")}`
        : "";
      return `<div class="property-card"><div><div class="p-name">${esc(item.label)}</div><div class="p-iri">${esc(item.iri)}</div></div><div class="p-meta">${suffix.replace(/^ → /, "") || "—"}</div></div>`;
    }).join("");
  };

  const bindDetailLinks = (container) => {
    container.querySelectorAll("[data-iri]").forEach((button) => {
      button.addEventListener("click", () => {
        showConcept(button.dataset.iri, container);
        if (graph && button.dataset.iri && graph.byId.has(button.dataset.iri)) graph.focus(button.dataset.iri);
      });
    });
  };

  const renderDetail = (data) => {
    const kind = data.kind || "individual";
    const left = [];
    const right = [];
    left.push(`<div class="detail-title"><h3>${esc(data.label)}</h3><span class="tag tag--cyan">${esc(kindLabels[kind] || kind)}</span><code class="local-name">${esc(data.local_name || "")}</code></div>`);
    left.push(`<div class="detail-iri">${esc(data.iri)}</div>`);
    if (data.comment) {
      left.push(`<section class="detail-section"><h4>说明</h4><p class="hint">${esc(data.comment)}</p></section>`);
    }
    if (data.types && data.types.length) {
      left.push(`<section class="detail-section"><h4>所属概念</h4><div class="chip-row">${data.types.map(linkButton).join("")}</div></section>`);
    }
    if (data.parents && data.parents.length) {
      left.push(`<section class="detail-section"><h4>上级概念</h4><div class="chip-row">${data.parents.map(linkButton).join("")}</div></section>`);
    }
    if (data.children && data.children.length) {
      left.push(`<section class="detail-section"><h4>下级概念</h4><div class="chip-row">${data.children.map(linkButton).join("")}</div></section>`);
    }
    if (data.equivalent && data.equivalent.length) {
      left.push(`<section class="detail-section"><h4>等价类</h4><div class="chip-row">${data.equivalent.map((iri) => `<code>${esc(iri)}</code>`).join("")}</div></section>`);
    }

    if (kind === "object_property" || kind === "datatype_property") {
      const domain = data.domain || [];
      const range = data.range || [];
      left.push(`<section class="detail-section"><h4>声明 domain</h4><div class="chip-row">${domain.length ? domain.map(linkButton).join("") : "—"}</div></section>`);
      left.push(`<section class="detail-section"><h4>声明 range</h4><div class="chip-row">${range.length ? range.map(linkButton).join("") : "—"}</div></section>`);
      if (data.inverse) {
        left.push(`<section class="detail-section"><h4>逆属性</h4>${linkButton({ iri: data.inverse, label: data.inverse_label || data.inverse })}</section>`);
      }
      if (data.super_properties && data.super_properties.length) {
        left.push(`<section class="detail-section"><h4>上级属性</h4><div class="chip-row">${data.super_properties.map(linkButton).join("")}</div></section>`);
      }
    }

    if (data.object_properties && data.object_properties.length) {
      right.push(`<section class="detail-section"><h4>对象属性 · ${data.object_properties.length}</h4>${relationChips(data.object_properties)}</section>`);
    }
    if (data.datatype_properties && data.datatype_properties.length) {
      right.push(`<section class="detail-section"><h4>数据属性 · ${data.datatype_properties.length}</h4>${relationChips(data.datatype_properties)}</section>`);
    }
    if (data.instances && data.instances.length) {
      right.push(`<section class="detail-section"><h4>实例 · ${data.instances.length}</h4><div class="chip-row">${data.instances.map(linkButton).join("")}</div></section>`);
    }
    if (data.attributes && data.attributes.length) {
      right.push(`<section class="detail-section"><h4>属性取值 · ${data.attributes.length}</h4>${data.attributes.map((item) => `<div class="property-card"><div><div class="p-name">${esc(item.label)}</div><div class="p-iri">${esc(item.predicate)}</div></div><div class="p-meta">${esc(item.value)}</div></div>`).join("")}</section>`);
    }
    if (data.fact_relations && data.fact_relations.length) {
      const total = data.fact_relation_count || data.fact_relations.length;
      const relationTitle = kind === "class" ? "概念关系" : "事实关系";
      right.push(`<section class="detail-section"><h4>${relationTitle} · ${total}${total > data.fact_relations.length ? "+" : ""}</h4>${data.fact_relations.map((item) => {
        const other = item.other || {};
        const text = item.direction === "in" ? `${other.label || other.iri || "—"} → 本实体` : `本实体 → ${other.label || other.iri || "—"}`;
        return `<div class="property-card"><div><div class="p-name">${esc(item.label)}</div><div class="p-iri">${esc(item.predicate)}</div></div><div class="p-meta">${esc(text)}</div></div>`;
      }).join("")}</section>`);
    }
    if (!right.length) {
      if (kind === "object_property" || kind === "datatype_property") {
        right.push('<section class="detail-section"><h4>说明</h4><p class="hint">该实体是本体中的' + (kind === "object_property" ? "对象关系" : "数据属性") + "，请参考左侧的 domain / range 定义。</p></section>");
      } else {
        right.push('<section class="detail-section"><h4>关联属性与实例</h4><p class="hint">该实体在当前激活版本中暂无可展示的对象关系、数据属性或实例。</p></section>');
      }
    }
    return `<div class="entity-detail"><div class="detail-grid"><div>${left.join("")}</div><div>${right.join("")}</div></div></div>`;
  };

  const showConcept = async (iri, container = graphDetail) => {
    if (!iri || !container) return;
    container.innerHTML = '<div class="empty empty--sm"><span class="spinner"></span> 读取实体…</div>';
    try {
      const detail = await Phantom.api(
        `/api/ontologies/${encodeURIComponent(currentId)}/concept?iri=${encodeURIComponent(iri)}`,
      );
      container.innerHTML = renderDetail(detail);
      bindDetailLinks(container);
    } catch (error) {
      container.innerHTML = `<div class="empty empty--sm">${esc(error.message)}</div>`;
    }
  };

  const loadGraph = async (focusIri = "") => {
    if (graphLoaded) {
      graph.resize();
      return;
    }
    graphLoading.classList.add("is-on");
    try {
      const params = new URLSearchParams({
        limit: limitInput ? limitInput.value : "180",
        include_data: el("graph-data")?.checked ? "true" : "false",
        include_individuals: el("graph-individuals")?.checked ? "true" : "false",
      });
      if (focusIri) params.set("focus", focusIri);
      const payload = await Phantom.api(`/api/ontologies/${encodeURIComponent(currentId)}/graph?${params}`);
      if (!graph) {
        graph = new Phantom.OntologyGraph(canvas, {
          onSelect: (node) => {
            showConcept(node.id, graphDetail);
          },
        });
      }
      graph.setData(payload);
      if (focusIri) graph.focus(focusIri);
      graphLoaded = true;
      el("graph-hint").textContent = `${payload.meta.shown_classes} 个类 · ${payload.meta.shown_individuals} 个体 · ${payload.meta.shown_relations || 0} 条关系 · ${payload.meta.edges} 条边 · 拖拽/滚轮/双击适配`;
    } catch (error) {
      Phantom.toast(error.message, "error");
    } finally {
      graphLoading.classList.remove("is-on");
    }
  };

  const graphStage = canvas ? canvas.closest(".graph-stage") : null;
  const graphFullscreenButton = el("graph-fullscreen");
  const toggleGraphFullscreen = (force) => {
    if (!graphStage) return;
    graphFullscreen = typeof force === "boolean" ? force : !graphFullscreen;
    graphStage.classList.toggle("is-graph-fullscreen", graphFullscreen);
    document.body.classList.toggle("graph-fullscreen-lock", graphFullscreen);
    if (graphFullscreenButton) {
      graphFullscreenButton.textContent = graphFullscreen ? "退出全屏" : "全屏";
      graphFullscreenButton.setAttribute("aria-pressed", graphFullscreen ? "true" : "false");
    }
    window.requestAnimationFrame(() => window.requestAnimationFrame(() => graph && graph.resize()));
  };

  if (canvas) {
    graph = new Phantom.OntologyGraph(canvas, { onSelect: (node) => showConcept(node.id, graphDetail) });
    loadGraph();
    el("graph-fit")?.addEventListener("click", () => graph.fit());
    el("graph-fit-inline")?.addEventListener("click", () => graph.fit());
    el("graph-zoom-in")?.addEventListener("click", () => graph.zoomIn());
    el("graph-zoom-out")?.addEventListener("click", () => graph.zoomOut());
    graphFullscreenButton?.addEventListener("click", () => toggleGraphFullscreen());
    el("graph-data")?.addEventListener("change", () => {
      graphLoaded = false;
      loadGraph();
    });
    el("graph-individuals")?.addEventListener("change", () => {
      graphLoaded = false;
      loadGraph();
    });
    limitInput?.addEventListener("input", () => {
      limitLabel.textContent = limitInput.value;
    });
    limitInput?.addEventListener("change", () => {
      graphLoaded = false;
      loadGraph();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && graphFullscreen) toggleGraphFullscreen(false);
    });

    const searchInput = el("graph-search");
    const runSearch = Phantom.debounce(async () => {
      const query = searchInput.value.trim();
      if (!query) return;
      try {
        const result = await Phantom.api(
          `/api/ontologies/${encodeURIComponent(currentId)}/search?q=${encodeURIComponent(query)}`,
        );
        if (!result.items.length) {
          Phantom.toast("没有匹配的实体");
          return;
        }
        const first = result.items[0];
        if (graph && graph.byId.has(first.iri)) {
          graph.focus(first.iri);
        } else if (graph) {
          graphLoaded = false;
          await loadGraph(first.iri);
        }
        showConcept(first.iri, graphDetail);
      } catch (error) {
        Phantom.toast(error.message, "error");
      }
    }, 380);
    searchInput?.addEventListener("input", runSearch);
  }

  /* ------------------------------- 实体浏览 ------------------------------- */

  const conceptSearch = el("concept-search");
  const conceptResults = el("concept-results");
  const conceptTotal = el("concept-total");
  const conceptDetail = el("concept-detail");
  const entityState = { kind: "classes", query: "", selectedIri: "" };

  const renderEntityList = (items) => {
    if (conceptTotal) conceptTotal.textContent = String(items.length);
    if (!items.length) {
      conceptResults.innerHTML = '<div class="empty empty--sm">没有匹配的实体。</div>';
      return;
    }
    conceptResults.innerHTML = items
      .map(
        (item) => `<button type="button" class="concept-result entity-item ${item.iri === entityState.selectedIri ? "is-active" : ""}" data-iri="${esc(item.iri)}">
          <span class="e-kind">${browserKind[entityState.kind] || "•"}</span>
          <span class="e-text"><strong>${esc(item.label)}</strong><small>${esc(item.local_name || "")} · ${esc(kindLabels[item.kind] || item.kind || "")}</small></span>
        </button>`,
      )
      .join("");
    conceptResults.querySelectorAll(".entity-item").forEach((button) => {
      button.addEventListener("click", () => {
        entityState.selectedIri = button.dataset.iri;
        conceptResults.querySelectorAll(".entity-item").forEach((node) => node.classList.toggle("is-active", node === button));
        showConcept(button.dataset.iri, conceptDetail);
      });
    });
  };

  const loadEntities = async () => {
    entitiesLoaded = true;
    conceptResults.innerHTML = '<div class="empty empty--sm"><span class="spinner"></span> 正在检索…</div>';
    try {
      const params = new URLSearchParams({
        kind: entityState.kind,
        q: entityState.query,
        limit: "2000",
      });
      const result = await Phantom.api(`/api/ontologies/${encodeURIComponent(currentId)}/entities?${params}`);
      renderEntityList(result.items || []);
    } catch (error) {
      conceptResults.innerHTML = `<div class="empty empty--sm">${esc(error.message)}</div>`;
    }
  };

  document.querySelectorAll(".entity-kind-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".entity-kind-tab").forEach((node) => node.classList.toggle("is-active", node === tab));
      entityState.kind = tab.dataset.kind || "classes";
      entityState.query = conceptSearch ? conceptSearch.value.trim() : "";
      entityState.selectedIri = "";
      loadEntities();
    });
  });
  conceptSearch?.addEventListener(
    "input",
    Phantom.debounce(() => {
      entityState.query = conceptSearch.value.trim();
      loadEntities();
    }, 240),
  );
  loadEntities();

  /* ------------------------------- 关系浏览 ------------------------------- */

  const relationSearch = el("relation-search");
  const relationRows = el("relation-rows");
  const relationTotal = el("relation-total");

  const renderRelationRows = (items) => {
    if (relationTotal) relationTotal.textContent = String(items.length);
    if (!items.length) {
      relationRows.innerHTML = '<tr><td colspan="3"><div class="empty empty--sm">没有匹配的关系断言。</div></td></tr>';
      return;
    }
    relationRows.innerHTML = items
      .map(
        (item) => `<tr>
          <td><strong class="r-label">${esc(item.source.label)}</strong><small class="r-local">${esc(item.source.local_name || "")}</small></td>
          <td><span class="r-predicate">${esc(item.predicate.label)}</span><small class="r-local">${esc(item.predicate.local_name || "")}</small></td>
          <td><strong class="r-label">${esc(item.target.label)}</strong><small class="r-local">${esc(item.target.local_name || "")}</small></td>
        </tr>`,
      )
      .join("");
  };

  const loadRelations = async () => {
    if (!relationRows) return;
    relationRows.innerHTML = '<tr><td colspan="3"><div class="empty empty--sm"><span class="spinner"></span> 正在读取关系断言…</div></td></tr>';
    try {
      const params = new URLSearchParams({
        q: relationSearch ? relationSearch.value.trim() : "",
        limit: "2000",
      });
      const result = await Phantom.api(`/api/ontologies/${encodeURIComponent(currentId)}/relations?${params}`);
      renderRelationRows(result.items || []);
    } catch (error) {
      relationRows.innerHTML = `<tr><td colspan="3"><div class="empty empty--sm">${esc(error.message)}</div></td></tr>`;
    }
  };

  relationSearch?.addEventListener(
    "input",
    Phantom.debounce(() => loadRelations(), 240),
  );
  loadRelations();

  /* ------------------------------- SPARQL ------------------------------- */

  const sparqlInput = el("sparql-input");
  const sparqlResult = el("sparql-result");
  const sparqlStatus = el("sparql-status");
  const exampleQuery = `PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX owl: <http://www.w3.org/2002/07/owl#>
SELECT ?类 ?标签 WHERE {
  ?类 a owl:Class ; rdfs:label ?标签 .
} ORDER BY ?标签 LIMIT 20`;
  el("sparql-example")?.addEventListener("click", () => {
    sparqlInput.value = exampleQuery;
  });
  el("sparql-run")?.addEventListener("click", async () => {
    const query = sparqlInput.value.trim();
    if (!query) return;
    sparqlResult.innerHTML = '<div class="empty empty--sm"><span class="spinner"></span> 执行中…</div>';
    sparqlStatus.textContent = "执行中…";
    try {
      const result = await Phantom.api(`/api/ontologies/${encodeURIComponent(currentId)}/sparql`, {
        method: "POST",
        body: JSON.stringify({ query }),
      });
      sparqlStatus.textContent = result.type === "ASK" ? "ASK 完成" : `${result.rows.length} 行`;
      if (result.type === "ASK") {
        sparqlResult.innerHTML = `<div class="reason-stat"><b>${result.boolean}</b><span>ASK RESULT</span></div>`;
        return;
      }
      if (!result.rows.length) {
        sparqlResult.innerHTML = '<div class="empty empty--sm">查询成功，但结果为空。</div>';
        return;
      }
      const vars = result.vars;
      sparqlResult.innerHTML = `
        <div class="table-wrap"><table>
          <thead><tr>${vars.map((v) => `<th>${esc(v)}</th>`).join("")}</tr></thead>
          <tbody>${result.rows
            .map((row) => `<tr>${vars.map((v) => `<td>${esc(row[v] ?? "")}</td>`).join("")}</tr>`)
            .join("")}</tbody>
        </table></div>`;
    } catch (error) {
      sparqlStatus.textContent = "失败";
      sparqlResult.innerHTML = `<div class="empty empty--sm">${esc(error.message)}</div>`;
    }
  });

  /* ------------------------------- 推理 ------------------------------- */

  const reasonResult = el("reason-result");
  el("reason-run")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    Phantom.setBusy(button, true, "推理中…");
    reasonResult.innerHTML = '<div class="empty empty--sm"><span class="spinner"></span> OWL-RL 闭包与业务规则运行中…</div>';
    try {
      const include = el("reason-owlrl").checked ? "true" : "false";
      const result = await Phantom.api(
        `/api/ontologies/${encodeURIComponent(currentId)}/reason?include_owlrl=${include}`,
        { method: "POST" },
      );
      const ruleItems = (result.rules || [])
        .slice(0, 20)
        .map(
          (rule) => `
          <div class="rule-item">
            <strong>${esc(rule.rule)}</strong> · ${esc(rule.subject)}
            <div>${esc(rule.conclusion)}</div>
            <small>${esc(rule.subject_iri || "")}</small>
          </div>`,
        )
        .join("");
      const sampleRows = (result.samples || [])
        .slice(0, 18)
        .map(
          (item) => `<tr><td>${esc(item.subject)}</td><td>${esc(item.predicate)}</td><td>${esc(item.object)}</td></tr>`,
        )
        .join("");
      reasonResult.innerHTML = `
        <div class="reason-grid">
          <div class="reason-stat"><b>${Phantom.fmtNum(result.before)}</b><span>断言三元组</span></div>
          <div class="reason-stat"><b>${Phantom.fmtNum(result.inferred_total)}</b><span>推断新增</span></div>
          <div class="reason-stat"><b>${Phantom.fmtNum(result.owlrl_added)}</b><span>OWL-RL 闭包</span></div>
          <div class="reason-stat"><b>${Phantom.fmtNum(result.rule_added)}</b><span>业务规则</span></div>
          <div class="reason-stat"><b>${result.duration_ms}</b><span>耗时 ms</span></div>
        </div>
        ${result.warning ? `<div class="settings-note"><p>${esc(result.warning)}</p></div>` : ""}
        <p class="hint">推理本体 <code>${esc(result.ontology_id || "")}</code> · 参与评估的业务规则 ${result.rule_evaluated ?? 0} 条</p>
        <div class="mapping-section__head"><h3>规则命中</h3><span class="hint">${result.rule_total ?? (result.rules || []).length} 条</span></div>
        <div class="rule-list">${ruleItems || '<div class="empty empty--sm">没有命中业务规则。</div>'}</div>
        <div class="mapping-section__head" style="margin-top:18px"><h3>推断三元组样本</h3><span class="hint">${(result.samples || []).length} 条</span></div>
        <div class="table-wrap"><table><thead><tr><th>Subject</th><th>Predicate</th><th>Object</th></tr></thead><tbody>${sampleRows || '<tr><td colspan="3">无</td></tr>'}</tbody></table></div>`;
    } catch (error) {
      reasonResult.innerHTML = `<div class="empty empty--sm">${esc(error.message)}</div>`;
    } finally {
      Phantom.setBusy(button, false);
    }
  });

  /* ------------------------------- 校验 ------------------------------- */

  const validateResult = el("validate-result");
  el("validate-run")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    Phantom.setBusy(button, true, "校验中…");
    validateResult.innerHTML = '<div class="empty empty--sm"><span class="spinner"></span> 正在检查本体一致性…</div>';
    try {
      const result = await Phantom.api(
        `/api/ontologies/${encodeURIComponent(currentId)}/validate`,
      );
      const checks = (result.checks || [])
        .map(
          (check) => `<span class="check-badge is-${check.status === "pass" ? "pass" : check.status === "fail" ? "fail" : "warn"}">${check.status === "pass" ? "✓" : check.status === "fail" ? "✕" : "!"} ${esc(check.name)}</span>`,
        )
        .join("");
      const issues = (result.issues || [])
        .map(
          (issue) => `
          <div class="issue issue--${esc(issue.level)}">
            <span class="issue__level">${esc(issue.level)}</span>
            <div class="issue__body">
              <strong>${esc(issue.message)}</strong>
              ${issue.subject ? `<small>${esc(issue.subject)} ${esc(issue.detail || "")}</small>` : ""}
            </div>
          </div>`,
        )
        .join("");
      validateResult.innerHTML = `
        <div class="reason-grid">
          <div class="reason-stat"><b>${result.counts.error}</b><span>错误</span></div>
          <div class="reason-stat"><b>${result.counts.warning}</b><span>警告</span></div>
          <div class="reason-stat"><b>${result.counts.info}</b><span>提示</span></div>
          <div class="reason-stat"><b>${Phantom.fmtNum(result.triples)}</b><span>三元组</span></div>
          <div class="reason-stat"><b>${result.classes}</b><span>类</span></div>
        </div>
        <div class="check-list">${checks}</div>
        <div class="issue-list">${issues || '<div class="empty empty--sm">未发现问题。</div>'}</div>`;
    } catch (error) {
      validateResult.innerHTML = `<div class="empty empty--sm">${esc(error.message)}</div>`;
    } finally {
      Phantom.setBusy(button, false);
    }
  });
})();
