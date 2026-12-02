# QA protocol

23 checks run after every export. Each returns `{check, ok, severity, detail}` where `detail` carries
the *measured* value, not a verdict. `checks.summary.ready` is true only when no check failed;
`status` becomes `PARTIAL` if any check warned or any text was truncated.

Run them yourself:

```bash
python scripts/ga.py run --input <case> --work <work> --out <out>
cat <out>/checks.json | python -m json.tool
```

## The checks

| # | check | pass condition | how it is measured |
| --- | --- | --- | --- |
| 1 | `png_pixels` | equals `canvas_pt × dpi / 72` on both axes | Pillow image size |
| 2 | `pdf_page_size` | MediaBox equals the canvas in pt (±0.5) | PyMuPDF / pypdf page box |
| 3 | `svg_size` | `width`/`height` attributes present and equal to the canvas | XML parse |
| 4 | `pdf_fonts_embedded` | every font referenced is embedded at least once | `pdffonts`, else font descriptor scan |
| 5 | `svg_text_live` | ≥6 `<text>` elements, no raster `<image>` | regex count over the SVG |
| 6 | `svg_no_raster` | 0 embedded raster images | regex count (`warn` severity) |
| 7 | `svg_font_declared` | at least one `font-family` declaration | regex over `style=` attributes |
| 8 | `pdf_text_roundtrip` | ≥60% of the figure's labels come back from `pdftotext` | labels extracted from the plan vs text recovered from the PDF |
| 9 | `text_inside_panels` | 0 elements outside their panel bbox | element bboxes from the registry vs panel boxes |
| 10 | `min_font_size` | ≥4.95 pt | minimum of the recorded font sizes |
| 11 | `text_overlap` | 0 significant text/text overlaps | pairwise bbox intersection > 40% of the smaller box |
| 12 | `evidence_coverage` | ≥60% of text elements carry a resolvable evidence id | registry evidence ids vs `evidence.json` |
| 13 | `evidence_used` | reports how many distinct ids were used | id set |
| 14 | `palette_colorblind` | min CIE76 distance ≥20 normal, ≥20 under deuteranopia and protanopia | palette converted through the simulation matrices |
| 15 | `palette_grayscale` | min luminance distance ≥5 | ITU-R BT.601 luminance |
| 16 | `four_elements` | roles in reading order include problem → (method\|mechanism) → results → conclusion | plan roles |
| 17 | `units_present` | the results axis or unit is non-empty | chart model |
| 18 | `legend_present` | grouped charts declare a legend | chart model series count |
| 19 | `sources_listed` | ≥1 source file listed with sha256 | plan sources |
| 20–23 | `file_svg` `file_pdf` `file_png` `file_gray` | file exists, non-trivial size, sha256 recorded | filesystem |

## Determinism check

`run` renders the same plan twice — once into `<work>/_repro_base`, once into `<out>` — and compares
sha256 per format. `result.reproducibility.identical` reports each format. All three are expected to be
`true`: SVG hash salt, PDF timestamps and PNG metadata are all pinned. A `false` means the typesetter
has picked up state (usually a font list change or an unseeded RNG) and the run should be treated as
suspect even if the checks pass.

## Reading a failure

- `text_inside_panels` / `text_overlap` — a layout bug; fix the panel arithmetic, do not shrink the type.
- `min_font_size` — the panel is over-filled; shorten the plan text or accept a truncation, which is
  recorded and makes the status `PARTIAL` (honest) instead of illegible (silent).
- `pdf_text_roundtrip` — usually a CJK subset-font issue: check that `pdf.fonttype = 42` and that the
  chosen family has a ToUnicode map (PyMuPDF reports `uni`).
- `evidence_coverage` — a sentence was composed rather than lifted; either attach the id or remove the
  sentence.
- `palette_colorblind` — a colour was added outside the palette file.

## Manual acceptance in four steps

1. Open `figure.png` at 100%: read it without the paper. If the four panels do not tell the story,
   the plan is wrong — edit `plan.json`, re-run `build`.
2. Open `figure.svg` in Inkscape/Illustrator: select one label and retype it. If you cannot, the
   editable-source requirement is not met.
3. Pick any number in the figure and follow it: `result.json → element_sources[element_id] → file,
   page, quote`. If the quote is not there, the number is unsourced.
4. Read `uncertainty`: it lists what the skill decided on its own. Anything in `assumptions` that you
   disagree with is a plan edit, not a re-render.
