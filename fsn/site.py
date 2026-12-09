"""公開台帳（data/ledger.json）と、GitHub Pages用のRSS・各回ページ・トップページ。"""

from __future__ import annotations

import html
import json
import re
import shutil
from datetime import datetime
from email.utils import format_datetime
from pathlib import Path

URL_RE = re.compile(r"https?://[^\s<>()（）「」]+")


# ---------- 台帳 ----------

def load_ledger(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8")).get("episodes", [])


def save_ledger(path: Path, episodes: list[dict]) -> None:
    episodes = sorted(episodes, key=lambda e: e["date"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"episodes": episodes}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def find_entry(episodes: list[dict], date_iso: str) -> dict | None:
    return next((e for e in episodes if e["date"] == date_iso), None)


# ---------- 概要欄 → HTML ----------

def _inline(text: str) -> str:
    out, last = [], 0
    for m in URL_RE.finditer(text):
        out.append(html.escape(text[last:m.start()]))
        u = m.group(0)
        out.append(f'<a href="{html.escape(u, quote=True)}">{html.escape(u)}</a>')
        last = m.end()
    out.append(html.escape(text[last:]))
    return "".join(out)


def description_html(desc: str, credit: str) -> str:
    parts: list[str] = []
    in_list = False
    for raw in desc.splitlines():
        line = raw.strip()
        if line.startswith("- "):
            if not in_list:
                parts.append("<ul>")
                in_list = True
            parts.append(f"<li>{_inline(line[2:])}</li>")
            continue
        if in_list:
            parts.append("</ul>")
            in_list = False
        if not line:
            continue
        if line.startswith("#"):
            parts.append(f"<h3>{_inline(line.lstrip('#').strip())}</h3>")
        else:
            parts.append(f"<p>{_inline(line)}</p>")
    if in_list:
        parts.append("</ul>")
    parts.append(f"<p>音声：{html.escape(credit)}</p>")
    return "\n".join(parts)


def description_text(desc: str, credit: str) -> str:
    return desc.strip() + f"\n\n音声：{credit}"


# ---------- サイト生成 ----------

def _cdata(s: str) -> str:
    return "<![CDATA[" + s.replace("]]>", "]]]]><![CDATA[>") + "]]>"


def _hms(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def episode_url(base: str, date_iso: str) -> str:
    return f"{base.rstrip('/')}/episodes/{date_iso}.html"


def build_site(site_dir: Path, episodes: list[dict], cfg: dict, root: Path) -> None:
    show = cfg["show"]
    base = show["base_url"].rstrip("/")
    site_dir.mkdir(parents=True, exist_ok=True)
    (site_dir / "episodes").mkdir(exist_ok=True)
    cover_src = root / show["cover"]
    cover_name = "cover" + cover_src.suffix
    if cover_src.exists():
        shutil.copyfile(cover_src, site_dir / cover_name)
    (site_dir / ".nojekyll").write_text("")

    published = [e for e in sorted(episodes, key=lambda e: e["date"], reverse=True)]
    credits = sorted({e["credit"] for e in published}) or [f"VOICEVOX:{cfg['voice']['character']}"]
    show_desc = show["description"].strip() + "\n音声：" + "、".join(credits)

    items = []
    for e in published:
        items.append(f"""    <item>
      <title>{html.escape(e['title'])}</title>
      <guid isPermaLink="false">{e['guid']}</guid>
      <link>{episode_url(base, e['date'])}</link>
      <pubDate>{e['pub_date']}</pubDate>
      <description>{_cdata(e['description_html'])}</description>
      <content:encoded>{_cdata(e['description_html'])}</content:encoded>
      <enclosure url="{base}/episodes/{e['date']}.mp3" length="{e['bytes']}" type="audio/mpeg"/>
      <itunes:duration>{_hms(e['seconds'])}</itunes:duration>
      <itunes:episodeType>full</itunes:episodeType>
      <itunes:explicit>false</itunes:explicit>
    </item>""")

    owner = ""
    if show.get("owner_email"):
        owner = (f"\n    <itunes:owner><itunes:name>{html.escape(show['owner_name'])}</itunes:name>"
                 f"<itunes:email>{html.escape(show['owner_email'])}</itunes:email></itunes:owner>")
    last_build = format_datetime(datetime.now().astimezone())
    feed = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:content="http://purl.org/rss/1.0/modules/content/" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>{html.escape(show['title'])}</title>
    <link>{base}/</link>
    <atom:link href="{base}/feed.xml" rel="self" type="application/rss+xml"/>
    <language>{show['language']}</language>
    <description>{_cdata(show_desc)}</description>
    <itunes:author>{html.escape(show['author'])}</itunes:author>
    <itunes:summary>{_cdata(show_desc)}</itunes:summary>
    <itunes:image href="{base}/{cover_name}"/>
    <image><url>{base}/{cover_name}</url><title>{html.escape(show['title'])}</title><link>{base}/</link></image>
    <itunes:category text="{html.escape(show['category'])}"/>
    <itunes:explicit>{'true' if show.get('explicit') else 'false'}</itunes:explicit>
    <itunes:type>episodic</itunes:type>{owner}
    <lastBuildDate>{last_build}</lastBuildDate>
{chr(10).join(items)}
  </channel>
</rss>
"""
    (site_dir / "feed.xml").write_text(feed, encoding="utf-8")

    css = ("body{font-family:system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;"
           "line-height:1.7;color:#222}a{color:#0b5cad;word-break:break-all}audio{width:100%}"
           "h1{font-size:1.4rem}h3{font-size:1.05rem;margin-top:1.6rem}li{margin:.3rem 0}"
           ".meta{color:#666;font-size:.9rem}")

    def page(title: str, body: str) -> str:
        return (f'<!DOCTYPE html>\n<html lang="ja"><head><meta charset="utf-8">'
                f'<meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<title>{html.escape(title)}</title><link rel="alternate" type="application/rss+xml" '
                f'href="{base}/feed.xml"><style>{css}</style></head><body>{body}</body></html>\n')

    for e in published:
        body = (f'<p class="meta"><a href="../index.html">{html.escape(show["title"])}</a></p>'
                f"<h1>{html.escape(e['title'])}</h1>"
                f'<audio controls preload="none" src="{e["date"]}.mp3"></audio>'
                f'<p class="meta">{_hms(e["seconds"])}</p>{e["description_html"]}')
        (site_dir / "episodes" / f"{e['date']}.html").write_text(page(e["title"], body), encoding="utf-8")

    lis = "".join(f'<li><a href="episodes/{e["date"]}.html">{html.escape(e["title"])}</a></li>'
                  for e in published) or "<li>まだエピソードはありません</li>"
    body = (f"<h1>{html.escape(show['title'])}</h1><p>{html.escape(show['description'])}</p>"
            f'<p>RSS：<a href="feed.xml">{base}/feed.xml</a></p><ul>{lis}</ul>'
            f'<p class="meta">音声：{html.escape("、".join(credits))}</p>')
    (site_dir / "index.html").write_text(page(show["title"], body), encoding="utf-8")


def make_entry(ep, cfg: dict, mp3: Path, seconds: float, credit: str, now: datetime) -> dict:
    t = ep.target_date
    title = cfg["show"]["episode_title"].format(year=t.year, month=t.month, day=t.day)
    return {
        "date": t.isoformat(),
        "guid": f"fsn-{t.isoformat()}",
        "title": title,
        "pub_date": format_datetime(now),
        "bytes": mp3.stat().st_size,
        "seconds": round(seconds, 2),
        "credit": credit,
        "description_html": description_html(ep.description, credit),
        "notion_page_id": ep.page_id,
        "notion_written": False,
    }
