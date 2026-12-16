# OpenCode 额度与限流

历史备用模型策略已停用。当前[隔离编辑服务](ANIME_ACP.md)只允许 DeepSeek V4.1 Flash 和 high。切换 SDK 或直连不会更换供应商。

1. 先区分来源网站返回的 `source_HTTP_429` 和模型返回的 `AI_HTTP_429`。查看 `anime status` 输出的 website_requests 与 provider_deferred_until。
2. 等待供应商要求的冷却窗口。明确额度耗尽时检查对应账号，不要通过不断重启 worker 或切换模型重复提交。
3. 查询 `failures`。处理已归档的文章或网站投递时分别按文章 ID、投递事件 ID 手动恢复。网站重试无需重新生成文章。
4. 排查只分享脱敏的时间、状态码和错误分类。不要分享模型日志全文、授权头或完整私有配置。

其他后端通过 [ANIME_AI_BACKEND](CONFIGURATION.md) 显式选择。历史验证结果见 [VALIDATION.md](VALIDATION.md)。
