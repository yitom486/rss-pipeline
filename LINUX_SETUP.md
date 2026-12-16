# Linux 安装、换机与排查

下面从一个空目录开始。科技和动漫可单独部署。默认使用当前用户，示例中的 `$HOME` 在 shell 中展开。随仓库提供的 systemd 文件另有固定路径，安装前见下文。

## 1. 准备环境

安装 Git、Python 3.12+、uv、Bun。科技或动漫 Codex 模式另需 Codex CLI，OpenCode 2 服务需要 opencode2。私有仓库需先配置 GitHub 访问权限。

```bash
git clone https://github.com/yitom486/rss-pipeline.git
cd rss-pipeline
uv sync --frozen
(cd sidecars/acp && bun install --frozen-lockfile --ignore-scripts)
uv run --offline pytest -q
```

仅运行直连模式时可以跳过 Bun 桥接安装，完整测试仍需要 Bun 和 SDK。使用 Codex 时以运行服务的用户执行 `codex login status`，未登录再执行 `codex login`。模型生成会消耗对应账号的额度。

## 2. 科技机器人

仅在首次安装时创建配置。已有机器先备份，避免覆盖凭据。

```bash
umask 077
test -e .env || cp .env.example .env
chmod 600 .env
```

编辑 `.env` 填写 `TELEGRAM_BOT_TOKEN` 和个人 `TELEGRAM_CHAT_ID`。先检查配置，再决定是否启动。

```bash
uv run python -m rss_pipeline.news_plan tech --env-file .env
codex login status
```

`uv run rss-bot` 持续轮询消息。另一个终端执行 `uv run rss-pipeline` 会发起一次真实采集、生成和投递。同一令牌只启动一个轮询进程。定时采集与对话需要共享 `RSS_DB_PATH`、运行用户和 Codex 环境。默认 cron 模板在每小时第 5 分钟执行。

## 3. 动漫与漫展

首次配置示例采用 Codex 和本机采集。用自己的配置目录可以避免普通用户写入 `/root`。以下命令在同一个 Bash 终端执行。

```bash
umask 077
cfg="$HOME/.config/anime-rss/env"
db="$PWD/anime.db"
mkdir -p "$(dirname "$cfg")"
test -e "$cfg" || cp anime.env.example "$cfg"
chmod 600 "$cfg"
anime_args=(--env-file "$cfg" --db "$db")
uv run python -m rss_pipeline.news_plan anime --env-file "$cfg"
uv run python -m rss_pipeline.anime status "${anime_args[@]}"
```

`status` 会打开数据库并初始化表。只想检查配置请停在 `news_plan`。根据[配置速查](CONFIGURATION.md)编辑文件，再次预览。`serve` 读取已有数据库，默认监听本机 8787。先验证空库能正常提供订阅。

```bash
uv run python -m rss_pipeline.anime serve "${anime_args[@]}"
```

另一个终端检查 `curl -fsS http://127.0.0.1:8787/feeds/all.xml`。在原终端停止前台服务后或在已设置相同变量的终端中按需执行以下命令。`collect` 联网取源，`work` 会使用模型、生成成品并可能推送网站。

```bash
uv run python -m rss_pipeline.anime collect "${anime_args[@]}"
uv run python -m rss_pipeline.anime work "${anime_args[@]}" --limit 3
uv run python -m rss_pipeline.anime status "${anime_args[@]}"
```

`push` 跳过 collect，使用[认证收稿](CLOUDFLARE.md)，可用 `work --drain` 连续处理就绪稿件。`hybrid` 和 `local` 用分批 work，混合模式建议 `--limit 4` 起步。生成文件在 `reports/anime-rss/public`，HTTP 服务从数据库读取。

## 4. 定时运行

[deploy](deploy/) 是模板目录。安装副本前核对 WorkingDirectory、运行用户、PATH、uv 绝对路径、数据库、配置文件和日志位置。模板按 `/root/rss-pipeline` 布局编写。非默认目录为动漫命令显式追加 `--db` 和 `--env-file`，备份另设 `--backup-dir`。OpenCode 代理的工具命令、运行目录和二进制也有固定路径，见 [ACP 说明](ANIME_ACP.md)。非默认布局可先采用 Codex 编辑。

**升级提醒**　原有模板可能通过 `--base-url` 写死站点。新版 collect、process、web 模板从配置读取 `ANIME_PUBLIC_BASE_URL`。替换前把真实公开地址写入配置并保留 `/feeds`，否则会使用 localhost。更新 Git 不会覆盖已安装的单元。

| 单元 | 何时使用 |
| --- | --- |
| `rss-bot.service` 与 `rss-pipeline.cron` | 科技轮询及采集。cron 是用户 crontab 条目，合并到已有任务，不覆盖其他任务 |
| `anime-rss-web.service` | RSS、接收原稿、批次及运维查询 |
| `anime-rss-collect.timer` | local 或 hybrid，每 15 分钟触发，国内来源按 12 小时间隔检查 |
| `anime-rss-process.timer` | 每轮结束约 30 秒后再次触发。模板使用 --drain，仅 push 下生效 |
| `anime-rss-acp.service` | OpenCode 终审或初稿。依赖 model-guard 和 research 两个服务 |
| `anime-rss-site.timer` | 网站投递重试 |
| `anime-rss-backup.timer`、`anime-rss-monitor.timer` | 快照及告警，见[运维](ANIME_OPERATIONS.md) |

只用 Codex 或 HTTP 且没有 OpenCode 初稿时，从 process 服务安装副本中删除 `Requires=anime-rss-acp.service` 和 After 中对应的依赖。使用代理时设置正确的 socket。把所需 .service 及配对的 .timer 安装到 `/etc/systemd/system/`。下例适用于已配置好的本机采集环境，启用后会真实运行任务。

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now anime-rss-web.service anime-rss-process.timer anime-rss-collect.timer
systemctl list-timers 'anime-rss-*'
```

## 5. 更换设备与回退

1. 在新机完成安装、离线测试和配置预览，先不启动轮询、推送和定时任务。记录旧机提交号、单元覆盖、cron、公开地址和队列状态。
2. 暂停上游提交，等待在途请求结束，停止旧机的定时器、cron 条目、轮询、worker、网站投递和收稿。注意定时器停止后已运行的 service 仍可能在写库。
3. 对两个数据库分别做一致快照。以下在旧机仓库根目录执行，按实际路径调整。快照目录应放在仓库外。

```bash
umask 077
snap="$(mktemp -d)"
uv run python -m rss_pipeline.anime_ops backup --db "$db" --env-file "$cfg" --backup-dir "$snap"
uv run python -m rss_pipeline.anime_ops verify-backup --file "$snap/替换为实际快照文件名.db"
uv run python - "$PWD/rss.db" "$snap/rss.db" <<'PY'
import sqlite3, sys
from pathlib import Path
from contextlib import closing
source, target = map(Path, sys.argv[1:])
with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src:
    with closing(sqlite3.connect(target)) as dst:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise RuntimeError("snapshot check failed")
PY
```

4. 通过私有渠道迁移快照、配置及必要的会话存储。数据库中的线程 ID 无法单独恢复 Codex 或 OpenCode 历史。新机重新登录，保留对应运行时数据和 OpenCode 的 channel-sessions.json。不要向 Git 提交认证文件。将快照还原到新的空数据目录，避免混入旧 WAL 文件。
5. 在新机核对条目数、待处理数、历史会话和 RSS，先切换域名或 Tunnel，再逐个恢复服务和上游。核对一个批次从接收到网站确认的完整状态。保留旧机快照。
6. 若新机尚未写入，可停止新机后恢复旧机路由和任务。有新写入时先核对新批次、网站回执和 Telegram 已发送记录，迁回最新状态后再恢复，避免漏稿或重发。

## 排查断更

- **科技**　看 `/status`、`/trace 编号` 和 `/delivery`，再核对 cron、`pipeline.log` 与 Codex 登录。来源失败可单独运行 `uv run python scripts/feed_probe.py`。
- **动漫无新稿**　检查 `status` 的 intake_mode、sources、pending、provider_deferred_until。push 查最后批次，local 查采集定时器，hybrid 两者都查。24 小时断更监测区分 `upstream_stale` 和 `collection_stale`。一次成功取源或重复的批次不保证产生新稿。
- **生成失败**　用 `anime failures` 对应的完整命令 `uv run python -m rss_pipeline.anime failures "${anime_args[@]}"` 查询。修复原因后使用 `requeue --article-id ID` 恢复一条已归档未完成稿。不要盲目重发整批。
- **RSS 已有而网站没有**　检查 `uv run python -m rss_pipeline.anime_site status "${anime_args[@]}"`、网站定时器及回执。网站投递和编辑有独立的失败队列。
