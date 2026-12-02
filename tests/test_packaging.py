"""打包与部署产物的静态检查。

CI 里有真正的 `docker build` job，但那一步要几分钟；
这里用毫秒级检查挡住最常见的「改了一处忘了另一处」：
COPY 的源被 .dockerignore 排除、镜像只读 /data、忘了装 tzdata extra…
"""

from __future__ import annotations

import fnmatch
import pathlib
import re

import pytest

# tomllib 是 Python 3.11 才进标准库。CI 矩阵含 3.10，靠 tomli 兜底。
try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - 只有 3.10 走这里
    import tomli as tomllib

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _dockerfile() -> str:
    return (ROOT / "Dockerfile").read_text(encoding="utf-8")


def _logical_lines() -> list[str]:
    """把 \\ 续行合并成逻辑行。"""
    out: list[str] = []
    buf = ""
    for raw in _dockerfile().splitlines():
        stripped = raw.strip()
        if not buf and (not stripped or stripped.startswith("#")):
            continue
        buf = f"{buf} {stripped}" if buf else stripped
        if buf.endswith("\\"):
            buf = buf[:-1].rstrip()
            continue
        out.append(buf)
        buf = ""
    if buf:
        out.append(buf)
    return out


def test_dockerfile_instructions_are_known():
    known = {
        "FROM", "RUN", "CMD", "LABEL", "EXPOSE", "ENV", "ADD", "COPY",
        "ENTRYPOINT", "VOLUME", "USER", "WORKDIR", "ARG", "ONBUILD",
        "STOPSIGNAL", "HEALTHCHECK", "SHELL",
    }
    for line in _logical_lines():
        token = line.split(None, 1)[0].upper()
        assert token in known, f"未知指令：{line[:50]}"


def test_tzdata_is_a_required_dependency():
    """tzdata 必须是主依赖，不能是 extra。

    Windows 和 python:*-slim 镜像**都没有系统时区库**，zoneinfo 解析
    "Asia/Shanghai" 会抛 ZoneInfoNotFoundError。

    真踩过：tzdata 原先放在 [tz] extra 里，理由写的是「Linux/macOS 有系统
    时区库」—— 但 Windows 也没有。开发机上能跑，纯粹因为主环境里早先被
    别的包顺带装过 tzdata；全新 venv 里 `mw check` 立刻炸。

    这条断言只能挡住「被挪回 extra」，真正兜底的是下面那条真跑时区的用例。
    """
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    deps = pyproject["project"]["dependencies"]
    assert any(d.lower().startswith("tzdata") for d in deps), (
        f"tzdata 不在主依赖里，实际依赖：{deps}"
    )
    extras = pyproject["project"].get("optional-dependencies", {})
    assert "tz" not in extras, "不要再提供 [tz] extra，它会误导人以为时区是可选的"


def test_zoneinfo_actually_works():
    """真跑一次时区解析。比断言依赖声明更硬：装漏了就红。"""
    from zoneinfo import ZoneInfo

    from marketwatch import clock

    tz = ZoneInfo("Asia/Shanghai")
    assert tz is not None
    assert clock.now("Asia/Shanghai").tzinfo is not None


def test_dockerfile_does_not_ask_for_tz_extra():
    """Dockerfile 也不该再写 .[tz]（extra 已移除，写了只会产生 warning）。"""
    assert ".[tz]" not in _dockerfile()


def test_dockerfile_runs_as_non_root():
    text = _dockerfile()
    user_m = re.search(r"^USER\s+(\S+)", text, re.M)
    assert user_m, "没有 USER 指令，容器会以 root 跑"
    assert user_m.group(1) != "root"
    assert text.find("useradd") < user_m.start(), "先 useradd 再切用户"


def test_dockerfile_data_volume_and_config_path():
    text = _dockerfile()
    assert 'VOLUME ["/data"]' in text
    assert "MW_CONFIG=/data/config.yaml" in text, "默认配置路径应指向挂载点"


def test_dockerfile_entrypoint_and_default_command():
    text = _dockerfile()
    assert 'ENTRYPOINT ["mw"]' in text
    assert 'CMD ["run"]' in text, "默认应跑常规盯盘"


def test_copy_sources_exist_and_are_not_dockerignored():
    patterns = [
        ln.strip()
        for ln in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]

    def ignored(path: str) -> bool:
        parts = path.split("/")
        for pat in patterns:
            for i in range(1, len(parts) + 1):
                if fnmatch.fnmatch("/".join(parts[:i]), pat) or fnmatch.fnmatch(parts[i - 1], pat):
                    return True
        return False

    for m in re.finditer(r"^COPY\s+(.+)$", _dockerfile(), re.M):
        sources = [a for a in m.group(1).split()[:-1] if not a.startswith("--")]
        assert sources, f"COPY 没有源：{m.group(0)}"
        for src in sources:
            src = src.lstrip("./")
            assert (ROOT / src).exists(), f"COPY 源不存在：{src}"
            assert not ignored(src), f"COPY 源被 .dockerignore 排除了：{src}"


def test_dockerignore_excludes_local_state():
    """实盘配置、状态、日志、密钥都不该进镜像。"""
    text = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    for name in ("config.yaml", "state.json", "logs", ".env"):
        assert name in text, f".dockerignore 应排除 {name}"


def test_gitignore_excludes_secrets_and_data():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for name in ("config.yaml", "state.json", "logs/", ".env", "data/"):
        assert name in text, f".gitignore 应排除 {name}"


@pytest.mark.parametrize(
    "workflow",
    ["watch.yml", "ci.yml"],
)
def test_workflows_are_valid_yaml(workflow):
    yaml = pytest.importorskip("yaml")
    path = ROOT / ".github" / "workflows" / workflow
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    assert "jobs" in data


def test_watch_workflow_restores_and_saves_state():
    """Actions 每次都是新 runner：不存 state 就会天天重复发信。"""
    text = (ROOT / ".github" / "workflows" / "watch.yml").read_text(encoding="utf-8")
    assert "sync_state.py pull" in text
    assert "sync_state.py push" in text
    # 即使 mw 失败也要存（state 可能已更新一部分）
    assert re.search(r"name: Save state\n\s+#.*\n\s+if: always\(\)", text) or "if: always()" in text


def test_watch_workflow_cron_is_utc_and_weekdays():
    text = (ROOT / ".github" / "workflows" / "watch.yml").read_text(encoding="utf-8")
    crons = re.findall(r'cron:\s*"([^"]+)"', text)
    assert crons, "没有配置 cron"
    for c in crons:
        fields = c.split()
        assert len(fields) == 5, f"cron 字段数不对：{c}"
        assert fields[-2:] == ["*", "1-5"], f"应只在周一到周五跑：{c}"
