# pulpscrape

Find, crop and export illustrations from scanned magazine PDFs (old SF pulps and digests).

Pipeline: original page scan → illustration detection → merge/pad/filter boxes → full-res crop
→ perceptual-hash dedupe → `manifest.jsonl` → review in the browser.

## Setup

```sh
uv sync                 # base: computer-vision detector only
uv sync --extra yolo    # optional: DocLayout-YOLO layout model (pulls torch, ~1-2 GB)
```

## Use

```sh
# try a few pages first, with debug previews of the detected boxes
uv run pulpscrape extract samples/astounding-1952-03.pdf --pages 1-20 --debug

# a whole folder
uv run pulpscrape extract ~/Pulps -o out

# also grab drop caps, dividers and small spot art
uv run pulpscrape extract ~/Pulps -o out --ornaments

# review: click a crop to cycle pending -> rejected -> accepted
# the Scrape… button runs extract from the browser on files in samples/ (--sources DIR to change)
uv run pulpscrape review out

# move rejected crops out of the way
uv run pulpscrape prune out
```

Output:

```
out/
  manifest.jsonl            one record per crop: pdf, page, bbox, detector, score, phash, status
  <pdf-name>/<pdf-name>_p047_01.png
  <pdf-name>/ornaments/<pdf-name>_p047_o02.png   (with --ornaments)
  _debug/<pdf-name>_p047.jpg   (with --debug) previews: red = illustration, blue = ornament
  _rejected/...             (after prune)
```

## Review page

- Click an image to cycle **pending → rejected → accepted**.
- **Issues / Wall**: Issues is a grid of scraped issues (cover, counts, progress bar); click one to
  open just that issue. Wall shows everything, grouped by issue: click an issue's name to
  collapse/expand it (remembered), or use **Expand all / Collapse all**.
- 🗑 on a crop (shows on hover) deletes that image file and its record. Shift-click skips the confirm.
- **Tags**: type in a card's `+ tag` box and press Enter (commas for several). Click × on a chip to remove it.
- **Search** box: comma-separated terms; each must match a tag exactly or appear in the issue
  name / label / `p12`. Click a tag in the tag bar to add or remove it from the search.
- **Tag shown / Untag shown**: apply tags to every crop currently shown (filter or search first).
- Tags are stored in `manifest.jsonl` as `"tags": [...]`, lowercased.
- Each issue heading has **Mark done** (★, saved in `out/done.json`; **Hide done** filters them out)
  and **Remove scrape** (deletes that issue's crops, debug previews and records, tags included;
  the source PDF is untouched). In the Scrape picker, ✓ = scraped, ★ = marked done.

## Detectors

- `cv`: no ML. Glyph-sized connected components are treated as text; large ink blobs and
  dense halftone dot fields are treated as illustration. Fast and needs no extra installs,
  but it's heuristic.
- `yolo`: DocLayout-YOLO (DocStructBench weights, downloaded from Hugging Face on first use),
  keeping `figure` boxes. Falls back to `cv` on pages where it finds nothing. Use `--device mps`
  on Apple Silicon.
- `both`: union of the two.
- `auto` (default): `yolo` if installed, else `cv`.

## Ornaments (`--ornaments`)

A second pass for elements the illustration pass is too coarse for. Each gets a `label`:

- `dropcap`: square-ish, 2–9 text lines tall, text to its right, column edge to its left
- `ornament`: wide band sitting on its own row (no text beside it, a gap above and below), e.g. dividers
- `spot`: other small free-standing art

Rows of large similar letters (headlines) are skipped. Repeated dividers/headers are deduped, so
you get one copy each. Use the review page's **Ornaments** filter to check them.

Page 1 is saved whole as the cover (`--no-cover` to turn off).

## Tuning

| Symptom | Try |
|---|---|
| Small spot art missed | `--min-area 0.008` |
| Text columns detected as art | `-d yolo`, or raise `--conf` |
| Same header art repeated each story | already deduped; raise `--dedupe` to be looser |
| Divider missed because it sits close to text | it needs about one line of white space above and below; tweak `detect_ornaments` in `detect_cv.py` |
| Crops cut too tight | `--pad 0.015` |
