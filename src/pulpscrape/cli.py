from __future__ import annotations

import argparse
from pathlib import Path

from .pages import parse_page_spec


def _collect_inputs(paths: list[str]) -> list[Path]:
    """PDFs, ZIP/CBZ page-image archives, and folders. A folder that directly holds
    page images is one issue; otherwise it's searched for PDFs/ZIPs/image folders."""
    from .pages import is_image_dir, is_image_zip

    def is_issue_file(f: Path) -> bool:
        return f.suffix.lower() == ".pdf" or is_image_zip(f)

    found: list[Path] = []
    for p in map(Path, paths):
        if p.is_file() and is_issue_file(p):
            found.append(p)
        elif is_image_dir(p):
            found.append(p)
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if (f.is_file() and is_issue_file(f)) or is_image_dir(f):
                    found.append(f)
        else:
            raise SystemExit(f"Not a PDF, page-image ZIP or folder: {p}")
    if not found:
        raise SystemExit("No PDFs, page-image ZIPs or image folders found")
    return found


def main() -> None:
    ap = argparse.ArgumentParser(prog="pulpscrape", description="Extract illustrations from scanned magazine PDFs.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ex = sub.add_parser("extract", help="detect and crop illustrations")
    ex.add_argument("inputs", nargs="+", help="PDFs, ZIP/CBZ of page images (e.g. archive.org JP2 zips), or folders")
    ex.add_argument("-o", "--out", default="out", help="output folder (default: out)")
    ex.add_argument("-d", "--detector", default="auto", choices=["auto", "cv", "yolo", "both"],
                    help="auto = yolo if installed, else cv")
    ex.add_argument("--pages", help="page selection, e.g. 1-10,15")
    ex.add_argument("--dpi", type=int, default=300, help="render DPI when a page has no single embedded scan")
    ex.add_argument("--min-area", type=float, default=0.02, help="min crop area as fraction of page (default 0.02)")
    ex.add_argument("--pad", type=float, default=0.006, help="padding as fraction of page size")
    ex.add_argument("--format", dest="fmt", default="png", choices=["png", "jpg", "webp", "tif"])
    ex.add_argument("--dedupe", type=int, default=4, help="perceptual-hash distance for duplicates; -1 to disable")
    ex.add_argument("--device", default="cpu", help="yolo device: cpu, mps, cuda:0")
    ex.add_argument("--conf", type=float, default=0.25, help="yolo confidence threshold")
    ex.add_argument("--no-cover", action="store_true", help="don't save page 1 as a whole-page cover crop")
    ex.add_argument("--ornaments", action="store_true",
                    help="also extract drop caps, dividers and small spot art (<mag>/dropcaps/, <mag>/ornaments/)")
    ex.add_argument("--dropcaps", action="store_true", help="also extract drop caps only (<mag>/dropcaps/)")
    ex.add_argument("--debug", action="store_true", help="save page previews with boxes to OUT/_debug")
    ex.add_argument("--force", action="store_true", help="re-extract PDFs already in the manifest")

    rv = sub.add_parser("review", help="open the review page for an output folder")
    rv.add_argument("out", nargs="?", default="out")
    rv.add_argument("--port", type=int, default=8765)
    rv.add_argument("--sources", default="samples", help="folder of PDFs/ZIPs offered in the Scrape panel")

    pr = sub.add_parser("prune", help="move rejected crops to OUT/_rejected")
    pr.add_argument("out", nargs="?", default="out")

    a = ap.parse_args()
    if a.cmd == "extract":
        from .extract import Options, run

        run(_collect_inputs(a.inputs), Options(
            out=Path(a.out), detector=a.detector, dpi=a.dpi, pages=parse_page_spec(a.pages),
            min_area=a.min_area, pad=a.pad, fmt=a.fmt, dedupe=a.dedupe, device=a.device,
            conf=a.conf, debug=a.debug, force=a.force, cover=not a.no_cover,
            ornaments=a.ornaments, dropcaps=a.dropcaps,
        ))
    elif a.cmd == "review":
        from .review import serve

        serve(Path(a.out), a.port, Path(a.sources))
    elif a.cmd == "prune":
        from .review import prune

        out = Path(a.out)
        print(f"Moved {prune(out)} rejected crops to {out / '_rejected'}")


if __name__ == "__main__":
    main()
