# 成品资讯推送接入

上游仍推原稿到 `/feeds/ingest`，本机沿用现有 ACP 编辑流程。新稿整理成功后，成品与发送任务在同一 SQLite 事务保存，立即尝试 POST 到网站；独立任务每30秒检查失败重试。RSS 地址继续可订阅、补拉。

已接通网站 `https://celadon-news-sync.yezhe1547.workers.dev/feeds/push`，私有配置 `ANIME_SITE_WEBHOOK_FORMAT=batch_v1`。令牌保存在本机0600环境文件的 ANIME_SITE_WEBHOOK_TOKEN，对应网站 NEWS_PUSH_TOKEN，不进入 Git。真实资讯首次发送及同 GUID 重推均获 HTTP200 确认；页面实际渲染仍以网站端为准。

## 当前网站协议（batch_v1）

POST 请求为 `{batchId: eventId, items: [item]}`；每次发送一条成品，满足网站每批1–50条限制。item 保留 channel、title、sourceUrl、publishedAt、images 等字段，`guid` 使用稳定 RSS GUID，`link` 为 sourceUrl，`contentHtml`/`contentMarkdown` 对应成品正文。无封面时省略 coverUrl，避免网站拒绝 null。

网站返回 `{ok:true, batchId:原批次ID, received:1, skipped:0}`；发送器验证 ok、batchId、received 后记录成功。同 GUID 可安全重推，失败仍用同一批次ID及GUID。事件版本作为字段一并提供，但网站是否按版本拒绝旧更新尚未独立验收。网站应按自身规则处理15天过期；本机清理不等于自动删网站副本。

以下为原通用单事件协议说明，默认保留以便兼容；当前网站通过 batch_v1 适配，不要求实现下面的单事件确认格式。

## 网站需要提供的接口

提供公网 HTTPS POST 接口，例如网站自己的 `/api/news/ingest`，接受 JSON。网站为此接口生成独立 Bearer token，不使用模型 API key 或原稿 ingest token。

请求头：`Authorization: Bearer <网站令牌>`、`Idempotency-Key: <eventId>`、`X-Anime-Timestamp: <Unix秒>`。

```json
{
  "eventId": "evt_…",
  "event": "article.published",
  "version": 1793952000000000,
  "emittedAt": "2026-11-06T08:00:00Z",
  "article": {
    "id": "urn:sha256:…",
    "channel": "anime",
    "title": "整理后的中文标题",
    "sourceUrl": "https://原报道地址",
    "sourceName": "原报道媒体",
    "publishedAt": "2026-11-06T07:00:00Z",
    "processedAt": "2026-11-06T08:00:00Z",
    "updatedAt": "2026-11-06T08:00:00Z",
    "expiresAt": "2026-11-21T07:00:00Z",
    "coverUrl": "https://图片地址",
    "markdown": "## 资讯摘要\n\n正文\n\n## 背景与解读\n\n正文",
    "html": "<h2>资讯摘要</h2><p>正文</p>",
    "images": [{"url": "https://图片地址", "alt": "原报道配图", "role": "cover"}],
    "references": []
  }
}
```

`channel` 为 `anime` 或 `events`。空封面为 null，图片是原始地址引用，支持 SVG，没有读取图片画面就不编造图注。摘要、背景与解读、来源、资料不足说明及参考链接均在正文中，不展示模型身份。网站按自身展示规则清理 HTML/Markdown；图片地址不代表已经转存到网站对象存储。

网站以规范化 `sourceUrl` 为主键更新资讯，同时记录 eventId 防重复；只接受比当前版本更大的 version，防止旧消息重试覆盖新内容。article.id 对应 RSS GUID，部分展会更新可能产生新 GUID，因此不能只靠 GUID 去重。不要改变原报道 publishedAt 来制造新消息；可以用 updatedAt 做更新提示。

数据库事务提交成功后返回 200/201/202 及下面 JSON，字段必须与请求相符。重复事件或过期版本无需重复写入，但仍返回收到的 eventId/articleId/version，可额外标记 ignored=true。只有实际持久保存才确认，不要仅接收进内存就返回成功。

```json
{"ok":true,"eventId":"evt_…","articleId":"urn:sha256:…","version":1793952000000000}
```

网站写库后刷新列表/详情缓存，前端即可看到新稿，不必等待 RSS 轮询。网站可以继续轮询 RSS 作补充，同样按 sourceUrl 去重。网站需自行按 expiresAt 清理或下架；发送端清理数据库不会自动删除网站已保存的副本。

如配置 `ANIME_SITE_SIGNING_SECRET`，还会发送 `X-Anime-Signature: sha256=<hex>`，计算方式为 HMAC-SHA256(secret, timestamp + "." + 原始请求字节)。接收方使用恒定时间比较签名，允许时间偏差约5分钟。Bearer 始终必需。

## 接收机配置

在 `/root/rss-pipeline` 运行以下命令，交互输入网址和隐藏的令牌；写入私有0600环境文件，保留原有模型和上游凭据。不要把密钥放进聊天或 Git。

```bash
uv run python -m rss_pipeline.anime_site configure
systemctl restart anime-rss-web.service
uv run python -m rss_pipeline.anime_site deliver --retry-now
uv run python -m rss_pipeline.anime_site status
```

已有长时间运行的 worker 会在下一轮启动时读取新配置。定时发送任务每次启动会重新读取，无需重启 ACP。

历史上游成品可以显式入队，不重新生成内容，也不默认发送全部旧本地采集记录：

```bash
uv run python -m rss_pipeline.anime_site enqueue --limit 20
```

每个投递事件最多自动尝试3次（含首次），第3次失败后归档并保留快照与错误历史；失败后重试原始事件快照，失败后30秒重新排队，遵守更长的 Retry-After（最长24小时）。单条数据或确认格式出错只延后这一条，继续发送其他成品；网络故障、鉴权失败、429、重定向或服务端5xx按目的地统一冷却，避免批量轰炸。发送租约120秒，进程中断后可恢复；超时可能已被网站保存，因此网站幂等写入不可省略。只接受精确 JSON 确认，不跟随重定向，也不把 HTTP200 登录页当成功。

任务与资讯最多保留15天，过期任务不再发送。`/feeds/ops` 的 websiteDelivery 和批次状态的 siteDelivery 单独表示网站投递情况，RSS 已发布不等于网站已接收。待推送、失败及最后成功时间可查询；目的地配置后持续失败会进入本机现有告警监测。

## 多进程与版本顺序

同一 article_id 的多个待发版本按 version 先后领取。旧版正在发送或等待重试时，新版保留在队列中。旧版确认成功、到期或达到尝试上限归档后，新版在下一轮可领取。单篇稿件的重试不阻塞其他稿件。不同 article_id 的同一来源仍由网站按规范化 URL 和版本判断先后。

每次领取前重新检查目的地冷却和事件有效期。即使第一批请求尚未结束，后续领取也遵守新出现的冷却。并发成功不会清除其他请求设置的有效冷却，较短的冷却不能缩短较长的等待。请求超出 120 秒并被其他进程接管后，旧回执不再改变数据库状态、失败计数或告警。网络中已经发出的请求仍可能到达网站，网站需要继续校验事件幂等性和版本。

batch_v1 成功回执中的 received 必须是 JSON 整数 1。布尔值、字符串和浮点数都不会被当作确认。单事件确认中的 version 同样要求整数。
