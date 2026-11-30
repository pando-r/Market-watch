"""消息过滤单测。"""

from __future__ import annotations

from marketwatch.models import NewsItem
from marketwatch.news import filter_news, match

STRONG = ["降准", "证监会"]
NORMAL = ["芯片", "半导体", "算力"]


def item(text, when="11-30 22:00"):
    return NewsItem(text=text, when=when)


def test_strong_keyword_single_hit_passes():
    ok, hits = match(item("央行宣布降准 0.5 个百分点"), NORMAL, STRONG)
    assert ok and hits == ("降准",)


def test_single_normal_keyword_is_noise():
    ok, _ = match(item("某汽车公司利润下滑，但半导体业务尚可"), NORMAL, STRONG)
    assert not ok


def test_two_normal_keywords_pass():
    ok, hits = match(item("半导体与算力需求同时回升"), NORMAL, STRONG)
    assert ok and set(hits) == {"半导体", "算力"}


def test_filter_dedupes_by_prefix():
    # 指纹取正文前 40 字：快讯正文尾部常带时间戳/来源，全串做 key 会漏去重
    head = ("证监会就某事项答记者问，以下为完整问答实录，" * 3)[:60]
    assert len(head) >= 40
    items = [item(head + "（来源 A）"), item(head + "（来源 B）")]
    hits, seen = filter_news(items, keywords=NORMAL, strong=STRONG, seen=[], limit=8)
    assert len(hits) == 1
    assert len(seen) == 1


def test_filter_respects_limit_and_previous_seen():
    items = [item(f"降准消息第{i}条") for i in range(5)]
    hits, seen = filter_news(items, keywords=NORMAL, strong=STRONG, seen=[], limit=2)
    assert len(hits) == 2

    hits2, _ = filter_news(items, keywords=NORMAL, strong=STRONG, seen=seen, limit=8)
    assert len(hits2) == 3


# ---------------------------------------------------------------- 排除词


def test_exclude_keyword_wins_over_strong():
    ok, _ = match(item("欧洲央行行长拉加德：将研究过去加息的影响"), NORMAL, ["央行"], ["欧洲央行"])
    assert not ok


def test_exclude_does_not_touch_unrelated():
    ok, hits = match(item("央行宣布降准 0.5 个百分点"), NORMAL, ["央行"], ["欧洲央行"])
    assert ok and hits == ("央行",)


def test_excluded_item_not_marked_as_seen():
    """被排除词挡掉的条目不该进 seen：以后改了关键词表还能重新捞出来。"""
    items = [item("日本央行行长：将研究过去加息对小型企业的影响")]
    hits, seen = filter_news(items, keywords=NORMAL, strong=["央行"], seen=[], exclude=["日本央行"])
    assert hits == []
    assert seen == []
