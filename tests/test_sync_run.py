"""sync_run.py 的单测 + 「本地计划任务必须走同步包装器」的结构断言。

后者是防回归的重点：一旦有人把计划任务改回直接 `-m marketwatch`，
本地和云端就又各自维护一份 state，重复发信会悄悄复活，且不会有任何报错。
"""

from __future__ import annotations

import importlib.util
import pathlib
import subprocess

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


def _sync_state():
    spec = importlib.util.spec_from_file_location(
        "sync_state", ROOT / "scripts" / "sync_state.py"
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


def test_sync_always_passes_repo(tmp_path, monkeypatch):
    """git 命令必须显式在仓库根执行。

    真踩过：Windows 计划任务用 pythonw 起来时 cwd 是 System32 之类，
    `git remote` 返回空，于是每轮 pull/push 都报「找不到合适的远端（现有：无）」，
    盯盘照常跑、状态同步静默失效 —— 日志里才有痕迹。
    """
    m = _mod()
    seen: list[list[str]] = []

    class FakeCompleted:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(cmd, **kwargs):
        seen.append(cmd)
        return FakeCompleted()

    monkeypatch.setattr(m.subprocess, "run", fake_run)
    assert m._sync("pull", tmp_path / "state.json", tmp_path / "config.yaml") is True
    assert seen, "没有调用同步脚本"
    assert "--repo" in seen[0], "同步脚本必须显式拿到仓库根"
    assert str(m.ROOT) in seen[0]


def test_repo_flag_makes_git_find_remote(tmp_path):
    """给了 --repo，git 就在那个目录跑，而不是进程的 cwd。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo), "remote", "add", "origin", "https://example.invalid/x.git"],
        check=True,
        capture_output=True,
    )

    m = _sync_state()
    m.REPO = tmp_path  # 故意指到没有远端的目录
    assert m._git("remote", check=False).stdout.strip() == ""

    m.REPO = repo
    assert "origin" in m._git("remote", check=False).stdout


def test_git_timeout_is_an_error_code_not_an_exception(monkeypatch):
    """git 卡住必须变成 returncode=124。

    真踩过：计划任务里 git fetch 连上了 GitHub 但一个字节都不传，
    挂了两分多钟还没超时。计划任务的 ExecutionTimeLimit 是 10 分钟，
    这期间文件锁一直被占着，整轮告警全被跳过 —— 而且没有任何报错。
    """
    m = _sync_state()

    def boom(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=["git"], timeout=kwargs.get("timeout", 1))

    monkeypatch.setattr(m.subprocess, "run", boom)
    r = m._git("fetch", "origin", "state", check=False, timeout=1)
    assert r.returncode == 124
    assert "timeout" in r.stderr


def test_fetch_timeout_degrades_to_empty_state(monkeypatch, tmp_path):
    """拉不到 state 就当空状态起步，不能让 pull 变成致命错误。"""
    m = _sync_state()

    def boom(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=["git"], timeout=kwargs.get("timeout", 1))

    monkeypatch.setattr(m.subprocess, "run", boom)
    dest = tmp_path / "state.json"
    assert m.pull(dest, "origin") == 0
    assert not dest.exists()


def test_net_timeouts_are_bounded():
    """常量本身不能失控：比计划任务的 10 分钟上限小得多才有意义。"""
    m = _sync_state()
    assert 0 < m.NET_TIMEOUT <= 120
    assert 0 < m.LOCAL_TIMEOUT <= m.NET_TIMEOUT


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
