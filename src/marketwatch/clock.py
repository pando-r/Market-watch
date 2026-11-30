"""时间与交易时段。

全项目统一用带时区的 datetime：开源后用户会遍布各时区，
裸 datetime 迟早会在 CI（UTC）里把「现在是几点」算错。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from datetime import time as dtime
from zoneinfo import ZoneInfo

PHASE_PRE = "pre"
PHASE_OPEN = "open"
PHASE_LUNCH = "lunch"
PHASE_CLOSED = "closed"


def now(tz_name: str) -> datetime:
    return datetime.now(ZoneInfo(tz_name))


def parse_ts(raw: str, tz_name: str) -> datetime | None:
    """把上游的裸时间串补上时区。上游基本都是交易所本地时间。"""
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=ZoneInfo(tz_name))
        except ValueError:
            continue
    return None


def _parse_range(text: str) -> tuple[dtime, dtime]:
    """"09:30-11:30" -> (time(9,30), time(11,30))"""
    left, _, right = str(text).partition("-")
    h1, m1 = (int(x) for x in left.strip().split(":"))
    h2, m2 = (int(x) for x in right.strip().split(":"))
    return dtime(h1, m1), dtime(h2, m2)


def parse_ranges(items: list[str]) -> list[tuple[dtime, dtime]]:
    return [_parse_range(x) for x in items]


def trading_phase(
    when: datetime,
    sessions: list[tuple[dtime, dtime]],
    premarket: tuple[dtime, dtime] | None = None,
) -> str:
    """返回 pre / open / lunch / closed。

    周末一律 closed。节假日这里判断不了（需要交易日历），
    由「行情时间戳是不是今天」兜底 —— 见 engine。
    """
    if when.weekday() >= 5:
        return PHASE_CLOSED
    t = when.time()
    for start, end in sessions:
        if start <= t <= end:
            return PHASE_OPEN
    if premarket and premarket[0] <= t < premarket[1]:
        return PHASE_PRE
    # 落在两段交易时段之间的午休
    if len(sessions) >= 2 and sessions[0][1] < t < sessions[-1][0]:
        return PHASE_LUNCH
    return PHASE_CLOSED


def next_day_probe(tz_name: str) -> date:
    return (now(tz_name) + timedelta(days=1)).date()
