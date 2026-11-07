# 开发与验证记录

## 2026-11-06：15分钟采集边界修复与实际状态核对

- 核对timer：OnCalendar每15分钟，随机延迟0–30秒。发现02:15:18 UTC一轮比02:00:19加15分钟早1秒，旧判断跳过了日文来源；新增45秒到期容差，避免随机抖动造成30分钟抓取间隔。国内12小时判断保持原规则。
- 回归测试覆盖10分钟内不重复抓取、相隔899秒应按下一轮采集；全套138项测试通过。
- 手工日文来源检查成功新增1条候选，5个可用来源正常，Comic Natalie仍405。随后02:30:28 UTC定时任务启动、02:31:36成功完成，下一轮02:45:23 UTC；公开动漫RSS HTTPS200，33条可解析已发布条目。
- 最新已入选但未生成的《Ninja Skooler》试作影像消息原文时间为2026-11-06 09:00北京时间；公开RSS按原文时间排序较新的是《我心里危险的东西》第三季定档消息（2026-11-05 23:00北京时间）。不把旧报道的处理时间说成新闻首次发布时间，也不把候选当成已发布文章。

## 2026-11-06：Go Flash high、常用译名与自然阅读流程

- 用户明确要求RSS不显示AI身份话术和模型名，已加入RSS专属工程约定；公开分区为“资讯摘要”“背景与解读”，保留事实来源和参考资料，内部仍记录模型与用量。生成校验拒绝AI认为、模型认为、自我介绍和无来源模型品牌身份话术；不冒充现场采访或真人身份。
- 旧deepseek-v4-flash实测HTTP400，错误为Model is unavailable；Go当前目录为deepseek-v4.1-flash。已用high参数取得真实completed JSON，返回billing_source=go；私有env已更新，权限保持0600，未修改套餐或账号隐私设置。
- 数据库和私有配置备份目录：/root/rss-deploy-backups/anime-deepseek-20261105T172224Z/。密钥没有写入日志、Git或RSS。
- 新增受限检索计划、Bangumi精确原名匹配、Exa公开MCP检索与网页补读。每篇最多2个作品名、2条查询、4次补读；同名不同季、歧义译名不强行匹配。成功译名缓存7天、搜索缓存3天、失败缓存1小时；研究资料随条目清理。
- 实测《僕の心のヤバイやつ》精确匹配“我心里危险的东西”；成功取得制作公司公告、动画官网、社区资料及专业媒体网页。实际采用的4个参考链接随正文发布，社区译名明确标注来源性质。
- 一篇已发布样例以Go Flash high成功重写，GUID与原始发布时间保持不变，中文标题和更丰富背景进入RSS。后续风格细化试验分别遇到transport_error和incomplete，旧正文完整保留；未发布半截结果。针对high推理token较多，最终生成上限由9000调为18000、选稿16000、核查计划6000；HTTP读取超时300秒，后台任务总超时30分钟。最终较大预算尚未额外强制进行完整长调用，不把调整预算说成所有请求已保证成功。
- 全套137项测试通过：涵盖新模型high路由、译名精确/歧义匹配、缓存、SSE搜索解析、私网结果拒绝、实际参考ID校验、凭空译名拒绝、身份话术拒绝、失败保留旧文与GUID等。离线测试使用临时库与Mock请求。
- 最终公网验收：anime/events/all均HTTPS200，可解析，分别25/16/41条；所有正文均无AI认为、模型认为、旧AI解读标题、生成尾注或模型标识。样例有常用中文名和参考资料；ETag条件请求304。数量会随后台更新变化。
- 已重新启动只读服务、安装30分钟采集超时并恢复15分钟timer。国内来源仍按12小时检查；高思考长任务可能延迟下一轮处理。已导入网站本地数据库的旧正文需按相同GUID更新；RSS无法直接删除其他网站已保存的旧标签。

## 2026-11-05：日本动漫多来源与AI价值选稿

- 新接入Aniplex官方公告、Anime Hack新闻栏目、MANTANWEB动画专栏及Anime News Network英文RSS。真实采集分别10、20、30、72条候选，合计新增132条。ANN仅保留Anime/Industry分类并标记英文；Aniplex标记发行方官方来源及日期精度。连同原Anime! Anime!共5个实际可用来源。
- Comic Natalie仍HTTP405；TOHO、Animate Times、Pony Canyon本机探测403，未伪装接通。MANTAN综合RSS为空，采用真实有内容的动画专栏HTML。
- 新增OpenCode v2批量选稿：基于标题、来源摘要与来源性质，优先新作/续作、档期、PV与重要制作变更，降低普通促销与周边优先级。评分至少65且publish才生成日本稿，记录分类、理由、模型、重复关系及审核时间。批次无合适稿可以全部跳过，失败不放行未审核日本稿；国内队列独立继续。
- 首轮20条真实候选：4入选、14跳过、2暂缓；同部作品PV在Anime Hack、ANN、MANTAN的3篇报道被识别为与已发稿重复并跳过。追加一条审核跳过；随后真实生成两篇入选稿，来源分别MANTAN、Anime Hack。该结果是一次试跑，不保证AI选稿或去重永远正确。
- 新增批次完整性、异常ID、重复ID、评分/类型、重复关系、失败退避、全部跳过、待审核发布门槛、已入选上下文、官方来源公平取样及新媒体解析测试；全套120项通过，离线测试不访问真实库或外部服务。
- 数据库修改前备份：/root/rss-deploy-backups/anime-editorial-20261105T152128Z/anime.db。选稿表按条目保留至30天窗口结束；批次用量只保存一份，不按20条重复计费统计。历史已发布内容不自动撤回，新筛选用于未发布日本候选。
- 正式anime.xml验收HTTPS200、11条可解析条目，包含两篇新来源稿及AI区域、媒体报道标注；ETag条件请求304。综合源当时20条。已恢复web服务与15分钟后台timer，国内来源仍按12小时频率。
- 网站呈现保持摘要与AI解读的RSS内容，不引入Hacker News投票榜单；此变更未修改未提供地址的网站前端。新作决定、周年纪念、重播与商品公告要求严格区分，媒体报道不等于已独立核验官方原文。

## 2026-11-05：国内来源扩展、语言区分与源级调度

- 新增次元黄页、高校动漫网公开列表解析，各读取前3页，实时验收分别132与38条候选；是候选记录数量，跨站可能重复，不代表170场独立漫展。ComiDay官网可解析6条旧公告，但超出30天窗口，标为stale不发布。
- 国内来源每12小时检查，日本来源保持15分钟；数据库持久记录源级检查时间，运行队列与采集频率分离。真实再次运行确认4个国内来源全部not_due，未重复抓取。
- 中文原始标题强制保留，只摘要解读；日文等外语翻译摘要。活动列表固定显示待主办方核实、首次收录时间、来源标记，不当作官方刚发布的公告。不采纳未核实票价，免费标题与收费记录冲突时提示。
- 国内内容指纹与版本快照保存原始资料和AI结果；重要字段变化生成新GUID，旧版本继续可读，新版AI失败不撤掉旧版。中国时区、日期范围、分页移动不触发假更新、正文暂时失败不触发假更新有行为覆盖。
- 全套100项测试通过；最终标题展示调整后再次通过全部22项动漫模块测试。模拟数据、临时数据库及MockTransport用于离线测试，不调用真实AI。
- 正式数据库迁移前备份：/root/rss-deploy-backups/anime-expansion-20261105T144931Z/anime.db。迁移保留13条既有RSS结果；两个新来源各真实生成1篇中文摘要与解读，正式综合源15条、展会源7条。
- 公网events.xml返回200并可解析；两个新来源均有中文摘要和待核实标注，ETag条件请求304。只读HTTP服务和采集timer均active，下一次后台唤醒15:00:06 UTC；后台唤醒不等于国内来源每15分钟重抓。
- 新来源并非全国完整覆盖；跨站模糊去重、城市订阅、临近展会和开票窗口的额外加速检查仍未启用。现有三个订阅地址保持不变。

## 2026-11-05：动漫与国内展会 RSS 试运行

- 新增独立 anime 模块、SQLite 存储、只读 HTTP 服务、每15分钟采集 timer；与现有 Telegram 进程及数据库隔离。
- OpenCode v2.0.32 / v2 Go 网关，Muse Spark 1.3 Contributor，reasoning effort medium。真实生成两篇日本 ACG 资讯和一篇 ChinaJoy 官方赛事公告，保存中文编译、背景、解读与 usage；未发送 Telegram。
- 官方 Anime! Anime! RDF 与 ChinaJoy 公开游客新闻流程已真实取得候选及正文。Comic Natalie 独立访问曾成功，正式采集返回405，保留故障状态。其他失败和过期来源未伪装接通。
- 全套91项测试通过，包含去重、过期、失败重试、RSS转义、来源隔离、HTTP只读查询和条件请求、中国时区、频道公平调度。测试使用临时数据库与模拟请求。
- Caddy 配置验证通过；保留修改前备份；安装 anime-rss-web.service、anime-rss-collect.service、anime-rss-collect.timer。最终公开 HTTPS 检查：三个订阅地址均200、XML解析成功，分别6条日本ACG、4条国内展会配套资讯、综合10条；每条description均有AI区域。ETag条件请求均304，/feeds/anime.db 返回404。条目数量会随定时采集变化。
- 试运行范围、来源覆盖和未实现事项见 ANIME_RSS.md。密钥、运行数据库、生成 XML 与运行时报告不提交。

## 2026-10-11：全局 diagram-design、渲染上传与社区来源

- 按用户给定仓库，使用 skill-installer 将 `cathrynlavery/diagram-design` 的 `skills/diagram-design` 安装到 `/root/.codex/skills/diagram-design`，quick_validate 通过。全局 skill 在后续回合发现；不是在资讯仓库内复制第三方源码。
- 新增 `news_diagram_guide` / `news_draw_diagram`：加载全局规则与对应图型参考，模型生成静态 HTML+SVG，由应用执行 skill self_check、Playwright 导出 PNG；不开放运行时 shell，不用 Mermaid，图稿标为 AI 示意。首次风格确认尚无用户答复，`NEWS_DIAGRAM_STYLE` 留空时工具明确返回未就绪，继续文字解读，不能宣称自动配图已启用。
- 宿主经依赖安装授权提供 Playwright、Chromium、运行库及中文字体。渲染禁用 JavaScript 与外部请求，使用系统字体回退；修复禁用脚本时 add_style_tag 回调不完成的问题，改为 HTML 解析前加入本地样式。真实导出 skill 自带 flowchart 示例 PNG（108073 字节），视觉检查通过；这是既有图例导出验证，不是新资讯图稿或 Telegram 显示验收。
- 图稿和 PNG 存在运行时 SQLite，按聊天归属校验；资讯提交还校验图来自当前任务。原生传输将 PNG 作为 multipart rich_message.media 上传，嵌入同一条草稿/正式消息；429 复用相同数据，未确认发送不盲目重试。没有发送独立测试图片或资讯。
- Linux DO 官方 latest.rss 和 Reddit r/technology Atom 加入来源目录，并增加社区点评规则。Reddit 实际取得三条候选；保留帖子链接、发布时间与原始报道链接，供读帖后补读，不能编造未读取的评论。Linux DO 的 latest.rss、top.rss?period=daily、posts.rss 均返回 Cloudflare 403，配置加入不等于取源成功；保持明确失败、继续其他来源，可由 LINUXDO_FEED_URL 配置用户有权访问的 feed。
- `uv run pytest -q`：78 项通过；覆盖新来源单独查询、Reddit 原始资料链接保留、图稿归属/任务限制、绘图前资料与规则前置条件、未确认风格不选默认、非法图稿拒绝和原生 multipart 同消息上传及限流重试。运行时 skill quick_validate 与 git diff --check 通过。
- 本轮没有调用模型绘制新资讯图，也没有验证真实 Telegram multipart 图片解析；只完成真实 PNG 导出和离线传输验证。用户确认配色后才能验收完整自动绘图与消息显示。

## 2026-10-11：资讯归属分区与原图取材

- 用户要求更明确地区分资讯介绍和 AI 的背景、深入解析、扩展思考。完整资讯增加“资讯内容”与“AI 解读”两个可识别区域：原文事实简洁展示，AI 理解先用短引用块提示，较长解读放在标明归属的单层折叠块。内部章节与长度仍由内容决定，简单追问不套用完整结构。
- 网页正文提取新增原图候选信息：真实地址、alt/title 与前文上下文，解析相对地址及常见懒加载地址，图注正文仍保留。优先正文图片，过滤导航区域、小尺寸像素、内网字面地址及非 HTTP/HTTPS 图片，去重并控制候选数量和资料总长度。图片候选元数据最多占 5000 字符，以确保已有 18000 字符模型资料预算能保留这些信息。
- 图片由编辑依据图注和上下文选择，以原生独立媒体块配简短出处展示；不把 URL 当作视觉理解，不猜 URL 或图中数值。没有新增图片生成或图片理解能力，不能承诺每篇配图。
- `uv run pytest -q`：67 项通过。新增行为测试覆盖正文图片与图注保留、相对地址与懒加载、去重及非法链接/像素过滤、资料预算、只含图片不冒充取得正文，以及正文图片不被前面的页面装饰图耗尽预算。运行时技能 quick_validate 与 `git diff --check` 通过。
- 本轮未发送额外 Telegram 消息，也未验证真实网站图片下载与客户端显示；测试证明取材和传输准备行为，不证明每个来源的图片均可发送或模型一定选择了最佳配图。

## 2026-10-10：新版原生折叠资讯真实推送

- 用户明确授权拉取并推送一篇。使用正式 collector 与投递代码，从所有来源取得候选，测试进程将提交及投递限定为本轮新增的一篇，不消费历史队列；正式配置没有改变。
- 任务 **264**，条目 **1375**，Telegram 正式消息 **1711**，数据库投递状态 `sent`。选中 Hacker News 的微软 MXC 发布文章，并实际补读项目 README 与权限诊断文档。
- 正文 2665 字符，含主要内容、权限背景、实现机制、使用场景、延伸验证思路和对应结论的三个一手来源链接。补充权限诊断及审计模式说明置于单层折叠块，核心解释直接展示。没有人工重新排版，没有生成图片。
- Telegram API 返回原生 `rich_message`：六个 heading（含主标题）、一个 details、一个 pre；折叠内有四步有序列表，来源区另有列表，保留四行真实操作按钮。API 已确认解析 details，实际客户端外观及展开交互仍待用户验收，不能据此认定此前客户端退出问题已经解决。
- 正文与安全验收元数据保存在被忽略的 `reports/live-previews/`，没有提交运行时正文、数据库或凭据。

## 2026-10-10：富文本能力、依据与延伸解读

- 核对 Telegram 官方 Rich Message Formatting Options：原生消息支持表格、脚注、公式、媒体和折叠块，Rich Markdown 可混用受支持的 HTML 标签；这不等于任意网页、CSS 或 JavaScript 渲染。
- 摘要和定时编辑增加完整资讯内容要求：相关背景、深入机制解读、后部的思维延伸/工具场景、可辨识的来源依据区域。继续不设编辑字数目标，不要求固定栏目或用齐全部格式。折叠按用户新要求用于单层补充细节，核心解释直接展示；此前客户端退出报告原因仍未定位。
- 使用现有 Codex 登录及条目 1321 保存的发布原文生成本地 Whistle 样稿，正文 3167 字符，含机制、性能口径、采用场景、来源依据、一个技术补充折叠块和独立流程/命令。检查扩展验证思路明确标为推论，厂商结果未写成独立复测。样稿位于被忽略的 `reports/live-previews/whistle-rich-editorial.md`。
- `uv run pytest`：54 项通过；新增测试验证复杂 Markdown 经分块流式生成后在完整草稿和正式请求中保持原样，以及原生 HTML 请求没有退回旧 parse_mode。skill-creator 的 quick_validate 验证运行时技能通过，`git diff --check` 通过。
- 本轮没有发送或修改 Telegram 消息，未验收实际 API 对新折叠语法的解析及各客户端交互。传输测试与本地模型样稿不能代替客户端视觉验收。
- 本机 Codex 功能目录显示 `image_generation` 已启用；官方说明内置生图能力。应用尚未处理生成图片的产物、上传及消息嵌入，不能把 CLI 功能开关等同于自动资讯配图已经接通。没有新增生图 API 或凭据配置。

## 2026-10-09：新版排版规则的自动生成样例

- 用户再次授权拉取并推送一篇。执行单篇 Hacker News 实际采集，任务 **214** 完成，调用来源、偏好、原文读取与逐篇提交工具，选中 Cactus Compute 的 Whistle 发布文章。
- 条目 **1321**，正式 Telegram 消息 **1632**，正文 1763 字符，数据库状态 `sent`。消息按新版编辑规则自动生成并直接投递，没有人工重新排版。
- API 确认主标题、四个内容小标题、一个引用块、一个竖向流程代码块和四行真实阅读按钮。核对原文后，模型大小、语言支持、音频片段压缩、共享音频表示、首 token 延迟的测试口径以及语音转工具请求的解释均有依据。
- 正文明确说明不支持中文、厂商测试条件及模型文件大小不等于运行内存；客户端阅读效果待用户查看。正文与安全验收元数据保存在被忽略的 `reports/live-previews/`。

## 2026-10-09：REA 原消息结构化排版修订

- 用户反馈 REA 解读虽然有内容，但连续长段落密度过高，要求更充分使用 Markdown 阅读层次。问题来自生成正文的排版约束偏弱，传输仍为原生富文本。
- 更新统一编辑提示、AGENTS、阅读标准和输出说明：长文按语义使用小标题、短段落、列表、适量加粗、引用和独立代码块；不设字数目标或固定栏目。长命令按合法语法换行，流程须用围栏 `text` 或有序步骤列表，避免普通换行被合并。
- 使用现有 Codex 登录对条目 1317 的原正文生成重新排版草稿，保留原事实、证据限制、链接和 Node.js 版本条件。人工检查并将流程置于独立 `text` 块，把长命令拆成可执行的多行 Bash 命令。
- 更新原 Telegram 消息 **1628**，没有新增推送；API 返回原生 `rich_message`，包括五个 heading（主标题与四个内容标题）、两个 list、一个 blockquote、三个 pre，保留四行阅读/反馈按钮。数据库同步新正文，原正文备份与验收元数据保存在被忽略的 `reports/live-previews/`。
- `uv run pytest -q`：52 项通过；`git diff --check` 通过。实际生成草稿和 Telegram API 渲染结构均已验证，手机端视觉效果待用户查看原消息。

## 2026-10-09：Hacker News 取源修复与真实新闻样例

- 用户明确授权拉取并推送一篇 Hacker News 新闻。GitHub 样例仅在测试进程临时限定来源，正式配置一直保留 Hacker News。
- 首次样例遇到正在运行的定时采集锁，等待原任务结束后执行；任务 212 的 RSSHub `/hackernews/best` 两次取源失败，没有提交或发送任何消息。
- 直接诊断本机路由 HTTP 503；Hacker News 官方 `https://news.ycombinator.com/rss` 返回 HTTP 200，正式解析器取得六条有效文章。配置改为直连官方首页 RSS，选文范围从原 best 榜单改为首页，不再依赖 RSSHub。
- `uv run pytest -q`：52 项通过；`git diff --check` 通过。空闲时重启正式机器人加载取源配置，定时进程在下次运行使用新地址。
- 使用正式 collector 与投递代码执行单篇真实样例，任务 **213** 完成；实际调用 `news_refresh`、`news_preferences`、`news_read_url`、`news_queue_digest`。
- 条目 **1320**：LWN《Reducing undefined behavior in the C language》，中文标题《C 正在减少“未定义行为”，但离完整内存安全仍有距离》。原文资料 9794 字符，解读 1519 字符，Telegram 正式消息 **1631**，数据库状态 `sent`。
- 返回原生 heading、paragraph、divider 和四行阅读/反馈按钮；本次成功样例只推送一篇，没有生成图片。核对正文中的编译优化例子、“禁止时间旅行”、C2y 草案减少 45 处未定义行为及内存安全讨论均有原文依据；客户端视觉体验待用户阅读。
- 运行时正文和安全元数据保存于被忽略的 `reports/live-previews/`，未提交凭据、数据库或运行时文章。

## 2026-10-09：一篇真实 GitHub 资讯推送验收

- 用户明确授权拉取并推送一篇样例。使用现有 ChatGPT 登录和正式 `collect_news`、应用工具、投递代码；本次进程只配置 GitHub 来源，提交上限为一篇，投递队列只允许本次新增条目。使用正式采集锁，不消费 Telegram 更新。
- 任务 **210** 完成，实际调用 `news_refresh`、`news_preferences`、两次 `news_read_url` 和 `news_queue_digest`，取得 README 并补读项目发布说明。
- 条目 **1315**：RAD Debugger；解读正文 1397 字符，数据库状态 `sent`，Telegram 正式消息 **1626**。API 返回原生 `rich_message`，包含 heading、paragraph、divider，附四行实际阅读与反馈按钮；本轮没有生成图片或发送额外样例。
- 人工检查正文覆盖主要用途、具体调试场景、调用栈/PDB/RDI/链接器等解释、工作机制、使用入口和影响采用的平台限制。补查官方 releases/latest：v0.9.29-alpha，确认初步 Linux x64 支持、没有预编译 Linux 包、不支持 fork/vfork 和选中线程断点的描述。
- 正文正确指出 README 的平台描述与最新发布说明不同。当前仍有较长自然段，流程示意嵌在段落中；API 验收不代表手机端视觉验收，实际客户端阅读感受待用户反馈。
- 生成正文和只含安全元数据的验收结果保存在被忽略的 `reports/live-previews/`，未提交数据库、运行时正文或凭据。

## 2026-10-09：GitHub Trending 恢复

- 初次取源仍返回 RSSHub 503，错误页包含 GitHub GraphQL `401 Unauthorized`。安全比较确认 `.env` 与运行容器中的 `GITHUB_ACCESS_TOKEN` 不一致；未输出令牌、哈希或容器完整环境。
- 使用用户更新到 `/root/rsshub/.env` 的令牌执行只读公开仓库 GraphQL 查询：HTTP 200，返回预期仓库，没有 GraphQL errors。
- 执行 `docker compose up -d --force-recreate --no-deps rsshub` 加载新配置，Redis 服务保持运行；未修改用户令牌。
- 使用正式项目的 `feeds.fetch` 读取配置路由 `/github/trending/daily/any`，取得八个有效项目；首个项目通过 `material.fetch_material` 返回 2639 字符资料，包含仓库元信息与 README。
- 本次只验证真实取源与项目资料读取，不写资讯数据库、不调用模型、不发送 Telegram 消息；每轮采集仍由编辑从全部来源中选择最多六篇。

## 2026-10-09：可读性优先的编辑规则

- 移除推送、速读、深入解读与技术视角的字数和段数目标，并去除提交工具对解读正文的 10000 字符限制；标题和 URL 的参数限制保留。
- 编辑优先讲清主要内容，补足必要背景，在叙述中解释术语，以具体机制和例子解读亮点；GitHub 项目按实际使用场景解释用途、输入输出、使用入口和采用条件，不固定栏目。
- 原生富文本按理解需要使用标题、加粗、引用、比较表、代码及简洁箭头示意；来源图片需有真实公开 URL，没有新增 Mermaid 渲染或图像生成能力。
- 定时编辑读取候选文章后可补读相关公开资料，原有公开地址检查仍执行；补读链接不能绕过候选与已阅读校验成为新推送。
- `uv run pytest -q`：52 项离线测试通过；新增正文超过旧字符上限后完整保存的行为测试，以及补读前置阅读、补读成功和禁止补读链接入队的验证。
- `uv run python scripts/check_codex_protocol.py` 通过；`git diff --check` 通过。
- 已重启正式 `rss-bot.service` 加载新规则；重启前数据库没有 running 任务。定时采集进程在下一次启动加载新规则，已有会话保持原 thread，resume 时更新编辑指令。
- GitHub Trending 只读诊断：本机路由 HTTP 503，错误页明确包含 GitHub GraphQL `401 Unauthorized`。Compose 已注入 `GITHUB_ACCESS_TOKEN`；尚未更换令牌或恢复该来源，配置步骤已写入 README。
- 本轮未调用模型生成新的资讯样例，也未发送 Telegram 消息；测试验证流程行为，生成质量与手机端图片显示仍需实际阅读验收。

## 2026-10-10：新增官方 AI 公司来源

- 用户明确授权订阅 OpenAI / Anthropic / DeepSeek 并补推每家最近一至两篇有价值内容。
- OpenAI 官方 RSS，Anthropic 研究/工程/新闻索引，DeepSeek 官网 Research & News 均已实际 HTTP 200 验证；官方论文链接只取官网研究卡片中明确列出的 arXiv / deepseek-ai 仓库。
- 保留发布日期与来源栏目；有日期文章按日期排序，未标日期精选卡不冒充最新。排除导航、团队入口、页脚重复与伪外链；索引无文章时明确失败。
- 定向补推限制真实工具取源范围并在写库前强制每家公司最多两篇；总量六篇与既有 URL 去重保留。提供默认只读、显式 `--send` 的脚本，复用采集锁、逐篇取材、原生投递和 trace。
- `uv run pytest -q`：64 项离线测试通过；覆盖新公司单独取源、日期与标题提取、官方论文链接、三个栏目、结构变化失败、定向来源隔离与公司上限。协议 schema 校验及 `git diff --check` 通过。
- 部署前任务只读检查无 running，投递状态 1376 条 sent、无待发送条目；SQLite backup API 备份 `/root/rss-deploy-backups/20261010T173043Z-company-sources/rss.db`。
- 功能提交 `590db6e` 部署在正式目录，重启 `rss-bot.service` 后确认 active；原有每小时第 5 分钟 cron 自动加载八个来源，未修改凭据、调度频率或重建用户会话。
- 用户授权下执行 `uv run python scripts/company_news.py --send`，真实任务 **#266** completed，共五篇：Anthropic 两篇（越界案例、OSS Scanner），DeepSeek 一篇（V4.1-Flash），OpenAI 两篇（数学材料公开、Ironclad 智能体评测）。条目 #1377–#1381 全部 sent，Telegram 正式消息 ID **1713–1717**，均带原文、阅读操作与 trace 入口。
- OpenAI 部分 HTTP 正文读取失败，编辑通过网页读取与官方仓库补充资料；生成正文标明来源范围。DeepSeek 仅推较新的发布文章，未为凑第二篇再推较早的同系列论文。Anthropic 长文截取范围在正文明确说明。真实原生正式消息 API 返回成功；客户端实际阅读与折叠操作不在本次验收范围。

## 2026-10-01：新增三个公开订阅源

- 新增 Lobsters（RSS）、Simon Willison（Atom）、InfoQ（RSS），直接读取官方公开订阅地址，不依赖 RSSHub；GitHub Trending 的故障未处理。
- 已验证三个地址 HTTP 200，并通过项目解析器各返回六条候选；检查命令 `uv run python scripts/feed_probe.py`，不调用 Codex、不写数据库、不发送 Telegram 消息。
- RSS / Atom 统一返回文章标题、公开 HTTP(S) 链接和简介；Atom 选择文章 alternate 链接，支持 HTML 与 XHTML 正文，避免使用 self feed 链接。
- 同一 feed 与跨来源相同 URL 去重，忽略 URL 片段；数据库继续拦截已采集 URL。不同 URL 的同一事件由模型筛选，未实现确定性的语义去重。
- 扩展 news_refresh 的来源选项；旧持久会话使用 source=all 也会读取新增来源，不重建会话。每轮合计六篇的提交上限保留。
- 离线测试覆盖格式解析、无效条目、来源单独筛选、跨来源去重、历史条目排除、来源失败继续处理和跨来源总量上限。没有额外触发真实资讯推送；实际编辑与 Telegram 展示由后续定时任务验收。
- `uv run pytest -q`：51 项通过；`uv run python scripts/check_codex_protocol.py` 与 `git diff --check` 通过。
- 功能提交 `e1c9c46` 已快进合并到正式目录 master；正式目录 51 项测试再次通过。重启前只读检查无 running 任务，06:37:53 UTC 重启 rss-bot.service 后确认 active/running；定时入口下一轮自动加载新增来源，未修改 cron、凭据或数据库结构。

日期：2026-09-30 UTC。开发工作树 `/root/rss-native-preview`，分支 `feature/news-assistant-v1`。正式部署目录 `/root/rss-pipeline`。

## 正式部署

- 备份目录 `/root/rss-deploy-backups/20260930T193219Z`：SQLite backup API 备份数据库，保存旧 Git 版本、systemd 配置与完整 crontab。
- 正式目录快进至已验证新版提交，`uv sync --frozen` 完成，正式目录 30 项离线测试通过。
- 停止旧轮询服务，安装 uv systemd 入口并重载启动；`ActiveState=active`、`SubState=running`，启动日志确认新版原生富文本 Codex 助手。
- 采集 cron 已改为 uv，每小时第 5 分钟执行；保留原有证书维护任务。
- 正式目录 account/read 确认 chatgpt 登录；实际用户会话生成包含项目 skill 的使用说明，并完成原生草稿与正式消息发送。
- 发送函数验证了 rich_message 响应并正常返回正文。验收脚本发送后误把正文作为响应对象读取，导致元数据打印失败；未记录该消息编号，未重复发送。
- 服务启动后初步检查无 Telegram 更新获取错误；用户实际从 Telegram 发起的连续对话与按钮操作尚待客户端验收。

## 已通过

- 用户已确认原生富文本流式样例的阅读体验；对应真实 Telegram 消息 ID 1446，见 `NATIVE_RICH_PREVIEW.md`。
- `uv sync`：锁定依赖；生产网络依赖为 HTTPX，已移除 requests。
- `uv run pytest`：42 项离线行为测试；使用临时数据库与模拟网络，不发送消息。
- 测试覆盖：原生消息不回退、429 重试、发送超时不盲目重发、跨用户会话/报告隔离、偏好持久化、切换模型保留 thread、同一条资讯继续会话、停止事件鉴权、取消调用 turn/interrupt、报告分页不丢字符、来源数据与无效模型输出处理。
- `uv run python scripts/check_codex_protocol.py`：通过当前 CLI 0.159.2 的 experimental JSON Schema 校验 thread/start、thread/resume、动态工具响应。
- `uv run python .../skill-creator/scripts/quick_validate.py .agents/skills/news-assistant`：官方 skill 格式校验通过。
- `uv run python -m compileall -q src scripts` 和 `git diff --check` 通过。

## 真实 Codex 验证

### 真实事件与 agent 主导采集升级

- 20:18 UTC 已将升级代码（`2ccc230`）部署到正式目录并重启 uv 服务，active/running，启动后初步检查无更新获取错误；正式目录 42 项测试通过。
- 升级前数据库与版本备份：`/root/rss-deploy-backups/20260930T201837Z-events`。用户会话保留原 thread，未自动重建。
- `scripts/activity_probe.py --send` 在显式授权下使用真实 Hacker News 与 Codex，经过完整 bot producer queue 与原生草稿通道，正式消息 ID **1456**，任务 #1 已完成。
- 实际事件：公开进度说明、news_refresh 开始、Hacker News 返回 6 条、news_refresh 完成、news_read_url 开始、读取 space.bl2.net、读取完成、生成正文；最终消息不包含临时 thinking 块。
- `uv run python scripts/collector_probe.py` 使用真实 Codex 和隔离虚构来源/临时数据库，不发送 Telegram 消息。实际调用 news_refresh、news_preferences、news_read_url、news_queue_digest；提交两篇，逐篇投递回调长度为 1、2，GitHub 来源失败仍处理另一来源。
- 新测试覆盖工具事件路由与参数不泄露、草稿状态更新、最终正文移除状态、trace 用户隔离、队列只接受已取源且已阅读 URL、逐篇投递回调、报告 UTF-8 文件与发送未确认时不重复。
- 另验证真实 bot 队列保存事件与最终消息编号、进程重启仅恢复对应任务类型、采集连接失败写入执行记录，以及未支持的媒体输入明确提示。
- agent 并行调用提交工具时，提交和投递保持串行；并发投递测试确认同一条资讯不重复发送。
- 当前 CLI schema 校验同时覆盖交互工具与定时采集工具目录；项目 skill 校验通过。
- Markdown 文件导出已通过 HTTPX multipart 与权限测试；本轮没有额外发送报告附件，客户端文件打开验收尚未进行。

执行 `uv run python scripts/codex_probe.py --inference`，使用现有 ChatGPT 登录和独立临时数据库；未发送 Telegram 消息。

- App Server 完成 initialize / initialized 握手。
- account/read 确认登录类型 chatgpt；未读取/输出认证内容。
- model/list 返回 8 个目录条目，默认 gpt-6.1-sol；目录不等于每个模型的权限验证。
- thread/start 的 instructionSources 确认加载 `/root/rss-native-preview/AGENTS.md`。
- 第一轮记住测试代号；关闭并重启 App Server 后 resume 原 thread，正确回答代号。
- 实际动态调用 news_remember_preference，将测试偏好保存到隔离数据库。
- 实际动态调用 news_save_report，保存报告并取得报告编号。
- 新建另一个 thread 后，仍正确使用应用提供的长期偏好。
- 切回第一会话，仍保留原 thread_id。
- 结构化摘要使用虚构且明确标注的来源资料：实际返回有效 JSON、自然中文段落，并说明缺少性能、许可证和安全性证据，没有把演示项目当作真实新闻。

## 范围与尚未验证的事项

- 正式目录代码、cron 与 systemd 已切换新版；旧 bot 已停止，避免两套消费者争抢更新。
- 部署阶段已向用户发送一条 Codex 生成的原生流式使用说明；未自动补发历史新闻。
- 模型到 Telegram 的正式发送已通过；完整用户输入 → 线上 bot → Codex → Telegram 连续对话仍需用户实际交互验收。
- 用户此前报告点击详情退出 Telegram；具体操作、客户端及版本未确认，不能声称已经确定或修复客户端崩溃。新版默认正文不嵌入折叠详情，阅读按钮发送独立原生回复。
- GitHub Trending 的 RSSHub 路由此前报 503，用户说明 Token 已过期；未修改 RSSHub Token，本次不将该数据源故障算作已修复。
- 自动个性化排序、订阅时间设置及 PDF 导出尚未实现；现有偏好和兴趣反馈用于会话分析，报告提供持久存储与原生分页阅读。
- Codex 动态工具是实验性协议；升级 CLI 后应重新跑协议与真实恢复测试。

## 部署检查点

1. 备份旧代码版本与 SQLite 数据库（含 WAL 的数据库应使用 SQLite backup API）。
2. 将已验证提交部署到正式目录，执行 `uv sync --frozen`。
3. 停止旧 getUpdates 消费者，再更新 systemd 到 uv 启动方式，避免两套 bot 争抢更新。
4. 更新采集 cron 为 uv 启动方式；保留原有其他定时任务。
5. 验收 `/models`、`/new`、`/sessions`、深入解读、继续追问、停止生成、偏好和报告。
6. 回退时恢复旧提交和服务入口；保留新增数据库表，不做破坏性降级。


## 动漫 RSS 新稿积压修复（2026-11-06）

- 定位：原生成队列按来源轮转和评分排序，旧的高分稿与国内活动共享3个名额。Ninja Skooler 原始发布北京时间11月6日09:00、09:15入库，10:35仍为零次生成；当时共有19篇已入选动漫稿未发布，不能归因于来源无更新。
- 修复：最近24小时入选稿按原始发布时间优先；每次生成只少量补历史稿/活动。采集15分钟、国内来源12小时的源级频率保留，systemd collect与work拆分，独立锁使慢速生成不阻塞采集。处理任务完成60秒后继续，单轮最多6篇。
- 修复英文原作名与标点别名的来源锚点判断，仍要求采用的中文译名出现在实际核查资料中，未知引用和凭空译名仍拒绝。保持原始发布时间，不通过修改pubDate制造新消息。
- 429停止本批调用，供应商冷却持久化并尊重Retry-After，审核与正文生成共享状态；额度耗尽与普通限流区分，错误日志不保存原始接口响应。status增加待处理新旧时间及冷却状态。
- 离线：uv run pytest -q，143 passed；包含新稿优先于一周前高分稿、旧稿限额、接口429批次中止/跨阶段冷却、英文名核查、采集锁与处理锁独立等回归。
- 真实：work --limit 1成功生成上述新稿（processed=1、failed=0），随后同轮旧版运行实例额外选稿返回AI_HTTP_429，未声称接口已无限额。新版本达到处理名额后不额外审核。公网anime.xml HTTP200、34篇，首项《忍者学校》动画公布试播影片、图像与歌曲，pubDate=2026-11-06 01:00:00 UTC。摘要、背景与解读均在，正文无模型/供应商身份标签。
- 已备份SQLite至私有配置目录，安装并启用anime-rss-collect.timer与anime-rss-process.timer；HTTP只读服务已重启。真实稿件正文经过格式与引用规则校验，不等于全部事实与译名均经过人工审校。
- 拆分后02:45 UTC定时采集8秒左右完成并新增1条候选；处理服务02:45:28同时运行。5个日本来源成功，Comic Natalie仍HTTP405，属于已知取源失败，未计为成功。


## 动漫详情正文提取修复（2026-11-06）

- 实际数据库39篇已发布动漫稿：ANN11篇、MANTAN6篇为feed_excerpt，AnimeHack9篇、Anime!Anime!13篇为article。此前错误原因未单独记录，不能把所有历史失败都归为同一HTTP状态。
- 实测最新ANN、MANTAN和Anime!Anime!页面均正常下载，前两个站通用article/main正文提取均0字符，专用选择器此前缺失。新增ANN KonaBody与MANTAN正文段落提取，避免抓取广告推荐。ANN实页从0恢复2949字符；MANTAN实页正文容器可正常提取。
- 修复摘要回退缓存被当作成功全文而永久复用的问题。已发布历史摘要不自动改标记、不宣称已完成重写，后续rewrite会重新抓取详情。
- uv run pytest -q：146 passed，覆盖两个站的正文容器、广告排除和已缓存摘要再次尝试详情。


## 综合动漫选稿范围放宽（2026-11-06）

- 用户授权放宽范围：声优/采访/幕后/音乐/展映活动/周年/重播与单集实质预告正常收录，有作品关联及具体新内容的联名、主题咖啡店、周边与榜单可作轻资讯；重复、无关、纯导购与无依据传闻仍过滤。
- MIN_SCORE从65调整55，提示词、校验、生成队列及status统计使用相同门槛；评分55–64的轻资讯须明确publish，不能仅降分后绕过审核。
- 审核记录新增policy_version（当前2，旧记录迁移为1）；最近24小时的旧版skip/hold、未发布且非已知重复稿自动进入重审，成功后不重复重审，不直接批准旧稿。SQLite已备份，线上迁移发现44条符合重审条件。
- uv run pytest -q：148 passed。新增行为覆盖60分作品联动稿进入生成队列、旧规则轻资讯重审一次、已知重复/旧稿/当前版本skip不重审、旧表升级保持原决定。
- 真实review --review-limit 12调用返回AI_HTTP_429（12条审核失败，0条新批准），遵守供应商冷却和重试，不宣称已增加公开篇数。独立worker定时器保持启用，后续运行加载新规则。


## RSS 配图与网站请求减量（2026-11-06）

- 从原报道HTML提取最多3张图片引用，新增图片元数据与检查时间字段；正文封面/配图位置固定、原图说明与来源保留，同时输出media:thumbnail和media:content。图片文件未下载或托管，不声称已完成订阅者网站的前端验收。
- 新增公开页缓存、失败缓存、跨进程主机访问间隔与网站429冷却；与模型端AI_HTTP_429分类、日志阶段和状态字段分开。缓存到期及同站预约在数据库持久化，--force仍保留网站冷却保护。
- uv run pytest -q：161 passed，覆盖图片范围/去重/大图链接/侧栏排除、不安全URL过滤、图文与Media RSS字段、GUID保留、页面复用、主机间隔、网站429使同站停抓而其他站继续、图片补抓不改变已有摘要或素材范围。
- SQLite备份后运行media --limit 3：updated=3、failed=0，无模型调用。公网anime.xml HTTP200，最新《装甲骑兵》腕表稿、《忍者学校》稿、《我心里危险的东西》第三季稿分别出现3/3/1张图片及结构化图片字段。历史摘要范围说明保留。
- 后台处理定时器部署期间短暂停止，完成后恢复；采集定时器持续启用。后续collect每轮最多补2篇旧稿图片，不集中抓取所有历史条目。


## 上游推送采集原稿、本机整理发布（2026-11-06）

- 新增POST /feeds/ingest，接受用户约定的batchId/items原稿结构，独立Bearer认证，1–50条/2MiB上限，字段/日期/公开URL/图片全部校验后事务入库。URL规范化去重，批次摘要保证相同批次幂等，冲突409，非法输入整批拒绝；不以返回202冒充已发布。
- 原稿正文、上游id/guid、标签、中文标题提示、抓取时间与图片保存入库。相同已发URL不重复生成；未发布本地候选接管或原稿实质变化时重新审核，相同重复稿保留已有决定。上游最多50张图片（含封面、去重后）全部进入图文正文和Media RSS，签名图片链接原样保留，不套用本机采集3张限制。
- ANIME_INTAKE_MODE=push，停用并disable本机collect.timer，旧本地未发布积压不参与审核/生成；已发布内容和RSS地址保持。推送正文/摘要直接交给原处理流程，不回抓原新闻，背景核查也跳过同一原文URL；译名/补充背景核查保留，模型、Go网关、high配置和模型凭据未改变。
- 专用接收凭据仅保存在私有env及upstream-auth.env（0600），没有写入仓库或输出。原始数据/批次回执按30天清理；GET RSS仍只读，认证POST独立写入。
- 离线uv run pytest -q：176 passed，覆盖认证/体积限制、全批校验与回滚、批次重试、URL去重、频道冲突、完整多图、推送不回抓、旧本地积压隔离与接管后不反复审核。
- 公网真实接口：无认证401、非法batch422；使用既有真实已发报道及已有缓存原稿做交接验证，首次202（added=0、duplicates=1），同批重试200/replayed=true；没有引入虚构新闻。公网anime.xml继续HTTP200。
- 部署后确认collect.timer disabled/inactive，process.timer enabled/active，web.service active。实际worker加载push模式后无新输入时正常返回processed=0、failed=0，不继续处理本地积压。另一台采集服务器尚需按ANIME_UPSTREAM_API.md配置接收地址与专用令牌；未声称跨服务器自动推送已经联调完成。


## 上游 SVG 图片引用支持（2026-11-06）

- 接收接口及RSS渲染支持上游SVG封面和正文图，去重后仍最多50张；保留签名查询参数、原图说明和图片顺序，Media RSS标记image/svg+xml。SVG作为外链img呈现，未接收或内联SVG源码，也未实现图片下载/转码/视觉筛选。
- 本机历史自动选图仍过滤装饰SVG；上游明确指定的作品标志可正常保留。契约文档已更新，原认证令牌、模型配置和订阅地址保持。
- uv run pytest -q：177 passed；新增SVG封面、正文SVG、PNG混合提交后完整入库及RSS输出的回归，覆盖大写扩展名与签名URL。
- 已重启接收服务。公网验证首条SVG通过校验，第二条故意非法导致422/items[1]，数据库确认整批未落库，未向公开RSS引入测试新闻。最终显示仍由订阅端SVG支持和原图可访问性决定。


## 15天保留与运行维护（2026-11-06）

- 依照上一轮建议补齐SQLite运维，未部署Redis。ANIME_RETENTION_DAYS及代码默认值均改15，接收日期校验、资讯/历史版本/原稿与回执清理、RSS展示统一使用该窗口；模型、high、令牌与推送/订阅地址保持。
- 先做一致性备份并在临时库恢复验证，再切换15天窗口；实际清理4条过期资讯，剩411条，公开订阅120条。完成后再次备份验证411条可恢复，文件在私有daily目录，目录0700/文件0600。自动备份文件轮换15天，历史快照内容与在线15天窗口的区别已在运维文档说明。
- 新增每日03:10 UTC持久备份timer：backup API支持WAL已提交数据，快照转换独立DELETE日志格式，integrity_check及隔离恢复成功后才原子落盘/轮换，失败保留旧备份。手工备份目录不纳入自动清理。
- 新增每5分钟监测timer：积压、处理失败、worker异常/心跳、备份过期/失败；告警持久化、去重与恢复记录，业务部分失败单独可观察。支持可选通用HTTPS Webhook和发送失败重试，但目标尚未配置，实际仅记录本机journal/认证查询，没有向其他项目或频道发送消息。
- 新增认证GET /feeds/ingest/status?batchId=...及/feeds/ops，使用原Bearer。正确区分待审核/待生成/重试/已发/跳过/待判断，settled不等于allPublished；GET保持只读，批次ID通过params编码（包含#的实际批次成功查询）。
- 新增上游首次接收时间及旧数据回填，队列延迟按真实接收而非旧本地发现时间计算，避免接管老稿误报。原本本地积压仍与push队列隔离。
- uv run pytest -q：187 passed，新增WAL备份恢复、失败备份保留旧文件、15天清理、状态分类、接口认证只读、监测去重/恢复、Webhook失败重试及凭据不入日志、worker失败/部分失败、上游接管积压计时等行为验证。
- 公网验收：未认证ops401，认证ops200/retentionDays15/push，最新批次状态200：published4、retry_pending4、held2、skipped2；备份verified存在、RSS200并显示保留最近15天，数据库过期资讯剩余0。当前监测识别4条重试任务并产生processing_failures告警，未声称业务全部无错误。
- 已安装并启用backup/monitor定时器，process定时器继续运行，collect定时器继续停用。备份当前本机保存，异机复制与外部主动告警目的地未配置。


## 可选Slack告警适配与主流程隔离（2026-11-06）

- 用户提供工作区与目标频道，但尚未提供实际Incoming Webhook；没有把工作区页面当发送接口，没有声称已联通Slack。后续用户要求保证资讯主流程、减少配置步骤，通知保持可选，未启用外部发送。
- 增加Slack原生text/blocks格式、HTTP200+ok确认、告警/恢复去重与失败重试，保留原通用Webhook。避免把旧通用Bearer令牌发送给Slack，不发送从未通知过的历史告警恢复，URL/响应内容不入日志。
- 提供交互隐藏输入configure-slack及显式notify-test命令；修改私有env采用原子写入0600，模型/ingest密钥保留，未使用真实Slack凭据测试。文档说明频道绑定发生在创建Webhook时，不由消息字段覆盖。
- uv run pytest -q：198 passed，包含Slack消息格式、错误响应不误报成功、失败重试、恢复通知、无效工作区拒绝、私有配置保持凭据与不泄密等回归。主流程接收/状态/图片/15天保留原测试继续通过。


## 常驻 OpenCode 2 ACP 替换（2026-11-06）

- 用户明确授权将编辑整理替换为ACP。实现私有常驻协议管理服务，opencode2 v2.0.32、Go Flash/high，独立原生目录和凭据，session/new + set_config_option + prompt + delete，复用进程、隔离任务会话；模型/Go密钥、ingest令牌、图片、15天保留及RSS入口不变，无HTTP自动回退。
- 完成原生握手、模型/high核验、最小JSON推理与实际公开页webfetch；原生成功调用usage记录transport=acp及真实session_id。权限限制终端/文件/子代理，记录实际完成的网页来源，拒绝模型伪造出处。
- 发现并修复客户端断连后未关闭Unix连接的退出竞态；补齐断连取消/会话删除测试。OpenCode工具拒绝导致cancelled时，允许一次同会话仅据已有资料恢复；输出未完成则保留待重试。
- 首次测试出现429和incomplete/cancelled，均未发布。后续真实《乌龙派出所》浮世绘稿在一致性副本processed=1/failed=0，核对线上原稿仍相同后写回，原URL/GUID/发布时间保留，内部usage确认ACP/high/2.0.32。清理重复译名及JSON双重转义段落，避免正文出现反斜杠换行。
- 公网anime.xml HTTP200，目标稿存在、摘要/背景与解读/8张图片完整，无模型身份标签；ops200/aiBackend=acp/retentionDays15，待处理由4变3。剩余3条旧失败任务依旧自动退避重试，未声称全部发布完成。
- uv run pytest -q：211 passed。协议测试只运行假子进程和临时Unix socket，不调用真实模型或数据库；需主机执行权限，默认沙箱线程退出行为曾导致测试卡住，改在主机权限验证。已清理旧测试进程，不影响生产OpenCode。
- ACP服务已启用且常驻，处理timer恢复，接收及RSS持续服务。切换前完成一致性备份；原生会话完成/失败后删除，运行目录随服务生命周期管理。交接文档ANIME_ACP.md。
# 成品网站主动推送（2026-11-06）

- 用户要求处理完成后推送。新增 SQLite 持久 outbox，成品和任务同事务保存；完成后立即尝试发送，独立 systemd timer 每30秒检查重试，沿用原 ACP/模型和 RSS 地址。
- 成品包含中英文整理标题、摘要、背景与解读、Markdown/HTML、来源、配图（含SVG）、参考资料及15天 expiresAt。快照事件具稳定幂等键和递增版本，网站按 sourceUrl 更新并抵御旧消息覆盖。
- 严格验证网站 JSON 确认，重定向/错误确认/超时不误报成功；全目的地退避、Retry-After、120秒租约恢复。发送失败不重新生成、不抹掉已整理稿，日志不包含地址令牌或响应正文。
- 完整离线回归 uv run pytest -q：223 passed；补充现有处理成功测试对自动入队的断言后，处理与成品投递相关30项再次通过。假 HTTP 验证鉴权、可选HMAC、图片、同事务回滚、幂等、429/500/超时/重定向重试、过期清理及并发租约。
- 部署前完成约50MB一致性备份并恢复验证。已安装并启用 anime-rss-site.timer，执行成功；仅补入现有已完成上游稿，未重新调用模型。运行中继续有新稿完成，状态验收 pending19/retrying0。
- 本机 RSS 与认证 ops 均 HTTP200。网站 URL/token 尚未提供，configured=false/authenticationConfigured=false，真实发送为0、状态 awaiting_configuration；没有声称网站已接收。网站接入契约见 ANIME_SITE_PUSH.md，仍需网站端实现/提供接口并联调。

## 网站 Worker 批量接口联通（2026-11-06）

- 用户提供成品 HTTPS Webhook 并将令牌配置到私密文件。仅检查凭据存在性；将网站地址及 batch_v1 选择器写入私有 env，未输出令牌、未改变模型/ACP配置。
- 添加网站适配：请求 {batchId,items:[…]}，沿用 RSS GUID，提供 link/sourceUrl、contentHtml/contentMarkdown、图片及频道。每条独立请求便于重试；原单事件协议仍可显式使用。匹配 ok=true、原 batchId、received=1 才确认成功。
- 真实首条成品获 HTTP200/received1/skipped0，同条稳定 GUID 重推后获正式确认。继续发送发现网站拒绝空封面 coverUrl=null（422）；修复为省略缺失封面，原失败任务重试成功。未省略有图稿件图片。
- 联调时已有发送定时器并发消费，累计28个事件获确认、retrying0；最后新增稿手动发送 delivered1/failed0。RSS及认证ops均200，站点推送timer继续每30秒检查，RSS15分钟兜底不变。接口确认不等于浏览器页面缓存及渲染验收；未独立验证网站按 version 抵御旧更新。
- 新增批次结构/稳定GUID/正文/图片/错误及缺失确认拒绝/无图字段省略测试；最终完整回归228项通过。

## 上游决定选题，本机逐条整理（2026-11-06）

- 用户明确要求上游推什么就整理什么，本机不判断选题价值。push 模式跳过全部编辑评分调用；生成队列不再依赖 publish/score，也不受旧 skip/hold/error 记录阻挡。保留记录供历史审计，不改写原有稿件或已发成品。
- 按实际上游接收顺序排队，共用本轮处理容量，移除每轮旧动漫及漫展最多一条的限制；重复URL去重、格式校验、15天保留、内容事实核查、推理失败退避与网站发送重试保持。
- 认证批次状态对push未成稿返回queued或retry_pending，不再显示待选稿/跳过/搁置；监测积压统计包含之前被选稿挡住的条目。真实检查58条未完成、其中27条历史选稿阻挡解除，生成队列可取满6条。没有声称这58条已完成。
- 正在运行的处理任务不强制终止，下一轮自动读取新代码；Web服务已重启加载新状态口径，ACP与模型配置不变。
- 行为测试验证未审核原稿可直接整理、skip/hold/error及零分仍全部入队、多篇漫展不受单篇限制、推理退避继续生效、选稿接口不对push调用模型、旧决定不歪曲批次及积压状态。完整离线回归229项通过。
# 单ACP进程、三个编辑线程并发（2026-11-06）

- 用户授权改为三个线程并行、无需启动多个OpenCode。push work新增ThreadPoolExecutor(max_workers=3)，单调度批次中央领取互不重复的6条稿件；每个线程独立SQLite连接及HTTP池，沿用process文件锁防重复批次，不持有写事务执行网络或模型请求。未提交结果崩溃后仍保持待处理，不新增租约等待。
- ACP由单active改为sessionId映射，工具/正文/权限额度/取消future分别隔离。初始化加锁只启动一次原生进程，RPC帧串行写入但prompt允许同时等待；服务信号量上限3，会话删除失败不杀死其他会话，退出时取消在途连接任务。模型/Go/high、私密凭据、选材职责及订阅地址不变。
- 三线程离线行为测试覆盖真实重叠、最多3路、6条各只执行一次、每线程数据库连接可用、单篇失败仍完成其他5条、共享429冷却后待启动任务不再调用模型；假ACP子进程必须同时收到3个prompt才交错输出，验证单次initialize、正文隔离、会话清理及定向取消不影响其他会话。完整uv run pytest -q：234 passed。
- 无在途批次时暂停process.timer，完成约64MB一致性备份并恢复验证，再部署三路服务配置。只重启一个ACP，恢复处理定时器；原生OpenCode2.0.32真实health确认concurrency3/activeSessions3且同一PID。
- 首个生产批次约84秒，processed5/failed1；失败为AI_unverified_name_choice，保留原稿退避重试，没有声称全部成功。5篇真实成品usage均记录ACP及不同原生session；网站pending0/retrying0，RSS与认证ops均HTTP200。随后继续自动处理剩余队列。

## 持续三路排空与最多三次失败归档（2026-11-06）

- 用户要求不再每6条暂停，且所有自动重试限制次数。生产改为work --drain，保持最多3路、有一路完成就立即领取下一条；可处理队列清空或仅剩等待退避/全局冷却时结束本轮，timer继续每60秒唤醒。取消45分钟整轮超时，保留单请求超时，并每30秒或完成事件写心跳与累计进度，避免长轮次被误报无活动。ACP仍为一个常驻原生进程。
- 整理、网站成品投递和可选告警通知均最多自动尝试3次（首次计入，共最多两次重试）；第3次仍失败归档停止自动调用，任务ID/阶段/每次错误码/次数/时间保存anime_failure_log。成功稿不会因网站失败重新生成；普通retry-now及上游重复推同URL都不会复活归档任务。
- archive_exhausted对旧超限未完成任务只归档一次，保留真实历史次数。生产迁移24条（含旧本地未完成稿），其中当前push队列6条；随后2条push稿第3次失败自动归档，已观察push archived8。未声称归档稿已成功或全部积压已清空。
- 提供failures查询与显式requeue --article-id / anime_site requeue --event-id；人工恢复不删除错误历史，原稿/成品/错误记录继续遵守15天保留。认证ops和批次状态区分archived_failed，settled不代表全部发布。只读诊断及人工恢复不占处理批次文件锁。
- 完整离线回归241项通过，验证超过原批量上限持续处理9条、慢任务不阻塞其他路补位、整理及HTTP投递恰好3次后停止、每次失败留痕、历史任务归档幂等、告警最多3次、归档重推预算不重置、人工恢复保留历史、心跳及归档状态可观察。
- 部署前约65MB一致性备份并恢复验证，更新process服务为--drain/TimeoutStartUSec=infinity，恢复timer，未重启ACP或改变模型。真实服务运行中显示累计处理及失败心跳，网站pending0/retrying0/archived0，RSS与认证ops均HTTP200；仍在继续处理剩余队列。

## 引用导读、结构化正文与必要配图（2026-11-06）

- 用户要求每篇以两三句话导读引用块开头，再写充分的事实正文与必要背景；下游支持Markdown。本机新增body_blocks受约束结构（段落/小标题/列表/表格/引用/图片ID），统一生成Markdown及安全HTML，不再把导读当唯一正文。生产ANIME_RICH_REQUIRED=1，缺失正文按原有三次尝试归档规则处理，旧稿继续兼容，不批量重算。
- 采集输入新增元数据解析保存：contentStatus、contentBlocks、version类型校验及图注/版权/位置上下文/尺寸。full/partial/excerpt分别处理，部分正文明确标记；模型取得来源说明与候选图片，最终只引用存在的图片ID。不把上游version的字段接收说成已完成全部原稿修订策略。真实最新旧批次尚无结构化块，新格式接收与渲染通过离线样例验证。
- 图片规则过滤分享图标/广告/装饰小图/重复尺寸及无任何说明或上下文的裸图链，不按CDN或SVG一刀切。只展示选图，Markdown、RSS HTML、Media RSS、封面及images数组一致；图注只依据原caption/alt翻译，单有邻近正文不允许编造视觉描述，未接入视觉识图。原版权说明保留。
- 上游正文仍限60000字符，移除最终生成前静默截为30000字符的旧逻辑。译名、引用来源与公开行文校验也覆盖新正文块，模型名或AI认为等身份话术仍拒绝；三路/单ACP/最多三次尝试/15天保留不变。
- 完整uv run pytest -q：253 passed。新增12项图文行为验证，含导读位置、重点/代码安全、GFM表格、穿插配图、图注版权、未知图片/非法块拒绝、脚本和任意链接转义、partial元数据、正文身份校验和超过30000字符材料不截尾。
- 部署前约65MB一致性备份并恢复验证。当前无在途批次时暂停调度，用真实Dragon Ball Super: Beerus已发稿在私有DB副本经现有ACP/high生成成功：processed1/failed0，12个正文块含表格/图片/列表/引用。核对原稿，对原文相互矛盾的电视与网络播出间隔明确保留不确定性，补回原文明确的图片版权。
- 验证线上原稿全行指纹未变化后，同事务写回结果及发送任务，保留GUID与原发布时间、递增成品版本。网站返回成功确认delivered1/failed0；本机RSS200，目标稿以blockquote开头，有table/figcaption、只1张选图，无模型身份标签。网站pending0/retrying0/archived0。更新处理服务并恢复timer，ACP未重启；前端实际渲染未另做浏览器验收。预览reports/anime-rich-preview.md。

## 译名采用自然翻译与原文回退，不阻断整篇（2026-11-06）

- 用户明确要求不因译名严苛核验导致资讯失败。移除AI_invalid_name_choice/AI_unverified_name_choice的发布硬门槛；可选名称元数据畸形只记name_diagnostics，合理直译可无网页逐字证据，不确定专名保留原文。已有可靠译名优先，未经核实的译法source_id置空并仅内部标记，不伪造官方/资料背书。未知补充事实引用及其他内容校验继续保留。
- 名称回退覆盖导读、正文块和背景，内部诊断不加入公开RSS或网站载荷。更新提示词要求kind/confidence和可空source_id，译名不确定不再要求失败。
- 只读确认8条旧稿的material与上游contentText全部一致（53–90字符），不是本机截全文；当时上游只给简介级素材。旧429在当时HTTP模型调用链产生，不能由安全错误码进一步归因软件、网关或额度；未声称是采集网站429。
- 部署前约67MB一致性备份并恢复验证，处理空闲时暂停timer。策略修复后一次性人工恢复这8条并纠正为feed_excerpt，保留旧失败历史，新预算仍最多3次，未改变ACP/模型/high/并发/图文输出/15天保留。
- 完整uv run pytest -q：261 passed；新增8项名称策略测试及更新原硬拦截测试，覆盖畸形名称元数据不阻断、自然翻译不伪造来源、不确定专名原文回退、可靠译名优先、有把握的人名允许翻译，未知事实来源仍拒绝。
- 真实恢复任务已观察4条成功，包括旧429稿；结果同时出现已核实译名、无逐字网页证据的合理译法，以及不确定ヨワラー保留原文，证明不再被旧译名门槛阻断。其余任务继续自动处理，最终状态另按实时队列查询。
- 最终复核8/8整理成功、8/8网站投递成功；当前push队列pending0/retrying0/archived0，网站pending0/retrying0/archived0。8篇均标明仅取得摘要、保留引用导读与结构化正文，内部name_diagnostics/译名可信度标签未泄露到公开HTML或Markdown。

## 原稿视频链接、官方iframe与上游升版补链（2026-11-06）

- 用户授权用官方iframe呈现来源视频，不下载/代理/转码、不保证平台播放、不进行音视频理解。接收contentText/段落中的YouTube/B站链接以及可选videoUrls（每条最多20），按平台视频ID去重，严格匹配官方域名和ID生成固定播放器URL，不采用上游/模型任意iframe HTML或属性；未知平台不嵌入。
- 原生JSON正文支持引用已知video_id安排位置，程序补充未定位的来源视频于事实正文后、背景前，始终附原平台观看链接。YouTube使用youtube-nocookie，B站官方player，默认autoplay0、16:9自适应、懒加载、strict-origin-when-cross-origin，不沿用图片no-referrer。
- 上游版本幂等已实装：低版本及版本化稿件之后的无版本旧包跳过；同版本同实质内容不触发ACP或中断在途任务，同版本不同内容409。新版本只补裸视频链接或显式视频字段时保留已发正文、直接排队新成品；正文/图片实质变更才重新整理，GUID与原发布时间保持，旧版快照继续可读，完成后按GUID去重替换。
- source_generation条件提交防止原稿更新期间旧模型结果/错误回写覆盖新素材，并清理旧核查缓存。仍保持三路、单ACP进程、最多三次及15天保留。回执新增updated/mediaUpdated/staleSkipped。
- RSS和网站采用同版播放器HTML及观看链接，过滤iframe的阅读器仍有文本入口。RSS新增news:version（urn:anime-rss:news:1）与成品投递版本一致；下游RSS兜底需解析并走同一防旧版本规则，无版本旧RSS不能同时间戳覆盖已有推送版本，避免回滚播放器。
- 完整uv run pytest -q：282 passed，新增21项验证URL各种形式归一、伪造域/用户密码/无效ID拒绝、只生成固定iframe、插入位置/观看链接、无模型视频补链、版本重复/冲突/防旧覆盖、快照可读及在途结果过时保护。
- 部署前约67MB一致性备份并恢复验证，处理空闲时暂停/恢复timer，重启接收Web加载逻辑，ACP未重启。发现5篇已发原稿确有YouTube链接，未添加外部猜测链接，零ACP调用补送：delivered5/failed0，全部保持原GUID，网站pending0/retrying0/archived0。
- 公网anime.xml HTTP200，抽验目标稿含YouTube官方iframe、原平台观看链接、news:version。没有声称网站前端清洗器/CSP已放行或视频实际可播放；下游需要放行两个官方frame域、保留生成的iframe并识别RSS版本。交接ANIME_VIDEO_HANDOFF.md。

## 429日志排查、安全退避与Go Muse Contributor/high备用（2026-11-07）

- 用户要求核对429原因，随后明确授权Go Muse Spark 1.3 Contributor/high临时备用。查systemd批次时间线确认单处理服务/文件锁，无上一轮未结束又叠加新批次；当前是同轮滚动3路，每路完成后补下一条。成功与429请求交错存在，不能由429直接认定请求过快。
- 原生专用opencode.log未保留这些请求的完整错误响应，原ACP只记安全AI_HTTP_429。查询官方status.opencode.ai及/api/status，Go deepseek-v4.1-flash当前degraded，本日北京时间10:09起事件仍未恢复，网页标供应方异常、API后续标latency；与本机错误时段重合，是服务端波动的重要依据，未把它当成每次429精确归因，也未断言额度耗尽。
- 新增白名单错误诊断：HTTP状态、固定供应方码/分类、额度窗口、退避秒数，不输出原始message/body/headers/密钥/请求或思考；识别容量拒绝、普通429和Go额度耗尽，传递Retry-After秒数/HTTP日期/retryAfterMs及ACP next时间。已有默认保守退避保留。
- 配置用户指定主备模型：deepseek-v4.1-flash/high为主，muse-spark-1.3-contributor/high为备，均走同一Go提供方与常驻ACP。主429后结束并计入当前文章尝试，内部AI_primary_429_fallback_ready只短暂等待，下一尝试走备用，不在一次尝试内隐藏额外模型重试，每篇仍最多3次。
- 主模型至少15分钟或更长服务端提示时间后只放1路恢复探测，其他走备用；旧在途成功不能撤销较新的429冷却。备用也429则退避，两者都冷却时未发送请求不计文章尝试。路由状态在0600私有文件持久保存，重启不忘冷却，无第三模型/HTTP自动回退，不修改账号隐私或主动启用按量计费。
- 完整uv run pytest -q：308 passed；诊断与主备专项覆盖容量/额度区分、HTTP日期/毫秒退避、敏感内容不入日志、定向取消、持久冷却、下一尝试切换、普通错误不切模型、避免双模型来回重试、单路恢复探测、旧在途成功不撤销切换及三次预算/未发送不计数。
- 在无在途任务时加载更新，真实最小备用推理JSON成功，实际model=muse-spark-1.3-contributor、effort=high。恢复自动调度；针对原4条429归档做一次人工预算恢复，旧失败历史保留，后续仍最多3次。约85MB数据库备份已完成并恢复验证。
- 生产已实际发生新的主429并自动激活备用，原生health确认当前路由Muse/并发3；已有真实文章经Muse+ACP+high成功，网站投递无积压。并非所有任务已成功：复核时仍有1条因AI_unknown_research_reference达到三次上限归档，事实引用检查继续保留，不自动复活。交接ANIME_MODEL_FALLBACK.md。
