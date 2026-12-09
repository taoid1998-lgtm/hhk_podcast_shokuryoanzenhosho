"""自動検品（停止条件）。

errors があれば止める。warnings は記録だけして進める。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .script import Episode, event_dates

URL_RE = re.compile(r"https?://\S+")


@dataclass
class CheckResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def extend(self, other: "CheckResult") -> None:
        self.errors += other.errors
        self.warnings += other.warnings

    def to_markdown(self, title: str) -> str:
        lines = [f"## {title}", ""]
        if not self.errors and not self.warnings:
            lines.append("- 問題なし")
        lines += [f"- ❌ {e}" for e in self.errors]
        lines += [f"- ⚠️ {w}" for w in self.warnings]
        return "\n".join(lines) + "\n"


def check_manuscript(ep: Episode, cfg: dict, publish_date: date, publishing: bool) -> CheckResult:
    r = CheckResult()
    sc = cfg["script"]

    if ep.status != cfg["notion"]["completed_status"]:
        r.errors.append(f"原稿が未完成です（状態：{ep.status or '空'}）")

    if not ep.opening or not ep.opening.paragraphs:
        r.errors.append("冒頭の段落がありません")
    if not ep.closing:
        r.errors.append("結びの段落（「詳しい出典とリンクは…」「以上、…」）が見つかりません")

    news = ep.news
    if not news:
        r.errors.append("ニュースの見出しがありません")
    if ep.news_count_property is None:
        r.warnings.append("「ニュース数」が空です")
    elif ep.news_count_property != len(news):
        r.errors.append(f"ニュース数が一致しません（プロパティ {ep.news_count_property} 本／本文 {len(news)} 本）")
    for i, s in enumerate(news, 1):
        if not "".join(s.paragraphs).strip():
            r.errors.append(f"ニュース{i}「{s.heading}」の本文がありません")

    if ep.event_name and not ep.today:
        r.errors.append(f"「イベント」は {ep.event_name} ですが、本文に「{sc['today_heading']}」がありません")
    if ep.today and not ep.today.paragraphs:
        r.errors.append("今日の一件の本文がありません")

    for s in ep.sections:
        for p in [s.heading, *s.paragraphs]:
            if "[unsupported block" in p:
                r.errors.append(f"読み上げできないブロックがあります：{p}")
                continue
            hits = [f for f in sc["forbidden_in_speech"] if f in p]
            if hits:
                r.errors.append(f"音声にURL・記号が残っています（{' '.join(hits)}）：{p[:40]}…")

    # 概要欄
    desc = ep.description.strip()
    if not desc:
        r.errors.append("概要欄が空です")
    else:
        if "## 主な出典" not in desc:
            r.errors.append("概要欄に「## 主な出典」がありません")
        else:
            src = desc.split("## 主な出典", 1)[1].split("\n## ", 1)[0]
            src_lines = [ln for ln in src.splitlines() if ln.strip().startswith("-")]
            no_url = [ln for ln in src_lines if not URL_RE.search(ln)]
            if len(src_lines) < len(news):
                r.errors.append(f"出典が足りません（出典 {len(src_lines)} 件／ニュース {len(news)} 本）")
            if no_url:
                r.errors.append(f"URLのない出典があります：{no_url[0][:40]}…")
            for s in news:
                head = s.heading.rstrip("。")
                if head not in src:
                    r.warnings.append(f"出典にニュース「{head}」の見出しが見当たりません")

    # 今日の一件の期限
    if ep.today:
        dates = event_dates(desc, sc["today_heading"])
        if not dates:
            r.warnings.append("概要欄の「今日の一件」に開催日が見つかりません（期限を自動確認できません）")
        elif max(dates) < publish_date:
            msg = f"今日の一件は {max(dates)} で終了しています（公開日 {publish_date}）"
            (r.errors if publishing else r.warnings).append(msg)

    return r


def check_audio(duration: float, silences: list[tuple[float, float]], cfg: dict) -> CheckResult:
    r = CheckResult()
    a = cfg["audio"]
    minutes = duration / 60
    if minutes < a["min_minutes"]:
        r.errors.append(f"音声が短すぎます（{minutes:.1f}分 < {a['min_minutes']}分）")
    if minutes > a["max_minutes"]:
        r.errors.append(f"音声が長すぎます（{minutes:.1f}分 > {a['max_minutes']}分）")
    for start, length in silences:
        r.errors.append(f"{a['max_silence_seconds']}秒以上の無音：{start:.1f}秒地点から{length:.1f}秒")
    return r
