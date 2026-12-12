"""Classical computer-vision detectors. No ML dependencies.

Idea: on a magazine page, body text is made of many small connected
components of roughly one height (glyphs). Illustrations are either large
connected blobs of ink (line art, solid areas) or dense fields of tiny dots
(halftones). Collect those, close the gaps, and keep large regions that
aren't dominated by glyph-sized ink.

The ornament pass looks one size down: drop caps, section dividers and small
spot art that the illustration pass deliberately ignores.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from .boxes import Box

WORK_SIZE = 1600  # long side, in px, that analysis runs at
EDGE_MARGIN = 0.012  # ignore ink this close to the page edge (scan borders, shadows)
FLAT_STD = 22.0  # regions with less tonal variation than this (after blur)...
FLAT_MEDIAN = (100, 215)  # ...and a mid-grey median are tint panels, not art


@dataclass
class Analysis:
    s: float  # work scale: work px = page px * s
    h: int
    w: int
    ch: float  # typical glyph height, work px
    gray: np.ndarray  # work-scale grayscale
    ink: np.ndarray  # uint8 0/255
    labels: np.ndarray  # component label per pixel
    stats: np.ndarray  # component stats, row 0 = background
    big: np.ndarray  # per-component bool (index 0 = background)
    text: np.ndarray
    dot: np.ndarray
    text_mask: np.ndarray  # uint8 0/1, ink pixels belonging to glyph-like components

    def to_page(self, x: float, y: float, x1: float, y1: float, **kw) -> Box:
        return Box(x / self.s, y / self.s, x1 / self.s, y1 / self.s, **kw)

    def to_work(self, b: Box) -> tuple[int, int, int, int]:
        return (int(b.x0 * self.s), int(b.y0 * self.s), int(b.x1 * self.s), int(b.y1 * self.s))


def paper_rect(gray: np.ndarray) -> tuple[int, int, int, int] | None:
    """Bounds of the paper when the scan includes dark scanner background around it.

    Some scans show black margins or a dark gutter shadow beyond the page edge. As
    ink, that frame is one huge non-text blob that wraps the page, so every page
    would be detected as full-page art. Find the bright paper and return its box,
    or None when there's no dark surround to remove.
    """
    h, w = gray.shape
    bright = (gray > 140).astype(np.uint8)
    k = max(3, int(0.02 * max(h, w)))  # close over text lines and small art
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(bright, connectivity=8)
    if n < 2:
        return None
    i = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    x, y, bw, bh = (int(v) for v in st[i, :4])
    if bw * bh < 0.5 * h * w:
        return None  # no dominant bright paper (e.g. a dark full-page illustration)
    outside = np.ones((h, w), bool)
    outside[y:y + bh, x:x + bw] = False
    if outside.mean() < 0.01 or np.median(gray[outside]) > 80:
        return None  # nothing dark beyond the paper
    return x, y, x + bw, y + bh


def analyse(img: Image.Image) -> Analysis:
    gray = np.asarray(img.convert("L"))
    H, W = gray.shape
    s = min(1.0, WORK_SIZE / max(H, W))
    small = cv2.resize(gray, (round(W * s), round(H * s)), interpolation=cv2.INTER_AREA) if s < 1 else gray
    h, w = small.shape

    blur = cv2.GaussianBlur(small, (3, 3), 0)
    _, ink = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    m = max(1, int(EDGE_MARGIN * max(h, w)))
    ink[:m] = 0
    ink[-m:] = 0
    ink[:, :m] = 0
    ink[:, -m:] = 0
    paper = paper_rect(blur)
    if paper:  # drop the scanner background, with the usual margin inside the paper edge
        x0, y0, x1, y1 = paper
        keep = np.zeros_like(ink)
        keep[y0 + m:y1 - m, x0 + m:x1 - m] = 1
        ink *= keep

    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    cw = stats[:, cv2.CC_STAT_WIDTH].astype(float)
    chh = stats[:, cv2.CC_STAT_HEIGHT].astype(float)
    fg = np.ones(len(stats), bool)
    fg[0] = False

    # Typical glyph height on this page.
    glyphish = fg & (chh >= 4) & (chh <= h * 0.05) & (cw <= chh * 3)
    ch = float(np.median(chh[glyphish])) if glyphish.sum() > 50 else max(8.0, h / 150)

    rule = (chh < 0.5 * ch) & (cw > 8 * ch)  # horizontal rules / column lines
    vrule = (cw < 0.5 * ch) & (chh > 8 * ch)
    big = fg & ((chh > 3 * ch) | (cw > 8 * ch)) & ~rule & ~vrule
    dot = fg & (chh < 0.45 * ch) & (cw < 0.45 * ch)
    text = fg & ~big & ~dot & ~rule & ~vrule

    return Analysis(s, h, w, ch, small, ink, labels, stats, big, text, dot,
                    text[labels].astype(np.uint8))


def detect(img: Image.Image, a: Analysis | None = None) -> list[Box]:
    a = a or analyse(img)
    ch = a.ch
    big_mask = a.big[a.labels].astype(np.uint8) * 255
    dot_mask = a.dot[a.labels].astype(np.float32)

    # Halftone regions: places where tiny dots are dense.
    k = max(3, int(2 * ch))
    density = cv2.boxFilter(dot_mask, -1, (k, k))
    halftone = (density > 0.10).astype(np.uint8) * 255

    illus = cv2.bitwise_or(big_mask, halftone)
    kc = max(3, int(1.5 * ch))
    illus = cv2.morphologyEx(illus, cv2.MORPH_CLOSE, np.ones((kc, kc), np.uint8))

    contours, _ = cv2.findContours(illus, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    smooth = cv2.GaussianBlur(a.gray, (0, 0), ch)  # wipes out halftone dots and glyph detail
    boxes: list[Box] = []
    for c in contours:
        x, y, bw, bh = cv2.boundingRect(c)
        if bw < 6 * ch or bh < 6 * ch:
            continue
        if _edge_strip(a, x, y, bw, bh):
            continue  # gutter shadow / facing-page sliver along the scan edge, not art
        tone = smooth[y:y + bh, x:x + bw]
        region = a.gray[y:y + bh, x:x + bw]
        if (region > 150).mean() < 0.05 and np.median(region) < 40:
            continue  # near-solid black: dark scan background or blank inside cover, not art
        if tone.std() < FLAT_STD and FLAT_MEDIAN[0] < np.median(tone) < FLAT_MEDIAN[1]:
            continue  # flat grey tint panel (sidebar, boxed text), not artwork
        tf = _text_frac(a, x, y, x + bw, y + bh)
        if tf > 0.6:  # mostly body text, e.g. a dense column
            continue
        label = "title" if _is_title(a, x, y, x + bw, y + bh) else "illustration"
        boxes.append(a.to_page(x, y, x + bw, y + bh, score=round(1.0 - tf, 3), detector="cv", label=label))
    return boxes


def _is_title(a: Analysis, x0: int, y0: int, x1: int, y1: int) -> bool:
    """Display lettering: most non-text ink is large letters of a similar size.

    Story headings like "MINUS PLANET" are big, solid, letter-shaped blobs; artwork
    is irregular blobs, hatching and halftone. A heading drawn into the artwork
    stays an illustration, since the art outweighs the letters.
    """
    ch = a.ch
    ids, counts = np.unique(a.labels[y0:y1, x0:x1], return_counts=True)
    keep = ids != 0
    ids, counts = ids[keep], counts[keep]
    if not len(ids):
        return False
    st = a.stats[ids]
    hgt = st[:, cv2.CC_STAT_HEIGHT].astype(float)
    wid = st[:, cv2.CC_STAT_WIDTH].astype(float)
    letter = (hgt >= 1.5 * ch) & (hgt <= 12 * ch) & (wid <= 1.6 * hgt) & (wid >= 0.12 * hgt)
    other = ~a.text[ids] & ~a.dot[ids] & ~letter
    if letter.sum() < 4:
        return False
    lh = hgt[letter]
    # allow two sizes of lettering (title + subtitle): compare against the main size
    main = lh[lh >= 0.6 * np.median(lh)]
    if len(main) < 4 or main.std() / main.mean() > 0.3:
        return False
    letter_ink, other_ink = counts[letter].sum(), counts[other].sum()
    return letter_ink >= 0.7 * (letter_ink + other_ink)


def _edge_strip(a: Analysis, x: int, y: int, bw: int, bh: int) -> bool:
    """Tall thin region hugging the left/right edge (binding shadow, facing-page sliver).
    Only vertical: wide bands at the top are often real header art."""
    near = 0.08
    return bw < 0.12 * a.w and bh > 0.6 * a.h and (x < near * a.w or x + bw > (1 - near) * a.w)


# --- ornaments ---------------------------------------------------------------

def _text_frac(a: Analysis, x0: int, y0: int, x1: int, y1: int) -> float:
    total = float(np.count_nonzero(a.ink[y0:y1, x0:x1])) or 1.0
    return float(a.text_mask[y0:y1, x0:x1].sum()) / total


def _text_density(a: Analysis, x0: int, y0: int, x1: int, y1: int) -> float:
    """Fraction of a strip covered by glyph ink (0 when the strip is off-page)."""
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(a.w, x1), min(a.h, y1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return 0.0
    return float(a.text_mask[y0:y1, x0:x1].mean())


def _looks_like_headline(a: Analysis, x0: int, y0: int, x1: int, y1: int) -> bool:
    """A row of several similar-height large components = display lettering."""
    ids = np.unique(a.labels[y0:y1, x0:x1])
    ids = ids[ids != 0]
    hs = a.stats[ids, cv2.CC_STAT_HEIGHT].astype(float)
    hs = hs[hs >= 1.5 * a.ch]
    if len(hs) < 4:
        return False
    return float(hs.std() / hs.mean()) < 0.25


def detect_ornaments(img: Image.Image, exclude: list[Box], a: Analysis | None = None) -> list[Box]:
    """Drop caps, dividers and small spot art too small for the main pass.

    `exclude` are illustration boxes (page px) already found on the page;
    anything inside them is skipped.
    """
    a = a or analyse(img)
    ch = a.ch
    hgt = a.stats[:, cv2.CC_STAT_HEIGHT].astype(float)
    wid = a.stats[:, cv2.CC_STAT_WIDTH].astype(float)
    fg = np.arange(len(a.stats)) != 0

    # Taller than any glyph, or wide and not a hairline rule.
    cand = fg & ((hgt >= 1.8 * ch) | ((wid >= 6 * ch) & (hgt >= 0.5 * ch)))
    mask = cand[a.labels].astype(np.uint8) * 255
    k = max(3, int(0.8 * ch))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))

    ex = [a.to_work(b) for b in exclude]
    page_area = float(a.h * a.w)
    out: list[Box] = []
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in contours:
        x0, y0, bw, bh = cv2.boundingRect(c)
        x1, y1 = x0 + bw, y0 + bh
        if bh < 1.8 * ch or bh > 14 * ch or bw * bh > 0.03 * page_area:
            continue
        if any(_overlap(x0, y0, x1, y1, e) > 0.3 for e in ex):
            continue
        if _text_frac(a, x0, y0, x1, y1) > 0.5 or _looks_like_headline(a, x0, y0, x1, y1):
            continue

        aspect = bw / bh
        g = int(3 * ch)
        right = _text_density(a, x1 + int(0.3 * ch), y0, x1 + g, y1)
        left = _text_density(a, x0 - int(1.5 * ch), y0, x0 - int(0.3 * ch), y1)
        right_far = _text_density(a, x1 + int(0.3 * ch), y0, x1 + g, y1)
        left_far = _text_density(a, x0 - g, y0, x0 - int(0.3 * ch), y1)
        above = _text_density(a, x0, y0 - int(1.0 * ch), x1, y0)
        below = _text_density(a, x0, y1, x1, y1 + int(1.0 * ch))

        label = None
        if 0.4 <= aspect <= 2.0 and bh <= 9 * ch and left < 0.02 and _is_dropcap(a, x0, y0, x1, y1):
            label = "dropcap"
        elif (aspect >= 1.5 and bh <= 6 * ch and left_far < 0.02 and right_far < 0.02
              and above < 0.05 and below < 0.05):
            label = "ornament"  # sits on its own row: no text beside it, a gap above and below
        elif bh >= 4 * ch and bw >= 4 * ch:
            label = "spot"  # small free-standing art
        if label:
            out.append(a.to_page(x0, y0, x1, y1, label=label, detector="cv-orn", score=1.0))
    return out


def _is_dropcap(a: Analysis, x0: int, y0: int, x1: int, y1: int) -> bool:
    """One large letter with body text running beside its whole height.

    Rejects headline fragments (several large letters, or large letters beside
    it rather than body text), ad copy and numbered bullets.
    """
    ch = a.ch
    if y1 - y0 < max(3.5 * ch, 0.03 * a.h):  # real ones are ~5-6 text lines, ~4% of page height
        return False
    ids = np.unique(a.labels[y0:y1, x0:x1])
    ids = ids[ids != 0]
    hs = a.stats[ids, cv2.CC_STAT_HEIGHT].astype(float)
    large = ids[hs >= 1.5 * ch]
    if len(large) == 0:
        return False
    tallest = a.stats[large, cv2.CC_STAT_HEIGHT].max()
    if len(large) > 2 or tallest < 0.8 * (y1 - y0):
        return False  # several big letters = a word of display type
    if (hs >= 0.35 * (y1 - y0)).sum() > 1:
        return False  # a second sizeable shape inside: a short word ("ho", "Jobs") or a circled digit
    # body text beside the top and the bottom half (a drop cap spans 2+ text lines)
    mid = (y0 + y1) // 2
    gx0, gx1 = x1 + int(0.3 * ch), x1 + int(4 * ch)
    if _text_density(a, gx0, y0, gx1, mid) < 0.05 or _text_density(a, gx0, mid, gx1, y1) < 0.05:
        return False
    # no letters of similar size right beside it (that'd be the rest of a headline);
    # merged body-text glyphs can be a couple of lines tall, so compare to its own height
    strip = a.labels[y0:y1, max(0, gx0):min(a.w, gx1)]
    nb = np.unique(strip)
    nb = nb[nb != 0]
    if len(nb) and (a.stats[nb, cv2.CC_STAT_HEIGHT] >= 0.6 * (y1 - y0)).any():
        return False
    return True


def _overlap(x0: int, y0: int, x1: int, y1: int, e: tuple[int, int, int, int]) -> float:
    w = min(x1, e[2]) - max(x0, e[0])
    h = min(y1, e[3]) - max(y0, e[1])
    area = max(1, (x1 - x0) * (y1 - y0))
    return (w * h) / area if w > 0 and h > 0 else 0.0
