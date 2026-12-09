"""Notionの原稿ページを、読み上げ用の構造（冒頭・ニュース・今日の一件・結び）に分ける。

入力は単純化したブロックの列: [{"type": "heading_2" | "heading_3" | "paragraph", "text": "..."}]
（Notion APIのブロックからの変換は notion.py が行う）
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

SENTENCE_RE = re.compile(r"[^。！？!?]+[。！？!?]?")


def split_sentences(paragraph: str) -> list[str]:
    out: list[str] = []
    for line in paragraph.split("\n"):
        line = line.strip()
        if not line:
            continue
        out.extend(s.strip() for s in SENTENCE_RE.findall(line) if s.strip())
    return out


@dataclass
class Section:
    kind: str  # opening / news / today / closing
    heading: str = ""
    paragraphs: list[str] = field(default_factory=list)

    @property
    def body_text(self) -> str:
        return "\n".join(self.paragraphs)


@dataclass
class Episode:
    target_date: date
    page_id: str
    page_url: str
    title: str
    status: str
    news_count_property: int | None
    description: str
    delivery_url: str
    event_name: str
    sections: list[Section]

    @property
    def opening(self) -> Section | None:
        return next((s for s in self.sections if s.kind == "opening"), None)

    @property
    def news(self) -> list[Section]:
        return [s for s in self.sections if s.kind == "news"]

    @property
    def today(self) -> Section | None:
        return next((s for s in self.sections if s.kind == "today"), None)

    @property
    def closing(self) -> Section | None:
        return next((s for s in self.sections if s.kind == "closing"), None)

    def spoken_texts(self) -> list[str]:
        """音声で読む文字列すべて（検品用）。"""
        out: list[str] = []
        for s in self.sections:
            if s.heading:
                out.append(s.heading)
            out.extend(s.paragraphs)
        return out


def _is_closing(paragraph: str, markers: list[str]) -> bool:
    return any(paragraph.lstrip().startswith(m) for m in markers)


def parse_blocks(blocks: list[dict], today_heading: str, closing_markers: list[str]) -> list[Section]:
    sections: list[Section] = []
    current = Section(kind="opening")
    in_today = False

    def flush() -> None:
        nonlocal current
        if current.heading or current.paragraphs:
            sections.append(current)

    for b in blocks:
        btype, text = b.get("type"), (b.get("text") or "").strip()
        if not text:
            continue
        if btype in ("heading_1", "heading_2"):
            flush()
            if text.rstrip("。") == today_heading:
                in_today = True
                current = Section(kind="today")
            else:
                in_today = False
                current = Section(kind="news", heading=text)
        elif btype == "heading_3" and in_today:
            if current.kind == "today" and not current.heading and not current.paragraphs:
                current.heading = text
            else:
                flush()
                current = Section(kind="today", heading=text)
        elif btype == "heading_3":
            current.paragraphs.append(text)
        else:
            current.paragraphs.append(text)
    flush()

    # 最後のセクションの末尾から、結びの段落を切り出す
    if sections:
        last = sections[-1]
        idx = next((i for i, p in enumerate(last.paragraphs) if _is_closing(p, closing_markers)), None)
        if idx is not None and (last.kind != "opening" or idx > 0):
            closing = Section(kind="closing", paragraphs=last.paragraphs[idx:])
            last.paragraphs = last.paragraphs[:idx]
            if not last.heading and not last.paragraphs:
                sections.pop()
            sections.append(closing)
    return sections


def apply_replacements(text: str, replacements: dict[str, str]) -> str:
    for k, v in replacements.items():
        text = text.replace(k, v)
    return text


# 概要欄の「今日の一件」から開催日（最後の日付）を取り出す
DATE_RE = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日")


def event_dates(description: str, today_heading: str) -> list[date]:
    m = re.search(rf"##\s*{re.escape(today_heading)}\s*\n(.*?)(?:\n##\s|\Z)", description, re.S)
    if not m:
        return []
    block = m.group(1)
    # 「公開日が…」の注記は今日の一件の外にあるが、念のため除外
    block = block.split("公開日が")[0]
    out = []
    for y, mo, d in DATE_RE.findall(block):
        try:
            out.append(date(int(y), int(mo), int(d)))
        except ValueError:
            pass
    return out
