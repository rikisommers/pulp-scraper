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

# also grab drop caps only, or drop caps + dividers + small spot art
uv run pulpscrape extract ~/Pulps -o out --dropcaps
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
  <pdf-name>/titles/<pdf-name>_p012_t01.png      standalone heading lettering
  <pdf-name>/dropcaps/<pdf-name>_p047_d02.png    (with --dropcaps or --ornaments)
  <pdf-name>/ornaments/<pdf-name>_p047_o03.png   (with --ornaments)
  _debug/<pdf-name>_p047.jpg   (with --debug) previews: red = illustration, blue = ornament
  _rejected/...             (after prune)
```

## Review page

- Click an image to open it in the **gallery**; click the caption row (`p12 · label`) to cycle
  **pending → rejected → accepted** without opening it.
- **Gallery** keys: ← → (or J/K) step through the crops shown when you opened it, Home/End jump,
  **A** accept and **X** reject (both move to the next crop), **P** pending, Space cycles,
  **T** adds a tag, **C** crops, Del deletes, Esc closes. Tags, caption and 🗑 work as they do on the card.
- **Crop** (C): drag a box over the image and press Enter or **Save crop** to trim the file on disk.
  The first crop keeps the untouched file in `out/_originals/`. Later crops are cut from that copy,
  so JPEGs don't lose quality, and **Restore original** puts it back. The record's `bbox` and
  `phash` are updated, and `orig_bbox` keeps the original box.
- **Scrape…** panel: tick one or more sources (✓ scraped, ★ done; **Select unscraped** picks all new
  ones), choose options, **Add to queue**. Jobs run one at a time; new crops appear as each issue
  finishes. × removes a queued item, **Stop all** cancels the running one and clears the queue.
- Kind filters: **Art**, **Titles**, **Drop caps**, **Ornaments**.
- **Issues / Wall**: Issues is a grid of scraped issues (cover, counts, progress bar); click one to
  open just that issue. Wall shows everything, grouped by issue: click an issue's name to
  collapse/expand it (remembered), or use **Expand all / Collapse all**.
- 🗑 on a crop (shows on hover) deletes that image file and its record. Shift-click skips the confirm.
- **Select**: tick the box on a crop (top-left, shows on hover). Shift-click ticks a range, and the
  **Select** button on an issue heading ticks every crop shown in that issue. A bar at the bottom
  offers **Accept**, **Reject**, **Select all shown**, **Clear** (Esc) and **Delete** (Del), which deletes
  the selected image files and their records.
- **Tags**: type in a card's `+ tag` box and press Enter (commas for several). Click × on a chip to remove it.
- **Search** box: comma-separated terms; each must match a tag exactly or appear in the issue
  name / label / `p12`. Click a tag in the tag bar to add or remove it from the search.
- **Tag shown / Untag shown**: apply tags to every crop currently shown (filter or search first).
- Tags are stored in `manifest.jsonl` as `"tags": [...]`, lowercased.
- The grid shows cached thumbnails (`out/_thumbs/`, 480px JPEG, made on first view and redone after a crop).
  Safe to delete; the gallery and crop tool always use the full image.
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

- `dropcap`: one large letter (~4–9 text lines tall), body text beside its full height, column edge to
  its left, no similar-sized letters next to it. Saved to `dropcaps/`. `--dropcaps` extracts just these.
- `ornament`: wide band sitting on its own row (no text beside it, a gap above and below), e.g. dividers
- `spot`: other small free-standing art

Rows of large similar letters (headlines) are skipped. Repeated dividers/headers are deduped, so
you get one copy each. Use the review page's **Ornaments** filter to check them.

## Titles

Main-pass boxes that are mostly large lettering of one size (story headings like "Startling",
"Conquest") are labelled `title` and saved to `titles/`. A heading drawn into artwork stays an
illustration.

Page 1 is saved whole as the cover (`--no-cover` to turn off).

## Tuning

| Symptom | Try |
|---|---|
| Small spot art missed | `--min-area 0.008` |
| Text columns detected as art | `-d yolo`, or raise `--conf` |
| Same header art repeated each story | already deduped; raise `--dedupe` to be looser |
| Divider missed because it sits close to text | it needs about one line of white space above and below; tweak `detect_ornaments` in `detect_cv.py` |
| Crops cut too tight | `--pad 0.015` |
| Every page saved as `fullpage` | the scan has a dark border; `cv` now detects the paper and ignores the border. Re-extract the issue |
