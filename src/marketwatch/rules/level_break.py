"""规则：关键价位穿越。

两个容易做错的地方：
1. **要看现价，不要看最高/最低**。用日高判断「站上」会在冲高回落后误报。
2. **当天首次运行要先播种（seed）**。如果昨收本来就在 1.45 上方，
   开盘后每轮都会报「站上 1.45」，用户第一天就烦了。播种把「本来就在那一侧」
   直接记为已发生。

严格比较（> / <）而不是 >=：价格正好等于关键位时方向不明，
两边都不报，等它自己选边。
"""

from __future__ import annotations

from ..models import Alert
from .base import LEVEL_URGENT, LEVEL_WARN, RuleContext


class LevelBreakRule:
    name = "level_break"

    def __init__(self, levels: list[float] | None = None, enabled: bool = True) -> None:
        self.levels = [float(x) for x in (levels or [])]
        self.enabled = enabled

    @staticmethod
    def tag(level: float) -> str:
        """关键位的稳定标识：1.30 和 1.3 必须是同一个 key，否则会重复告警。"""
        return f"{level:g}"

    def seed(self, ctx: RuleContext) -> None:
        """用昨收当作当天起点，把已经在某侧的关键位标记为已发生。"""
        ref = ctx.quote.prev or ctx.quote.price
        for lv in self.levels:
            t = self.tag(lv)
            if ref > lv:
                ctx.flags[f"up{t}"] = True
            elif ref < lv:
                ctx.flags[f"dn{t}"] = True

    def evaluate(self, ctx: RuleContext) -> list[Alert]:
        if not self.enabled or not self.levels:
            return []
        alerts: list[Alert] = []
        price = ctx.quote.price
        for lv in self.levels:
            t = self.tag(lv)
            up_key, dn_key = f"up{t}", f"dn{t}"
            if price > lv and not ctx.flags.get(up_key):
                alerts.append(
                    Alert(
                        key=f"{self.name}:{up_key}",
                        level=LEVEL_WARN,
                        title=f"站上关键位 {lv:.2f}",
                        detail=f"现价 {price:.3f}，日高 {ctx.quote.high:.3f}。",
                        flag_key=up_key,
                    )
                )
            elif price < lv and not ctx.flags.get(dn_key):
                alerts.append(
                    Alert(
                        key=f"{self.name}:{dn_key}",
                        level=LEVEL_URGENT,
                        title=f"跌破关键位 {lv:.2f}",
                        detail=(
                            f"现价 {price:.3f}，日低 {ctx.quote.low:.3f}。"
                            "这是防守位，破了说明之前的涨幅被吃掉。"
                        ),
                        flag_key=dn_key,
                    )
                )
        return alerts
