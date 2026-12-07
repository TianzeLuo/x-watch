# x-watch：X 账号动态监控（静态站版）设计

日期：2026-12-07
状态：待审阅

## 1. 意图与原因

我订阅了 Codex 和 Antigravity，这两条产品线的负责人会把"额度重置了""某个 Bug 修好了""新功能上线了"这类关键信息**随手发在 X 上，或者直接回在别人的吐槽下面**。刷 X 效率太低，开原生推送又太吵。

所以要的是一个**只在该出声时才出声**的东西：盯住少数几个账号，把真正值得知道的动态挑出来，聚在一个我自己随时能打开的静态页面上。

已用真实数据验证过这个前提成立（2026-12-07 只读探针）：

- `@thsottiaux`（bio: Codex & ChatGPT @OpenAI，107 万粉）——"My dot just confirmed that the reset is done"、"Tomorrow, we reset again"；同期大量回复是 "Hi"、"Huge!"、"?"。
- `@_mohansolo`（bio: building @antigravity @GoogleDeepMind）——"Resetting Gemini quota for…"、"you can now go to settings and enable visualizing context window…"；同期回复多是 "Iykyk 😂"、"Will be a jolly Christmas!"。

结论：**信号密度很低，噪音占比很高**，而且信号大量出现在回复里。手动刷的性价比极差，用规则 + 可选 LLM 过一遍是划算的。

## 2. 目标 / 非目标

**目标**

1. 每 30 分钟抓一次指定账号的**原创推文 + 回复**，不漏"回在别人帖子里"的公告。
2. 把每条动态判成 P0（重置/故障/价格/权益）、P1（功能/路线图）、忽略，P0/P1 才进站。
3. 生成一个静态站点，发到 GitHub Pages，手机随时打开，能看到"最后更新时间"和"采集是否健康"。
4. 账号列表可改：改配置文件即可，不改代码。
5. **采集侧零现金成本**：不用任何付费 API，用自建小号 cookie。

**非目标**

- 不做实时推送（Telegram/Bark/邮件），不做多用户，不做评论抓取，不做关注/点赞等写操作。
- 不做后端服务、不做数据库服务、不引入前端构建链（无 Vite/React）。
- 不追求"一条不漏"：**漏掉边缘信息可以接受，被噪音淹没不可接受**。

**反目标（做到了也算失败）**

- 站点需要我每天手动维护才能看。
- cookie 悄悄失效、站点静默停更，而我不知道。
- 页面上出现需要读三段英文才能判断"这跟我有没有关系"的条目。

## 3. 约束

- 运行在 Windows 本机（`F:\project\tools\x-watch`），Python 3.12 可用。
- **必须走代理**：本机直连 x.com 失败，可用代理 `http://127.0.0.1:7897`。系统 `no_proxy` 含 `<local>`、`[::1]` 等条目会让 httpx 抛 `Invalid port`，采集端必须显式读代理配置并清理 `no_proxy`。
- 采集依赖小号 cookie（`auth_token` + `ct0`），会过期；小号是新建的，风控敏感。
- 页面必须能在 GitHub Pages 上纯静态托管，零构建。
- 仓库：`git@github.com:TianzeLuo/x-watch.git`（公开，默认分支 `main`，已确认可 SSH 推送）。
- commit 邮箱沿用本机 `2704595701@qq.com`（你的决定，不改 noreply）。这意味着邮箱会出现在公开提交历史里，已确认接受。
- 凭证绝不进仓库、绝不进 Pages 产物。

## 4. 方案选择

| 方案 | 采集 | 成本 | 判定 |
| :-- | :-- | :-- | :-- |
| **A. 本地采集 + 静态站**（选定） | `twifork` + 小号 cookie，Windows 计划任务 | ¥0 | 唯一同时满足"零成本 + 抓得到回复 + 可定制过滤 + 落到自己的静态站"的组合。代价是脆弱（cookie 会失效、机器要开机）。 |
| B. 自建 RSSHub | 同样要 cookie，多一个常驻 Docker | ¥0 | 多一个要维护的服务，X 路由随改版失效更频繁，回复能力更弱。为两个账号不值得。 |
| C. 借别人付过费的读通道（Folo / Bot 生成 RSS） | 外部产品 | ¥0 | 零开发，但不是自己的工具：不能定制过滤、不能落到自己的站、随时可能被砍。 |

选 A。补充依据：`twifork` 2.5.0 于 2026-12-03 发布（原版 `twikit` 停在 2025-02，密码登录已被 X 关闭），cookie 路线仍然活着。

GitHub Actions 被排除：数据中心 IP 抓 X 极易被拦，且代理与 cookie 都要进 CI secret，脆且险。CI 只用来**托管静态文件**，不参与采集。

## 5. 怎么建

### 5.1 仓库结构

```
x-watch/
  index.html  app.js  style.css     ← 站点本体，GitHub Pages 从仓库根目录托管
  data/
    items.json                      ← 过滤后的动态，新→旧，上限 400 条
    meta.json                       ← 最后一次运行状态、各账号游标、健康信息
  collector/
    main.py        ← 编排：fetch → normalize → dedupe → grade → store → publish
    fetch.py       ← twifork 封装（代理、重试、游标、回复上下文）
    grade.py       ← 规则打分（纯函数，可单测）
    llm.py         ← 可选 LLM 适配器（默认关闭）
    store.py       ← 读写 data/*.json
    publish.py     ← git add/commit/push
    config.py      ← 读 config.toml + .secrets/cookies.json
  config.toml                      ← 账号列表、开关、代理
  .secrets/cookies.json            ← 凭证，gitignored
  scripts/
    run.cmd        ← 计划任务入口（激活 venv、跑 main、写日志）
    setup.ps1      ← 一次性：建 venv、装依赖、注册计划任务
  tests/
    test_grade.py  ← 用真实抓到的样例做夹具
  logs/            ← gitignored
  .gitignore
  README.md
```

### 5.2 采集

- 每个账号：`get_user_tweets(id, 'Tweets', 20)` + `get_user_tweets(id, 'Replies', 20)`。
- 用户名 → 用户 id 缓存在 `meta.json`，避免每次多一次请求。
- 代理从 `config.toml` 读（默认 `http://127.0.0.1:7897`），启动时把 `no_proxy` 重写为 `localhost,127.0.0.1`。
- 失败处理：网络错误重试 2 次（指数退避）；429 直接放弃本轮、记录、下轮再来；cookie 失效（登录态 false）立即中止并写红色状态。
- **回复上下文**：`in_reply_to_status_id` 存在时，抓一次父推文正文（截断 200 字符）存为 `context`，因为"Done!"单看毫无意义。
- 转推（`RT @`）一律丢弃，计入统计。

### 5.3 去重

按 tweet id 去重，`meta.json` 保留最近 3000 个 id 的环形集合。新 id 才进入评分流程。首次运行把拉到的 40 条标 `backfill: true` 入库（避免空站），站点对其打"初始导入"标记。

### 5.4 打分（零成本默认路径）

纯规则，纯函数，可单测：

- **P0 词表**：reset / quota / rate limit / limits / outage / down / degraded / incident / fixed / restored / pricing / plan / subscription / credits / 配额 / 重置。
- **P1 词表**：launch / shipping / rollout / available now / new feature / update / beta / GA / roadmap / changelog / 上线 / 新功能。
- **降权**：`RT @`、纯 @ 提及、正文 < 25 字符且无关键词、纯表情/客套（thanks / lol / 😂 / agree / congrats / ?）、以 "@" 开头且无关键词 → 丢弃。
- **回复加权**：回复里出现 P0 词 → 直接 P0（这是最容易被漏的一类）。
- 输出：`{priority: 0|1|drop, matched: [关键词], reason: "rule:reset"}`。

### 5.5 LLM 复核与中文摘要（默认开启，可一键关掉）

规则负责"宁可多抓"（已经验证 12 条真实信号零漏），LLM 负责"降噪 + 翻译 + 判级修正"。

- 端点：任意 OpenAI 兼容 API（`base_url` + `api_key` + `model` 都可配），默认走 OpenAI Platform，模型用便宜档（如 `gpt-6-luna`），key 放 `.secrets/openai_key`，gitignored。
- 只在规则判为 P0/P1 **之后**调用，每天约 5~15 条，月调用量几百次，按免费额度绰绰有余。加 `[llm] daily_call_cap`（默认 60）兜底，超了直接退回规则结果。
- 输入：账号 + 正文 + 回复上下文（父推正文）+ 规则判定结果。输出 JSON：`{priority: 0|1|drop, zh_summary, tags}`。
- LLM 可以**降级**（把版本说明从 P0 降到 P1）也可以**丢弃**，但**不允许把规则丢掉的东西捞回来**——召回由规则保证，精确度由 LLM 修。
- 任何失败（超时、429、额度耗尽、JSON 解析失败）：**静默回退到规则结果**，条目照常入库，只在 `meta.json` 记一条 `llm_degraded` 计数。采集不能因为翻译挂了而停。
- 结果按 tweet id 缓存在 `data/llm_cache.json`，重跑不重复计费。


### 5.6 站点

单页，无框架，无 CDN，`fetch('data/items.json')`。

- 顶部状态条：`最后更新 12 分钟前 · 采集正常`（绿）/`已 3 小时未更新`（黄）/`上次运行失败：cookie 失效`（红）。
- 过滤：全部 / P0 / P1 / 按账号 / 关键词搜索。
- 卡片：账号名 + 头像首字母色块、相对时间、`回复 @xxx` 标签（hover 显示上下文原文）、正文（有摘要则摘要在前、原文可展开）、原文链接。
- 深色模式跟随系统；移动端单列。
- 数据为空或 JSON 拉取失败时给明确空状态，不白屏。

### 5.7 发布

- remote 走 SSH（本机 `id_ed25519` 已验证可认证为 `TianzeLuo`），`publish.py` 不处理凭证。
- **只在有新条目时才 commit**，避免 48 次/天的空提交；另外每隔 ≥60 分钟补一次 `meta.json`（维持"最后更新"心跳，否则站点会误报陈旧）。实际约 24 次/天以内。
- 无 CI、无构建，Pages 直接从 `main` 根目录托管，push 后约 1 分钟生效。
- 仓库公开。页面内容全部是公开推文，不含任何个人信息或凭证。

### 5.8 调度

Windows 计划任务：每 30 分钟，`scripts/run.cmd`，输出追加到 `logs/run.log`（保留最近 7 天）。注册脚本 `setup.ps1` 负责创建任务；卸载方式写进 README。

## 6. 失败与降级

| 故障 | 表现 | 处理 |
| :-- | :-- | :-- |
| cookie 失效 | 登录态 false | 中止本轮，`meta.json` 写 `error: "auth"`，站点红条 + README 里的"重新导出 cookie"三步 |
| 代理挂了 | 连接错误 | 重试 2 次后记错误，站点黄条 |
| X 限流 429 | 异常 | 放弃本轮，下轮再来，站点黄条 |
| 站点已 6 小时没更新 | 数据陈旧 | 前端计算 last_run 自行报警，不依赖后端 |
| 新号被风控 | 登录态 false 或搜不到 | 同 cookie 失效；README 提示"换号/降频/先养号" |

## 7. 交付物

1. 可运行的 `x-watch` 仓库（含 `data/` 首批真实数据）。
2. 已推到 GitHub 并开启 Pages，给出可访问 URL。
3. 安装在计划任务里，跑通至少一轮真实采集。
4. README：装、跑、改账号、换 cookie、排错。

## 8. 留给实现者决定

- 具体 CSS 配色与排版（只要满足第 5.6 的可用性要求）。
- 规则词表的初始完整集合（可用真实抓取样本迭代）。
- `items.json` 的字段命名与裁剪策略。
- 测试夹具的构造方式。

## 9. 已确认的决定

1. **账号**：`@thsottiaux`、`@_mohansolo`，改 `config.toml` 增删，不做网页端编辑器。
2. **公开性**：GitHub Pages 公开可访问，内容是公开推文，接受。
3. **邮箱**：沿用 `2704595701@qq.com`，不改 noreply。
4. **密度**：规则跑出的 16 张卡（约 3.2/天）全部可接受，"没有不希望看到的"——所以词表**保持宽松**，精确度交给 LLM。
5. **LLM**：启用，OpenAI 兼容端点，便宜模型，费用由你已有的免费额度承担。
6. **频率**：30 分钟一轮，新号风控期先稳住。

## 10. 仍然成立的假设（不成立请打断我）

- 这台机器白天常开、Clash 常驻、执行任务的用户已登录——否则计划任务跑不起来（用户态代理没起）。
- 手机能直接打开 `*.github.io`（这条你还没答；打不开我改用 Cloudflare Pages，其余设计不变）。
- 建仓与开 Pages 已由你完成；我这边只负责 push。

