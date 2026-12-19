---
name: restic-offsite-backup
description: 每日异地增量备份到云盘（restic + rclone）：调度、保留、恢复验证、排障。
version: 1.2.0
author: duruo
x-source: self-built
license: MIT
platforms: [linux]
metadata:
  hermes:
    triggers: ["每日备份", "异地备份", "备份到云盘", "restic", "rclone", "备份没跑", "备份失败", "OneDrive 备份", "Google Drive 备份"]
    tags: [backup, restic, rclone, systemd, onedrive, disaster-recovery]
    related_skills: []
---

# 每日异地备份：restic + rclone

把一台机器上的目录（应用状态、配置、数据库）每天增量备份到云盘，保留可回溯的历史版本，
失败时告警，并且每天生成一页「昨天到底备份了什么」的台账。

这套东西的价值不在代码（一百多行 shell + 两个 Python 脚本），在几个**踩过才知道**的约束：
定时器超时、保留策略的分组与范围、快照路径、云盘 401。这些约束没处理好，表现都是
「每天都跑、日志每天都有」，而备份其实早就断了。

## When to Use

- 给一台自托管机器/家用服务器/笔记本做每日异地备份，能接受「恢复到某一天」
- 已经有 restic + rclone 在跑，但不确定保留策略有没有真的删、备份有没有真的在跑
- 用户问「备份怎么没跑 / 备份是不是坏了 / 怎么恢复 / 密码丢了怎么办」
- 要加告警、要给人看备份台账

**不适用**：多机集中编排（用 resticprofile）；文件级实时同步（用 Syncthing）；
网页界面点选恢复（用 Backrest）；服务商侧的对象版本管理。

## 0 一条判据

**备份没报错 ≠ 备份在跑。** 判断备份活着只看一条：最后一次「备份完成」的时间。
`systemctl is-enabled` 显示 enabled 的定时器可以已经停了几个月，日志里也不会有错误行。

```bash
tail -3 ~/.offsite-backup/logs/backup.log        # 只认「备份完成」那行的时间
```

### 快照是全量语义，不是「基于上次的增量」

日志里 `data_added` 只有几百 MB、还带着 `parent snapshot: <上一份>`，很容易被读成「只存了差异、最新那份少东西」。
其实是两层，别混：

| 层 | 行为 |
|---|---|
| 快照层 | 每份都是那一刻的**完整目录树**，任意一份单独拿出来都能完整恢复 |
| 存储层 | 文件切成内容分块、相同块只存一份（去重+压缩），所以**上传量**才小 |

`parent snapshot` 只是「读文件时跳过大小和 mtime 都没变的」加速提示，不是数据依赖；
删掉中间任何一份都不影响其他份（`prune` 只删「仅被已删快照引用」的块）。
保留 14 份 = 最近 14 天各一份完整镜像，不是 14 个差异包。

自证一次（暂存路径固定时，两份快照的文件清单应当只差源里真的增删）：

```bash
R="restic -r <repo> --password-file <pass>"
$R ls <旧快照id> | sort > /tmp/snap-a.txt
$R ls <新快照id> | sort > /tmp/snap-b.txt
diff /tmp/snap-a.txt /tmp/snap-b.txt | head -20   # 差异应只对应源里真实增删的文件
```

## 1 流水线

```
源目录 ──rsync（排除项 + 排除数据库原文件）──▶ 固定暂存路径 ~/.offsite-backup/current/<源名>-<哈希>
                                                  │  sqlite3 .backup 另存到 current/db/
                                                  ▼
                     restic backup --tag <任务标签> --host <主机名>（内容去重，只传变化块）
                                                  ▼
                     restic forget --host/--tag 限定范围 + --group-by '' --prune
                                                  ▼
             ledger.py（对比上一份自己记的快照）→ 使用说明.md / index.html / 备份台账.md / ledger.json
                                                  ▼
                          rclone copy 文档到云盘目录（LEDGER_UPLOAD，可选）
                          rclone copyto 使用说明.html / 备份台账.md 到仓库根目录（LEDGER_REPO_ROOT，可选）
```

为什么要有暂存：多源合并成一份快照、数据库先做一致性副本、排除项集中一处；
固定路径是 restic 找到父快照的前提（见 3.3）。

## 2 网盘支持矩阵（rclone 后端）

`BACKUP_REPO` 统一写 `rclone:<remote名>:<路径>`，换云盘只改这一行 + `rclone config`。
「实测」= 本机真跑过上传；「可配」= 后端存在、参数可读，但**没有**做真实上传测试。

版本：建议 rclone ≥1.65。**发行版仓库常偏旧**（Debian 13 trixie 是 1.60.1），而 iCloud Drive 要 ≥1.69 ——
装官方单文件版放 `~/.local/bin` 最省事，`doctor.py` 会读版本并对 iCloud 场景直接判缺口。

| 网盘 | 后端 | 要准备什么 | 状态 |
|---|---|---|---|
| OneDrive | `onedrive` | 浏览器授权一次；无头机器要手工搬回调 URL（见 3.6） | 实测（个人版，每日跑） |
| Google Drive | `drive` | 建议自建 OAuth client_id：rclone 帮助文本写明共享 client_id 2026 年内停用 | 可配 |
| iCloud Drive | `iclouddrive`（service=drive） | **普通 Apple ID 密码 + 2FA**（rclone 明确不接受 App 专用密码）；信任令牌 30 天过期要重新认证；rclone ≥1.69，官方标为 Tier 4 实验性 | 可配，未实测 |
| iCloud Photos | `iclouddrive`（service=photos） | 同上；照片库不是备份仓库 | 可配，未实测 |
| Dropbox | `dropbox` | 浏览器授权 | 可配 |
| S3 / 兼容（B2、Wasabi、R2、MinIO…） | `s3` / `b2` | access key + secret + region/endpoint | 可配 |
| WebDAV / Nextcloud / 群晖 | `webdav` | 地址 + 账号 | 可配 |
| SMB / NAS 共享 | `smb` | 地址 + 账号 + 域 | 可配 |
| 本地移动硬盘 | 直接写路径 `/mnt/disk/repo` | 无；但这不算异地 | 实测 |

选型口径：

- **要异地、要省事 → OneDrive / Google Drive**：容量便宜，但这类消费者网盘的 API 会抽风，
  得准备代理与重授权流程（3.4、3.6）。我们只在 OneDrive 个人版上长期跑过。
- **要 REST 语义干净、量又大 → S3 兼容或 B2**：restic 在这类对象存储上的失败模式最少；
  缺点是要绑卡、要管 key。
- **苹果生态 → iCloud Drive**：认证要普通密码 + 2FA，令牌 30 天过期，且官方把它标成实验性。
  我们对它的同步语义有疑虑（客户端同步服务，「写完」不一定马上对服务端可见，而 restic 会读回校验），
  **没有实机验证**，不建议当唯一副本。
- 无论选哪个：**至少两份**（云盘 + 本地盘/另一家云）。单一账号被封或欠费，备份跟着数据一起没。

## 3 硬约束（附实测与出处）

### 3.1 定时器超时必须大于真实耗时的 1.5–2 倍

`TimeoutStartSec` 写小了，systemd 会在中途把任务杀掉；被杀的任务在 restic 仓库里**留下锁**，
下一轮解锁失败 → `Restart=on-failure` 再拉一次 → 再被杀。日志里是一串失败，
而 `systemctl is-enabled` 一直是 enabled。

我们这台机器上的一次观测：一份 636 MiB 的状态目录经代理上传耗时 **1 小时 37 分**，
而单元里写的是 1800 秒（30 分钟）。那次之后备份链静默停了两个月，期间状态库、配置、定时任务都没有新备份。

```
TimeoutStartSec=14400    # 4 小时；先量一次真实耗时，再按 1.5–2 倍定
RestartSec=3600          # 重试间隔必须大于一次备份的真实耗时，否则重试撞锁
```

**顺序**：先跑一次拿到真实耗时（`~/.offsite-backup/state/last-status.json` 的 `seconds`），再定这两个值。
`doctor.py` 会把实测耗时和单元里生效的 `TimeoutStartSec` 对一遍（用 `systemctl show` 读，能处理 `4h`/`90min` 这类写法），
差得不够会警告。

注意 systemd 的超时是 SIGTERM 直接杀进程，**脚本自己的告警逻辑没机会跑**。所以这一条要在「事后复检」里兜住
（见 6、8 的排查顺序），不能指望失败告警。

### 3.2 保留策略：既要 `--group-by ''`，也要限定范围

**分组**：restic 的 `forget` 默认按 `host+paths` **分组**，每组里 `--keep-daily N` 只保留该组最新的一份。
路径不固定时每份快照自成一「组」，组内唯一的一份永远被保留 —— 结果是一份都不删，
而 forget 的输出看起来正常（一行行 `keep`）。

**范围**：`forget` 默认看整个仓库。如果这个仓库里还有别的任务/别的机器的快照，
不带筛选的 `forget` 会把它们也算进保留策略，可能删掉不属于本任务的快照。

本包的写法是两条都做：备份时打 `--tag <BACKUP_TAG> --host <主机名>`，`forget` 时用同样的
`--host/--tag` 限定范围，再在范围内 `--group-by ''`。

```bash
# 判断分组有没有生效：这行会打印「keep N snapshots」，N 等于范围内的快照总数，就是没删
restic -r <repo> --password-file <pass> forget --host <host> --tag <tag> \
  --keep-daily 14 --group-by '' --dry-run | grep -E '^keep [0-9]+ snapshots'
```

实验依据（本地仓库，同一台机器，2026-11-29）：三份快照放在**不同路径**时，
`forget --keep-daily 1` 默认分组 keep 3 份（一份都不删）；加上 `--group-by ''` 后 keep 1 份。

另有一组观测：我们仓库涨到 35 份、5.26 GB 时，`--keep-daily 30` 输出 35 行 keep。
后来**同时**做了两件事——把 `--keep-daily` 调到 14、并加 `--group-by ''`——结果是 35 → 14 份、5.26 → 3.88 GB。
这组数字只能说明「两处一起改之后生效了」，不能单独归因给分组（两件事是同时改的）。

`--max-repack-size 2G` 是给 prune 的重打包定量，**不保证** prune 一定在 2G 或某个时限内结束；
它只是限制单次重打包的规模，避免 prune 一次跑太久。

### 3.3 暂存路径必须固定

restic 靠「同一条路径」找父快照。暂存目录如果命名成 `current-<时间戳>`，每次都是新路径 →
日志里出现 `no parent snapshot found, will read all files` → **每次全量重读源目录**。
上传仍靠内容去重只传变化块，所以看着「上传不大」，但本地扫描时间一天比一天长。

本包固定用 `~/.offsite-backup/current`，每个源在下面有自己稳定的一层
（`<源目录名>-<路径哈希前 8 位>`，两个同名目录不会互相覆盖）。每轮先清空再重建：
源从配置里移除后，旧副本不会继续留在快照里冒充「还在备份」。

### 3.4 restic 报 `does not exist` 可能是云盘 401，不是仓库坏了

restic 对 rclone 后端返回的 401/403 会报成「对象不存在」，看起来像仓库丢了密钥。
**别急着 `unlock`、更别重建仓库**（重建等于把已有历史全扔了）。三步定位（OneDrive 实测过的情况）：

```bash
# 1 列目录还正常吗（走元数据 API）
rclone lsl <remote>:<path>/keys/
# 2 下载内容是不是 401（真正的失败点）
rclone cat <remote>:<path>/config -vv 2>&1 | grep -iE 'HTTP/|401|BadContext'
# 3 上传也 401 吗（元数据能写、内容不能写）
printf hi > ~/.offsite-backup/probe.bin
rclone copyto ~/.offsite-backup/probe.bin <remote>:probe.bin -v
```

我们遇到的那次要件全齐：`rclone about`、`lsl` 正常，access_token 在正常刷新，但 `/content` 的重定向链接
返回 401、正文是 `BadContextToken`。判读是服务商侧不再认那份 preauth 链接，本地无解。
**处置：重新授权 rclone**（`rclone config reconnect <remote>:`），拿到新令牌后恢复，不用动 restic 仓库。

修期间先 `systemctl --user stop offsite-backup.service`，否则每小时失败一次、每小时告警一条。

### 3.5 慢先量吞吐，别先怀疑超时

同一台机器、同一时刻：代理到别的站点 2.8 MB/s，而上传云盘只有 35 KB/s —— 不是带宽问题，
是云盘域名当时在代理里没有分流规则，掉进了兜底组、落在一个中继节点上。
给云盘域名建专用分组之后，同一份数据在同一台机器上是 1.4 MB/s（约 42 倍），1.3 GB 从约 9 小时变成约 15 分钟。

量法（35 秒够看数量级）：

```bash
timeout 35 rclone copyto ~/.offsite-backup/probe.bin <remote>:speedtest.bin --stats=10s -v
rclone deletefile <remote>:speedtest.bin     # 测完删掉
```

顺序是：**先量吞吐 → 再看是不是慢到超过 TimeoutStartSec**。反过来做会一直加超时，
而病根在网络路径上。直连能通就不必配代理；配了就把它写进 `PROXY`。

### 3.6 无头机器重新授权 OneDrive

rclone 的 onedrive 后端没有 device-code 流程，首次也要有浏览器的机器走一遍（官方文档的 remote setup 流程）。
无头机器上的麻烦是「本地回调地址在对方电脑上打不开」：

1. 备份现有配置：`cp ~/.config/rclone/rclone.conf ~/.config/rclone/rclone.conf.bak-$(date +%F)`
2. 用 pty 跑 `rclone config reconnect <remote>:`（选 web browser / 选对 drive）
3. 它打印的本地授权链接对方打不开 —— 用 `curl -sD - -o /dev/null --noproxy '*' <本地链接>`
   取出 302 的 `Location:`，那才是微软的授权地址，发过去
4. 对方登录同意后，浏览器会跳到 `http://localhost:<端口>/?code=...`，页面打不开是正常的，
   让对方把**地址栏整条 URL** 粘回来
5. 在本机回灌：`curl -s --noproxy '*' "<那条 URL>"`，返回 Success 即拿到令牌
6. 验证：`rclone cat <remote>:<path>/config` 能读出字节（不是 401 的 HTML）

`--noproxy '*'` 必须加，否则本机请求也会被 `HTTP_PROXY` 带进代理。
多个 drive 时认 id 与配置里 `drive_id` 相同的那个，选错会静默写到别的地方。

### 3.7 下载被截断时，restic 会误报「仓库损坏」

```
Load(<data/xxxx>, 16879591, 0) returned error, retrying after 1 s: readFull: unexpected EOF
download error: circuit breaker open for file <data/xxxx>
The repository is damaged and must be repaired.
```

这串输出里唯一确定的事实是「这一块没读完」，不是「仓库坏了」。按顺序判断：

1. 重跑 `restic check`（元数据 + 抽样数据块）：网络恢复后多数直接全绿；
2. 还不过 → 单独下载那个 pack 文件，用 `sha256sum` 与**文件名**比对
   （restic 的数据文件以内容哈希命名），一致就说明文件没坏，问题在传输或本地磁盘；
3. 只有比对不一致才考虑 `restic repair`，动之前先把整个仓库复制一份。

被腰斩的一轮通常还留下 `locks/<id>`，下一轮会报「repository is already locked exclusively」。
确认没有进程在跑之后 `restic unlock` 即可，不要 `--remove-all` 扫别人的锁。

### 3.8 代理分流：组的健康检查判据必须和用途匹配

「能不能上网」和「能不能拉这个云盘」是两件事。实测过一组：fallback 组的健康检查用
`http://www.gstatic.com/generate_204`，排第一的节点过检查完全正常，但对云盘内容 CDN **25 秒 0 字节**；
同一时刻另外两个节点是 368 KB/s / 659 KB/s。指纹很典型：**元数据（列目录、`rclone about`）很快，文件下载几乎不动**。

- fallback 的顺序就是优先级，把实测快的放前面 —— 健康检查只判「活着」；
- 手动在面板上切节点不持久，下一次健康检查会切回去，要改配置；
- 别用 `url-test` 挑云盘节点：延迟低 ≠ 吞吐高；
- 判据指向目标服务自己的端点，不要用通用测速地址。

### 3.9 使用说明与看板可以放在网盘里

除了本机 `$BACKUP_WORK/docs/` 的产物，可以顺手让云盘里也能直接点开看：

| 配置 | 作用 |
|---|---|
| `LEDGER_UPLOAD` | 整个文档目录上传到独立目录（如 `myremote:backup-docs`）：`使用说明.md`、`index.html`（看板）、`备份台账.md`、`ledger.json` |
| `LEDGER_REPO_ROOT` | 只把两份便签文档复制到 restic 仓库根目录：`使用说明.html`（就是看板 index.html）与 `备份台账.md` |

`LEDGER_REPO_ROOT` 只写这两份固定文件名，其余走 rclone `copyto`，不会复制整个 docs 目录。
restic 只认仓库根目录的 `config / data / index / keys / locks / snapshots`，多出来的这两份普通文档
不影响 `snapshots` / `check`。**不要往仓库根目录放其他文件，也不要手动改这四个仓库对象**。
不想把文件路径、仓库地址等台账内容放到云盘时，这两个配置都留空，产物只留在本机。

## 4 数据完整性：包做了哪些、边界在哪

- **数据库**：`BACKUP_SQLITE` 里列的库会用 `sqlite3 .backup` 生成副本放进 `current/db/`，
  原库及其 `-wal` / `-shm` 被排除在 rsync 之外（拷原库可能得到撕裂状态）。
  任一配置的库不存在或备份失败 → 本轮**中止并告警**，不会拿上一轮的旧副本冒充成功。
- **正在写的文件**：rsync 不做应用级一致性。日志、上传中的临时文件可能被拷到「半截」状态；
  有这类目录就写进 `BACKUP_EXCLUDES`。
- **删除**：暂存用 `rsync --delete`，源里删掉的文件在下一轮就从快照里消失（这是期望行为）。
  误删要靠历史快照恢复，不是靠暂存。
- **变更判定**：台账按「路径 + 大小 + mtime」比。同大小且 mtime 未变的内容改动识别不到
  （restic 自己的快照是完整的，只是台账这一栏会漏报）。
- **direct 模式**：只允许一个源、不能配 `BACKUP_SQLITE`、`BACKUP_EXCLUDES` 不生效；
  它省一份磁盘，换来少两层保护。
- **源缺一个就整轮失败**：配置里的源不存在（路径写错、盘没挂上）时 `backup.sh` 直接退出 2，
  不做「少备一份还写完成」的部分成功。

### 和 Hermes 自带的 `hermes backup` 怎么分工

Hermes 用户上手前通常会先问：官方已经有 `hermes backup` / `hermes import` 了，还要这个包干什么？

| | `hermes backup`（官方） | 本包 |
|---|---|---|
| 产物 | 本地 zip / `~/.hermes/state-snapshots/<时间戳>` | restic 仓库（在云盘上） |
| 解决什么 | 整机搬走、快速回滚到某个时刻 | 每日异地 + 加密 + 去重 + 保留策略 + 台账 |
| 不解决什么 | 异地、历史版本、加密去重、失败告警 | 换机器时的一键还原体验 |

三条实测，别把官方那份当「小快照」：

- `hermes backup --quick` 一份实测 **2.7 GB / 26 秒**（含 sessions 与 state.db），不是几秒的小文件。
- `-o <路径>` 对 `--quick` **无效**：zip 路径只属于全量备份，`--quick` 的产物固定落在 `~/.hermes/state-snapshots/`。
- 那份产物会被「每日备份的保留策略」清掉（Hermes 自己的快照保留只留最近若干份），所以它**不能**当长期留存的备份。

推荐姿势：官方那份管「升级前 / 换机器」这种一次性回滚点，本包管「每天都在、在云上、能对账」的那条线。

## 5 用起来（顺序别换）

> **源是 `~/.hermes`（Hermes 用户）**：`BACKUP_SQLITE="$HOME/.hermes/state.db"`
> （不填这一项，state.db 就是裸拷，可能拿到 WAL 撕裂状态）；
> `BACKUP_EXCLUDES` 建议加 `cache/ logs/ state-snapshots/ backups/`——
> 别把官方 `hermes backup` 的产物目录再备一遍。

```bash
# 0 装：检查依赖 + 生成配置与仓库密码（600）+ systemd 单元（不碰 root）
bash install.sh

# 1 改配置：源目录、仓库、代理、告警
$EDITOR ~/.config/offsite-backup/backup.conf

# 2 建 remote（名字要与 BACKUP_REPO 里的一致）
rclone config

# 3 仓库只 init 一次（密码就用配置里 BACKUP_PASS_FILE 指的那份）
restic -r "rclone:myremote:backup" --password-file ~/.config/offsite-backup/restic-password init

# 4 体检（0 个硬缺口；「定时器还没启用」是一条提醒，第 6 步才启用它）
python3 scripts/doctor.py

# 5 先看它要做什么，再真跑
bash scripts/backup.sh --dry-run
bash scripts/backup.sh

# 6 确认没问题，再交给定时器
systemctl --user enable --now offsite-backup.timer
# 无桌面机器还要：loginctl enable-linger <用户名>
# 没有 systemd 就用 cron（同一条脚本、同一份配置）：
#   30 3 * * * /usr/bin/env bash <skill目录>/scripts/backup.sh --config <配置文件> >/dev/null 2>&1

# 7 台账（备份脚本末尾会自动跑；也可以手动）
#    产物：使用说明.md / index.html（看板）/ 备份台账.md / ledger.json
python3 scripts/ledger.py --init          # 首次：把当前快照登记为基线
python3 scripts/ledger.py --rebuild       # 只重画，不查仓库
python3 scripts/ledger.py --no-upload     # 只生成本地文件
```

装完先验一次「能不能恢复」，别等真出事才第一次恢复：

```bash
bash scripts/restore-verify.sh --quick   # 只还原小目录（VERIFY_QUICK_PATHS），几分钟出结论，适合每周跑
bash scripts/restore-verify.sh           # 全量：真把最新快照拉回来、逐文件比对、查数据库，跑完自动删临时目录
```

脚本参数：

| 脚本 | 参数 | 作用 |
|---|---|---|
| `scripts/backup.sh` | `--config` | 指定配置文件 |
| `scripts/backup.sh` | `--dry-run` | 只打印源大小、暂存路径、保留策略，不写仓库 |
| `scripts/restore-verify.sh` | `--config` / `--quick` / `--keep` | 指定配置 / 只验小目录 / 保留还原目录 |
| `scripts/ledger.py` | `--init` / `--rebuild` | 登记基线 / 只重画 |
| `scripts/ledger.py` | `--no-upload` / `--config` | 不上传 / 指定配置 |
| `scripts/doctor.py` | `--config` / `--fix` | 指定配置 / 缺东西时打印修法 |
| `install.sh` | `--no-units` / `--enable-timer` | 不碰 systemd / 顺手启用定时器 |

告警：`NOTIFY_CMD` 是任意命令，消息作为第 1 个参数。用自带的发送器最省事（不用手拼 JSON）：

```
NOTIFY_CMD='bash ~/restic-offsite-backup/scripts/notify-webhook.sh https://example.com/hook "$1"'
```

**台账内容注意**：`使用说明.md` / `index.html` / `备份台账.md` 里有文件名、仓库地址、密码文件路径。
上传到云盘（`LEDGER_UPLOAD` / `LEDGER_REPO_ROOT`）等于把这些也放上去 —— 换成共享链接前先想清楚给谁看；
不想外传就都留空，产物只落在 `~/.offsite-backup/docs/`。

## 6 验收：三条都要看

```bash
# ① 日志最后一行是完成，不是开始（手跑和定时跑都写同一份日志）
tail -3 ~/.offsite-backup/logs/backup.log
# ② 定时器真的在跑（is-enabled 会骗人，看 is-active）
systemctl --user is-active offsite-backup.timer
systemctl --user show offsite-backup.service -p Result -p ExecMainStatus --value
# ③ 仓库里能列出快照，份数没有无限增长
restic -r "rclone:myremote:backup" --password-file ~/.config/offsite-backup/restic-password snapshots | tail -5
```

`doctor.py` 把这几条也自动查了：上次成功超过 3 天、**定时器已启用却不是 active**、以及定时器已启用时的
`loginctl Linger=no` —— 这三条算硬缺口（退出码 1）。定时器还没启用只算提醒（第 6 步才启用它）。
无桌面机器没开 linger 时，会话结束后用户级单元会被停 —— 这是「每天都跑」的前提，不是可选项。

台账 `index.html` 与 `使用说明.md` 里能看到「本次新增/改动/删除」和「按保留策略删掉了哪份」——
这一页就是给人看的验收证据。

## 7 恢复

### 7.1 先证明「恢复得回来」

备份跑成功和备份能恢复是两件事。`scripts/restore-verify.sh` 把这件事做成一条命令：
抽样检查仓库完整性 → 真的把最新快照还原到 `$BACKUP_WORK/restore-verify/` →
与本地暂存逐文件比对（大小 + SHA256）→ 对 `BACKUP_SQLITE` 里的库做 `PRAGMA integrity_check` →
删掉临时目录。退出码分三档，**别把网络问题当成备份坏了**：

| 退出码 | 含义 | 该做什么 |
|---|---|---|
| 0 | 通过 | 什么都不用做 |
| 1 | 数据校验不通过（缺失/内容不一致/库打不开） | 人看日志，考虑回滚到更早的快照 |
| 2 | 没跑完（配置不全、仓库不可达、云盘太慢） | 修环境，别当成备份缺陷；同样会发告警 |

两个必须知道的细节：

- **SQLite 的 `-wal` / `-shm` / `-journal` 不参与比对**：只读查询也会生成这些文件，
  不排除就会误报「还原多出文件」（`VERIFY_IGNORES` 可改）。
- **数据库告警要和源库副本对比**：两边一样就是源库自身的毛病，脚本标 ⚠️ 而不是 ❌。

节奏建议：**每周 `--quick`，每月或每季度全量**（数据到 GB 级、云盘又慢的，拉长到每季度就够：
周快检已经把仓库完整性和 99% 的文件验过了，剩下的只是大库整份能不能拉回来）。
全量要拉一整份数据回来，别每天跑；
包里有 `templates/offsite-restore-verify.{service,timer}`（默认每月 1 号 22:30，
时间/频率改 `OnCalendar` 一行即可），装上就有人替你验。
失败和「没跑完」都会走 `NOTIFY_CMD` 告警。

### 7.2 手动恢复

```bash
# 找快照
restic -r "rclone:myremote:backup" --password-file ~/.config/offsite-backup/restic-password snapshots
# 恢复到空目录（不覆盖现有文件）
restic -r "rclone:myremote:backup" --password-file ~/.config/offsite-backup/restic-password \
  restore latest --target ~/offsite-restore
# 只捞一个文件（--include 用快照内的绝对路径，写相对路径会静默什么都不还原）
restic -r "rclone:myremote:backup" --password-file ~/.config/offsite-backup/restic-password \
  restore latest --target ~/offsite-restore --include "**/state.db"
# 校验仓库完整性（全量读，慢；每月一次够）
restic -r "rclone:myremote:backup" --password-file ~/.config/offsite-backup/restic-password check
```

恢复出来的结构是暂存时的样子：`current/<源名>-<哈希>/…` 和 `db/<库名>`。
`STAGE_MODE=direct` 时就是源目录的原始路径。

### 7.3 恢复之后

1. **先停服务再覆盖**：正在写的进程会把文件锁住或写脏，覆盖完再启动。
2. **所有权和权限**：`restore` 用 `-a` 保留属性；跨机器恢复要注意 uid 不同（必要时 `chown -R`）。
3. **数据库再查一遍**：`sqlite3 <db> "PRAGMA integrity_check;"` 应为 `ok`；
   应用侧的全文索引、统计表这类**派生数据**如果报错，按该应用的官方命令重建即可（不涉及原始数据）。

## 8 会崩的地方

| 症状 | 真因 | 修法 |
|---|---|---|
| 日志每天都有，最后一行一直是「备份开始」 | `TimeoutStartSec` 小于真实耗时，systemd 中途杀掉 | 量真实耗时，超时设到 1.5–2 倍；`RestartSec` 也放大 |
| `is-enabled` 是 enabled 却几个月没跑 | 曾 `stop` 过服务；timer 里写了 `Requires=` 会被连带停掉 | 删掉 timer 的 `Requires=`；用 `is-active` 判断 |
| `forget` 跑了但仓库一直变大 | 少了 `--group-by ''`，每份快照自成一「组」 | 加 `--group-by ''`；`--dry-run` 数 keep 行 |
| 同仓库别的任务的快照被删了 | `forget` 没带 `--host` / `--tag`，范围是整个仓库 | 备份与 forget 用同一组 `--tag` / `--host` |
| 日志里 `no parent snapshot found` | 暂存路径带时间戳，每天都是新路径 | 固定暂存路径（本包默认 `~/.offsite-backup/current`） |
| restic 报 `<key/…> does not exist` | 多为云盘内容接口 401，被 restic 报成不存在 | 别 unlock、别重建；按 3.4 三步定位后重新授权 |
| 上传只有几十 KB/s | 云盘域名走错代理节点 | 按 3.5 量吞吐，给云盘域名单独分组 |
| `restic` 报 `repository is damaged and must be repaired` | 多半是下载被截断，不是真损坏 | 重跑 `check`；按 3.7 下载那个 pack 与文件名哈希比对 |
| 备份一直绿，但从来不知道能不能恢复 | 没人做过恢复验证 | 上 `restore-verify.sh`：每周 `--quick`、每月全量 |
| 恢复验证跑到一半被腰斩，下一轮报「仓库已被独占」 | 调度器有超时上限，脚本内部超时没设短 | 内部超时 < 调度器上限；`restic unlock` + 清临时目录 |
| `restore --include` 什么都没还原 | 用了相对路径 | 用快照内的绝对路径（见 7.2） |
| 恢复出来的 sqlite 打不开 | 直接拷了 `.db`，WAL 没合并 | 用 `sqlite3 .backup`，本包已内建 |
| 两次备份撞在一起，暂存被删 | 手跑与定时任务重叠 | 本包用 `flock` 互斥（后到的直接跳过）；缺 `flock` 要装 util-linux |
| `systemctl --user start` 卡住不返回 | oneshot 服务会阻塞到任务结束 | 后台跑，或用 `systemctl show -p ActiveState` 看状态 |
| 定时器「不会响」 | 刚 start 的 timer 下次触发时间可能是 infinity；或用户管理器在退出登录后停止 | `restart` 重新武装；无桌面机器要确认 `loginctl enable-linger` |

## 9 复用边界

- **适合**：单机、Linux + systemd、要求「能恢复到 N 天前」。
- **不要用于**：把它当唯一副本（异地至少两份）；多机集中编排（用 resticprofile）；
  图形化点选恢复（用 Backrest）；备份别人的机器但没得到授权。
- **密码与凭据**：仓库密码文件与 `rclone.conf` 都是 600、只放本机；丢了仓库密码就永久打不开。
  如果 `BACKUP_SOURCES` 写了整个家目录，必须把 `BACKUP_WORK`（默认 `~/.offsite-backup`）排除掉 ——
  否则暂存会被自己备份、一轮一轮膨胀；同时把 `~/.config/rclone`、`~/.config/offsite-backup` 也排除，
  否则备份本身就成了凭据副本。
- **配置文件的权限边界**：`backup.conf` 是被 bash `source` 的，写成什么就执行什么。
  不要用别人给你的配置；`doctor.py --fix` 只会提示新建密码文件，不会覆盖已有的。
- **代价**：`STAGE_MODE=copy` 多占一份和源同量级的磁盘（暂存副本），换来多源合并与数据库一致性。
