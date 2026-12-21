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

## Organising crops

- **Type** (one per crop): image, text, text + image, logo, drop cap, ornament. The detector guesses it; fix it by selecting crops and choosing from **Set type…** in the selection bar (✎ on a card means it was set by hand). The type buttons in the header filter by it.
- **Tags** (as many as you like), by prefix:
  - `style:lineart`, `style:crosshatch`: the look.
  - `subject:robot`, `subject:face`: what's shown. Plain tags without a prefix count as subjects too.
  - `set:robots`: a collection.
  - `archive:text`, `archive:faded`: archived, with the reason (see below).
  - The tag bar groups them in that order: collections, styles, subjects, the rest, then archive reasons.
- **Archive** (keep a crop but get it out of the way): select crops and pick a reason from **Archive…** in the selection bar, or in the gallery (**Z**). Reasons: printed text, faded / low contrast, yellow paper, halftone / moiré / folds, cut-off crop, duplicate, too small. **Unarchive** removes them.
  - Archived crops stay in `manifest.jsonl` (as `archive:<reason>` tags) but are hidden from every view, and **never exported or captioned**, whatever the export scope.
  - The **Archived: hidden / shown / only** button in the header switches what you see. Clicking an `archive:` chip in the tag bar, or a filter rule *Archived as … is …*, shows those crops even while archived ones are hidden.
  - Fix and bring back: crop out the problem (C), then **Unarchive**.
- **Size** (for training sets): each card shows the crop's width × height, coloured by its short side: green ≥ 1024 (good), amber 768–1023 (fair), red < 768 (small). Search `size:small`, `size:fair` or `size:good`, or use the filter builder's **Size** field. Example: `set:virgil-v2, size:small`, then **Select all** → **Archive… → Too small**.
- **Filtering:**
  - Click a tag chip to show only crops with it; **Shift-click** to hide crops with it.
  - In the search box, `!tag` excludes. Terms are comma separated and all must match, e.g. `subject:robot, !style:halftone`.
  - **Magazine** and **decade** pickers read the issue name (`AN_1960_06.pdf` → AN, 1960s). To show a code under a proper name, or to merge spellings, add `OUT/magazines.json`:
    `{"AN": "Analog", "Astounding Science Fiction": "Astounding"}`
- **Filter builder** (**Filters…** in the header): rules of the form *field* is / is not *value*, matching **all** or **any** of them.
  - Fields: type, style, subject, collection, any tag, magazine, decade, status, and issue name (contains).
  - Example: Style is crosshatch · Subject is robot · Decade is not 1970s.
  - **Save filter** stores the rules under a name in `OUT/filters.json`. Saved filters are listed in the header and act as self-updating collections: as you tag more crops, more match.
  - The builder combines with the quick filters (status, type buttons, magazine, decade, search).
  - Export a saved filter from **Export… → Crops → Saved filters**, or `pulpscrape export out -n NAME --filter "crosshatch robots"`. Each run re-reads the filter, and rejected crops stay out unless the filter has a status rule.

## Image search (CLIP, optional)

Search crops by what's in the picture, and find more like the ones you've picked, before anything is tagged.

```sh
uv sync --extra clip            # PyTorch + OpenCLIP, ~550 MB in .venv
uv run pulpscrape embed out     # index every crop: ~3 min for 3,000 on Apple silicon
```

- **Find in images** (header box): type a description (`robot with ray gun`, `woman's face`, `crosshatched landscape`) and press Enter.
- **More like these** (selection bar): ranks everything by similarity to the selected crops. It picks up style as well as subject.
- **Tag suggestions:** click **✦** on a tag in the tag bar, or type the tag in Find in images (`subject:robot`, or `subject:robot = a tin robot` to describe it your way). It shows only crops *without* that tag, ranked by how much they look like the crops already tagged plus the tag's words, and fills the tag box. **Select all**, untick the misses, **Tag**, then ✦ again: each round has more examples, so suggestions get better. `set:` tags use only their examples once they have some.
- Results show best first with a similarity score, limited to the top 50/100/200/500. Every other filter still applies, so **Select all** (or ⌘A), **Tag** and **Export → Shown now** work on the results. **Clear ranking** returns to the normal view.
- New crops (after a scrape or a manual crop) aren't searchable until you index again: the bar shows how many are missing, and **Update index** runs it from the page. Only new or changed crops are processed.
- **Where things live:**
  - The model (OpenCLIP ViT-B/16, LAION-2B, ~570 MB) downloads once into `~/.cache/huggingface`. To keep it elsewhere, e.g. an external drive, create a folder there and set `export PULPSCRAPE_MODEL_DIR=/Volumes/Drive/models` in `~/.zshrc`. If that folder is missing (drive unplugged) it stops with an error rather than downloading again.
  - The index is `OUT/_clip/` (~5 MB per 3,000 crops).

## Export a LoRA dataset

Accepted crops become a training set: each image gets a same-name `.txt` caption.
The default preset makes a zip for Replicate's Flux LoRA trainer (`ostris/flux-dev-lora-trainer`).

```sh
uv run pulpscrape export out -n astounding37 -t pulpart -s 'pulp magazine' --issues 'Astounding*1937*'
# → out/exports/astounding37/astounding37.zip   (upload as input_images; set the same trigger word)
```

- **What goes in:** accepted `illustration` crops by default.
  - `--issues` takes globs on the issue name, `--tags` requires every listed tag, `--status`, `--kinds` and `--no-covers` filter further.
  - `--ids FILE` takes an exact list of crop ids.
  - Near-duplicates across issues are dropped (`--dedupe`).
- **Captions** (`--captions`):
  - `natural` (default, best for Flux): e.g. `pulpart, a 1937 black and white pulp magazine illustration featuring rocket and astronaut`. It's built from the trigger, year, colour/black-and-white, the `--style` phrase (here `pulp magazine`; without it, just `illustration`), crop type and your tags. Set `--style` for any source, e.g. `'Victorian engraving'`.
  - `tags`: a comma list.
  - `none`: images only, so Replicate's `autocaption` can write the captions.
- **Collections:** a tag starting with `set:` (`set:robots`) groups crops across issues; it's never written into captions.
  - In the review page, select crops (Shift-click for ranges), type `set:robots` in the selection bar and press **Tag**. **Untag** or the × on a chip takes crops out.
  - Collection chips come first in the tag bar; click one to see that collection.
  - Export one with `--tags set:robots --status unrejected` (accepted or pending), or pick it under **Crops** in the Export panel. The export keeps the tag, so a re-run picks up crops added since.
- **Style or subject** (`--focus`): a LoRA learns whatever the captions leave out, so the two need opposite captions.
  - Tag the look with `style:` (`style:halftone`) and what's shown with `subject:` or no prefix (`subject:robot`). Captions write `subject:robot` as just "robot".
  - `style` (default): crops in one look with varied content. Captions list the content tags and leave out `style:` tags, so the trigger takes the look.
  - `subject`: crops of one subject in varied looks, plus `--subject robot` (the tags the trigger stands for). Captions spell out the `style:` tags and the rest of the scene, and leave out the subject tags.
- **Sizes:** crops under `--skip-below` (512) on the short side are skipped. Crops under `--min-side` (1024) are kept, with a note. The long side is reduced to `--max-side` (2048).
- **Set size:** it warns below and above the `--target` sweet spot (10–50 images). Nothing is cut automatically.
- **Presets:** `replicate` (flat zip), `flat` (folder), `kohya` (`<repeats>_<trigger>/` plus `dataset.toml`).
- **Re-running:** run the same `-n` again to rebuild that export from current review state. Its settings (trigger, filters) are reused from `export.json`, and any option you pass overrides them.

The same export runs from the review page: **Export…** in the header. It previews the count, size warnings and sample captions as you change the settings, and can export everything accepted, what's shown, the current selection (also **Export…** in the selection bar), a collection or a saved filter. It starts on whatever you're looking at: your selection, a collection chip you clicked, or the filtered view. Re-using a name loads that export's settings. **Stop export** cancels a running export without touching the rest of the queue; the folder is marked unfinished (and has no zip) until you export again.

See `docs/lora-export-plan.md` for the next phases (caption editing, more presets).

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
