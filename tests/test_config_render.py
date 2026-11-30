"""配置与渲染单测。重点是「配错了要报清楚的错」，而不是崩一个 KeyError。"""

from __future__ import annotations

import pytest

from marketwatch.config import ConfigError, parse_config
from marketwatch.models import Alert, Quote
from marketwatch.render import TargetReport, compose, render_preview

BASE = {
    "watch": [{"secid": "1.588050", "name": "科创50ETF工银", "shares": 500, "cost": 1.411,
               "benchmark": "1.000688"}],
    "notifiers": [{"type": "console"}],
}


def test_minimal_config_ok():
    cfg = parse_config(BASE)
    assert cfg.targets[0].secid == "1.588050"
    assert cfg.market.tz == "Asia/Shanghai"
    assert cfg.limits.cooldown_minutes == 60
    assert cfg.quote_providers == ["eastmoney", "sina"]


def test_missing_watch_raises():
    with pytest.raises(ConfigError, match="至少"):
        parse_config({"notifiers": [{"type": "console"}]})


def test_watch_missing_secid_raises():
    with pytest.raises(ConfigError, match="secid"):
        parse_config({"watch": [{"name": "x"}], "notifiers": [{"type": "console"}]})


def test_bad_session_format_raises():
    with pytest.raises(ConfigError, match="sessions"):
        parse_config({**BASE, "market": {"sessions": ["9点半到11点半"]}})


def test_rule_disabled_by_false():
    cfg = parse_config({**BASE, "rules": {"pct_move": False}})
    assert cfg.rule_cfg("pct_move") == {"enabled": False}


def test_env_expansion(monkeypatch):
    monkeypatch.setenv("MW_TEST_URL", "https://example.com/hook")
    from marketwatch.config import _expand_env

    assert _expand_env({"url": "${MW_TEST_URL}"})["url"] == "https://example.com/hook"


def test_env_expansion_default(monkeypatch):
    monkeypatch.delenv("MW_MISSING", raising=False)
    from marketwatch.config import _expand_env

    assert _expand_env("${MW_MISSING:兜底}") == "兜底"


def test_env_expansion_missing_raises(monkeypatch):
    monkeypatch.delenv("MW_MISSING", raising=False)
    from marketwatch.config import _expand_env

    with pytest.raises(ConfigError, match="MW_MISSING"):
        _expand_env("${MW_MISSING}")


# ---------------------------------------------------------------- 渲染


def q(price, prev, code="588050", name="科创50ETF工银", amount=8e8, ts=None):
    return Quote(code=code, name=name, price=price, prev=prev, open=prev,
                 high=max(price, prev), low=min(price, prev), amount=amount, ts=ts)


def report(alerts=None, index=None) -> TargetReport:
    cfg = parse_config(BASE)
    return TargetReport(target=cfg.targets[0], quote=q(1.455, 1.411), index_quote=index,
                        alerts=alerts or [])


def test_subject_uses_first_alert():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    now = datetime(2026, 11, 30, 14, 25, tzinfo=ZoneInfo("Asia/Shanghai"))
    subject, body = compose([report([Alert(key="k", title="涨 +3.12%")])], news=[], mode="run",
                            phase="open", now=now, fresh=True)
    assert "涨 +3.12%" in subject
    assert "科创50ETF工银" in subject
    assert "浮动" in body
    assert "不是投资建议" in body


def test_urgent_subject_has_badge():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    now = datetime(2026, 11, 30, 14, 25, tzinfo=ZoneInfo("Asia/Shanghai"))
    subject, _ = compose([report([Alert(key="k", level="urgent", title="跌 -6.02%")])],
                         news=[], mode="run", phase="open", now=now, fresh=True)
    assert subject.startswith("⚠")


def test_preview_mentions_rules():
    text = render_preview(report([Alert(key="pct_move>3", title="涨 +3.12%")]))
    assert "命中规则" in text
    assert "pct_move>3" in text
