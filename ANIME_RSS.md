# 动漫与展会 RSS 服务

当前采用上游推送原稿 → 本机现有模型整理发布 → 网站订阅RSS。接入地址、认证、JSON契约和重试约定见[上游接口说明](ANIME_UPSTREAM_API.md)。本机采集定时器已停用，以下来源抓取能力保留供维护参考；不再作为当前定时入稿方式。

另已加入[成品主动推送](ANIME_SITE_PUSH.md)：处理完成后持久入队并发送网站，失败独立重试，RSS继续保留。已通过 batch_v1 接通网站 HTTPS 接口并获真实稿件及重推确认；令牌仅保存在私密配置中。

内容整理现已切换为常驻 **OpenCode 2 ACP**（本机v2.0.32），继续使用Go的`deepseek-v4.1-flash`与high。接收、数据库及RSS发布由本程序负责；ACP在独立目录运行专用资讯编辑agent，允许受限公开网页核查，禁止本机文件、终端与子代理。部署与验收见[ACP说明](ANIME_ACP.md)。

处理现为同一调度进程中的3个编辑线程，复用单个OpenCode ACP进程的3个独立会话。每轮总容量6篇，每篇完成后立即推送；任务不按选材价值过滤。并发不会绕过模型限流或译名/引用核验，失败稿仍保留重试。

## 订阅

- 日本动漫：<https://tomy.wutsuu0577.sbs/feeds/anime.xml>
- 国内展会：<https://tomy.wutsuu0577.sbs/feeds/events.xml>
- 综合：<https://tomy.wutsuu0577.sbs/feeds/all.xml>

RSS 2.0的description与content:encoded展示“资讯摘要”“背景与解读”、原始标题、来源和实际用到的参考资料。公开内容不显示模型名、供应商、AI解读/AI生成等身份标签；这些信息只留在内部运行记录。日文等外语翻译摘要，中文保留原标题。正文自然分段，不凑字数、套模板或反复用“推测”开头；没有实质背景或见解时允许留空，不输出占位句。原文事实、资料限制和解读仍明确区分。

## 中文译名与补充资料

选中日本动漫稿后，先根据已取得的新闻资料生成受限核查计划：最多2个作品名、2条网页查询，查询锚点必须出现在新闻素材中。官方中文名优先；没有可核对的官方名时使用常用译名，并保留原始标题供核对。

作品名使用Bangumi公开API查询，只采纳日文原名精确匹配且中文名不歧义的结果，标记为社区常用译名，不冒充官方认证。作品名近似、不同季或冲突译名不强行匹配。专业职务、公司、原作等与新闻有关的背景，可通过Exa公开MCP检索并补读公开网页；付费托管搜索未启用，不改变OpenCode套餐或隐私设置。

同一作品名成功查询缓存7天，网页查询成功结果缓存3天，失败或限流缓存1小时。每篇最多尝试补读4个页面；正文最多保留4500字符。补读遵守公开URL检查与跳转限制。只取得检索摘要时记录为search_excerpt，不声称读过全文。中文漫展列表不触发无关的日本术语检索。

研究记录按文章保存，失败不伪造背景。生成内容引用的source_id必须存在于实际取得的资料中；新采用译名必须能在对应资料中找到。引用链接由程序生成，未知来源或凭空译名拒绝发布并重试。模型返回的链接不直接信任。公开RSS只列实际采用的参考资料，保留社区译名的来源性质。

Exa公开免密服务有免费速率限制，不保证每篇都能取得补充资料；失败时保留原名或仅按新闻来源编写。high参数是推理设置，不代表事实自动准确。参考：[Exa MCP官方说明](https://exa.ai/docs/get-started/exa-mcp)、[Bangumi API](https://bangumi.github.io/api/)。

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
- ComiDay：已接入官网公告列表，当前可读公告超出15天窗口，状态标为stale，不补发旧闻。
- B 站会员购返回 412，COMICUP 返回 400，动漫节官网超时，旧 CICF 官网资讯停在 2019 年；未将这些列为有效来源。
- TOHO animation、Animate Times、Pony Canyon本服务器探测403，未加入已接通日本来源。

## 上游来稿处理

选题由用户及上游决定。本机对收到的有效原稿逐条进行译名核查、翻译、摘要、背景与解读，生成后发布RSS并主动推送网站，不再进行价值评分、语义选稿、搁置或跳过。历史 skip/hold/error 选稿记录不再阻挡推送来稿，也不再消耗模型调用重新审核。按上游接收时间依次处理，不限制每轮仅一条漫展或旧稿；每轮总处理上限和失败重试保留。去重、接口字段校验、15天保留和真实资料核验继续生效。

## 历史本地采集选稿（当前推送模式停用）

面向普通动漫资讯网站，采用新闻与专题的编辑标准，不需要Hacker News的投票或热榜。日本频道包含日文来源及英文媒体补充。

CLI默认每次最多审核20条候选，线上worker每批12条；标题、来源摘要和来源性质交给同一OpenCode v2模型。优先新作/续作、档期与重要制作消息；正常收录声优、采访、制作幕后、音乐、上映见面会、展览、周年、重播与单集实质预告。有明确作品关联、新绘视觉、企划特色或时间地点的联名、周边和主题咖啡店也可入选，有明确统计口径的榜单可作轻资讯；继续跳过重复、无关内容、纯折扣抽奖导购和缺乏依据的传闻，不强求凑数。

每条保存publish/skip/hold、0–100编辑评分、分类、简短理由、重复关系、模型与审核时间。评分至少55且明确publish的日本候选才进入正文读取和摘要生成；通过门槛后按原始发布时间优先，兼顾来源。重复对照包含同批候选、最近20条已发和20条已入选内容，是AI辅助判断，不保证完全语义去重。

完整批次验证通过才保存决策；未知ID、缺漏、重复ID、非法评分等整批拒绝。审核失败退避重试，期间不直接放行未审核日本稿；国内队列仍可处理。同一选稿规则版本的skip/hold不反复审核；规则升级时，最近24小时、未发布且未标记为重复的旧版skip/hold重新审核一次，保留已发稿和已知重复判断；已发布历史内容继续保留到15天窗口到期。理由与评分来自标题及来源摘要，不代表独立事实核查或全文质量认证。

来源类型区分发行方官方公告与媒体报道。严格区分续作制作决定、新企划、周年活动、重播与商品公告，不将周年或重播误译为续作确定。新闻事实与背景解读分区显示。

次元黄页与高校动漫网是第三方聚合来源，条目固定标注“待主办方核实”，显示首次收录时间，不声称主办方刚刚官宣；不发布未核实票价，发现标题“免费”与列表收费记录冲突时单独提示。前3页与标题筛选不等于全国完整覆盖。跨站同一活动尚未模糊合并，可能重复；城市专属订阅和票务结构化尚未实现。

国内条目的标题、摘要、活动时间、地区、场馆、状态变化会生成新版本；ChinaJoy还检查15天内公告正文。旧版连同AI结果保存15天，新版用新GUID发布并标注资料更新。新版AI失败时旧版继续可读；新版本有自己的15天保存窗口。来源未实际提供的变更不能推断，其他网站未进入列表的改动也无法保证发现。日本资讯继续按URL去重。

## 存储与额度

- 独立 SQLite：`/root/rss-pipeline/anime.db`，不访问原 Telegram 数据库。保存标题、来源摘要、正文素材、发布时间、首次发现时间、中文编译、背景解读、模型、用量、处理时间、重试次数和安全错误码。
- 保存 15 天，采集时清理过期内容，HTTP 查询同时应用时间窗口。初次发现已过期、未来时间或未知时间条目不发布。
- 同一版本成功后不重复生成；失败从五分钟起指数退避，最长24小时。CLI默认每次最多处理三篇；线上独立worker每轮最多六篇；上游来稿按接收顺序处理，跨频道共用容量，不再受旧动漫稿或国内活动单篇限制。单篇最终生成最多18000 tokens，正文输入最多14000字符；日本稿另有最多6000 tokens的核查计划调用和有界网页检索。
- 当前推送模式不运行日本选稿批处理，原稿直接进入整理流程。历史本地选稿单批最多16000输出tokens。high实测有较多推理token，原9000预算曾返回incomplete，已增大预算；预算是上限，并不要求正文增长。单次HTTP读取超时300秒，采集服务总超时5分钟，独立处理服务总超时45分钟。高思考仍可能失败，保留旧文或待处理状态，不发布半截结果。批次usage只记录一份，不按候选条目重复累计。
- 日本来源每15分钟检查，国内来源每12小时检查；源级调度基于数据库记录，进程重启不会重置频率。失败来源最多每小时重试一次（日本仍15分钟）。采集后台每15分钟唤醒，内容处理在上一轮结束60秒后继续；不意味着重复抓取国内来源。订阅端有自己的刷新周期。开票窗口与临近展会的单独加速监测尚未启用。
- timer有0–30秒随机延迟，日本来源的15分钟到期判断预留45秒容差，避免相邻触发早1秒导致整轮跳过。采集与模型处理使用独立锁，长时间生成不占用采集锁；抓取候选、审核入选和生成发布是不同状态，不保证每15分钟都有新文章。
- 密钥在 `/root/.config/anime-rss/env`，目录 0700、文件 0600，不进入 Git、RSS 或日志。可调整 `OPENCODE_BASE_URL`、`ANIME_MODEL`、`ANIME_REASONING`、`ANIME_RETENTION_DAYS`。
- 模型及搜索仅接收公开来源资料、检索词和编辑指令，不发送服务器配置、密钥或个人会话；模型名称和用量留在内部数据库，不输出到RSS。
- 当前没有 PostgreSQL 后端；单机试运行使用 SQLite，增加多节点或大量并发写入时再迁移存储层。

## 运维

```bash
cd /root/rss-pipeline
uv run python -m rss_pipeline.anime status
uv run python -m rss_pipeline.anime collect
uv run python -m rss_pipeline.anime collect --collect-channel events --force
uv run python -m rss_pipeline.anime review --review-limit 20
uv run python -m rss_pipeline.anime work --limit 6 --review-limit 12 --base-url https://tomy.wutsuu0577.sbs/feeds
uv run python -m rss_pipeline.anime publish --base-url https://tomy.wutsuu0577.sbs/feeds
uv run python -m rss_pipeline.anime rewrite --article-id ARTICLE_ID --base-url https://tomy.wutsuu0577.sbs/feeds
systemctl status anime-rss-web anime-rss-collect.timer anime-rss-process.timer
journalctl -u anime-rss-collect.service -n 30 --no-pager
```

collect不调用AI；默认遵守源级频率。review只做日本选稿，不生成新资讯正文；`--review-limit`控制每批候选数。run先采集、选稿，再处理有限篇正文；`--process-channel events`只处理展会，不额外审核日本队列。publish仅重建本地XML。当前push模式下work不抓取来源、不选稿审核，直接按接收顺序处理原稿直至本轮容量用完。采集与处理分别持有collect/process锁，run兼容命令同时持有两个锁；锁占用时输出already_running并正常退出，HTTP服务独立只读。429按Retry-After持久化供应商冷却状态，本批立即停止继续调用；额度耗尽默认冷却一小时，普通限流至少一分钟，不静默切换模型或计费套餐。

rewrite仅重写指定的已发布条目，保留GUID、原始发布时间与来源；失败保留旧正文。成功更新processed_at、ETag和lastBuildDate。RSS展示标签变更即时作用于历史条目；网站已存入本地的旧正文需要按相同GUID重新拉取更新，单纯只新增未知GUID不会刷新旧文章。

`--sources /path/to/sources.json` 接收 name/url/channel 数组，channel 为 anime 或 events，可接入其他公开 RSS/Atom/RDF。`import-feed --file /path/to/events.xml --channel events --source-name 主办方` 可导入有明确来源的本地 feed，再通过 run 处理。

部署模板在 deploy/anime-rss-*。HTTP 仅监听 127.0.0.1:8787，Caddy 转发 /feeds/*，只开放三个 XML 地址及内部健康检查，不开放数据库、目录或生成接口。支持 ETag、条件请求、五分钟缓存。健康检查表示进程存活，来源新鲜度应看 status 和采集日志。

试运行采用服务器已有域名。Caddy 修改前备份在 `/root/rss-deploy-backups/anime-rss-20261105T135658Z/`。更换域名需同步调整 Caddy 与两个 service 的 base-url，并保持旧地址重定向。尚未接入 Telegram 频道，需明确目标与权限；RSS 应用可直接订阅。

## 验证与文档

离线测试覆盖三种 feed 格式、日期与时区、过期清理、去重、AI 失败与退避、正文降级、RSS 转义、私网重定向拒绝、来源故障隔离、HTTP 条件请求和过期过滤、游客流程及频道调度。真实测试使用用户授权的 OpenCode Go 密钥和公开资讯，不发送 Telegram。

[OpenCode v2 接口](https://dev.opencode.ai/v2/docs/console/harnesses) · [Go 模型与额度](https://dev.opencode.ai/v2/docs/console/go/)


### 详情素材与摘要回退

生成前主动读取详情页。ANN使用KonaBody容器，MANTAN使用article_text__wrap内的article__text段落与小标题（排除嵌入推荐），其他来源使用专用选择器或article/main标签。正文不足150字符或HTTP/解析失败时保留来源摘要，并在公开条目明确说明素材范围；不会把补充搜索视为读过原报道。缓存仅在article/event_listing状态下直接复用，feed_excerpt在下次处理或rewrite时重新尝试详情。已发布历史条目不会因解析规则更新自动变成读过全文，须成功重写后更新素材范围。


### 配图与网站请求缓存

- 旧的本机采集每篇最多3张原报道图片引用（上游推送图片保留全部，封面与图片去重后最多50张）：优先og:image封面，再从限定的正文容器提取图片，支持懒加载与实际大图链接。过滤Logo、跟踪像素、侧栏推荐和重复文件；保留网页已有alt/图注，不编造视觉内容。
- description与content:encoded输出figure/img/figcaption，封面在摘要前，其余配图在摘要后、背景与解读前；同时输出Media RSS（http://search.yahoo.com/mrss/）的thumbnail、content、description和credit。订阅网站可优先读取media:thumbnail作列表封面，详情使用图文HTML或自行排版media:content。无图稿件保持纯文本。
- 当前保存和输出原站图片URL，未下载、代理或托管图片文件；图片是否显示取决于原站外链策略与订阅端HTML处理。参考图片不改变原文素材范围标记；只拿到摘要的历史稿不会因补了图片就标为读过全文。GUID与原始pubDate保留。
- 图片与正文复用同一次详情页下载。公开页缓存24小时，来源列表页缓存10分钟；过期缓存定期清理。同主机请求预留至少2秒间隔（采集和处理共享记录），失败页面也短期缓存。网站429默认暂停该主机15分钟、重复失败逐步延长并尊重Retry-After，其他站继续；403/404/405页面缓存失败1小时，其他错误5分钟。--force跳过列表缓存和源级到期判断，但不绕过主机429冷却。
- 来源站错误记为source_HTTP_429等，模型调用错误保持AI_HTTP_429并记录inference阶段；status的website_requests列出主机状态，与provider_deferred_until分开，避免混淆。
- 新稿在生成前存储图片；每次collect额外最多为2篇已发布稿补图，不调用模型。不带图片的成功检查7天内不反复抓，失败补图至少间隔1小时。可手动执行uv run python -m rss_pipeline.anime media --limit 3有限补图。

上游SVG图片链接现已支持：作为外链img与Media RSS输出，标记image/svg+xml，不内联SVG源码；无需再按扩展名过滤，但上游仍应排除无关站点Logo和装饰图。部分订阅端不支持SVG时可同时提供PNG/WebP版本。

运行维护现已包含每日一致性备份与恢复验证、五分钟积压/失败监测、认证批次状态查询，见[运维说明](ANIME_OPERATIONS.md)。线上保留期已改15天，模型、推送令牌与订阅地址保持。
