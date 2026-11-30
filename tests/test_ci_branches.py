"""CI 的触发分支必须覆盖仓库真实默认分支。

真踩过的坑：仓库默认分支是 master，而 ci.yml 只写 `branches: [main]`，
push 完 Actions 一片安静 —— 看起来像「CI 通过了」，其实一次都没跑。
"""

import pathlib

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"


@pytest.fixture(scope="module")
def ci_on() -> dict:
    data = yaml.safe_load(CI.read_text(encoding="utf-8"))
    # YAML 会把裸 on 解析成布尔 True，两种键都兼容
    return data.get(True) or data.get("on") or {}


def test_ci_triggers_on_both_default_branch_names(ci_on):
    """`git init` 的默认分支名在不同机器上可能是 master 或 main。
    只写死一个，另一条路线的 push 就永远不会触发 CI。"""
    branches = ci_on.get("push", {}).get("branches", [])
    assert branches, "push 没配 branches，等于所有分支都跑（也可以，但要有意为之）"
    assert "master" in branches, f"push 分支里缺 master：{branches}"
    assert "main" in branches, f"push 分支里缺 main：{branches}"


def test_ci_runs_on_pull_requests(ci_on):
    assert "pull_request" in ci_on, "PR 上不跑 CI，等于没有门禁"


def test_ci_has_manual_trigger(ci_on):
    assert "workflow_dispatch" in ci_on, "加个手动触发，方便排查"


def test_watch_workflow_has_no_branch_filter():
    """定时任务不能限定分支：它只从默认分支读取，写死分支名容易失效。"""
    data = yaml.safe_load((ROOT / ".github" / "workflows" / "watch.yml").read_text(encoding="utf-8"))
    on = data.get(True) or data.get("on") or {}
    assert "push" not in on, "定时任务不需要 push 触发"
    assert "schedule" in on
