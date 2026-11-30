"""workflow 的定时映射与额度核算。

这几条断言的价值：改 workflow 的 cron 时如果忘了改 resolve_mode.py
（或反过来），CI 会立刻红 —— 而不是等某天发现盘前简报没发。
"""

from __future__ import annotations

import importlib.util
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "watch.yml"


def _load_resolve_mode():
    spec = importlib.util.spec_from_file_location(
        "resolve_mode", ROOT / "scripts" / "resolve_mode.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def rm():
    return _load_resolve_mode()


def _crons() -> list[str]:
    return re.findall(r'cron:\s*"([^"]+)"', WORKFLOW.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 映射


def test_manual_mode_wins(rm):
    assert rm.resolve("25,35 1 * * 1-5", "summary") == "summary"


def test_schedule_maps_to_premarket_and_summary(rm):
    assert rm.resolve("5 1 * * 1-5") == "premarket"
    assert rm.resolve("10 7 * * 1-5") == "summary"


def test_other_schedules_default_to_run(rm):
    assert rm.resolve("25,35,45,55 1 * * 1-5") == "run"
    assert rm.resolve("0,10,20,30,40,50 5,6 * * 1-5") == "run"


def test_empty_inputs_default_to_run(rm):
    """workflow_dispatch 不传 mode 时不能返回空串 ——
    空串会让 `python -m marketwatch ""` 直接报错。"""
    assert rm.resolve("", "") == "run"


def test_unknown_manual_mode_raises(rm):
    with pytest.raises(ValueError, match="未知模式"):
        rm.resolve("", "reboot")


# ---------------------------------------------------------------- 与 workflow 对账


def test_all_special_schedules_exist_in_workflow(rm):
    """resolve_mode.py 里写死的 cron 必须在 workflow 的 schedule 里真实存在，
    否则那条映射就是死代码（对应的模式永远不会被触发）。"""
    crons = set(_crons())
    for expr in rm.SCHEDULE_MODES:
        assert expr in crons, f"workflow 里没有这条 cron：{expr}"


def test_cron_only_runs_on_weekdays(rm):
    for expr in _crons():
        fields = expr.split()
        assert len(fields) == 5, f"cron 字段数不对：{expr}"
        assert fields[4] == "1-5", f"应只在周一到周五跑：{expr}"


def test_cron_expands_to_trading_hours(rm):
    """所有 cron 的北京时间小时都必须落在 9~15 点之间。

    写错 8 小时（把 UTC 当北京时间）是这类 workflow 最常见的 bug：
    一切看起来正常，只是消息永远在半夜发。
    """
    for expr, bj_hours, _ in rm.schedule_counts(_crons()):
        for h in bj_hours:
            assert 9 <= h <= 15, f"{expr} 展开后北京 {h} 点不在 9~15 点交易时段"


def test_daily_run_count_matches_readme(rm):
    """每天轮数直接决定私有仓库的 Actions 分钟消耗，文档里写错了会误导人。"""
    total = sum(count for _, _, count in rm.schedule_counts(_crons()))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert total == 28, f"预期 28 轮/日，实际 {total}"
    assert str(total) in readme, f"README 里应写明每天 {total} 轮"
