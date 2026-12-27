# x-watch

盯住几个 AI 产品负责人的 X 动态，只把值得看的挑出来，做成一个随时能打开的静态页。

现在的监控对象：**Tibo（`@thsottiaux`，Codex & ChatGPT）**、**Varun Mohan（`@_mohansolo`，Antigravity）**。

页面：<https://tianzeluo.github.io/x-watch/>

> Pages 用分支部署：`main` / `(root)`，每次 push 后约 1 分钟自动重新发布。
> 注意它是"推送触发"的——刚开启 Pages 时如果不 push，就不会有第一次构建，
> 页面会一直是 404。

## 它是怎么工作的

```
Windows 计划任务（30 分钟）
   └─ collector/main.py
        ├─ 用你的小号 cookie 抓 @xxx 的「原创 + 回复」       ← 免费，不碰付费 API
        ├─ 去重（按 tweet id）
        ├─ 规则打分：P0 重置/故障/计费 · P1 功能/版本 · 丢弃闲聊
        ├─ 给回复补父推正文（"Done!" 单看没意义）
        ├─ 存图片 / 视频封面（media 字段）
        ├─ LLM 复核 + 中文摘要 + 抽取"重置事件"（可选，失败自动退回规则结果）
        ├─ 折叠重置事件 → 每个产品当前状态（预告 / 已到点 / 已完成）
        ├─ 写 data/items.json + data/meta.json
        └─ git commit && push → GitHub Pages
```

站点是纯静态的：`index.html` + `app.js` + `style.css`，没有框架、没有构建、没有 CDN，所有数据来自 `data/` 下两个 JSON。

页面左侧是动态流（长文折叠可展开、图片直接显示），右侧是**重置状态面板**：
Codex 和 Antigravity 各自显示「预告中（含倒计时）／已到点／已完成」。
状态由推文里的事件折叠而来，不是某一条推文的快照。

## 安装（只做一次）

```powershell
cd F:\project\tools\x-watch
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

它做三件事：建 `.venv`、装 `twifork`、注册每 30 分钟的计划任务 `x-watch`。

装之前先放好两个凭证文件：

**`.secrets/cookies.json`**（必需）——浏览器登录小号，F12 → Application → Cookies → `x.com`，抄 `auth_token` 和 `ct0`：

```json
{
  "auth_token": "40 位十六进制",
  "ct0": "更长的十六进制串"
}
```

**`.secrets/.env.local`**（可选）——一行 `OPENAI_API_KEY=sk-...`。没有它也能跑，只是没有中文摘要，判级退回规则水平。
（也认 `.secrets/openai_key`，纯文本一行 key。）

## 什么时候会发布

这个站没有后端，页面能看到的"最后检查时间"就是最后一次 commit 的时间。所以：

| 触发条件 | 是否立刻发布 |
| :-- | :-- |
| 有新内容 | 立刻 |
| 状态变了（出错 / 恢复） | 立刻 |
| 什么都没有 | 最多等 `heartbeat_minutes`（默认 180 分钟）补一次 |

心跳只为一件事存在：让"真的没消息"和"采集已经死了"在页面上能区分开。
同一个错误连续出现不会每轮都提交——只在状态变化时发一次，之后按心跳补。

嫌提交太多就在 `config.toml` 里调大 `[site].heartbeat_minutes`（最小 15）；
想更灵敏就调到 60。页头的"太久没检查"提醒会自动跟着这个值走。

## 重置面板怎么判断的

每条推文进 LLM 时，除了判级和摘要，还会抽一个 `reset` 事件：

```json
{"product": "codex", "phase": "announce", "at": "2026-12-03T00:00:00Z"}
```

- `product`：`codex` 或 `antigravity`，作者归属优先（`@thsottiaux` → Codex，`@_mohansolo` → Antigravity）。
- `phase`：`announce`（预告将来）/ `done`（已完成）。
- `at`：预告时间，换算成 UTC；相对时间以**推文发布的太平洋当地时间**为基准解析
  （"tomorrow 4pm PST" 取的是作者当地日期的次日——UTC 已经跨天但当地还是前一天时最容易错一天）。

然后按时间顺序折叠，后发生的覆盖先发生的：

| 序列 | 显示 |
| :-- | :-- |
| 只有预告，时间在未来 | 预告中 + 倒计时（精确到小时） |
| 预告时间已过，还没确认 | 已到点，等待确认 |
| 出现"已完成" | 已完成，保留 24 小时后自动收起 |
| 完成之后又预告下一次 | 回到预告中（新一轮） |
| 预告时间过去 24 小时仍无确认 | 作废，避免一直挂着过期预告 |

确认语句常常根本不含 reset 这个词（"Back to 100%."、"Reset landed."），
所以只要某个产品有"预告过、还没确认"的重置，该账号在预告之后发的每条推文都会强制送 LLM 判断
（并在请求里带上 `pending_reset` 提示），不再被规则直接丢掉。

这些边界在浏览器里也按当前时间实时修正，不用等下一轮采集。规则在 `collector/reset.py`，测试在 `tests/test_reset.py`。
没有 LLM 时用关键词兜底（`collector/grade.py` 的 `reset_hint`），能识别产品但推不出具体时间。

## 日常

- 什么都不用做。计划任务每 30 分钟跑一轮，有新内容就推一次，**全程不弹窗口**（用 `pythonw.exe` 跑）。
- 手动跑一轮（有控制台，能看报错）：`scripts\run.cmd`
- 看日志：`logs/run.log`
- 页头状态条：绿=正常，黄=超 3 小时没更新/部分账号失败，**红=cookie 失效或上次运行失败**。

## 改监控名单

编辑 `config.toml` 的 `[accounts].handles`，下一轮自动生效，不用重启：

```toml
[accounts]
handles = ["thsottiaux", "_mohansolo", "someone_else"]
```

## cookie 失效了怎么办（大约几周一次）

页头变红、日志里出现 `status=auth` 就是这个。

1. 浏览器里重新登录那个小号（不要退出，直接确认会话有效）。
2. F12 抄新的 `auth_token` 与 `ct0`，覆盖 `.secrets/cookies.json`。
3. 手动跑一轮验证：`.venv\Scripts\python.exe -m collector.main`

小号被风控时的建议：先停几天、降低频率（`config.toml` 里没有频率项，改计划任务）、换号。

## 调紧 / 放松

- **想少看点**：把 `config.toml` 的 `[llm].enabled` 保持 `true`，LLM 会把版本说明降成 P1、把闲聊丢掉。想更狠就在 `collector/grade.py` 的 `P0_STRONG` 里删词。
- **想多看**：往 `P0_STRONG` / `P1_SIGNAL` 加词，或把 `P1_WEAK` 的词移进 `P1_SIGNAL`。
- 改完跑一遍 `python -m unittest discover -s tests`，`tests/test_grade.py` 里有真实样例的回归测试。

## 关掉 LLM

```toml
[llm]
enabled = false
```

采集照常，只是没有中文摘要。也可以把 `.secrets/.env.local` 里的 key 删掉，效果一样。

## 排错

| 现象 | 原因 | 处理 |
| :-- | :-- | :-- |
| 页头红条 "cookie 失效" | `auth_token` / `ct0` 过期 | 重新导出，见上 |
| 日志里有 `Invalid port` / 连接失败 | 代理没开，或 `config.toml` 的 `[fetch].proxy` 不对 | 确认 Clash 在 7897，或改配置 |
| 日志 `TooManyRequests` | 抓太频，被限流 | 不用管，下一轮会自己恢复；持续出现就降频 |
| 页面一直没更新 | 计划任务没跑，或距上次心跳还不到 `heartbeat_minutes` | `schtasks /Query /TN x-watch` 看 Last Run Result；再核对 `logs/run.log` 最后一行的时间 |
| 页面白屏，控制台报 CORS | 用 `file://` 直接打开 | 用 GitHub Pages，或本地 `python -m http.server` |
| 每 30 分钟闪一下黑窗 | 任务还在用 `run.cmd`，或 `git` 子进程没加 `CREATE_NO_WINDOW` | 重跑 `scripts\setup.ps1`；`publish.py` 已处理 |
| 重置面板一直"无预告" | 最近 24 小时确实没有重置事件；或 LLM 没识别出来 | 看 `data/items.json` 里有没有 `reset` 字段 |

## 隐私与安全

- `.secrets/`、`.state/`、`logs/` 都在 `.gitignore` 里，**不会被推到仓库**。
- 公开的只有 `data/`（都是已经公开的推文）和站点代码。
- 这个仓库是公开的，提交历史里会出现 `2704595701@qq.com`（已确认接受）。
- 小号只用来读公开时间线，不做任何写操作。

## 结构

```
index.html app.js style.css     站点
data/items.json                过滤后的动态（公开）
data/meta.json                  运行状态（公开）
collector/fetch.py              twikit 封装：代理、重试、回复上下文
collector/grade.py              规则打分 + 重置关键词兜底（纯函数）
collector/reset.py              重置事件状态机（纯函数）
collector/llm.py                LLM 复核 + 中文摘要 + 缓存 + 日限额
collector/store.py              JSON 读写
collector/publish.py            git commit/push
collector/main.py               一轮采集的编排
scripts/run.cmd                 计划任务入口
scripts/setup.ps1               一次性安装
tests/test_grade.py             打分回归测试
tests/test_reset.py             重置状态机测试（预告/到点/完成/过期/乱序）
```
