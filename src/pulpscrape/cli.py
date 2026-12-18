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

    em = sub.add_parser("embed", help="build the CLIP image index for 'more like this' and image search "
                                      "(needs: uv sync --extra clip)")
    em.add_argument("out", nargs="?", default="out")

    xp = sub.add_parser("export", help="export reviewed crops as a LoRA training dataset (image + .txt caption)",
                        description="Re-running with the same --name reuses that export's saved settings; "
                                    "any option you pass overrides them.")
    xp.add_argument("out", nargs="?", default="out", help="pulpscrape output folder (default: out)")
    xp.add_argument("-n", "--name", required=True, help="export name: folder <dest>/<name>, zip <name>.zip")
    xp.add_argument("--dest", help="where exports go (default: OUT/exports)")
    xp.add_argument("--preset", choices=["replicate", "flat", "kohya"],
                    help="replicate = flat zip for Replicate's Flux LoRA trainer (default)")
    xp.add_argument("-t", "--trigger", help="trigger word put first in every caption, e.g. pulpart")
    xp.add_argument("-s", "--style", help="style phrase for captions, e.g. 'pulp magazine' or 'Victorian engraving'")
    xp.add_argument("--focus", choices=["style", "subject"],
                    help="style (default): the trigger learns the look, captions describe the content; "
                         "subject: the trigger learns the --subject tags, captions describe the look (style: tags)")
    xp.add_argument("--subject", help="subject focus: comma-separated tags the trigger stands for; crops need all of them")
    xp.add_argument("--filter", help="name of a saved filter from the review page (OUT/filters.json)")
    xp.add_argument("--issues", help="comma-separated globs on the issue name, e.g. 'Astounding*1937*'")
    xp.add_argument("--tags", help="comma-separated tags; a crop needs all of them")
    xp.add_argument("--ids", help="file with one crop id per line (overrides the filters)")
    xp.add_argument("--status", choices=["accepted", "pending", "rejected", "unrejected", "any"],
                    help="default: accepted; unrejected = accepted or pending")
    xp.add_argument("--kinds", help="comma-separated from illustration,title,mixed,logo,dropcap,ornament (default: illustration)")
    xp.add_argument("--no-covers", dest="covers", action="store_false", default=None, help="leave out whole-cover crops")
    xp.add_argument("--captions", choices=["natural", "tags", "none"],
                    help="natural sentence (default, best for Flux), comma tags, or none (let the trainer autocaption)")
    xp.add_argument("--min-side", type=int, help="warn when the short side is below this (default 1024)")
    xp.add_argument("--skip-below", type=int, help="skip crops whose short side is below this; 0 keeps all (default 512)")
    xp.add_argument("--max-side", type=int, help="downscale the long side to this; 0 = never (default 2048)")
    xp.add_argument("--format", dest="fmt", choices=["png", "jpg", "webp"], help="default: png")
    xp.add_argument("--dedupe", type=int, help="perceptual-hash distance for near-duplicates; -1 off (default 6)")
    xp.add_argument("--target", help="sweet-spot dataset size, e.g. 10-50 (default)")
    xp.add_argument("--repeats", type=int, help="kohya repeats per image (default: auto)")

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
    elif a.cmd == "export":
        from . import export as xp_mod

        out = Path(a.out)
        dest = (Path(a.dest) if a.dest else out / "exports") / xp_mod.slug(a.name)
        csv = lambda v: [x.strip() for x in v.split(",") if x.strip()]
        given = {
            "preset": a.preset, "trigger": a.trigger, "style": a.style, "focus": a.focus, "filter": a.filter,
            "subject": [t.lower() for t in csv(a.subject)] if a.subject is not None else None, "status": a.status, "covers": a.covers,
            "captions": a.captions, "min_side": a.min_side, "skip_below": a.skip_below,
            "max_side": a.max_side, "fmt": a.fmt, "dedupe": a.dedupe, "repeats": a.repeats,
            "issues": csv(a.issues) if a.issues is not None else None,
            "tags": [t.lower() for t in csv(a.tags)] if a.tags is not None else None,
            "kinds": csv(a.kinds) if a.kinds is not None else None,
            "ids": Path(a.ids).read_text().split() if a.ids else None,
        }
        if a.target:
            lo, _, hi = a.target.partition("-")
            given["target"] = (int(lo), int(hi or lo))
        if given["kinds"] and (bad := set(given["kinds"]) - set(xp_mod.KINDS)):
            raise SystemExit(f"Unknown kinds: {', '.join(sorted(bad))}")
        settings = {**xp_mod.load_settings(dest), **{k: v for k, v in given.items() if v is not None}, "name": a.name}
        opt = xp_mod.ExportOptions.from_dict(settings)
        if opt.focus == "subject" and not (opt.subject or opt.ids):
            raise SystemExit("--focus subject needs --subject TAGS (the tags the trigger stands for)")
        print(f"Exporting to {dest} ({opt.focus} LoRA, preset {opt.preset}, captions {opt.captions}"
              f"{', trigger ' + opt.trigger if opt.trigger else ''}"
              f"{', style ' + repr(opt.style) if opt.style else ''})")
        s = xp_mod.run(out, opt, dest)
        for sk in s["skipped"]:
            print(f"  skipped {sk['id']}: {sk['reason']}")
        if s["below_min_side"]:
            print(f"  note: {len(s['below_min_side'])} images are under {opt.min_side}px on the short side "
                  "(the trainer upscales them; fine for style, softer detail)")
        mark = {"ok": "✓", "warn": "!", "error": "✗"}[s["size_check"]["level"]]
        print(f"{mark} {s['size_check']['message']}")
        if s["items"]:
            print(f"  sample caption: {s['items'][0]['caption'] or '(none)'}")
        if s["zip"]:
            print(f"Upload this zip as input_images: {s['zip']}")
        elif s["count"]:
            print(f"Dataset: {dest / 'dataset'}")
    elif a.cmd == "embed":
        from . import embed

        if not embed.available():
            raise SystemExit("CLIP isn't installed: uv sync --extra clip")
        try:
            st = embed.build(Path(a.out))
        except RuntimeError as e:
            raise SystemExit(str(e)) from None
        print(f"Image index: {st['indexed']}/{st['total']} crops ({st['model']})")
    elif a.cmd == "prune":
        from .review import prune

        out = Path(a.out)
        print(f"Moved {prune(out)} rejected crops to {out / '_rejected'}")


if __name__ == "__main__":
    main()
