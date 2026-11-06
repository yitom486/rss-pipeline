# 动漫RSS运行维护

当前沿用SQLite持久任务队列，未引入Redis。原稿、图片元数据、编辑成品、历史版本、批次回执与公开RSS统一按最近15天窗口保留；时间窗口校验、每轮处理前清理和HTTP订阅展示共同生效，默认ANIME_RETENTION_DAYS=15。旧的本机候选仍与推送队列隔离。

## 自动备份与恢复验证

- anime-rss-backup.timer每天03:10 UTC（北京时间11:10，另有最多60秒随机延迟）运行，Persistent=true。
- SQLite backup API读取一致快照，覆盖WAL中已提交的数据，快照切换为独立DELETE日志格式；不直接复制正在写入的数据库文件。
- 每次做integrity_check，再恢复到隔离临时数据库验证结构与资讯数量。验证成功才原子落盘并轮换旧文件，失败不替换、不清理既有备份。
- 自动快照目录：/root/.config/anime-rss/backups/daily，目录0700、文件0600；自动快照文件保留15天。该目录内只轮换anime-*.db，不删除其他目录的手工/部署备份。
- 在线资讯15天窗口与备份文件15天轮换是两个概念：历史快照可能包含在线库已经清理的内容，直到该快照轮换删除。备份目前仅在本机，没有配置异机复制。

手动备份：

```bash
cd /root/rss-pipeline
uv run python -m rss_pipeline.anime_ops backup
```

验证某份快照是否能恢复（不会覆盖线上数据库）：

```bash
uv run python -m rss_pipeline.anime_ops verify-backup --file /path/to/snapshot.db
```

备份成功返回verified=true、articles和文件名。生产库的实际替换恢复应另行维护操作，先停止接收及处理服务；本命令仅在临时数据库做恢复验证。

## 队列和失败监测

anime-rss-monitor.timer每轮结束5分钟后再次检查，不调用模型：

- 待处理达到100条，或最早待处理超过1小时：warning；超过6小时：critical。
- 3条及以上任务处于错误/重试状态：warning。每条整理/网站投递/可选告警发送最多尝试3次（含首次），第3次失败停止自动重试并归档；有失败归档单独提示。当前上游来稿不再按选材评分skip/hold。
- worker正常完成后超过10分钟未再活动，或单次运行超过50分钟：critical；worker报告失败立即critical。
- 备份失败、上次验证成功超过26小时：critical。首次部署没有备份记录时有1小时观察期；没有worker心跳时有50分钟观察期。
- worker计数包含审稿与正文阶段的部分失败，不能仅凭systemd退出码0就判定业务全部成功。任务运行状态写入独立ops表。
- 推送稿的积压时间按第一次上游接收时间计算，接管旧本地候选时不沿用旧发现时间；旧记录从原批次回执回填。

告警持久化并在变化/恢复时写入journal，同一持续告警本机每小时最多提醒一次。外部Webhook默认未配置，不会擅自向其他项目的频道发送通知。

如果后续提供通知目的地，可在私有env配置ANIME_ALERT_WEBHOOK及可选ANIME_ALERT_WEBHOOK_TOKEN。接口要求公开HTTPS、可接收JSON：{"service":"anime-rss","events":[{"event":"alert或resolved","key":"告警类型","severity":"warning或critical","detail":{}}]}。可选令牌通过Bearer头发送，告警正文不带原稿、模型输入或密钥。持续告警最多每6小时提醒一次，发送失败下一轮继续尝试。该通用格式不等于已适配任意聊天机器人的专有消息格式。

手动检查：

```bash
uv run python -m rss_pipeline.anime_ops monitor
journalctl -u anime-rss-monitor.service --since today
systemctl list-timers 'anime-rss-*'
```

## 认证查询接口

- GET /feeds/ingest/status?batchId=URL编码后的批次ID：逐条处理状态、原因和汇总。
- GET /feeds/ops：retentionDays、队列积压、worker运行记录、最新已验证备份、activeAlerts和通知配置状态。

两者复用ingest Bearer认证，公开网站只需要读取原RSS，不应拿到这个令牌。完整契约见ANIME_UPSTREAM_API.md。

## 不变的对接

推送入口、原令牌、模型及high设置、三个订阅地址保持。采集端应只提交最近15天的原稿，过期输入返回422；同一批次仍可幂等重试，但超过15天的回执不再查询。正文图片仍保存URL引用，支持SVG，不包含图片文件备份。


## 可选Slack通知适配

Slack通知不参与ingest入库、模型处理或RSS发布，未配置时只保留本机监测与查询，不阻塞资讯主流程。工作区网址不是发送接口，Incoming Webhook必须在Slack应用中绑定目标频道。

适配支持ANIME_ALERT_PROVIDER=slack，或按hooks.slack.com/services/地址自动识别；发送Slack原生text和plain_text blocks，只有HTTP200且正文ok才确认成功。告警和恢复通知去重、失败下一轮重试，不发送在配置通知前就已结束的旧告警恢复消息，不自动@频道。Webhook URL不进入日志或公开状态接口。

如以后需要启用，在接收机交互终端运行隐藏输入配置命令（不要把Webhook贴进聊天或命令参数）：

```bash
cd /root/rss-pipeline
uv run python -m rss_pipeline.anime_ops configure-slack
```

复制Incoming Webhook到隐藏输入提示即可。配置写入私有env（0600），保持模型及接收令牌，移除旧通用Webhook的Bearer头配置；不自动发送消息。下次监测会加载新配置。可选执行以下命令发送一条明确标记的联通测试：

```bash
uv run python -m rss_pipeline.anime_ops notify-test
```

频道在Slack创建Webhook时选定，无法通过消息payload覆盖。通用Webhook格式继续兼容原实现。本次未配置实际Slack Webhook，也未向任何频道或私信发送消息。
