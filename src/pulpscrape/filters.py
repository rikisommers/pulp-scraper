"""Saved filters: named rule sets over crops, kept in OUT/filters.json.

A filter is {"match": "all" | "any", "rules": [{"field", "op", "value"}, ...]}.
The review page evaluates the same rules in JavaScript; keep the two in step.

Fields: type, style, subject, collection, archive, size, tag, magazine, decade, status, issue.
Ops: "is" / "not" ("issue" means the issue name contains the value).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

FIELDS = ("type", "style", "subject", "collection", "archive", "size", "tag", "magazine", "decade", "status", "issue")
OPS = ("is", "not")

# cut the issue name at the first year, volume, number, month or digit: what's before it is the magazine
MAG_CUT = re.compile(
    r"(^|\s)(1[89]\d\d|20\d\d|v\s?\d|vol|no\s|january|february|march|april|may|june|july|august"
    r"|september|october|november|december|\d)|[#\[(]",
    re.I,
)
YEAR = re.compile(r"(?<!\d)(18[89]\d|19\d\d|20[0-4]\d)(?!\d)")


def magazine_of(pdf: str, aliases: dict | None = None) -> str:
    """AN_1960_06.pdf -> AN; "Astounding Science Fiction 1937 No 18#5.pdf" -> Astounding Science Fiction."""
    s = re.sub(r"\.(pdf|zip|cbz|cbr)$", "", pdf or "", flags=re.I)
    s = re.sub(r"_jp2$", "", s, flags=re.I)
    s = re.sub(r"[_-]+", " ", s)
    if m := MAG_CUT.search(s):
        s = s[: m.start()]
    s = " ".join(s.split()) or "Unknown"
    if s == s.lower():
        s = " ".join(w[:1].upper() + w[1:] for w in s.split(" "))
    return (aliases or {}).get(s, s)


def decade_of(pdf: str) -> str:
    m = YEAR.search(pdf or "")
    return f"{int(m.group(1)) // 10 * 10}s" if m else "Unknown"


def load_aliases(out_dir: Path) -> dict:
    """Optional OUT/magazines.json: {"AN": "Analog", ...} renames the magazine read from issue names."""
    try:
        d = json.loads((out_dir / "magazines.json").read_text())
        return {str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def _path(out_dir: Path) -> Path:
    return out_dir / "filters.json"


def load_filters(out_dir: Path) -> dict:
    try:
        d = json.loads(_path(out_dir).read_text())
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def clean(flt: dict) -> dict:
    """Validate a filter from the page; drop half-filled rules."""
    match = flt.get("match", "all")
    if match not in ("all", "any"):
        raise ValueError("match must be all or any")
    rules = []
    for r in flt.get("rules") or []:
        field, op, value = r.get("field"), r.get("op", "is"), str(r.get("value") or "").strip()
        if field not in FIELDS or op not in OPS:
            raise ValueError(f"bad rule: {r}")
        if value:
            rules.append({"field": field, "op": op, "value": value})
    return {"match": match, "rules": rules}


def save_filter(out_dir: Path, name: str, flt: dict | None) -> dict:
    """Save (or with flt None, delete) a named filter. Returns all filters."""
    name = " ".join(name.split())
    if not name:
        raise ValueError("Give the filter a name")
    d = load_filters(out_dir)
    if flt is None:
        d.pop(name, None)
    else:
        d[name] = clean(flt)
    _path(out_dir).write_text(json.dumps(d, indent=1, sort_keys=True))
    return d


def get_filter(out_dir: Path, name: str) -> dict:
    d = load_filters(out_dir)
    if name not in d:
        raise ValueError(f"No saved filter named {name!r} in {_path(out_dir)}")
    return clean(d[name])


def size_of(r: dict) -> str:
    """Training size class from the crop box: short side >= 1024 good, 768-1023 fair, below that small."""
    x0, y0, x1, y1 = r.get("bbox") or (0, 0, 0, 0)
    s = min(x1 - x0, y1 - y0)
    return "good" if s >= 1024 else "fair" if s >= 768 else "small"


def _test(r: dict, field: str, value: str, aliases: dict) -> bool:
    from .export import kind_of  # late: export imports this module

    tags = r.get("tags", [])
    v = value.lower()
    if field == "type":
        return kind_of(r) == value
    if field == "style":
        return "style:" + v in tags
    if field == "subject":
        return v in tags or "subject:" + v in tags
    if field == "collection":
        return "set:" + v in tags
    if field == "archive":
        return "archive:" + v in tags
    if field == "size":
        return size_of(r) == v
    if field == "tag":
        return v in tags
    if field == "magazine":
        return magazine_of(r.get("pdf", ""), aliases) == value
    if field == "decade":
        return decade_of(r.get("pdf", "")) == value
    if field == "status":
        return r.get("status") == value
    if field == "issue":
        return v in (r.get("pdf") or "").lower()
    return False


def matches(r: dict, flt: dict, aliases: dict | None = None) -> bool:
    rules = flt.get("rules") or []
    if not rules:
        return True
    hits = (_test(r, x["field"], x["value"], aliases or {}) != (x["op"] == "not") for x in rules)
    return any(hits) if flt.get("match") == "any" else all(hits)


def mentions_status(flt: dict) -> bool:
    return any(x["field"] == "status" for x in flt.get("rules") or [])
