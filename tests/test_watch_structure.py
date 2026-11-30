"""workflow 的结构性断言：步骤依赖顺序、secrets 声明、跳过逻辑。

「依赖了一个还没跑的 step」是 GitHub Actions 里最阴的 bug：
表达式求值出空串，step 被静默跳过，整个 job 显示绿色，但什么都没做。
这类问题只能靠结构检查挡住 —— 本地跑不起来 workflow。
"""

from __future__ import annotations

import pathlib
import re

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
WATCH = ROOT / ".github" / "workflows" / "watch.yml"


@pytest.fixture(scope="module")
def watch_yaml() -> dict:
    return yaml.safe_load(WATCH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def steps(watch_yaml) -> list[dict]:
    return watch_yaml["jobs"]["watch"]["steps"]


def _step_key(step: dict) -> str:
    return step.get("name") or step.get("uses") or "?"


def _refs(text: str) -> set[str]:
    """找出表达式里引用的 step id：steps.<id>.outputs"""
    return set(re.findall(r"steps\.([A-Za-z_][\w-]*)\.outputs", text))


def _step_text(step: dict) -> str:
    """把一个 step 的所有字符串值拼起来，方便搜表达式。"""
    out = []
    for k, v in step.items():
        out.append(f"{k}: {v}")
    return "\n".join(out)


def test_steps_referenced_before_defined(steps):
    """任何 step 引用的 steps.<id> 必须已经在它之前定义过。

    真踩过：把 `if: steps.preflight.outputs.ready` 加到了 Install 上，
    而 Install 排在 Preflight 前面 —— 表达式求值为空，Install 永远被跳过，
    pip install 不做，后面 mw 命令直接不存在。
    """
    defined: set[str] = set()
    problems: list[str] = []
    for step in steps:
        for ref in _refs(_step_text(step)):
            if ref not in defined:
                problems.append(f"step「{_step_key(step)}」引用了尚未定义的 steps.{ref}")
        if "id" in step:
            defined.add(step["id"])
    assert not problems, "\n".join(problems)


def test_preflight_is_first_meaningful_step(steps):
    """preflight 必须早于所有依赖它的步骤。

    它前面只允许有 checkout / setup-python 这类不需要配置的动作。
    """
    names = [_step_key(s) for s in steps]
    idx = names.index("Preflight")
    allowed_before = {"actions/checkout@v4", "actions/setup-python@v5"}
    for name in names[:idx]:
        assert name in allowed_before, f"Preflight 之前不该有「{name}」"


def test_all_secrets_used_are_declared_in_preflight(steps):
    """preflight 要检查每个被用到的 secret，否则「缺配置」判断会漏项。"""
    text = WATCH.read_text(encoding="utf-8")
    used = set(re.findall(r"secrets\.([A-Z_][A-Z0-9_]*)", text))

    preflight = next(s for s in steps if _step_key(s) == "Preflight")
    checked = set(re.findall(r"secrets\.([A-Z_][A-Z0-9_]*)", str(preflight.get("env", {}))))
    # config.ci.yaml 是 secret 的替代路径，Preflight 里用文件判断覆盖了它
    missing = used - checked - {"MW_CONFIG_YAML"}
    assert not missing, f"这些 secret 没被 preflight 检查：{missing}"
    assert "MW_CONFIG_YAML" in checked  # 它靠 config.ci.yaml 兜底，但也得有变量


def test_skipping_does_not_fail_the_job(steps):
    """未配置时必须是「跳过」而不是「失败」。

    一天 28 封失败邮件的结果是用户把仓库通知整个关掉，
    那时候真失败（取数挂了、授权码过期）也会一起被忽略。
    """
    preflight = next(s for s in steps if _step_key(s) == "Preflight")
    script = str(preflight.get("run", ""))
    assert "ready=false" in script
    assert "exit 1" not in script, "preflight 缺配置时不该 exit 1"
    assert "::warning::" in script, "至少要留一条 warning，别完全静默"


def test_run_step_does_not_mask_failure_forever(steps):
    """Run 用 continue-on-error 是为了让 Save state 跑完，
    但之后必须有一步把失败暴露出来，否则 job 永远绿。"""
    run_step = next(s for s in steps if _step_key(s) == "Run")
    assert run_step.get("continue-on-error") is True
    assert any(_step_key(s) == "Fail if run failed" for s in steps)


def test_state_is_saved_even_when_run_fails(steps):
    save = next(s for s in steps if _step_key(s) == "Save state")
    cond = str(save.get("if", ""))
    assert "always()" in cond, "mw 失败时更要存 state（可能已更新一部分）"
