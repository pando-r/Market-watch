"""规则：价格异动（分档）。

档位计算：step = floor(|pct| / bucket) * bucket
- +3.12% 且 bucket=3 → pct>3
- +9.50% 且 bucket=3 → pct>9（**只发一条**，不是 3/6/9 三条）
配合 cooldown，一天的信能压在个位数。
"""

from __future__ import annotations

from ..models import Alert
from .base import LEVEL_URGENT, LEVEL_WARN, RuleContext


class PctMoveRule:
    name = "pct_move"

    def __init__(
        self,
        alert: float = 2.5,
        urgent: float = 5.0,
        bucket: float = 3.0,
        enabled: bool = True,
    ) -> None:
        self.alert = float(alert)
        self.urgent = float(urgent)
        self.bucket = max(1.0, float(bucket))  # 档位小于 1 等于没有档位，直接兜住
        self.enabled = enabled

    def evaluate(self, ctx: RuleContext) -> list[Alert]:
        if not self.enabled:
            return []
        pct = round(ctx.quote.pct, 4)
        if abs(pct) < self.alert:
            return []

        # +1e-9：浮点数在刚好等于档位边界时（如 9.0）会算成 8.999999，
        # 不补这一下会掉到下一档
        step = int((abs(pct) + 1e-9) // self.bucket * self.bucket)
        direction = ">" if pct > 0 else "<"
        q = ctx.quote
        return [
            Alert(
                key=f"{self.name}{direction}{step}",
                level=LEVEL_URGENT if abs(pct) >= self.urgent else LEVEL_WARN,
                title=f"{'涨' if pct > 0 else '跌'} {pct:+.2f}%",
                detail=(
                    f"现价 {q.price:.3f}，前收 {q.prev:.3f}，"
                    f"日内 {q.low:.3f}~{q.high:.3f}，成交额 {q.amount / 1e8:.2f} 亿"
                ),
            )
        ]
