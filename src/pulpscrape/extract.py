"""The extraction run: pages -> detections -> crops + manifest."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw

from . import detect_cv, detect_yolo
from .boxes import Box, finalize, merge_overlapping, pad_and_clip
from .manifest import Manifest
from .phash import distance, from_hex, phash, to_hex
from .pages import iter_pages, page_count


SMALL_LABELS = {"dropcap", "ornament", "spot"}
# label -> (manifest kind, subfolder under the issue folder, filename marker)
KINDS = {
    "dropcap": ("dropcap", "dropcaps", "d"),
    "ornament": ("ornament", "ornaments", "o"),
    "spot": ("ornament", "ornaments", "o"),
    "title": ("title", "titles", "t"),
}
DEFAULT_KIND = ("illustration", "", "")


@dataclass
class Options:
    out: Path
    detector: str = "auto"  # auto | cv | yolo | both
    dpi: int = 300
    pages: set[int] | None = None
    min_area: float = 0.02  # fraction of page area
    pad: float = 0.006  # fraction of page long side
    fmt: str = "png"
    dedupe: int = 4  # max perceptual-hash distance; -1 disables
    device: str = "cpu"
    conf: float = 0.25
    debug: bool = False
    force: bool = False
    cover: bool = True  # save page 1 whole
    ornaments: bool = False  # also extract drop caps, dividers, spot art
    dropcaps: bool = False  # extract drop caps only (subset of ornaments)


def slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("_") or "doc"


def resolve_detector(name: str) -> str:
    if name in ("yolo", "both") and not detect_yolo.available():
        sys.exit("DocLayout-YOLO isn't installed. Run: uv sync --extra yolo")
    if name == "auto":
        return "yolo" if detect_yolo.available() else "cv"
    return name


def detect(img: Image.Image, detector: str, opt: Options, a: detect_cv.Analysis | None) -> list[Box]:
    cv = lambda: detect_cv.detect(img, a or detect_cv.analyse(img))
    if detector == "cv":
        return cv()
    yolo = detect_yolo.detect(img, device=opt.device, conf=opt.conf)
    if detector == "yolo":
        # fall back to CV only when the model sees nothing on the page
        return yolo or cv()
    return yolo + cv()  # both


def ornaments(img: Image.Image, illus: list[Box], a: detect_cv.Analysis) -> list[Box]:
    boxes = merge_overlapping(detect_cv.detect_ornaments(img, illus, a))
    return [pad_and_clip(b, img.width, img.height, 0.003) for b in boxes]


def _debug_image(img: Image.Image, boxes: list[Box], path: Path) -> None:
    s = min(1.0, 1400 / max(img.size))
    prev = img.convert("RGB").resize((round(img.width * s), round(img.height * s)))
    d = ImageDraw.Draw(prev)
    for i, b in enumerate(boxes):
        xy = [b.x0 * s, b.y0 * s, b.x1 * s, b.y1 * s]
        col = (0, 140, 255) if b.label in SMALL_LABELS else (255, 0, 80)
        d.rectangle(xy, outline=col, width=4)
        d.text((xy[0] + 6, xy[1] + 4), f"{i + 1} {b.label} {b.score:.2f}", fill=col)
    prev.save(path, quality=85)


def run(pdfs: list[Path], opt: Options) -> None:
    detector = resolve_detector(opt.detector)
    opt.out.mkdir(parents=True, exist_ok=True)
    man = Manifest(opt.out)
    hashes = [from_hex(r["phash"]) for r in man.records if r.get("phash")]
    print(f"detector: {detector}  out: {opt.out}")

    for pdf in pdfs:
        source = str(pdf.resolve())
        carry: dict[str, dict] = {}  # review work (status, tags) kept across --force re-extracts
        stem = slug(re.sub(r"_(jp2|jpg|tif|images)$", "", pdf.stem if pdf.is_file() else pdf.name))
        if source in man.sources():
            if not opt.force:
                print(f"skip {pdf.name} (already extracted; --force to redo)")
                continue
            for r in man.drop_source(source):
                (opt.out / r["file"]).unlink(missing_ok=True)
                carry[r["id"]] = {"status": r["status"], "tags": r.get("tags", [])}
            man.save()
            hashes = [from_hex(r["phash"]) for r in man.records if r.get("phash")]

        doc_dir = opt.out / stem
        doc_dir.mkdir(exist_ok=True)
        if opt.debug:
            (opt.out / "_debug").mkdir(exist_ok=True)
        total = page_count(pdf)
        kept = dupes = 0

        for page in iter_pages(pdf, dpi=opt.dpi, pages=opt.pages):
            img = page.image
            if opt.cover and page.index == 0:
                boxes = [Box(0, 0, img.width, img.height, label="cover", detector="cover")]
            else:
                small = opt.ornaments or opt.dropcaps
                a = detect_cv.analyse(img) if (detector != "yolo" or small) else None
                boxes = finalize(detect(img, detector, opt, a), img.width, img.height,
                                 min_area_frac=opt.min_area, pad_frac=opt.pad)
                if small:
                    extra = ornaments(img, boxes, a)
                    boxes += extra if opt.ornaments else [b for b in extra if b.label == "dropcap"]
            if opt.debug:
                _debug_image(img, boxes, opt.out / "_debug" / f"{stem}_p{page.index + 1:03d}.jpg")

            for n, b in enumerate(boxes, 1):
                crop = img.crop(tuple(b.as_list()))
                ph = phash(crop)
                if opt.dedupe >= 0 and any(distance(ph, h) <= opt.dedupe for h in hashes):
                    dupes += 1
                    continue
                hashes.append(ph)
                kind, sub, mark = KINDS.get(b.label, DEFAULT_KIND)
                name = f"{stem}_p{page.index + 1:03d}_{mark}{n:02d}.{opt.fmt}"
                rel = f"{stem}/{sub}/{name}" if sub else f"{stem}/{name}"
                (opt.out / rel).parent.mkdir(exist_ok=True)
                save_kw = {"quality": 92} if opt.fmt in ("jpg", "jpeg", "webp") else {}
                crop.save(opt.out / rel, **save_kw)
                kept += 1
                man.append({
                    "id": rel,
                    "file": rel,
                    "kind": kind,
                    "source": source,
                    "pdf": pdf.name,
                    "page": page.index + 1,
                    "page_size": [img.width, img.height],
                    "page_source": page.source,
                    "bbox": b.as_list(),
                    "label": b.label,
                    "detector": b.detector,
                    "score": b.score,
                    "phash": to_hex(ph),
                    "status": "pending",
                    "tags": [],
                    **carry.get(rel, {}),
                })
            print(f"\r{pdf.name}: page {page.index + 1}/{total}  crops {kept}  dupes {dupes}", end="", flush=True)
        print()
