"""规则接口。

一条规则做一件事：看 (行情 + 指数 + 配置) → 吐 0..N 条 Alert。
规则**不碰**网络、不碰发信、不碰状态文件，纯函数式，所以可以单测到 100%。

为什么用「分档 + 冷却」而不是「超过阈值就报」：
20cm 的品种 2% 波动天天有，不设档位一天能发十几封，用户第二天就取消订阅了。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol, runtime_checkable

from ..models import Alert, Quote

LEVEL_WARN = "warn"
LEVEL_URGENT = "urgent"


@dataclass
class RuleContext:
    """规则需要的全部上下文，一次性传进去，避免规则去翻 config/state。"""

    quote: Quote
    now: datetime
    index_quote: Quote | None = None
    peers: list[Quote] = field(default_factory=list)
    flags: dict = field(default_factory=dict)  # 当日已触发标记，规则可读写
    target_name: str = ""


@runtime_checkable
class Rule(Protocol):
    name: str

    def evaluate(self, ctx: RuleContext) -> list[Alert]: ...


def namespace(alerts: list[Alert], prefix: str) -> list[Alert]:
    """给 alert.key / flag_key 加标的前缀：多标的时 A 的 pct>3 不能压住 B 的 pct>3。"""
    for a in alerts:
        a.key = f"{prefix}:{a.key}"
        if a.flag_key:
            a.flag_key = f"{prefix}:{a.flag_key}"
    return alerts
