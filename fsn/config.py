"""設定ファイル（config.yaml）と読み辞書（data/reading_dict.csv）の読み込み。"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_config(path: Path | None = None) -> dict[str, Any]:
    path = path or ROOT / "config.yaml"
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


@dataclass(frozen=True)
class DictEntry:
    surface: str
    pronunciation: str
    accent_type: int
    word_type: str = "PROPER_NOUN"
    priority: int = 5
    memo: str = ""


def load_reading_dict(path: Path | None = None) -> list[DictEntry]:
    path = path or ROOT / "data" / "reading_dict.csv"
    entries: list[DictEntry] = []
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if not (row.get("surface") or "").strip():
                continue
            entries.append(
                DictEntry(
                    surface=row["surface"].strip(),
                    pronunciation=row["pronunciation"].strip(),
                    accent_type=int(row["accent_type"]),
                    word_type=(row.get("word_type") or "PROPER_NOUN").strip(),
                    priority=int(row.get("priority") or 5),
                    memo=(row.get("memo") or "").strip(),
                )
            )
    return entries
