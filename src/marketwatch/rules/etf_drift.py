"""规则：ETF 与标的指数偏离（溢价扩张 / 折价收敛）。

这是本项目相对「到价提醒」类工具真正有信息量的一条：
ETF 涨得比指数多 = 二级市场在抢筹、付了溢价，情绪一冷会先回吐；
ETF 跌得比指数多 = 抛压更重，通常是获利盘出逃或流动性折价。

drift = ETF 涨跌幅 - 指数涨跌幅（单位：百分点）
"""

from __future__ import annotations

from ..models import Alert
from .base import LEVEL_WARN, RuleContext


class EtfDriftRule:
    name = "etf_drift"

    def __init__(self, threshold: float = 1.5, bucket: float = 1.0, enabled: bool = True) -> None:
        self.threshold = abs(float(threshold))
        self.bucket = max(0.1, float(bucket))
        self.enabled = enabled

    def evaluate(self, ctx: RuleContext) -> list[Alert]:
        if not self.enabled or ctx.index_quote is None:
            return []

        # 先四舍五入再分档：1.01/1.0 会算出 1.0000000000000009，
        # 直接 (hp - ip) 得到 -3.999999999 会掉到 <=3 而不是 <=4
        drift = round(ctx.quote.pct - ctx.index_quote.pct, 2)
        if abs(drift) < self.threshold:
            return []

        step = int(abs(drift) // self.bucket + 1e-9)
        if drift > 0:
            key = f"{self.name}>={step}"
            title = f"溢价扩张 {drift:+.2f}pct（ETF跑赢指数）"
            detail = (
                f"ETF {ctx.quote.pct:+.2f}% vs 指数 {ctx.index_quote.pct:+.2f}%。"
                "追高的人付了额外溢价，情绪一冷这部分会先回吐。"
            )
        else:
            key = f"{self.name}<={step}"
            title = f"折价/溢价收敛 {drift:+.2f}pct（ETF跑输指数）"
            detail = (
                f"ETF {ctx.quote.pct:+.2f}% vs 指数 {ctx.index_quote.pct:+.2f}%。"
                "抛压比指数更重，通常是获利盘出逃或流动性折价。"
            )
        return [Alert(key=key, level=LEVEL_WARN, title=title, detail=detail)]
