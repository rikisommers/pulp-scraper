"""CLIP image index: "more like this" and search by what's in the picture.

Each crop gets a normalised CLIP vector, stored in OUT/_clip/<model>.npz with the crop ids and
versions they were made from. `pulpscrape embed OUT` fills in what's missing or changed and drops
what's gone, so it's cheap to re-run after a scrape. Needs the optional extra: uv sync --extra clip
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

from .manifest import Manifest

MODEL = "ViT-B-16"
PRETRAINED = "laion2b_s34b_b88k"
BATCH = 32
PIXELS = 448  # shrink big crops before CLIP's own 224px preprocessing: same result, far less work


def available() -> bool:
    try:
        import open_clip  # noqa: F401
        import torch  # noqa: F401
    except ImportError:
        return False
    return True


def index_path(out_dir: Path) -> Path:
    return out_dir / "_clip" / f"{MODEL}-{PRETRAINED}.npz"


def _key(r: dict) -> str:
    # the version bumps on a manual crop, so a re-cropped image is re-embedded
    return f"{r['id']}|{r.get('v', 0)}"


_model = None
_model_lock = threading.Lock()


def _device():
    import torch

    if torch.backends.mps.is_available():
        return "mps"
    return "cuda" if torch.cuda.is_available() else "cpu"


def model_dir() -> str | None:
    """Where the model weights live: $PULPSCRAPE_MODEL_DIR (e.g. on an external drive), else Hugging Face's
    cache (~/.cache/huggingface). The folder must exist, so an unplugged drive is an error rather than a
    fresh 570 MB download onto the internal disk."""
    d = os.environ.get("PULPSCRAPE_MODEL_DIR", "").strip()
    if not d:
        return None
    p = Path(d).expanduser()
    if not p.is_dir():
        raise RuntimeError(f"PULPSCRAPE_MODEL_DIR is {p}, which isn't there (drive not connected?). "
                           "Connect it, create the folder, or unset the variable.")
    return str(p)


def load_model():
    """(model, preprocess, tokenizer, device), loaded once per process."""
    global _model
    with _model_lock:
        if _model is None:
            import open_clip

            dev = _device()
            model, _, pre = open_clip.create_model_and_transforms(MODEL, pretrained=PRETRAINED, device=dev,
                                                                  cache_dir=model_dir())
            model.eval()
            _model = (model, pre, open_clip.get_tokenizer(MODEL), dev)
        return _model


class Index:
    """Vectors for every indexed crop; rows of vecs line up with ids."""

    def __init__(self, ids: list[str], keys: list[str], vecs: np.ndarray):
        self.ids, self.keys, self.vecs = ids, keys, vecs
        self.row = {i: n for n, i in enumerate(ids)}

    @classmethod
    def load(cls, out_dir: Path) -> Index:
        p = index_path(out_dir)
        if not p.exists():
            return cls([], [], np.zeros((0, 0), np.float16))
        with np.load(p, allow_pickle=False) as z:
            return cls(list(z["ids"]), list(z["keys"]), z["vecs"])

    def save(self, out_dir: Path) -> None:
        p = index_path(out_dir)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.stem + ".tmp.npz")
        np.savez(tmp, ids=np.array(self.ids, dtype=str), keys=np.array(self.keys, dtype=str), vecs=self.vecs)
        tmp.replace(p)

    def rank(self, query: np.ndarray, candidates: set[str] | None = None) -> list[tuple[str, float]]:
        """(id, cosine similarity), best first."""
        if not self.ids:
            return []
        q = query.astype(np.float32)
        q /= np.linalg.norm(q) or 1
        scores = self.vecs.astype(np.float32) @ q
        order = np.argsort(-scores)
        return [(self.ids[i], float(scores[i])) for i in order if candidates is None or self.ids[i] in candidates]

    def similar(self, ids: list[str], candidates: set[str] | None = None) -> list[tuple[str, float]]:
        rows = [self.row[i] for i in ids if i in self.row]
        if not rows:
            raise ValueError("None of these crops are in the image index yet: run Update index")
        return self.rank(self.vecs[rows].astype(np.float32).mean(axis=0), candidates)


def status(out_dir: Path, records: list[dict] | None = None) -> dict:
    records = Manifest(out_dir).records if records is None else records
    idx = Index.load(out_dir)
    have = set(idx.keys)
    missing = sum(1 for r in records if _key(r) not in have)
    return {"available": available(), "model": f"{MODEL} ({PRETRAINED})", "indexed": len(records) - missing,
            "total": len(records), "missing": missing}


def _load_image(path: Path) -> Image.Image:
    with Image.open(path) as im:
        im.draft("RGB", (PIXELS, PIXELS))
        im = im.convert("RGB")
        im.thumbnail((PIXELS, PIXELS), Image.BICUBIC)
        return im


def build(out_dir: Path, log=print) -> dict:
    """Embed crops that are new or changed, drop ones that are gone. Saves every few hundred."""
    import torch

    records = Manifest(out_dir).records
    old = Index.load(out_dir)
    want = {_key(r): r for r in records}
    keep = [n for n, k in enumerate(old.keys) if k in want]
    ids = [old.ids[n] for n in keep]
    keys = [old.keys[n] for n in keep]
    vecs = [old.vecs[keep]] if keep else []
    have = set(keys)
    todo = [r for k, r in want.items() if k not in have]
    log(f"{len(keys)} crops already indexed, {len(todo)} to embed, {len(old.keys) - len(keep)} dropped")
    if not todo:
        Index(ids, keys, vecs[0] if vecs else np.zeros((0, 0), np.float16)).save(out_dir)
        return status(out_dir, records)

    log("loading CLIP model (first run downloads it)…")
    model, pre, _, dev = load_model()
    t0, done, failed = time.time(), 0, 0
    for start in range(0, len(todo), BATCH):
        batch, imgs = [], []
        for r in todo[start:start + BATCH]:
            try:
                imgs.append(pre(_load_image(out_dir / r["file"])))
                batch.append(r)
            except OSError:
                failed += 1
        if imgs:
            with torch.no_grad():
                v = model.encode_image(torch.stack(imgs).to(dev))
                v = torch.nn.functional.normalize(v.float(), dim=-1).cpu().numpy().astype(np.float16)
            vecs.append(v)
            ids += [r["id"] for r in batch]
            keys += [_key(r) for r in batch]
        done += len(todo[start:start + BATCH])
        rate = done / max(time.time() - t0, 1e-6)
        log(f"\r  {done}/{len(todo)}  {rate:.0f} crops/s  ~{(len(todo) - done) / max(rate, 1e-6):.0f}s left   ", end="")
        if (start // BATCH) % 10 == 9:  # checkpoint, so stopping the job keeps the work so far
            Index(ids, keys, np.concatenate(vecs)).save(out_dir)
    log("")
    Index(ids, keys, np.concatenate(vecs)).save(out_dir)
    if failed:
        log(f"  {failed} crops couldn't be read and were skipped")
    return status(out_dir, records)


def tag_prompt(tag: str) -> str:
    """A text prompt made from a tag: subject:robot -> "a picture of robot"."""
    word = tag.split(":", 1)[1] if ":" in tag else tag
    word = word.replace("_", " ").replace("-", " ").strip()
    return f"an illustration in {word} style" if tag.startswith("style:") else f"a picture of {word}"


def suggest(idx: Index, records: list[dict], tag: str, text: str = "") -> dict:
    """Rank crops that don't have `tag` by how well they fit it.

    The query is the mean of the crops already tagged (the more you tag, the better it gets)
    plus a text prompt: the one given, or one made from the tag's words. set: tags use only
    their tagged crops once they have some."""
    have = {r["id"] for r in records if tag in (r.get("tags") or [])}
    rows = [idx.row[i] for i in have if i in idx.row]
    parts = []
    if rows:
        v = idx.vecs[rows].astype(np.float32).mean(axis=0)
        parts.append(v / (np.linalg.norm(v) or 1))
    if not text and (not rows or not tag.startswith("set:")):
        text = tag_prompt(tag)  # set: names are labels, not descriptions: use the words only if nothing is tagged yet
    if text:
        parts.append(encode_text(text))
    ranked = idx.rank(np.sum(parts, axis=0), {r["id"] for r in records} - have)
    return {"ranked": ranked, "examples": len(rows), "prompt": text}


def encode_text(text: str) -> np.ndarray:
    import torch

    model, _, tok, dev = load_model()
    with torch.no_grad():
        v = model.encode_text(tok([text]).to(dev))
        return torch.nn.functional.normalize(v.float(), dim=-1).cpu().numpy()[0]
