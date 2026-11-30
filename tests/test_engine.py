"""引擎/状态单测：用假数据源，验证限流、跨日重置、每日上限这些「防吵」机制。"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from marketwatch.config import parse_config
from marketwatch.engine import ScopedFlags, Watcher
from marketwatch.models import Quote
from marketwatch.state import State

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 11, 30, 14, 25, tzinfo=TZ)


def quote(price, prev, ts=NOW, code="588050") -> Quote:
    return Quote(
        code=code, name="测试ETF", price=price, prev=prev,
        open=prev, high=max(price, prev), low=min(price, prev),
        amount=8e8, ts=ts,
    )


class FakeChain:
    """按 secid 返回预设行情，模拟数据源。"""

    def __init__(self, mapping):
        self.mapping = mapping
        self.names = ["fake"]

    def fetch(self, secid):
        q = self.mapping[secid]
        return q

    def dead_sources(self):
        return set()


BASE_CFG = {
    "watch": [{"secid": "1.588050", "name": "测试ETF", "benchmark": "1.000688",
               "shares": 500, "cost": 1.411}],
    "rules": {"pct_move": {"alert": 2.5, "urgent": 5.0, "bucket": 3.0},
              "level_break": {"levels": [1.30, 1.45]}},
    "limits": {"cooldown_minutes": 60, "max_mails_per_day": 10},
    "notifiers": [{"type": "console"}],
    "news": {"enabled": False},
}


def build(tmp_path: Path, quotes, config=None, now=NOW) -> Watcher:
    cfg = parse_config(config or BASE_CFG, path=tmp_path / "config.yaml")
    w = Watcher(cfg, state_path=tmp_path / "state.json", dry=True, now=now)
    w.quote_chain = FakeChain(quotes)
    return w


# ---------------------------------------------------------------- ScopedFlags

def test_scoped_flags_prefix():
    store = {}
    f = ScopedFlags(store, "1.588050")
    f["up1.45"] = True
    assert store == {"1.588050:up1.45": True}
    assert f.get("up1.45") is True
    assert "up1.45" in f


def test_scoped_flags_isolated_between_targets():
    store = {}
    a, b = ScopedFlags(store, "A"), ScopedFlags(store, "B")
    a["dn1.30"] = True
    assert b.get("dn1.30") is None


# ---------------------------------------------------------------- 冷却

def test_cooldown_filters_recent_alert(tmp_path):
    # 1.40 → 1.46 = +4.29%，落在 pct_move>3 这一档
    w = build(tmp_path, {"1.588050": quote(1.46, 1.40), "1.000688": quote(1400, 1346)})
    w.state.alert_sent_at["1.588050:pct_move>3"] = (NOW - timedelta(minutes=10)).isoformat()
    reports, _ = w.collect()
    w.evaluate(reports)

    keys = [a.key for a in reports[0].alerts]
    assert "1.588050:pct_move>3" not in keys
    assert "1.588050:level_break:up1.45" in keys  # 别的告警不受影响


def test_cooldown_expires(tmp_path):
    w = build(tmp_path, {"1.588050": quote(1.46, 1.40), "1.000688": quote(1400, 1346)})
    w.state.alert_sent_at["1.588050:pct_move>3"] = (NOW - timedelta(minutes=61)).isoformat()
    reports, _ = w.collect()
    w.evaluate(reports)
    assert "1.588050:pct_move>3" in [a.key for a in reports[0].alerts]


# ---------------------------------------------------------------- 播种 / 非当日

def test_level_seeding_prevents_opening_spam(tmp_path):
    """昨收 1.50 本来就在 1.45 上方，全天都不该报「站上 1.45」。"""
    w = build(tmp_path, {"1.588050": quote(1.52, 1.50), "1.000688": quote(1400, 1346)})
    reports, _ = w.collect()
    w.evaluate(reports)
    assert all("up1.45" not in a.key for a in reports[0].alerts)
    assert w.state.level_flags["1.588050:up1.45"] is True


def test_stale_quote_skips_rules(tmp_path):
    """周末/节假日拉到上一交易日的数据，绝不能按那个涨跌幅发告警。"""
    stale = datetime(2026, 11, 27, 15, 0, tzinfo=TZ)
    w = build(tmp_path, {"1.588050": quote(1.60, 1.35, ts=stale),
                         "1.000688": quote(1400, 1346, ts=stale)})
    reports, fresh = w.collect()
    assert fresh is False
    w.evaluate(reports)
    assert reports[0].alerts == []


def test_multi_target_alerts_do_not_suppress_each_other(tmp_path):
    cfg = dict(BASE_CFG)
    cfg["watch"] = [
        {"secid": "1.588050", "name": "A", "benchmark": ""},
        {"secid": "1.588200", "name": "B", "benchmark": ""},
    ]
    cfg["rules"] = {"pct_move": {"alert": 2.5}, "level_break": {"levels": []}}
    w = build(tmp_path, {"1.588050": quote(1.05, 1.0), "1.588200": quote(1.05, 1.0, code="588200")},
              config=cfg)
    reports, _ = w.collect()
    w.evaluate(reports)
    keys = [a.key for r in reports for a in r.alerts]
    assert "1.588050:pct_move>3" in keys
    assert "1.588200:pct_move>3" in keys


# ---------------------------------------------------------------- 每日上限 / 跨日

def test_daily_cap_blocks_sending(tmp_path):
    cfg = dict(BASE_CFG)
    cfg["limits"] = {"cooldown_minutes": 0, "max_mails_per_day": 1}
    w = build(tmp_path, {"1.588050": quote(1.50, 1.411), "1.000688": quote(1400, 1346)}, config=cfg)
    w.state.date = NOW.date().isoformat()
    w.state.mail_count = 1
    assert w.run("run") == 0
    assert w.state.mail_count == 1


def test_state_reset_on_new_day_keeps_seen_news():
    s = State({"date": "2026-11-29", "mail_count": 7, "seen_news": ["旧消息指纹"],
               "alert_sent_at": {"k": "2026-11-29T10:00:00"}, "level_flags": {"a": True}})
    assert s.reset_for(datetime(2026, 11, 30).date()) is True
    assert s.mail_count == 0
    assert s.alert_sent_at == {}
    assert s.level_flags == {}
    assert s.seen_news == ["旧消息指纹"]


def test_state_roundtrip(tmp_path):
    path = tmp_path / "state.json"
    s = State({"date": "2026-11-30", "mail_count": 3, "alert_sent_at": {"a": "b"}})
    s.save(path)
    loaded = State.load(path)
    assert loaded.mail_count == 3
    assert loaded.alert_sent_at == {"a": "b"}


def test_corrupt_state_file_recovers(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{ 这不是 json", encoding="utf-8")
    assert State.load(path).mail_count == 0


# ---------------------------------------------------------------- 推送成功才落状态

def test_state_updated_after_successful_send(tmp_path):
    w = build(tmp_path, {"1.588050": quote(1.46, 1.40), "1.000688": quote(1400, 1346)})
    w.dry = False

    class OK:
        name = "ok"

        def send(self, subject, body):
            self.subject = subject

    w.notifiers = [OK()]
    assert w.run("run") == 0
    assert w.state.mail_count == 1
    assert "1.588050:pct_move>3" in w.state.alert_sent_at
    assert w.state.level_flags.get("1.588050:up1.45") is True


def test_state_not_updated_when_all_notifiers_fail(tmp_path):
    from marketwatch.notifiers import NotifierError

    w = build(tmp_path, {"1.588050": quote(1.50, 1.411), "1.000688": quote(1400, 1346)})
    w.dry = False

    class Bad:
        name = "bad"

        def send(self, subject, body):
            raise NotifierError("通道炸了")

    w.notifiers = [Bad()]
    assert w.run("run") == 1
    assert w.state.mail_count == 0
