# market-watch

**确定性规则的行情盯盘提醒。默认不吵，出事才响。**

不用 LLM、不轮询全家桶、不做预测。就是把「涨跌分档 / ETF 溢价偏离 / 关键位突破」
这几条写死的规则跑在 cron 上，命中才推一条消息到你的邮箱或 IM。

```
$ mw check
时段：closed｜行情：当日
行情源：eastmoney, sina
规则：pct_move, etf_drift, level_break
推送：console

科创50ETF工银（588050）
  现价 1.455  +3.12%
  日内 1.367 ~ 1.468  成交额 8.02 亿
  行情时间 2026-11-30 15:34
  对标 科创50 1422.00 +5.63%  偏离 -2.51pct
  同板块 科创50ETF华夏 1.499 +3.59%
  命中规则：
    [提示] 1.588050:pct_move>3 → 涨 +3.12%
    [提示] 1.588050:etf_drift<=2 → 折价/溢价收敛 -2.51pct（ETF跑输指数）
```

---

## 三种跑法

| 场景 | 用哪个 | 时间精度 |
|---|---|---|
| 自己电脑常开 | 系统 cron / Windows 计划任务 | 准（秒级） |
| 有台常开的机器/NAS | Docker + 宿主 cron | 准（秒级） |
| 电脑经常关 | GitHub Actions | 会延迟 3~15 分钟 |

三种的配置和 state 格式完全一样，可以随时换。
云端方案的坑（state 持久化、UTC、免费额度）见 [GitHub Actions](#github-actions不用自己开机)。

## 为什么不是「对话式 AI 盯盘」

| | 让 AI 每分钟看一次 | 这个项目 |
|---|---|---|
| 成本 | 一天上百次调用，按 token 烧钱 | 0 |
| 可审计 | 「模型觉得今天风险高」无法复盘 | 阈值写死在 yaml，命中就是命中 |
| 稳定性 | 模型随机性会漏报/误报 | 纯函数，能单测到每条分支 |
| 抗噪音 | 容易一天发十几封 | 分档 + 冷却 + 每日上限 |

## 三条规则（都是有意的设计取舍）

### 1. 涨跌分档 `pct_move`

```
abs(涨跌幅) >= alert(2.5%) 才报，每涨跌 bucket(3%) 升一档
+3.12% → pct_move>3    +9.50% → pct_move>9（只发一条，不是 3/6/9 三条）
```

20cm 的品种 2% 波动天天有。不设档位，用户第二天就会取消订阅。

### 2. ETF 溢价偏离 `etf_drift`

```
drift = ETF 涨跌幅 - 对标指数涨跌幅
ETF +3.12% vs 指数 +5.63% → drift = -2.51pct → 折价/溢价收敛
```

这是本项目相对「到价提醒」类工具真正有信息量的一条：
ETF 涨得比指数多 = 二级市场在抢筹、多付了溢价，情绪一冷先回吐；
跌得比指数多 = 抛压更重，通常是获利盘出逃或流动性折价。

### 3. 关键位穿越 `level_break`

只看**现价**，不看最高/最低（用日高判断「站上」会在冲高回落后误报）。
当天首轮运行会先「播种」：昨收本来就在 1.45 上方的，全天都不报「站上 1.45」。

---

## 快速开始

```bash
pip install -e .
mw init                      # 生成 config.yaml
# 改 watch / rules / notifiers
mw check                     # 体检：拉数 + 跑规则 + 打印，不发信不写状态
mw test                      # 发一封测试消息，验证推送通道
```

`mw init` 的模板里默认只有 `console` 渠道，本地直接能看到输出。
生产环境要换成 `smtp` 或 `webhook`——**`console` 在计划任务里必然失败**（见「已知限制」）。

### 配 SMTP 密码（务必走环境变量）

```powershell
setx MW_SMTP_PASSWORD "你的授权码"      # 写入用户级环境变量
# 新开的终端才生效
```

配置里只写 `${MW_SMTP_PASSWORD}`，不写明文。
引用了没设置的变量会直接报错退出，不会静默用空密码登录。
QQ 邮箱要用 **授权码**（设置 → 账户 → 开启 IMAP/SMTP 后生成），不是登录密码。

## 命令

| 命令 | 用途 |
|---|---|
| `mw init [--force]` | 生成 config.yaml |
| `mw check` | 拉一次数、跑一遍规则、打印结果，**不推送、不写状态** |
| `mw run` | 常规盯盘（cron 调这个；非交易时段静默退出） |
| `mw summary` | 发一封当日收盘总结 |
| `mw premarket` | 盘前简报（只发新消息，不发涨跌幅告警） |
| `mw test` | 发一封测试消息 |

通用参数：`-c/--config`、`-v/--verbose`、`--dry-run`、`--at "2026-11-30 14:25"`（模拟时间点）。

退出码：`0` 正常（含「无事发生」）、`1` 取数/推送失败、`2` 未捕获异常（堆栈会进日志）。

## 配置要点

```yaml
watch:
  - secid: "1.588050"      # 1=沪 0=深
    name: 科创50ETF工银
    shares: 500            # 有持仓才填，用于算浮动盈亏
    cost: 1.411
    benchmark: "1.000688"  # 对标指数，drift 规则要用
    peers: ["1.588000"]    # 同板块对比，只展示不告警

limits:
  cooldown_minutes: 60     # 同一条告警 60 分钟内不重复
  max_mails_per_day: 10
```

**密钥一律走环境变量**：`password: ${MW_SMTP_PASSWORD}`。
不写默认值又没设置会直接报错，不会静默用空密码。
`config.yaml` 已在 `.gitignore` 里。

消息面还支持排除词，用来压掉跨市场噪音：

```yaml
news:
  strong_keywords: [央行, 降准, 证监会]
  exclude_keywords: [欧洲央行, 日本央行, 拉加德, 植田和男]
```

没有排除词时，「央行」会稳定抓到欧洲央行例会通稿——对 A 股 ETF 纯属噪音。
被排除的条目**不会写进 seen**，以后改了词表还能重新捞出来。

## 推送渠道

| type | kind | 说明 |
|---|---|---|
| `console` | — | 零配置，本地调试用 |
| `smtp` | — | QQ/163/Gmail；QQ 用**授权码**不是登录密码；465 隐式 SSL / 587 STARTTLS 自动判断 |
| `webhook` | `wecom` `dingtalk` `feishu` `slack` `discord` `telegram` `bark` `ntfy` `generic` | 配个 URL 就能用 |

多个渠道可以并存，任何一个成功就算推送成功。

## 定时运行

Linux / macOS cron（每个交易日 9:25-15:00 每 10 分钟）：

```cron
*/10 9-11,13-14 * * 1-5  cd /path/to/proj && /path/to/python -m marketwatch run
5 9 * * 1-5    cd /path/to/proj && /path/to/python -m marketwatch premarket
10 15 * * 1-5  cd /path/to/proj && /path/to/python -m marketwatch summary
```

Windows（无黑窗）：

```powershell
# 幂等，可重复跑；-Remove 卸载
powershell -ExecutionPolicy Bypass -File scripts\install_windows_tasks.ps1
```

脚本会做三件事，都踩过坑：

1. 从 `python.exe` 反推 `pythonw.exe` 的真实路径。
   **不要用 `Get-Command pythonw.exe`** —— Windows 自带的 App Execution Alias
   （`...\WindowsApps\pythonw.exe`）排在 PATH 前面，指向商店占位程序，
   在计划任务里直接跑会静默失败。
2. 先验证 `import marketwatch` 能过，否则计划任务会在半夜静默失败。
3. 关掉「用电池时不运行」（`DisallowStartIfOnBatteries`），
   否则笔记本一拔电源就整天空转。

节假日不判断（没有交易历），靠「行情时间戳是不是今天」兜底：
拉到的是上一交易日数据就整轮跳过，不会拿昨天的涨跌幅假装今天。

## Docker

```bash
# 1) 准备数据目录：配置、state、日志都在这里
mkdir -p data
cp config.example.yaml data/config.yaml
# 编辑 data/config.yaml，然后放好密钥
cp .env.example .env && vi .env

# 2) 构建并体检
docker compose build
docker compose run --rm watch check

# 3) 跑一次（容器不做定时，交给宿主调度）
docker compose run --rm watch
docker compose run --rm watch summary
```

不用 compose 也行：

```bash
docker build -t market-watch .
docker run --rm -v "$PWD/data:/data" --env-file .env market-watch check
```

镜像的几个设计点：

- **`/data` 是唯一可写的挂载点**，配置、`state.json`、`logs/` 都在里面。
  只挂一个目录就同时拿到配置、状态和日志，容器重建也不会丢冷却记录。
- **非 root 运行**（uid 1000 的 `mw`）。
- **`tzdata` 是必需依赖，不是 extra。** Windows 和 slim 容器都没有
  系统时区库，`zoneinfo` 解析 `Asia/Shanghai` 会抛 `ZoneInfoNotFoundError`。
  开发机上能跑往往是因为主环境里早先被别的包顺带装过 ——
  **全新 venv 会立刻暴露**，这个 bug 就是这么被抓出来的。

容器自己不定时。用宿主 cron 调度：

```cron
*/10 9-11,13-14 * * 1-5  cd /path/to/proj && docker compose run --rm watch
5 9 * * 1-5    cd /path/to/proj && docker compose run --rm watch premarket
10 15 * * 1-5  cd /path/to/proj && docker compose run --rm watch summary
```

## GitHub Actions（不用自己开机）

仓库自带 `.github/workflows/watch.yml`，用 GitHub 的 cron 在云端跑。
**这是唯一「电脑关着也能提醒」的方案**，代价是时间精度变差（见下）。

### 配置

1. **仓库 Secrets** 加两项：
   - `MW_CONFIG_YAML` —— 完整配置文件内容（推荐）。密码写 `${MW_SMTP_PASSWORD}` 别写明文。
   - `MW_SMTP_PASSWORD` —— 授权码本身

   也可以不用 secret，改成把配置提交成 `config.ci.yaml`（workflow 会优先用 secret）。

2. **Settings → Actions → General → Workflow permissions** 选
   **Read and write permissions**。workflow 要往 `state` 分支写状态。

3. 手动跑一次验证：Actions → market-watch → Run workflow → mode 选 `check`。

**没配 Secrets 时 workflow 会跳过而不是失败**（只留一条 warning）。
这是有意的：一天 28 封失败邮件的结果是你把仓库通知整个关掉，
那时候真正的失败（取数挂了、授权码过期）也会一起被忽略。
看到「本轮跳过」就去补 Secrets，别以为是坏了。

### 本地和云端一起开：共用一份 state

两边各开一份 `state.json` 会互相不知道对方发了什么 —— 同一条告警发两次，
一天二十几封。所以**本地计划任务也走 `state` 分支**：

```
scripts/sync_run.py run   →   pull（拿回云端发过什么）→ mw run → push
```

`install_windows_tasks.ps1` 现在注册的动作就是 `sync_run.py`，
不是裸的 `-m marketwatch`。于是冷却（`cooldown_minutes`）、每日上限
（`max_mails_per_day`）、`seen_news` 对本地和云端同时生效。

要留意两点：

- 同步失败（断网、仓库没权限）会**降级继续跑**：告警比状态同步重要。
  连续失败时两边可能各发一次，日志里能看到 `[pull] rc=1` 之类的记录
  （`logs/sync.log`）。
- 两边**同时**在同一分钟内判定出同一条告警，仍然可能各发一次 ——
  文件锁只能锁住同一台机器上的进程。10 分钟一档的节奏下概率很低，
  介意的话就还是只留一边。

```powershell
# 只想留云端：卸掉本地任务
powershell -ExecutionPolicy Bypass -File scripts\install_windows_tasks.ps1 -Remove
```

### state 分支（这个不做就会天天重复发信）

Actions 每次都是全新 runner，工作区不保留。`state.json` 丢了意味着
**冷却和每日上限全部归零** —— 于是每 10 分钟把同一条告警再发一遍，
一天三十几封，比不提醒更糟。

所以 workflow 每轮做两件事：

```
Restore state → (mw run) → Save state
```

状态存在仓库的 `state` 分支上。选它而不是 cache/artifact：

- cache 不可变，更新只能换 key，得靠 `restore-keys` 前缀匹配，绕
- artifact 跨 run 读取要走 API，还得处理过期
- 分支就是普通 git，能看历史、能手动改、能回滚

`scripts/sync_state.py` 用 `hash-object → mktree → commit-tree → push`
直接拼出提交，**不 checkout 也不 worktree**，工作区里的配置和源码不受影响。

```bash
# 手动看一眼/改一下
python scripts/sync_state.py pull    # 取回远端 state
python scripts/sync_state.py push --message "state: 手动修正"

# 远端不叫 origin 时（本机仓库就叫 Market-watch-v0.1）加 --remote，
# 不指定的话 origin 优先，只有一个远端时自动用它
python scripts/sync_state.py pull --remote Market-watch-v0.1
```

### 时间精度（必须知道的限制）

- GitHub 的 cron **全部是 UTC**。北京 09:25 = UTC 01:25，workflow 里已换算好。
- **高峰期会延迟**，常见 3~15 分钟，偶尔更久。所以它是兜底提醒，
  不适合做分钟级抢跑。要准点就在自己机器上跑（cron / 计划任务 / Docker）。
- 免费额度：公开仓库无限；私有仓库按分钟算。
  每天 28 轮（26 次盘中 + 盘前 + 收盘总结），× 22 个交易日 ≈ 620 轮/月；
  每轮实际耗时约 20~40 秒（含 checkout 和 pip 缓存），
  约 350~400 分钟/月，在 2000 分钟的免费额度内。
- 仓库 60 天无提交活动时，GitHub 会自动停用 scheduled workflow，
  需要去 Actions 页面点一下 Enable 重新激活。

### 并发

workflow 配了 `concurrency: market-watch` + `cancel-in-progress: false`：
上一轮没跑完就排队，不取消正在跑的（取消会让 state 来不及 push 回去）。
GitHub 的队列只保留一个 pending，极端情况下会跳过某一轮 —— 可接受，下一轮会补。

## 架构

```
providers/     数据源：eastmoney → sina 降级链（价格、新闻）
     ↓
rules/         纯函数判定，不碰网络不碰 IO
     ↓
engine        取数 → 判定 → 冷却 → 渲染 → 推送 → 落状态
     ↓
notifiers/     推送渠道：console / smtp / webhook
```

三层的边界是硬的：换数据源不用碰规则，加规则不用碰推送，加渠道不用碰引擎。
所有规则都能脱离网络单测（`pytest` 101 个用例，零网络请求）。

### 几个真踩过的坑（都在代码注释里）

- 东财接口会直接掐连接，抛 `http.client.RemoteDisconnected`，**它不是 `URLError` 的子类**。
  只 catch `URLError` 的代码会在无控制台的计划任务里静默失败、日志一个字不留。
- 东财价格要除以 `10^f59`，而 `f170` 涨跌幅是「百分比×100」，两者不能一起除。
- 新浪接口必须带 Referer，编码是 GBK。
- 状态文件必须落盘，否则每次 cron 都是新进程，冷却和每日上限全部失效。
- **`pythonw.exe` 下 `sys.stdout` 是 `None`。** 任何 `print` / `sys.stdout.write`
  都会抛 `AttributeError`，而通常的 `except NotifierError` 接不住它，
  结果是整轮任务以退出码 2 结束、一封都没发。`console` 渠道现在会显式报失败。
- Windows 控制台默认 GBK，打印 `✓` / `⚠` 会抛 `UnicodeEncodeError` 直接打断任务。
- **`.ps1` 里有中文就必须存成 UTF-8 with BOM。** PowerShell 5.1 默认按 GBK 读脚本，
  无 BOM 的中文会把字符串引号吃掉，报「字符串缺少终止符」。
- `.gitignore` 别漏 `logs/`：日志里可能会带账号和持仓。

## 已知限制

1. **不是投资建议。** 它不知道宏观，不懂新闻含义，不替你做买卖决定。
2. 数据源是东方财富/新浪的公开接口，非官方授权，随时可能变或挂；两个源都挂就跳过本轮。
3. 忘了 `--at` 的话，非交易时段 `mw run` 会静默退出——这是有意的（否则 cron 一天刷几百条日志）。
4. 没有回测。这个项目定位是提醒，不是策略研究。
5. **GitHub Actions 的 cron 会延迟**（常见 3~15 分钟，极端更久），
   而且 UTC 时区、私有仓库有分钟额度、仓库 60 天无活动会自动停用 scheduled workflow。
   它是「兜底提醒」，不是「准点抢跑」。
6. **`console` 渠道在计划任务（pythonw）下必然失败**，因为它拿不到 `sys.stdout`。
   这是故意的：宁可如实报「所有推送渠道都失败了」，也不要假装发出去了。
   生产环境请配 `smtp` 或 `webhook`。
7. **电脑休眠唤醒后，计划任务会同时补跑。** 现在用文件锁
   （`.marketwatch.lock`）串行化整轮，后到的直接跳过，避免同一批消息发两遍；
   代价是补跑时可能漏掉那一轮，下一轮会补上。

## License

MIT
