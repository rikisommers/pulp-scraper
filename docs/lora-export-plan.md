# Plan: export sets to LoRA training datasets

Status: **phase 1 built** (`pulpscrape export`, see README). **Phase 2 in progress:** Export panel, live preview, style/subject focus, collections, saved filters and CLIP image search built; caption editing not yet. Phases 3–4 not started.

**First target: Flux LoRA on Replicate** (`ostris/flux-dev-lora-trainer`). Phase 1 defaults:
- preset `replicate`;
- natural-language captions;
- minimum side 1024 (warns below 1024, skips below 512);
- output is a zip ready to upload.

**Target pipeline: Flux still → HunyuanVideo.** A Flux style LoRA makes stills; HunyuanVideo
(image-to-video) animates them. HunyuanVideo can also be trained as a LoRA on the same stills
(image-only datasets work in diffusion-pipe and musubi-tuner), which helps keep the style while things move.

**Not pulp-only.** Pulp magazines are the first source, but the export must work for any style
(any scanned source). Nothing in captions or presets should assume pulp; style words come from the export settings.

## Goal

Turn reviewed crops into a training-ready folder. The input is either one **set** (one issue) or a
**set of sets** (several issues, everything with a tag, or the current selection). Any common LoRA
trainer should be able to train on the result without manual fixing.

## The common format

Nearly every trainer reads the same thing: **an image plus a caption file with the same stem**.

```
dataset/
  astounding_1937_19-1_p002_01.png
  astounding_1937_19-1_p002_01.txt   ← "pulpart, pen and ink illustration, rocket, astronaut, 1937"
```

This is read by kohya_ss / sd-scripts, ai-toolkit, OneTrainer, SimpleTuner and diffusion-pipe.
Trainers bucket images by aspect ratio, so **images are not cropped to squares**. Presets only
change the folder layout and the small config file written next to it.

| Preset | Layout | Extra file |
|---|---|---|
| `replicate` (default) | flat, zipped: `<name>.zip` holding `*.png + *.txt` | none; trigger word and steps are set in the Replicate form |
| `flat` | `dataset/*.png + *.txt` | none |
| `kohya` | `dataset/<repeats>_<trigger>/*.png + *.txt` | `dataset.toml` (resolution, buckets, caption_extension) |
| `ai-toolkit` | flat | `config.yaml` snippet (`folder_path`, `caption_ext: txt`, `resolution: [512, 768, 1024]`) |
| `onetrainer` | flat | `concept.json` |
| `hf` | `train/*.png` | `metadata.jsonl` (`file_name`, `text`), ready for `datasets.load_dataset("imagefolder")` or a Hub push |

## Choosing what goes in

- **Scope:**
  - the selected crops (the new bulk select);
  - everything currently shown (filters and search apply);
  - chosen issues;
  - a tag query.
- **Default filter:** `status == accepted`, kind `illustration`.
  - Titles and drop caps are opt-in. Lettering should usually be its own LoRA, separate from art style.
- **Set size guidance** (Flux on Replicate is happiest at about 10–50 strong images):
  - Nothing is cut automatically.
  - The GUI shows a running count against the target band. It warns when the export is still under 10,
    when it reaches the sweet spot, and when it goes past 50 ("more images = longer training, rarely better style").
  - The CLI prints the same warning.
  - The band can be changed with `--target 10-50`.
- **Dedupe across sets** by `phash` distance. Cover reprints and house ads repeat between issues.
- **Balance between sets** (kohya preset): pick per-issue repeats so a 60-crop issue doesn't drown
  out a 10-crop one. The option is "equal weight per issue" or "equal weight per image".

## Collections

A collection is a `set:<name>` tag. Issues mix many kinds of art, so sets are built across issues by
filtering or searching, selecting, and tagging the selection. A crop can be in several collections, and nothing is copied.
Collection tags are never captioned. Exporting a collection saves the tag (not a fixed id list), with status
`unrejected` and every kind, so re-running the export picks up what was added since.

One collection makes one zip and one LoRA. To combine a style with a subject, train two LoRAs and stack them
at generation (Replicate's trained Flux models take an `extra_lora` input), rather than mixing both into one set.

## Saved filters

A saved filter is a named rule set (`OUT/filters.json`): *field* is / is not *value*, matching all or any rules.
Fields: type, style, subject, collection, tag, magazine, decade, status, issue. It's the dynamic counterpart of a
`set:` collection. Exports store the filter's name and re-read it each run. The rules are evaluated in
`filters.py` and, for the page, in JavaScript in `review.py`; keep the two in step.

## Style vs subject LoRAs

A LoRA learns what the captions leave out, so the two kinds need opposite captions. Each crop has one broad
**type** (image, text, text + image, logo, drop cap, ornament; the detector's guess unless set by hand) and any number of tags:
`style:<word>` describes the look (`style:lineart`, `style:crosshatch`); `subject:<word>` or an unprefixed tag describes
what's shown (`subject:robot`, `subject:face`); `set:<name>` is a collection and is never captioned.

| Focus | Pick crops | Trigger stands for | Captions include | Captions leave out |
|---|---|---|---|---|
| `style` (default) | one look, varied content | the look | content tags | `style:` tags |
| `subject` | one subject, varied looks | the `--subject` tags | `style:` tags, other content | the subject tags |

The style phrase (`--style`) is used in both; leave it empty for a style LoRA if the trigger should carry everything.

## Image processing

- Convert to RGB. Scans are often grayscale, and some trainers fail on 1-channel images.
- **Minimum size:** warn about, or skip, crops whose short side is below the base model's resolution.
  - SD 1.5: 512.
  - SDXL / Flux: 1024 (upscaling is flagged, never silent).
- **Maximum size:** downscale the long side to a cap (default 2048) to keep the dataset small. Never upscale by default.
- Format: PNG (lossless) by default, with optional high-quality JPEG/WebP.
- Optional: trim leftover white margins, and a halftone/descreen pass (a later phase; it can help or hurt style).

## Captions

A crop's caption is built from template parts, previewed in the GUI before export:

1. **Trigger word**, set per export (`--trigger`, or the Export panel field), e.g. `pulpart`.
   It should be unique and not a real word. It's saved in `export.json`, so re-running an export keeps it.
   Different zips can use different triggers (one per magazine or era, say).
   A **style phrase** (`--style`, e.g. `pulp magazine`, `Victorian engraving`) is set the same way
   and saved in `export.json`; captions never hardcode a style.
2. **Tags**, which we already have, as a comma list.
3. **Derived bits**:
   - kind (`pen and ink illustration`, `title lettering`, `drop cap`);
   - era (`1937`, from the issue name);
   - magazine name (optional; usually left out so the LoRA learns style, not a label).
4. **Free-text caption**: a new optional `caption` field on the record, editable in the gallery.

Caption modes:

- `tags`: booru-style comma list. Good for SD 1.5 / SDXL.
- `natural`: one sentence built from the same data. Better for Flux / SD3, so it's the default for the `replicate` preset.
  Example: `pulpart, a 1937 pen and ink pulp illustration of a rocket and an astronaut`.
- `none`: images only. Replicate's trainer can then auto-caption with LLaVA (its `autocaption` option),
  using the trigger word as `autocaption_prefix`. Useful as a quick baseline.
- `auto` (later phase): generated by a vision model, kept for review rather than trusted blindly.
  - Local options: Florence-2, JoyCaption.
  - Or the Claude API.

## Output and reproducibility

```
exports/<name>/
  dataset/...            # per preset
  export.json            # settings, record ids, source issues, phash, timestamp
  <name>.zip             # optional, for uploading to a cloud trainer
```

`export.json` makes an export repeatable after more review. Re-running the same export updates
the dataset in place (adds new crops, removes ones that were rejected since).

## Interfaces

- **CLI:**

  ```sh
  pulpscrape export out --name pulp1937 --preset kohya --trigger pulpart \
      --issues "Astounding*1937*" --tags rocket,space --status accepted \
      --captions tags --min-side 768 --max-side 2048
  ```
- **GUI:** an **Export…** panel next to Scrape…, with these fields:
  - name, trigger, preset;
  - scope (selected / shown / issues);
  - caption mode;
  - size limits, with a live count, warnings ("12 crops below 1024px") and caption previews.

  It runs through the existing job queue, so progress shows in the same log.

## Phases

1. **Core:** `pulpscrape export` CLI with `replicate`, `flat` and `kohya` presets, tag captions, size checks, dedupe and `export.json`.
2. **GUI:**
   - Export panel. *(built, with live preview and style/subject focus)*
   - `caption` field and editor in the gallery.
   - Caption preview. *(built)*
   - Export from the current selection. *(built)*
   - Collections: `set:` tags, Tag/Untag on the selection, export by collection. *(built)*
   - Crop type you can set by hand, `subject:` tags, magazine/decade filters, `!tag` exclusion. *(built)*
   - Filter builder with saved filters, exportable. *(built)*
   - CLIP image search (local, optional `clip` extra): Find in images, More like these, Select all / Unselect all, delete a tag everywhere. *(built)*
   - CLIP tag suggestions: ✦ on a tag ranks untagged crops by the tagged examples plus the tag's words; select all, untick misses, tag. *(built)*
3. **More presets:** a HunyuanVideo preset first (`diffusion-pipe` / `musubi-tuner`: flat image + `.txt`,
   a dataset `.toml`, lower training resolution), then ai-toolkit, OneTrainer and `hf` (including an optional Hub push), plus per-issue balancing.
4. **Auto-captioning:** an optional extra dependency, plus a review queue for generated captions.

## Open questions

- ~~Which trainer and base model first?~~ Decided: Flux dev LoRA on Replicate.
- ~~How to handle large sets?~~ Decided: no automatic cut; warn on reaching and passing the optimal size.
- ~~One trigger word or several?~~ Decided: set per export / zip.
- Train a HunyuanVideo LoRA on the stills, or only feed Flux outputs into image-to-video?
- Should text inside illustrations (speech balloons, signatures) be tagged so it can be avoided at generation time?
