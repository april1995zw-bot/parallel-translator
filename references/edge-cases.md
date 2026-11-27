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
`build_epub.py ... --layout translation-only`. The source is hidden with CSS rather than removed, so anchors and links still work; the file is slightly larger than a pure translation. The same option works for `build_pdf.py`.

# PDF sources

## Scanned PDFs (no text layer)
If `extract_segments.py` reports 0 segments for a PDF, it is almost certainly a scan. There is no text to translate; suggest OCR first (e.g. `ocrmypdf in.pdf out.pdf`) and translating the OCR'd file instead. Do not attempt to read images of text.

## What the PDF path does not preserve
PDF has no semantic markup, so the parallel edition is a fresh typesetting of the extracted text: images, tables, figures and multi-level list structure are not carried over. For image-heavy or highly designed documents, convert to EPUB first (e.g. with Calibre) and use the EPUB path.

## Hyphenation repair is heuristic
End-of-line hyphens are merged when the next fragment starts lowercase (`Anthro-\npocene` → `Anthropocene`), and kept when the next fragment starts uppercase or the hyphenated form occurs elsewhere in the document. A compound word split across lines in a way both rules misjudge (rare) may lose or keep its hyphen wrongly - the agent should silently write the correct form in the translation, since the translation is what the reader sees.

## Heading classification is heuristic
Headings are inferred from font size and weight: ≥ 1.5× body size → h1, bold and clearly larger → h2, short bold lines or `N.N.`-numbered lines → h3. A marginally styled document may misclassify a few headings; this affects only styling, never content. Spot-check `WORK/segments.jsonl` before translating and, if needed, fix the `tag` fields there and re-run `check_progress.py` (batches keep their own copies of the text).

## Two-column pages
Pages whose blocks split cleanly left/right of the midline are read column by column. Mixed layouts (a full-width title above two columns on the same page) fall back to top-to-bottom order. If reading order looks wrong in the batches, the source is likely a complex multi-column layout - converting to EPUB first gives better results.

## Reference lists
Text after a `References` / `Bibliography` / `Works Cited` / `参考文献` heading is stored verbatim in `WORK/references.json` and re-emitted untranslated by `build_pdf.py` (academic convention: references are not translated). Detection ends at a following section heading or a back-matter label (`Funding`, `Acknowledgments`, `Conflicts of Interest`, ...). If a document has no such list, `references.json` is simply not written.

## Margin notes and sidebars
Narrow blocks that form a vertical strip beside the main text (journal sidebars) are kept as separate `marginal` segments so they never corrupt main-flow paragraphs; `build_pdf.py` styles them as small notes. The running header and footer of the source PDF are dropped (top 5.5 % / bottom 7 % of each page).
