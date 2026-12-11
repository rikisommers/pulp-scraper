"""DocLayout-YOLO detector (optional: `uv sync --extra yolo`)."""

from __future__ import annotations

from PIL import Image

from .boxes import Box

REPO = "juliozhao/DocLayout-YOLO-DocStructBench"
WEIGHTS = "doclayout_yolo_docstructbench_imgsz1024.pt"
FIGURE_CLASSES = {"figure"}

_model = None


def available() -> bool:
    try:
        import doclayout_yolo  # noqa: F401
        import huggingface_hub  # noqa: F401
    except ImportError:
        return False
    return True


def _load():
    global _model
    if _model is None:
        from doclayout_yolo import YOLOv10
        from huggingface_hub import hf_hub_download

        _model = YOLOv10(hf_hub_download(repo_id=REPO, filename=WEIGHTS))
    return _model


def detect(img: Image.Image, device: str = "cpu", conf: float = 0.25) -> list[Box]:
    model = _load()
    res = model.predict(img.convert("RGB"), imgsz=1024, conf=conf, device=device, verbose=False)[0]
    names = res.names
    xyxy = res.boxes.xyxy.cpu().numpy()
    cls = res.boxes.cls.cpu().numpy().astype(int)
    scores = res.boxes.conf.cpu().numpy()
    return [
        Box(*map(float, xy), score=round(float(sc), 3), detector="yolo")
        for xy, c, sc in zip(xyxy, cls, scores)
        if names[c] in FIGURE_CLASSES
    ]
