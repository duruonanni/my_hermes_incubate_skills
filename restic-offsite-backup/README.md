# restic-offsite-backup

给一台 Linux 机器做**每日异地增量备份**：源目录先镜像到固定暂存路径（SQLite 先用 `.backup` 做一致性副本），
再交给 restic 只上传变化的数据块到 rclone 能到的任何网盘，每晚跑保留策略，失败发告警，
并生成一页「昨天到底备份了什么」的台账。

- 人读版（中英双语）：[`restic-offsite-backup.html`](restic-offsite-backup.html)
- 给 AI 执行的步骤：[`SKILL.md`](SKILL.md)
- 版本：**1.2.0**

它想解决的不是「怎么调 restic」，而是四个会让备份**静默失灵**的运维约束：定时器超时、
保留策略分组、快照路径、云盘 401。这四条任意一条没处理好，表现都是「每天都有日志、看起来一直在跑」。

## 装

顺序是「装 → 改配置 → 建 remote → init → 体检 → dry-run → 真跑 → 开定时器」，别跳。

```bash
# 方式一（推荐）：只取这一个目录，不需要 root
git clone --depth 1 https://github.com/duruonanni/my_hermes_incubate_skills.git /tmp/incubate-restic
cp -r /tmp/incubate-restic/restic-offsite-backup ~/restic-offsite-backup
cd ~/restic-offsite-backup && bash install.sh

# 方式二：Hermes 官方安装命令（装进 skills 目录，让 agent 自动加载）
hermes skills install duruonanni/my_hermes_incubate_skills/restic-offsite-backup --yes --force
cd ~/.hermes/skills/restic-offsite-backup && bash install.sh
```

`install.sh` 会检查前置命令、生成配置（`~/.config/offsite-backup/backup.conf`）、
生成仓库密码（600，**丢了这份密码仓库就永久打不开**）、装 systemd 用户单元，最后跑一次体检。
新装的机器体检会报「还差 3–4 项」并退出 1 —— 那是配置还没填，不是装坏了。
备份 `.db` 才需要 `sqlite3`；不需要 systemd 时用 cron 调同一个脚本。

装完继续（细节见下面的分节，或 `SKILL.md` 的第 5 节）：

```bash
$EDITOR ~/.config/offsite-backup/backup.conf   # 源目录、仓库、代理、告警
rclone config                                  # 建 remote，名字与 BACKUP_REPO 一致
restic -r "rclone:myremote:backup" --password-file ~/.config/offsite-backup/restic-password init
python3 scripts/doctor.py                      # 建好 remote 并 init 之后再体检；「定时器未启用」只是一条提醒
bash scripts/backup.sh --dry-run && bash scripts/backup.sh
systemctl --user enable --now offsite-backup.timer
```

```bash
# 方式三：整仓克隆（想同时看多个 Skill、或改 _page/ 生成器）
git clone https://github.com/duruonanni/my_hermes_incubate_skills.git
cd my_hermes_incubate_skills/restic-offsite-backup && bash install.sh
```

`install.sh` 会检查前置命令、生成配置（`~/.config/offsite-backup/backup.conf`）、
生成仓库密码（600，**丢了这份密码仓库就永久打不开**）、装 systemd 用户单元，最后跑一次体检。
新装的机器体检会报「还差 3–4 项」并退出 1 —— 那是配置还没填，不是装坏了。
备份 `.db` 才需要 `sqlite3`；不需要 systemd 时用 cron 调同一个脚本。
重跑 `install.sh` **不会覆盖**已存在的单元（你调过的超时会保留），要重装加 `--force-units`。

装完继续（细节见下面的分节，或 `SKILL.md` 的第 5 节）：

```bash
$EDITOR ~/.config/offsite-backup/backup.conf   # 源目录、仓库、代理、告警
rclone config                                  # 建 remote，名字与 BACKUP_REPO 一致
restic -r "rclone:myremote:backup" --password-file ~/.config/offsite-backup/restic-password init
python3 scripts/doctor.py                      # 建好 remote 并 init 之后，这里应该 0 缺口
bash scripts/backup.sh --dry-run && bash scripts/backup.sh
systemctl --user enable --now offsite-backup.timer
```

`backup.conf` 会被 bash 直接 source（不是纯文本解析器）：**别人给的配置等于一段脚本**，只用你自己写的。

**方式二的两个注意点**

- **本机实测：这条命令只打印一行 `Fetching:` 然后退出 0，目录没有落地**（2026-11-29）。同一台机器上
  `git clone --depth 1` 1.6 秒完成、GitHub API 可达，所以问题在 skills hub 源可达性，不在这个包。
  遇到同样情况直接用方式一或方式三；这条命令在 hub 通的环境里应该可用，我们没法验证。
- `--force`：本包脚本会调 `restic`/`rclone`/`rsync` 子进程并访问网络，Hermes 的安装安全扫描通常会把这类包判成 high-risk。
  扫描拦的是**能力**不是恶意行为；代码只有五个脚本，可自行通读。

没有 systemd 时（cron 也一样跑）：

```bash
# crontab -e，每天 03:30；时区按系统本地时区
30 3 * * * /usr/bin/env bash ~/restic-offsite-backup/scripts/backup.sh --config "$HOME/.config/offsite-backup/backup.conf" >/dev/null 2>&1
```

**备份整个家目录时**：把 `BACKUP_WORK`（默认 `~/.offsite-backup`）和 `~/.config/rclone`、
`~/.config/offsite-backup` 加进 `BACKUP_EXCLUDES`，否则暂存会把自己备份进去、且凭据会进快照。

## 三样东西，别混

| 东西 | 从哪来 | 放哪 |
|---|---|---|
| 仓库密码 | `install.sh` 生成（或自己写一份随机串） | `~/.config/offsite-backup/restic-password`，600，另存一份到密码管理器 |
| 云盘 remote | `rclone config`（名字要与 `BACKUP_REPO` 里一致） | `~/.config/rclone/rclone.conf`，600 |
| 备份配置 | `backup.conf.example` 复制 | `~/.config/offsite-backup/backup.conf`，600 |

<!-- BEGIN GENERATED: _page/md.py from page.json -->

## 1. 它做什么

一个备份脚本、一个定时器、一页台账。源目录先镜像到固定暂存路径（SQLite 先用 .backup 做一致性副本），再由 restic 只上传变化的数据块到 rclone 能到的任何网盘。保留策略只在本任务的 tag 与主机范围内生效，台账拿「这个任务上一次记的快照」做对比，失败时执行你自己的告警命令。

| 数值 | 含义 |
|---|---|
| 4 | 条会让备份静默失灵的硬约束 |
| 9 | 种云盘后端（含本地盘） |
| 4 | 个说明与台账产物（使用说明 / 看板 html / 台账 md / json） |
| 0 | 第三方 Python 依赖 |

> **备份没报错，不等于备份在跑**
>
> 这个包之所以存在，是因为我们自己那套曾经静默停了两个月：定时器一直是 enabled，日志每天都有「开始」，而备份链早就断了。唯一可信的信号是最后一行「备份完成」的时间戳。

## 2. 怎么工作

| 组件 | 作用 | 许可 |
|---|---|---|
| restic ≥ 0.16 | 内容去重、加密、快照与保留策略 | BSD-2-Clause |
| rclone ≥ 1.65 | 把云盘变成 restic 的后端 | MIT |
| rsync | 暂存镜像：多源合并、排除项 | GPL-3.0 |
| sqlite3 | 数据库一致性副本（可选） | Public domain |
| systemd --user | 每日触发、失败重试、超时 | LGPL-2.1+ |
| ledger.py（本包） | 对比上一份快照，生成台账 | MIT |

```text
sources ──rsync──▶ ~/.offsite-backup/current/<name>-<hash>
                        │  sqlite3 .backup → current/db/
                        ▼
   restic backup --tag <job> --host <host>   (dedupe, changed blocks only)
                        ▼
   restic forget --host/--tag … --group-by '' --prune
                        ▼
   ledger.py ──▶ 使用说明.md / index.html / 备份台账.md / ledger.json
                        ▼
   rclone copy docs (LEDGER_UPLOAD, optional)
   rclone copyto 2 docs to repo root (LEDGER_REPO_ROOT, optional)
```

暂存这一步解决三件事：多个源合并成一份快照、数据库先做一致性副本、排除项只维护一处。每个源在暂存区有自己稳定的一层目录，且每轮整棵重建 —— 从配置里移除的源不会继续出现在新快照里。

| 边界 | 本包怎么处理 |
|---|---|
| 数据库正在被写 | 用 sqlite3 .backup 生成副本；原库与 -wal/-shm 排除在 rsync 之外 |
| 任一配置的库缺失或备份失败 | 本轮中止并告警，不拿上一轮的旧副本冒充成功 |
| 日志/上传中的临时文件 | rsync 不做应用级一致性，这类目录要写进 BACKUP_EXCLUDES |
| 源里删掉的文件 | rsync --delete 让它在下一轮从快照消失；误删靠历史快照恢复 |
| 同大小且 mtime 未变的内容改动 | 台账识别不到（快照本身是完整的，只是这一栏漏报） |
| STAGE_MODE=direct | 只允许一个源、不能配数据库、BACKUP_EXCLUDES 不生效 |

## 3. 网盘后端

BACKUP_REPO 统一写 rclone:<remote>:<路径>，换网盘只改这一行 + rclone config。「实测」= 本机真跑过上传；「可配」= 后端存在、参数可读，但没做真实上传测试。

| 网盘 | 后端 | 要准备什么 | 状态 |
|---|---|---|---|
| OneDrive | onedrive | 浏览器授权一次；无头机器要手工搬回调 URL（个人版长期跑过） | 实测（个人版） |
| Google Drive | drive | 建议自建 OAuth client_id：rclone 帮助文本写明共享 client_id 2026 年内停用 | 可配 |
| iCloud Drive | iclouddrive (service=drive) | 普通 Apple ID 密码 + 2FA（rclone 明确不接受 App 专用密码）；令牌 30 天过期；Tier 4 实验性 | 可配，未实测 |
| iCloud Photos | iclouddrive (service=photos) | 同上；照片库不是备份仓库 | 可配，未实测 |
| Dropbox | dropbox | 浏览器授权 | 可配 |
| S3 / 兼容（B2、Wasabi、R2、MinIO…） | s3 / b2 | access key + secret + region/endpoint | 可配 |
| WebDAV / Nextcloud / 群晖 | webdav | 地址 + 账号 | 可配 |
| SMB / NAS 共享 | smb | 地址 + 账号 + 域 | 可配 |
| 本地移动硬盘 | 直接写路径 | 无；但这不算异地 | 实测 |

> **iCloud 要真实密码，官方标为实验性**
>
> 苹果不接受 App 专用密码：rclone 要普通 Apple ID 密码 + 2FA，信任令牌 30 天过期，官方把这个后端标成 Tier 4（实验性）。我们还怀疑它的客户端同步语义不太适合 restic「写完马上读回」的用法 —— 但没在真实 Apple 账号上验证过，最多当第二份副本用。

> **至少两份**
>
> 一个云盘账号被封或欠费，备份就和数据一起没了。留第二个目标：本地硬盘，或另一家云。

## 4. 四条硬约束

| 约束 | 为什么坑 | 本包怎么做 |
|---|---|---|
| Timeout > 1.5–2× real duration | 超时到点 systemd 直接杀进程，留下仓库锁，下一轮再失败；告警逻辑没机会跑 | 单元给 4 小时；doctor 用 systemctl show 读生效值，和实测耗时对一遍 |
| forget 带 --group-by ''，并限定 host/tag | 默认按 host+paths 分组 → 一份都不删；不带范围会波及同仓库别的任务 | 备份与 forget 用同一组 --tag/--host，再在范围内 --group-by '' |
| 快照路径固定 | 路径带时间戳 → 每次都找不到父快照 → 每次全量重读 | 固定 ~/.offsite-backup/current，每源一层 <名字>-<哈希> |
| 401 不等于仓库坏了 | restic 把云盘 401 报成「对象不存在」，按字面排查会去重建仓库 | 文档给三步定位：目录能列 → 内容读 401 → 上传也 401 → 重新授权 rclone |

```bash
# 判断保留策略有没有生效：这行会打印「keep N snapshots」，N 等于范围内快照总数，就是没删
restic -r <repo> --password-file <pass> forget --host <host> --tag <tag> \
  --keep-daily 14 --group-by '' --dry-run | grep -E '^keep [0-9]+ snapshots'

# 慢先量吞吐，别先加超时（35 秒够看数量级）
timeout 35 rclone copyto ~/.offsite-backup/probe.bin <remote>:speedtest.bin --stats=10s -v
```

> **这些数字只代表作者那台机器**
>
> 636 MiB 经代理上传过一次 1 小时 37 分；代理节点选错时 35 KB/s 对 1.4 MB/s。这些是单机观测，留在这里是因为数量级有意义 —— 定超时前先量你自己那份。

## 5. 开工前准备

### 5.1 要什么

| 项 | 要求 |
|---|---|
| 机器 | Linux + systemd --user（没有 systemd 就用 cron 调同一个脚本） |
| 命令 | restic、rclone、rsync 在 PATH；备份 .db 才需要 sqlite3；缺 flock 会失去互斥保护 |
| 云盘 remote | rclone config 建一个 remote，名字与 BACKUP_REPO 里的一致 |
| 仓库密码 | install.sh 生成（600），丢了仓库永久打不开，另存一份到密码管理器 |
| 磁盘 | STAGE_MODE=copy 会多占一份和源同量级的空间 |
| 禁止 | 把密码写进脚本、命令行参数或提交记录 |
| rclone 版本 | 建议 ≥1.65；iCloud Drive 要 ≥1.69。Debian 13 仓库里是 1.60.1，装官方单文件版 |

### 5.2 先装，再改配置

```bash
bash install.sh                 # 检查依赖 + 生成配置/密码/单元（不需要 root）
python3 scripts/doctor.py       # 配置改完先体检一次（这时会因为没 remote/没 init 报缺口，正常）
```

### 5.3 仓库只 init 一次

```bash
rclone config                    # 建 remote，例如 onedrive
restic -r "rclone:myremote:backup" \
  --password-file ~/.config/offsite-backup/restic-password init
```

> **配置文件会被 bash 执行**
>
> backup.sh 是 source 这份配置的，所以它其实是脚本，不是纯键值文件。不要用别人给的配置，权限保持 600。

## 6. 怎么用

dry-run 只打印会暂存什么、保留策略是什么，不写任何东西。它通过之后再启用定时器。

```bash
bash scripts/backup.sh --dry-run
bash scripts/backup.sh                                    # 真跑一次
systemctl --user enable --now offsite-backup.timer        # 确认没问题再交给定时器

python3 scripts/ledger.py --init        # 首次：把当前快照登记为基线
python3 scripts/ledger.py --rebuild     # 只重画台账，不查仓库
python3 scripts/ledger.py --no-upload   # 只生成本地文件
```

| 入口 | 参数 | 作用 |
|---|---|---|
| scripts/backup.sh | --config | 指定配置文件 |
| scripts/backup.sh | --dry-run | 只打印计划，不写仓库 |
| scripts/ledger.py | --init / --rebuild | 登记基线 / 只重画台账 |
| scripts/ledger.py | --no-upload / --config | 不上传 / 指定配置 |
| scripts/doctor.py | --config / --fix | 指定配置 / 缺东西时打印修法 |
| install.sh | --no-units / --enable-timer | 不碰 systemd / 顺手启用定时器 |

NOTIFY_CMD 是任意 shell 命令，消息作为第 1 个参数。用自带发送器就不用自己拼 JSON。

```bash
NOTIFY_CMD='bash ~/restic-offsite-backup/scripts/notify-webhook.sh https://example.com/hook "$1"'
```

> **让使用说明和看板跟着备份一起放上云盘**
>
> LEDGER_UPLOAD 把完整文档目录（使用说明.md、index.html 看板、备份台账.md、ledger.json）上传到云盘；LEDGER_REPO_ROOT 再把 使用说明.html 与 备份台账.md 两份便签复制到 restic 仓库根目录。两个都留空则只保留本机文档；不要往仓库根目录放其他文件。

> **台账里有文件名**
>
> 使用说明.md、index.html 和 备份台账.md 里有文件路径、仓库地址、密码文件路径。上传（LEDGER_UPLOAD 或 LEDGER_REPO_ROOT）等于把这些也放上云盘 ——不想外传就都留空。不设这两个字段，包自己不会上传任何东西。

> **没有 systemd？cron 跑同一个脚本**
>
> 一行 crontab、同一份配置。无桌面机器还要 loginctl enable-linger，否则会话结束时用户定时器会被停。

```bash
# crontab -e，每天 03:30
30 3 * * * /usr/bin/env bash ~/restic-offsite-backup/scripts/backup.sh --config "$HOME/.config/offsite-backup/backup.conf" >/dev/null 2>&1
```

## 7. 怎么判断它真的在工作

```bash
# ① 日志最后一行是完成，不是开始（手跑和定时跑写同一份日志）
tail -3 ~/.offsite-backup/logs/backup.log

# ② 定时器跑过之后，看最近一次服务结果
systemctl --user show offsite-backup.service -p Result -p ExecMainStatus --value   # success 0

# ③ 仓库里能列出快照，份数没有无限增长
restic -r "rclone:myremote:backup" \
  --password-file ~/.config/offsite-backup/restic-password snapshots | tail -5
```

> **台账那一页就是给人看的证据**
>
> index.html 上能看到快照数、仓库占用、云端余量，以及每一天新增/改动/删除的文件，还有保留策略删掉了哪几份旧快照。restic 自己的 forget 输出只说删了几份，从来不说变了什么。

```bash
# ④ 真的恢复一次：抽样查仓库 → 还原最新快照 → 逐文件比 SHA256 → 查数据库 → 删临时目录
bash scripts/restore-verify.sh --quick   # 只还原小目录，几分钟（建议每周）
bash scripts/restore-verify.sh           # 全量（建议每月）
```

> **退出码把「数据坏了」和「网络慢」分开**
>
> 0 = 能恢复；1 = 内容或数据库校验失败（要人看）；2 = 没跑完（配置、仓库不可达、云盘太慢 —— 不是备份缺陷）。全量验证会把整份数据拉回来，按月跑，别按天。

## 8. 会崩的地方

| 症状 | 真因 | 修法 |
|---|---|---|
| 日志每天都有，最后一行永远是「备份开始」 | TimeoutStartSec 小于真实耗时，systemd 中途杀掉 | 量真实耗时，超时设到 1.5–2 倍；RestartSec 也放大 |
| is-enabled 是 enabled，却几个月没跑 | 曾 stop 过服务；timer 里的 Requires= 会被连带停 | 删掉 timer 的 Requires=；用 is-active 判断 |
| forget 跑了，仓库一直变大 | 少了 --group-by ''，每份快照自成一「组」 | 加 --group-by ''；--dry-run 数 keep 行 |
| 同仓库别的任务的快照被删了 | forget 没带 --host / --tag，范围是整个仓库 | 备份与 forget 用同一组 --tag / --host |
| 日志里 no parent snapshot found | 暂存路径带时间戳，每天都是新路径 | 固定暂存路径（默认 ~/.offsite-backup/current） |
| restic 报 <key/…> does not exist | 多为云盘内容接口 401，被报成不存在 | 别 unlock、别重建；三步定位后重新授权 |
| 上传只有几十 KB/s | 云盘域名走错代理节点 | 先量吞吐，再给云盘域名单独分组 |
| 恢复出来的 sqlite 打不开 | 直接拷了 .db，WAL 没合并 | 用 sqlite3 .backup，本包已内建 |
| 两次备份撞在一起，暂存被删 | 手跑与定时任务重叠 | 本包用 flock 互斥；缺 flock 装 util-linux |
| systemctl --user start 卡住 | oneshot 服务会阻塞到任务结束 | 后台跑，或用 show -p ActiveState 看状态 |
| 定时器「不会响」 | 刚 start 的 timer 下次触发可能是 infinity；或退出登录后用户管理器停止 | restart 重新武装；无桌面机器确认 loginctl enable-linger |

## 9. 和同类方案比

这里的代码刻意做小。相比成熟工具，它多出来的是运维那一面：四条硬约束、验收顺序、台账，和重授权流程。

| 方案 | 什么时候选它 |
|---|---|
| 本包 | 单机 + systemd，想看懂每一步在干什么，还要人读的台账 |
| resticprofile | 多台机器、多套配置集中管；调度、保留、告警都写在一个配置文件里 |
| autorestic | 已经用 docker compose，想要 yaml 一层薄包装 |
| Backrest | 要网页界面点选恢复、看历史任务 |
| Syncthing | 要的是多设备实时同步，不是历史版本 |
| 云盘自带版本管理 | 只想防误删，能接受只有 30 天和同账号风险 |
| Hermes 自带 `hermes backup` | 只要本地的升级前回滚点，或一次性搬到另一台机器 |

如果你跑的是 Hermes：官方命令和这个包分工不同。`hermes backup` 产出本地 zip 或 `~/.hermes/state-snapshots/<时间戳>` 的状态快照——它能搬机器，不给异地副本。三条实测，别把它当小文件：`--quick` 一份约 2.7 GB、26 秒；`-o` 对 `--quick` 无效；那份快照之后会被每日保留策略删掉。所以：一次性的回滚点用它，每天都要在、且躺在别人盘上的那条线用本包。用本包备份 `~/.hermes` 时，把 `$HOME/.hermes/state.db` 写进 `BACKUP_SQLITE`，并把 `cache/ logs/ state-snapshots/ backups/` 排除掉。

## 10. 复用边界

> **适合**
>
> 单台 Linux + systemd，需求是「能恢复到上周某一天」。

> **不要用于**
>
> 当唯一副本；多机集中编排（用 resticprofile）；图形化点选恢复（用 Backrest）；没得到授权的别人的机器。

包里没有凭据、没有作者的真实路径、没有账号 id。密码文件与 rclone.conf 只留在本机并设 600；仓库密码是唯一「丢了就永久打不开」的东西。如果备份整个家目录，记得排除放凭据的目录 —— 否则备份本身就成了钥匙副本。

<!-- END GENERATED -->

## 包里有什么

`SKILL.md`（AI 执行手册与排障顺序）、`README.md`（本页）、`restic-offsite-backup.html`（人读页）、
`page.json`（页面与本节内容的唯一来源）、`backup.conf.example`（配置模板）、
`scripts/backup.sh`（暂存 → restic → 保留策略 → 台账 → 告警，带 flock 互斥）、
`scripts/ledger.py`（对比上一份快照，生成台账）、
`scripts/doctor.py`（命令、配置、密码权限、仓库、云盘余量、定时器余量体检）、
`scripts/notify-webhook.sh`（告警消息 JSON 编码后 POST，不用手拼引号）、
`scripts/check_no_private.sh`（发布前脱敏自检）、
`templates/offsite-backup.{service,timer}`（systemd 用户单元）。

## 包里没有什么

没有凭据、没有账号 id、没有作者的真实路径、没有任何音频或数据库样本。
脚本里的所有路径都从配置读、所有凭据都只从本机文件读——所以拿到这个包不会替谁备份、
也访问不到任何人的云盘。

## 许可

代码 MIT。第三方组件按上游声明：restic（BSD-2-Clause）、rclone（MIT）、rsync（GPL-3.0）。
