#!/usr/bin/env python3
"""
extract_segments.py - Step 1 of the epub-parallel-translator workflow.

Unpacks an EPUB, walks every content document in the spine, assigns a stable
`id` to every translatable block (p, h1-h6, li, blockquote, figcaption, td, dd, ...)
and writes the source text out as small JSON batches that a translator (human
or LLM) can work through one at a time.

Images, CSS, fonts, cover, TOC and all markup are left untouched - only `id`
attributes are added so that build_epub.py can find each block again.

Usage:
    python3 extract_segments.py BOOK.epub WORKDIR [--batch-chars 6000]

Outputs (inside WORKDIR):
    src/                 unpacked EPUB (with ids injected)
    segments.jsonl       one JSON object per translatable block
    batches/batch_NNN.json   source text grouped for translation
    translations/        (empty) - put batch_NNN.json translations here
    manifest.json        summary (files, counts, batch list)

Requires: python3 >= 3.8, lxml  (pip install lxml)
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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("epub")
    ap.add_argument("workdir")
    ap.add_argument("--batch-chars", type=int, default=6000,
                    help="approximate source characters per batch (default 6000)")
    ap.add_argument("--force", action="store_true", help="overwrite an existing WORKDIR")
    args = ap.parse_args()

    epub = Path(args.epub)
    work = Path(args.workdir).resolve()
    if work.exists():
        if not args.force:
            sys.exit(f"{work} already exists. Use --force to overwrite.")
        shutil.rmtree(work)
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

    with (work / "segments.jsonl").open("w", encoding="utf-8") as f:
        for s in all_segments:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")

    batch_names = write_batches(all_segments, work / "batches", args.batch_chars)
    (work / "translations").mkdir(exist_ok=True)

    manifest = {
        "source_epub": str(epub),
        "opf": opf.relative_to(src).as_posix(),
        "files": files_info,
        "total_segments": len(all_segments),
        "total_chars": sum(s["chars"] for s in all_segments),
        "batches": batch_names,
    }
    (work / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"Documents scanned : {len(files_info)}")
    print(f"Segments found    : {len(all_segments)}  ({manifest['total_chars']} chars)")
    print(f"Batches written   : {len(batch_names)} -> {work / 'batches'}")
    print(f"Next: translate each batches/batch_NNN.json into translations/batch_NNN.json")


if __name__ == "__main__":
    main()
