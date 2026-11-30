"""推送渠道接口。

开源项目里，**推送渠道做不好 = 用户根本跑不起来**。
所以这里的原则是：不强制任何付费/注册服务，SMTP 和通用 webhook 各一个就够起步，
企业微信/钉钉/飞书/Telegram 这些是「配个 URL 就能用」的附加项。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


class NotifierError(RuntimeError):
    """推送失败。"""


@runtime_checkable
class Notifier(Protocol):
    name: str

    def send(self, subject: str, body: str) -> None:
        """发送。成功返回 None，失败抛 NotifierError。"""
