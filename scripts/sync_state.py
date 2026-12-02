"""GitHub Actions 里持久化 state.json。

## 为什么必须做这件事

Actions 每个 run 都是全新的 runner，工作区不保留。
state.json 里存的是「今天发了几封 / 哪些告警已经报过 / 哪些新闻已经看过」——
一旦丢掉，冷却和每日上限全部归零，于是每 10 分钟把同一条告警**再发一遍**，
一天三十几封。这比不提醒更糟。

## 方案：state 分支

把 state.json 存在仓库一个独立分支 `state` 上，每轮开始 pull、结束 push。
选它而不是 cache/artifact，是因为：
- cache 不可变，要更新只能换 key，得靠 restore-keys 前缀匹配，绕
- artifact 跨 run 读取要走 API，还得处理过期
- 分支就是普通的 git，能看历史、能手动改、能回滚

## 实现：不碰工作区

用 git 底层命令直接拼 commit（hash-object → mktree → commit-tree → push），
既不 checkout 也不 worktree —— 工作区里的 config.yaml / 源码都不受影响。

用法：
    python scripts/sync_state.py pull  [--path state.json]
    python scripts/sync_state.py push  [--path state.json] [--message "..."]
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

BRANCH = "state"
STATE_FILE = "state.json"

# 网络操作的硬超时（秒）。GitHub 的 HTTPS 在这台机器上会偶发「连上了但不动」，
# 没有超时就是一个卡死的 git fetch —— sync_run 在 pull 那一步就卡住，永远走不到
# mw run，**这一轮告警直接没有**；进程最后被计划任务的 ExecutionTimeLimit（10 分钟）
# 强杀，日志里一个字都不留。真踩过：11:40 那轮 pythonw 挂了两分多钟还没动。
NET_TIMEOUT = 45
LOCAL_TIMEOUT = 15

# 没有控制台（pythonw）时 git 若想弹凭据对话框，会永久挂住
GIT_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "echo"}

# 分支上只放这一个文件，提交身份固定成 bot，方便从历史里认出来
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"


# git 命令在哪个目录执行。**必须显式指定**：Windows 计划任务用 pythonw 起
# 进程时，工作目录是 C:\Windows\System32 之类，不是仓库根。此时
# `git remote` 返回空，于是报「找不到合适的远端（现有：无）」，
# 而盯盘本身照常跑 —— 状态同步就这么静默失效了。真踩过。
REPO: Path | None = None


def _git(
    *args: str,
    check: bool = True,
    stdin: str | None = None,
    timeout: int = LOCAL_TIMEOUT,
) -> subprocess.CompletedProcess:
    """跑一条 git 命令。超时返回 returncode=124，不抛异常。

    超时必须是**错误码**而不是异常：调用方（fetch/push）本来就按 returncode
    判断成败，让它们统一走「失败但不崩」的路径，比到处 try 干净。
    """
    cmd = ["git", *args]
    try:
        return subprocess.run(
            cmd,
            cwd=str(REPO) if REPO is not None else None,
            check=check,
            capture_output=True,
            text=True,
            input=stdin,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=GIT_ENV,
        )
    except subprocess.TimeoutExpired:
        print(f"git 超时（{timeout}s）：{' '.join(cmd)}", file=sys.stderr)
        return subprocess.CompletedProcess(cmd, 124, "", f"timeout after {timeout}s")


def _remote_name(explicit: str = "") -> str:
    """决定用哪个远端。显式给了就用；否则 origin 优先，其次「只有一个远端时」用它。

    云端 runner clone 下来一定叫 origin；本地仓库叫什么取决于用户怎么加的
    remote，写死 origin 会让本地同步直接报「不是 git 仓库」。
    """
    if explicit:
        return explicit
    r = _git("remote", check=False)
    names = [x for x in r.stdout.split() if x]
    if "origin" in names:
        return "origin"
    if len(names) == 1:
        return names[0]
    raise SystemExit(
        "✗ 找不到合适的远端，请用 --remote 指定（现有：%s）" % (", ".join(names) or "无")
    )


def _fetch_state(remote: str = "origin") -> str | None:
    """fetch state 分支并返回其 commit id；分支不存在返回 None。

    **必须用 FETCH_HEAD，不能用 refs/remotes/origin/state。**
    `git fetch origin <branch>` 只更新 FETCH_HEAD，不建 remote-tracking ref；
    而本地残留的 <remote>/state 可能是几轮之前的旧提交，拿它当父会丢数据。
    """
    # lowSpeed* 让 git 在「握手成功但几乎不传数据」时自己放弃，
    # 比单纯靠 timeout 更早脱身，也不会把慢速但正常的连接误杀
    r = _git(
        "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=20",
        "fetch", remote, BRANCH, "--depth=1",
        check=False, timeout=NET_TIMEOUT,
    )
    if r.returncode != 0:
        return None
    r = _git("rev-parse", "FETCH_HEAD", check=False)
    if r.returncode != 0:
        return None
    return r.stdout.strip() or None


def _file_at(rev: str) -> str:
    """读某个 commit 里的 state.json；没有就返回空串。"""
    r = _git("show", f"{rev}:{STATE_FILE}", check=False)
    return r.stdout if r.returncode == 0 else ""


def pull(dest: Path, remote: str = "origin") -> int:
    """把 state.json 取到本地。分支不存在视为「从空状态开始」，不算失败。"""
    rev = _fetch_state(remote)
    if rev is None:
        print("state 分支不存在或拉取失败，从空状态开始")
        return 0

    text = _file_at(rev)
    if not text:
        print(f"state 分支里还没有 {STATE_FILE}，从空状态开始")
        return 0

    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    print(f"已取回 state：{dest}（{len(text)} 字节，来自 {rev[:8]}）")
    return 0


def _commit_tree(blob: str, parent: str | None, message: str) -> str:
    """用一个 blob 拼出只含 state.json 的 tree，再提交。

    注意 mktree 用 -z（NUL 分隔）而不是默认的换行分隔：
    Windows 上 subprocess 的文本模式会把 "\\n" 转成 "\\r\\n"，
    于是文件名变成 "state.json\\r"，push 上去以后 pull 永远找不到 —— 真踩过。
    """
    tree = _git("mktree", "-z", stdin=f"100644 blob {blob}\t{STATE_FILE}\0").stdout.strip()
    args = [
        "-c", f"user.name={BOT_NAME}",
        "-c", f"user.email={BOT_EMAIL}",
        "commit-tree", tree, "-m", message,
    ]
    if parent:
        args += ["-p", parent]
    return _git(*args).stdout.strip()


def push(src: Path, message: str, remote: str = "origin") -> int:
    """把本地 state.json 推回 state 分支。内容没变就不产生空提交。"""
    if not src.exists():
        print(f"没有 {src}，跳过 push（这一轮可能什么都没发生）")
        return 0

    blob = _git("hash-object", "-w", str(src)).stdout.strip()

    # 最多试两次：并发时远端可能刚好被另一个 run 推进了一格，
    # 重新 fetch 拿到新父再推一次就能过
    for attempt in (1, 2):
        parent = _fetch_state(remote)

        # 内容和上一版一样就别 commit 了，否则每 10 分钟一条垃圾提交
        if parent and _file_at(parent) == src.read_text(encoding="utf-8"):
            print("state 内容未变化，跳过提交")
            return 0

        commit = _commit_tree(blob, parent, message)
        r = _git(
            "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=20",
            "push", remote, f"{commit}:refs/heads/{BRANCH}",
            check=False, timeout=NET_TIMEOUT,
        )
        if r.returncode == 0:
            print(f"已提交 state：{commit[:8]} -> {remote}/{BRANCH}")
            return 0

        if attempt == 2:
            # 推不上去必须报错：否则用户以为 state 存好了，
            # 下一轮却从零开始，重复发信还不知道原因
            print(f"push 失败：{r.stderr.strip()}", file=sys.stderr)
            return 1
        print(f"push 被拒，重新 fetch 后重试：{r.stderr.strip().splitlines()[-1:]}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="在 GitHub Actions 里持久化 market-watch 的 state")
    ap.add_argument("action", choices=["pull", "push"])
    ap.add_argument("--path", default=STATE_FILE, help=f"state 文件位置（默认 {STATE_FILE}）")
    ap.add_argument("--message", default="", help="push 时的提交信息")
    ap.add_argument("--remote", default="", help="远端名（默认 origin，只有一个远端时自动用它）")
    ap.add_argument(
        "--repo",
        default="",
        help="仓库目录（默认当前目录）。计划任务里 cwd 不是仓库根，必须显式给",
    )
    args = ap.parse_args(argv)

    global REPO
    REPO = Path(args.repo).expanduser().absolute() if args.repo else Path.cwd()

    dest = Path(args.path)
    remote = _remote_name(args.remote)
    if args.action == "pull":
        return pull(dest, remote)
    return push(dest, args.message or "state: 更新盯盘状态", remote)


if __name__ == "__main__":
    sys.exit(main())
