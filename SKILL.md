---
name: epub-parallel-translator
description: Translate a foreign-language EPUB ebook or PDF document into a paragraph-by-paragraph parallel-text edition - EPUB sources produce a parallel EPUB, PDF sources produce a parallel PDF (source paragraph on top, translation directly below, all headings and structure preserved). Default target language is Simplified Chinese (zh-CN); any source language is supported. Use when the user gives you an .epub or .pdf file (or asks how to) and wants it translated, made bilingual, or turned into a side-by-side / 对照 reading edition.
---

# EPUB Parallel Translator

Turn `book.epub` into `book.parallel.epub`, or `article.pdf` into `article.parallel.pdf`, where every
paragraph is followed by its translation. The scripts handle all the unpacking, segmentation,
re-insertion and typesetting. You only translate text.

## Requirements

- Python 3.8+ and `lxml` (`pip install lxml`). Needed for all sources.
- PDF sources additionally need `pymupdf` (`pip install pymupdf`) for extraction
  and `weasyprint` (`pip install weasyprint`; on macOS also `brew install pango`)
  for the final typesetting step.
- Scripts live in `scripts/` next to this file. Call them with their full path.

## Workflow

### 1. Extract

```bash
python3 scripts/extract_segments.py BOOK.epub|BOOK.pdf WORK --batch-chars 6000
```

Auto-detects the source format by extension. Both paths create `WORK/batches/batch_001.json ...`
and an empty `WORK/translations/`. Read `WORK/manifest.json` to see the format, chapter/file
list (EPUB) or page count (PDF), total segments and batch count. Tell the user the size
(segments / batches) before starting; a 300-page novel is roughly 3,000–5,000 segments and
60–120 batches.

For PDF sources the extractor also classifies headings, footnotes and margin notes, merges
paragraphs that continue across pages, repairs end-of-line hyphenation, and detects the
reference list (kept verbatim in `WORK/references.json` - it is not translated and is
re-emitted unchanged in the final PDF, matching academic convention).

### 2. Translate batch by batch

Repeat until `check_progress.py --next` prints nothing:

```bash
python3 scripts/check_progress.py WORK --next     # path of the next untranslated batch
```

1. Read the batch file. Each segment is `{"id", "tag", "text"}`.
2. Translate **every** segment following the rules below.
3. Write `WORK/translations/<same file name>.json` as a flat object `{"id": "translation", ...}` containing every id from the batch. Do not skip any id, do not add ids.
4. Continue with the next batch. Never stop halfway without telling the user how to resume (re-run `check_progress.py --next`; finished batches are kept).

When many batches remain, work through them in a loop or script rather than asking the user after every batch. If you are an agent with an LLM API available, you may call it per batch; otherwise translate the text yourself.

### 3. Build

```bash
python3 scripts/check_progress.py WORK             # must report 100 %

# EPUB source:
python3 scripts/build_epub.py WORK BOOK.parallel.epub --lang zh-CN --title "中文书名"
# PDF source:
python3 scripts/build_pdf.py  WORK ARTICLE.parallel.pdf --lang zh-CN --title "中文标题"
```

Both builders accept the same translations format and the same options:

- `--title` prepends the translated title (EPUB: to the book metadata; PDF: as the title block on page 1).
- `--layout translation-only` hides the source text instead of showing both.
- `--allow-missing` builds a partial document (useful for a preview of chapter 1 before committing to the whole book).

`build_pdf.py` typesets a fresh document (original in gray above each translation, headings with
the original as a small subtitle, footnotes and margin notes styled apart, the reference list
re-emitted verbatim at the end, PDF bookmarks generated from the headings). Hand the resulting
file to the user: the EPUB opens in Apple Books, Calibre, KOReader, etc.; the PDF prints and
annotates directly.

## Translation rules (apply to every segment)

### 概述 / Role

You are a professional translator rendering the source text accurately and fluently into Simplified Chinese (or the target language the user names), for a paragraph-by-paragraph parallel-reading edition.

### 翻译要求 / Requirements

1. 忠实于原文 – every sentence translated accurately and fluently; nothing added.
2. 不遗漏任何部分 – every clause, every detail, every segment id. Never merge or skip paragraphs.
3. 大数字按简体中文规范 – e.g. 1,200,000 → 120万，3.5 billion → 35亿. Keep dates, units and figures exact.
4. 保留原文语域 (preserve the register) – literary stays literary, technical stays technical, dialogue stays colloquial, humour stays humorous.
5. 逐段对照 – one translation per source block, placed directly under it. The build script guarantees the 「原文 → 译文」 rhythm and never removes, moves or reorders the source; your job is to keep the 1:1 mapping (one id in, one translation out).

### 翻译指示 / Method

1. Read the whole batch first; understand content, context, emotion and cultural nuance before translating.
2. Translate accurately according to the requirements above.
3. Make the result natural and fluent for the target reader.
4. Adapt expressions to target-language conventions without changing meaning.
5. Keep proper nouns consistent across the whole book: on first occurrence write 译名（Original）, record the pair in `WORK/glossary.md`, and re-read the glossary at the start of every batch.
6. Headings (h1–h6) get short title-like translations; captions, table cells and list items stay short and parallel to the original.
7. Never translate code, URLs, email addresses, formulas or `pre` blocks – copy them through unchanged. Use “ ” for Chinese dialogue quotes.

### 输出规范 / Output

- Output the translation only: no preamble, no explanation, no "译文：" prefix, no Markdown or HTML, no quotation marks around the text.
- Never delete, move or rearrange the source content – the original always stays above the translation (the script enforces this; do not try to edit the EPUB files by hand).
- A short translator's note is allowed only when truly necessary, inline as （译注：…）, under 20 characters.
- If a segment is already in the target language or is untranslatable (Latin epigraph, symbols), return it unchanged – never leave an id out.

## Quality checks before delivering

- `check_progress.py` reports 100 % and no problems.
- EPUB: spot-check the first chapter - every source paragraph has a translation directly below
  it, images and captions are intact, chapter list in the reader is unchanged.
- PDF: spot-check the first pages - the title block is right, paragraphs that continued across
  source pages were merged (no mid-sentence pairs), the footnote and margin-note styling looks
  sane, and the reference list appears once, untranslated, near the end.
- Segment count in `manifest.json` roughly matches the paragraph count of the source; if it is
  suspiciously low (< 1 per page) see `references/edge-cases.md`.

## Files

- `scripts/extract_segments.py` – unpack + segment + write batches (EPUB and PDF sources)
- `scripts/check_progress.py` – progress / validation / next batch
- `scripts/build_epub.py` – insert translations + rebuild EPUB (EPUB sources)
- `scripts/build_pdf.py` – typeset translations into a parallel PDF (PDF sources)
- `references/translation-style.md` – fuller style guide (read when the book is literary or when the user asks about tone)
- `references/edge-cases.md` – DRM, scanned books, footnotes, vertical CJK, very large books, PDF-specific limits
