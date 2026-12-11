"""Perceptual hash (pHash) via OpenCV's DCT: avoids a scipy dependency."""

from __future__ import annotations

import cv2
import numpy as np
from PIL import Image


def phash(img: Image.Image) -> int:
    """64-bit DCT perceptual hash, compatible in spirit with imagehash.phash."""
    g = np.asarray(img.convert("L").resize((32, 32), Image.LANCZOS), dtype=np.float32)
    low = cv2.dct(g)[:8, :8]
    bits = (low > np.median(low)).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def to_hex(h: int) -> str:
    return f"{h:016x}"


def from_hex(s: str) -> int:
    return int(s, 16)


def distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()
