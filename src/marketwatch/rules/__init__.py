"""规则注册表 + 从配置构建规则实例。"""

from __future__ import annotations

from ..config import Config, ConfigError
from .base import LEVEL_URGENT, LEVEL_WARN, Rule, RuleContext, namespace
from .etf_drift import EtfDriftRule
from .level_break import LevelBreakRule
from .pct_move import PctMoveRule

RULE_TYPES = {
    "pct_move": PctMoveRule,
    "etf_drift": EtfDriftRule,
    "level_break": LevelBreakRule,
}

__all__ = [
    "LEVEL_URGENT",
    "LEVEL_WARN",
    "RULE_TYPES",
    "EtfDriftRule",
    "LevelBreakRule",
    "PctMoveRule",
    "Rule",
    "RuleContext",
    "build_rules",
    "namespace",
]


def build_rules(cfg: Config) -> list[Rule]:
    """按配置实例化规则。未在 rules 段出现的规则走各自默认参数并启用。"""
    rules: list[Rule] = []
    for name, cls in RULE_TYPES.items():
        params = dict(cfg.rule_cfg(name))
        if params.get("enabled") is False:
            continue
        params.pop("enabled", None)
        try:
            rules.append(cls(**params))
        except TypeError as exc:
            raise ConfigError(f"rules.{name} 有未知参数：{exc}") from exc
    return rules
