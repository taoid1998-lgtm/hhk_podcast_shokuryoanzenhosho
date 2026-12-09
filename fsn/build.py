"""原稿から音声を組み立てる。読み検査表（reading.md）も同時に作る。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import audio
from .script import Episode, Section, apply_replacements, split_sentences


@dataclass
class Rendered:
    wav: Path
    seconds: float
    readings: list[tuple[str, str, str]] = field(default_factory=list)  # (区分, 文, 読み)


def _speak_section(tl: audio.Timeline, engine, sec: Section, cfg: dict, label: str,
                   readings: list) -> None:
    p = cfg["pauses"]
    rep = cfg.get("tts_replacements") or {}
    if sec.heading:
        text = apply_replacements(sec.heading, rep)
        tl.add_wav(engine.synth(text))
        readings.append((label, sec.heading, engine.kana(text)))
        tl.add_silence(p["after_heading"])
    for pi, para in enumerate(sec.paragraphs):
        sentences = split_sentences(para)
        for si, s in enumerate(sentences):
            text = apply_replacements(s, rep)
            tl.add_wav(engine.synth(text))
            readings.append((label, s, engine.kana(text)))
            if si < len(sentences) - 1:
                tl.add_silence(p["sentence"])
        if pi < len(sec.paragraphs) - 1:
            tl.add_silence(p["paragraph"])


def render(ep: Episode, engine, cfg: dict, out_wav: Path, only: str | None = None) -> Rendered:
    """only="sample" のときは冒頭＋ニュース1本だけ。"""
    p = cfg["pauses"]
    tl = audio.Timeline(cfg["audio"]["sample_rate"])
    readings: list = []
    tl.add_silence(p["lead_in"])

    sections = ep.sections
    if only == "sample":
        sections = [s for s in sections if s.kind == "opening"] + ep.news[:1]

    prev = None
    news_no = 0
    for sec in sections:
        if prev is not None:
            gap = {"news": p["between_news"], "today": p["before_today"],
                   "closing": p["before_closing"]}.get(sec.kind, p["between_news"])
            if prev.kind == "opening":
                gap = p["between_news"]
            tl.add_silence(gap)
        if sec.kind == "news":
            news_no += 1
            label = f"ニュース{news_no}"
        else:
            label = {"opening": "冒頭", "today": "今日の一件", "closing": "結び"}[sec.kind]
        if sec.kind == "today" and (prev is None or prev.kind != "today"):
            heading = cfg["script"]["today_heading"] + "。"
            tl.add_wav(engine.synth(heading))
            readings.append((label, heading, engine.kana(heading)))
            tl.add_silence(p["after_heading"])
        _speak_section(tl, engine, sec, cfg, label, readings)
        prev = sec
    tl.add_silence(p["tail"])
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    tl.write_wav(out_wav)
    return Rendered(wav=out_wav, seconds=tl.seconds, readings=readings)


def reading_report(ep: Episode, readings: list[tuple[str, str, str]], dict_surfaces: list[str]) -> str:
    lines = [
        f"# 読み検査表｜{ep.target_date}",
        "",
        f"全{len(readings)}文。読みはVOICEVOXと同じOpen JTalk＋読み辞書の結果（' はアクセント、/ は区切り、_ は無声化）。",
        "読み違いを見つけたら data/reading_dict.csv に1行足す。",
        "",
        "| # | 区分 | 原稿 | 読み | 辞書 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for i, (label, text, kana) in enumerate(readings, 1):
        hits = "、".join(w for w in dict_surfaces if w in text)
        lines.append(f"| {i} | {label} | {text} | {kana} | {hits} |")
    return "\n".join(lines) + "\n"


def reading_only(ep: Episode, reader, cfg: dict) -> list[tuple[str, str, str]]:
    """音声を作らずに読みだけを出す。"""
    rep = cfg.get("tts_replacements") or {}
    out = []
    news_no = 0
    for sec in ep.sections:
        if sec.kind == "news":
            news_no += 1
            label = f"ニュース{news_no}"
        else:
            label = {"opening": "冒頭", "today": "今日の一件", "closing": "結び"}[sec.kind]
        items = ([sec.heading] if sec.heading else []) + [s for p in sec.paragraphs for s in split_sentences(p)]
        for s in items:
            out.append((label, s, reader.kana(apply_replacements(s, rep))))
    return out
