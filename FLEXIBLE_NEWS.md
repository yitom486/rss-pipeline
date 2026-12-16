# 资讯采集与翻译分工

推荐先让常在线的主机采集、保存原稿和发布。Linux 电脑在线时提供翻译初稿。采集任务由主机发起，电脑只需运行兼容 Chat Completions 的模型服务。电脑也可以独立运行这套项目。每个发布目标只安排一台设备负责，避免两个独立数据库重复投递。

## 选择动漫和漫展的来源

| ANIME_INTAKE_MODE | 定时采集 | work 处理的稿件 |
| --- | --- | --- |
| push | 停用 collect | 仅处理外部推送，保留原有并行和 --drain |
| local | 启用 collect | 沿用主机的选题和排序，也兼容库内已有来稿 |
| hybrid | 启用 collect，同时接收外部推送 | 每轮先审核主机候选。两边都有可处理的稿件时，为外部来稿预留约一半的名额，空位互补 |

local 指运行采集程序的机器，可以是服务器或个人电脑。切换模式不会自动启停定时器。接收接口仍由 ANIME_INGEST_TOKEN 控制，local 也不会自动撤销令牌。只允许本机采集时，可单独停用外部收稿入口。混合模式建议 work --limit 4 或更高，单名额时外部来稿优先。外部来稿按原协议直接进入编辑队列，主机采集的日本动漫仍需选题审核。混合模式对新采集的普通 URL 去除跟踪参数，保留展会列表的条目标识。已有上游版本的 URL 不被主机刷新覆盖。不同 URL 的同一事件仍可能重复。

科技资讯继续由 Codex 调用采集工具，走独立的 rss.db 和 Telegram。动漫与漫展共用 anime.db，保留 RSS 和已配置的网站成品投递。科技资讯没有新增公网收稿接口。

## 本地翻译

按需在动漫进程配置中填写 ANIME_TRANSLATION_MODEL，在科技进程配置中填写 TECH_TRANSLATION_MODEL。值为各自模型服务实际加载的模型名。留空即关闭，两个进程可分别设置 TRANSLATION_PORT，默认 11434。配置由服务进程环境或各自的配置文件提供。已有环境变量优先。

- 在同一台设备运行时，模型监听 127.0.0.1。客户端使用 /v1/chat/completions，不带令牌、Cookie 或代理，不跟随重定向。仅适用于可信的本地服务。
- 分机运行时，可由 Linux 电脑主动建立 SSH 反向转发。下例假设模型监听电脑的 11434 端口，主机设置 TRANSLATION_PORT=19191。替换 user@host，保持主机上的转发只监听回环地址，不公开模型端口。确保主机其他本地用户也可信。

```sh
ssh -NT -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 \
  -R 127.0.0.1:19191:127.0.0.1:11434 user@host
```

动漫只发送非中文稿件的正文或摘要，科技只发送定时采集任务已读取的候选正文。用户私聊、补充阅读和密钥不参与。按每段最多 3000 字符切分，返回值要求 finish_reason 为 stop。某一段失败、超时或被截断时整篇放弃初稿，记录 original_only，继续既有编辑流程。无持久翻译队列。原文与初稿都会交给既有编辑模型，译文不作为引用证据。云端输入量可能增加，需要实测质量、耗时和成本。

## 切换前检查

以下命令只读取环境和指定文件，省略 --env-file 时只读进程环境。不会连接模型、写库、发文或验证凭据有效性。分别在对应服务的环境中检查，额外的 systemd 环境覆盖需要单独计入。

```sh
uv run python -m rss_pipeline.news_plan anime --env-file /root/.config/anime-rss/env
uv run python -m rss_pipeline.news_plan tech --env-file .env
uv run pytest -q tests/test_flexible_news.py
```

实际切换前备份数据库和配置。统一动漫 collect、work、serve、monitor 的模式和数据库位置。先验证采集来源可访问，再按上表管理 anime-rss-collect.timer。保留处理、网站投递和监控任务。恢复 push 时停用采集计时器，尚未处理的主机稿件留在原库并受保留期限约束。设置对应的翻译运行时为 off 可关闭初稿。配置变更在进程重新读取配置后生效。

监控按模式检查最近一次新批次和最近一次状态为 ok 的主机取源。连续 24 小时没有对应活动时分别报 upstream_stale 和 collection_stale。无历史记录时从监控开始观察算起。任一来源成功即可刷新采集时间，重复内容的新批次也会刷新批次时间。该告警不能证明有新文章发布。告警发送使用既有配置。

## 分别选择终审和翻译初稿

科技资讯沿用 Codex Native。动漫和漫展共用编辑配置。以下示例让动漫编辑走 Codex 登录态，初稿通过已有 OpenCode 2 服务生成。仅在希望将资料交给对应模型时启用。

```dotenv
ANIME_AI_BACKEND=codex-native
ANIME_ACP_TRANSPORT=sdk
ANIME_TRANSLATION_RUNTIME=opencode-v2
ANIME_ACP_SOCKET=/run/anime-rss-acp/acp.sock
```

- 动漫服务可选 `http`（未设置时）、`acp`（现有 OpenCode 编辑服务）或 `codex-native`。Codex 在处理进程中运行，需要服务用户自己的 Codex 登录态。可选 `ANIME_CODEX_BIN` 和 `ANIME_CODEX_MODEL`，留空模型名沿用 Codex 默认。设置 `ANIME_ACP_TRANSPORT=direct` 可在该进程内直接使用原生协议。科技进程独立使用 `TECH_ACP_TRANSPORT`。
- `ANIME_TRANSLATION_RUNTIME` 和 `TECH_TRANSLATION_RUNTIME` 各自接受 `off`、`loopback`（默认，需配对应模型名）或 `opencode-v2`。OpenCode 选项会把原文交给已有的 DeepSeek 模型服务，可能消耗额度。启用时在对应进程配置 `ANIME_ACP_SOCKET`，并升级同一台主机上的私有代理。初稿按科技、动漫分开会话。任一段失败则整份草稿作废，终审使用原文。
- `deploy/anime-rss-process.service` 默认依赖 ACP 服务。仅使用 Codex 且不使用 OpenCode 初稿时，独立部署可以从该模板去掉 `Requires=anime-rss-acp.service` 及对应的启动顺序依赖。
- 在实际服务环境运行 `uv run python -m rss_pipeline.news_plan anime` 和 `uv run python -m rss_pipeline.news_plan tech` 预览选择。预览不会验证模型额度或连接私有套接字。
