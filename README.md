# my_hermes_incubate_skills

个人孵化中的 Hermes Skills。都是我自己在用的东西，抽出来给愿意照抄的人——**能用，但接口会变**，别指望 API 稳定。

每个目录是一个独立的 Skill 包，可以单独拿走用，不依赖仓库里的其它东西。样式与页面生成器只有一份，在 `_page/`。

## 目录

| Skill | 做什么 | 版本 | 需要什么 |
|---|---|---|---|
| [`voice-clone-offline`](voice-clone-offline/) | 用一段 3.5–4 分钟录音，在纯 CPU 上克隆出可复用的音色，离线出整轨旁白 | 1.3.3 | Linux x86_64、4 核 / 8 GB、约 2 GB 磁盘 |
| [`feishu-message-limits`](feishu-message-limits/) | 飞书发消息的硬限制（图片 10 MB / 文件 30 MB / 语音 audio 与 opus / 话题）与内置拦截的发送脚本 | 1.1.6 | Python ≥3.9，无第三方依赖；发语音需 ffmpeg |
| [`restic-offsite-backup`](restic-offsite-backup/) | 每日异地增量备份到云盘（restic + rclone）：定时、保留策略、台账、排障手册 | 1.0.1 | Linux + systemd --user；restic、rclone、rsync；备份 .db 需 sqlite3 |

## 怎么用

**方式一：只用某一个 Skill（不需要克隆整个仓库）**

```bash
git clone --depth 1 https://github.com/duruonanni/my_hermes_incubate_skills.git /tmp/incubate
cp -r /tmp/incubate/voice-clone-offline ~/voice-clone-offline   # 放到哪都行，别放 /tmp
cd ~/voice-clone-offline
bash install.sh          # 装引擎与模型（约 2 GB），末尾自动体检
```

**方式二：用 Hermes 官方安装命令装进 skills 目录**（让 agent 自动加载）

```bash
hermes skills install duruonanni/my_hermes_incubate_skills/voice-clone-offline --yes --force
cd ~/.hermes/skills/voice-clone-offline && bash install.sh   # 引擎和模型必须再跑这一步
```

`--force` 的原因：这个包会远程下载模型、调用子进程跑引擎，官方安全扫描会判成 high-risk，
不加 `--force` 会被拦下。若命令停在 `Fetching:` 不动，是 skills hub 某个源不可达（本机实测 `clawhub.dev` 超时，
GitHub 本身可达），换方式一或方式三。不想加就走方式一或方式三（git 拷贝不经过扫描）。
装完**必须**进目录跑 `install.sh`，否则只有脚本、没有引擎和模型（`feishu-message-limits` 例外：它没有引擎，跑 `scripts/doctor.py` 体检即可）。

**方式三：整仓克隆**（想同时看多个 Skill、或改 `_page/` 生成器）

```bash
git clone https://github.com/duruonanni/my_hermes_incubate_skills.git
cd my_hermes_incubate_skills/voice-clone-offline
bash install.sh
```

每个 Skill 目录里的三个入口：

- `README.md` —— 三分钟看懂：装什么、文件放哪、五步流程
- `SKILL.md` —— 给 AI agent 执行的步骤（也是版本号的真值）
- `<skill>.html` —— 人读版：技术栈、指标、会崩的地方（由 `page.json` 生成，别手改）

## 版本

版本跟每个 Skill 目录走（`SKILL.md` frontmatter + `CHANGELOG.md`），仓库本身不打总版本。
发版 tag 用 `<skill>-vX.Y.Z`，例如 `voice-clone-offline-v1.3.3`、`feishu-message-limits-v1.0.0`。

`_page/` 是共享的生成器，两个产物同源：`build.py` 出人读页 HTML，`md.py` 出 README 正文
（`python3 ../_page/md.py page.json --lang zh --splice README.md`，只替换标记之间的区块）。
版本号自动从 `SKILL.md` 读进来。

## 包里没有什么

没有模型权重（安装器现下）、没有作者本人的录音或音色文件、没有凭据、没有聊天 id 或群 id。所有 Skill 在发布前都跑过 `scripts/check_no_private.sh`。

## 许可

代码 MIT，见各目录 `LICENSE`。第三方组件（cosyvoice.cpp 为 MIT、Fun-CosyVoice3 权重为 Apache-2.0）按上游声明执行。
