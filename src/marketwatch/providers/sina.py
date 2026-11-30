"""新浪行情源（备用）。

接口：https://hq.sinajs.cn/list=sh588050
返回的是 JS 变量赋值，形如：
    var hq_str_sh588050="科创50ETF工银,1.411,1.411,1.455,1.468,1.367,...";

字段位置（逗号分隔）：
    0 名称 / 1 今开 / 2 昨收 / 3 现价 / 4 最高 / 5 最低
    8 成交量(股) / 9 成交额(元) / 30 日期 / 31 时间
坑点：
- 必须带 Referer，否则返回 403
- 编码是 GBK
- 停牌时现价为 0，要当作取数失败，不能当真的 0 元去算涨跌幅
"""

from __future__ import annotations

from ..http import http_get
from ..models import Quote
from .base import ProviderError

API = "https://hq.sinajs.cn/list={sym}"
REFERER = "https://finance.sina.com.cn/"


def to_symbol(secid: str) -> str:
    """1.588050 -> sh588050；0.159915 -> sz159915。"""
    market, _, code = secid.partition(".")
    if not code:
        raise ProviderError("sina", f"secid 格式应为 '市场.代码'，收到 {secid!r}", secid=secid)
    prefix = {"1": "sh", "0": "sz"}.get(market)
    if prefix is None:
        raise ProviderError("sina", f"不认识的市场号 {market!r}（1=沪，0=深）", secid=secid)
    return prefix + code


class SinaProvider:
    name = "sina"

    def __init__(self, tz: str = "Asia/Shanghai", tries: int = 2) -> None:
        self.tz = tz
        self.tries = tries

    def fetch(self, secid: str) -> Quote:
        sym = to_symbol(secid)
        try:
            raw = http_get(API.format(sym=sym), referer=REFERER, tries=self.tries)
        except (ValueError, OSError) as exc:
            raise ProviderError(self.name, f"{type(exc).__name__}: {exc}", secid=secid) from exc
        return parse(raw, secid=secid, tz=self.tz, provider=self.name)


def parse(raw: str, *, secid: str, tz: str = "Asia/Shanghai", provider: str = "sina") -> Quote:
    if '="' not in raw:
        raise ProviderError(provider, "返回格式不是 var hq_str_=...", secid=secid)
    body = raw.split('="', 1)[1].rsplit('"', 1)[0]
    f = body.split(",")
    if len(f) < 32:
        raise ProviderError(provider, f"字段数不足（{len(f)} < 32）", secid=secid)

    def num(idx: int) -> float:
        try:
            return float(f[idx] or 0)
        except (ValueError, IndexError):
            return 0.0

    price = num(3)
    if price <= 0:
        raise ProviderError(provider, "现价为 0（停牌或代码错误）", secid=secid)

    ts = None
    if len(f) > 31 and f[30]:
        try:
            from ..clock import parse_ts

            ts = parse_ts(f"{f[30]} {f[31]}", tz)
        except (ValueError, IndexError):
            ts = None

    return Quote(
        code=secid.split(".")[-1],
        name=f[0],
        price=price,
        prev=num(2),
        open=num(1),
        high=num(4),
        low=num(5),
        amount=num(9),
        ts=ts,
    )
