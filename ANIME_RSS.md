# 动漫与展会 RSS 试运行

采用 OpenCode **v2** 官方 Go 网关，模型 `muse-spark-1.3-contributor`，思考等级 `medium`。本机 CLI 为 v2.0.32。资讯处理通过受限 HTTP 推理请求，不启动具有文件和终端权限的编码 agent。

## 订阅

- 日本动漫：<https://tomy.wutsuu0577.sbs/feeds/anime.xml>
- 国内展会：<https://tomy.wutsuu0577.sbs/feeds/events.xml>
- 综合：<https://tomy.wutsuu0577.sbs/feeds/all.xml>

RSS 2.0 的 description 与 content:encoded 均包含中文摘要、AI 背景与解读、原始标题、来源链接及模型标注。日文等外语翻译并摘要；中文保留原始标题，只摘要整理。未取得正文时标注资料范围；没有依据的背景不补造。来源与 AI 文本转义后输出。

## 已接入与限制

- Anime! Anime!：官方 RSS 1.0/RDF，优先读取正文；也包括游戏、声优等 ACG 内容。
- Aniplex：发行方官方公告列表，保留作品名与公告标题；来源只标日期时明确说明没有精确发布时间。只覆盖其自身公告，并非所有日本动画。
- Anime Hack：映画.com旗下动画专业新闻栏目，解析标题、摘要与日本时区发布时间，过滤实写栏目。
- MANTANWEB：直接读取动画专栏，避免把综合娱乐新闻全部送入队列；不采用空的index.rss。
- Anime News Network：英文媒体补充源，过滤到Anime/Industry分类；按英文翻译摘要，明确标为媒体报道。
- Comic Natalie：配置官方 Atom。独立探测曾 HTTP 200，正式采集返回 HTTP 405；单独记录故障，继续其他来源，尚不能认定稳定接通。
- ChinaJoy：按官网正常匿名游客流程取得临时凭证，读取官方新闻栏目 19095。凭证仅在内存使用。筛选 ChinaJoy、ComicJoy、漫展、展会、华服、开票、延期与取消标题，正文通过官网 CMS 获取。发布时间按 Asia/Shanghai 解析。
- 次元黄页：读取公开全国列表前3页，筛选尚未结束的动漫、同人等活动，保存日期、地区、场馆及列表状态。身份按活动编号保持稳定，实际来源链接指向相应分页。
- 高校动漫网：读取尚未结束的活动列表前3页，以活动标题过滤无关展览；活动日期不当作公告发布日期。
- ComiDay：已接入官网公告列表，当前可读公告超出30天窗口，状态标为stale，不补发旧闻。
- B 站会员购返回 412，COMICUP 返回 400，动漫节官网超时，旧 CICF 官网资讯停在 2019 年；未将这些列为有效来源。
- TOHO animation、Animate Times、Pony Canyon本服务器探测403，未加入已接通日本来源。

## 日本动漫选稿

面向普通动漫资讯网站，采用新闻与专题的编辑标准，不需要Hacker News的投票或热榜。日本频道包含日文来源及英文媒体补充。

每次最多把20条未审核候选的标题、来源摘要和来源性质交给同一OpenCode v2模型；优先新作/续作、档期、PV、重要制作变更与有实质信息的采访。降低普通周边、促销、餐饮联名、纯榜单、无关游戏的优先级；冷门新作也可入选，不强求凑数。

每条保存publish/skip/hold、0–100编辑评分、分类、简短理由、重复关系、模型与审核时间。评分至少65且明确publish的日本候选才进入正文读取和摘要生成；按价值优先并兼顾来源。重复对照包含同批候选、最近20条已发和20条已入选内容，是AI辅助判断，不保证完全语义去重。

完整批次验证通过才保存决策；未知ID、缺漏、重复ID、非法评分等整批拒绝。审核失败退避重试，期间不直接放行未审核日本稿；国内队列仍可处理。skip/hold不自动重复送审；已发布历史内容继续保留到30天窗口到期。理由与评分来自标题及来源摘要，不代表独立事实核查或全文质量认证。

来源类型区分发行方官方公告与媒体报道。严格区分续作制作决定、新企划、周年活动、重播与商品公告，不将周年或重播误译为续作确定。新闻事实与AI解读仍分开显示。

次元黄页与高校动漫网是第三方聚合来源，条目固定标注“待主办方核实”，显示首次收录时间，不声称主办方刚刚官宣；不发布未核实票价，发现标题“免费”与列表收费记录冲突时单独提示。前3页与标题筛选不等于全国完整覆盖。跨站同一活动尚未模糊合并，可能重复；城市专属订阅和票务结构化尚未实现。

国内条目的标题、摘要、活动时间、地区、场馆、状态变化会生成新版本；ChinaJoy还检查30天内公告正文。旧版连同AI结果保存30天，新版用新GUID发布并标注资料更新。新版AI失败时旧版继续可读；新版本有自己的30天保存窗口。来源未实际提供的变更不能推断，其他网站未进入列表的改动也无法保证发现。日本资讯继续按URL去重。

## 存储与额度

- 独立 SQLite：`/root/rss-pipeline/anime.db`，不访问原 Telegram 数据库。保存标题、来源摘要、正文素材、发布时间、首次发现时间、中文编译、背景解读、模型、用量、处理时间、重试次数和安全错误码。
- 保存 30 天，采集时清理过期内容，HTTP 查询同时应用时间窗口。初次发现已过期、未来时间或未知时间条目不发布。
- 同一版本成功后不重复调用 AI；失败从五分钟起指数退避，最长24小时。默认每次最多处理三篇，兼顾不同频道和来源，防止大量新活动挤占其他来源。单篇最多输出4500 tokens，正文输入最多14000字符。
- 新增每轮至多一次日本选稿批处理，单批最多6500输出tokens；审核通过后才有单篇生成调用，默认最多三篇。批次usage只记录一份，不按候选条目重复累计。
- 日本来源每15分钟检查，国内来源每12小时检查；源级调度基于数据库记录，进程重启不会重置频率。失败来源最多每小时重试一次（日本仍15分钟）。后台每15分钟唤醒，也可继续处理已入队的新活动；不意味着重复抓取国内来源。订阅端有自己的刷新周期。开票窗口与临近展会的单独加速监测尚未启用。
- 密钥在 `/root/.config/anime-rss/env`，目录 0700、文件 0600，不进入 Git、RSS 或日志。可调整 `OPENCODE_BASE_URL`、`ANIME_MODEL`、`ANIME_REASONING`、`ANIME_RETENTION_DAYS`。
- Contributor 数据政策遵循供应商条款；仅发送公开来源资料和编辑指令，不发送服务器配置、密钥或个人会话。
- 当前没有 PostgreSQL 后端；单机试运行使用 SQLite，增加多节点或大量并发写入时再迁移存储层。

## 运维

```bash
cd /root/rss-pipeline
uv run python -m rss_pipeline.anime status
uv run python -m rss_pipeline.anime collect
uv run python -m rss_pipeline.anime collect --collect-channel events --force
uv run python -m rss_pipeline.anime review --review-limit 20
uv run python -m rss_pipeline.anime run --limit 3 --base-url https://tomy.wutsuu0577.sbs/feeds
uv run python -m rss_pipeline.anime publish --base-url https://tomy.wutsuu0577.sbs/feeds
systemctl status anime-rss-web anime-rss-collect.timer
journalctl -u anime-rss-collect.service -n 30 --no-pager
```

collect不调用AI；默认遵守源级频率。review只做日本选稿，不生成新资讯正文；`--review-limit`控制每批候选数。run先采集、选稿，再处理有限篇正文；`--process-channel events`只处理展会，不额外审核日本队列。publish仅重建本地XML。命令共享采集锁，HTTP服务独立只读。

`--sources /path/to/sources.json` 接收 name/url/channel 数组，channel 为 anime 或 events，可接入其他公开 RSS/Atom/RDF。`import-feed --file /path/to/events.xml --channel events --source-name 主办方` 可导入有明确来源的本地 feed，再通过 run 处理。

部署模板在 deploy/anime-rss-*。HTTP 仅监听 127.0.0.1:8787，Caddy 转发 /feeds/*，只开放三个 XML 地址及内部健康检查，不开放数据库、目录或生成接口。支持 ETag、条件请求、五分钟缓存。健康检查表示进程存活，来源新鲜度应看 status 和采集日志。

试运行采用服务器已有域名。Caddy 修改前备份在 `/root/rss-deploy-backups/anime-rss-20261105T135658Z/`。更换域名需同步调整 Caddy 与两个 service 的 base-url，并保持旧地址重定向。尚未接入 Telegram 频道，需明确目标与权限；RSS 应用可直接订阅。

## 验证与文档

离线测试覆盖三种 feed 格式、日期与时区、过期清理、去重、AI 失败与退避、正文降级、RSS 转义、私网重定向拒绝、来源故障隔离、HTTP 条件请求和过期过滤、游客流程及频道调度。真实测试使用用户授权的 OpenCode Go 密钥和公开资讯，不发送 Telegram。

[OpenCode v2 接口](https://dev.opencode.ai/v2/docs/console/harnesses) · [Go 模型与额度](https://dev.opencode.ai/v2/docs/console/go/)
