# 动漫 RSS：OpenCode 2 ACP 整理后端

生产配置ANIME_AI_BACKEND=acp，后台通过私有Unix socket调用常驻OpenCode 2.0.32 ACP。Go模型仍为opencode-go/deepseek-v4.1-flash，每次会话明确设置并核验high。上游采集、认证ingest、URL去重、SQLite持久队列、图片输出、15天清理、备份与RSS地址保持。

## 运行结构

- anime-rss-acp.service常驻Python协议管理器，持有opencode2 acp及其私有OpenCode服务子进程；多条任务复用同一个ACP连接，不为每篇启动OpenCode。
- anime-rss-process.service仍按批处理数据库队列，After/Requires依赖ACP服务；ACP完成握手、模型能力读取、私有socket创建后才通知systemd就绪。该依赖只用于处理服务，不绑定公开接收/订阅服务。
- 批次选稿、核查计划与单篇编译各使用独立ACP会话，避免上下文串稿。Go密钥通过原私有env导入专用OpenCode凭据库，并限定Go provider，无自动切换其他模型、计费入口或HTTP回退。
- /run/anime-rss-acp为0700运行目录；acp.sock为0600。原稿和凭据不通过公网ACP接口传输。OpenCode使用独立XDG配置/数据目录，不改变用户其他OpenCode会话。
- 完成或失败后删除本次原生会话；启动时清理该独占工作目录的残留会话。原生stdout只作ACP协议，思考消息不进入成品或日志，原生stderr不公开；应用记录安全错误码和会话/用量元数据。

## 工具与结果约束

默认运行anime-editor。终端、文件读写、子代理及其他操作均拒绝；仅为单篇编译允许最多2次websearch与4次公开HTTPS webfetch，选稿/检索计划不调用网络工具。URL核验拒绝本地/内网地址，原始报道归采集端管理，不重复抓取。

原生完成的网页工具结果由管理器记为额外参考资料，模型自报的来源不算证据。正文常用译名仍须匹配实际取得的资料，未知引用继续拒绝，已有译名与背景核查缓存保留。公开内容继续用资讯摘要/背景与解读，不展示模型信息。

OpenCode原生权限拒绝可能使一次prompt返回cancelled。此时在同一篇会话内只恢复一次，禁用进一步工具，仅根据原稿及已取得资料完成JSON；不会无限重试，不跳过事实/引用检查。普通取消、超时、拒绝或非end_turn仍不发布不完整内容。每个模型回合配置18000输出token上限，agent最多8步，整个prompt含一次恢复共享600秒超时。

模型选项和high配置的确认不会触发推理；high确认存在瞬时未更新时最多重设3次，仍未确认就报错，不静默使用默认等级。429会取消当前原生prompt，交回已有供应商冷却和任务重试；ACP不会消除模型服务的用量限制。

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
- 切换前数据库已经做可恢复备份。需要维护回滚时，可显式将ANIME_AI_BACKEND改回http，恢复对应服务依赖后重启处理；没有自动回退，不需改变数据库或订阅者配置。
