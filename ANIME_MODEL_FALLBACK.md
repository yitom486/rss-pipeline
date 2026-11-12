# 429临时备用模型与安全诊断

**已停用。** 2026-11-12 用户要求只允许 DeepSeek V4.1 Flash/high，Muse 和所有其他模型均不再使用。此文以下内容仅保留历史，不代表当前生产配置；现行方案见 [ACP 说明](ANIME_ACP.md)。

主模型仍为Go的deepseek-v4.1-flash/high；用户授权备用为同一Go提供方的muse-spark-1.3-contributor/high。使用同一常驻OpenCode2 ACP进程，三路会话上限不变，公开资讯不展示模型身份。

## 切换规则

- 主模型实际返回429或明确用量耗尽时，当前处理尝试结束并计入失败次数，内部记AI_primary_429_fallback_ready；下一次尝试使用备用。不会在一次尝试内隐藏额外模型重试，每篇仍最多3次。
- 主模型至少冷却15分钟；若服务端要求更久，遵守更长的Retry-After。明确额度耗尽且未提供时间时默认至少1小时。
- 冷却后只放一路探测主模型，其余请求继续用备用；探测成功才恢复主模型，失败再次冷却。之前已在途的主模型成功响应不会提前取消新设置的429冷却。
- 备用也返回429时尊重它的冷却，不在两模型之间无限切换。两路冷却期间未发送的请求不会消耗文章尝试次数。
- 普通JSON、正文、引用或权限错误不触发换模型；不会自动选择第三个模型、HTTP后端或其他计费套餐，不改账号隐私设置。

路由状态以0600私有文件持久保存，重启不会立刻忘掉冷却；主备均在每个原生会话设置并核验high。实际使用的模型保存到文章内部model/usage，不在公开正文出现。

私有环境文件中已配置：

```dotenv
ANIME_FALLBACK_MODEL=muse-spark-1.3-contributor
ANIME_MODEL_ROUTING_STATE=/root/.config/anime-rss/model-routing.json
```

## 429诊断

OpenCode原生日志位于专用运行目录data/opencode/log/opencode.log。现有原生日志没有保留这些失败的完整响应，ACP过去只记录安全AI_HTTP_429，因此无法从旧日志断定具体限额。

现在ACP仅提取并记录白名单诊断：HTTP状态、固定错误分类、固定供应方错误码、额度窗口和退避秒数；不记录原始响应正文、请求头、密钥、prompt或思考内容。识别prefill_cap_refused容量拒绝、普通rate limit与GoUsageLimitError额度用尽；解析Retry-After秒数/HTTP日期、retryAfterMs及ACP重试的next时间并传给原有调度。没有服务端提示时沿用保守默认。

2026-11-07查询官方状态页及实时API时，Go的deepseek-v4.1-flash处于degraded，当前事件从北京时间10:09开始。官方网页标注供应方异常，API后续标为延迟；与本机429时段重合，支持服务端波动的判断，但不能将每条历史429都确定归因为同一种限额。

参考：

- https://status.opencode.ai/
- https://status.opencode.ai/api/status
- https://opencode.ai/docs/console/go/

## 已完成验证

最小真实备用推理返回JSON成功，native session实际模型muse-spark-1.3-contributor，effort=high，独立会话完成后清理。原有三次失败历史保留；本次修复后人工恢复4条429归档稿一次，新预算仍最多3次，后续再失败按正常规则归档，不自动无限复活。

单条失败后30秒重新排队，释放处理线程；主模型429切换备用同样占用一次文章尝试，下一尝试在30秒后进入队列，最多3次。更长的服务端冷却继续生效。
