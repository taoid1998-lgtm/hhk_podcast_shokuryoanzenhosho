"""Notion API：原稿の取得と「配信URL」の書き戻し。"""

from __future__ import annotations

import time
from datetime import date
from typing import Any

import requests

from .script import Episode, parse_blocks

API = "https://api.notion.com/v1"


class NotionError(RuntimeError):
    pass


def _plain(rich: list[dict] | None) -> str:
    return "".join(r.get("plain_text", "") for r in (rich or []))


def prop_text(props: dict, name: str) -> str:
    p = props.get(name) or {}
    t = p.get("type")
    if t == "title":
        return _plain(p.get("title"))
    if t == "rich_text":
        return _plain(p.get("rich_text"))
    if t == "url":
        return p.get("url") or ""
    if t == "select":
        return (p.get("select") or {}).get("name", "")
    if t == "status":
        return (p.get("status") or {}).get("name", "")
    if t == "number":
        v = p.get("number")
        return "" if v is None else str(v)
    if t == "date":
        return ((p.get("date") or {}).get("start") or "")[:10]
    return ""


def blocks_to_simple(blocks: list[dict]) -> list[dict]:
    out = []
    for b in blocks:
        t = b.get("type")
        if t in ("paragraph", "heading_1", "heading_2", "heading_3", "quote", "callout",
                 "bulleted_list_item", "numbered_list_item"):
            text = _plain((b.get(t) or {}).get("rich_text"))
            out.append({"type": t if t.startswith("heading") else "paragraph", "text": text})
        elif t in ("divider", "table_of_contents"):
            continue
        else:
            # 想定外のブロック（画像・表など）は検品で止められるよう印を残す
            out.append({"type": "unsupported", "text": f"[unsupported block: {t}]"})
    return out


class NotionClient:
    def __init__(self, token: str, api_version: str, session: requests.Session | None = None):
        if not token:
            raise NotionError("NOTION_TOKEN が設定されていません")
        self.s = session or requests.Session()
        self.s.headers.update({
            "Authorization": f"Bearer {token}",
            "Notion-Version": api_version,
            "Content-Type": "application/json",
        })

    def _req(self, method: str, path: str, **kw) -> dict:
        for attempt in range(5):
            r = self.s.request(method, f"{API}{path}", timeout=30, **kw)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(float(r.headers.get("Retry-After", 2 ** attempt)))
                continue
            if r.status_code >= 400:
                raise NotionError(f"Notion API {method} {path}: {r.status_code} {r.text[:300]}")
            return r.json()
        raise NotionError(f"Notion API {method} {path}: 再試行しても失敗しました")

    def find_pages_by_date(self, database_id: str, target: date) -> list[dict]:
        body = {"filter": {"property": "対象日", "date": {"equals": target.isoformat()}}}
        return self._req("POST", f"/databases/{database_id}/query", json=body).get("results", [])

    def get_blocks(self, block_id: str) -> list[dict]:
        blocks: list[dict] = []
        cursor = None
        while True:
            params = {"page_size": 100}
            if cursor:
                params["start_cursor"] = cursor
            data = self._req("GET", f"/blocks/{block_id}/children", params=params)
            blocks.extend(data.get("results", []))
            if not data.get("has_more"):
                return blocks
            cursor = data.get("next_cursor")

    def set_delivery_url(self, page_id: str, url: str) -> None:
        self._req("PATCH", f"/pages/{page_id}", json={"properties": {"配信URL": {"url": url}}})

    def get_page(self, page_id: str) -> dict:
        return self._req("GET", f"/pages/{page_id}")


def episode_from_page(page: dict, blocks: list[dict], cfg: dict) -> Episode:
    props = page.get("properties", {})
    sc = cfg["script"]
    n = prop_text(props, "ニュース数")
    return Episode(
        target_date=date.fromisoformat(prop_text(props, "対象日")),
        page_id=page["id"],
        page_url=page.get("url", ""),
        title=prop_text(props, "Name"),
        status=prop_text(props, "状態"),
        news_count_property=int(float(n)) if n else None,
        description=prop_text(props, "概要欄"),
        delivery_url=prop_text(props, "配信URL"),
        event_name=prop_text(props, "イベント"),
        sections=parse_blocks(blocks_to_simple(blocks), sc["today_heading"], sc["closing_markers"]),
    )


class PageNotFound(NotionError):
    pass


def load_episode(client: NotionClient, cfg: dict, target: date) -> Episode:
    pages = client.find_pages_by_date(cfg["notion"]["database_id"], target)
    if not pages:
        raise PageNotFound(f"{target} の原稿ページがありません")
    if len(pages) > 1:
        raise NotionError(f"{target} の原稿ページが{len(pages)}件あります（1件にしてください）")
    page = pages[0]
    return episode_from_page(page, client.get_blocks(page["id"]), cfg)
