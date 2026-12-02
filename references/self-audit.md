# Self-audit

Defects found by running the skill against nine cases (English PDF, English manuscript + CSV,
Chinese text + CSV, a Chinese DOCX, a mechanism-caption case, a 600 x 400 canvas, and four
malformed inputs) and fixing them. Each row is a
defect that was **visible in a delivered artefact**, not a hypothetical.

| # | symptom | root cause | fix | proof |
| --- | --- | --- | --- | --- |
| 1 | bar labels read 64/55/47/42 while the bars were 61.9/53.3/44.4/40.2 | the label printed `mean + SE` (the whisker top) instead of the mean | label prints the aggregate; the whisker is drawn separately | `case_zh` → labels 62/53/44/40 against means 61.91/53.27/44.43/40.22 |
| 2 | PDF differed between two runs of the same input | `/CreationDate` was written from the wall clock | all PDF/SVG timestamps pinned to `None` | `reproducibility.identical = {svg:true, pdf:true, png:true}` |
| 3 | Chinese title came out as a three-sentence paragraph | `title_of` only filtered runs of *lines*; a CJK source with no hard wraps is one "line" | long lines are split into sentence segments before scoring; the 20-char minimum dropped to 6; body-prose openers (我们/本研究/We/Here) are rejected | `case_zh` → 不同林型土壤有机碳储量的比较研究 |
| 4 | title clipped mid-phrase ("…at the global") and a third line hid behind the panel rule | the title was hard-clipped at 185 chars, then fitted to 2 lines at a 8.5 pt floor — smaller than body text | titles are cut at a clause boundary (colon, dash, semicolon, comma), target 118 chars; title floor 9.6 pt, always larger than body | `test_in` → 96-char title on exactly 2 lines |
| 5 | Methods panel quoted the Results section | `_section_body` read to the end of the document | the body stops at the next heading, matched at line starts only (so "结果表明" is not a heading) | `case_zh` step 3 is "随机森林建模" from Methods, not a result |
| 6 | Methods panel showed one small box floating in a tall panel | a fixed 3-line reservation per step, then the box was stretched by the leftover height | card height is measured from its own text; a type ladder plus a detail-line budget fits the panel; a lone step takes 62% of the height | `test_in`, `case_zh` panels are filled |
| 7 | a lone "。" opened a line | greedy wrap breaks before the punctuation | closing marks are hung into the margin, with a one-em tolerance in the fit test so measurement still equals drawing | `case_zh` step 3 |
| 8 | "However, information about…" opened the problem panel | the gap-sentence path bypassed the lead-in stripper | all panel text passes `_strip_lead`; a long single sentence keeps only its gap clause | `test_in` → "Information about tree species…" |
| 9 | plot note "quoted, not recomputed" landed on the rotated tick labels | it was drawn just below the axes | drawn in the plot's top margin, which is reserved when a note exists | `test_in` |
| 10 | step 3 card hung past the panel frame | the ladder gave up without clamping when even the smallest setting did not fit | proportional shrink + per-card line budget, and the cut is recorded | `test_in` before/after |
| 11 | Chinese case rendered every heading in a hairline weight | the installed Noto Sans SC is a variable font that matplotlib indexes at weight 100 only | the probe prefers a family that ships a real bold face (Microsoft YaHei / Source Han Sans) and registers both faces before measuring | `pdffonts` → `MicrosoftYaHei` + `MicrosoftYaHei-Bold`, both embedded |
| 12 | prose-number chart mixed "%" and "g/kg" on one axis | the unit was taken from the first item and reused | numbers are grouped by unit and only the largest same-unit group is charted; otherwise no chart | `_values_chart` |
| 13 | a scanned PDF produced an empty figure labelled `PARTIAL` | no text → empty plan, but nothing said "I could not read this" | `UNDETERMINABLE` with an explicit reason, plus the page count is preserved (the PDF reader used to report "0 pages" for a scan) | `ax/scanned` |
| 14 | "non- 26 N-fixing" appeared in a conclusion | a page number joined into the text during de-hyphenation | standalone numeric lines are dropped before de-hyphenation | `clean_pdf_text` |
| 15 | mechanism panel drew a 4-row edge straight through two cards | all edges were drawn as vertical segments between card centres | long edges route through a left return lane; node labels are cleaned (no trailing period, no leading article); arrow labels are clamped to the panel or dropped | `case_mech` |
| 16 | conclusion panel started with "：" | the lead-in regex was written through a heredoc and lost its full-width colon | the pattern is written with literal characters and covers both scripts | `case_zh` |
| 17 | coverage warned on a headline that came from the data file | the check required an evidence id for a number that is recomputed | a chart computed from a case data file counts as sourced | `case_csv` → 23/23 |
| 18 | 2 of 3 method steps had no evidence id | the section was one evidence item; later sentences of it live past the quote | steps fall back to the section's own evidence id | `case_csv` → 23/23 |
| 19 | every English case logged three "Glyph 12290 missing from DejaVu Sans" warnings | the hanging-punctuation slack measured a full-width "。" even on a Latin line | a full-width mark is priced at exactly one em; a half-width one is measured | `case_demo` render log is clean |
| 20 | Chinese Methods section collapsed into one card holding three actions | Chinese prose packs "汇总…，提取…，并以…比较…" into a single sentence, and steps were sentence-based | when the section yields fewer than two sentences, it is split at commas into clauses that carry a verb (整合数据 / 提取指标 / 组间比较) | `zh_md` → 3 cards |
| 21 | Chinese text crossed the panel rule (3 elements "outside P1/P4") | hanging a closing mark one em into the margin was not budgeted for in the wrap width | CJK paragraphs wrap one em short, so a hung mark lands inside the frame | `zh_md` → `text_inside_panels` passes |
| 22 | a paragraph ended with "论。" alone on a line | per-character CJK breaking leaves one or two characters on the last line | a tail shorter than three characters pulls a character down from the line above | `zh_md` problem and conclusion end on 3-character tails |
| 23 | a two-line node label spilled out of its one-line box, so the next arrow sat on the text | node height was estimated from a single line | height = lines × size × 1.30 + 5.2, chosen from a type ladder; every node now carries the same colour chip instead of a 5 pt illustration | `mech` mechanism panel |
| 24 | a skipped edge (node 2 → node 4) ran straight through the cards in between | the router only asked whether the target was below the source | only adjacent rows get a straight segment; a skip edge leaves through the left lane and re-enters at the target row | `mech` → no edge crosses a card |
| 25 | a four-step caption produced one relation, so the panel fell back to APPROACH | one verb was mined per sentence, and `protect` / `raise` were missing from the verb table | captions are split into an action chain at commas and relative pronouns; a `which` clause takes the previous target as its subject | `mech` → 5 nodes, 4 edges, MECHANISM header |
| 26 | the KEY RESULT panel printed "48" twice, one copy on top of the other | badges and metrics both derived from the same number, and a badge drew value and label at the same baseline | metrics suppress badges; a badge is one line (value, then label); a single metric is set large and optically centred | `badcsv` before/after |
| 27 | a CSV with no numeric column still reported `OK` | status only asked whether a data file existed | a table that cannot carry a chart downgrades the status to `PARTIAL`, with the reason naming the missing numeric column | `badcsv` → PARTIAL |
| 28 | a case with text but no numbers left KEY RESULT holding "no plottable data was found" | an empty results panel was rendered as an apology | the panel now carries one result sentence with a number or a direction, set to fill the panel, with its evidence id | `mech` → "Hyphal length density increased six-fold…" |
| 29 | `verify --work DIR` crashed with `TypeError: expected str, bytes or os.PathLike object, not NoneType` | the sub-command required `--input`, which its documented form omits | the case directory is recovered from `work/material.json` (`input_dir`); a bare `verify --work` now prints `"stable": true` | `verify --work r_demo/w` |
| 30 | the step number "1" touched the first word of a two-line label | the label was indented by a fixed 7.6 pt regardless of numeral width | indent and wrap width are computed from the measured numeral at the chosen size | `case_demo` APPROACH cards |
| 31 | the soil icon read as a smudge at 24 pt | the glyph was a tan bar with three dots and a green pill | redrawn as a three-horizon soil column with a seedling above it, at 34 pt | `case_demo` P1 |
| 32 | a 43-character conclusion floated at the top of a tall panel | the type ladder stopped at 9.4 pt | the ladder starts from the panel width (cap 12 pt) and `_para_fill` picks the largest size that still fits | `zh_md` conclusion fills its panel |
| 33 | a `.docx` manuscript would have been silently ignored, although SKILL.md and README list DOCX as an input | `.docx/.pptx` were classified as `office` but no branch ever read them | `office_text` reads `word/document.xml` (and `ppt/slides/*.xml`) straight from the zip, no third-party parser, paragraphs in document order | `docx_case` → title and three panels from `draft.docx` |

## Current state

| case | input | status | checks |
| --- | --- | --- | --- |
| `en_pdf` | English paper, PDF with text layer | OK | 23/23 |
| `examples/case_demo` | English manuscript + CSV (shipped) | OK | 23/23 |
| `zh_md` | Chinese manuscript + Chinese CSV | OK | 22/23 (one informational note: two distinct evidence ids cited) |
| `docx_case` | Chinese manuscript as `.docx` + CSV | OK | 22/23 (same informational note) |
| `mech` | mechanism-caption case, no table | OK | 23/23 |
| `badcsv` | CSV whose columns cannot carry a chart | PARTIAL | 23/23, reason names the missing numeric column |
| `scan` | scanned PDF, no text layer | UNDETERMINABLE | refused, with a reason |
| `empty` | case with no document and no table | UNDETERMINABLE | refused, with a reason |

## Known limits (deliberately not fixed)

- **No OCR.** A scanned paper is refused rather than guessed at; the evidence chain is the point.
- **One figure per paper.** The skill picks the caption of the figure the brief names (or the first
  figure with a caption) for the mechanism panel; it does not choose "the most important figure".
- **Chart types** are limited to bar / grouped bar / line / quoted values. A paper whose result is a
  heatmap or a scatter of 500 points is summarised as value/label rows instead of a fake chart.
- **Mechanism extraction** is caption-driven and conservative: fewer than two extractable relations
  fall back to the method panel.
