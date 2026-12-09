import copy
import json
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

import pytest

from fsn import cli
from fsn.checks import check_manuscript
from fsn.config import load_config, load_reading_dict
from fsn.notion import episode_from_page
from fsn.script import event_dates, split_sentences

FIX = Path(__file__).parent / "fixtures" / "2026-11-13.json"


@pytest.fixture
def cfg():
    return load_config()


@pytest.fixture
def raw():
    return json.loads(FIX.read_text(encoding="utf-8"))


def ep_of(raw, cfg):
    return episode_from_page(raw["page"], raw["blocks"], cfg)


def test_structure(raw, cfg):
    ep = ep_of(raw, cfg)
    assert ep.target_date == date(2026, 11, 13)
    assert len(ep.news) == 8
    assert ep.news[0].heading.startswith("コンゴ民主共和国")
    assert ep.opening.paragraphs[0].startswith("11月13日、金曜日。")
    assert ep.today.heading == "本八幡駅、フード＆ブックドライブ。"
    assert len(ep.today.paragraphs) == 1
    assert ep.closing.paragraphs[0].startswith("詳しい出典とリンクは")
    sentences = sum(len(split_sentences(p)) for s in ep.sections for p in s.paragraphs)
    headings = sum(1 for s in ep.sections if s.heading)
    assert sentences + headings == 62


def test_event_date(raw, cfg):
    ep = ep_of(raw, cfg)
    assert event_dates(ep.description, "今日の一件") == [date(2026, 11, 14)]


def test_checks_pass_before_event(raw, cfg):
    r = check_manuscript(ep_of(raw, cfg), cfg, date(2026, 11, 14), publishing=True)
    assert r.errors == []


def test_expired_event_blocks_publish_only(raw, cfg):
    ep = ep_of(raw, cfg)
    assert check_manuscript(ep, cfg, date(2026, 11, 15), publishing=True).errors
    assert not check_manuscript(ep, cfg, date(2026, 11, 15), publishing=False).errors


@pytest.mark.parametrize("mutate, expect", [
    (lambda r: r["page"]["properties"]["ニュース数"].update(number=7), "ニュース数が一致しません"),
    (lambda r: r["page"]["properties"]["状態"]["select"].update(name="working"), "未完成"),
    (lambda r: r["page"]["properties"]["概要欄"].update(rich_text=[]), "概要欄が空"),
    (lambda r: r["blocks"][2]["paragraph"]["rich_text"][0].update(plain_text="詳細は https://example.com を参照。"), "URL・記号"),
    (lambda r: r["blocks"].insert(3, {"type": "image", "image": {}}), "読み上げできないブロック"),
])
def test_stop_conditions(raw, cfg, mutate, expect):
    raw = copy.deepcopy(raw)
    mutate(raw)
    r = check_manuscript(ep_of(raw, cfg), cfg, date(2026, 11, 14), publishing=True)
    assert any(expect in e for e in r.errors), r.errors


def test_reading_dict_loads():
    words = {e.surface for e in load_reading_dict()}
    assert {"採卵鶏", "埋却", "今シーズン", "熊本県南", "厚岸町", "本八幡", "POPOLO", "八代市"} <= words


def test_publish_flow(raw, cfg, tmp_path, monkeypatch):
    # 開催日を先にずらして、公開できる原稿にする
    raw = copy.deepcopy(raw)
    desc = raw["page"]["properties"]["概要欄"]["rich_text"][0]
    desc["plain_text"] = desc["plain_text"].replace("2026年11月14日 10:00", "2099年11月14日 10:00")
    fx = tmp_path / "fx.json"
    fx.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(cli, "LEDGER", tmp_path / "ledger.json")
    monkeypatch.setattr(cli, "SITE", tmp_path / "site")
    out = tmp_path / "out"
    gh = tmp_path / "gh_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh))

    args = ["episode", "--date", "2026-11-13", "--fixture", str(fx), "--engine", "fake", "--out", str(out), "--publish"]
    assert cli.main(args) == 0
    assert "action=publish" in gh.read_text()
    site = tmp_path / "site"
    assert (site / "episodes" / "2026-11-13.mp3").stat().st_size > 100_000
    root = ET.parse(site / "feed.xml").getroot()
    items = root.findall("./channel/item")
    assert len(items) == 1
    assert items[0].find("guid").text == "fsn-2026-11-13"
    assert items[0].find("enclosure").get("url").endswith("/episodes/2026-11-13.mp3")
    page = (site / "episodes" / "2026-11-13.html").read_text()
    assert "https://www.maff.go.jp/j/press/syouan/douei/261113.html" in page
    assert "VOICEVOX:" in page
    assert (out / "reading.md").exists()

    # 2回目：台帳にあるので作り直さない（書き戻し待ち＝resume）
    gh.write_text("")
    assert cli.main(args) == 0
    assert "action=resume" in gh.read_text()

    # 書き戻し済みなら skip
    ledger = json.loads((tmp_path / "ledger.json").read_text())
    ledger["episodes"][0]["notion_written"] = True
    (tmp_path / "ledger.json").write_text(json.dumps(ledger))
    gh.write_text("")
    assert cli.main(args) == 0
    assert "action=skip" in gh.read_text()


def test_wait_then_fail_when_not_completed(raw, cfg, tmp_path, monkeypatch):
    raw = copy.deepcopy(raw)
    raw["page"]["properties"]["状態"]["select"]["name"] = "working"
    fx = tmp_path / "fx.json"
    fx.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(cli, "LEDGER", tmp_path / "ledger.json")
    gh = tmp_path / "gh_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh))
    base = ["episode", "--date", "2026-11-13", "--fixture", str(fx), "--engine", "fake", "--out", str(tmp_path / "o")]

    monkeypatch.setattr(cli, "now_local", lambda c: type("T", (), {"hour": 6, "date": lambda self: date(2026, 11, 14)})())
    assert cli.main(base + ["--scheduled"]) == 0
    assert "action=wait" in gh.read_text()
    monkeypatch.setattr(cli, "now_local", lambda c: type("T", (), {"hour": 11, "date": lambda self: date(2026, 11, 14)})())
    gh.write_text("")
    assert cli.main(base + ["--scheduled"]) == 1
    assert "action=fail" in gh.read_text()


def test_find_onnxruntime(tmp_path):
    from fsn.tts import find_onnxruntime

    lib = tmp_path / "onnxruntime" / "lib"
    lib.mkdir(parents=True)
    for v in ["1.17.3", "1.9.0"]:
        (lib / f"libvoicevox_onnxruntime.so.{v}").write_bytes(b"")
    (lib / "libvoicevox_onnxruntime.so").write_bytes(b"")
    assert find_onnxruntime(tmp_path).name == "libvoicevox_onnxruntime.so.1.17.3"
