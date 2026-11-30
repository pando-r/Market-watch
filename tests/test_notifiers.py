"""推送渠道单测。重点是「发不出去时要如实报失败」，而不是假装成功。"""

from __future__ import annotations

import sys

import pytest

from marketwatch.notifiers.base import NotifierError
from marketwatch.notifiers.console import CollectNotifier, ConsoleNotifier
from marketwatch.notifiers.webhook import WebhookNotifier


class _NoneStream:
    """模拟 pythonw：sys.stdout 是 None。"""


def test_console_raises_when_stdout_is_none(monkeypatch):
    """pythonw 下没有控制台 —— 必须如实报失败，不能假装发成功。

    这是真踩过的 bug：ConsoleNotifier 直接调 sys.stdout.write，
    抛 AttributeError 穿透 dispatch，整个计划任务以退出码 2 结束、一封都没发。
    """
    monkeypatch.setattr(sys, "stdout", None)
    with pytest.raises(NotifierError, match="控制台"):
        ConsoleNotifier().send("标题", "正文")


def test_console_works_normally(capsys):
    ConsoleNotifier().send("标题", "正文")
    captured = capsys.readouterr()
    assert "标题" in captured.out
    assert "正文" in captured.out


def test_collect_notifier_records():
    c = CollectNotifier()
    c.send("t", "b")
    assert c.sent == [("t", "b")]


# ---------------------------------------------------------------- webhook payload

def test_wecom_payload_shape():
    n = WebhookNotifier(url="https://example.com/hook", kind="wecom")
    payload, headers = n._payload("标题", "正文")
    assert b"msgtype" in payload
    assert "application/json" in headers["Content-Type"]


def test_feishu_payload_shape():
    n = WebhookNotifier(url="https://example.com/hook", kind="feishu")
    payload, _ = n._payload("标题", "正文")
    assert b"msg_type" in payload


def test_generic_payload_shape():
    n = WebhookNotifier(url="https://example.com/hook", kind="generic")
    payload, _ = n._payload("标题", "正文")
    assert b"subject" in payload and b"body" in payload


def test_unknown_kind_raises():
    n = WebhookNotifier(url="https://example.com/hook", kind="telegram2")
    with pytest.raises(NotifierError, match="未知的 webhook kind"):
        n._payload("t", "b")


def test_telegram_builds_url_from_token():
    n = WebhookNotifier(kind="telegram", token="abc123", chat_id="42")
    assert "api.telegram.org/botabc123" in n.url


def test_webhook_requires_url():
    with pytest.raises(NotifierError):
        WebhookNotifier(kind="wecom")


def test_long_body_is_truncated():
    n = WebhookNotifier(url="https://example.com/hook", kind="slack")
    payload, _ = n._payload("标题", "x" * 9000)
    assert len(payload) < 9000
    assert b"\xe6\x88\xaa\xe6\x96\xad" in payload  # 「截断」


# ---------------------------------------------------------------- check 的容错


def test_check_tolerates_broken_notifiers(tmp_path, monkeypatch):
    """`mw check` 不发消息，推送渠道配错不该拦住体检。

    真实场景：用户刚 setx 设好密码，但当前这个 shell 还没继承到环境变量，
    于是 build_notifiers 抛 ConfigError。旧行为是整个 check 直接失败，
    连行情和规则都不给看 —— 体检的意义就没了。
    """
    from marketwatch.config import parse_config
    from marketwatch.engine import Watcher
    from marketwatch.models import Quote

    cfg = parse_config(
        {
            "watch": [{"secid": "1.588050", "name": "测试ETF"}],
            "notifiers": [{"type": "smtp", "host": "smtp.qq.com", "user": "a@b.c",
                           "password": "", "to": "a@b.c"}],
            "news": {"enabled": False},
        },
        path=tmp_path / "config.yaml",
    )
    w = Watcher(cfg, state_path=tmp_path / "state.json", dry=True, tolerant_notifiers=True)
    assert w.notifiers == []
    assert "smtp" in w.notifier_error

    class FakeChain:
        names = ("fake",)

        def fetch(self, secid):
            from datetime import datetime
            from zoneinfo import ZoneInfo

            now = datetime.now(ZoneInfo("Asia/Shanghai"))
            return Quote(code="588050", name="测试ETF", price=1.1, prev=1.0, ts=now)

        def dead_sources(self):
            return set()

    w.quote_chain = FakeChain()
    assert w.check() == 0  # 照常输出行情与规则


def test_run_still_hard_fails_on_broken_notifiers(tmp_path):
    """但真正要发消息时不能宽容 —— 否则用户以为配好了。"""
    from marketwatch.config import ConfigError, parse_config
    from marketwatch.engine import Watcher

    cfg = parse_config(
        {
            "watch": [{"secid": "1.588050"}],
            "notifiers": [{"type": "smtp", "host": "smtp.qq.com", "user": "a@b.c",
                           "password": "", "to": "a@b.c"}],
            "news": {"enabled": False},
        },
        path=tmp_path / "config.yaml",
    )
    with pytest.raises(ConfigError):
        Watcher(cfg, state_path=tmp_path / "state.json", dry=True)
