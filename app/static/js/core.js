/* 魔方幻影 · 通用前端工具：API、Toast、Markdown 渲染与格式化 */
(() => {
  const Phantom = (window.Phantom = window.Phantom || {});

  Phantom.escape = (value) =>
    String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");

  Phantom.api = async (url, options = {}) => {
    const headers =
      options.body instanceof FormData
        ? { ...(options.headers || {}) }
        : { "Content-Type": "application/json", ...(options.headers || {}) };
    const response = await fetch(url, {
      headers,
      ...options,
    });
    const text = await response.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = text;
    }
    if (!response.ok) {
      if (response.status === 401 && !url.startsWith("/api/auth/")) {
        const next = `${window.location.pathname}${window.location.search}${window.location.hash}`;
        if (window.location.pathname !== "/login") {
          window.location.assign(`/login?next=${encodeURIComponent(next)}`);
        }
      }
      const detail =
        (data && (data.detail || data.message)) ||
        (typeof data === "string" ? data : `HTTP ${response.status}`);
      throw new Error(detail);
    }
    return data;
  };

  let toastTimer = 0;
  Phantom.toast = (message, type = "info") => {
    const node = document.getElementById("toast");
    if (!node) return;
    node.textContent = message;
    node.classList.toggle("is-error", type === "error");
    node.classList.add("is-show");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => node.classList.remove("is-show"), 3200);
  };

  Phantom.fmtNum = (value) => {
    const number = Number(value || 0);
    if (Math.abs(number) >= 1_000_000) return `${(number / 1_000_000).toFixed(2)}M`;
    if (Math.abs(number) >= 1_000) return `${(number / 1_000).toFixed(1)}k`;
    return Number.isInteger(number) ? String(number) : number.toFixed(1);
  };

  Phantom.shortIri = (iri) => {
    if (!iri) return "";
    return String(iri).replaceAll("#", ":").split(":").slice(-1)[0] || iri;
  };

  Phantom.debounce = (fn, wait = 260) => {
    let timer = 0;
    return (...args) => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => fn(...args), wait);
    };
  };

  Phantom.setBusy = (button, busy, busyText = "处理中…") => {
    if (!button) return;
    if (busy) {
      button.dataset.originalText = button.innerHTML;
      button.innerHTML = `<span class="spinner"></span> ${Phantom.escape(busyText)}`;
      button.disabled = true;
    } else {
      button.innerHTML = button.dataset.originalText || button.innerHTML;
      button.disabled = false;
    }
  };

  /* ------------------------------------------------------------------
     Markdown：先转义再渲染，支持标题、列表、表格、代码、引用、粗体与链接。
     ------------------------------------------------------------------ */
  Phantom.markdown = (raw) => {
    const escape = Phantom.escape;
    let text = String(raw ?? "").replaceAll("\r\n", "\n");
    const codeBlocks = [];
    text = text.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
      const index = codeBlocks.length;
      codeBlocks.push(
        `<pre class="md-code"><code>${escape(code.replace(/\n$/, ""))}</code></pre>`,
      );
      return `\u0000CODE${index}\u0000`;
    });

    const inline = (value) => {
      let result = escape(value);
      result = result.replace(/`([^`]+)`/g, "<code>$1</code>");
      result = result.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
      result = result.replace(/(^|[\s(])\*([^*\n]+)\*/g, "$1<em>$2</em>");
      result = result.replace(
        /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
        '<a class="link" href="$2" target="_blank" rel="noopener">$1</a>',
      );
      result = result.replace(/\u0000CODE(\d+)\u0000/g, (_, index) => codeBlocks[Number(index)] || "");
      return result;
    };

    const lines = text.split("\n");
    const output = [];
    let paragraph = [];
    let listType = "";
    let inCode = false;

    const flushParagraph = () => {
      if (paragraph.length) {
        output.push(`<p>${inline(paragraph.join(" "))}</p>`);
        paragraph = [];
      }
    };
    const closeList = () => {
      if (listType) {
        output.push(`</${listType}>`);
        listType = "";
      }
    };

    for (let index = 0; index < lines.length; index += 1) {
      const line = lines[index];
      if (/^```/.test(line.trim())) {
        // 未能提前匹配的代码块，原样输出为 pre
        flushParagraph();
        closeList();
        const buffer = [];
        index += 1;
        while (index < lines.length && !/^```/.test(lines[index].trim())) {
          buffer.push(lines[index]);
          index += 1;
        }
        output.push(`<pre><code>${escape(buffer.join("\n"))}</code></pre>`);
        continue;
      }
      if (!line.trim()) {
        flushParagraph();
        closeList();
        continue;
      }
      if (/^\u0000CODE\d+\u0000$/.test(line.trim())) {
        flushParagraph();
        closeList();
        output.push(inline(line.trim()));
        continue;
      }
      const heading = line.match(/^(#{1,4})\s+(.*)$/);
      if (heading) {
        flushParagraph();
        closeList();
        const level = Math.min(heading[1].length + 2, 5);
        output.push(`<h${level}>${inline(heading[2])}</h${level}>`);
        continue;
      }
      if (/^>\s?/.test(line)) {
        flushParagraph();
        closeList();
        output.push(`<blockquote>${inline(line.replace(/^>\s?/, ""))}</blockquote>`);
        continue;
      }
      const tableLine = line.trim();
      if (tableLine.startsWith("|") && tableLine.endsWith("|")) {
        flushParagraph();
        closeList();
        const rows = [tableLine];
        while (index + 1 < lines.length && lines[index + 1].trim().startsWith("|")) {
          index += 1;
          rows.push(lines[index].trim());
        }
        const cells = (row) =>
          row
            .slice(1, -1)
            .split("|")
            .map((cell) => cell.trim());
        let html = '<div class="table-wrap"><table>';
        rows.forEach((row, rowIndex) => {
          if (/^\|?[\s:-]+\|?$/.test(row.replaceAll("|", ""))) return;
          const tag = rowIndex === 0 ? "th" : "td";
          html += `<tr>${cells(row).map((cell) => `<${tag}>${inline(cell)}</${tag}>`).join("")}</tr>`;
        });
        html += "</table></div>";
        output.push(html);
        continue;
      }
      const unordered = line.match(/^\s*[-*+]\s+(.*)$/);
      const ordered = line.match(/^\s*\d+[.)]\s+(.*)$/);
      if (unordered || ordered) {
        flushParagraph();
        const wanted = unordered ? "ul" : "ol";
        if (listType !== wanted) {
          closeList();
          listType = wanted;
          output.push(`<${wanted}>`);
        }
        output.push(`<li>${inline((unordered || ordered)[1])}</li>`);
        continue;
      }
      closeList();
      paragraph.push(line.trim());
    }
    flushParagraph();
    closeList();
    return output.join("\n");
  };

  Phantom.copyText = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
      Phantom.toast("已复制到剪贴板");
    } catch {
      Phantom.toast("复制失败，请手动选择文本", "error");
    }
  };
})();
