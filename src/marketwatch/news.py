"""消息面过滤。

三层关键词：
- 排除词：命中任一立即丢弃（最高优先级）
- 强关键词：命中任一即通过（国常会/降准/出口管制… 出现基本就有事）
- 普通关键词：至少要命中 2 个才通过

为什么不用单一关键词：一条讲汽车利润率的快讯，正文尾部顺带提一句「芯片」
也会被抓进来。为什么还要排除词：关键词「央行」会稳定抓到欧洲央行/日本央行
的例会通稿，对 A 股 ETF 来说纯属噪音。
"""

from __future__ import annotations

from .models import NewsItem


def match(
    item: NewsItem,
    keywords: list[str],
    strong: list[str],
    exclude: list[str] | None = None,
) -> tuple[bool, tuple[str, ...]]:
    if exclude and any(k in item.text for k in exclude):
        return False, ()

    hits_strong = tuple(k for k in strong if k in item.text)
    if hits_strong:
        return True, hits_strong
    hits_normal = tuple(k for k in keywords if k in item.text)
    if len(hits_normal) >= 2:
        return True, hits_normal
    return False, ()


def filter_news(
    items: list[NewsItem],
    *,
    keywords: list[str],
    strong: list[str],
    seen: list[str],
    limit: int = 8,
    exclude: list[str] | None = None,
) -> tuple[list[NewsItem], list[str]]:
    """返回 (本轮命中的新消息, 更新后的 seen 列表)。

    seen 用「正文前 40 字」做指纹，跨日保留（由 State 负责）。
    被排除词挡掉的条目**不写进 seen** —— 关键词表改了以后它还能被重新捞出来。
    """
    seen_set = set(seen)
    new_seen = list(seen)
    hits: list[NewsItem] = []

    for item in items:
        key = item.dedupe_key
        if key in seen_set:
            continue
        ok, matched = match(item, keywords, strong, exclude)
        if not ok:
            continue
        seen_set.add(key)
        new_seen.append(key)
        hits.append(NewsItem(text=item.text, when=item.when, hits=matched))
        if len(hits) >= limit:
            break

    return hits, new_seen
