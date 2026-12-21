# Virgil Finlay LoRA: handoff notes (as of 2026-12-22)

Context for picking this work up in a new session. Wider goal: Flux style LoRA → HunyuanVideo, any style.

## Where things are

- **Replicate model:** `rikisommers/virgil-test` (Flux dev LoRA, trained with `ostris/flux-dev-lora-trainer`)
  - current version `88170b2e604b04508b2fc75bfff120aec632ee701eeb4e252c182e926bc73de8` (training `74rywsarm9rmr0d2j8tb6eejj0`, 2026-12-20)
  - earlier version `51e5add999bc66dcfefdd69e95c82305df2e5a76bb812de406265e30294c4fa7`
- **v1 training set:** `out/exports/virgil/` (35 crops, `virgil.zip`, settings in `export.json`)
- **Replicate API:** set `REPLICATE_API_TOKEN` in the shell (`! export REPLICATE_API_TOKEN=...`). Never write it into files.
  The old token was pasted into a chat: **rotate it.**
  - list runs: `curl -s -H "Authorization: Bearer $REPLICATE_API_TOKEN" https://api.replicate.com/v1/predictions`
  - list trainings: `.../v1/trainings`
  - a run's seed is in its `logs` ("Using seed: N"), even when none was set

## v1 training settings (and what was wrong)

steps 1000 · lora_rank 16 · lr 0.0004 · batch 1 · resolution 512,768,1024 · autocaption false ·
caption_dropout 0.05 · **trigger_word `VIRG`**, but every caption starts with **`virgil,`** (mismatch).
Captions are hand-written and long, and describe the decorative motifs ("swirling clouds",
"concentric rings", "framed by organic patterned shapes"…), so those motifs got tied to those words,
not to the trigger.

## What we learned from testing (2026-12-21/22)

- **Trigger:** `virgil,` gives the cleanest style. `VIRG,` distorts at scale > 1. `VIRG virgil,` recalls the
  scans too closely and adds fake printed caption text. Use `virgil,`.
- **LoRA scale:** 1.0. Anything above 1 breaks down (1.5+ turns into pure texture plus scan text).
- **Guidance:** about 2.2–3. High guidance (6+) gives slick realistic or CGI Flux. Lower lets the LoRA through.
- **Steps:** 28 (default). Some early tests also changed steps by accident.
- **Seeds:** fix the seed for comparisons. Good ones: 38535 (train, run `gv3gwphgr9rmw0d2jy2tqhxwz8`),
  4000, 2000. A "seed fixed it" result just means that seed suited the prompt.
- **Prompts:** simple subject prompts work best (run `gv3gwphgr9…`: `VIRG, a train cominig out of a tunnel`).
  Strong concepts override the style (sunset, Mona Lisa, propaganda poster, Lone Ranger, nudes → photo).
- **Motif words in the prompt work** (rings, borders, stars, white-on-black all appear) but they swamp
  the subject and cause mutations (tracks that don't meet). Use at most 1–2. Decision: **retrain so the
  trigger brings the motifs itself.**

Good starting settings: `model dev, seed 2000|4000|38535, lora_scale 1, guidance 2.2–3, steps 28, 1:1, 1 MP, prompt "virgil, <simple subject>"`.

## v2 plan: motif-focused retrain

Motifs wanted: swirls, concentric rings, bubbles, star fields, radiating lines, organic borders,
negative space (big black or white areas).

**Set requirements**
- 45–60 images from all 663 Finlay crops (Weird Tales, Famous Fantastic Mysteries, Art of Virgil Finlay).
- **Whole illustrations, not motif-only crops** (the model needs to learn *where* decoration goes around
  a subject). At most 10–15% standalone pattern pieces, captioned `virgil, an abstract design`.
- ≥ 10 images per motif, ≥ 70% of images with 2+ motifs.
- Subject mix: figures and faces ~40%, creatures ~20%, hard-edged objects (rockets, machines,
  buildings) ~20%, landscape, cosmic or abstract ~20%.
- Reject or archive: printed text, faded or low contrast, yellow paper, halftone or moiré or folds or
  bleed-through, cut-off crops, near-duplicates. Short side ≥ 1024 px (768 minimum).
- Keep v1 images that are crisp and have 2+ motifs.
- **Resolution by source:** *The Art of Virgil Finlay* crops are all small (median short side 440px, none ≥ 768), so
  use them only as a last resort. The two portfolio volumes (Weird Tales, Famous Fantastic Mysteries) are ~3000px.
  Across the Finlay crops: 425 good (≥ 1024), 44 fair, 194 small. Review page: card size label, `size:small` search, **Size** filter.

**Captions:** `virgil, <subject only>`, with no motif, style or artist words. Motifs are `style:` tags in the app,
which the exporter leaves out of captions in style focus. v1 crops have hand-written captions that
override generated ones: strip the motif phrases from them.

**Training:** trigger_word `virgil` · steps 1500–2000 · lora_rank 32 · lr 0.0004 ·
caption_dropout 0.1 · resolution 512,768,1024 · autocaption false. Save as a new version.

**Acceptance test** (same seeds and settings on v1 and v2: scale 1, guidance 3, 28 steps):
- `virgil, a train coming out of a tunnel` (38535, 4000)
- `virgil, a cowboy rides into the sunset` (14438, 1234)
- `virgil, a woman riding a horse` (50368)
- `virgil, a warlock riding a giant falcon` (60689)
- `virgil, a valley of pyramids` (54983)

Pass: 4 of 5 show the style and at least one motif with no motif words in the prompt, and the structure holds.

## Done so far (2026-12-22)

- **Motif candidates tagged** in `out/manifest.jsonl` (backup: `out/manifest.backup-2026-12-22.jsonl`),
  all also in collection **`set:virgil-v2`** (145 crops):
  - by CLIP search: `style:swirls` 40, `style:rings` 40, `style:bubbles` 40, `style:stars` 40,
    `style:radiating` 40, `style:border` 20 (weak matches)
  - `style:void` 30, by a pixel score for large flat black or white areas (mixed: also catches L-shaped crops)
  - These are **unreviewed candidates**: untag the misses, then use ✦ on a tag for more.
  - Scripts used: `scripts/virgil/motifs.py` (CLIP, run with `uv run python`), `scripts/virgil/void.py`.
- **Archive feature** (`archive:<reason>` tags; see README → Organising crops): hidden from views,
  never exported or captioned. Selection bar and gallery **Archive…** (gallery key Z), header toggle
  **Archived: hidden / shown / only**, filter-builder field **Archived as**. Code in `export.py`,
  `filters.py`, `review.py`. Tested: JS parses, page serves, export exclusion and captions checked on the
  real manifest. **Not yet clicked through in a browser. Not committed.**

## Next steps

1. User: review `set:virgil-v2` in the app (`uv run pulpscrape review out`): untag misses, archive bad
   scans, crop out text, accept keepers. Fill thin motifs (border, void) with ✦ suggestions.
2. Optional: auto-flag `archive:lowres` (short side < 768/1024) and `archive:duplicate` (phash).
3. Strip motif phrases from hand-written captions on reused v1 crops (or clear them).
4. Export with style focus, trigger `virgil`, collection `set:virgil-v2` (accepted only).
5. Train v2 with the settings above, run the acceptance test, compare with v1.
6. Commit the archive feature once it has been tried in the browser.
