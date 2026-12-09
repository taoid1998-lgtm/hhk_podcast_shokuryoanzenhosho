"""コマンド入口。

  python -m fsn episode   [--date YYYY-MM-DD] [--publish] [--scheduled] [--plan]  毎朝の本番処理
  python -m fsn writeback --date YYYY-MM-DD                             公開確認→Notionへ配信URLを書き戻し
  python -m fsn samples   [--date YYYY-MM-DD] [--only 名前,...]           声のサンプル（冒頭＋ニュース1本）
  python -m fsn reading   [--date YYYY-MM-DD]                           読み検査表だけ作る（音声モデル不要）
  python -m fsn vvms                                                    必要な音声モデルファイル名を出す
  python -m fsn site                                                    台帳からRSS・ページを作り直す

共通：--fixture tests/fixtures/xxx.json で Notion の代わりに保存済みの原稿を使う。
      --engine fake で VOICEVOX の代わりに試験音を使う。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from . import audio
from .build import reading_only, reading_report, render
from .checks import CheckResult, check_audio, check_manuscript
from .config import ROOT, load_config, load_reading_dict
from .notion import NotionClient, NotionError, PageNotFound, episode_from_page, load_episode
from .site import build_site, episode_url, find_entry, load_ledger, make_entry, save_ledger

LEDGER = ROOT / "data" / "ledger.json"
SITE = ROOT / "docs"


def gh_output(**kv) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    for k, v in kv.items():
        print(f"[output] {k}={v}")
        if path:
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"{k}={v}\n")


def gh_summary(text: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def now_local(cfg: dict) -> datetime:
    return datetime.now(ZoneInfo(cfg["schedule"]["timezone"]))


def get_episode(args, cfg):
    if args.fixture:
        data = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
        return episode_from_page(data["page"], data["blocks"], cfg)
    client = NotionClient(os.environ.get("NOTION_TOKEN", ""), cfg["notion"]["api_version"])
    return load_episode(client, cfg, args.target)


def make_engine(args, cfg, voice):
    if args.engine == "fake":
        from .tts import FakeEngine
        return FakeEngine(cfg["audio"]["sample_rate"])
    from .tts import VoicevoxEngine
    return VoicevoxEngine(voice, load_reading_dict())


def safe_name(s: str) -> str:
    return re.sub(r"[^\w.-]+", "_", s)


# ---------- episode ----------

def cmd_episode(args, cfg) -> int:
    now = now_local(cfg)
    target: date = args.target
    publishing = bool(args.publish)
    final = (not args.scheduled) or now.hour >= cfg["schedule"]["final_attempt_hour"]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    gh_output(date=target.isoformat())

    ledger = load_ledger(LEDGER)
    entry = find_entry(ledger, target.isoformat())
    if publishing and entry:
        if entry.get("notion_written"):
            print(f"{target} は公開済みです。何もしません。")
            gh_output(action="skip")
            return 0
        print(f"{target} は公開済みですが、Notionへの書き戻しが未完了です。書き戻しだけ行います。")
        gh_output(action="resume", url=episode_url(cfg["show"]["base_url"], target.isoformat()))
        return 0

    try:
        ep = get_episode(args, cfg)
    except PageNotFound as e:
        return wait_or_fail(str(e), final)

    if publishing and ep.delivery_url:
        print(f"Notionの配信URLが入っています（{ep.delivery_url}）。二重公開を防ぐため止めます。")
        gh_output(action="skip")
        return 0
    if ep.status != cfg["notion"]["completed_status"]:
        return wait_or_fail(f"{target} の原稿が未完成です（状態：{ep.status or '空'}）", final)

    report = [f"# {target} 分の制作記録", "", f"- 原稿：{ep.page_url}",
              f"- 実行：{now:%Y-%m-%d %H:%M} ({cfg['schedule']['timezone']})",
              f"- 公開：{'する' if publishing else 'しない（試作）'}", ""]
    mres = check_manuscript(ep, cfg, now.date(), publishing)
    report.append(mres.to_markdown("原稿の検品"))
    if not mres.ok:
        return finish_fail(out, report)

    if args.plan:
        print("\n".join(report))
        gh_output(action="build")
        return 0

    engine = make_engine(args, cfg, cfg["voice"])
    wav = out / f"{target}.wav"
    rendered = render(ep, engine, cfg, wav)
    mp3 = out / f"{target}.mp3"
    title = cfg["show"]["episode_title"].format(year=target.year, month=target.month, day=target.day)
    audio.to_mp3(wav, mp3, cfg, title=title, artist=cfg["show"]["author"])
    wav.unlink()
    dur = audio.duration(mp3)
    a = cfg["audio"]
    sil = audio.long_silences(mp3, a["silence_threshold_db"], a["max_silence_seconds"])
    ares = check_audio(dur, sil, cfg)
    report.append(f"- 長さ：{int(dur // 60)}分{int(dur % 60)}秒／{mp3.stat().st_size / 1e6:.1f}MB／{engine.credit}\n")
    report.append(ares.to_markdown("音声の検品"))
    surfaces = [e.surface for e in load_reading_dict()]
    (out / "reading.md").write_text(reading_report(ep, rendered.readings, surfaces), encoding="utf-8")
    if not ares.ok:
        return finish_fail(out, report)

    if not publishing:
        (out / "report.md").write_text("\n".join(report), encoding="utf-8")
        gh_summary("\n".join(report))
        gh_output(action="preview")
        print("\n".join(report))
        return 0

    dest = SITE / "episodes" / f"{target}.mp3"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(mp3, dest)
    new = make_entry(ep, cfg, dest, dur, engine.credit, now)
    ledger = [e for e in ledger if e["date"] != new["date"]] + [new]
    save_ledger(LEDGER, ledger)
    build_site(SITE, ledger, cfg, ROOT)
    url = episode_url(cfg["show"]["base_url"], target.isoformat())
    report.append(f"- 公開予定URL：{url}\n")
    (out / "report.md").write_text("\n".join(report), encoding="utf-8")
    gh_summary("\n".join(report))
    print("\n".join(report))
    gh_output(action="publish", url=url)
    return 0


def wait_or_fail(msg: str, final: bool) -> int:
    if final:
        print(f"::error::{msg}")
        gh_output(action="fail")
        return 1
    print(f"{msg}。次の回でもう一度確認します。")
    gh_output(action="wait")
    return 0


def finish_fail(out: Path, report: list[str]) -> int:
    text = "\n".join(report)
    (out / "report.md").write_text(text, encoding="utf-8")
    gh_summary(text)
    print(text)
    print("::error::検品で停止しました（report.md を確認）")
    gh_output(action="fail")
    return 1


# ---------- writeback ----------

def wait_until_live(urls: list[str], timeout: int = 600) -> None:
    deadline = time.time() + timeout
    pending = list(urls)
    while pending:
        u = pending[0]
        try:
            r = requests.head(u, timeout=20, allow_redirects=True)
            if r.status_code == 200:
                print(f"公開を確認：{u}")
                pending.pop(0)
                continue
            print(f"まだ開けません（{r.status_code}）：{u}")
        except requests.RequestException as e:
            print(f"まだ開けません（{e.__class__.__name__}）：{u}")
        if time.time() > deadline:
            raise RuntimeError(f"公開ページを確認できませんでした：{u}")
        time.sleep(20)


def cmd_writeback(args, cfg) -> int:
    ledger = load_ledger(LEDGER)
    entry = find_entry(ledger, args.target.isoformat())
    if not entry:
        print(f"::error::{args.target} は台帳にありません")
        return 1
    base = cfg["show"]["base_url"].rstrip("/")
    url = episode_url(base, entry["date"])
    wait_until_live([url, f"{base}/episodes/{entry['date']}.mp3", f"{base}/feed.xml"])
    client = NotionClient(os.environ.get("NOTION_TOKEN", ""), cfg["notion"]["api_version"])
    current = client.get_page(entry["notion_page_id"])
    existing = ((current.get("properties", {}).get("配信URL") or {}).get("url")) or ""
    if existing and existing != url:
        print(f"::warning::Notionに別の配信URLが入っていたため上書きしません：{existing}")
    elif not existing:
        client.set_delivery_url(entry["notion_page_id"], url)
        print(f"Notionの配信URLに書き戻しました：{url}")
    entry["notion_written"] = True
    save_ledger(LEDGER, ledger)
    gh_summary(f"- Notionの配信URL：{url}")
    return 0


# ---------- samples / reading / misc ----------

def cmd_samples(args, cfg) -> int:
    ep = get_episode(args, cfg)
    out = Path(args.out) / "samples"
    out.mkdir(parents=True, exist_ok=True)
    wanted = [s.strip() for s in (args.only or "").split(",") if s.strip()]
    cands = [c for c in cfg["voice_candidates"] if not wanted or c["character"] in wanted]
    rows = ["# 声のサンプル", "", f"原稿：{ep.target_date} 分の冒頭＋ニュース1本", "",
            "| # | ファイル | 話者 | スタイル | 長さ | メモ |", "| --- | --- | --- | --- | --- | --- |"]
    for i, c in enumerate(cands, 1):
        voice = {**cfg["voice"], **{k: c[k] for k in ("character", "style", "vvm")}}
        engine = make_engine(args, cfg, voice)
        name = f"{i:02d}_{safe_name(c['character'])}_{safe_name(c['style'])}"
        r = render(ep, engine, cfg, out / f"{name}.wav", only="sample")
        audio.to_mp3(r.wav, out / f"{name}.mp3", cfg, title=name, artist=f"VOICEVOX:{c['character']}")
        r.wav.unlink()
        rows.append(f"| {i} | {name}.mp3 | {c['character']} | {c['style']} | {r.seconds:.0f}秒 | {c.get('note', '')} |")
        print(f"作成：{name}.mp3")
    rows += ["", "クレジット表記は「VOICEVOX:話者名」。決めた声を config.yaml の voice に書く。"]
    (out / "README.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
    gh_summary("\n".join(rows))
    return 0


def cmd_reading(args, cfg) -> int:
    from .tts import Reader

    ep = get_episode(args, cfg)
    entries = load_reading_dict()
    readings = reading_only(ep, Reader(entries), cfg)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    text = reading_report(ep, readings, [e.surface for e in entries])
    (out / "reading.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


def cmd_vvms(args, cfg) -> int:
    names = {cfg["voice"]["vvm"]}
    if not args.voice_only:
        names |= {c["vvm"] for c in cfg["voice_candidates"]}
    print(" ".join(sorted(names, key=lambda n: int(n.split(".")[0]))))
    return 0


def cmd_site(args, cfg) -> int:
    build_site(SITE, load_ledger(LEDGER), cfg, ROOT)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="fsn")
    p.add_argument("command", choices=["episode", "writeback", "samples", "reading", "vvms", "site"])
    p.add_argument("--date", help="対象日 YYYY-MM-DD（省略時は日本時間の前日）")
    p.add_argument("--publish", action="store_true", help="GitHub Pages用に公開ファイルを作る")
    p.add_argument("--scheduled", action="store_true", help="定時実行（最終回以外は原稿待ちで正常終了）")
    p.add_argument("--fixture", help="Notionの代わりに使う原稿JSON")
    p.add_argument("--engine", choices=["voicevox", "fake"], default="voicevox")
    p.add_argument("--only", help="samples：話者名をカンマ区切りで")
    p.add_argument("--out", default="out")
    p.add_argument("--plan", action="store_true", help="episode：原稿の確認だけ行い、作るかどうかを出力する")
    p.add_argument("--voice-only", action="store_true", help="vvms：本番の声のVVMだけ")
    args = p.parse_args(argv)
    cfg = load_config()
    args.target = date.fromisoformat(args.date) if args.date else now_local(cfg).date() - timedelta(days=1)
    try:
        return {
            "episode": cmd_episode, "writeback": cmd_writeback, "samples": cmd_samples,
            "reading": cmd_reading, "vvms": cmd_vvms, "site": cmd_site,
        }[args.command](args, cfg)
    except NotionError as e:
        print(f"::error::{e}")
        gh_output(action="fail")
        return 1


if __name__ == "__main__":
    sys.exit(main())
