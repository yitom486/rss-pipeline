# 视频接收、旧稿补链与网站嵌入

本机支持YouTube与B站官方播放器。只从来源URL提取平台视频ID，生成固定官方iframe；不下载、转码、代理、转存或分析视频画面，不保证平台实际播放成功。每个播放器始终附“到原平台观看”链接。

## 给采集端

现有方式即可：把原网页iframe对应的YouTube/B站地址提取为绝对HTTPS链接，放入contentText或contentBlocks的段落text中。不要求采集端生成iframe或最终Markdown，也不接受上游任意播放器HTML直接执行。

支持YouTube watch/embed/shorts/live/youtu.be及B站BV视频页/官方player地址。b23.tv等不透明短链需采集端展开；Aniplex自有播放器只有能提取出上述平台链接时才转为对应官方播放器，自有脚本不会被执行。

可选显式字段，每条最多20个：

```json
{
  "version": 2,
  "videoUrls": [
    {
      "url": "https://www.youtube.com/watch?v=实际视频ID",
      "title": "来源原有的视频标题",
      "captionOriginal": "来源原有的说明，没有则为空"
    }
  ]
}
```

正文链接、段落链接和显式字段会按平台视频ID去重，同一视频不同链接不会重复嵌入。URL之外的来源说明仅作素材，不声称看过画面；新稿模型可用video块选择相关位置，只有实际来源中存在的video_id才有效。

## 旧稿与版本

- 保持原source.url和上游id，发生实质变更递增上游version；只有抓取时间变化不升版。
- 版本更低或已启用版本后的无版本旧包会被忽略，回执staleSkipped计数；相同version且实质内容不同返回409，必须升版，不可反复重推同版本。
- 只补裸视频链接或videoUrls时，已发正文保留，程序直接更新图文成品、创建新投递事件，无需ACP重写。回执mediaUpdated表示新成品事件已入队。
- 正文/标题或图片素材实质变化的高版本会重新整理，回执updated表示进入更新队列；旧版完整快照继续通过RSS提供，成功后以相同GUID替换，失败最多3次归档，旧稿仍可阅读。
- 接收修订期间通过source_generation防止在途旧任务写回覆盖新素材；相同版本重复消息不打断在途处理。上游version与本机对网站输出的version是不同层次，网站成品继续使用已有递增版本，不把2、3等上游版本直接覆盖已有成品版本。

## 给网站端

网站收到的contentMarkdown和contentHtml含程序生成的官方iframe及原平台链接，另可带videos元数据。允许Markdown中的受控HTML iframe，或在自定义渲染器中按视频元数据生成同等播放器。

播放器域名仅需放行：

- `https://www.youtube-nocookie.com`：YouTube官方隐私增强嵌入。
- `https://player.bilibili.com`：B站官方外链播放器。

若使用CSP，frame-src中加入这两个域名；HTML清洗器保留官方iframe的src/title/loading/allow/allowfullscreen/referrerpolicy以及必要尺寸设置。采用strict-origin-when-cross-origin，避免给YouTube统一套图片使用的no-referrer。默认关闭自动播放，16:9自适应，延迟加载。

不能仅把视频页面URL渲染为外链芯片；需保留iframe或实现对应视频组件，才能在站内出现播放器。未知域名的任意iframe不放行。实际无法播放不影响资讯显示，仍保留原平台链接。

RSS与网站成品使用一致的播放器HTML和原平台观看链接；不支持iframe的阅读器过滤播放器后仍能保留文字链接。RSS item额外提供news:version（namespace为urn:anime-rss:news:1），值与本机成品投递版本一致。网站RSS兜底解析应读取该版本并使用同一防旧覆盖规则；无版本的旧RSS不能在同发布时间下覆盖已有push_version的成品，以免兜底回滚新内容。发送接口、鉴权、GUID、15天保留、三路ACP及最多3次尝试不变。
