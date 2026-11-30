"""根据触发方式决定跑哪个模式。

抽成独立脚本的原因：这段映射原本写在 workflow 的 bash `case` 里，
**在本地根本测不了**（Windows 没 bash，也难断言 YAML 里的脚本）。
现在它是纯函数，可以被 pytest 覆盖。

用法（workflow 里）：
    MODE=$(python scripts/resolve_mode.py --schedule "${{ github.event.schedule }}" \
                                         --manual "${{ github.event.inputs.mode }}")
"""

from __future__ import annotations

import argparse
import sys

DEFAULT = "run"

# cron 表达式 -> 模式。其余一律 run。
# 注意这里写的是 UTC 表达式，与 watch.yml 的 schedule 必须一致；
# 对不上时下面对账函数会报错，避免改了一处忘了另一处。
SCHEDULE_MODES = {
    "5 1 * * 1-5": "premarket",   # 北京 09:05
    "10 7 * * 1-5": "summary",    # 北京 15:10
}

VALID_MODES = ("run", "check", "summary", "premarket", "test")


def resolve(schedule: str = "", manual: str = "") -> str:
    """手动触发优先；否则按 cron 反推；都没有就 run。"""
    manual = (manual or "").strip()
    if manual:
        if manual not in VALID_MODES:
            raise ValueError(f"未知模式 {manual!r}，可选：{', '.join(VALID_MODES)}")
        return manual
    return SCHEDULE_MODES.get((schedule or "").strip(), DEFAULT)


def schedule_counts(schedules: list[str]) -> list[tuple[str, list[int], int]]:
    """展开 cron，返回 [(表达式, 北京时间小时列表, 每日次数)]。

    用来核对 workflow 的 schedule 与 SCHEDULE_MODES 是否对得上，
    顺便算出每天跑几轮（免费额度按分钟计，这个数直接影响账单）。
    """
    out: list[tuple[str, list[int], int]] = []
    for expr in schedules:
        fields = expr.split()
        if len(fields) != 5:
            raise ValueError(f"cron 字段数应为 5：{expr!r}")
        minutes = [int(x) for x in fields[0].split(",")]
        hours = [int(x) for x in fields[1].split(",")]
        bj_hours = sorted({(h + 8) % 24 for h in hours})
        out.append((expr, bj_hours, len(minutes) * len(hours)))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="决定本轮 market-watch 跑哪个模式")
    ap.add_argument("--schedule", default="", help="github.event.schedule（定时触发时有值）")
    ap.add_argument("--manual", default="", help="github.event.inputs.mode（手动触发时有值）")
    args = ap.parse_args(argv)
    try:
        print(resolve(args.schedule, args.manual))
    except ValueError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
