"""Render paper/SEAL_paper.md + inline vector SVGs to a clean academic PDF via Headless Chrome."""

from __future__ import annotations

import html
import re
import subprocess
from pathlib import Path

PAPER_DIR = Path(__file__).resolve().parent
MD_PATH = PAPER_DIR / "SEAL_paper.md"
HTML_PATH = PAPER_DIR / "SEAL_paper.html"
PDF_PATH = PAPER_DIR / "SEAL_paper.pdf"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def _inline(text: str) -> str:
    # Links [label](url)
    escaped = html.escape(text, quote=False)
    # Inline code
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    # Bold & italic
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", escaped)
    # Inline math delimiters (keep clean readable text)
    escaped = re.sub(r"\$([^$]+)\$", r'<span class="math">\1</span>', escaped)
    # Markdown links
    escaped = re.sub(
        r"\[([^\]]+)\]\(([^)]+)\)",
        r'<a href="\2">\1</a>',
        escaped,
    )
    return escaped


def _md_to_html(md: str) -> str:
    lines = md.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # Blank line
        if not stripped:
            i += 1
            continue

        # Code / mermaid fence
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            i += 1
            buf = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            label = f" ({lang})" if lang else ""
            out.append(f'<pre class="codeblock" data-lang="{html.escape(label)}"><code>{html.escape(chr(10).join(buf))}</code></pre>')
            continue

        # Display math block $$ ... $$
        if stripped.startswith("$$"):
            if stripped.endswith("$$") and len(stripped) > 4:
                out.append(f'<div class="math-block">{html.escape(stripped[2:-2].strip())}</div>')
                i += 1
                continue
            i += 1
            buf = []
            while i < len(lines) and not lines[i].strip().endswith("$$"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append(f'<div class="math-block">{html.escape(" ".join(s.strip() for s in buf))}</div>')
            continue

        # Embedded SVG image ![alt](path)
        m_img = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
        if m_img:
            alt, src = m_img.group(1), m_img.group(2)
            svg_path = (PAPER_DIR / src).resolve()
            if svg_path.exists() and svg_path.suffix == ".svg":
                svg_data = svg_path.read_text(encoding="utf-8")
                out.append(f'<figure>{svg_data}<figcaption>{_inline(alt)}</figcaption></figure>')
            else:
                out.append(f'<figure><img src="{html.escape(src)}" alt="{html.escape(alt)}"/><figcaption>{_inline(alt)}</figcaption></figure>')
            i += 1
            continue

        # Horizontal rule
        if re.fullmatch(r"-{3,}|\*{3,}", stripped):
            out.append("<hr/>")
            i += 1
            continue

        # Headings
        m_h = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m_h:
            lvl = len(m_h.group(1))
            cls = ' class="paper-title"' if lvl == 1 else ""
            out.append(f"<h{lvl}{cls}>{_inline(m_h.group(2))}</h{lvl}>")
            i += 1
            continue

        # Markdown table
        if "|" in stripped and i + 1 < len(lines) and re.match(r"^\|?[\s:\-|]+\|?$", lines[i + 1].strip()):
            header = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and "|" in lines[i].strip() and lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            th = "".join(f"<th>{_inline(c)}</th>" for c in header)
            trs = "".join(
                "<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>"
                for r in rows
            )
            out.append(f"<table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>")
            continue

        # Blockquote
        if stripped.startswith(">"):
            buf = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip().lstrip(">").strip())
                i += 1
            out.append(f'<blockquote>{_inline(" ".join(buf))}</blockquote>')
            continue

        # Lists
        if re.match(r"^([-*]|\d+\.)\s+", stripped):
            ordered = bool(re.match(r"^\d+\.\s+", stripped))
            tag = "ol" if ordered else "ul"
            items = []
            while i < len(lines) and re.match(r"^\s*([-*]|\d+\.)\s+", lines[i]):
                item = re.sub(r"^\s*([-*]|\d+\.)\s+", "", lines[i]).strip()
                items.append(f"<li>{_inline(item)}</li>")
                i += 1
            out.append(f"<{tag}>{''.join(items)}</{tag}>")
            continue

        # Paragraph
        buf = [stripped]
        i += 1
        while i < len(lines):
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith(("#", ">", "```", "$$", "!["))
                or re.match(r"^([-*]|\d+\.)\s+", nxt)
                or re.fullmatch(r"-{3,}|\*{3,}", nxt)
            ):
                break
            buf.append(nxt)
            i += 1
        out.append(f'<p>{_inline(" ".join(buf))}</p>')

    return "\n".join(out)


CSS = """
@page { size: letter; margin: 0.65in 0.65in; }
body {
  font-family: Georgia, "Times New Roman", serif;
  font-size: 9.8pt;
  line-height: 1.42;
  color: #111827;
  max-width: 7.2in;
  margin: 0 auto;
}
h1.paper-title {
  font-size: 18pt;
  line-height: 1.2;
  text-align: center;
  margin: 0 0 12pt 0;
  color: #0f172a;
}
h2 {
  font-size: 12pt;
  border-bottom: 1px solid #cbd5e1;
  padding-bottom: 2pt;
  margin-top: 14pt;
  margin-bottom: 6pt;
  color: #0f172a;
  page-break-after: avoid;
}
h3 { font-size: 10.5pt; margin-top: 10pt; margin-bottom: 4pt; color: #1e293b; page-break-after: avoid; }
h4 { font-size: 10pt; margin-top: 8pt; margin-bottom: 3pt; color: #334155; }
p { margin: 0 0 6pt 0; text-align: justify; }
code { font-family: "SFMono-Regular", Menlo, monospace; font-size: 8.3pt; background: #f1f5f9; padding: 0.5pt 2.5pt; border-radius: 2pt; }
pre.codeblock { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 3pt; padding: 6pt 8pt; overflow-x: auto; font-size: 7.6pt; line-height: 1.32; page-break-inside: avoid; }
pre.codeblock code { background: none; padding: 0; }
.math { font-family: "Times New Roman", Georgia, serif; font-style: italic; }
.math-block { background: #f8fafc; border-left: 2.5px solid #0284c7; padding: 6pt 10pt; margin: 7pt 0; font-family: "Times New Roman", Georgia, serif; font-size: 9.5pt; text-align: center; page-break-inside: avoid; }
table { width: 100%; border-collapse: collapse; margin: 8pt 0; font-size: 8.2pt; page-break-inside: avoid; }
th, td { border: 1px solid #cbd5e1; padding: 3.5pt 5pt; text-align: left; }
th { background: #f1f5f9; font-weight: 700; color: #0f172a; }
blockquote { border-left: 3px solid #64748b; margin: 7pt 0; padding: 3pt 10pt; color: #334155; background: #f8fafc; }
figure { margin: 10pt auto; text-align: center; page-break-inside: avoid; }
figure svg { max-width: 100%; height: auto; border: 1px solid #e2e8f0; border-radius: 3pt; background: #ffffff; }
figcaption { font-size: 8.2pt; color: #475569; margin-top: 3pt; font-style: italic; }
ul, ol { margin: 4pt 0 7pt 16pt; padding: 0; }
li { margin-bottom: 2.5pt; }
hr { border: none; border-top: 1px solid #e2e8f0; margin: 10pt 0; }
a { color: #0369a1; text-decoration: none; }
"""


def main() -> None:
    md = MD_PATH.read_text(encoding="utf-8")
    body = _md_to_html(md)
    doc = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'/>"
        "<title>SEAL+CARL Research Paper</title>"
        f"<style>{CSS}</style></head><body>{body}</body></html>"
    )
    HTML_PATH.write_text(doc, encoding="utf-8")
    subprocess.run(
        [
            CHROME,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--no-pdf-header-footer",
            f"--print-to-pdf={PDF_PATH}",
            HTML_PATH.as_uri(),
        ],
        check=True,
    )
    print(f"Generated {PDF_PATH} ({PDF_PATH.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
