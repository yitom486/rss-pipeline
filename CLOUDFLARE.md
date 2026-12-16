# Linux 采集器与 Cloudflare 对接

先确定传输的内容。原稿和成品走不同的接口、凭据和重试流程。

| 方向 | 接收端 | 内容 |
| --- | --- | --- |
| Linux 采集器 → 资讯服务 | `POST /feeds/ingest` | 动漫、漫展原稿，由服务入库编辑 |
| 资讯服务 → 网站或 Worker | 网站提供的 HTTPS POST | 已编辑的 HTML、Markdown 与图片引用 |
| 网站或订阅器 → 资讯服务 | `GET /feeds/all.xml` 等 | 读取最近已发布版本 |

Linux 电脑可以直接运行整套动漫服务，编辑完成后主动推送给 Worker。这种方式只需出站 HTTPS，电脑休眠时采集、编辑和重试也会暂停。如果电脑仅采集，常在线主机负责编辑，则使用下面的收稿流程。仓库提供收稿端和协议，独立采集器需自行构造批次。`collect` 只写本机库。

## 让外部采集器提交原稿

1. 在接收端设置 `ANIME_INTAKE_MODE=push` 或 `hybrid`，生成独立的 `ANIME_INGEST_TOKEN` 并安全交给采集端。令牌放入 serve 实际读取的环境，设置 `ANIME_PUBLIC_BASE_URL=https://news.example.com/feeds`。示例域名须替换。
2. 按[安装指南](LINUX_SETUP.md)初始化数据库，启动 serve 和 work。先检查 `curl -fsS http://127.0.0.1:8787/healthz`。返回 ok 只证明 HTTP 服务可访问。
3. 如果需要通过 Cloudflare Tunnel 公开服务，在同一主机运行 cloudflared，按[官方发布应用指南](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/routing-to-tunnel/)将自有域名指向 `http://127.0.0.1:8787`。容器中的回环地址属于容器自身。仅开放所需路径，认证接口禁用缓存，保留 Authorization、请求体与查询参数。不要把模型端口或数据库公开。
4. 按[收稿契约](ANIME_UPSTREAM_API.md)生成 `batch.json`。每批 1–50 条、最大 2 MiB，使用原始发布时间。请用测试环境验证，成功请求会进入真实编辑队列。

以下命令从环境读取令牌，使用 curl 配置输入避免令牌出现在进程参数。替换域名，先在私有终端设置变量，关闭 shell 跟踪。

```bash
base=https://news.example.com/feeds
printf 'header = "Authorization: Bearer %s"\n' "${ANIME_INGEST_TOKEN:?}" |
  curl --config - --fail-with-body -H 'Content-Type: application/json' \
    --data-binary @batch.json "$base/ingest"
printf 'header = "Authorization: Bearer %s"\n' "${ANIME_INGEST_TOKEN:?}" |
  curl --config - --fail-with-body --get --data-urlencode 'batchId=替换为原批次编号' "$base/ingest/status"
```

首次接收返回 202，同一批原样重试返回 200。超时先查状态，重试保留原 batchId 和请求体。接收成功后还要确认编辑完成和 RSS 或网站回执。401 检查 Bearer，503 检查令牌配置及存储，413 拆批，422 检查字段和时间窗口。若收到 HTML 挑战页，核对边缘访问规则与机器身份配置。

## 直接把成品交给 Worker

先取得接收端的协议和确认格式。设置 `ANIME_SITE_WEBHOOK_URL` 与独立的 `ANIME_SITE_WEBHOOK_TOKEN`。仅当网站实现批次协议时选择 `ANIME_SITE_WEBHOOK_FORMAT=batch_v1`。启动网站投递计时器，使用 `uv run python -m rss_pipeline.anime_site status` 检查本机队列，非默认路径须补齐 `--db` 和 `--env-file`。网站需自行按 GUID 去重并处理过期。详见[回执与重试](ANIME_SITE_PUSH.md)。仓库不包含网站 Worker 的部署实现。
