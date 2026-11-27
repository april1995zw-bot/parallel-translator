#!/usr/bin/env python3
"""
extract_segments.py - Step 1 of the epub-parallel-translator workflow.

Accepts either an .epub or a .pdf source and writes small JSON batches that a
translator (human or LLM) can work through one at a time.

EPUB sources: unpacks the EPUB, walks every content document in the spine,
assignes a stable `id` to every translatable block and writes batches.
Images, CSS, fonts, cover, TOC and all markup are left untouched.

PDF sources: extracts text blocks with PyMuPDF, classifies them (title,
headings, paragraphs, footnotes, marginal notes, reference list), repairs
end-of-line hyphenation, merges paragraphs that continue across pages, and
writes the same batches/translations/manifest structure as the EPUB path so
that check_progress.py and build_pdf.py work unchanged. The reference list
(after a "References"/"Bibliography" heading) is kept out of the batches,
stored verbatim in WORK/references.json, and re-emitted untranslated by
build_pdf.py - matching academic convention.

Usage:
    python3 extract_segments.py BOOK.epub|BOOK.pdf WORKDIR [--batch-chars 6000]

Outputs (inside WORKDIR):
    src/                 unpacked EPUB (EPUB sources only, with ids injected)
    segments.jsonl       one JSON object per translatable block
    batches/batch_NNN.json   source text grouped for translation
    translations/        (empty) - put batch_NNN.json translations here
    references.json      PDF sources: verbatim reference entries, if detected
    manifest.json        summary (format, files, counts, batch list)

Requires: python3 >= 3.8, lxml (EPUB), pymupdf (PDF)
"""
import argparse
import json
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path

try:
    from lxml import etree
except ImportError:  # pragma: no cover
    sys.exit("lxml is required: pip install lxml")

try:
    import fitz  # PyMuPDF - only needed for PDF sources
except ImportError:
    fitz = None

XHTML_NS = "http://www.w3.org/1999/xhtml"
OPF_NS = "http://www.idpf.org/2007/opf"
CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
EPUB_NS = "http://www.idpf.org/2007/ops"

# Block-level elements whose text we translate.
BLOCK_TAGS = {
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "dd", "dt", "td", "th",
    "figcaption", "caption", "blockquote", "pre", "div", "aside", "section",
    "article", "header", "footer", "address", "summary",
}
# Structural containers: not translated themselves, but they end a block's text.
STRUCT_TAGS = {"ul", "ol", "dl", "table", "thead", "tbody", "tfoot", "tr", "figure", "hr", "details"}
BOUNDARY_TAGS = BLOCK_TAGS | STRUCT_TAGS
# Elements we never descend into.
SKIP_TAGS = {"script", "style", "svg", "math", "nav", "head", "title", "img", "video", "audio"}
# Text that has no letters (page numbers, "* * *", "...") is not worth translating.
HAS_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)


def local(tag):
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].lower()


def norm(text):
    return re.sub(r"\s+", " ", text or "").strip()


def has_block_descendant(el):
    for d in el.iterdescendants():
        if local(d.tag) in BOUNDARY_TAGS:
            return True
    return False


def inline_prefix_text(el):
    """Text of `el` up to (not including) its first block-level child."""
    parts = [el.text or ""]
    for child in el:
        if local(child.tag) in BOUNDARY_TAGS:
            break
        if local(child.tag) not in SKIP_TAGS:
            parts.append("".join(child.itertext()))
        parts.append(child.tail or "")
    return norm("".join(parts))


def leaf_text(el):
    parts = []
    for node in el.iter():
        if local(node.tag) in SKIP_TAGS:
            continue
        if node is el:
            parts.append(node.text or "")
        else:
            if local(node.getparent().tag) not in SKIP_TAGS:
                parts.append(node.text or "")
            parts.append(node.tail or "")
    return norm("".join(parts))


# ---------------------------------------------------------------------------
# shared batch / manifest writing (both source formats)
# ---------------------------------------------------------------------------

def write_batches(segments, batches_dir, batch_chars):
    batches_dir.mkdir(parents=True, exist_ok=True)
    batches, current, size = [], [], 0
    for seg in segments:
        if current and size + seg["chars"] > batch_chars:
            batches.append(current)
            current, size = [], 0
        current.append(seg)
        size += seg["chars"]
    if current:
        batches.append(current)

    names = []
    for i, batch in enumerate(batches, 1):
        name = f"batch_{i:03d}.json"
        payload = {
            "batch": name,
            "count": len(batch),
            "files": sorted({s["file"] for s in batch}),
            "segments": [{"id": s["id"], "tag": s["tag"], "text": s["text"]} for s in batch],
        }
        (batches_dir / name).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        names.append(name)
    return names


def write_outputs(work, segments, batch_names, extra_manifest):
    """Write segments.jsonl, batches/, translations/ and manifest.json."""
    with (work / "segments.jsonl").open("w", encoding="utf-8") as f:
        for s in segments:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
    (work / "translations").mkdir(exist_ok=True)
    manifest = {
        "total_segments": len(segments),
        "total_chars": sum(s["chars"] for s in segments),
        "batches": batch_names,
    }
    manifest.update(extra_manifest)
    (work / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------------------
# EPUB source
# ---------------------------------------------------------------------------

def find_opf(root):
    container = etree.parse(str(root / "META-INF" / "container.xml"))
    rf = container.find(f".//{{{CONTAINER_NS}}}rootfile")
    return root / rf.get("full-path")


def spine_documents(opf_path):
    tree = etree.parse(str(opf_path))
    manifest = {}
    for item in tree.iter(f"{{{OPF_NS}}}item"):
        manifest[item.get("id")] = item
    docs = []
    for itemref in tree.iter(f"{{{OPF_NS}}}itemref"):
        item = manifest.get(itemref.get("idref"))
        if item is None:
            continue
        props = (item.get("properties") or "").split()
        if "nav" in props:  # TOC document - structure is strict, leave it alone
            continue
        mt = item.get("media-type", "")
        if "html" not in mt and "xml" not in mt:
            continue
        href = item.get("href").split("#")[0]
        docs.append((opf_path.parent / href).resolve())
    return docs


def parse_xhtml(path):
    parser = etree.XMLParser(recover=True, remove_blank_text=False, resolve_entities=False, huge_tree=True)
    try:
        tree = etree.parse(str(path), parser)
        if tree.getroot() is not None:
            return tree, "xml"
    except etree.XMLSyntaxError:
        pass
    # Fall back to the HTML parser for sloppy EPUB2 files.
    from lxml import html as lhtml
    tree = lhtml.parse(str(path))
    return tree, "html"


def serialize(tree, kind, path):
    if kind == "xml":
        data = etree.tostring(tree, xml_declaration=True, encoding="utf-8", method="xml")
    else:
        data = etree.tostring(tree, encoding="utf-8", method="html", doctype="<!DOCTYPE html>")
    path.write_bytes(data)


def collect_segments(tree, rel_file, counter):
    root = tree.getroot()
    body = None
    for el in root.iter():
        if local(el.tag) == "body":
            body = el
            break
    if body is None:
        return []

    segments = []
    for el in body.iter():
        tag = local(el.tag)
        if tag not in BLOCK_TAGS:
            continue
        # skip anything inside a skipped container
        anc = el.getparent()
        skip = False
        while anc is not None:
            if local(anc.tag) in SKIP_TAGS:
                skip = True
                break
            anc = anc.getparent()
        if skip:
            continue

        if has_block_descendant(el):
            # Mixed content such as <li>Intro text<ul>...</ul></li>
            if tag in {"li", "dd", "td", "th", "blockquote"}:
                text = inline_prefix_text(el)
                mode = "prefix"
            else:
                continue
        else:
            text = leaf_text(el)
            mode = "leaf"

        if not text or not HAS_LETTER.search(text):
            continue

        counter[0] += 1
        seg_id = el.get("id") or f"pt-seg-{counter[0]:06d}"
        el.set("id", seg_id)
        segments.append({
            "id": seg_id,
            "file": rel_file,
            "tag": tag,
            "mode": mode,
            "chars": len(text),
            "text": text,
        })
    return segments


def extract_epub(epub, work, batch_chars):
    src = work / "src"
    src.mkdir(parents=True)
    with zipfile.ZipFile(epub) as zf:
        zf.extractall(src)

    opf = find_opf(src)
    docs = spine_documents(opf)
    counter = [0]
    all_segments = []
    files_info = []
    for doc in docs:
        if not doc.exists():
            continue
        rel = doc.relative_to(src).as_posix()
        tree, kind = parse_xhtml(doc)
        segs = collect_segments(tree, rel, counter)
        serialize(tree, kind, doc)  # write back with ids
        all_segments.extend(segs)
        files_info.append({"file": rel, "segments": len(segs), "parser": kind})

    batch_names = write_batches(all_segments, work / "batches", batch_chars)
    write_outputs(work, all_segments, batch_names, {
        "source_format": "epub",
        "source_epub": str(epub),
        "opf": opf.relative_to(src).as_posix(),
        "files": files_info,
    })

    print(f"Source format     : EPUB")
    print(f"Documents scanned : {len(files_info)}")
    print(f"Segments found    : {len(all_segments)}  "
          f"({sum(s['chars'] for s in all_segments)} chars)")
    print(f"Batches written   : {len(batch_names)} -> {work / 'batches'}")
    print(f"Next: translate each batches/batch_NNN.json into translations/batch_NNN.json")


# ---------------------------------------------------------------------------
# PDF source
# ---------------------------------------------------------------------------

# A "References"-like heading starts the verbatim reference list.
REF_HEADINGS = re.compile(
    r"^(references?|bibliography|works cited|literature cited|参考文献|文献)\b",
    re.IGNORECASE)
# Back-matter labels that may follow the reference list and end it.
BACKMATTER_LABELS = re.compile(
    r"^(funding|acknowledg\w*|conflicts? of interest|data availability|disclaimer|"
    r"institutional review|informed consent|ethics|author contributions|"
    r"abbreviations?|supplementary materials?)\b\s*[:.]?",
    re.IGNORECASE)
# Leading article-type labels inside the title block of journal PDFs.
ARTICLE_LABELS = re.compile(
    r"^(article|original article|review|case report|communication|editorial|letter)\s+",
    re.IGNORECASE)
# "Label:" lines inside marginal/side notes - never merge into the previous line.
LABEL_LINE = re.compile(r"^[A-Z][^:]{0,40}:")

TERMINAL = set('.!?;:"”’)]')


def _pdf_text_blocks(page):
    """Text blocks of a page with per-line/per-span info. Running headers and
    footers (thin strips at the top and bottom of the page) are dropped."""
    d = page.get_text("dict")
    H, W = page.rect.height, page.rect.width
    out = []
    for b in d.get("blocks", []):
        if b.get("type") != 0:
            continue
        x0, y0, x1, y1 = b["bbox"]
        if y0 < H * 0.055 or y0 > H * 0.93:
            continue
        lines = []
        for ln in b.get("lines", []):
            spans = [s for s in ln.get("spans", []) if s["text"].strip()]
            if not spans:
                continue
            lines.append({
                "text": "".join(s["text"] for s in ln["spans"]),
                "x0": ln["bbox"][0],
                "spans": [{
                    "text": s["text"],
                    "size": round(s["size"], 1),
                    "bold": bool(s.get("flags", 0) & 16) or "bold" in s["font"].lower(),
                } for s in ln["spans"]],
            })
        if lines:
            out.append({"bbox": (x0, y0, x1, y1), "lines": lines})
    return out, W


def _order_page_blocks(blocks, W):
    """Return blocks in reading order. Detects simple two-column layouts."""
    mid = W / 2
    tol = W * 0.02
    left, right, spanning = [], [], []
    for b in blocks:
        x0, _, x1, _ = b["bbox"]
        if x1 < mid + tol:
            left.append(b)
        elif x0 > mid - tol:
            right.append(b)
        else:
            spanning.append(b)
    if len(spanning) <= 1 and len(left) >= 2 and len(right) >= 2:
        key = lambda b: (round(b["bbox"][1], 1), b["bbox"][0])
        return sorted(left, key=key) + sorted(right, key=key)
    return sorted(blocks, key=lambda b: (round(b["bbox"][1], 1), b["bbox"][0]))


def _is_marginal(b, blocks, W):
    """True for narrow blocks that sit in a vertical strip beside the main
    text (journal sidebars, margin notes) - as opposed to short main-flow
    blocks like an author line, which have no narrow neighbours."""
    x0, y0, x1, _ = b["bbox"]
    if (x1 - x0) > W * 0.30:
        return False
    for o in blocks:
        if o is b:
            continue
        ox0, oy0, ox1, _ = o["bbox"]
        if (ox1 - ox0) < W * 0.30 and abs(oy0 - y0) < 40 and min(x1, ox1) > max(x0, ox0):
            return True
    return False


def _block_stats(b):
    """(first span size, largest span size, fraction of characters in bold)."""
    first_size, max_size, bold, total = None, 0.0, 0, 0
    for ln in b["lines"]:
        for s in ln["spans"]:
            n = len(s["text"].strip())
            if not n:
                continue
            if first_size is None:
                first_size = s["size"]
            max_size = max(max_size, s["size"])
            if s["bold"]:
                bold += n
            total += n
    return (first_size or 0.0), max_size, (bold / total if total else 0.0)


def _dehyphenate(lines, corpus):
    """Join line strings into one paragraph, repairing end-of-line hyphens.
    A hyphen is kept when the next fragment starts with a capital letter or
    the hyphenated form occurs elsewhere in the document; otherwise the word
    is merged (LaTeX-style soft hyphenation)."""
    if not lines:
        return ""
    out = lines[0].rstrip()
    for nxt in lines[1:]:
        nxt_s = nxt.strip()
        if out.endswith("-"):
            stem = out.rsplit(" ", 1)[-1][:-1]
            word = re.match(r"[\w’'“”]*", nxt_s).group(0) if nxt_s else ""
            if word and word[0].isupper():
                out = out[:-1] + "-" + nxt_s       # name break / compound: keep
            elif stem and word and f"{stem}-{word}" in corpus:
                out = out[:-1] + "-" + nxt_s       # hyphenated form seen elsewhere
            else:
                out = out[:-1] + nxt_s             # soft hyphenation: merge
        else:
            out = out + " " + nxt_s
    return re.sub(r"\s+", " ", out).strip()


def _classify_block(b, body_size):
    """Map a block to a segment kind by font size, weight and shape."""
    first_size, max_size, bold_frac = _block_stats(b)
    compact = re.sub(r"\s+", " ", " ".join(ln["text"] for ln in b["lines"])).strip()
    words = len(compact.split())
    if max_size >= body_size * 1.5:
        return "h1"
    if bold_frac > 0.5 and max_size >= body_size * 1.12:
        return "h2"
    if (bold_frac > 0.6 and len(b["lines"]) == 1 and words <= 8
            and max_size >= body_size * 0.9
            and not BACKMATTER_LABELS.match(compact)):
        return "h3"
    if (re.match(r"^\d+\.\d+[\.\s]", compact) and len(b["lines"]) <= 2
            and abs(max_size - body_size) <= body_size * 0.2):
        return "h3"
    if first_size <= body_size * 0.78:
        return "footnote"
    return "p"


def _merge_items(items, corpus):
    """Merge paragraphs (and footnotes) that continue across blocks or pages.
    Marginal notes merge with each other but never with main-flow text; a
    heading always ends both chains."""
    merged = []
    last_p = None        # index of the last p item
    last_fn = None       # index of the last footnote item
    last_marg = None    # index of the last marginal item
    for it in items:
        kind = it["kind"]
        if kind not in ("p", "footnote", "marginal"):
            merged.append(it)
            last_p = None
            last_fn = None
            last_marg = None
            continue
        if kind == "marginal":
            prev = merged[last_marg] if last_marg is not None else None
            if (prev is not None and prev["text"][-1:] not in TERMINAL
                    and not LABEL_LINE.match(it["text"])):
                prev["text"] = _dehyphenate([prev["text"], it["text"]], corpus)
            else:
                merged.append(it)
                last_marg = len(merged) - 1
            continue  # never touch the p/footnote chain
        if kind == "footnote":
            prev = merged[last_fn] if last_fn is not None else None
            if prev is not None and prev["text"][-1:] not in TERMINAL:
                prev["text"] = _dehyphenate([prev["text"], it["text"]], corpus)
            else:
                merged.append(it)
                last_fn = len(merged) - 1
            continue
        # p: continue an open paragraph, else an unfinished footnote
        # (PDF footnotes are often split: small-marker block + body block)
        prev_p = merged[last_p] if last_p is not None else None
        prev_fn = merged[last_fn] if last_fn is not None else None
        if prev_p is not None and prev_p["text"][-1:] not in TERMINAL:
            prev_p["text"] = _dehyphenate([prev_p["text"], it["text"]], corpus)
            last_fn = None
        elif prev_fn is not None and prev_fn["text"][-1:] not in TERMINAL:
            prev_fn["text"] = _dehyphenate([prev_fn["text"], it["text"]], corpus)
        else:
            merged.append(it)
            last_p = len(merged) - 1
        last_marg = None  # main-flow text ends a marginal run
    return merged


def extract_pdf(pdf, work, batch_chars):
    if fitz is None:
        sys.exit("PDF sources require PyMuPDF: pip install pymupdf")
    doc = fitz.open(str(pdf))

    # ---- pass 1: collect blocks in reading order, one page at a time
    pages = []
    size_weight = {}
    for page in doc:
        blocks, W = _pdf_text_blocks(page)
        ordered = _order_page_blocks(blocks, W)
        main, marginal = [], []
        for b in ordered:
            (marginal if _is_marginal(b, blocks, W) else main).append(b)
        pages.append({"main": main, "marginal": marginal})
        for b in blocks:
            for ln in b["lines"]:
                for s in ln["spans"]:
                    size_weight[s["size"]] = size_weight.get(s["size"], 0) + len(s["text"])
    body_size = max(size_weight, key=size_weight.get) if size_weight else 10.0

    # ---- pass 2: classify main blocks, gather reference lines
    corpus_lines = []
    raw_items = []          # {"kind", "page", "lines": [line texts]}
    refs_lines = []         # {"x0", "text", "block_first"}
    refs_mode = False
    refs_heading = None     # compact text of the heading that opened refs mode

    def add_block(kind, b):
        raw_items.append({"kind": kind, "lines": [ln["text"] for ln in b["lines"]]})

    for page in pages:
        for b in page["main"]:
            lines_text = [ln["text"] for ln in b["lines"]]
            corpus_lines.extend(lines_text)
            first_size, max_size, bold_frac = _block_stats(b)
            compact = re.sub(r"\s+", " ", " ".join(lines_text)).strip()

            if refs_mode:
                # a bold heading or a back-matter label ends the reference list
                if (bold_frac > 0.5 and max_size >= body_size * 1.12) or \
                        (bold_frac <= 0.5 and BACKMATTER_LABELS.match(compact)):
                    refs_mode = False
                else:
                    for i, ln in enumerate(b["lines"]):
                        refs_lines.append({"x0": ln["x0"], "text": ln["text"],
                                           "block_first": i == 0})
                    continue

            kind = _classify_block(b, body_size)
            if kind == "h2" and REF_HEADINGS.match(compact):
                refs_mode = True
                refs_heading = compact
            if kind == "h1":
                compact = ARTICLE_LABELS.sub("", compact, count=1)
                b = dict(b, lines=[{"text": ln["text"], "x0": ln["x0"],
                                    "spans": ln["spans"]} for ln in b["lines"]])
            add_block(kind, b)
        for b in page["marginal"]:
            lines_text = [ln["text"] for ln in b["lines"]]
            corpus_lines.extend(lines_text)
            add_block("marginal", b)

    corpus = "\n".join(corpus_lines)

    # ---- pass 3: item texts, then merge continuing paragraphs
    items = []
    for it in raw_items:
        text = _dehyphenate(it["lines"], corpus)
        if it["kind"] == "h1":
            text = ARTICLE_LABELS.sub("", text, count=1).strip()
        if text and HAS_LETTER.search(text):
            items.append({"kind": it["kind"], "text": text})
    items = _merge_items(items, corpus)

    # ---- reference entries: hanging indent where present, else block breaks
    ref_entries = []
    if refs_lines:
        xs = [r["x0"] for r in refs_lines]
        if max(xs) - min(xs) >= 6:  # hanging indent: flush line starts an entry
            for r in refs_lines:
                if r["x0"] <= min(xs) + 3 or not ref_entries:
                    ref_entries.append([r["text"]])
                else:
                    ref_entries[-1].append(r["text"])
        else:                       # no visible indent: one entry per block
            for r in refs_lines:
                if r["block_first"] or not ref_entries:
                    ref_entries.append([r["text"]])
                else:
                    ref_entries[-1].append(r["text"])
        ref_entries = [_dehyphenate(entry, corpus) for entry in ref_entries]
        ref_entries = [e for e in ref_entries if HAS_LETTER.search(e)]

    # ---- write the same workdir structure as the EPUB path
    segments = []
    for n, it in enumerate(items, 1):
        segments.append({
            "id": f"pt-seg-{n:06d}",
            "file": "document",
            "tag": it["kind"],
            "mode": "leaf",
            "chars": len(it["text"]),
            "text": it["text"],
        })
    batch_names = write_batches(segments, work / "batches", batch_chars)
    write_outputs(work, segments, batch_names, {
        "source_format": "pdf",
        "source_pdf": str(pdf),
        "pages": len(doc),
        "body_font_size": body_size,
        "references_count": len(ref_entries),
    })
    if ref_entries:
        (work / "references.json").write_text(json.dumps({
            "after_text": refs_heading,
            "entries": ref_entries,
        }, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"Source format     : PDF ({len(doc)} pages)")
    print(f"Segments found    : {len(segments)}  "
          f"({sum(s['chars'] for s in segments)} chars)")
    if ref_entries:
        print(f"References kept   : {len(ref_entries)} entries (untranslated, references.json)")
    print(f"Batches written   : {len(batch_names)} -> {work / 'batches'}")
    print(f"Next: translate each batches/batch_NNN.json into translations/batch_NNN.json")


# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("book", help="source .epub or .pdf file")
    ap.add_argument("workdir")
    ap.add_argument("--batch-chars", type=int, default=6000,
                    help="approximate source characters per batch (default 6000)")
    ap.add_argument("--force", action="store_true", help="overwrite an existing WORKDIR")
    args = ap.parse_args()

    book = Path(args.book)
    if not book.exists():
        sys.exit(f"{book} does not exist")
    work = Path(args.workdir).resolve()
    if work.exists():
        if not args.force:
            sys.exit(f"{work} already exists. Use --force to overwrite.")
        shutil.rmtree(work)

    if book.suffix.lower() == ".pdf":
        extract_pdf(book, work, args.batch_chars)
    else:
        extract_epub(book, work, args.batch_chars)


if __name__ == "__main__":
    main()
