# parallel-translator

**把任何外语 EPUB 电子书，翻译成“原文在上、译文在下”逐段对照的 EPUB。保留全部图片、章节、目录和排版。**

An [Agent Skill](https://agentskills.io) that turns any foreign-language `.epub` into a paragraph-by-paragraph parallel-text `.epub` (source paragraph on top, translation right below). Images, chapters, table of contents and formatting are preserved. Default target language: Simplified Chinese; any source language works.

Works with Claude Code, Codex, Cursor, Notion AI, or any agent that can run Python and read a `SKILL.md`.

```
Original paragraph …
译文段落……

[ image stays exactly where it was ]
Figure 1. Original caption
图 1。译文标题
```

## Install

**Claude Code**

```bash
git clone https://github.com/april1995zw-bot/parallel-translator ~/.claude/skills/parallel-translator
```
Then in Claude Code: *“Use the parallel-translator skill to translate ~/Books/some-book.epub (or ~/Papers/article.pdf) into Chinese.”*

**Other agents / manual**

```bash
git clone https://github.com/april1995zw-bot/parallel-translator
pip install lxml
```
Paste the repo path (or the raw `SKILL.md` URL) to your agent and ask it to follow the skill.

## How it works

| Step | Command | What happens |
| --- | --- | --- |
| 1 Extract | `python3 scripts/extract_segments.py book.epub work` | Unpacks the EPUB, tags every paragraph/heading/caption/list item with an id, writes them into small JSON batches |
| 2 Translate | (the agent does this itself) | Translates the extracted text batch by batch, following the rules in `SKILL.md`; results are saved locally next to the book |
| 3 Build | `python3 scripts/build_epub.py work book.parallel.epub --title 中文书名` | Inserts each translation below its source block, adds a stylesheet, re-zips a valid EPUB |

`python3 scripts/check_progress.py work` shows progress and the next batch to translate; the work directory is resumable, so a 500-page book can be done across several sessions.

Everything runs locally on your machine. Only `lxml` is required; nothing is sent anywhere and no API keys are involved — this repository is just the tool.

## Options

- `--lang ja` — target language other than zh-CN (also tell the agent in your prompt)
- `--layout translation-only` — hide the source text, keep only the translation
- `--allow-missing` — build a preview before every batch is done
- `--batch-chars 10000` — bigger batches for long books

## Layout

```
SKILL.md                       agent instructions + translation rules
scripts/extract_segments.py    EPUB / PDF → batches
scripts/check_progress.py      progress / validation
scripts/build_epub.py          batches + translations → EPUB
scripts/build_pdf.py           batches + translations → PDF
references/translation-style.md
references/edge-cases.md       incl. PDF-specific limits
```

## License

MIT
