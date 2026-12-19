# CHANGELOG

## 1.2.0 — 2026-12-20

### 新增

- `scripts/ledger.py` 新增 **使用说明** 产物：`使用说明.md`（恢复步骤、验活方法 + 台账）与
  `index.html` 页面里的说明区；文档目录产物从 3 个变为 4 个。
- 新配置 `LEDGER_REPO_ROOT`：把 `使用说明.html`（看板）与 `备份台账.md` 复制到 restic 仓库根目录，
  方便在网盘里直接点开。只复制这两份固定文件，不改动仓库其它对象；`backup.sh --dry-run` 同步显示。
- `LEDGER_UPLOAD` / `LEDGER_REPO_ROOT` 都留空时仍只生成/保留本地文档，旧配置行为不变。

### 验证

- 在临时 restic 仓库实测 `backup.sh --dry-run`、正常备份和 `ledger.py --init`：本机 docs 与上传目录
  各 4 个产物，仓库根目录出现 2 份文档；之后 `restic snapshots` 与 `check` 均通过。

## 1.1.1 — 2026-12-13

文档补充，脚本未改。起因：Hermes 用户在 2026-12 之后一定会先看到官方的 `hermes backup`，
旧版没有回答「那还要这个包干什么」。

### 新增

- **和 Hermes 自带的 `hermes backup` 怎么分工**（`SKILL.md` §4 末 + README/HTML 第 9 节）：
  官方命令给本地 zip / `~/.hermes/state-snapshots/<时间戳>`，管「升级前回滚、换机器」；
  本包管「每日异地 + 加密 + 去重 + 保留 + 台账」。附三条实测：`--quick` 一份约 **2.7 GB / 26 秒**、
  `-o` 对 `--quick` 无效、那份快照会被每日保留策略删掉——避免把官方快照当长期备份。
- **Hermes 场景的配置示例**：`BACKUP_SQLITE="$HOME/.hermes/state.db"`，
  `BACKUP_EXCLUDES` 加 `cache/ logs/ state-snapshots/ backups/`。不填 SQLite 这一项就是裸拷，
  可能拿到 WAL 撕裂状态（包里本来就有这个机制，缺的是现成示例）。
- 同类方案对比表新增一行「Hermes 自带 `hermes backup`」。

### 修

- `README.md` 顶部手写区的版本号停在 **1.0.0**（生成区在 1.1.0 时没跟着改），已对齐到 1.1.1。
  这是手写区唯一的版本号，`verify.sh` 不检查它，所以会静默漂移。

## 1.1.0 — 2026-12-02

补上包里最大的缺口：**只有「备份跑成功」，没有「备份能不能恢复」**。以下都来自一次真实排障
（一次完整的还原验证 + 一次云盘限速事故）。

### 新增

- `scripts/restore-verify.sh`：抽样查仓库完整性 → 真的还原最新快照 → 与暂存逐文件比对
  （大小 + SHA256）→ 对 `BACKUP_SQLITE` 里的库查 `integrity_check` → 删临时目录。
  退出码分三档：`0` 通过 / `1` 数据校验失败 / `2` 没跑完（配置、仓库不可达、云盘太慢）——
  避免把网络抖动读成「备份坏了」。
- `scripts/restore_verify_compare.py`：比对实现，可单独用。
- `templates/offsite-restore-verify.{service,timer}`：每月 1 号 22:30 自动验一次；
  `install.sh` 一并生成（`__VERIFY_SCRIPT__` 占位符）。
- 配置项 `VERIFY_QUICK_PATHS` / `VERIFY_IGNORES` / `VERIFY_TIMEOUT_CHECK` /
  `VERIFY_TIMEOUT_RESTORE` / `VERIFY_KEEP_DAYS`。
- 失败**和「没跑完」（退出码 2）**都走 `NOTIFY_CMD` 告警：没跑完同样意味着
  「这一轮没有证明备份可恢复」，不能静默。
- `scripts/check_no_private.sh` 的个人标识词表移出仓库（`.private-words` 或 `PRIVATE_WORDS` 环境变量，
  已加进 `.gitignore`）—— 原来把真名写死在检查脚本里，等于把要防的东西一起发布了。

### 文档

- 「快照是全量语义，不是基于上次的增量」：`data_added` 小是块去重、`parent snapshot`
  只是读文件的加速提示；附一份用 `restic ls` 两份快照求差集的自证方法。
- 3.7 下载被截断时 restic 会误报 `repository is damaged`：先重跑 `check`，
  再用「数据文件名 = 内容哈希」比对那个 pack，别急着 `repair`。
- 3.8 代理分流组的健康检查判据要和用途匹配：fallback 顺序即优先级，
  手动切节点会被下次健康检查改回去。
- 7.1 恢复验证（含退出码表、`-wal`/`-shm` 不参与比对、数据库告警要与源库对比）、
  7.3 恢复之后（先停服务、所有权、派生索引重建）。
- 「会崩的地方」新增四行：假损坏、从没验过恢复、验证被调度器腰斩留锁、`--include` 用相对路径。

## 1.0.1 — 2026-11-29

第二轮复审（Grok，审 5372406）后的修正。1.0.0 的 tag 不再移动，这一版单独发。

- **体检结论与安装顺序矛盾**（最要紧）：`doctor.py` 原来把「定时器不是 active」直接当硬缺口，而文档要求
  「体检到 0 缺口」之后第 6 步才启用定时器 —— 按文档走一定过不了。现在分三段：
  定时器没启用 = 提醒；已启用却是 inactive = 硬缺口；定时器已启用但 `loginctl Linger=no` = 硬缺口。
- `install.sh` 结尾的 init 提示补上 `--password-file`（原来只有 `--fix` 那条是对的，这条会 init 出另一份密码）。
- `backup.sh` 现在读配置里的 `BACKUP_HOST`；之前只有 `ledger.py` 读它，改一边就会对不上。
- `ledger.py` 单独运行时也带 `PROXY` 了（`run()` 接受 env，`run_restic` 传 `self.env`）。
- README：删掉重复的「此时应该 0 缺口」（手写区 :40 与生成区说法不一致）、把「方式三」包进代码块
  （原来 `# 方式三` 会变成一级标题）。
- 文档补：没有 systemd 时的 crontab 一行；备份整个家目录时必须排除 `BACKUP_WORK`（否则暂存自我备份）；
  配置模板补 `BACKUP_TAG` / `BACKUP_HOST`。
- 修掉一条**没用的检查命令**：`grep -c '^keep '` 永远返回 1（restic 打的是 `keep N snapshots:` 这一行），
  改成 `grep -E '^keep [0-9]+ snapshots'` 并说明怎么读。
- `install.sh` 缺 rclone 时不再推荐 `apt install rclone`（Debian 13 是 1.60.1，iCloud 要 ≥1.69），改推官方单文件版。

## 1.0.0 — 2026-11-29

首版。把「每日异地备份」从一套跑在自己机器上的脚本，收成一个能照抄的包。

### 功能

- `scripts/backup.sh`：源目录 rsync 到固定暂存路径（每源一层 `<名字>-<哈希>`，整棵每轮重建）→
  SQLite 用 `.backup` 生成一致性副本（原库与 `-wal`/`-shm` 排除在 rsync 之外，失败即中止）→
  `restic backup --tag/--host`（`--json` 输出，不解析人读文本）→
  `restic forget --host/--tag … --group-by '' --prune --max-repack-size` → 台账 → 失败执行 `NOTIFY_CMD`；
  `flock` 互斥，`--dry-run` 只打印计划。
- `scripts/ledger.py`：对比**本任务上一次记的快照**（不是仓库里的倒数第二份），
  输出 `index.html` / `备份台账.md` / `ledger.json`；记录新增/改动/删除的文件（超过 20 个按目录汇总）、
  按保留策略删掉的旧快照、仓库占用、云端余量；按快照 id 缓存 `restic ls` 结果。
- `scripts/doctor.py`：命令、配置、密码文件权限、仓库可读性、云盘余量、定时器超时余量、磁盘余量体检；
  `rclone about` 不被支持时退回目录列表判断可达性；超时值用 `systemctl show` 读生效值。
- `scripts/notify-webhook.sh`：告警消息 JSON 编码后 POST，免去手拼引号。
- `install.sh`：`umask 077` 下生成配置与仓库密码（原子写入，空文件不落盘）、生成 systemd 用户单元、跑体检；
  `--no-units` / `--enable-timer`。

### 复审后修订（外部只读复审，按 P0/P1 逐条处理）

- **同 basename 的多个源会互相覆盖**（P0）：原来暂存目录只按 `basename` 命名，
  `/a/data` 与 `/b/data` 会落到同一层，后一次 `rsync --delete` 删掉前一个源独有的文件。
  改成 `basename + 路径哈希前 8 位`。
- **源从配置移除后旧副本仍被备份**（P0）：每轮先清空暂存根再重建。
- **单文件源走 `rsync "$s/"`**（P0）：文件源改为 `cp -a`，目录源仍用 rsync。
- **数据库原文件会随 rsync 进快照**（P0）：把配置的库与其 `-wal`/`-shm` 加进 rsync 排除项；
  `.backup` 先写 `.tmp` 再改名，任一库失败即中止，不拿上一轮的旧副本当成功。
- **`forget` 未限定范围**（P0）：原来会把同仓库其他任务/主机的快照一起纳入保留策略。
  现在备份与 forget 用同一组 `--host` / `--tag`。
- **保留参数与分组同时改，不能单独归因**：文档把「`--keep-daily 30` 保留全部」的实验
  （不同路径三份快照：默认分组 keep 3、加 `--group-by ''` keep 1）与「35 → 14 份」的观测分开写。
- **台账基线取错**（P1）：原来取仓库倒数第二份；若保留策略刚把它删掉，整轮会重复报成新增。
  改为对比 `state.last_snapshot`，并在基线已被删除时于台账里注明。
- **`restic ls` 失败被当成空目录**（P1）：现在直接报错、不登记，避免虚报全增/全删。
- **统计依赖人读输出**（P1）：文件数与上传字节改从 `restic backup --json` 的 `summary` 读。
- **`--init` 后台账不可重建**（P1）：`--init` 现在写一条基线记录。
- **`--config` 缺值会原地死循环**（P1）：校验参数，配错退出码 2。
- **`STAGE_MODE=direct` 的边界**（P1）：多源直接报错退出；排除项不生效在文档里写明。
- **单元参数未加引号**（P1）：`ExecStart` 里给脚本与配置路径加引号，路径含空格也不会被拆开。
- **`RestartSec` 防不住重叠**（P1）：脚本内加 `flock`，手跑与定时任务撞上时后到的直接退出 0。
- **timer 依赖方向的注释写反**（P1）：`Requires=` 是「停掉被依赖的服务会连带停掉依赖者」，
  已按 systemd 语义改写注释。
- **密码先创建后 chmod**（P1）：改为 `umask 077` + 临时文件 + 非空校验 + 改名。
- **webhook 示例手拼 JSON**（P1）：新增 `scripts/notify-webhook.sh`，配置示例改用它。
- **台账会带着文件名/路径上云**（P1）：README 与人读页写明，且不设 `LEDGER_UPLOAD` 时不上传任何东西。
- **iCloud 认证写错**（P1）：rclone 官方文档明确**不接受 App 专用密码**，要普通 Apple ID 密码 + 2FA，
  令牌 30 天过期、后端标为 Tier 4 实验性；矩阵与人读页已更正。
- **断言收窄**：`Fetching:` 卡住改为「先怀疑本机到某个 hub 源不通」；OneDrive 实测标注为个人版；
  S3 不再写成「最稳」；401 映射改为「多为」并附我们的实测要件；`--max-repack-size` 不再暗示能限时。

### 复审第二轮（Grok，只读审计 6b84fef）

- **`doctor.py --fix` 会打印覆盖密码文件的命令**（最高优先）：密码已存在时不再打印 `openssl rand > restic-password`；
  `restic init` 提示补上 `--password-file`，避免手工敲成另一份密码。install.sh 每次都跑 `--fix`，这条会反复出现，
  照着执行就把仓库锁死。
- **doctor 不查「上次成功过了多久」**：新增 3 天阈值（硬缺口，退出码 1）；新增定时器 `is-active` 检查
  （`is-enabled` 会骗人）与 `loginctl Linger` 警告。这三条正是本包声称要抓的静默停摆。
- **源目录缺失时 backup.sh 仍写「完成」**：改为整轮失败（退出码 2），不做部分成功。
- **ledger 列快照不带 host/tag**：现在带；本地复现里另一个 host 的快照不再被算进台账或当基线。
- **重跑 install.sh 覆盖调过的单元**：默认不覆盖，`--force-units` 才覆盖且先备份成 `.bak-时间戳`。
- **生成区说「改完配置体检就该 0 缺口」**：漏了 remote 与 init，已改顺序与措辞，并在 init 后补一条
  「配置是被 bash source 的，等于脚本」的提示。
- **`backup.conf.example` 写「不做命令替换」**：与实现不符（backup.sh 是 source 它），已改为明确说它是脚本。
- **README 提到不存在的「方式三」**：补上整仓克隆这一种；LICENSE 的第三方声明还留着别的项目的
  CosyVoice/llama.cpp，已换成 restic/rclone/rsync。
- **rclone 版本**：Debian 13 仓库是 1.60.1，低于文档建议的 1.65、更低于 iCloud 要的 1.69；
  文档写明用官方单文件版，`doctor.py` 读版本并对 iCloud 场景直接判缺口。
- 补上 `restic-offsite-backup-v1.0.0` tag。

### 实测记录（2026-11-29，本机 + OneDrive 个人版）

- 端到端跑通多轮：首次 5 个文件全量上传 → 第二轮 +2 / ~2 / -1（新增、改动、删除各命中）→ 之后保持增量。
  第二次起日志不再出现 `no parent snapshot found`，说明固定暂存路径让 restic 找到了父快照。
- 保留策略：`--keep-daily 1` + `--group-by ''` 真删掉了旧快照，台账「按保留策略删掉的旧快照」记到了那一份。
- 台账上传：`index.html` / `备份台账.md` / `ledger.json` 三个文件出现在云盘目标目录，大小与本地一致。
- 对照实验（本地仓库，同一台机器）：三份快照放在**不同路径**时 `forget --keep-daily 1` 默认分组 keep 3 份
  （一份都不删），加 `--group-by ''` 后 keep 1 份。
- 复审第二轮后的回归（本地仓库）：源目录写错时 `backup.sh` 退出 2 不再写「完成」；
  `doctor.py` 对「上次成功 80 天前」退出 1；`--fix` 在密码已存在时不再打印生成命令；
  重跑 `install.sh` 保留手改的 `TimeoutStartSec=28800`，`--force-units` 才覆盖并留 `.bak`；
  仓库里放一份别的 host 的快照，台账仍只数本任务的 2 份。

### 未验证

- iCloud Drive / Google Drive / Dropbox / WebDAV / SMB 的真实上传（只核了 rclone 后端选项与官方文档）。
- `hermes skills install <owner>/<repo>/<skill>` 这条官方安装命令：本机实测只打印 `Fetching:` 后退出 0、
  目录没有落地，同机 `git clone` 正常，判断是 hub 源可达性问题；README 已把这个现象写明并推荐 git 拷贝。
- 复审后的修订版在云盘上的完整回放：初版的端到端测试跑在改写前的脚本上，
  改写后用同一个测试仓库回归过一轮，未再逐条重放全部场景。
