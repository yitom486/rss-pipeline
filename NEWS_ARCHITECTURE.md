# 资讯处理的六边形架构

## 从一次任务看模块边界

科技资讯由 Codex 的 news_refresh 工具发起。codex_agent.py 根据本次会话授权选择来源，组合 FeedReader 和 SQLiteHistory。core.refresh 按配置顺序去重。工作线程只读取公开来源，主线程更新进度和本次任务的候选集合。最终入队时仍需通过原文阅读、来源和预算检查。pipeline.py 在串行锁内组合投递存储与 Telegram 发布器。

动漫和漫展由 anime.py 的命令入口组合各模块。collect 检查采集间隔，注册的来源处理器提取原稿，CollectionStore 在同一事务中保存本次原稿与检查记录。外部来稿继续走带认证的 /feeds/ingest 和既有的整批事务。两条路径共用文章身份与版本规则。work 通过队列选择待编辑记录，保留原有编辑、核查与成品投递。RSS 读取已发布的版本，编辑期间保留上一版。

## 依赖方向

入口负责读取环境、创建资源和选择实现。core 内只允许业务规则、用例、数据类型、端口和必要的标准库。core/ports.py 使用 Python Protocol 表达外部能力。适配器实现相应方法，业务用例可以直接注入测试替身。

| 用例 | 端口 | 当前实现 |
| --- | --- | --- |
| core.refresh 科技取源和去重 | Sources、History | adapters.tech_sources 中的线程池和批量 SQLite 查询 |
| core.collection 动漫与漫展采集 | Collector、CollectionStore | adapters.anime_sources、adapters.sqlite_articles |
| core.queue 排序与配额 | QueueIndex | adapters.sqlite_queue |
| core.translation 分段与完整性检查 | Translator | local_translation.ChatTranslator |
| core.publishing 选择版本和频道 | FeedOutput | adapters.sqlite_feeds 读取快照，adapters.rss.FileFeeds 写 XML |
| core.delivery 投递确认与失败处理 | DeliveryStore、Publisher | adapters.sqlite_delivery、adapters.telegram_delivery |

原有 anime.py、pipeline.py 保留兼容入口。ACP 会话、编辑与研究、网站发件箱及 HTTP 认证接口仍沿用现有模块。没有合并科技与动漫数据库，也没有修改网站或上游协议。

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
