"""sync_run.py 的单测 + 「本地计划任务必须走同步包装器」的结构断言。

后者是防回归的重点：一旦有人把计划任务改回直接 `-m marketwatch`，
本地和云端就又各自维护一份 state，重复发信会悄悄复活，且不会有任何报错。
"""

from __future__ import annotations

import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
INSTALL_PS1 = ROOT / "scripts" / "install_windows_tasks.ps1"


def _mod():
    spec = importlib.util.spec_from_file_location(
        "sync_run", ROOT / "scripts" / "sync_run.py"
    )
    m = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(m)
    return m


def test_dry_run_skips_sync():
    m = _mod()
    assert m._should_sync(["run"]) is True
    assert m._should_sync(["run", "--dry-run"]) is False
    assert m._should_sync(["--dry-run", "run"]) is False


def test_config_path_from_args(tmp_path):
    m = _mod()
    got = m._config_path(["run", "-c", str(tmp_path / "x.yaml")])
    assert got == (tmp_path / "x.yaml").absolute()
    got2 = m._config_path(["--config", str(tmp_path / "y.yaml"), "run"])
    assert got2 == (tmp_path / "y.yaml").absolute()


def test_config_path_defaults_to_cwd(monkeypatch, tmp_path):
    m = _mod()
    monkeypatch.chdir(tmp_path)
    assert m._config_path(["run"]) == (tmp_path / "config.yaml").absolute()


def test_scheduled_tasks_go_through_sync_run():
    """计划任务的动作必须是 sync_run.py，不是裸 -m marketwatch。

    裸跑的话：本地发一封、云端再发一封，冷却和 max_mails_per_day 各算各的。
    """
    text = INSTALL_PS1.read_text(encoding="utf-8-sig")
    # 只看真正拼任务动作的那一行，注释里出现 "-m marketwatch" 不算数
    action = [ln for ln in text.splitlines() if ln.strip().startswith("$tr =")]
    assert len(action) == 1, "找不到拼任务动作的 $tr 行"
    assert "sync_run" in action[0] or "$wrapper" in action[0], (
        "计划任务的动作没走 sync_run.py，本地会和云端各发一遍"
    )
    assert "-m marketwatch" not in action[0]
