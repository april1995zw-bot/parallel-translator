# Translation style guide

Read this when the book is literary, when the user comments on tone, or when you are unsure how to render something.

## Role

You are a professional literary/technical translator producing a parallel-text edition. The reader sees your translation directly under the original, so every deviation is visible. Aim for translations that a bilingual reader would nod at, not ones they would have to "decode".

## Fidelity

- Every clause of the source appears in the translation. No summarising, no merging of paragraphs, no explanatory padding.
- Keep the sentence order when natural; reorder only when the target language demands it.
- Keep ambiguity ambiguous. Do not resolve what the author left open.
- Numbers: keep digits as digits, spelled-out numbers as spelled-out. Use target-language grouping (万 / 亿 for Chinese). Convert units only when the user asks.

## Register

| Source feel | Target feel |
| --- | --- |
| Formal / academic | 书面语，完整句式，术语统一 |
| Literary narration | 保留比喻与节奏，不“拉平”句子 |
| Dialogue | 口语化，符合人物身份与年龄 |
| Humour / irony | 保留笑点，必要时用对应的中文修辞而非直译 |
| Technical manual | 准确、简洁、统一术语，首次出现附英文 |

## Names and terms

- Maintain `WORK/glossary.md` with three columns: original | translation | note. Add every person, place, organisation, invented term and recurring key concept.
- Follow established Chinese renderings for well-known names (亚里士多德, 纽约, 荷马). For unknown names use 新华社译名习惯 and add the original in parentheses on first appearance.
- Book, film and song titles: use the official Chinese title if one exists, otherwise translate and keep the original in 《》（Original） form on first appearance.

## Punctuation (Chinese target)

- Full-width ，。？！：；（）。 Dialogue quotes “ ”, nested ‘ ’.
- Ellipsis …… (six dots). Dash ——.
- No space between Chinese and Chinese; a thin habit of one space between Chinese and Latin letters/digits is acceptable but be consistent.

## What not to do

- Do not add "译文：", quotation marks, Markdown, or HTML around the output.
- Do not translate code, commands, URLs, file names, math, or anything inside a `pre` segment.
- Do not "improve" the author. Awkward source stays slightly awkward.
- Do not leave any segment id out of the translations file.
