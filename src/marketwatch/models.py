"""core 数据类型：Quote / Alert / NewsItem。

刻意只用 dataclass，不引 pydantic —— 这个项目的依赖表越短越好装。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime


@dataclass
class Quote:
    """归一化后的行情。所有 provider 都必须返回这个结构。

    字段名统一用语义名（price/prev），绝不暴露 f43 / f170 这类上游编码，
    否则每加一个数据源就要在所有规则里改一遍。
    """

    code: str
    name: str
    price: float
    prev: float
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    amount: float = 0.0          # 成交额，元
    ts: datetime | None = None  # 行情时间（带时区）

    @property
    def pct(self) -> float:
        """相对前收的涨跌幅（%）。"""
        if not self.prev:
            return 0.0
        return (self.price - self.prev) / self.prev * 100.0

    def fresh_on(self, day: date) -> bool:
        """行情时间是不是指定那一天。跨日判断靠这个，不靠「开没开盘」。"""
        return bool(self.ts and self.ts.date() == day)

    def __str__(self) -> str:
        return f"{self.name}({self.code}) {self.price:.3f} {self.pct:+.2f}%"


@dataclass
class Alert:
    """一条被触发的告警。

    key 有两层用途：去重（同名 key 在冷却期内不再发）和状态持久化。
    调用方负责给它加目标前缀（多标的时避免互相压制）。
    """

    key: str
    level: str = "warn"          # warn | urgent
    title: str = ""
    detail: str = ""
    # 需要跨进程记住「已发生过」的规则（目前是关键位突破）在这里填一个标记名，
    # 发送成功后引擎会把它写进 state.level_flags。没填就不持久化。
    flag_key: str = ""

    @property
    def urgent(self) -> bool:
        return self.level == "urgent"


@dataclass
class NewsItem:
    text: str
    when: str = ""
    hits: tuple[str, ...] = field(default_factory=tuple)

    @property
    def dedupe_key(self) -> str:
        """用前 40 字做指纹：快讯正文尾部常带时间戳，全串当 key 会漏去重。"""
        return self.text[:40]

    def __str__(self) -> str:
        tag = f"（命中：{'/'.join(self.hits[:3])}）" if self.hits else ""
        head = f"[{self.when}] " if self.when else ""
        return f"{head}{self.text[:150]}{tag}"
