# 资讯处理的六边形架构

## 从一次任务看模块边界

科技资讯由 Codex 的 news_refresh 工具发起。codex_agent.py 根据本次会话授权选择来源，组合 FeedReader 和 SQLiteHistory。core.refresh 按配置顺序去重。工作线程只读取公开来源，主线程更新进度和本次任务的候选集合。最终入队时仍需通过原文阅读、来源和预算检查。pipeline.py 在串行锁内组合投递存储与 Telegram 发布器。

动漫和漫展由 anime.py 的命令入口组合各模块。collect 检查采集间隔，注册的来源处理器提取原稿，CollectionStore 在同一事务中保存本次原稿与检查记录。外部来稿继续走带认证的 /feeds/ingest 和既有的整批事务。两条路径共用文章身份与版本规则。work 通过队列选择待编辑记录，组合资料核查、模型编辑和版本存储。网站投递在事务提交后独立执行。RSS 读取已发布的版本，编辑期间保留上一版。

## 模型接入与检查

Python 的 `clients/acp_bridge.py` 为每个客户端选择传输方式。默认值 `sdk` 通过标准输入输出启动 `sidecars/acp/bridge.mjs`。Bun 进程禁用自动加载环境文件和自动安装依赖。安装时保留仓库目录结构，在服务的 PATH 中提供 Bun，并在仓库根目录执行以下命令。

```bash
(cd sidecars/acp && bun install --frozen-lockfile --ignore-scripts)
uv run python -m rss_pipeline.news_plan tech
ANIME_AI_BACKEND=acp uv run python -m rss_pipeline.news_plan anime
```

预览中的 `agent.installed` 检查 Bun、桥接文件与本地包版本。登录状态、额度和实际生成能力需要另行验证。缺少依赖、版本不匹配或传输配置错误会阻止启动。需要回退时，在科技任务和机器人环境设置 `TECH_ACP_TRANSPORT=direct`，或在动漫 ACP 服务环境设置 `ANIME_ACP_TRANSPORT=direct`，重启对应进程即可。两项配置互相独立。

科技使用 SDK 的 codex-native 接口保留 thread ID、动态工具、结构化输出和中断，按轮汇总用量。动漫使用独立的 OpenCode 2 进程和 ACP 会话，逐频道恢复，恢复失败时保留原会话标识。每次请求都要确认指定的 DeepSeek 模型和 high 推理强度。工具授权和资料来源校验仍由 Python 负责。SDK 只处理模型通信，采集位置、本地翻译、投递和数据库均保持原有配置。

## 依赖方向

入口负责读取环境、创建资源和选择实现。core 内只允许业务规则、用例、数据类型、端口和必要的标准库。core/ports.py 使用 Python Protocol 表达外部能力。适配器实现相应方法，业务用例可以直接注入测试替身。

| 用例 | 端口 | 当前实现 |
| --- | --- | --- |
| core.refresh 科技取源和去重 | Sources、History | adapters.tech_sources 中的线程池和批量 SQLite 查询 |
| core.collection 动漫与漫展采集 | Collector、CollectionStore | adapters.anime_sources、adapters.sqlite_articles |
| core.queue 排序与配额 | QueueIndex | adapters.sqlite_queue |
| core.translation 分段与完整性检查 | Translator | local_translation.ChatTranslator |
| core.publishing 选择版本和频道 | FeedOutput | adapters.sqlite_feeds 读取快照，adapters.rss.FileFeeds 写 XML |
| core.editing 核查、编辑与版本确认 | Researcher、Editor、EditionStore | anime_research.gather、anime.enrich、adapters.sqlite_editions |
| core.site_delivery 网站投递与重试 | SiteOutbox、SitePublisher | adapters.sqlite_site、adapters.site_http |
| core.delivery 投递确认与失败处理 | DeliveryStore、Publisher | adapters.sqlite_delivery、adapters.telegram_delivery |

原有 anime.py、pipeline.py 保留兼容入口。ACP 会话、模型输出校验、具体研究工具及 HTTP 认证接口仍沿用现有模块。没有合并科技与动漫数据库，也没有修改网站或上游协议。

## 修订稿与并发投递

1. HTTP 编辑在生成前单独核查，ACP 在一次编辑中取得实际读取的证据。资料查询完成后重新检查原稿版本。若有更新，结束旧任务，避免调用编辑模型。迟到的资料不能替换新版的核查记录。
2. 模型执行期间不持有写事务。提交时同时比较原稿版本和原有编辑结果，避免旧任务覆盖另一轮已经完成的编辑。成品、ACP 核查记录和网站事件一同提交，写入失败时一同回滚。独立 HTTP 查询缓存可提前提交。
3. 网站投递先列出事件 ID，再用一条带条件的 UPDATE RETURNING 领取当前事件。领取后释放数据库写锁，使用不可变的事件内容发送。只有租约和尝试次数仍匹配的任务可以写入结果。具体顺序、限流与恢复见 [网站投递说明](ANIME_SITE_PUSH.md)。
4. 离线故障测试见 tests/test_revision_delivery.py，覆盖核查与编辑中途收到修订、推送任务写入失败、双连接租约接管、目的地限流、断流告警解除和同篇稿件的版本顺序。

## 可调参数与扩展

- 科技资讯的 NEWS_FETCH_WORKERS 默认为 4，范围 1 至 8。设为 1 可逐个读取。并发上限按单次刷新计算。工作线程不持有 SQLite 连接或聊天上下文。每批最多查询 500 个已见 URL，实际入库还受唯一键保护。
- 动漫来源 JSON 支持 interval_seconds，至少 60 秒。日本来源默认 900 秒，国内活动默认 43200 秒。实际执行精度受采集定时器触发频率限制。源名在同一份配置中必须唯一。失败后下次最多等待一小时再检查，原 15 分钟计划保留 45 秒容差。
- 新增普通 RSS 来源可沿用 --sources 的 JSON 数组。该文件会替换默认列表。以下只展示格式，示例域名不提供实际内容。

```json
[
  {"name":"示例来源","channel":"anime","kind":"rss","url":"https://example.org/news.xml","interval_seconds":1800}
]
```

- 特殊页面可通过可信入口调用 anime.collect(..., plugins={'my_source': handler})，再在来源里指定 kind 为 my_source。handler(source) 返回含 source、channel、url、title、excerpt、published_at 的字典列表。时间使用真实的 Unix 秒。需要访问网络时复用受控请求与缓存逻辑。配置文件不能指定要执行的 Python 模块。内置处理器不可覆盖。
- 接入其他翻译模型时实现 translate(text, remaining)，由调用方提供客户端和计时器。保留原文，任一分段失败则舍弃整份草稿。两台机器的连接与退回原文策略见 [运行模式](FLEXIBLE_NEWS.md)。
- 新发布器必须给出明确的成功回执。可能已送达的错误使用 DeliveryError 的 uncertain=True，只有明确拒绝才可自动再试。投递前重新检查待发送状态和用户丢弃操作。每次领取和回执分别提交，网络请求期间无写事务。
- SQLite 使用待处理记录的部分索引和网站投递版本索引。初始化时在缺失的库中创建索引。每个并行任务独占连接，不重复执行建表和迁移。历史读取和队列选择保持短快照。同一轮发布只构造一次每篇 RSS 条目，字节一致时不改写文件。

## 验证

运行 uv run pytest -q tests/test_news_architecture.py 验证依赖、调度、并发和回执。运行 uv run pytest -q 验证完整离线套件。运行 uv run python scripts/bench_news.py 测量临时数据库与模拟网络下的性能。结果和口径见 [验证记录](VALIDATION.md)。

## 动漫 Codex 编辑与 OpenCode 初稿

`anime_ai.request_json` 按编辑后端分派审稿、资料规划与成稿请求。选择 codex-native 后由 Python 沿用已有资料核查流程，`clients/codex_editor.py` 每个请求单独创建临时只读线程和目录，不注入科技助手的技能及动态工具。原生接口只接受 JSON 对象结果，丢弃模型自报的私有来源字段。根据传入的输出预算限制接收字符数，不能保证上游的实际计费 token 上限。Codex 和 OpenCode 的额度冷却记录分开保存。

OpenCodeTranslator 实现原有 Translator 端口，通过私有套接字请求草稿。代理为 draft-tech 和 draft-anime 分配独立锁和持久会话，校验请求用途，草稿不授予编辑工具权限。配置见 [运行时选择](FLEXIBLE_NEWS.md#分别选择终审和翻译初稿)。
