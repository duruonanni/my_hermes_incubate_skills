# my_hermes_incubate_skills

个人孵化中的 Hermes Skills。都是我自己在用的东西，抽出来给愿意照抄的人——**能用，但接口会变**，别指望 API 稳定。

每个目录是一个独立的 Skill 包，可以单独拿走用，不依赖仓库里的其它东西。样式与页面生成器只有一份，在 `_page/`。

## 目录

| Skill | 做什么 | 版本 | 需要什么 |
|---|---|---|---|
| [`voice-clone-offline`](voice-clone-offline/) | 用一段 3.5–4 分钟录音，在纯 CPU 上克隆出可复用的音色，离线出整轨旁白 | 1.2.0 | Linux x86_64、4 核 / 8 GB、约 2 GB 磁盘 |

## 怎么用

```bash
git clone https://github.com/duruonanni/my_hermes_incubate_skills.git
cd my_hermes_incubate_skills/voice-clone-offline
bash install.sh          # 装引擎与模型，末尾自动体检
```

每个 Skill 目录里的三个入口：

- `README.md` —— 三分钟看懂：装什么、文件放哪、五步流程
- `SKILL.md` —— 给 AI agent 执行的步骤（也是版本号的真值）
- `<skill>.html` —— 人读版：技术栈、指标、会崩的地方（由 `page.json` 生成，别手改）

## 版本

版本跟每个 Skill 目录走（`SKILL.md` frontmatter + `CHANGELOG.md`），仓库本身不打总版本。
发版 tag 用 `<skill>-vX.Y.Z`，例如 `voice-clone-offline-v1.2.0`。

`_page/` 是共享的人读页生成器：改完 `page.json` 跑 `python3 ../_page/build.py page.json --out <skill>.html`，
版本号会自动从 `SKILL.md` 读进来。

## 包里没有什么

没有模型权重（安装器现下）、没有作者本人的录音或音色文件、没有凭据。所有 Skill 在发布前都跑过 `scripts/check_no_private.sh`。

## 许可

代码 MIT，见各目录 `LICENSE`。第三方组件（cosyvoice.cpp 为 MIT、Fun-CosyVoice3 权重为 Apache-2.0）按上游声明执行。
