"""sync_state.py 的端到端测试。

用本地 bare 仓库模拟 GitHub 远端，真跑 git 命令 —— 这个脚本的坑全在
git 的细节上（FETCH_HEAD vs remote-tracking ref、CRLF 污染文件名），
不真跑一遍是测不出来的。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "sync_state.py"

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None, reason="需要 git"
)

ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
    # 中文 Windows 上子进程 print 默认走 GBK，父进程按 utf-8 解码会在
    # reader 线程里炸、stdout 变成 None。强制子进程用 UTF-8 输出。
    "PYTHONUTF8": "1",
    "PYTHONIOENCODING": "utf-8",
}


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=check, capture_output=True, text=True,
        encoding="utf-8", env=ENV,
    )


def sync(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=cwd, capture_output=True,
        text=True, encoding="utf-8", env=ENV,
    )


@pytest.fixture
def remote(tmp_path: Path) -> tuple[Path, Path]:
    """(bare origin, 已初始化的工作副本)"""
    origin = tmp_path / "origin.git"
    work = tmp_path / "work"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)],
                   check=True, capture_output=True)
    subprocess.run(["git", "clone", str(origin), str(work)],
                   check=True, capture_output=True)
    git(work, "checkout", "-b", "main")
    (work / "README.md").write_text("x", encoding="utf-8")
    git(work, "add", "-A")
    git(work, "commit", "-m", "init")
    git(work, "push", "-u", "origin", "main")
    return origin, work


def test_pull_without_branch_starts_empty(remote):
    _, work = remote
    state = work / "state.json"
    r = sync(work, "pull", "--path", str(state))
    assert r.returncode == 0
    assert not state.exists(), "分支不存在时不该凭空造出 state"


def test_push_creates_branch(remote):
    _, work = remote
    state = work / "state.json"
    state.write_text(json.dumps({"mail_count": 3}), encoding="utf-8")
    r = sync(work, "push", "--path", str(state), "--message", "state: 第一次")
    assert r.returncode == 0, r.stderr
    assert "refs/heads/state" in git(work, "ls-remote", "--heads", "origin").stdout


def test_pushed_filename_has_no_crlf(remote):
    """回归：Windows 文本模式会把 \\n 转成 \\r\\n，让文件名变成 "state.json\\r"。

    真踩过：push 日志一片绿，但 pull 永远说「还没有 state.json」，
    于是每轮都从零开始，重复发信。
    """
    _, work = remote
    state = work / "state.json"
    state.write_text(json.dumps({"mail_count": 3}), encoding="utf-8")
    assert sync(work, "push", "--path", str(state)).returncode == 0

    git(work, "fetch", "origin", "state", "--depth=1", check=False)
    tree = git(work, "ls-tree", "-r", "FETCH_HEAD").stdout
    assert "\r" not in tree, f"文件名被 CRLF 污染：{tree!r}"
    assert "state.json" in tree


def test_push_is_idempotent(remote):
    _, work = remote
    state = work / "state.json"
    state.write_text(json.dumps({"mail_count": 3}), encoding="utf-8")
    assert sync(work, "push", "--path", str(state)).returncode == 0

    r = sync(work, "push", "--path", str(state))
    assert r.returncode == 0
    assert "未变化" in r.stdout, "内容相同时不该产生空提交"


def test_roundtrip_between_two_worktrees(remote, tmp_path):
    """模拟「上一轮 run 存了 state，下一轮换了个 runner 取回来」。"""
    origin, work = remote
    state = work / "state.json"
    state.write_text(json.dumps({"date": "2026-11-30", "mail_count": 3}), encoding="utf-8")
    assert sync(work, "push", "--path", str(state)).returncode == 0

    work2 = tmp_path / "work2"
    subprocess.run(["git", "clone", str(origin), str(work2)],
                   check=True, capture_output=True)
    state2 = work2 / "state.json"
    r = sync(work2, "pull", "--path", str(state2))
    assert r.returncode == 0, r.stderr
    assert json.loads(state2.read_text(encoding="utf-8"))["mail_count"] == 3


def test_second_push_builds_history(remote, tmp_path):
    _, work = remote
    state = work / "state.json"
    state.write_text(json.dumps({"mail_count": 3}), encoding="utf-8")
    sync(work, "push", "--path", str(state), "--message", "state: 第一次")

    state.write_text(json.dumps({"mail_count": 4}), encoding="utf-8")
    assert sync(work, "push", "--path", str(state), "--message", "state: 第二次").returncode == 0

    git(work, "fetch", "origin", "state", "--depth=5", check=False)
    log = git(work, "log", "--format=%s", "FETCH_HEAD").stdout.strip().splitlines()
    assert len(log) >= 2, f"应当形成提交链，实际只有 {log}"
    assert "第二次" in log[0]


def test_push_without_state_file_is_noop(remote):
    _, work = remote
    r = sync(work, "push", "--path", str(work / "state.json"))
    assert r.returncode == 0
    assert "跳过" in r.stdout
