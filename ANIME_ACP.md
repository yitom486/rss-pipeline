# 动漫 RSS：OpenCode 2 ACP 整理后端

## 当前方案（2026-11-12）

- 固定 `deepseek-v4.1-flash`，出口强制 high；取消 Muse 和全部其他备用模型。429 仍按现有队列策略处理，不能自动切换模型。
- 一个常驻 `anime-rss-acp.service` 持有 OpenCode ACP。`anime` 和 `events` 各复用一个原生会话；所有该频道的核查与编译共用其 ID。同一频道的模型调用串行，不同频道可并行。每个任务明确要求只使用本轮资料。
- 映射文件为 `/root/.local/share/anime-rss/acp-runtime-locked/workspace/channel-sessions.json`，OpenCode 自身数据位于该 runtime 下；均为私有持久目录。重启后以 `session/load` 加载原 ID；加载失败不自动新建。禁止在启动或任务结束时删除会话。
- `anime-rss-acp.service` 使用 `PrivateNetwork=yes`。其 OpenCode 只能访问隔离网络内的本机监听端口，经私有 Unix socket 交给 `anime-rss-model-guard.service`；检查器验证请求的模型 ID，拒绝其他模型，并把合规请求转发到固定的 OpenCode Go endpoint。检查器日志只记录模型、强度与会话 ID，不记录密钥或正文。
- 每篇稿件仅发起一次 `session/prompt`，智能体自行选择是否使用公开资料搜索、公开网页读取和 Bangumi 译名查询工具，再完成整理。工具通过私有 Unix socket 接入 `anime-rss-research.service`，不能绕过模型出口检查；实际取得的资料会供引用核验。ACP 任务等待工具连接后才开始。
- 模型在工具调用前后可能产生多个 DeepSeek 推理请求；这是同一智能体任务的自然回合，不是多次提交稿件或创建新会话。任务失败仍按既有预算重试。
- 两个频道长期复用会话，自动压缩较长上下文而保持原 session ID；摘要模型也受同一 DeepSeek/high 出口限制。历史消息保留在 OpenCode 会话存储中。
- 验证时先保持 `anime-rss-process.timer` 停止。两个频道的真实 DeepSeek 测试及进程重启恢复均不读取生产资讯或发布内容。

## 以下为历史记录，不代表当前配置

原有多模型、每任务新建会话、工具网络访问和 HTTP 回滚描述均已被上述方案取代，不要按历史步骤恢复。

生产配置ANIME_AI_BACKEND=acp，后台通过私有Unix socket调用常驻OpenCode 2.0.32 ACP。Go模型仍为opencode-go/deepseek-v4.1-flash，每次会话明确设置并核验high。上游采集、认证ingest、URL去重、SQLite持久队列、图片输出、15天清理、备份与RSS地址保持。

用户已授权[429临时备用](ANIME_MODEL_FALLBACK.md)：主模型429后下一次处理尝试使用Go Muse Spark 1.3 Contributor/high，冷却后单路探测恢复；不会绕开每篇最多3次的上限。

## 运行结构

- anime-rss-acp.service常驻Python协议管理器，持有opencode2 acp及其私有OpenCode服务子进程；多条任务复用同一个ACP连接，不为每篇启动OpenCode。
- anime-rss-process.service仍按批处理数据库队列，After/Requires依赖ACP服务；ACP完成握手、模型能力读取、私有socket创建后才通知systemd就绪。该依赖只用于处理服务，不绑定公开接收/订阅服务。
- 当前push模式使用同一调度进程中的3个编辑线程，持续排空所有可处理稿件，某一路完成立即补下一条。线程各有独立SQLite连接和HTTP连接池；中央调度一次选出互不重复的任务，沿用进程级process文件锁阻止重复批次。网络和推理期间不持有数据库写锁；崩溃后未提交成品仍在待处理队列，下轮可恢复。
- 单个常驻OpenCode ACP进程允许最多3个并发会话，按sessionId分别维护正文、工具、权限次数和取消状态，JSON-RPC按请求ID分发，协议写入逐帧保护。初始化受独立锁保护，避免三路同时启动多个原生进程；某会话删除失败不终止其他正在处理的会话。私有health响应包含concurrency和activeSessions。
- 上游决定选题，本机不再批次选稿。核查计划与单篇编译各使用独立ACP会话，避免上下文串稿。Go密钥通过原私有env导入专用OpenCode凭据库，并限定Go provider；只使用用户指定主备模型，不自动切换其他计费入口或HTTP后端。
- /run/anime-rss-acp为0700运行目录；acp.sock为0600。原稿和凭据不通过公网ACP接口传输。OpenCode使用独立XDG配置/数据目录，不改变用户其他OpenCode会话。
- 完成或失败后删除本次原生会话；启动时清理该独占工作目录的残留会话。原生stdout只作ACP协议，思考消息不进入成品或日志，原生stderr不公开；应用记录安全错误码和会话/用量元数据。

## 工具与结果约束

默认运行anime-editor。终端、文件读写、子代理及其他操作均拒绝；仅为单篇编译允许最多2次websearch与4次公开HTTPS webfetch，选稿/检索计划不调用网络工具。URL核验拒绝本地/内网地址，原始报道归采集端管理，不重复抓取。

原生完成的网页工具结果由管理器记为额外参考资料，模型自报的来源不算证据。未知补充事实引用继续拒绝，已有译名与背景核查缓存保留。[译名采用非阻断策略](ANIME_NAME_POLICY.md)：自然翻译可用，不确定保留原文，不因单个译名证据不匹配阻断整篇。公开内容不展示模型信息。

OpenCode原生权限拒绝可能使一次prompt返回cancelled。此时在同一篇会话内只恢复一次，禁用进一步工具，仅根据原稿及已取得资料完成JSON；不会无限重试，不跳过事实/引用检查。普通取消、超时、拒绝或非end_turn仍不发布不完整内容。每个模型回合配置18000输出token上限，agent最多8步，整个prompt含一次恢复共享600秒超时。

模型选项和high配置的确认不会触发推理；high确认存在瞬时未更新时最多重设3次，仍未确认就报错，不静默使用默认等级。429会取消当前原生prompt，交回已有供应商冷却和任务重试；ACP不会消除模型服务的用量限制。

生产两项service均显式设置ANIME_CONCURRENCY=3，程序上限为3；如需临时降到1应同时调整处理服务及ACP服务，等待在途批次结束后加载。限流后的新任务不继续调用模型，另外已在执行的会话允许正常完成。每篇成品单独持久保存及推送，无需等待整批完成。

## 观察与维护

```bash
systemctl status anime-rss-acp.service anime-rss-process.timer
journalctl -u anime-rss-acp.service --since today
uv run python -m rss_pipeline.anime status
```

认证GET /feeds/ops中的aiBackend=acp；成功稿件usage内部记录transport、session_id、agent_version、effort和工具调用计数，不进入公开RSS。

接收接口与RSS不依赖ACP即时响应：先持久入库，模型失败保留任务，已发布内容继续可读。所有成品仍经过格式、引用、译名与身份话术校验后才保存。

## 验收与回滚

- 最小真实推理已用原Go模型/high返回有效JSON；原生webfetch读取公开测试页成功，工具来源进入实际证据记录。
- 真实《乌龙派出所》浮世绘稿在数据库副本完整编译成功，经现有检查后核对线上原稿未变化再写回；公网RSS已出现该稿及8张配图，usage明确为ACP/high/2.0.32。
- 211项测试通过，覆盖同一进程多会话、权限拒绝、断连取消、429/超时/进程退出、无HTTP自动回退、出处核查与原有接收/发布逻辑。初期遇到429与取消的试稿没有发布不完整内容。
- 三线程升级完整回归234项通过；新增真实线程重叠、独立连接、任务不重复、单篇失败隔离、共享限流阻止后续任务，以及一个假ACP子进程交错输出3会话、定向取消隔离。生产原生2.0.32已观察同一PID同时3个activeSessions，并有真实稿件通过ACP完成保存和网站确认。
- 切换前数据库已经做可恢复备份。需要维护回滚时，可显式将ANIME_AI_BACKEND改回http，恢复对应服务依赖后重启处理；没有自动回退，不需改变数据库或订阅者配置。

## 持续处理与失败归档

生产work --drain持续保持最多3路，不再每6篇停一次；单条失败立即释放编辑线程，30秒后按重排时间放回队列，已有待处理稿件优先；累计3次失败归档。短期重试由调度器等待并持续接收新任务，不占编辑线程；只剩较长供应商冷却时结束本轮，timer在30秒后继续检查。服务超时设为infinity，调度每30秒写心跳，单次模型/网页请求仍有原有超时保护；不会因为积压超过45分钟而强行杀掉整轮。

整理、网站投递及可选告警发送均最多自动尝试3次（首次计入，共最多两次自动重试）。第三次失败后归档，不再自动调用，保留安全错误日志。等待全局冷却、没有网址/令牌而未发送的任务不消耗尝试次数；网站发送失败不会重新整理已成功成品。历史已超过3次的未完成任务直接归档，不再追加一次。

认证ops显示queue.archived和websiteDelivery.archived；批次state=archived_failed表示停止重试等待排查，settled不等于allPublished。归档并非选材过滤，且原稿/成品/记录继续遵守15天保留窗口。

排查命令（不输出密钥）：

```bash
uv run python -m rss_pipeline.anime failures
```

修复原因后才显式重新启用指定任务，失败历史不删除：

```bash
uv run python -m rss_pipeline.anime requeue --article-id <文章ID>
uv run python -m rss_pipeline.anime_site requeue --event-id <投递事件ID>
```

普通--retry-now不会复活已经归档的网站任务。重新接收同一URL也不会自动重置归档预算。
