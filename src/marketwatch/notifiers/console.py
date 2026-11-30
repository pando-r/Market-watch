"""控制台推送：`mw check` 和本地调试的默认渠道，零配置。

注意 pythonw.exe：它没有控制台，sys.stdout 是 None。
这时必须优雅退化（什么都不做 + 一条 debug 日志），
不能抛 AttributeError —— 那会让整轮盯盘在计划任务里以「退出码 2、没发出去」结束。
"""

from __future__ import annotations

import logging
import sys

from .base import NotifierError

log = logging.getLogger("marketwatch")


def _safe_stream():
    """返回一个能写的流；pythonw 下 stdout 可能是 None 或不可写。"""
    stream = sys.stdout
    if stream is None:
        return None
    write = getattr(stream, "write", None)
    return stream if callable(write) else None


class ConsoleNotifier:
    name = "console"

    def send(self, subject: str, body: str) -> None:
        stream = _safe_stream()
        if stream is None:
            # 明确报失败，而不是假装成功。
            # 计划任务里只配了 console 又没控制台 = 配置错误，用户应当看到
            # 「所有推送渠道都失败了」，而不是以为消息发出去了。
            raise NotifierError("没有可用的控制台（pythonw 下 stdout 为 None）")
        line = "=" * 60
        try:
            stream.write(f"\n{line}\n{subject}\n{line}\n{body}\n{line}\n")
            stream.flush()
        except (AttributeError, OSError, ValueError) as exc:
            raise NotifierError(f"控制台输出失败：{exc}") from exc


class CollectNotifier:
    """测试/预览用：只收集不发送，方便断言。"""

    name = "collect"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, subject: str, body: str) -> None:
        self.sent.append((subject, body))
