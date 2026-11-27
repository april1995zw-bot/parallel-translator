#!/usr/bin/env python3
"""
build_epub.py - Step 3 of the epub-parallel-translator workflow.

Reads translations/*.json from WORKDIR, inserts each translation directly
below its source block (source on top, translation underneath, same tag),
adds a small stylesheet, and re-zips a valid EPUB.

Usage:
    python3 build_epub.py WORKDIR OUTPUT.epub [--lang zh-CN] [--title "译名"]
                          [--layout parallel|translation-only] [--allow-missing]

translations/*.json format (any number of files, merged):
    {"pt-seg-000001": "译文一", "pt-seg-000002": "译文二", ...}
  or the same shape as a batch file with a "translation" field per segment:
    {"segments": [{"id": "pt-seg-000001", "translation": "译文一"}, ...]}

Requires: python3 >= 3.8, lxml
"""
import argparse
import copy
import json
import sys
import zipfile
from pathlib import Path

from lxml import etree

XHTML_NS = "http://www.w3.org/1999/xhtml"
OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
CSS_NAME = "parallel-translation.css"
CSS = """/* added by epub-parallel-translator */
.pt-translation { margin-top: 0.15em; margin-bottom: 0.9em; color: #3a3a3a; }
.pt-translation-inline { display: block; margin-top: 0.15em; color: #3a3a3a; }
h1.pt-translation, h2.pt-translation, h3.pt-translation,
h4.pt-translation, h5.pt-translation, h6.pt-translation { margin-top: 0; font-weight: normal; }
.pt-source-hidden { display: none; }
"""
BLOCK_TAGS = {
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "dd", "dt", "td", "th",
    "figcaption", "caption", "blockquote", "pre", "div", "aside", "section",
    "article", "header", "footer", "address", "summary",
}
STRUCT_TAGS = {"ul", "ol", "dl", "table", "thead", "tbody", "tfoot", "tr", "figure", "hr", "details"}
BOUNDARY_TAGS = BLOCK_TAGS | STRUCT_TAGS
# For these tags we cannot add a sibling (it would break list/table structure),
# so the translation is appended *inside* the element as a block-level span.
INNER_TAGS = {"li", "dd", "dt", "td", "th", "caption", "figcaption", "summary"}


def local(tag):
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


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


def make_element(parent_like, tag, text, cls):
    """Create an element in the same namespace as `parent_like`."""
    ns = parent_like.tag.rsplit("}", 1)[0] + "}" if isinstance(parent_like.tag, str) and "}" in parent_like.tag else ""
    el = etree.Element(f"{ns}{tag}")
    el.set("class", cls)
    el.set("lang", LANG)
    el.set("{http://www.w3.org/XML/1998/namespace}lang", LANG)
    el.text = text
    return el


def insert_translation(el, seg, translation, layout):
    tag = local(el.tag)
    lines = [ln for ln in translation.split("\n")]

    if seg.get("mode") == "prefix":
        # <li>Text<ul>..</ul></li> : put translation right before the first block child
        first_block = next((c for c in el if local(c.tag) in BOUNDARY_TAGS), None)
        tr = make_element(el, "span", translation, "pt-translation pt-translation-inline")
        if first_block is not None:
            first_block.addprevious(tr)
        else:
            el.append(tr)
        return

    if tag in INNER_TAGS:
        tr = make_element(el, "span", translation, "pt-translation pt-translation-inline")
        el.append(tr)
        if layout == "translation-only":
            # keep only the translation inside
            for child in list(el):
                if child is not tr:
                    el.remove(child)
            el.text = None
        return

    # Normal block: add a sibling with the same tag, copying class for headings/quotes.
    new_tag = tag if tag not in {"pre", "div", "section", "article", "aside", "header", "footer"} else "p"
    tr = make_element(el, new_tag, lines[0] if lines else translation, "pt-translation")
    if len(lines) > 1:
        tr.text = None
        for i, ln in enumerate(lines):
            if i:
                br = etree.SubElement(tr, f"{{{XHTML_NS}}}br" if "}" in el.tag else "br")
                br.tail = ln
            else:
                tr.text = ln
    orig_cls = el.get("class")
    if orig_cls and tag.startswith("h"):
        tr.set("class", f"{orig_cls} pt-translation")
    tr.tail = el.tail
    el.tail = "\n"
    el.addnext(tr)
    if layout == "translation-only":
        # hide source but keep it (and its id/anchors) so internal links still work
        el.set("class", ((el.get("class") or "") + " pt-source-hidden").strip())


def add_css_link(tree, css_href):
    root = tree.getroot()
    head = next((e for e in root.iter() if local(e.tag) == "head"), None)
    if head is None:
        return
    for link in head.iter():
        if local(link.tag) == "link" and (link.get("href") or "").endswith(CSS_NAME):
            return
    ns = root.tag.rsplit("}", 1)[0] + "}" if "}" in root.tag else ""
    link = etree.SubElement(head, f"{ns}link")
    link.set("rel", "stylesheet")
    link.set("type", "text/css")
    link.set("href", css_href)
    link.tail = "\n"


def register_css_in_opf(opf_path, css_rel_to_opf, title, lang):
    tree = etree.parse(str(opf_path))
    root = tree.getroot()
    manifest = root.find(f"{{{OPF_NS}}}manifest")
    if manifest is not None and not any(i.get("href") == css_rel_to_opf for i in manifest):
        item = etree.SubElement(manifest, f"{{{OPF_NS}}}item")
        item.set("id", "pt-parallel-css")
        item.set("href", css_rel_to_opf)
        item.set("media-type", "text/css")
    metadata = root.find(f"{{{OPF_NS}}}metadata")
    if metadata is not None:
        if title:
            t = metadata.find(f"{{{DC_NS}}}title")
            if t is not None:
                t.text = f"{title} / {t.text}" if t.text else title
        # record the added language
        langs = [l.text for l in metadata.findall(f"{{{DC_NS}}}language")]
        if lang not in langs:
            l = etree.SubElement(metadata, f"{{{DC_NS}}}language")
            l.text = lang
    tree.write(str(opf_path), xml_declaration=True, encoding="utf-8")


def zip_epub(src, out):
    out = Path(out)
    if out.exists():
        out.unlink()
    with zipfile.ZipFile(out, "w") as zf:
        mimetype = src / "mimetype"
        if mimetype.exists():
            zf.write(mimetype, "mimetype", compress_type=zipfile.ZIP_STORED)
        for path in sorted(src.rglob("*")):
            if path.is_dir() or path.name == "mimetype":
                continue
            zf.write(path, path.relative_to(src).as_posix(), compress_type=zipfile.ZIP_DEFLATED)


def main():
    global LANG
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workdir")
    ap.add_argument("output")
    ap.add_argument("--lang", default="zh-CN", help="BCP-47 code of the translation (default zh-CN)")
    ap.add_argument("--title", default=None, help="translated book title to prepend to dc:title")
    ap.add_argument("--layout", choices=["parallel", "translation-only"], default="parallel")
    ap.add_argument("--allow-missing", action="store_true",
                    help="build even if some segments have no translation yet")
    args = ap.parse_args()
    LANG = args.lang

    work = Path(args.workdir)
    src = work / "src"
    manifest = json.loads((work / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("source_format") == "pdf":
        sys.exit("This workdir was extracted from a PDF. "
                 "Use build_pdf.py to produce a parallel PDF.")
    segments = load_segments(work)
    translations = load_translations(work)

    missing = [s["id"] for s in segments if s["id"] not in translations]
    if missing and not args.allow_missing:
        sys.exit(f"{len(missing)} of {len(segments)} segments are untranslated "
                 f"(first: {missing[:5]}). Run check_progress.py, or pass --allow-missing.")

    # Work on a copy so the workdir stays reusable.
    build = work / "build"
    if build.exists():
        import shutil
        shutil.rmtree(build)
    import shutil
    shutil.copytree(src, build)

    opf_path = build / manifest["opf"]
    css_path = opf_path.parent / CSS_NAME
    css_path.write_text(CSS, encoding="utf-8")

    by_file = {}
    for s in segments:
        by_file.setdefault(s["file"], []).append(s)

    inserted = 0
    for rel, segs in by_file.items():
        doc = build / rel
        parser = etree.XMLParser(recover=True, resolve_entities=False, huge_tree=True)
        tree = etree.parse(str(doc), parser)
        ids = {el.get("id"): el for el in tree.getroot().iter() if el.get("id")}
        for s in segs:
            tr = translations.get(s["id"])
            el = ids.get(s["id"])
            if tr is None or el is None or not tr.strip():
                continue
            insert_translation(el, s, tr.strip(), args.layout)
            inserted += 1
        import os
        css_href = os.path.relpath(css_path, doc.parent).replace(os.sep, "/")
        add_css_link(tree, css_href)
        tree.write(str(doc), xml_declaration=True, encoding="utf-8", method="xml")

    import os
    register_css_in_opf(opf_path, os.path.relpath(css_path, opf_path.parent).replace(os.sep, "/"),
                        args.title, args.lang)
    zip_epub(build, args.output)

    print(f"Inserted {inserted} translations into {len(by_file)} documents")
    if missing:
        print(f"WARNING: {len(missing)} segments left untranslated")
    print(f"Wrote {args.output}")


LANG = "zh-CN"

if __name__ == "__main__":
    main()
