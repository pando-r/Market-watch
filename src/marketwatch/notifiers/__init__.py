"""推送渠道注册表 + 从配置构建。

配置示例：
    notifiers:
      - type: console
      - type: webhook
        kind: wecom
        url: ${MW_WECOM_WEBHOOK}
      - type: smtp
        host: smtp.qq.com
        port: 465
        user: you@qq.com
        password: ${MW_SMTP_PASSWORD}
        to: you@qq.com
"""

from __future__ import annotations

from ..config import Config, ConfigError
from .base import Notifier, NotifierError
from .console import CollectNotifier, ConsoleNotifier
from .smtp import SmtpNotifier
from .webhook import WebhookNotifier

NOTIFIER_TYPES = {
    "console": ConsoleNotifier,
    "smtp": SmtpNotifier,
    "webhook": WebhookNotifier,
}

__all__ = [
    "NOTIFIER_TYPES",
    "CollectNotifier",
    "ConsoleNotifier",
    "Notifier",
    "NotifierError",
    "SmtpNotifier",
    "WebhookNotifier",
    "build_notifiers",
]


def build_notifiers(cfg: Config) -> list[Notifier]:
    out: list[Notifier] = []
    for i, item in enumerate(cfg.notifiers):
        params = dict(item)
        kind = str(params.pop("type"))
        factory = NOTIFIER_TYPES.get(kind)
        if factory is None:
            raise ConfigError(
                f"notifiers[{i}] 的 type={kind!r} 不认识，可选：{', '.join(sorted(NOTIFIER_TYPES))}"
            )
        try:
            out.append(factory(**params))
        except TypeError as exc:
            raise ConfigError(f"notifiers[{i}]（{kind}）参数不对：{exc}") from exc
        except NotifierError as exc:
            raise ConfigError(f"notifiers[{i}]（{kind}）配置不完整：{exc}") from exc
    if not out:
        raise ConfigError("至少要配一个 notifier，例如 notifiers: [{type: console}]")
    return out
