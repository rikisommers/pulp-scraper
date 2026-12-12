"""Bounding boxes and the post-processing applied to them."""

from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass
class Box:
    """A region in page-image pixel coordinates."""

    x0: float
    y0: float
    x1: float
    y1: float
    score: float = 1.0
    label: str = "illustration"
    detector: str = ""

    @property
    def w(self) -> float:
        return self.x1 - self.x0

    @property
    def h(self) -> float:
        return self.y1 - self.y0

    @property
    def area(self) -> float:
        return max(0.0, self.w) * max(0.0, self.h)

    def intersection(self, o: "Box") -> float:
        w = min(self.x1, o.x1) - max(self.x0, o.x0)
        h = min(self.y1, o.y1) - max(self.y0, o.y0)
        return w * h if w > 0 and h > 0 else 0.0

    def union_with(self, o: "Box") -> "Box":
        dets = sorted({d for d in (self.detector, o.detector) if d})
        return Box(
            min(self.x0, o.x0), min(self.y0, o.y0),
            max(self.x1, o.x1), max(self.y1, o.y1),
            score=max(self.score, o.score),
            # a heading merged with artwork is artwork
            label=self.label if self.label == o.label else "illustration",
            detector="+".join(dets),
        )

    def as_list(self) -> list[int]:
        return [round(self.x0), round(self.y0), round(self.x1), round(self.y1)]


def merge_overlapping(boxes: list[Box], overlap: float = 0.3) -> list[Box]:
    """Union boxes whose intersection exceeds `overlap` of the smaller box."""
    boxes = list(boxes)
    changed = True
    while changed:
        changed = False
        out: list[Box] = []
        for b in boxes:
            for i, o in enumerate(out):
                small = min(b.area, o.area) or 1.0
                if b.intersection(o) / small > overlap:
                    out[i] = o.union_with(b)
                    changed = True
                    break
            else:
                out.append(b)
        boxes = out
    return boxes


def pad_and_clip(b: Box, width: int, height: int, pad_frac: float) -> Box:
    pad = pad_frac * max(width, height)
    return replace(
        b,
        x0=max(0.0, b.x0 - pad), y0=max(0.0, b.y0 - pad),
        x1=min(float(width), b.x1 + pad), y1=min(float(height), b.y1 + pad),
    )


def finalize(
    boxes: list[Box], width: int, height: int,
    min_area_frac: float, pad_frac: float, fullpage_frac: float = 0.85,
) -> list[Box]:
    """Merge, size-filter, pad and label boxes; return them in reading order."""
    page_area = float(width * height)
    boxes = merge_overlapping(boxes)
    boxes = [b for b in boxes if b.area >= min_area_frac * page_area]
    boxes = [pad_and_clip(b, width, height, pad_frac) for b in boxes]
    boxes = merge_overlapping(boxes)  # padding can create new overlaps
    for b in boxes:
        if b.area >= fullpage_frac * page_area:
            b.label = "fullpage"
    return sorted(boxes, key=lambda b: (round(b.y0 / (height / 20)), b.x0))
