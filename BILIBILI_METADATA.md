# B 站公开分集元数据服务

Base URL：`https://tomy.wutsuu0577.sbs`

`GET /v1/bilibili/media/{mediaId}`，请求头使用 `Authorization: Bearer <BILIBILI_METADATA_TOKEN>`。应由网站后端或 Cloudflare Worker 调用，不把 Token 下发浏览器。

独立进程复用 Python 标准库 ThreadingHTTPServer、现有 HTTPX、SQLite；无需新增依赖。监听 `127.0.0.1:8788`，Caddy 在既有域名仅新增 `/v1/bilibili/media/*` 反代。原资讯服务的 8787 端口、路由和鉴权不变。

## 数据与缓存

只访问固定的两个 B 站公开资料接口；先获取媒体，再使用返回的实际 season_id 获取分集。不提供任意 URL、播放代理、视频下载、Cookie 登录或 iframe 生成。

成功资料保存到独立 `bilibili-metadata.db`，避免改动资讯数据库。缓存 6 小时，首次访问按需获取；保存最近访问时间，供以后增加后台刷新使用，当前未启动定时全量刷新。进程内同 mediaId 请求合并，整体获取并发上限 4，容量等待最多 2 秒。上游连接超时 5 秒，HTTPX 其他阶段超时 15 秒，响应体限制 4 MB，禁止重定向。单次失败冷却 60 秒，防止持续失败时重复轰炸上游。

过期刷新失败时返回旧成功数据，stale=true，updatedAt 保持最后成功时间；没有成功缓存时返回 JSON 错误。上游 API code=-404 才识别 empty；未知错误保守返回 unavailable。HTTP 403/412/429 或明确风控 API code 返回 blocked。HTTP 200 但字段不完整或空分集属于异常，不存成成功结果。

响应头 `X-Metadata-Cache` 为 MISS / HIT / REFRESH / STALE / COALESCED。HTTP 响应不允许中间缓存，资料缓存由服务自身管理。无效 ID 的错误 mediaId 为 null。

## 运维

- systemd 单元：`deploy/bilibili-metadata.service`，已安装为 `bilibili-metadata.service`，开机自启。
- 私有环境文件：`/root/.config/bilibili-metadata/service.env`，权限 0600，保存独立 BILIBILI_METADATA_TOKEN 和 BILIBILI_METADATA_DB。不要提交或输出文件内容。
- 修改私有文件中的 Token 后，执行 `systemctl restart bilibili-metadata.service`。网站 Worker 同步配置该密钥。
- 查看状态：`systemctl status bilibili-metadata.service`。
- 日志：`journalctl -u bilibili-metadata.service`；应用失败日志只包含阶段、HTTP 状态和 API code，不记录鉴权头、Cookie、请求正文或完整上游响应。
- Caddy 改动前备份保存在上述私有目录的 `Caddyfile.before-*` 文件。停止新服务并删除新增反代块即可撤销，无需重启资讯服务。
- 离线验证：`uv run --no-sync pytest -q tests/test_bilibili_metadata.py`。仅使用临时数据库和模拟上游，本机临时 HTTP 端口用于协议测试。

## 2026-11-06 验收

12 项测试通过：不同 mediaId/seasonId、字段映射、顺序、缓存持久化、并发合并、旧数据回退、上游 HTTP/API/响应异常、鉴权和参数检查。

正式 HTTPS 实测 mediaId=1565：HTTP 200，作品《攻壳机动队 S.A.C. 2nd GIG》，26 集，首集 epId=68540。首次 MISS，第二次 HIT，updatedAt 不变；未授权 401，无效 ID 400。重启新服务后仍 HIT，updatedAt 保持 `2026-11-06T17:44:13Z`。原 `/feeds/anime.xml` HTTP 200，RSS 正常，资讯服务 PID 未改变。单次成功仅证明当前可达，不保证长期稳定或视频播放权限。
