"""规则单测：纯函数，不需要网络，也不碰状态文件。"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from marketwatch.models import Quote
from marketwatch.rules import EtfDriftRule, LevelBreakRule, RuleContext
from marketwatch.rules.pct_move import PctMoveRule

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 11, 30, 14, 25, tzinfo=TZ)


def ctx(quote: Quote, index=None, flags=None) -> RuleContext:
    return RuleContext(quote=quote, now=NOW, index_quote=index, flags=flags if flags is not None else {})


# ---------------------------------------------------------------- pct_move


def test_pct_below_threshold_is_silent(q_factory):
    # 前收 1.0 → 现价 1.02 是 +2.0%，低于 2.5% 的门槛
    assert PctMoveRule().evaluate(ctx(q_factory(1.02, 1.0))) == []


def test_pct_buckets_single_alert(q_factory):
    alerts = PctMoveRule(alert=2.5, urgent=5.0, bucket=3.0).evaluate(ctx(q_factory(1.032, 1.0)))
    assert len(alerts) == 1
    assert alerts[0].key == "pct_move>3"
    assert alerts[0].level == "warn"


def test_pct_bucket_does_not_spray_multiple_levels(q_factory):
    """涨 9.5% 只应该出一条 pct_move>9，而不是 3/6/9 三条。"""
    alerts = PctMoveRule(bucket=3.0).evaluate(ctx(q_factory(1.095, 1.0)))
    assert [a.key for a in alerts] == ["pct_move>9"]
    assert alerts[0].level == "urgent"


def test_pct_down_direction(q_factory):
    alerts = PctMoveRule().evaluate(ctx(q_factory(0.94, 1.0)))
    assert alerts[0].key == "pct_move<6"
    assert alerts[0].level == "urgent"


def test_pct_rule_can_be_disabled(q_factory):
    assert PctMoveRule(enabled=False).evaluate(ctx(q_factory(1.095, 1.0))) == []


# ---------------------------------------------------------------- etf_drift


def test_drift_needs_index(q_factory):
    assert EtfDriftRule().evaluate(ctx(q_factory(1.05, 1.0))) == []


def test_drift_premium_expansion(q_factory):
    etf = q_factory(1.05, 1.0)        # +5.0%
    index = q_factory(102.0, 100.0, code="000688", name="科创50")  # +2.0%
    alerts = EtfDriftRule(threshold=1.5).evaluate(ctx(etf, index))
    assert len(alerts) == 1
    assert alerts[0].key == "etf_drift>=3"
    assert "溢价扩张" in alerts[0].title


def test_drift_convergence(q_factory):
    etf = q_factory(1.01, 1.0)         # +1.0%
    index = q_factory(105.0, 100.0, code="000688")  # +5.0%
    alerts = EtfDriftRule(threshold=1.5).evaluate(ctx(etf, index))
    assert alerts[0].key == "etf_drift<=4"
    assert "折价" in alerts[0].title


def test_drift_offset_inside_threshold_is_silent(q_factory):
    etf = q_factory(1.03, 1.0)          # +3%
    index = q_factory(102.0, 100.0)     # +2% → 偏离 1pct < 1.5
    assert EtfDriftRule(threshold=1.5).evaluate(ctx(etf, index)) == []


# ---------------------------------------------------------------- level_break


def test_level_not_reported_without_seed(q_factory):
    rule = LevelBreakRule(levels=[1.45])
    c = ctx(q_factory(1.50, 1.40))
    assert [a.key for a in rule.evaluate(c)] == ["level_break:up1.45"]


def test_seed_suppresses_alert_when_already_above(q_factory):
    """昨收 1.50 已在 1.45 上方，开盘就不该报「站上 1.45」。"""
    rule = LevelBreakRule(levels=[1.45])
    c = ctx(q_factory(1.52, 1.50))
    rule.seed(c)
    assert rule.evaluate(c) == []


def test_seed_still_reports_real_breakout(q_factory):
    rule = LevelBreakRule(levels=[1.45])
    c = ctx(q_factory(1.46, 1.40))  # 从下方突破
    rule.seed(c)
    assert [a.key for a in rule.evaluate(c)] == ["level_break:up1.45"]


def test_level_break_down_is_urgent_and_carries_flag(q_factory):
    rule = LevelBreakRule(levels=[1.30])
    c = ctx(q_factory(1.28, 1.40))
    rule.seed(c)
    alerts = rule.evaluate(c)
    assert alerts[0].level == "urgent"
    assert alerts[0].flag_key == "dn1.3"


def test_level_equal_is_ambiguous(q_factory):
    """正好等于关键位时方向不明，两边都不报。"""
    rule = LevelBreakRule(levels=[1.45])
    assert rule.evaluate(ctx(q_factory(1.45, 1.40))) == []


@pytest.mark.parametrize("level,price,prev,expected", [
    (1.30, 1.35, 1.31, None),                     # 昨收就在上方，不该报
    (1.30, 1.25, 1.35, "level_break:dn1.3"),      # 昨收在上方、现价跌破，真破位
])
def test_parametrized_levels(q_factory, level, price, prev, expected):
    rule = LevelBreakRule(levels=[level])
    c = ctx(q_factory(price, prev))
    rule.seed(c)
    got = [a.key for a in rule.evaluate(c)]
    assert got == ([expected] if expected else [])
