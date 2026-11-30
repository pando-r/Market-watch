"""东方财富行情源（主源）。

接口：https://push2.eastmoney.com/api/qt/stock/get?secid=1.588050&fields=...
坑点（都是真踩过的）：
- f43 价格是「放大 10^f59 倍」的整数，不同品种 f59 不一样（ETF 3 位、指数 2 位）
- f170 涨跌幅是「百分比 × 100」，与 f59 无关，别一起除
- f86 是秒级时间戳，缺失时不要瞎猜
- 这台接口会直接掐连接（RemoteDisconnected），所以 http 层必须重试
"""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from ..http import http_get
from ..models import Quote
from .base import ProviderError

API = (
    "https://push2.eastmoney.com/api/qt/stock/get"
    "?secid={secid}&fields=f43,f44,f45,f46,f47,f48,f57,f58,f59,f60,f86,f170"
)
REFERER = "https://quote.eastmoney.com/"


class EastmoneyProvider:
    name = "eastmoney"

    def __init__(self, tz: str = "Asia/Shanghai", tries: int = 3) -> None:
        self.tz = tz
        self.tries = tries

    def fetch(self, secid: str) -> Quote:
        try:
            raw = http_get(API.format(secid=secid), referer=REFERER, tries=self.tries)
            payload = json.loads(raw)
        except (ValueError, OSError) as exc:
            raise ProviderError(self.name, f"{type(exc).__name__}: {exc}", secid=secid) from exc
        d = payload.get("data")
        if not d or d.get("f43") in (None, "-", ""):
            raise ProviderError(self.name, "返回 data 为空", secid=secid)
        return parse(payload, secid=secid, tz=self.tz, provider=self.name)


def parse(payload: dict, *, secid: str, tz: str = "Asia/Shanghai", provider: str = "eastmoney") -> Quote:
    d = payload.get("data") or {}
    try:
        scale = 10 ** int(d.get("f59") or 2)
    except (TypeError, ValueError):
        scale = 100.0

    def num(key: str) -> float:
        v = d.get(key)
        if v in (None, "-", ""):
            return 0.0
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    def price(key: str) -> float:
        return num(key) / scale

    ts = None
    f86 = d.get("f86")
    if f86:
        try:
            ts = datetime.fromtimestamp(int(f86), tz=ZoneInfo(tz))
        except (TypeError, ValueError, OSError):
            ts = None

    q = Quote(
        code=str(d.get("f57") or secid.split(".")[-1]),
        name=str(d.get("f58") or ""),
        price=price("f43"),
        prev=price("f60"),
        open=price("f46"),
        high=price("f44"),
        low=price("f45"),
        amount=num("f48"),
        ts=ts,
    )
    if q.price <= 0:
        raise ProviderError(provider, "最新价 <= 0", secid=secid)
    return q
