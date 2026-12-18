"""把研判报告 Markdown 渲染为可下载的 PDF 附件。

优先使用本机 Playwright（Chromium/Edge）打印，以保留表格、标题与中文字体；
浏览器不可用时退回 fpdf2 的纯文本排版，保证至少能下载到可读的 PDF。
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import quote

from ..config import settings

logger = logging.getLogger("phantom.report_pdf")

_FOOTER = (
    '<div style="width:100%;font-size:8px;color:#94a3b8;text-align:center;'
    'padding:0 15mm;">第 <span class="pageNumber"></span> / '
    '<span class="totalPages"></span> 页</div>'
)

_CSS = """
@page { size: A4; }
* { box-sizing: border-box; }
body {
  font-family: "Microsoft YaHei", "DengXian", "SimSun", sans-serif;
  color: #1f2937;
  font-size: 10.5pt;
  line-height: 1.7;
  margin: 0;
}
h1 {
  font-size: 19pt;
  text-align: center;
  color: #0f172a;
  margin: 0 0 14pt;
  padding-bottom: 8pt;
  border-bottom: 2px solid #0e7490;
}
h2 {
  font-size: 14pt;
  color: #0e7490;
  margin: 16pt 0 7pt;
  padding-left: 8pt;
  border-left: 4px solid #0e7490;
}
h3 {
  font-size: 12pt;
  color: #155e75;
  margin: 12pt 0 5pt;
}
p { margin: 0 0 7pt; }
ul, ol { margin: 0 0 8pt; padding-left: 18pt; }
li { margin: 2pt 0; }
strong { color: #0f172a; }
table {
  width: 100%;
  border-collapse: collapse;
  margin: 8pt 0 10pt;
  font-size: 9pt;
  line-height: 1.55;
}
th, td {
  border: 1px solid #cbd5e1;
  padding: 5pt 6pt;
  vertical-align: top;
  word-break: break-word;
}
th { background: #e0f2fe; color: #0f172a; text-align: left; }
tr:nth-child(even) td { background: #f8fafc; }
blockquote {
  margin: 8pt 0;
  padding: 6pt 10pt;
  border-left: 3px solid #38bdf8;
  background: #f0f9ff;
  color: #334155;
}
code {
  font-family: Consolas, "Courier New", monospace;
  font-size: 9pt;
  background: #f1f5f9;
  padding: 1pt 3pt;
  border-radius: 3pt;
}
pre {
  background: #f1f5f9;
  padding: 8pt;
  border-radius: 4pt;
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 9pt;
}
img { max-width: 100%; }
"""


def _html_document(markdown_text: str, title: str) -> str:
    import markdown as markdown_lib

    body = markdown_lib.markdown(
        markdown_text or "",
        extensions=["tables", "fenced_code", "sane_lists", "nl2br"],
    )
    return (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<title>{title}</title><style>{_CSS}</style></head><body>{body}</body></html>"
    )


def _browser_pdf(markdown_text: str, title: str) -> bytes:
    from playwright.sync_api import sync_playwright

    temp_root = settings.db_path.parent / ".tmp" / "pdf"
    temp_root.mkdir(parents=True, exist_ok=True)
    previous_tempdir = tempfile.tempdir
    tempfile.tempdir = str(temp_root)
    previous_env = {
        key: os.environ.get(key) for key in ("TEMP", "TMP", "TMPDIR")
    }
    for key in previous_env:
        os.environ[key] = str(temp_root)
    env = {
        **os.environ,
        "TEMP": str(temp_root),
        "TMP": str(temp_root),
        "TMPDIR": str(temp_root),
    }
    errors: list[str] = []
    try:
        with sync_playwright() as playwright:
            browser = None
            for options in (
                {"headless": True, "args": ["--no-sandbox"], "env": env},
                {
                    "headless": True,
                    "channel": "msedge",
                    "args": ["--no-sandbox"],
                    "env": env,
                },
                {
                    "headless": True,
                    "channel": "chrome",
                    "args": ["--no-sandbox"],
                    "env": env,
                },
            ):
                try:
                    browser = playwright.chromium.launch(**options)
                    break
                except Exception as exc:  # pragma: no cover - 依赖本机浏览器
                    errors.append(str(exc))
            if browser is None:
                raise RuntimeError("无法启动 Chromium/Edge：" + "；".join(errors))
            try:
                context = browser.new_context(java_script_enabled=False)
                page = context.new_page()
                page.set_content(
                    _html_document(markdown_text, title),
                    wait_until="load",
                )
                return page.pdf(
                    format="A4",
                    print_background=True,
                    margin={
                        "top": "18mm",
                        "bottom": "18mm",
                        "left": "15mm",
                        "right": "15mm",
                    },
                    display_header_footer=True,
                    header_template="<span></span>",
                    footer_template=_FOOTER,
                )
            finally:
                browser.close()
    finally:
        tempfile.tempdir = previous_tempdir
        for key, value in previous_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _plain_line(line: str) -> str:
    text = line.strip()
    text = re.sub(r"^#{1,6}\s*", "", text)
    text = re.sub(r"^\s*[-*+]\s+", "- ", text)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return text.strip()


def _fpdf_pdf(markdown_text: str) -> bytes:
    from fpdf import FPDF

    font_path = None
    for candidate in (
        Path(r"C:\Windows\Fonts\simhei.ttf"),
        Path(r"C:\Windows\Fonts\Deng.ttf"),
        Path(r"C:\Windows\Fonts\msyh.ttc"),
        Path(r"C:\Windows\Fonts\simsun.ttc"),
    ):
        if candidate.exists():
            font_path = candidate
            break

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.add_page()
    family = "Helvetica"
    if font_path:
        try:
            pdf.add_font("CJK", "", str(font_path))
            family = "CJK"
        except Exception:
            family = "Helvetica"

    for raw in (markdown_text or "").splitlines():
        line = raw.strip()
        if not line:
            pdf.ln(2)
            continue
        if re.fullmatch(r"\|?[\s:|-]+\|?", line):
            continue
        text = _plain_line(line)
        if not text:
            continue
        size = 10.5
        if line.startswith("# "):
            size = 18
            text = text.replace("# ", "")
        elif line.startswith("## "):
            size = 13
            text = text.replace("## ", "")
        elif line.startswith("### "):
            size = 11.5
            text = text.replace("### ", "")
        pdf.set_font(family, size=size)
        if line.startswith("#"):
            pdf.ln(2)
        line_height = 9 if size >= 18 else 7.5 if size >= 13 else 6.5
        current = ""
        for char in text:
            if current and pdf.get_string_width(current + char) > pdf.epw:
                if pdf.get_y() + line_height > pdf.page_break_trigger:
                    pdf.add_page()
                pdf.cell(
                    0,
                    line_height,
                    current,
                    new_x="LMARGIN",
                    new_y="NEXT",
                )
                current = char
            else:
                current += char
        if current:
            if pdf.get_y() + line_height > pdf.page_break_trigger:
                pdf.add_page()
            pdf.cell(0, line_height, current, new_x="LMARGIN", new_y="NEXT")
        if line.startswith("#"):
            pdf.ln(2)
    return bytes(pdf.output())


def render_report_pdf(markdown_text: str, title: str = "研判报告") -> bytes:
    """返回报告 PDF 字节；优先浏览器排版，失败时退回 fpdf2。"""

    try:
        return _browser_pdf(markdown_text, title)
    except Exception as exc:
        logger.warning("浏览器 PDF 排版失败，改用 fpdf2 兜底：%s", exc)
        return _fpdf_pdf(markdown_text)


def content_disposition(filename: str, disposition: str = "attachment") -> str:
    """生成带 ASCII 回退与 UTF-8 文件名的 Content-Disposition。"""

    name = filename or "report"
    ascii_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", name) or "report"
    return (
        f'{disposition}; filename="{ascii_name}"; '
        f"filename*=UTF-8''{quote(name)}"
    )
