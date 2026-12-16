# 配置速查

科技进程默认读仓库根目录 `.env`，可在启动前设置 `RSS_ENV_PATH`。动漫各进程分别读 `--env-file`，默认 `/root/.config/anime-rss/env`。两个示例文件分别为 [.env.example](.env.example) 和 [anime.env.example](anime.env.example)。使用一行一个 `KEY=value`，不加 shell 引号或行尾注释。进程环境优先，包括已设置的空字符串。修改后重启相关常驻进程。

## 科技和 Telegram

| 变量 | 用途及缺省值 |
| --- | --- |
| `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID` | 机器人令牌和授权用户 ID。个人使用请配置本人私聊 ID |
| `RSS_DB_PATH` | 默认项目根目录的 `rss.db`。轮询和定时采集应指向同一库 |
| `CODEX_BIN`、`CODEX_CWD`、`CODEX_MODEL` | 默认 `codex`、仓库根目录、CLI 默认模型。工作目录影响项目指令和 Skill 发现 |
| `TECH_ACP_TRANSPORT` | 默认 `sdk`。`direct` 直接连接 Codex App Server |
| `NEWS_FETCH_WORKERS` | 默认 4，范围 1–8，控制来源读取并发 |
| `RSSHUB_BASE`、`LINUXDO_FEED_URL` | 默认 `http://127.0.0.1:1200` 和官方 latest.rss |
| `NEWS_PROVIDER` | 旧翻译入口的选择器，不能切换定时采集智能体 |
| `NEWS_DIAGRAM_STYLE` | 留空先确认风格。可用 `default` 或 `blue` |

生成示意图时在 Codex 用户环境安装 [diagram-design](https://github.com/cathrynlavery/diagram-design)，执行 `uv run playwright install --with-deps chromium`，并准备中文字体。图稿在本地渲染，转为 PNG 后随消息发送。旧线程工具列表可能不含新增工具。

## 动漫与漫展

| 变量 | 用途及缺省值 |
| --- | --- |
| `ANIME_INTAKE_MODE` | `local` 默认，`push` 只处理上游，`hybrid` 混合。详见[队列规则](FLEXIBLE_NEWS.md) |
| `ANIME_PUBLIC_BASE_URL` | 服务默认 `http://localhost:8787/feeds`，公开部署填真实 HTTPS 地址并保留 `/feeds`。CLI 的 `--base-url` 优先 |
| `ANIME_INGEST_TOKEN` | 接收原稿、查询批次和运维状态共用的私有令牌。空值关闭这三个入口 |
| `ANIME_RETENTION_DAYS` | 默认 15，范围 1–365。缩短会影响清理和可查询窗口 |
| `ANIME_AI_BACKEND` | 未设置用 `http`，还可选 `acp` 或 `codex-native`。示例文件显式选择 Codex |
| `ANIME_CODEX_BIN`、`ANIME_CODEX_MODEL` | 默认 `codex` 和 CLI 默认模型。使用启动用户自己的 Codex 登录态 |
| `ANIME_ACP_TRANSPORT` | 默认 `sdk`，可选 `direct`。原生编辑由 work 读取，OpenCode 由代理进程读取 |
| `OPENCODE_API_KEY`、`OPENCODE_BASE_URL` | HTTP 编辑需要密钥与 HTTPS 接口。OpenCode 代理也需要密钥，代理固定模型和出口 |
| `ANIME_MODEL`、`ANIME_REASONING` | HTTP 默认 deepseek-v4.1-flash 和 high。隔离 ACP 只允许该组合 |
| `ANIME_ACP_SOCKET` | 代理客户端默认 `/root/.local/share/anime-rss/acp.sock`。使用随附 systemd 模板须显式改为 `/run/anime-rss-acp/acp.sock` |
| `ANIME_CONCURRENCY`、`ANIME_RICH_REQUIRED` | push 工作线程默认 3。设 `ANIME_RICH_REQUIRED=1` 要求结构化正文。服务模板有环境覆盖 |
| `ANIME_SITE_WEBHOOK_URL`、`ANIME_SITE_WEBHOOK_TOKEN` | 网站成品 HTTPS 接口与专用令牌，和收稿令牌分开 |
| `ANIME_SITE_WEBHOOK_FORMAT`、`ANIME_SITE_SIGNING_SECRET` | 默认单事件，可显式选择 `batch_v1`。可选签名约定见[网站协议](ANIME_SITE_PUSH.md) |
| `ANIME_ALERT_WEBHOOK`、`ANIME_ALERT_WEBHOOK_TOKEN` | 可选外部告警，见[运维](ANIME_OPERATIONS.md) |

## 初稿和运行时

`TECH_TRANSLATION_RUNTIME` 和 `ANIME_TRANSLATION_RUNTIME` 分别控制两条流程。默认 `loopback` 只在设置同前缀的 `TRANSLATION_MODEL` 后启用。`TRANSLATION_PORT` 默认 11434。`off` 明确关闭。`opencode-v2` 通过私有代理使用远程模型，可能消耗额度，需在调用进程设置正确的 `ANIME_ACP_SOCKET`。

`news_plan` 只读进程环境和显式传入的文件。`agent.installed` 检查 Bun、桥接文件与 SDK 版本，无法证明 CLI 登录、模型权限、网络和真实投递成功。`editor=acp` 时还要核对代理进程自己的环境。
