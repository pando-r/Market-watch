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
