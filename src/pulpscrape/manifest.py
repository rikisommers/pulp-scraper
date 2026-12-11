"""manifest.jsonl: one record per exported crop."""

from __future__ import annotations

import json
import os
from pathlib import Path


class Manifest:
    def __init__(self, out_dir: Path):
        self.path = out_dir / "manifest.jsonl"
        self.records: list[dict] = []
        if self.path.exists():
            with self.path.open() as f:
                self.records = [json.loads(line) for line in f if line.strip()]

    def sources(self) -> set[str]:
        return {r["source"] for r in self.records}

    def drop_source(self, source: str) -> list[dict]:
        dropped = [r for r in self.records if r["source"] == source]
        self.records = [r for r in self.records if r["source"] != source]
        return dropped

    def append(self, rec: dict) -> None:
        self.records.append(rec)
        with self.path.open("a") as f:
            f.write(json.dumps(rec) + "\n")

    def save(self) -> None:
        tmp = self.path.with_suffix(".jsonl.tmp")
        with tmp.open("w") as f:
            for r in self.records:
                f.write(json.dumps(r) + "\n")
        os.replace(tmp, self.path)

    def by_id(self, rid: str) -> dict | None:
        return next((r for r in self.records if r["id"] == rid), None)
