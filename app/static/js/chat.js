/* 魔方幻影 · 智能体对话（SSE 流式 + 本体上下文面板） */
(() => {
  const Phantom = window.Phantom;
  const bootNode = document.getElementById("chat-bootstrap");
  if (!bootNode) return;
  const boot = JSON.parse(bootNode.textContent);
  let session = boot.session;
  if (!session) {
    window.location.href = "/chat";
    return;
  }
  session.focus = session.focus || session.focus_json || [];
  const esc = Phantom.escape;
  const messagesNode = document.getElementById("messages");
  const input = document.getElementById("message-input");
  const sendButton = document.getElementById("send-message");
  const contextText = document.getElementById("context-text");
  const contextFill = document.getElementById("context-meter-fill");
  const contextMeterText = document.getElementById("context-meter-text");
  const traceList = document.getElementById("trace-list");
  const traceCount = document.getElementById("trace-count");
  const focusChips = document.getElementById("focus-chips");
  const mountList = document.getElementById("mount-list");
  const mountCount = document.getElementById("mount-count");
  const contextPanel = document.getElementById("context-panel");
  const budget = Number(boot.budget || 6000);
  const modes = new Map((boot.modes || []).map((mode) => [mode.id, mode]));
  let sending = false;
  let streamBuffer = "";
  let currentContext = null;
  let traceCounter = 0;
  let lastAssistantNode = null;

  /* ------------------------------ 基础渲染 ------------------------------ */

  const scrollToBottom = () => {
    messagesNode.scrollTop = messagesNode.scrollHeight;
  };

  const avatarOf = (role) => (role === "user" ? "YOU" : "MP");

  const messageNode = (role, content, meta = {}) => {
    const wrapper = document.createElement("div");
    wrapper.className = `msg msg--${role === "user" ? "user" : "assistant"}`;
    const time = (meta.created_at || new Date().toISOString()).slice(11, 16);
  const modeTag =
      role === "assistant" && meta.mode === "offline"
        ? '<span class="tag tag--amber">OFFLINE</span>'
        : role === "assistant" && meta.mode
          ? `<span class="tag tag--cyan">${esc(String(meta.mode).toUpperCase())}</span>`
          : "";
    wrapper.innerHTML = `
      <div class="msg__avatar">${avatarOf(role)}</div>
      <div class="msg__body">
        <div class="msg__meta">${role === "user" ? "YOU" : "PHANTOM"} · ${time} ${modeTag}</div>
        ${
          role === "assistant"
            ? `<details class="msg__reasoning" hidden>
                <summary class="msg__reasoning-head">
                  <span class="msg__reasoning-title">推理过程</span>
                  <span class="msg__reasoning-meta"></span>
                </summary>
                <div class="msg__reasoning-body">
                  <div class="msg__reasoning-thought"></div>
                  <div class="msg__reasoning-steps"></div>
                </div>
              </details>`
            : ""
        }
        <div class="msg__content"></div>
      </div>`;
    wrapper.querySelector(".msg__content").innerHTML = Phantom.markdown(content || "");
    messagesNode.appendChild(wrapper);
    return wrapper;
  };

  /* ------------------------------ 推理过程 ------------------------------ */

  const reasoningPanel = (node) => (node ? node.querySelector(".msg__reasoning") : null);

  const ensureReasoning = (node) => {
    const panel = reasoningPanel(node);
    if (!panel) return null;
    if (panel.hidden) panel.hidden = false;
    panel.open = true;
    return panel;
  };

  const setReasoningMeta = (node, text) => {
    const panel = ensureReasoning(node);
    if (!panel) return;
    const metaNode = panel.querySelector(".msg__reasoning-meta");
    if (metaNode) metaNode.textContent = text || "";
  };

  const appendReasoningThought = (node, delta) => {
    const panel = ensureReasoning(node);
    if (!panel) return;
    const thought = panel.querySelector(".msg__reasoning-thought");
    if (!thought) return;
    const raw = (thought.dataset.raw || "") + (delta || "");
    thought.dataset.raw = raw;
    thought.innerHTML = raw ? Phantom.markdown(raw) : "";
    setReasoningMeta(node, "模型思考中…");
  };

  const reasoningStep = (node, id, name) => {
    const panel = ensureReasoning(node);
    if (!panel) return null;
    const container = panel.querySelector(".msg__reasoning-steps");
    if (!container) return null;
    let step = container.querySelector(`.reason-step[data-id="${CSS.escape(id)}"]`);
    if (step) return step;
    step = document.createElement("details");
    step.className = "reason-step";
    step.dataset.id = id;
    step.innerHTML = `
      <summary>
        <span class="reason-step__name">${esc(name || "tool")}</span>
        <span class="reason-step__state">调用中…</span>
      </summary>
      <div class="reason-step__body">
        <div class="reason-step__label">参数</div>
        <pre class="reason-step__args"></pre>
        <div class="reason-step__label">结果</div>
        <pre class="reason-step__result"></pre>
      </div>`;
    container.appendChild(step);
    return step;
  };

  const updateReasoningStep = (
    node,
    id,
    { name = "", args, argsAppend, result, resultAppend, state = "" } = {},
  ) => {
    const step = reasoningStep(node, id, name);
    if (!step) return;
    if (args !== undefined) step.dataset.args = args || "";
    if (argsAppend) step.dataset.args = (step.dataset.args || "") + argsAppend;
    if (result !== undefined) step.dataset.result = result || "";
    if (resultAppend) {
      step.dataset.result = (step.dataset.result || "") + resultAppend;
    }
    const argsNode = step.querySelector(".reason-step__args");
    if (argsNode) {
      argsNode.textContent = (step.dataset.args || "").slice(0, 1600) || "（无参数）";
    }
    const resultNode = step.querySelector(".reason-step__result");
    if (resultNode) {
      resultNode.textContent =
        (step.dataset.result || "").slice(0, 2000) || "等待结果…";
    }
    const stateNode = step.querySelector(".reason-step__state");
    if (stateNode && state) stateNode.textContent = state;
  };

  const updateReasoningSummary = (node, steps, usage, modelLabel) => {
    const input = Number(usage?.input_tokens || 0);
    const output = Number(usage?.output_tokens || 0);
    const total = input + output;
    const parts = [];
    if (steps) parts.push(`${steps} 次工具调用`);
    if (total) {
      parts.push(`输入 ${Phantom.fmtNum(input)} / 输出 ${Phantom.fmtNum(output)} tokens`);
    }
    if (modelLabel && usage?.calls) parts.push(modelLabel);
    setReasoningMeta(node, parts.join(" · ") || "推理中…");
  };

  const renderPersistedReasoning = (node, meta) => {
    const trace = Array.isArray(meta.trace) ? meta.trace : [];
    const thought = meta.reasoning || "";
    const usage = meta.usage || {};
    if (!trace.length && !thought && !Number(usage.calls || 0)) return;
    const panel = ensureReasoning(node);
    if (!panel) return;
    const thoughtNode = panel.querySelector(".msg__reasoning-thought");
    if (thoughtNode) {
      thoughtNode.dataset.raw = thought;
      thoughtNode.innerHTML = thought ? Phantom.markdown(thought) : "";
    }
    const container = panel.querySelector(".msg__reasoning-steps");
    if (container) container.innerHTML = "";
    trace.forEach((entry, index) => {
      const id = entry.id || `step-${index}`;
      reasoningStep(node, id, entry.name || "tool");
      updateReasoningStep(node, id, {
        args: entry.args || "",
        result: entry.result || "",
        state: entry.result ? "已完成" : "已调用",
      });
    });
    const modelLabel =
      meta.llm && meta.llm.model
        ? [meta.llm.provider, meta.llm.model].filter(Boolean).join(" · ")
        : "";
    updateReasoningSummary(node, trace.length, usage, modelLabel);
  };

  const addReportBar = (node, report) => {
    if (!node || !report || node.dataset.reportBar === "1") return;
    const body = node.querySelector(".msg__body");
    const content = node.querySelector(".msg__content");
    if (!body || !content) return;
    node.classList.add("msg--report");
    node.dataset.reportBar = "1";
    const downloads = report.downloads || {};
    const usage = report.usage || {};
    const tokenTotal =
      Number(usage.input_tokens || 0) + Number(usage.output_tokens || 0);
    const generatedBy =
      report.generated_by === "llm"
        ? "LLM 生成"
        : report.generated_by === "offline"
          ? "离线规则生成（未调用大模型）"
          : "";
    const generation = [generatedBy, report.model, tokenTotal ? `${tokenTotal} tokens` : ""]
      .filter(Boolean)
      .join(" · ");
    const missing = (report.sections_missing || []).length
      ? `<span class="msg__report-warn">缺少章节：${esc(report.sections_missing.join("、"))}</span>`
      : "";
    const pdfHref =
      downloads.pdf ||
      (report.report_id
        ? `/api/chat/reports/${encodeURIComponent(report.report_id)}?format=pdf&download=true`
        : report.case_id
          ? `/api/bank/reports/${encodeURIComponent(report.case_id)}?format=pdf&download=true`
          : "");
    const attachmentName =
      report.pdf_file_name ||
      `${report.enterprise_name || "企业"} · 研判报告.pdf`;
    const barHtml = (attachment) => `
      <span class="msg__report-label">${attachment ? "📎 研判报告附件" : "▤ 研判报告"}</span>
      ${
        attachment
          ? `<span class="msg__report-file">${esc(attachmentName)}</span>`
          : `<span class="msg__report-meta">${esc(report.report_no || "")} · ${esc(report.enterprise_name || "")} · ${esc(report.grade_label || "")}</span>`
      }
      ${generation ? `<span class="msg__report-gen">${esc(generation)}</span>` : ""}
      ${missing}
      <span class="msg__report-links">
        ${pdfHref ? `<a class="msg__report-download" href="${esc(pdfHref)}" download>⬇ 下载 PDF</a>` : ""}
        ${downloads.markdown ? `<a class="msg__report-download" href="${esc(downloads.markdown)}" download>⬇ 下载 Markdown</a>` : ""}
        ${downloads.json ? `<a href="${esc(downloads.json)}" target="_blank" rel="noopener">报告 JSON</a>` : ""}
      </span>`;
    const topBar = document.createElement("div");
    topBar.className = "msg__report-bar msg__report-bar--top";
    topBar.innerHTML = barHtml(false);
    const bottomBar = document.createElement("div");
    bottomBar.className = "msg__report-bar msg__report-bar--bottom";
    bottomBar.innerHTML = barHtml(true);
    body.insertBefore(topBar, content);
    body.appendChild(bottomBar);
  };

  const moveReportAttachmentToEnd = (node) => {
    const attachment = node?.querySelector(".msg__report-bar--bottom");
    const body = node?.querySelector(".msg__body");
    if (attachment && body) body.appendChild(attachment);
  };

  const renderMessages = () => {
    messagesNode.innerHTML = "";
    if (!boot.messages.length) {
      const empty = document.createElement("div");
      empty.className = "chat-empty";
      empty.innerHTML = `
        <span class="chat-empty__icon">◈</span>
        <h2>从本体出发，问一个真问题</h2>
        <p>我会先选择相关本体与概念，再调用 SQLite / SPARQL 工具取证。每个结论都可以回到概念 IRI 与数据行。</p>
        <div class="composer-prompts" style="justify-content:center;flex-wrap:wrap;margin-top:14px">
          ${(boot.modes || []).slice(0, 3).map((mode) => `<span class="chip">${esc(mode.label)} · ${esc(mode.hint)}</span>`).join("")}
        </div>`;
      messagesNode.appendChild(empty);
      return;
    }
    boot.messages.forEach((message) => {
      const node = messageNode(message.role, message.content, message.meta || {});
      if (message.role === "assistant" && message.meta) {
        renderPersistedReasoning(node, message.meta);
      }
      if (message.role === "assistant" && message.meta && message.meta.report) {
        addReportBar(node, message.meta.report);
      }
      if (message.role === "assistant" && message.meta && message.meta.context) {
        const flag = document.createElement("div");
        flag.className = "msg__flag";
        flag.textContent = `◈ 已注入 ${message.meta.context.token_estimate || 0} tokens 本体上下文`;
        flag.addEventListener("click", () => {
          currentContext = message.meta.context;
          showContext(currentContext);
          contextPanel.classList.add("is-open");
        });
        node.querySelector(".msg__body").appendChild(flag);
      }
      if (message.role === "assistant" && message.meta && message.meta.report) {
        moveReportAttachmentToEnd(node);
      }
    });
    scrollToBottom();
  };

  const showContext = (pack) => {
    if (!pack) return;
    currentContext = pack;
    const text = pack.text || pack.fullText || "（本轮未注入本体上下文）";
    contextText.textContent = text || "（本轮未注入本体上下文）";
    const chars = pack.char_count || text.length || 0;
    const tokens = pack.token_estimate || Math.round(chars * 0.6);
    contextFill.style.width = `${Math.min(100, (chars / budget) * 100)}%`;
    contextMeterText.textContent = `${Phantom.fmtNum(chars)} / ${Phantom.fmtNum(budget)} 字符 · ~${Phantom.fmtNum(tokens)} tokens`;
    focusChips.innerHTML = "";
    (pack.hits || []).forEach((hit) => {
      const chip = document.createElement("span");
      chip.className = "chip chip--focus";
      chip.innerHTML = `${esc(hit.label)} <button class="chip__x" aria-label="移除">×</button>`;
      chip.querySelector(".chip__x").addEventListener("click", () => {
        removeFocus(hit.iri);
      });
      focusChips.appendChild(chip);
    });
    if (!(pack.hits || []).length) {
      focusChips.innerHTML = '<span class="focus-empty">本轮自动选择；发送问题后可查看命中概念。</span>';
    }
    (pack.ontology_ids || []).forEach((id) => {
      const checkbox = mountList.querySelector(`input[value="${CSS.escape(id)}"]`);
      if (checkbox && !checkbox.checked) checkbox.checked = true;
    });
    updateMountCount();
  };

  /* ------------------------------ 会话设置 ------------------------------ */

  const checkedOntologies = () =>
    Array.from(mountList.querySelectorAll("input[type=checkbox]:checked")).map((item) => item.value);

  const updateMountCount = () => {
    const count = checkedOntologies().length;
    mountCount.textContent = `${count}/${mountList.querySelectorAll("input").length}`;
    const modeLabels = { auto: "自动选择", pinned: "固定焦点", strict: "严格限定", off: "关闭注入" };
    document.getElementById("chat-sub").textContent =
      `挂载 ${count} 个本体 · ${modeLabels[document.getElementById("context-mode").value] || "自动选择"} · ${modes.get(document.getElementById("analysis-mode").value)?.label || "综合研判"}`;
  };

  const patchSession = async (fields) => {
    try {
      session = await Phantom.api(`/api/chat/sessions/${encodeURIComponent(session.id)}`, {
        method: "PATCH",
        body: JSON.stringify(fields),
      });
      if (fields.ontology_ids) {
        Phantom.toast("本体挂载已更新，上下文记忆已重置");
      }
    } catch (error) {
      Phantom.toast(error.message, "error");
    }
  };

  mountList.querySelectorAll("input").forEach((checkbox) => {
    checkbox.addEventListener("change", () => {
      updateMountCount();
      patchSession({ ontology_ids: checkedOntologies() });
    });
  });

  document.getElementById("context-mode").addEventListener("change", (event) => {
    patchSession({ context_mode: event.target.value });
    updateMountCount();
  });

  document.getElementById("analysis-mode").addEventListener("change", (event) => {
    patchSession({ analysis_mode: event.target.value });
    updateMountCount();
  });

  const removeFocus = (iri) => {
    const next = (session.focus || []).filter((item) => item !== iri);
    session.focus = next;
    patchSession({ focus: next });
    focusChips.querySelectorAll(".chip--focus").forEach((chip) => {
      if (chip.textContent.includes(iri.split("#").pop())) chip.remove();
    });
  };

  /* ------------------------------ 工具轨迹 ------------------------------ */

  const clearTrace = () => {
    traceList.innerHTML = "";
    traceCounter = 0;
    traceCount.textContent = "0";
  };

  const addTrace = (id, name) => {
    traceCounter += 1;
    traceCount.textContent = String(traceCounter);
    const item = document.createElement("div");
    item.className = "trace-item";
    item.dataset.id = id;
    item.innerHTML = `
      <div class="trace-item__head"><span>${esc(name)}</span><span class="trace-item__state">运行中…</span></div>
      <div class="trace-item__body">等待结果</div>`;
    traceList.appendChild(item);
    return item;
  };

  const updateTrace = (id, text, state) => {
    const item = traceList.querySelector(`.trace-item[data-id="${CSS.escape(id)}"]`);
    if (!item) return;
    const stateNode = item.querySelector(".trace-item__state");
    const bodyNode = item.querySelector(".trace-item__body");
    if (stateNode) stateNode.textContent = state || "完成";
    if (bodyNode && text) bodyNode.textContent = text.slice(0, 400);
  };

  /* ------------------------------ 发送 ------------------------------ */

  const setSending = (value) => {
    sending = value;
    sendButton.disabled = value;
    if (value) {
      sendButton.innerHTML = '<span class="spinner"></span> 推理中';
    } else {
      sendButton.innerHTML = '发送 <span class="btn__arrow">→</span>';
    }
  };

  const autosize = () => {
    input.style.height = "auto";
    input.style.height = `${Math.min(160, input.scrollHeight)}px`;
  };

  input.addEventListener("input", autosize);

  const send = async (text) => {
    const message = (text ?? input.value).trim();
    if (!message || sending) return;
    if (!session) return;
    input.value = "";
    autosize();
    const empty = messagesNode.querySelector(".chat-empty");
    if (empty) empty.remove();
    messageNode("user", message, { created_at: new Date().toISOString() });
    scrollToBottom();
    setSending(true);
    clearTrace();
    streamBuffer = "";
    const assistant = messageNode("assistant", "正在构建本体上下文…", { created_at: new Date().toISOString() });
    lastAssistantNode = assistant;
    const contentNode = assistant.querySelector(".msg__content");
    const metaNode = assistant.querySelector(".msg__meta");
    metaNode.innerHTML = `PHANTOM · ${new Date().toISOString().slice(11, 16)} <span class="tag tag--cyan">STREAM</span>`;
    scrollToBottom();

    let notice = "";
    const traceState = {
      usage: { input_tokens: 0, output_tokens: 0, calls: 0 },
      modelLabel:
        boot.llm && boot.llm.configured
          ? [boot.llm.provider_label || boot.llm.provider, boot.llm.model]
              .filter(Boolean)
              .join(" · ")
          : "",
    };
    try {
      const response = await fetch(`/api/chat/sessions/${encodeURIComponent(session.id)}/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message }),
      });
      if (!response.ok || !response.body) {
        const payload = await response.json().catch(() => ({}));
        throw new Error(payload.detail || `HTTP ${response.status}`);
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let finished = false;
      while (!finished) {
        const chunk = await reader.read();
        finished = chunk.done;
        buffer += decoder.decode(chunk.value || new Uint8Array(), { stream: !finished });
        const blocks = buffer.split("\n\n");
        buffer = blocks.pop() || "";
        blocks.forEach((block) => {
          const line = block.split("\n").find((item) => item.startsWith("data: "));
          if (!line) return;
          let event;
          try {
            event = JSON.parse(line.slice(6));
          } catch {
            return;
          }
          handleEvent(event, contentNode, assistant, {
            setNotice: (value) => { notice = value; },
            state: traceState,
          });
        });
      }
      const panel = reasoningPanel(assistant);
      if (panel && !panel.hidden) {
        updateReasoningSummary(
          assistant,
          assistant.querySelectorAll(".reason-step").length,
          traceState.usage,
          traceState.modelLabel,
        );
      }
      const finalText = streamBuffer.trim();
      contentNode.innerHTML = Phantom.markdown(finalText || "（本轮无文本输出）");
      const flag = document.createElement("div");
      flag.className = "msg__flag";
      flag.textContent = notice || `◈ 已注入 ${currentContext ? currentContext.token_estimate || 0 : 0} tokens 本体上下文`;
      if (currentContext) {
        flag.style.cursor = "pointer";
        flag.addEventListener("click", () => {
          showContext(currentContext);
          contextPanel.classList.add("is-open");
        });
      }
      assistant.querySelector(".msg__body").appendChild(flag);
      moveReportAttachmentToEnd(assistant);
      metaNode.innerHTML = `PHANTOM · ${new Date().toISOString().slice(11, 16)} <span class="tag tag--cyan">DONE</span>`;
      scrollToBottom();
      updateSessionList();
    } catch (error) {
      contentNode.innerHTML = `<p style="color:#fecdd3">对话失败：${esc(error.message)}</p>`;
      Phantom.toast(error.message, "error");
    } finally {
      setSending(false);
      scrollToBottom();
    }
  };

  const handleEvent = (event, contentNode, assistant, helpers) => {
    switch (event.type) {
      case "open":
        break;
      case "start":
        ensureReasoning(assistant);
        setReasoningMeta(assistant, "模型开始推理…");
        break;
      case "context":
        if (event.context) {
          currentContext = event.context;
          showContext(event.context);
        }
        break;
      case "text":
        streamBuffer += event.delta || "";
        contentNode.innerHTML = Phantom.markdown(streamBuffer);
        scrollToBottom();
        break;
      case "thinking":
        appendReasoningThought(assistant, event.delta || "");
        break;
      case "tool_call": {
        addTrace(event.id, event.name || "tool");
        updateReasoningStep(assistant, event.id, {
          name: event.name || "tool",
          state: "调用中…",
        });
        setReasoningMeta(assistant, `正在调用工具：${event.name || "tool"}…`);
        break;
      }
      case "tool_call_delta":
        updateReasoningStep(assistant, event.id, {
          argsAppend: event.delta || "",
          state: "生成参数…",
        });
        updateTrace(event.id, event.delta, "生成参数…");
        break;
      case "tool_call_end":
        updateReasoningStep(assistant, event.id, {
          args: event.args || undefined,
          state: "等待结果…",
        });
        break;
      case "tool_result_start":
        updateReasoningStep(assistant, event.id, { state: "获取结果…" });
        break;
      case "tool_result":
        updateReasoningStep(assistant, event.id, {
          resultAppend: event.delta || "",
          state: "返回结果…",
        });
        updateTrace(event.id, event.delta, "返回结果…");
        break;
      case "tool_result_end": {
        const finished = event.state === "success" ? "✓ 完成" : "✕ 失败";
        updateReasoningStep(assistant, event.id, { state: finished });
        updateTrace(event.id, "", event.state === "success" ? "✓ 完成" : "✕ 失败");
        break;
      }
      case "report":
        addReportBar(assistant, event.report);
        setReasoningMeta(assistant, "报告已生成，可下载 Markdown / JSON");
        break;
      case "notice":
        Phantom.toast(event.message || "提示");
        helpers.setNotice(event.message || "");
        break;
      case "usage":
        if (helpers.state && helpers.state.usage) {
          const usage = helpers.state.usage;
          usage.input_tokens += Number(event.input_tokens || 0);
          usage.output_tokens += Number(event.output_tokens || 0);
          usage.calls += 1;
          updateReasoningSummary(
            assistant,
            assistant.querySelectorAll(".reason-step").length,
            usage,
            helpers.state.modelLabel,
          );
        }
        break;
      case "error":
        throw new Error(event.message || "对话失败");
      case "reply_end":
      case "done":
        break;
      default:
        break;
    }
  };

  sendButton.addEventListener("click", () => send());
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      send();
    }
  });
  document.querySelectorAll("[data-prompt]").forEach((button) => {
    button.addEventListener("click", () => {
      input.value = button.dataset.prompt;
      autosize();
      input.focus();
    });
  });

  /* ------------------------------ 会话操作 ------------------------------ */

  const deleteSession = async (button) => {
    const row = button.closest(".session-row");
    if (!row) return;
    const sessionId = row.dataset.id || "";
    if (!sessionId) return;
    if (sending && session.id === sessionId) {
      Phantom.toast("请等待当前回复结束后再删除该对话", "error");
      return;
    }
    const title =
      row.querySelector(".session-item__title")?.textContent.trim() || "未命名对话";
    if (!window.confirm(`删除对话「${title}」？\n该对话的消息与报告将一并删除，且无法恢复。`)) return;
    button.disabled = true;
    try {
      await Phantom.api(`/api/chat/sessions/${encodeURIComponent(sessionId)}`, {
        method: "DELETE",
      });
      if (session.id === sessionId) {
        window.location.href = "/chat";
        return;
      }
      row.remove();
      Phantom.toast("对话已删除");
    } catch (error) {
      button.disabled = false;
      Phantom.toast(error.message, "error");
    }
  };

  document.querySelectorAll(".session-row__delete").forEach((button) => {
    button.addEventListener("click", () => deleteSession(button));
  });

  document.getElementById("new-session").addEventListener("click", async () => {
    try {
      const created = await Phantom.api("/api/chat/sessions", {
        method: "POST",
        body: JSON.stringify({
          title: "新的本体对话",
          ontology_ids: checkedOntologies(),
          context_mode: document.getElementById("context-mode").value,
          analysis_mode: document.getElementById("analysis-mode").value,
          focus: session.focus || [],
        }),
      });
      window.location.href = `/chat/${created.id}`;
    } catch (error) {
      Phantom.toast(error.message, "error");
    }
  });

  document.getElementById("clear-chat").addEventListener("click", async () => {
    if (!window.confirm("清空当前会话的消息与智能体记忆？")) return;
    try {
      await Phantom.api(`/api/chat/sessions/${encodeURIComponent(session.id)}/clear`, { method: "POST" });
      boot.messages = [];
      renderMessages();
      currentContext = null;
      contextText.textContent = "发送问题后，这里显示注入模型的本体上下文。";
      contextFill.style.width = "0%";
      contextMeterText.textContent = "等待构建";
      clearTrace();
      Phantom.toast("会话已清空");
    } catch (error) {
      Phantom.toast(error.message, "error");
    }
  });

  document.getElementById("toggle-config").addEventListener("click", () => {
    contextPanel.classList.toggle("is-open");
  });
  document.getElementById("close-config").addEventListener("click", () => {
    contextPanel.classList.remove("is-open");
  });

  document.getElementById("preview-context").addEventListener("click", async () => {
    const question = input.value.trim() || "这个本体包含哪些概念与数据映射？";
    const button = document.getElementById("preview-context");
    button.textContent = "构建中…";
    try {
      const pack = await Phantom.api("/api/ontologies/context/preview", {
        method: "POST",
        body: JSON.stringify({
          question,
          ontology_ids: checkedOntologies(),
          focus: session.focus || [],
          mode: document.getElementById("context-mode").value,
          analysis_mode: document.getElementById("analysis-mode").value,
          budget,
        }),
      });
      showContext(pack);
    } catch (error) {
      Phantom.toast(error.message, "error");
    } finally {
      button.textContent = "刷新预览";
    }
  });

  const updateSessionList = () => {
    document.querySelectorAll(".session-item").forEach((item) => {
      if (item.dataset.id === session.id) {
        item.querySelector(".session-item__meta").textContent = `${boot.messages.length + 2} 条 · 刚刚`;
      }
    });
  };

  /* ------------------------------ 初始化 ------------------------------ */

  const params = new URLSearchParams(window.location.search);
  const presetQuestion = params.get("q");
  const autoSend = params.get("send") === "1";
  if (presetQuestion) {
    input.value = presetQuestion;
    autosize();
    input.focus();
  }
  if (boot.messages.length) {
    renderMessages();
  } else {
    renderMessages();
  }
  updateMountCount();
  if (session.focus && session.focus.length) {
    focusChips.innerHTML = session.focus
      .map(
        (iri) =>
          `<span class="chip chip--focus" data-iri="${esc(iri)}">${esc(iri.split("#").pop())} <button class="chip__x" aria-label="移除">×</button></span>`,
      )
      .join("");
    focusChips.querySelectorAll(".chip__x").forEach((button, index) => {
      button.addEventListener("click", () => removeFocus(session.focus[index]));
    });
  }
  input.focus();
  if (autoSend && presetQuestion) {
    window.setTimeout(() => {
      window.history.replaceState({}, "", window.location.pathname);
      send(presetQuestion);
    }, 650);
  }
  // 首次进入时自动生成一次上下文预览，右侧面板不再是空的。
  window.setTimeout(() => {
    document.getElementById("preview-context")?.click();
  }, 350);
})();
