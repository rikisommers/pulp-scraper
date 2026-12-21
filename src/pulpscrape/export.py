"""Export reviewed crops as a LoRA training dataset (image + same-name .txt caption).

Presets only change the layout around that common format:
  replicate  flat folder, zipped, for Replicate's Flux LoRA trainer (ostris/flux-dev-lora-trainer)
  flat       flat folder
  kohya      <repeats>_<trigger>/ subfolder plus dataset.toml for kohya_ss / sd-scripts
"""

from __future__ import annotations

import fnmatch
import json
import re
import shutil
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

from . import filters
from .manifest import Manifest
from .phash import distance, from_hex

PRESETS = ("replicate", "flat", "kohya")
CAPTIONS = ("natural", "tags", "none")
# broad type, one per crop: the detector's guess, or the "type" you set in the review page
KINDS = ("illustration", "title", "mixed", "logo", "dropcap", "ornament")
FOCUSES = ("style", "subject")
STYLE_PREFIX = "style:"  # tags like style:halftone describe the look; every other tag describes content
SUBJECT_PREFIX = "subject:"  # subject:robot reads as "robot"; unprefixed tags are content too
SET_PREFIX = "set:"  # collection tags (set:robots) group crops across issues; never captioned
ARCHIVE_PREFIX = "archive:"  # archive:text, archive:faded…: kept in the manifest, never exported or captioned
ARCHIVE_REASONS = ("text", "faded", "yellow", "halftone", "cutoff", "duplicate", "lowres")


def is_archived(r: dict) -> bool:
    return any(t.startswith(ARCHIVE_PREFIX) for t in r.get("tags", []))
SETTINGS_FILE = "export.json"


@dataclass
class ExportOptions:
    name: str
    preset: str = "replicate"
    trigger: str = ""
    style: str = ""  # style phrase for captions, e.g. "pulp magazine" or "Victorian engraving"
    focus: str = "style"  # style: trigger learns the look; subject: trigger learns the --subject tags
    subject: list[str] = field(default_factory=list)  # subject focus: tags the trigger stands for
    filter: str = ""  # name of a saved filter (OUT/filters.json); re-read on every run
    issues: list[str] = field(default_factory=list)  # globs on the issue name, any may match
    tags: list[str] = field(default_factory=list)  # every tag must be present
    ids: list[str] = field(default_factory=list)  # explicit crops (overrides the filters above)
    status: str = "accepted"  # accepted | pending | rejected | unrejected | any
    kinds: list[str] = field(default_factory=lambda: ["illustration"])
    covers: bool = True
    captions: str = "natural"
    min_side: int = 1024  # warn below this short side
    skip_below: int = 512  # skip below this short side (0 = keep everything)
    max_side: int = 2048  # downscale long side to this (0 = never)
    fmt: str = "png"
    dedupe: int = 6  # phash distance; -1 disables
    target: tuple[int, int] = (10, 50)  # sweet-spot dataset size
    repeats: int = 0  # kohya only; 0 = auto

    @classmethod
    def from_dict(cls, d: dict) -> ExportOptions:
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        if "target" in known:
            known["target"] = tuple(known["target"])
        return cls(**known)


def slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("_") or "export"


def kind_of(r: dict) -> str:
    # mirrors the review page: a type set by hand wins; older manifests stored drop caps as kind "ornament"
    if r.get("type") in KINDS:
        return r["type"]
    if r.get("label") == "dropcap":
        return "dropcap"
    if r.get("label") == "title":
        return "title"
    return r.get("kind") or "illustration"


def year_of(name: str) -> str | None:
    m = re.search(r"(?<!\d)(18[89]\d|19\d\d|20[0-4]\d)(?!\d)", name)
    return m.group(1) if m else None


def size_verdict(n: int, target: tuple[int, int]) -> tuple[str, str]:
    """(level, message) for the dataset size against the sweet-spot band."""
    lo, hi = target
    if n == 0:
        return "error", "No images to export."
    if n < lo:
        return "warn", f"{n} images: under the {lo}-{hi} sweet spot, the LoRA may not pick it up. Add {lo - n}+ more."
    if n <= hi:
        return "ok", f"{n} images: in the {lo}-{hi} sweet spot."
    return "warn", f"{n} images: past the {lo}-{hi} sweet spot. More images mean longer training, rarely a better style."


def select(records: list[dict], opt: ExportOptions, flt: dict | None = None, aliases: dict | None = None) -> list[dict]:
    records = [r for r in records if not is_archived(r)]
    if opt.ids:
        want = set(opt.ids)
        return [r for r in records if r["id"] in want]
    pats = [p.lower() for p in opt.issues]
    tags = [t.lower() for t in opt.tags]
    out = []
    for r in records:
        st = r.get("status")
        if opt.status == "unrejected":
            if st == "rejected":
                continue
        elif opt.status != "any" and st != opt.status:
            continue
        if kind_of(r) not in opt.kinds:
            continue
        if not opt.covers and r.get("label") == "cover":
            continue
        if pats and not any(fnmatch.fnmatch(r.get("pdf", "").lower(), p) for p in pats):
            continue
        if tags and not all(t in r.get("tags", []) for t in tags):
            continue
        if flt and not filters.matches(r, flt, aliases):
            continue
        if opt.focus == "subject" and opt.subject and not all(has_subject(r, subject_word(t)) for t in opt.subject):
            continue
        out.append(r)
    return out


def dedupe(records: list[dict], max_dist: int) -> tuple[list[dict], list[tuple[dict, dict]]]:
    """Keep the first of each near-duplicate group (reprints, repeated house ads)."""
    if max_dist < 0:
        return records, []
    kept, dropped, hashes = [], [], []
    for r in records:
        h = from_hex(r["phash"]) if r.get("phash") else None
        dup = next((k for k, kh in hashes if h is not None and distance(h, kh) <= max_dist), None)
        if dup is not None:
            dropped.append((r, dup))
            continue
        kept.append(r)
        if h is not None:
            hashes.append((r, h))
    return kept, dropped


def is_mono(img: Image.Image) -> bool:
    if img.mode in ("1", "L", "LA", "I", "I;16", "F"):
        return True
    a = np.asarray(img.convert("RGB").resize((64, 64)), dtype=np.int16)
    return float(np.abs(a - a.mean(axis=2, keepdims=True)).mean()) < 6


def _join(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def split_tags(tags: list[str]) -> tuple[list[str], list[str]]:
    """(content words, style words) from a crop's tags: style:halftone -> "halftone",
    subject:robot -> "robot", set: and archive: tags dropped."""
    content, style = [], []
    for t in tags:
        if t.startswith((SET_PREFIX, ARCHIVE_PREFIX)):
            continue
        if t.startswith(STYLE_PREFIX):
            if w := t[len(STYLE_PREFIX):].strip():
                style.append(w)
        elif w := subject_word(t):
            if w not in content:
                content.append(w)
    return content, style


def subject_word(t: str) -> str:
    return t[len(SUBJECT_PREFIX):].strip() if t.startswith(SUBJECT_PREFIX) else t.strip()


def has_subject(r: dict, word: str) -> bool:
    """robot matches a crop tagged subject:robot or plain robot."""
    tags = r.get("tags", [])
    return word in tags or SUBJECT_PREFIX + word in tags


def caption(r: dict, mono: bool, opt: ExportOptions) -> str:
    """Caption what the trigger should NOT absorb.

    style focus:   describe the content; leave style tags out so the trigger takes the look.
    subject focus: describe the look (style tags) and the rest of the scene; leave the
                   --subject tags out so the trigger takes the subject.
    """
    kind, label = kind_of(r), r.get("label", "")
    year = year_of(r.get("pdf", ""))
    tone = "black and white" if mono else "color"
    noun = {
        "title": "title lettering",
        "mixed": "illustration with lettering",
        "logo": "logo",
        "dropcap": "decorative drop cap letter",
        "ornament": "spot illustration",
    }.get(kind, "cover art" if label == "cover" else "illustration")
    if opt.style.strip():
        noun = f"{opt.style.strip()} {noun}"
    content, look = split_tags(list(r.get("tags", [])))
    if opt.focus == "subject":
        drop = {subject_word(t) for t in opt.subject}
        content = [t for t in content if t not in drop]
    else:
        look = []
    trig = [opt.trigger] if opt.trigger else []
    if opt.captions == "tags":
        return ", ".join(trig + look + [tone, noun] + ([year] if year else []) + content)
    if r.get("caption"):  # hand-written caption wins in natural mode
        text = r["caption"].strip()
        return text if not opt.trigger or opt.trigger in text else f"{opt.trigger}, {text}"
    s = f"a {year + ' ' if year else ''}{tone} {noun}"
    if look:
        s += f" in a {_join(look)} style"
    if content:
        s += f" featuring {_join(content)}"
    return ", ".join(trig + [s])


def _prepare(dest: Path) -> None:
    """Only ever wipe a folder this tool created (it holds export.json) or an empty one."""
    if dest.exists() and any(dest.iterdir()) and not (dest / SETTINGS_FILE).exists():
        raise SystemExit(f"{dest} exists and isn't a pulpscrape export; pick another --name or --dest")
    for p in (dest / "dataset", dest / f"{dest.name}.zip", dest / f"{dest.name}.zip.part"):
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()
    dest.mkdir(parents=True, exist_ok=True)


def load_settings(dest: Path) -> dict:
    f = dest / SETTINGS_FILE
    return json.loads(f.read_text())["settings"] if f.exists() else {}


def _check(opt: ExportOptions) -> None:
    if opt.preset not in PRESETS:
        raise ValueError(f"Unknown preset {opt.preset!r}; choose from {', '.join(PRESETS)}")
    if opt.captions not in CAPTIONS:
        raise ValueError(f"Unknown caption mode {opt.captions!r}; choose from {', '.join(CAPTIONS)}")
    if opt.focus not in FOCUSES:
        raise ValueError(f"Unknown focus {opt.focus!r}; choose from {', '.join(FOCUSES)}")


def _pick(records: list[dict], opt: ExportOptions, out_dir: Path) -> tuple[list[dict], list[tuple[dict, dict]]]:
    flt = filters.get_filter(out_dir, opt.filter) if opt.filter else None
    picked = select(records, opt, flt, filters.load_aliases(out_dir))
    picked.sort(key=lambda r: (r.get("pdf", ""), r.get("page", 0), r["id"]))
    return dedupe(picked, opt.dedupe)


def preview(out_dir: Path, opt: ExportOptions, records: list[dict] | None = None, samples: int = 4) -> dict:
    """What an export would contain, without writing anything (image headers only, plus a few samples)."""
    _check(opt)
    picked, dupes = _pick(records if records is not None else Manifest(out_dir).records, opt, out_dir)
    n, too_small, small, missing = 0, 0, 0, 0
    keep = []
    for r in picked:
        try:
            with Image.open(out_dir / r["file"]) as im:
                w, h = im.size
        except OSError:
            missing += 1
            continue
        if opt.skip_below and min(w, h) < opt.skip_below:
            too_small += 1
            continue
        if opt.max_side and max(w, h) > opt.max_side:
            k = opt.max_side / max(w, h)
            w, h = round(w * k), round(h * k)
        if min(w, h) < opt.min_side:
            small += 1
        n += 1
        keep.append(r)
    step = max(1, len(keep) // samples) if keep else 1
    shown = []
    for r in keep[::step][:samples]:
        with Image.open(out_dir / r["file"]) as im:
            im.draft("RGB", (128, 128))
            mono = is_mono(im)
        shown.append({"id": r["id"], "file": r["file"], "v": r.get("v"),
                      "caption": caption(r, mono, opt) if opt.captions != "none" else None})
    level, msg = size_verdict(n, opt.target)
    return {"count": n, "duplicates": len(dupes), "too_small": too_small, "below_min_side": small,
            "unreadable": missing, "size_check": {"level": level, "message": msg}, "samples": shown}


def list_exports(exports_dir: Path) -> list[dict]:
    """Earlier exports (folders holding export.json), newest first."""
    out = []
    for f in exports_dir.glob(f"*/{SETTINGS_FILE}"):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        out.append({"name": d["settings"].get("name", f.parent.name), "settings": d["settings"],
                    "count": d.get("count"), "updated": d.get("updated"), "zip": d.get("zip"),
                    "incomplete": bool(d.get("incomplete")),
                    "dir": str(f.parent)})
    return sorted(out, key=lambda e: e["updated"] or "", reverse=True)


def run(out_dir: Path, opt: ExportOptions, dest: Path, log=print) -> dict:
    try:
        _check(opt)
    except ValueError as e:
        raise SystemExit(str(e)) from None
    try:
        picked, dupes = _pick(Manifest(out_dir).records, opt, out_dir)
    except ValueError as e:
        raise SystemExit(str(e)) from None

    _prepare(dest)
    # mark the folder as ours and unfinished straight away: a stopped or interrupted run leaves it flagged
    # (and re-runnable under the same name) until a run completes and rewrites the file
    marker = dest / SETTINGS_FILE
    try:
        prev = json.loads(marker.read_text()) if marker.exists() else {}
    except (OSError, ValueError):
        prev = {}
    marker.write_text(json.dumps({**prev, "settings": prev.get("settings", asdict(opt)), "count": 0, "zip": None,
                                  "incomplete": True}, indent=2))
    data = dest / "dataset"
    if opt.preset == "kohya":
        n_guess = max(1, len(picked))
        repeats = opt.repeats or max(1, min(30, round(300 / n_guess)))
        data = data / f"{repeats}_{slug(opt.trigger or opt.name)}"
    data.mkdir(parents=True, exist_ok=True)

    items, skipped, small = [], [], []
    skipped += [{"id": r["id"], "reason": f"near-duplicate of {d['id']}"} for r, d in dupes]
    for i, r in enumerate(picked, 1):
        src = out_dir / r["file"]
        try:
            with Image.open(src) as im:
                im.load()
                w, h = im.size
                if opt.skip_below and min(w, h) < opt.skip_below:
                    skipped.append({"id": r["id"], "reason": f"too small ({w}x{h}, short side < {opt.skip_below})"})
                    continue
                mono = is_mono(im)
                img = im.convert("RGB")  # trainers expect 3 channels, grayscale scans included
        except OSError as e:
            skipped.append({"id": r["id"], "reason": f"unreadable: {e}"})
            continue
        if opt.max_side and max(w, h) > opt.max_side:
            k = opt.max_side / max(w, h)
            img = img.resize((round(w * k), round(h * k)), Image.LANCZOS)
        if min(img.size) < opt.min_side:
            small.append(r["id"])
        stem = Path(r["file"]).stem
        name = f"{stem}.{opt.fmt}"
        kw = {"quality": 95} if opt.fmt in ("jpg", "webp") else {}
        img.save(data / name, **kw)
        text = caption(r, mono, opt)
        if opt.captions != "none":
            (data / f"{stem}.txt").write_text(text + "\n", encoding="utf-8")
        items.append({"id": r["id"], "file": str((data / name).relative_to(dest)), "pdf": r.get("pdf"),
                      "page": r.get("page"), "phash": r.get("phash"), "size": list(img.size),
                      "caption": text if opt.captions != "none" else None})
        log(f"\r  {i}/{len(picked)} {name[:60]:<60}", end="")
    if picked:
        log("")

    if opt.preset == "kohya":
        (dest / "dataset.toml").write_text(
            "[general]\ncaption_extension = \".txt\"\nkeep_tokens = 1\n\n"
            f"[[datasets]]\nresolution = {opt.min_side}\nenable_bucket = true\n"
            "min_bucket_reso = 256\nmax_bucket_reso = 2048\nbatch_size = 1\n\n"
            f"  [[datasets.subsets]]\n  image_dir = \"{data.resolve()}\"\n  num_repeats = {repeats}\n")

    zip_path = None
    if opt.preset == "replicate" and items:
        zip_path = dest / f"{dest.name}.zip"
        part = zip_path.with_suffix(".zip.part")  # never leave a half-written zip that looks uploadable
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(data.iterdir()):
                z.write(f, f.name)  # flat: the trainer pairs a.png with a.txt
        part.replace(zip_path)

    level, msg = size_verdict(len(items), opt.target)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    old = dest / SETTINGS_FILE
    created = json.loads(old.read_text()).get("created", now) if old.exists() else now
    summary = {
        "created": created, "updated": now, "out_dir": str(out_dir.resolve()),
        "settings": asdict(opt), "count": len(items), "size_check": {"level": level, "message": msg},
        "below_min_side": small, "zip": str(zip_path) if zip_path else None,
        "items": items, "skipped": skipped,
    }
    (dest / SETTINGS_FILE).write_text(json.dumps(summary, indent=2))
    return summary
