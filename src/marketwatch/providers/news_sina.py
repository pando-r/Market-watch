"""新浪 7x24 快讯消息源。

接口返回的 rich_text 里带 HTML 标签，这里只做去标签 + 截断，
**关键词过滤不在这里做** —— 那是 engine 的职责，换消息源时过滤逻辑不用重写。
"""

from __future__ import annotations

import json

from ..http import http_get
from ..models import NewsItem
from .base import ProviderError

API = (
    "https://zhibo.sina.com.cn/api/zhibo/feed"
    "?page=1&page_size={size}&zhibo_id=152&tag_id=0&dire=f&dpc=1"
)
REFERER = "https://finance.sina.com.cn/"


def strip_tags(text: str) -> str:
    """去掉 <...> 片段。比正则直接替换更不容易在畸形输入上出错。"""
    out: list[str] = []
    skipping = False
    for ch in text:
        if ch == "<":
            skipping = True
            continue
        if ch == ">":
            skipping = False
            continue
        if not skipping:
            out.append(ch)
    return "".join(out).strip()


class SinaNewsProvider:
    name = "sina-news"

    def __init__(self, tries: int = 2) -> None:
        self.tries = tries

    def fetch(self, limit: int = 50) -> list[NewsItem]:
        size = max(10, min(int(limit), 100))
        try:
            raw = http_get(API.format(size=size), referer=REFERER, tries=self.tries)
            payload = json.loads(raw)
        except (ValueError, OSError) as exc:
            raise ProviderError(self.name, f"{type(exc).__name__}: {exc}") from exc
        return parse_feed(payload)


def parse_feed(payload: dict) -> list[NewsItem]:
    items: list[NewsItem] = []
    entries = (
        payload.get("result", {}).get("data", {}).get("feed", {}).get("list", []) or []
    )
    for entry in entries:
        text = strip_tags(entry.get("rich_text") or "")
        if not text:
            continue
        when = (entry.get("create_time") or "")[5:16]  # 2026-11-30 22:08:00 -> 11-30 22:08
        items.append(NewsItem(text=text, when=when))
    return items
