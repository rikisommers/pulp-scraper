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

from .manifest import Manifest
from .phash import distance, from_hex

PRESETS = ("replicate", "flat", "kohya")
CAPTIONS = ("natural", "tags", "none")
KINDS = ("illustration", "title", "dropcap", "ornament")
SETTINGS_FILE = "export.json"


@dataclass
class ExportOptions:
    name: str
    preset: str = "replicate"
    trigger: str = ""
    issues: list[str] = field(default_factory=list)  # globs on the issue name, any may match
    tags: list[str] = field(default_factory=list)  # every tag must be present
    ids: list[str] = field(default_factory=list)  # explicit crops (overrides the filters above)
    status: str = "accepted"  # accepted | pending | rejected | any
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
    # mirrors the review page: older manifests stored drop caps as kind "ornament"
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
        return "warn", f"{n} images: under the {lo}-{hi} sweet spot, the LoRA may not pick up the style. Add {lo - n}+ more."
    if n <= hi:
        return "ok", f"{n} images: in the {lo}-{hi} sweet spot."
    return "warn", f"{n} images: past the {lo}-{hi} sweet spot. More images mean longer training, rarely a better style."


def select(records: list[dict], opt: ExportOptions) -> list[dict]:
    if opt.ids:
        want = set(opt.ids)
        return [r for r in records if r["id"] in want]
    pats = [p.lower() for p in opt.issues]
    tags = [t.lower() for t in opt.tags]
    out = []
    for r in records:
        if opt.status != "any" and r.get("status") != opt.status:
            continue
        if kind_of(r) not in opt.kinds:
            continue
        if not opt.covers and r.get("label") == "cover":
            continue
        if pats and not any(fnmatch.fnmatch(r.get("pdf", "").lower(), p) for p in pats):
            continue
        if tags and not all(t in r.get("tags", []) for t in tags):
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


def caption(r: dict, mono: bool, opt: ExportOptions) -> str:
    kind, label = kind_of(r), r.get("label", "")
    year = year_of(r.get("pdf", ""))
    tone = "black and white" if mono else "color"
    noun = {
        "title": "pulp magazine title lettering",
        "dropcap": "decorative drop cap letter",
        "ornament": "pulp magazine spot illustration",
    }.get(kind, "pulp magazine cover painting" if label == "cover" else "pulp magazine illustration")
    tags = list(r.get("tags", []))
    trig = [opt.trigger] if opt.trigger else []
    if opt.captions == "tags":
        return ", ".join(trig + [tone, noun] + ([year] if year else []) + tags)
    if r.get("caption"):  # hand-written caption wins in natural mode
        text = r["caption"].strip()
        return text if not opt.trigger or opt.trigger in text else f"{opt.trigger}, {text}"
    s = f"a {year + ' ' if year else ''}{tone} {noun}"
    if tags:
        s += f" featuring {_join(tags)}"
    return ", ".join(trig + [s])


def _prepare(dest: Path) -> None:
    """Only ever wipe a folder this tool created (it holds export.json) or an empty one."""
    if dest.exists() and any(dest.iterdir()) and not (dest / SETTINGS_FILE).exists():
        raise SystemExit(f"{dest} exists and isn't a pulpscrape export; pick another --name or --dest")
    for p in (dest / "dataset", dest / f"{dest.name}.zip"):
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()
    dest.mkdir(parents=True, exist_ok=True)


def load_settings(dest: Path) -> dict:
    f = dest / SETTINGS_FILE
    return json.loads(f.read_text())["settings"] if f.exists() else {}


def run(out_dir: Path, opt: ExportOptions, dest: Path, log=print) -> dict:
    if opt.preset not in PRESETS:
        raise SystemExit(f"Unknown preset {opt.preset!r}; choose from {', '.join(PRESETS)}")
    if opt.captions not in CAPTIONS:
        raise SystemExit(f"Unknown caption mode {opt.captions!r}; choose from {', '.join(CAPTIONS)}")
    records = Manifest(out_dir).records
    picked = select(records, opt)
    picked.sort(key=lambda r: (r.get("pdf", ""), r.get("page", 0), r["id"]))
    picked, dupes = dedupe(picked, opt.dedupe)

    _prepare(dest)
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
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(data.iterdir()):
                z.write(f, f.name)  # flat: the trainer pairs a.png with a.txt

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
