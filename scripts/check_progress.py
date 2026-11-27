#!/usr/bin/env python3
"""
check_progress.py - Step 2 helper of the epub-parallel-translator workflow.

Reports which batches are translated, which are missing, and validates that
every translation file only contains known segment ids with non-empty text.

Usage:
    python3 check_progress.py WORKDIR [--next]     # --next prints the next untranslated batch path
"""
import argparse
import json
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--next", action="store_true", help="print only the next batch file to translate")
    args = ap.parse_args()
    work = Path(args.workdir)

    manifest = json.loads((work / "manifest.json").read_text(encoding="utf-8"))
    known = {}
    with (work / "segments.jsonl").open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                s = json.loads(line)
                known[s["id"]] = s

    translated = {}
    problems = []
    for path in sorted((work / "translations").glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            problems.append(f"{path.name}: invalid JSON ({e})")
            continue
        items = {}
        if isinstance(data, dict) and "segments" in data:
            for s in data["segments"]:
                if "translation" in s:
                    items[s["id"]] = s["translation"]
        elif isinstance(data, dict):
            items = data
        for sid, text in items.items():
            if sid not in known:
                problems.append(f"{path.name}: unknown id {sid}")
            elif not isinstance(text, str) or not text.strip():
                problems.append(f"{path.name}: empty translation for {sid}")
            else:
                translated[sid] = text

    pending = []
    for name in manifest["batches"]:
        batch = json.loads((work / "batches" / name).read_text(encoding="utf-8"))
        missing = [s["id"] for s in batch["segments"] if s["id"] not in translated]
        if missing:
            pending.append((name, len(missing), batch["count"]))

    if args.next:
        if pending:
            print(work / "batches" / pending[0][0])
        return

    total = len(known)
    done = len([k for k in known if k in translated])
    print(f"Segments translated: {done}/{total}  ({done * 100 // max(total, 1)}%)")
    print(f"Batches pending    : {len(pending)}/{len(manifest['batches'])}")
    for name, miss, count in pending[:20]:
        print(f"  - {name}: {miss}/{count} segments missing")
    if len(pending) > 20:
        print(f"  ... and {len(pending) - 20} more")
    if problems:
        print("Problems:")
        for p in problems[:30]:
            print("  ! " + p)
    if not pending and not problems:
        builder = "build_pdf.py" if manifest.get("source_format") == "pdf" else "build_epub.py"
        print(f"All batches translated. Run {builder}.")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
