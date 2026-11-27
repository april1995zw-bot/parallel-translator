#!/usr/bin/env python3
"""
build_pdf.py - Step 3 of the epub-parallel-translator workflow for PDF sources.

Reads translations/*.json from WORKDIR (the same format build_epub.py uses)
and typesets a parallel-text PDF: each source paragraph is set in gray above
its translation, headings carry the original as a small subtitle, footnotes
and marginal notes are styled apart, and the reference list detected at
extraction time is re-emitted verbatim (references are not translated).
Headings become PDF bookmarks automatically.

Usage:
    python3 build_pdf.py WORKDIR OUTPUT.pdf [--lang zh-CN] [--title "译名"]
                        [--layout parallel|translation-only] [--allow-missing]

translations/*.json format (any number of files, merged):
    {"pt-seg-000001": "译文一", "pt-seg-000002": "译文二", ...}
  or the same shape as a batch file with a "translation" field per segment:
    {"segments": [{"id": "pt-seg-000001", "translation": "译文一"}, ...]}

Requires: python3 >= 3.8, weasyprint  (pip install weasyprint)
"""
import argparse
import html
import json
import sys
from pathlib import Path

LANG = "zh-CN"

CSS = """
@page {
  size: A4;
  margin: 20mm 18mm 18mm 18mm;
  @top-center {
    content: string(doctitle);
    font-family: "Times New Roman", Georgia, serif;
    font-size: 7.5pt; color: #999;
  }
  @bottom-center {
    content: counter(page) " / " counter(pages);
    font-family: "Times New Roman", Georgia, serif;
    font-size: 8pt; color: #888;
  }
}
@page :first { @top-center { content: none; } }

html { font-size: 10.5pt; }
body {
  font-family: "Times New Roman", "Songti SC", "Noto Serif CJK SC", "SimSun",
               "Hiragino Sans GB", serif;
  color: #222; line-height: 1.55; text-align: justify;
}

h1 { string-set: doctitle content(); }
.tr-title { string-set: doctitle content(); }

.title-block { text-align: left; border-bottom: 2.5pt solid #2c4a3b;
               padding-bottom: 6mm; margin: 0 0 6mm; }
.title-block .tr-title {
  font-family: "Hiragino Sans GB", "PingFang SC", "Noto Sans CJK SC",
               "Microsoft YaHei", sans-serif;
  font-size: 17pt; font-weight: 700; color: #1d3a2c; line-height: 1.4;
  margin: 0 0 3mm;
}
.title-block .orig-title { font-family: "Times New Roman", Georgia, serif;
  font-style: italic; font-size: 10pt; color: #666; line-height: 1.45;
  margin: 0; }

h1.doc-heading, h2, h3, h4 {
  font-family: "Hiragino Sans GB", "PingFang SC", "Noto Sans CJK SC",
               "Microsoft YaHei", sans-serif;
  text-align: left; line-height: 1.35; margin: 0 0 0.5mm;
}
.heading-group { page-break-after: avoid; margin: 7mm 0 3mm; }
h1.doc-heading { font-size: 15pt; color: #1d3a2c; }
h2 { font-size: 13pt; color: #1d3a2c; border-left: 4pt solid #2c4a3b; padding-left: 3mm; }
h3 { font-size: 11pt; color: #35594a; }
h4 { font-size: 10.5pt; color: #35594a; }
.orig-heading { font-family: "Times New Roman", Georgia, serif;
  font-style: italic; font-weight: 400; font-size: 8pt; color: #999;
  margin: 0 0 1mm; text-align: left; }

.pair { margin: 0 0 3.5mm; }
.pair .src { font-family: "Times New Roman", Georgia, serif;
  font-size: 8.8pt; color: #8a8a8a; line-height: 1.45;
  margin: 0 0 1mm; text-align: justify; }
.pair .tr { margin: 0; color: #222; }

.pair.footnote-pair { margin: 0 0 3mm 6mm; padding-left: 3mm;
                      border-left: 1.5pt solid #ddd; }
.pair.footnote-pair .src, .pair.footnote-pair .tr { font-size: 8.8pt; }
.pair.footnote-pair .src { color: #999; }
.pair.footnote-pair .tr { color: #333; }

.marginals { margin: 1mm 0 5mm; border-left: 2pt solid #e2e2e2;
             padding-left: 3mm; }
.marginals .pair { margin: 0 0 1mm; }
.marginals .src { font-size: 7.8pt; color: #aaa; margin: 0; }
.marginals .tr { font-size: 7.8pt; color: #888; margin: 0; }

.refs { margin-top: 4mm; }
.refs p { font-family: "Times New Roman", Georgia, serif;
  font-size: 8.5pt; color: #555; line-height: 1.45; margin: 0 0 1.8mm;
  text-align: left; }
.refs-note { font-size: 8pt; color: #999; margin: 0 0 3mm; }

.layout-translation-only .src { display: none; }
"""


def esc(t):
    return html.escape(t or "", quote=False)


def load_translations(work):
    merged = {}
    for path in sorted((work / "translations").glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            sys.exit(f"Invalid JSON in {path}: {e}")
        if isinstance(data, dict) and "segments" in data:
            for s in data["segments"]:
                if s.get("translation") is not None:
                    merged[s["id"]] = s["translation"]
        elif isinstance(data, dict):
            merged.update({k: v for k, v in data.items() if isinstance(v, str)})
    return merged


def load_segments(work):
    segs = []
    with (work / "segments.jsonl").open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                segs.append(json.loads(line))
    return segs


def heading_html(seg, tr):
    lvl = min(int(seg["tag"][1]), 4)
    cls = "doc-heading" if seg["tag"] == "h1" else ""
    if tr:
        return (f'<div class="heading-group"><h{lvl} class="{cls}">{esc(tr)}</h{lvl}>'
                f'<p class="orig-heading">{esc(seg["text"])}</p></div>')
    return f'<div class="heading-group"><h{lvl} class="{cls}">{esc(seg["text"])}</h{lvl}></div>'


def pair_html(seg, tr, extra_cls=""):
    src = (f'<p class="src">{esc(seg["text"])}</p>' if seg["text"] else "")
    body = f'<p class="tr">{esc(tr)}</p>' if tr else src
    if tr and seg["text"]:
        return f'<div class="pair {extra_cls}">{src}{body}</div>'
    return f'<div class="pair {extra_cls}">{body}</div>'


def refs_html(entries, lang_note):
    out = ['<section class="refs">']
    if lang_note:
        out.append(f'<p class="refs-note">{esc(lang_note)}</p>')
    for e in entries:
        out.append(f"<p>{esc(e)}</p>")
    out.append("</section>")
    return "".join(out)


def main():
    global LANG
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workdir")
    ap.add_argument("output")
    ap.add_argument("--lang", default="zh-CN", help="BCP-47 code of the translation (default zh-CN)")
    ap.add_argument("--title", default=None,
                    help="translated title for the title block (defaults to the first h1 translation)")
    ap.add_argument("--layout", choices=["parallel", "translation-only"], default="parallel")
    ap.add_argument("--refs-note", default=None,
                    help="note printed above the reference list (defaults to a zh-CN note)")
    ap.add_argument("--allow-missing", action="store_true",
                    help="build even if some segments have no translation yet")
    args = ap.parse_args()
    LANG = args.lang

    work = Path(args.workdir)
    manifest = json.loads((work / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("source_format") != "pdf":
        sys.exit("This workdir was not extracted from a PDF. Use build_epub.py for EPUB sources.")
    segments = load_segments(work)
    translations = load_translations(work)

    missing = [s["id"] for s in segments if s["id"] not in translations]
    if missing and not args.allow_missing:
        sys.exit(f"{len(missing)} of {len(segments)} segments are untranslated "
                 f"(first: {missing[:5]}). Run check_progress.py, or pass --allow-missing.")

    refs = None
    rpath = work / "references.json"
    if rpath.exists():
        refs = json.loads(rpath.read_text(encoding="utf-8"))

    # ---- assemble the document
    parts = []
    first_h1 = next((s for s in segments if s["tag"] == "h1"), None)
    big_title = args.title or (translations.get(first_h1["id"]) if first_h1 else None)
    if big_title:
        orig = esc(first_h1["text"]) if first_h1 else ""
        parts.append(
            f'<header class="title-block"><p class="tr-title">{esc(big_title)}</p>'
            + (f'<p class="orig-title">{orig}</p>' if orig else "")
            + "</header>")

    refs_section = None
    if refs and refs.get("entries"):
        note = args.refs_note
        if note is None and args.lang.startswith("zh"):
            note = "（依学术惯例，参考文献保留原文，不作翻译）"
        refs_section = refs_html(refs["entries"], note)

    open_marginals = False
    inserted = False
    for s in segments:
        if first_h1 is not None and s["id"] == first_h1["id"] and big_title:
            continue  # already rendered in the title block
        tr = translations.get(s["id"])
        if s["tag"] in ("h1", "h2", "h3", "h4"):
            if open_marginals:
                parts.append("</div>")
                open_marginals = False
            parts.append(heading_html(s, tr))
            if refs_section and not inserted and refs.get("after_text") and \
                    s["text"].strip().lower() == refs["after_text"].strip().lower():
                parts.append(refs_section)
                inserted = True
        elif s["tag"] == "marginal":
            if not open_marginals:
                parts.append('<div class="marginals">')
                open_marginals = True
            parts.append(pair_html(s, tr))
        else:
            if open_marginals:
                parts.append("</div>")
                open_marginals = False
            extra = "footnote-pair" if s["tag"] == "footnote" else ""
            parts.append(pair_html(s, tr, extra))
    if open_marginals:
        parts.append("</div>")
    if refs_section and not inserted:
        parts.append(refs_section)  # no heading matched: append at the end

    body_cls = "layout-translation-only" if args.layout == "translation-only" else ""
    html_doc = f"""<!DOCTYPE html>
<html lang="{args.lang}">
<head><meta charset="utf-8"><title>{esc(big_title or "parallel translation")}</title>
<style>{CSS}</style></head>
<body class="{body_cls}">
{''.join(parts)}
</body>
</html>"""

    try:
        from weasyprint import HTML
    except ImportError:
        sys.exit("build_pdf requires weasyprint: pip install weasyprint "
                 "(on macOS also: brew install pango)")

    out = Path(args.output)
    HTML(string=html_doc).write_pdf(str(out))
    print(f"Inserted {len(segments) - len(missing)} translations "
          f"({len(segments)} segments)")
    if missing:
        print(f"WARNING: {len(missing)} segments left untranslated")
    if refs:
        print(f"Re-emitted {len(refs.get('entries', []))} references verbatim")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
