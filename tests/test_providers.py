"""数据源解析单测：用固定报文，不联网。

这几个用例的作用是「上游改字段时立刻报警」，
比人工发现「涨跌幅差 100 倍」早得多。
"""

from __future__ import annotations

import pytest

from marketwatch.providers.base import ProviderError, QuoteChain
from marketwatch.providers.eastmoney import parse as em_parse
from marketwatch.providers.news_sina import parse_feed, strip_tags
from marketwatch.providers.sina import parse as sina_parse
from marketwatch.providers.sina import to_symbol

# ---------------------------------------------------------------- eastmoney

EM_PAYLOAD = {
    "data": {
        "f43": 1455,      # 现价 ×10^f59
        "f44": 1468,
        "f45": 1367,
        "f46": 1411,
        "f48": 802341920.0,
        "f57": "588050",
        "f58": "科创50ETF工银",
        "f59": 3,         # 小数位
        "f60": 1411,      # 前收
        "f86": 1796000000,
    }
}


def test_eastmoney_scale_by_f59():
    q = em_parse(EM_PAYLOAD, secid="1.588050")
    assert q.price == pytest.approx(1.455)
    assert q.prev == pytest.approx(1.411)
    assert q.high == pytest.approx(1.468)
    assert q.code == "588050"
    assert q.pct == pytest.approx((1.455 - 1.411) / 1.411 * 100, rel=1e-6)


def test_eastmoney_index_uses_two_decimals():
    """指数 f59=2，如果按 ETF 的 3 位算就会小 10 倍 —— 这是最容易犯的错。"""
    payload = {"data": {"f43": 142200, "f57": "000688", "f58": "科创50", "f59": 2, "f60": 134625}}
    q = em_parse(payload, secid="1.000688")
    assert q.price == pytest.approx(1422.00)
    assert q.prev == pytest.approx(1346.25)


def test_eastmoney_empty_data_raises():
    with pytest.raises(ProviderError):
        em_parse({"data": None}, secid="1.588050")


def test_eastmoney_zero_price_raises():
    payload = {"data": {"f43": 0, "f59": 3, "f57": "588050", "f58": "x"}}
    with pytest.raises(ProviderError):
        em_parse(payload, secid="1.588050")


# ---------------------------------------------------------------- sina

SINA_RAW = (
    'var hq_str_sh588050="科创50ETF工银,1.411,1.411,1.455,1.468,1.367,1.454,1.455,'
    '566778617,802341920.000,623400,1.454,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,'
    '2026-11-30,15:34:58,00";'
)


def test_sina_parse_fields():
    q = sina_parse(SINA_RAW, secid="1.588050")
    assert q.name == "科创50ETF工银"
    assert q.price == pytest.approx(1.455)
    assert q.prev == pytest.approx(1.411)
    assert q.high == pytest.approx(1.468)
    assert q.low == pytest.approx(1.367)
    assert q.amount == pytest.approx(802341920.0)
    assert q.ts is not None and q.ts.strftime("%Y-%m-%d %H:%M") == "2026-11-30 15:34"


def test_sina_suspended_zero_price_raises():
    raw = 'var hq_str_sh588050="停牌ETF,0,1.0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,2026-11-30,15:00:00,00";'
    with pytest.raises(ProviderError):
        sina_parse(raw, secid="1.588050")


def test_sina_symbol_mapping():
    assert to_symbol("1.588050") == "sh588050"
    assert to_symbol("0.159915") == "sz159915"


def test_sina_bad_secid():
    with pytest.raises(ProviderError):
        to_symbol("999999")


# ---------------------------------------------------------------- chain


class _Boom:
    name = "boom"

    def fetch(self, secid):
        raise ProviderError("boom", "挂掉了", secid=secid)


class _Good:
    name = "good"

    def fetch(self, secid):
        from marketwatch.models import Quote

        return Quote(code=secid.split(".")[-1], name="ok", price=1.0, prev=1.0)


def test_chain_falls_back_to_second_source():
    chain = QuoteChain([_Boom(), _Good()])
    assert chain.fetch("1.588050").name == "ok"
    assert chain.dead_sources() == {"boom"}


def test_chain_is_sticky_for_process_lifetime():
    """一个源挂了就不再白等 —— 否则一轮盯盘会被重试拖到 30 秒。"""
    chain = QuoteChain([_Boom(), _Good()])
    chain.fetch("1.588050")
    chain.fetch("1.000688")
    assert chain.dead_sources() == {"boom"}


def test_chain_all_dead_raises():
    with pytest.raises(ProviderError):
        QuoteChain([_Boom()]).fetch("1.588050")


# ---------------------------------------------------------------- news


def test_strip_tags():
    assert strip_tags("<b>降准</b>落地<br/>") == "降准落地"


def test_parse_feed_shape():
    payload = {
        "result": {"data": {"feed": {"list": [
            {"rich_text": "<p>央行宣布降准</p>", "create_time": "2026-11-30 22:08:00"},
            {"rich_text": "", "create_time": "2026-11-30 22:09:00"},
        ]}}}
    }
    items = parse_feed(payload)
    assert len(items) == 1
    assert items[0].text == "央行宣布降准"
    assert items[0].when == "11-30 22:08"
