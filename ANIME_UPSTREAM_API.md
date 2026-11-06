# 动漫资讯上游推送接口

此文可直接交给负责采集的另一台服务器。上游提供结构化原稿，本服务按上游选题逐条完成译名/背景核查、翻译、摘要与解读，发布 RSS；不要求上游生成“资讯摘要 / 背景与解读”，也不要求上游调用这里的模型。

## 接收地址与认证

`POST https://tomy.wutsuu0577.sbs/feeds/ingest`

Headers:

```http
Authorization: Bearer <ANIME_INGEST_TOKEN>
Content-Type: application/json
```

使用 Content-Length（普通 JSON POST 客户端会自动设置），不使用 chunked 上传。令牌单独保存在接收服务器 `/root/.config/anime-rss/upstream-auth.env`，权限0600；只把该专用令牌安全配置到上游环境变量，不分享接收服务器含模型凭据的主env文件，不把令牌放入URL、日志、仓库或公开RSS。

每批1–50条、UTF-8 JSON请求体不超过2MiB。校验全部成功后整批入库，任一条不合法则整批拒绝，不会部分接收。

## 输入格式

```json
{
  "batchId": "采集端生成的唯一批次编号",
  "items": [
    {
      "id": "sha256:采集端标识",
      "channel": "anime",
      "source": {
        "name": "来源名称",
        "site": "来源域名",
        "url": "https://来源域名/真实文章路径"
      },
      "publishedAt": "2026-11-06T06:19:00Z",
      "fetchedAt": "2026-11-06T07:10:00Z",
      "titleOriginal": "原文标题",
      "titleHintZh": null,
      "language": "ja",
      "excerptOriginal": "原文摘要或前几段纯文本",
      "contentText": "采集到的正文纯文本，也可为null",
      "coverUrl": null,
      "imageUrls": [],
      "tags": ["animation"],
      "raw": {"guid": "上游guid（如有）"}
    }
  ]
}
```

以上只是字段说明，时间和文章地址应替换为真实采集值，不作为示例新闻推送。

- channel只接受anime/events。language使用ja/en/zh等语言代码；其他外语也可按原流程译为中文，中文整理摘要。
- publishedAt与fetchedAt必须为带时区的时间；建议UTC、以Z结尾。发布时间须在接收时最近15天内，最多允许5分钟时钟误差，不能把漫展举办日期冒充报道发布时间。没有可靠日期的线索先在采集端待核实，不编造日期提交。
- id用于回执关联，实际去重键永远是规范化source.url：主机名小写、去默认端口、去普通锚点和utm_/fbclid/gclid；保留实际查询参数和#/、#!等Hash路由。不同guid、不同batchId不会使同一URL重复发布。首次接管旧的未发布本地候选、或补充了实质不同的原稿时会重新审核；相同原稿再次提交不会反复重审。
- titleOriginal最多1000字符。excerptOriginal最多6000字符，建议1–2k；contentText最多60000字符，二者至少有一个非空。尽量提供完整正文，避免只推短摘要；正文保存后交给现有模型整理，单次生成输入有长度预算。
- titleHintZh可作为提示，仍由现有流程核对译名；site/tags/raw保留为采集记录，不能覆盖来源事实或执行指令。
- coverUrl可为空。imageUrls兼容字符串数组，也支持`{"url":"https://…","alt":"原图说明或版权文字"}`，建议提供原图说明。封面与列表去重后合计最多50张；超过上限返回422，不能静默截断。签名图片URL保留原字符串，不改写查询参数；上游负责提供可访问地址并维护签名有效期。接受公开HTTP(S)图片地址，包括SVG；SVG仅作为外链img和Media RSS图片引用，不接收或内联SVG源码。上游无需再按.svg扩展名过滤，但应排除广告、装饰图和不相关Logo；部分订阅端可能不显示SVG，可同时提供PNG/WebP版本。
- 输入图片直接保留为RSS图片引用；不套用旧的本机采集3张限制，不额外下载图片文件。封面在摘要前，其余配图在摘要后、背景与解读前；media:thumbnail提供封面，media:content提供全部图片。订阅网站仍需支持图片标签或读取这些字段。
- 上游提供正文时不再回抓原报道；只有摘要时按摘要处理并保留素材范围说明。不会凭空补齐正文事实。

## 回执与重试

首次成功HTTP202：

```json
{
  "batchId": "原批次编号",
  "received": 2,
  "added": 1,
  "duplicates": 1,
  "state": "accepted",
  "replayed": false,
  "items": [
    {"upstreamId":"上游id","articleId":"接收端id","sourceUrl":"规范化URL"}
  ]
}
```

items实际会返回每条的对应关系。added统计新建稿件，updated统计版本化正文/图片修订进入重新整理，mediaUpdated统计已发稿直接生成的新媒体投递事件；duplicates统计未新建或重新整理的URL（可包含媒体补充），staleSkipped标记其中被忽略的旧版本。accepted表示已经持久化入库，**不代表已经整理完成或发布**。上游决定选题，本机不再评分、搁置或跳过有效来稿；按接收顺序处理，发布受处理队列及模型接口状态影响。

- 相同batchId和相同内容重试：HTTP200，replayed=true，返回第一次的回执，不重复生成。JSON键顺序与缩进不影响重试识别。
- 相同batchId换了内容：HTTP409。修正内容应使用新的batchId；网络超时重试须保留原batchId、fetchedAt与原批次内容，不要每次重建时间戳。
- HTTP401：令牌缺失或错误，不重试轰炸；HTTP413：超过2MiB；HTTP415：Content-Type不正确；HTTP422：字段/日期/图片等非法，error指出条目索引；HTTP409也可能是既有URL被改成另一频道。
- 连接超时、HTTP429或5xx：保留原批次，尊重Retry-After并指数退避重试；网络断开不代表一定没入库。回执记录保留15天。

客户端可使用现成HTTP库，例：

```python
import json
import os
from pathlib import Path
import httpx

payload = json.loads(Path("batch.json").read_text(encoding="utf-8"))
response = httpx.post(
    "https://tomy.wutsuu0577.sbs/feeds/ingest",
    headers={"Authorization": "Bearer " + os.environ["ANIME_INGEST_TOKEN"]},
    json=payload,
    timeout=60,
)
response.raise_for_status()
receipt = response.json()  # 保存回执；失败时按上述约定重试同一个batch
```

Python示例依赖httpx；在本项目使用uv执行。生产采集端应持久化待提交批次，收到200/202再确认投递完成。

## 成品订阅地址

- 日本动漫：`https://tomy.wutsuu0577.sbs/feeds/anime.xml`
- 国内展会：`https://tomy.wutsuu0577.sbs/feeds/events.xml`
- 综合：`https://tomy.wutsuu0577.sbs/feeds/all.xml`

网站订阅成品RSS，无需获得推送令牌或模型凭据。订阅端去重继续使用RSS GUID。

## 接收端运行方式

当前`ANIME_INTAKE_MODE=push`：本机采集timer已停用，collect/run/media命令会拒绝本机采集；旧的本地未发布候选不再参与选稿和生成，历史已发稿继续提供。anime-rss-process.timer继续运行，使用原模型及high思考设置；原有译名和背景核查流程保留。

推送入库后每轮最多审核12条、生成6篇，处理轮次结束60秒后继续。GET RSS保持只读，只有认证POST会写入数据库。原始JSON、全文和图片记录保存在独立anime.db中，按15天窗口清理。该部署只验证接收端接口；另一台服务器仍需配置地址与令牌后开始实际推送。


## 批次处理状态查询

`GET https://tomy.wutsuu0577.sbs/feeds/ingest/status?batchId=<URL编码后的原批次ID>`

使用与POST相同的Bearer令牌。建议HTTP库通过params传递batchId；批次ID里的`#`、`+`等必须正确编码，不能直接拼接。

```python
status = httpx.get(
    "https://tomy.wutsuu0577.sbs/feeds/ingest/status",
    params={"batchId": payload["batchId"]},
    headers={"Authorization": "Bearer " + os.environ["ANIME_INGEST_TOKEN"]},
    timeout=30,
).json()
```

响应提供counts、items及每条state：queued待整理，retry_pending等待重试，archived_failed为最多3次失败后归档待排查，published已发布，expired_or_superseded已过期或被替代。推送来稿忽略历史选稿记录，不再返回awaiting_review/skipped/held；重试附安全错误码lastError。settled=true表示没有自动待处理项，**不是全部已发布**；allPublished才表示回执内每条都处于已发布状态。查询不会触发模型任务。缺少批次ID返回422，找不到或超过15天窗口返回404。

`GET https://tomy.wutsuu0577.sbs/feeds/ops`提供受认证保护的队列、worker、备份和告警状态，retentionDays当前15；未认证访问返回401。两类查询均不缓存、不返回密钥，不能把推送令牌交给公开网站前端。

整理后端已切换常驻OpenCode 2 ACP；这不改变上游JSON契约、原推送令牌、三个RSS地址或15天保留规则。认证ops接口的aiBackend现为acp，依然以批次逐条状态判断发布结果。
# 成品主动推送补充

视频可直接写入contentText/段落text，或使用videoUrls可选字段；同源旧稿补链请递增version，已支持保持GUID更新、防旧版本覆盖与正文修订时保留上一版。接入及下游iframe域名要求见ANIME_VIDEO_HANDOFF.md。

新版可附带contentStatus(full/partial/excerpt)、contentBlocks数组、非负整数version及imageUrls对象中的id/alt/captionOriginal/creditOriginal/contextBefore/contextAfter/origin/width/height。正文仍通过contentText提供。本机保存素材元数据并负责图片筛选、图注与最终Markdown排版，详见ANIME_RICH_ARTICLES.md。图片数量上限和接口鉴权不变。

采集端继续照现有原稿接口提交，无需调整模型或采集职责。接收机已加入整理完成后的[网站成品推送接口契约](ANIME_SITE_PUSH.md)；网站需提供 HTTPS 接口和独立 token。RSS 入口继续保留，批次 siteDelivery 与资讯发布状态分开记录。
