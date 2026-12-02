# Self-audit

Defects found by running the skill against five cases (English PDF, English manuscript + CSV,
Chinese text + CSV, pathway-caption case, and four malformed inputs) and fixing them. Each row is a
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

## Current state

| case | input | status | checks |
| --- | --- | --- | --- |
| `test_in` | English paper, PDF only | OK | 23/23 |
| `case_csv` | English paper + CSV with replicates | OK | 23/23 |
| `case_zh` | Chinese manuscript + CSV | OK | 23/23 |
| `examples/case_demo` | English manuscript + CSV (shipped) | OK | 23/23 |
| `case_mech` | pathway-caption case | OK | 22/23 (one informational note) |
| `ax/scanned` | scanned PDF, no text layer | UNDETERMINABLE | refused, with a reason |
| `ax/badcol` | CSV whose columns cannot carry a chart | PARTIAL | no chart invented |
| `ax/empty` | case with no document and no table | UNDETERMINABLE | refused, with a reason |

## Known limits (deliberately not fixed)

- **No OCR.** A scanned paper is refused rather than guessed at; the evidence chain is the point.
- **One figure per paper.** The skill picks the caption of the figure the brief names (or the first
  figure with a caption) for the mechanism panel; it does not choose "the most important figure".
- **Chart types** are limited to bar / grouped bar / line / quoted values. A paper whose result is a
  heatmap or a scatter of 500 points is summarised as value/label rows instead of a fake chart.
- **Mechanism extraction** is caption-driven and conservative: fewer than two extractable relations
  fall back to the method panel.
