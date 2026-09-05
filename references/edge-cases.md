# Edge cases

## The EPUB is DRM-protected
`extract_segments.py` will fail to read the content files (or find 0 segments). Tell the user the file is DRM-encrypted and cannot be processed; they must obtain a DRM-free copy. Do not attempt to bypass DRM.

## Very few segments found
Causes and fixes:
- **Fixed-layout / image-only EPUB** (scanned book): each page is an image. There is no text to translate; suggest OCR first (e.g. `pytesseract`) and building a new EPUB, which is outside this skill.
- **Text inside `<span>` or `<a>` blocks only, no `<p>`**: open one chapter file in `WORK/src`, find the wrapping tag, and add it to `BLOCK_TAGS` in both scripts.
- **Text in `<nav>`**: navigation documents are intentionally skipped.

## Footnotes and endnotes
Footnote bodies are ordinary paragraphs and get translated. Reference markers (`<a epub:type="noteref">1</a>`) contain no letters and are skipped. Pop-up footnotes (`<aside epub:type="footnote">`) are translated in place.

## Poetry / line breaks inside a paragraph
Source lines separated by `<br/>` arrive as one segment with spaces. Translate as one block but you may return `\n` between lines; `build_epub.py` converts newlines back into `<br/>`.

## Vertical or right-to-left source (Japanese vertical, Arabic, Hebrew)
Segmentation works the same. The translation block inherits page direction from the source CSS. If the result looks wrong, add `.pt-translation { writing-mode: horizontal-tb; direction: ltr; }` to `parallel-translation.css` inside `WORK/build` and re-zip, or edit `CSS` in `build_epub.py`.

## Very large books (> 200 batches)
- Increase `--batch-chars` to 10000–12000 to reduce the number of round-trips.
- Translate chapters in separate sessions; the workdir is resumable. `check_progress.py --next` always tells you where to continue.
- Build a partial preview with `--allow-missing` so the user can check style after the first chapter.

## Source text already contains ids
Existing `id` attributes are reused unchanged, so internal links keep working. New ids use the `pt-seg-NNNNNN` prefix.

## EPUB 2 with sloppy HTML
The extractor falls back to an HTML parser. The rebuilt file will be well-formed XHTML; this is harmless for readers.

## Want translation only, no source
`build_epub.py ... --layout translation-only`. The source is hidden with CSS rather than removed, so anchors and links still work; the file is slightly larger than a pure translation.
