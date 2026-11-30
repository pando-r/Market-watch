# 贡献指南

## 开发环境

```bash
git clone <repo> && cd market-watch
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m pytest -q
```

## 硬性约束（这几条是项目的立身之本，PR 里不要破坏）

1. **规则层不碰网络、不碰文件系统、不碰时间。**
   `rules/*.py` 只能读 `RuleContext`，返回 `list[Alert]`。
   任何规则都必须能在没有网络的情况下单测。
2. **单测零网络。** CI 在三个 OS 上跑，不许有 `requests.get` 到真实端点。
   需要数据源行为时用 `tests/test_engine.py` 里的 `FakeChain` 那种假实现。
3. **默认不吵。** 新增告警必须走 `cooldown`，并且考虑「一天会不会因此多出十封」。
4. **密钥只走环境变量。** 配置里出现明文密码的 PR 直接关。
5. **异常必须可复盘。** 计划任务没有控制台，未捕获异常要写进日志。

## 加一个数据源

1. 在 `src/marketwatch/providers/` 新建文件，实现 `fetch(secid) -> Quote`。
2. 上游字段的坑写进模块 docstring（比如「价格要除以 10^f59」）。
3. 在 `providers/__init__.py` 的 `QUOTE_PROVIDERS` 里注册。
4. 在 `tests/test_providers.py` 加一条**固定报文**的解析用例。
   —— 这个用例的价值是「上游改字段时 CI 立刻报警」，不是覆盖率。

## 加一条规则

1. 在 `src/marketwatch/rules/` 新建文件，实现 `evaluate(ctx) -> list[Alert]`。
2. `Alert.key` 要能表达「档位」，别用固定字符串（否则冷却机制失效）。
3. 需要跨轮记住状态的（像关键位突破），填 `Alert.flag_key`。
4. 在 `rules/__init__.py` 的 `RULE_TYPES` 注册，并在 `config.example.yaml` 写默认参数。
5. 补测试：命中、不命中、边界（正好等于阈值）、被关闭（`enabled=False`）。

## 加一个推送渠道

`kind` 分支写进 `notifiers/webhook.py` 的 `_payload()` 就够，不用新建类。
只有协议不是 HTTP JSON 的（比如 MQTT）才值得单独写一个 Notifier。

## 提交

```
fix: 东财 RemoteDisconnected 不再静默失败
feat(rules): 支持按成交额异常触发
docs: 补 Windows 计划任务示例
```

## 报告问题

请带上：`mw --version`、`python --version`、操作系统、
`config.yaml`（**去掉密钥**）、`logs/market-watch.log` 里对应的几十行。

## 编辑器 / 平台注意事项

- **`.ps1` 脚本必须存成 UTF-8 with BOM。** PowerShell 5.1 默认按 GBK 读 `.ps1`，
  无 BOM 的中文会把字符串引号吃掉，报「字符串缺少终止符」。
  VS Code 右下角点编码 → Save with Encoding → UTF-8 with BOM。
- `.py` 文件统一 UTF-8（无 BOM）。Windows 控制台输出走 `marketwatch.console.out()`，
  不要在业务代码里直接 `print`。
- 新增 emoji / 特殊符号前先想一下 GBK 控制台：
  CI 在 Windows 上跑，`UnicodeEncodeError` 会真的挂。
