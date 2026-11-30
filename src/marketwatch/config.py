"""配置加载与校验。

原则：
1. 缺字段就报清楚的错，不要靠 KeyError 猜。
2. 密钥支持 ${ENV_VAR} 展开 —— 开源项目的 config.yaml 会被贴进 issue，
   **绝不能**让用户把密码硬编码在会被 git 提交的文件里。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import time as dtime
from pathlib import Path
from typing import Any

import yaml

from . import clock


class ConfigError(ValueError):
    """配置有问题。错误信息要能直接告诉用户改哪一行。"""


# ${VAR} 或 ${VAR:默认值}
# 注意这里必须是 (?::...) 而不是 (?::-...)：
# 前者是「可选的冒号」，后者会被解析成「一个非捕获组，内容是 :-」，永远匹配不上。
_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::([^}]*))?\}")


def _expand_env(value: Any, missing: list[str] | None = None) -> Any:
    """递归展开 ${VAR} / ${VAR:default}。

    没默认值又没设置时：
    - missing is None  → 抛 ConfigError（默认，严格）
    - missing 是列表   → 记录变量名、当空串处理（`mw check` 用宽松模式，
                         因为它不发送消息，不该因为一个密码没设就啥都不给看）
    """
    if isinstance(value, dict):
        return {k: _expand_env(v, missing) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_env(v, missing) for v in value]
    if not isinstance(value, str) or "${" not in value:
        return value

    def repl(m: re.Match[str]) -> str:
        name, default = m.group(1), m.group(2)
        if name in os.environ:
            return os.environ[name]
        if default is not None:
            return default
        if missing is not None:
            if name not in missing:
                missing.append(name)
            return ""
        raise ConfigError(f"配置引用了环境变量 ${{{name}}}，但它没有设置")

    return _ENV_RE.sub(repl, value)


@dataclass
class Target:
    """一个盯盘标的。secid 规则：1=沪市，0=深市，如 1.588050。"""

    secid: str
    name: str = ""
    shares: int = 0
    cost: float = 0.0
    benchmark: str = ""
    peers: list[str] = field(default_factory=list)


@dataclass
class MarketCfg:
    tz: str = "Asia/Shanghai"
    sessions: list[tuple[dtime, dtime]] = field(default_factory=list)
    premarket: tuple[dtime, dtime] | None = None


@dataclass
class LimitsCfg:
    cooldown_minutes: int = 60
    news_cooldown_minutes: int = 60
    max_mails_per_day: int = 10


@dataclass
class NewsCfg:
    enabled: bool = True
    max_items: int = 8
    keywords: list[str] = field(default_factory=list)
    strong_keywords: list[str] = field(default_factory=list)
    # 命中任一项直接丢弃。用来压掉「央行」抓到欧洲央行这种跨市场噪音
    exclude_keywords: list[str] = field(default_factory=list)


@dataclass
class Config:
    enabled: bool = True
    market: MarketCfg = field(default_factory=MarketCfg)
    targets: list[Target] = field(default_factory=list)
    rules: dict[str, dict] = field(default_factory=dict)
    limits: LimitsCfg = field(default_factory=LimitsCfg)
    quote_providers: list[str] = field(default_factory=lambda: ["eastmoney", "sina"])
    news_providers: list[str] = field(default_factory=lambda: ["sina"])
    notifiers: list[dict] = field(default_factory=list)
    news: NewsCfg = field(default_factory=NewsCfg)
    path: Path | None = None
    # 宽松模式下被当作空串处理的环境变量名（`mw check` 用来提示用户）
    missing_env: list[str] = field(default_factory=list)

    def rule_cfg(self, name: str) -> dict:
        """某条规则的参数；未配置时返回空 dict（规则内部走默认值）。

        `rules.<name>: false` 表示显式关闭该规则。
        """
        raw = self.rules.get(name)
        if raw is False or raw == "off":
            return {"enabled": False}
        if raw is True or raw is None:
            return {}
        if not isinstance(raw, dict):
            raise ConfigError(f"rules.{name} 应该是字典或 false，实际是 {type(raw).__name__}")
        return raw


def load_config(path: str | Path, *, tolerant_env: bool = False) -> Config:
    """读配置。

    tolerant_env=True 时不因缺少环境变量而失败，而是把变量名记进
    Config.missing_env（`mw check` 用，它不发送消息）。
    """
    p = Path(path).expanduser()
    if not p.exists():
        raise ConfigError(f"找不到配置文件：{p}（可以先跑 `mw init` 生成一份）")
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML 解析失败：{exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("配置文件顶层应该是一个字典")
    missing: list[str] = []
    expanded = _expand_env(raw, missing if tolerant_env else None)
    cfg = parse_config(expanded, path=p)
    cfg.missing_env = missing
    return cfg


def parse_config(raw: dict, path: Path | None = None) -> Config:
    market_raw = raw.get("market") or {}
    market = MarketCfg(tz=str(market_raw.get("tz") or "Asia/Shanghai"))
    sessions_raw = market_raw.get("sessions") or ["09:30-11:30", "13:00-15:00"]
    try:
        market.sessions = clock.parse_ranges(sessions_raw)
        if market_raw.get("premarket"):
            market.premarket = clock.parse_ranges([market_raw["premarket"]])[0]
    except (ValueError, IndexError) as exc:
        raise ConfigError(f"market.sessions 格式应为 'HH:MM-HH:MM'：{exc}") from exc

    targets_raw = raw.get("watch") or raw.get("targets") or []
    if isinstance(targets_raw, dict):
        targets_raw = [targets_raw]
    if not targets_raw:
        raise ConfigError("至少要配置一个盯盘标的（watch: [...])")

    targets: list[Target] = []
    for i, item in enumerate(targets_raw):
        if not isinstance(item, dict) or not item.get("secid"):
            raise ConfigError(f"watch[{i}] 缺少 secid，例如 secid: '1.588050'")
        targets.append(
            Target(
                secid=str(item["secid"]),
                name=str(item.get("name") or ""),
                shares=int(item.get("shares") or 0),
                cost=float(item.get("cost") or 0.0),
                benchmark=str(item.get("benchmark") or ""),
                peers=[str(x) for x in (item.get("peers") or [])],
            )
        )

    limits_raw = raw.get("limits") or {}
    limits = LimitsCfg(
        cooldown_minutes=int(limits_raw.get("cooldown_minutes", 60)),
        news_cooldown_minutes=int(limits_raw.get("news_cooldown_minutes", 60)),
        max_mails_per_day=int(limits_raw.get("max_mails_per_day", 10)),
    )

    news_raw = raw.get("news") or {}
    news = NewsCfg(
        enabled=bool(news_raw.get("enabled", True)),
        max_items=int(news_raw.get("max_items", 8)),
        keywords=[str(x) for x in (news_raw.get("keywords") or [])],
        strong_keywords=[str(x) for x in (news_raw.get("strong_keywords") or [])],
        exclude_keywords=[str(x) for x in (news_raw.get("exclude_keywords") or [])],
    )

    providers_raw = raw.get("providers") or {}
    quote_providers = [str(x) for x in (providers_raw.get("quote") or ["eastmoney", "sina"])]
    news_providers = [str(x) for x in (providers_raw.get("news") or ["sina"])]

    notifiers_raw = raw.get("notifiers") or [{"type": "console"}]
    if isinstance(notifiers_raw, dict):
        notifiers_raw = [notifiers_raw]
    notifiers = []
    for i, item in enumerate(notifiers_raw):
        if not isinstance(item, dict) or not item.get("type"):
            raise ConfigError(f"notifiers[{i}] 缺少 type")
        notifiers.append(item)

    return Config(
        enabled=bool(raw.get("enabled", True)),
        market=market,
        targets=targets,
        rules=raw.get("rules") or {},
        limits=limits,
        quote_providers=quote_providers,
        news_providers=news_providers,
        notifiers=notifiers,
        news=news,
        path=path,
    )
