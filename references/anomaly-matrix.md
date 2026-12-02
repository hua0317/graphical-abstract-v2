# Anomaly matrix

What the skill does with a defective or unusual input. The principle: detect, degrade to the most
honest available figure, and say so in `result.json` — never invent content to fill a panel.

| # | input defect | detected by | behaviour | reported in |
| --- | --- | --- | --- | --- |
| 1 | scanned PDF, no text layer | `pdf_text` returns pages with ~0 characters and `scanned: true` | **no figure content is invented**; `status: UNDETERMINABLE`, reason names the file and suggests supplying a text PDF / DOCX / table. OCR is deliberately *not* attempted (see note below) | `status`, `status_reason`, `uncertainty.missing` |
| 2 | empty case directory | file inventory + zero characters | `status: UNDETERMINABLE`, reason "the case contains no document and no table" | `status_reason` |
| 3 | data table without a usable categorical or numeric column | `infer_chart` returns `None` while the file exists | `status: PARTIAL`; results panel shows one quoted value as a metric block (or one findings sentence if the text carries no number) and never a made-up chart | `status_reason`, `checks.units_present` |
| 4 | chart columns renamed or missing | plan validation checks each column against the table header | plan is repaired (chart dropped) or the case fails with the column list printed; the message names the available columns | `status_reason`, `plan_lint.json` |
| 5 | units mixed across series (`%` and `g/kg`) | `_values_chart` groups numbers by unit | only the largest same-unit group is charted; if fewer than two share a unit, no chart | `figure.chart.provenance` |
| 6 | only counts in the text (n studies, n sites) | `COUNT_UNITS` filter | counts move to the scope line (panel 1 stats), never onto a results axis | `plan.panels[0].stats` |
| 7 | no figures/captions in the paper | `captions` empty | panel 2 stays `method` with steps from the Methods section; `mechanism` requires an extractable caption | `plan.panels[1].role` |
| 8 | Methods section has a single long sentence | `_method_steps` yields 1 step | a Chinese sentence is split at its commas into verb-bearing clauses (汇总 / 提取 / 比较); an English one stays a single card that fills the panel with larger type | `plan.panels[1].steps` |
| 8b | text case with no table and no extractable number | `infer_chart` and `_metrics` both empty | the results panel carries one result sentence (preferring a number or a direction) with its evidence id, instead of an apology for the missing chart | `plan.panels[2].note` |
| 9 | no CJK font installed, Chinese case | `find_fonts` finds no family carrying 土 / 细胞 | all labels fall back to English, and the substitution is recorded; the export never contains tofu | `uncertainty.assumptions`, `status_reason` |
| 10 | CJK family with a single weight (variable font read as Thin) | face list has no weight ≥ 600 | the probe prefers a family that ships a real bold face, and registers both faces before measuring | `work/env.json` → `fonts.cjk_checked` |
| 11 | canvas too small for the text (e.g. 600 × 400 px) | layout gives each panel less height; body text hits the 5 pt floor | type shrinks to the floor, then text is truncated; `status: PARTIAL` with each truncation listed | `uncertainty.gaps`, `checks.min_font_size` |
| 12 | title longer than two lines | `_fit` at the title floor | the title is shortened at a clause boundary (colon, dash, semicolon, then comma) rather than clipped mid-phrase; recorded in the change log | `change_log`, `plan.meta.title` |
| 13 | sentence starts with "However," / "因此" | lead-in filter | the connective is removed so the panel opens with content; the edit is logged | `change_log` |
| 14 | PDF page numbers glued into a sentence (`non-\n26\nN-fixing`) | `clean_pdf_text` drops standalone numeric lines before de-hyphenation | the sentence reads `non-N-fixing` | `work/pages/*.txt` (before/after) |
| 15 | abstract runs into the reference list | `section_text` stops at the next heading | the abstract and conclusion come from within their own section | `work/pages/*.txt` |
| 16 | numbers in prose that no evidence quote contains | `validate` → `numeric_facts` vs evidence quotes | advisory warning naming the panel and the number; the number is not silently kept | `plan_lint.json`, `uncertainty.gaps` |
| 17 | `case.json` absent | `load_case` tolerant reader | falls back to `task.md` headings for the title, English, 1800 × 1050 @ 300 dpi | `contract_compliance.note` |
| 18 | case declares an `output_contract` | `load_case` parses it | the declared contract is honoured (canvas, required files) and echoed in `contract_compliance.declared` | `contract_compliance` |
| 19 | stale `plan.json` from another input | `input_fingerprint` mismatch | the stale plan is refused and a new one is composed | `work/plan.json` header |
| 20 | a tool is missing (`pdftotext`, `openpyxl`, `pymupdf`) | environment probe | only the dependent *check* or *input format* disappears; the figure is still produced | `work/env.json` |

## Note on OCR

A scanned paper is a legitimate input in publishing workflows, and OCR is the obvious remedy. This skill
does not OCR, for one reason: OCR text cannot be quoted verbatim, so the evidence chain would become
"a machine read something that resembles this sentence". Since the whole value of the deliverable is
that every sentence is traceable to a page and a quote, OCR would break the guarantee that makes the
figure reviewable. The result says so explicitly and asks for a text-bearing input instead.

If the environment does provide `tesseract`, an operator may OCR the PDF first and pass the resulting
text file — the skill will then treat it as a one-page document (see #21).

## 21 | plain text / Markdown brief, no PDF

Treated as a one-page document: the first line run that looks like a title becomes the title, headings
(`摘要`, `1 材料与方法`, `2 结果`, `3 结论` and their English equivalents) delimit sections, and the
abstract is the text under the abstract heading. Section bodies stop at the next heading, so a Methods
panel never quotes the Results section.
