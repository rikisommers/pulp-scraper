"""Get page images out of a PDF, preferring the original embedded scan."""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import pymupdf as fitz
from PIL import Image

Image.MAX_IMAGE_PIXELS = None  # big 600dpi scans are expected


@dataclass
class PageImage:
    index: int  # 0-based page number
    image: Image.Image
    source: str  # "embedded", "rendered" (PDF) or "image" (zip/folder)


def parse_page_spec(spec: str | None) -> set[int] | None:
    """'1-5,9' -> {1,2,3,4,5,9} (1-based). None means all pages."""
    if not spec:
        return None
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            pages.update(range(int(a), int(b) + 1))
        elif part:
            pages.add(int(part))
    return pages


def _normalise(img: Image.Image) -> Image.Image:
    if img.mode in ("RGB", "L"):
        return img
    if img.mode == "1":
        return img.convert("L")
    return img.convert("RGB")


def _embedded_scan(doc: fitz.Document, page: fitz.Page) -> Image.Image | None:
    """Return the page's single full-page scan image, or None if the page
    isn't a simple one-image scan (layered/MRC scans, vector pages, etc.)."""
    images = page.get_images(full=True)
    if len(images) != 1:
        return None
    xref, smask = images[0][0], images[0][1]
    if smask:
        return None
    rects = page.get_image_rects(xref)
    if not rects or rects[0].get_area() < 0.9 * page.rect.get_area():
        return None
    try:
        info = doc.extract_image(xref)
        img = Image.open(io.BytesIO(info["image"]))
        img.load()
    except Exception:
        return None
    img = _normalise(img)
    if page.rotation:
        img = img.rotate(-page.rotation, expand=True)
    return img


IMAGE_EXTS = {".jp2", ".j2k", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"}


def _natural_key(name: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def _is_page_image(name: str) -> bool:
    base = name.rsplit("/", 1)[-1]
    return (not base.startswith(".") and "__MACOSX" not in name
            and Path(base).suffix.lower() in IMAGE_EXTS)


def is_image_dir(path: Path) -> bool:
    return path.is_dir() and any(_is_page_image(f.name) for f in path.iterdir())


def is_image_zip(path: Path) -> bool:
    if path.suffix.lower() not in (".zip", ".cbz") or not zipfile.is_zipfile(path):
        return False
    with zipfile.ZipFile(path) as z:
        return any(_is_page_image(n) for n in z.namelist())


def _zip_pages(z: zipfile.ZipFile) -> list[str]:
    return sorted((n for n in z.namelist() if _is_page_image(n)), key=_natural_key)


def _dir_pages(path: Path) -> list[Path]:
    return sorted((f for f in path.iterdir() if _is_page_image(f.name)), key=lambda f: _natural_key(f.name))


def _open_image(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    img.load()
    return _normalise(img)


def iter_pages(
    path: Path, dpi: int = 300, pages: set[int] | None = None,
) -> Iterator[PageImage]:
    """Pages from a PDF, a ZIP/CBZ of page images, or a folder of page images.
    Image sets are ordered by filename (natural sort)."""
    if path.is_dir():
        for i, f in enumerate(_dir_pages(path)):
            if pages is None or (i + 1) in pages:
                yield PageImage(i, _open_image(f.read_bytes()), "image")
        return
    if path.suffix.lower() in (".zip", ".cbz"):
        with zipfile.ZipFile(path) as z:
            for i, n in enumerate(_zip_pages(z)):
                if pages is None or (i + 1) in pages:
                    yield PageImage(i, _open_image(z.read(n)), "image")
        return
    yield from _iter_pdf(path, dpi, pages)


def _iter_pdf(pdf_path: Path, dpi: int, pages: set[int] | None) -> Iterator[PageImage]:
    with fitz.open(pdf_path) as doc:
        for i, page in enumerate(doc):
            if pages is not None and (i + 1) not in pages:
                continue
            img = _embedded_scan(doc, page)
            if img is not None:
                yield PageImage(i, img, "embedded")
                continue
            pix = page.get_pixmap(dpi=dpi, alpha=False, colorspace=fitz.csRGB)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            yield PageImage(i, img, "rendered")


def page_count(path: Path) -> int:
    if path.is_dir():
        return len(_dir_pages(path))
    if path.suffix.lower() in (".zip", ".cbz"):
        with zipfile.ZipFile(path) as z:
            return len(_zip_pages(z))
    with fitz.open(path) as doc:
        return doc.page_count
