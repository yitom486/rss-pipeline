# 动漫 RSS：OpenCode 2 ACP 整理后端

## 适用范围

本页说明 ANIME_AI_BACKEND=acp 和可选的 opencode-v2 初稿。Codex Native 与 HTTP 见[配置速查](CONFIGURATION.md)。代理默认通过 Bun 加载 @yitom/acp-client 0.4.9，可设置 ANIME_ACP_TRANSPORT=direct。模板依赖 /root/.bun/bin/opencode2、/root/.local/bin/uv 和 /root/rss-pipeline。客户端 ANIME_ACP_SOCKET 应与服务的 --socket 完全一致。初稿另用 draft-tech 与 draft-anime 会话，不授予编辑工具权限。

## OpenCode 终审

- 固定 `deepseek-v4.1-flash`，出口强制 high；取消 Muse 和全部其他备用模型。429 仍按现有队列策略处理，不能自动切换模型。
- 一个常驻 `anime-rss-acp.service` 持有 OpenCode ACP。`anime` 和 `events` 各复用一个原生会话；所有该频道的核查与编译共用其 ID。同一频道的模型调用串行，不同频道可并行。每个任务明确要求只使用本轮资料。
- 映射文件为 `/root/.local/share/anime-rss/acp-runtime-locked/workspace/channel-sessions.json`，OpenCode 自身数据位于该 runtime 下；均为私有持久目录。重启后以 `session/load` 加载原 ID；加载失败不自动新建。禁止在启动或任务结束时删除会话。
- `anime-rss-acp.service` 使用 `PrivateNetwork=yes`。其 OpenCode 只能访问隔离网络内的本机监听端口，经私有 Unix socket 交给 `anime-rss-model-guard.service`；检查器验证请求的模型 ID，拒绝其他模型，并把合规请求转发到固定的 OpenCode Go endpoint。检查器日志只记录模型、强度与会话 ID，不记录密钥或正文。
- 每篇稿件仅发起一次 `session/prompt`，智能体自行选择是否使用公开资料搜索、公开网页读取和 Bangumi 译名查询工具，再完成整理。工具通过私有 Unix socket 接入 `anime-rss-research.service`，不能绕过模型出口检查；实际取得的资料会供引用核验。ACP 任务等待工具连接后才开始。
- 模型在工具调用前后可能产生多个 DeepSeek 推理请求；这是同一智能体任务的自然回合，不是多次提交稿件或创建新会话。任务失败仍按既有预算重试。
- 两个频道长期复用会话，自动压缩较长上下文而保持原 session ID；摘要模型也受同一 DeepSeek/high 出口限制。历史消息保留在 OpenCode 会话存储中。
- 验证时先保持 `anime-rss-process.timer` 停止。两个频道的真实 DeepSeek 测试及进程重启恢复均不读取生产资讯或发布内容。

## 启动与诊断

先安装 [SDK](NEWS_ARCHITECTURE.md#模型接入与检查)，准备服务账户的 OPENCODE_API_KEY。若 opencode2 不在模板位置，可通过 ANIME_ACP_BINARY 指定。部署 model-guard、research 和 acp 三个单元，最后再启用处理任务。更换安装目录时同步检查 anime_acp.py 中研究工具的绝对路径。仅更改 WorkingDirectory 不会改变该命令。

```bash
systemctl status anime-rss-model-guard.service anime-rss-research.service anime-rss-acp.service
journalctl -u anime-rss-acp.service -n 30 --no-pager
```

确认代理启动成功、私有 socket 路径一致，再检查工作队列。加载旧会话失败时应检查运行目录和服务身份。限流参见[故障说明](ANIME_MODEL_FALLBACK.md)。

## 持续处理与失败归档

push 模式下 work --drain持续保持最多3路，不再每6篇停一次；单条失败立即释放编辑线程，30秒后按重排时间放回队列，已有待处理稿件优先；累计3次失败归档。短期重试由调度器等待并持续接收新任务，不占编辑线程；只剩较长供应商冷却时结束本轮，timer在30秒后继续检查。服务超时设为infinity，调度每30秒写心跳，单次模型/网页请求仍有原有超时保护；不会因为积压超过45分钟而强行杀掉整轮。

整理、网站投递及可选告警发送均最多自动尝试3次（首次计入，共最多两次自动重试）。第三次失败后归档，不再自动调用，保留安全错误日志。等待全局冷却、没有网址/令牌而未发送的任务不消耗尝试次数；网站发送失败不会重新整理已成功成品。历史已超过3次的未完成任务直接归档，不再追加一次。

认证ops显示queue.archived和websiteDelivery.archived；批次state=archived_failed表示停止重试等待排查，settled不等于allPublished。归档并非选材过滤，且原稿/成品/记录继续遵守15天保留窗口。

排查命令（不输出密钥）：

```bash
uv run python -m rss_pipeline.anime failures
```

修复原因后才显式重新启用指定任务，失败历史不删除：

```bash
uv run python -m rss_pipeline.anime requeue --article-id ARTICLE_ID
uv run python -m rss_pipeline.anime_site requeue --event-id EVENT_ID
```

普通--retry-now不会复活已经归档的网站任务。重新接收同一URL也不会自动重置归档预算。
