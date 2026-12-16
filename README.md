# 个人资讯助手

一套仓库，两条可以独立运行的资讯流程。科技新闻通过 Telegram 阅读和追问。动漫、漫展新闻生成 RSS，也可以把成品推送到网站。两边使用各自的 SQLite 数据库和发布配置。

| 想做什么 | 从这里开始 |
| --- | --- |
| 在 Linux 安装、定时运行或更换机器 | [安装与迁移](LINUX_SETUP.md) |
| 服务器采集，家里的电脑翻译 | [本地翻译和 SSH 转发](FLEXIBLE_NEWS.md#本地翻译) |
| 更换编辑模型、开关翻译、调整并发 | [配置速查](CONFIGURATION.md) |
| 另一台机器发原稿，主机编辑发布 | [Cloudflare 和收发方向](CLOUDFLARE.md) · [收稿协议](ANIME_UPSTREAM_API.md) |
| 让网站直接接收成品 | [网站回执与重试](ANIME_SITE_PUSH.md) |
| 排查断更、积压或失败 | [排查步骤](LINUX_SETUP.md#排查断更) · [备份、监控与告警](ANIME_OPERATIONS.md) |

## 数据怎么走

```mermaid
flowchart TD
    S[科技来源] --> T[Codex 临时采集线程]
    T --> D[(rss.db)]
    D --> B[Telegram 阅读与追问]
    L[本机动漫与漫展来源] --> Q[(anime.db)]
    R[外部采集器] -->|POST /feeds/ingest| Q
    Q --> E[选稿与编辑]
    E --> V[已发布版本]
    V --> F[三个 RSS 订阅源]
    V --> W[网站投递队列]
    P[可选翻译初稿] -.-> T
    P -.-> E
```

科技定时任务每轮最多推送六篇，用户对话另用持久线程。动漫可选本机采集 `local`、外部收稿 `push` 或两者并用 `hybrid`。外部来稿由上游选题，本机采集的日本动漫候选还要审核。科技暂时没有公网收稿接口。

## 先检查，再启动

在安装了 Python 3.12+、uv、Bun 的 Linux 主机上，从仓库根目录执行。下列命令安装依赖并预览配置，不发消息、不调用模型。新安装先按[安装指南](LINUX_SETUP.md)配置凭据和对应的 CLI。

```bash
uv sync --frozen
(cd sidecars/acp && bun install --frozen-lockfile --ignore-scripts)
uv run python -m rss_pipeline.news_plan tech --env-file .env.example
uv run python -m rss_pipeline.news_plan anime --env-file anime.env.example
```

`@yitom/acp-client@0.4.9` 负责 SDK 通信。科技使用 Codex Native。动漫可选 HTTP、OpenCode 2 ACP 或 Codex Native。SDK 与直连可独立切换，选择直连不会改用其他模型。翻译初稿独立配置，默认关闭。详见[运行时选择](FLEXIBLE_NEWS.md#分别选择终审和翻译初稿)。

## 科技来源与阅读

`news_refresh` 支持 `all` 和下列来源标识。旧线程若只接受旧标识，可使用 `all`，无需丢弃原会话。URL 去重不能识别所有同一事件的不同报道。

| 类型 | 来源标识 |
| --- | --- |
| 开源与技术社区 | `github`、`hackernews`、`lobsters`、`linuxdo`、`reddit` |
| 工程与个人实践 | `infoq`、`simonwillison` |
| 厂商研究与发布 | `openai`、`anthropic`、`deepseek` |

GitHub Trending 通过 RSSHub 的 `/github/trending/daily/any` 读取。GitHub 凭据只交给 RSSHub。Hacker News 读取官方首页 RSS。Linux DO 如果返回 403，可配置有权访问的 `LINUXDO_FEED_URL`。`uv run python scripts/feed_probe.py` 会联网检查来源，不发送消息。检查厂商候选可用 `uv run python scripts/company_news.py`，加 `--send` 会产生真实投递。

## 在 Telegram 使用

| 入口 | 功能 |
| --- | --- |
| 新闻下的速读、深入解读、技术视角 | 读取原文，按模式继续当前会话 |
| 继续追问 | 选择这篇资讯，然后直接发送问题 |
| `/new 名称` | 新建并切换会话，旧会话保留 |
| `/sessions`、`/switch 编号` | 查看并恢复已有会话 |
| `/models`、`/model 模型名` | 切换当前会话的后续模型，保留上下文 |
| `/preferences` | 查看长期偏好 |
| `/prefer 名称=内容` | 保存偏好；空内容删除 |
| `/saved`、`/latest` | 收藏与最近资讯 |
| `/reports`、`/report 编号` | 持久报告与分页阅读 |
| `/export 编号` | 下载 Markdown 报告文件 |
| `/status`、`/trace 编号` | 查看实际任务状态与执行记录 |
| `/delivery` | 推送状态与异常状态计数 |
| `/stop` | 中断 Codex 生成 |
| `/reset` | 新建会话，不删除旧会话 |

可直接说：“记住我关注 Rust 项目的实现机制”“把这篇文章写成一份详细报告并保存”“根据我的自托管场景分析它的局限”。报告与偏好工具绑定当前用户，不能跨用户访问。

会话在数据库中保存 Codex thread_id。服务重启后使用 `thread/resume` 恢复，不把最近几条聊天拼接冒充长期会话；模型上下文仍可能压缩。长期偏好独立保存，切换到新会话后仍提供给模型。

`/models` 来源是 Codex 目录，不能保证每个条目都对当前账号开放。生成失败会保留原会话，让用户重新选择或重试。

报告可导出 Markdown。当前不支持 PDF、Word 导出或图片、音视频内容理解。

## 动漫与漫展

[来源、选题与订阅](ANIME_RSS.md) · [译名](ANIME_NAME_POLICY.md) · [图文](ANIME_RICH_ARTICLES.md) · [视频](ANIME_VIDEO_HANDOFF.md) · [OpenCode 2 服务](ANIME_ACP.md)。另有独立的 [B 站分集元数据服务](BILIBILI_METADATA.md)。

## 开发和验证

```bash
uv run --offline pytest -q
uv run python scripts/check_codex_protocol.py
```

协议检查需要本机 Codex CLI。完整测试使用模拟模型、临时数据库和本地服务。真实模型权限、来源可访问性和 Telegram 客户端显示需要单独验收。可选示意图依赖全局 diagram-design skill 和 Chromium，见[配置说明](CONFIGURATION.md)。

[架构与扩展](NEWS_ARCHITECTURE.md) · [开发约定](AGENTS.md) · [机器人 Skill](.agents/skills/news-assistant/SKILL.md) · [编辑规范](EDITORIAL_POLICY.md) · [输出格式](OUTPUT_FORMATS.md) · [验证记录](VALIDATION.md) · [路线图](ROADMAP.md)
