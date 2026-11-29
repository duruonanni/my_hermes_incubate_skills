# CHANGELOG

## 1.1.3 — 2026-11-29

- 「媒体消息详情接口 500」这条补足证据并收窄范围：同一会话里 `image` / `audio` / `text` / `post` 都 200（audio 带 `file_key` + `duration`），只有视频消息（`nonsupport`）返回 `500 / code 2200 Internal Error`；两条视频样本、两轮复现一致。

## 1.1.2 — 2026-11-29

- 视频（`msg_type=media`）端到端实测通过：发送返回 `msg_type=media`、`thread_id` 与目标话题一致、会话列表里能看到该消息（显示 `nonsupport`）。
- 新踩到的坑写进文档：`GET /im/v1/messages/{id}` 查**媒体消息**回 HTTP 500（同通道查语音正常），所以核对视频不能用单条详情接口。

## 1.1.1 — 2026-11-29

端到端实测后的收口（1.1.0 只做了上传与 dry-run）：

- 语音真实发送成功并核验：`msg_type=audio`、落在目标话题（`thread_id` 一致）、消息体 `body.content` 含 `"duration":5400`。
- 图片上限的实测形态补进文档：19.4 MB PNG → `234001 Invalid request param`（不是 234006）。
- 文件上限实测确认：31 MB → `234006 The file size exceed the max value`。
- 话题标题/头像不可改实测确认：`GET /im/v1/threads/<id>` → `404 page not found`。
- markdown 嗅探实测确认：同一会话最近 20 条里 10 条 `post`、10 条 `text`。
- 限速表述改为「请求间隔 ≥200ms（平均 5 QPS）」：实测 6 次调用 1.00s，滑窗瞬时可能到 6，不写成硬上限。

## 1.1.0 — 2026-11-29

外部复审（Grok，审 aa9697d）提出的问题，逐条核对后修的：

- **语音 `msg_type` 用错**：原来语音和视频都发 `media`，现在语音发 `audio`（`media` 只用于视频）。用错会撞 230055。依据：官方「发送消息内容」文档，`audio` 的内容只有 `file_key`；本机已验证可用的语音脚本也是 `msg_type=audio`。
- **图片上限按 10 MB 拦**：原来是 30 MB 一刀切。依据：官方上传图片文档「cannot exceed 10 MB」。文件仍是 30 MB（官方上传文件文档）。
- **上传带 `duration`**：官方上传文件接口有该可选字段，不传则播放器显示不出时长。
- **话题回复带 `reply_in_thread: true`**：文档要求，原来漏了。
- **`--dry-run` 真正只打印请求**：不再读文件、不会再打开一个没转出来的 `.opus`，且会把「上传 + 发消息」两个请求都打印出来（1.0.2 说「先看再跑」但只在预览后返回）。体积检查在 dry-run 下照样生效。
- **读不出时长不再静默放行**：`ffprobe` 缺失/文件异常时报错，需显式 `--allow-unknown-duration`。
- **「语音 ≤60 秒」改标为本项目自设上限**（`--max-audio-sec` 可调）：官方 IM 文档没有这条。
- **234037 补上 100 MB 出处**：官方「获取消息中的资源文件」写的就是 100 MB。
- **支持国际版 Lark**：`FEISHU_BASE_URL` 可改（默认中国版）。
- **加 ≤5 QPS 自限速**；`.env` 进 `.gitignore`；README 解释 `--force` 的原因、根目录版本号同步。
- `doctor.py` 的 ffmpeg 结论与注释对齐（缺了只警告），限制清单同步到 10 MB / audio / duration。

## 1.0.3 — 2026-11-29

- 页面表格补「表格列数」一行，表体 11 行与 KPI「11 条」对上（上一版表体只有 10 行）。
- SKILL.md 更正脚本能力描述：语音是**自动转码并同步改后缀**，不是「拦截文件名后缀」。

## 1.0.2 — 2026-11-29

- `--dry-run` 不再要求凭据：没配 app_id 也能先打印请求形状（真实发送前才校验）。
- 语音时长检查移到转码之前（见 1.0.1），两条合起来让「先看再跑」成立。

## 1.0.1 — 2026-11-29

- README 装机改以 `git clone` 为主（实测 1.6 秒），官方 `hermes skills install` 降为方式二；本机实测后者停在 `Fetching:`（`clawhub.dev` 不可达，GitHub API 0.6 秒可达），已在 README 写明这个现象与绕法。
- 语音先判时长再转码：75 秒的文件不再白转一遍 opus 才报错。

## 1.0.0 — 2026-11-29

首版。把飞书 IM 的硬限制收成一张表，并附一个内置拦截的发送脚本。

- 11 条硬限制：30 MB 单文件、60 秒单条语音、`.opus` 命名、`receive_id_type` 不接受 `thread_id`、群话题读消息要 `im:message.group_msg`、图片与文件两个上传接口、markdown 嗅探转 `post`、表格单元格禁 markdown、≤4 列、话题标题与头像不可改。
- `scripts/feishu_send.py`：按类型分派上传接口、语音自动转 opus、体积与时长前置拦截、话题锚点自动解析、发后回读最近三条。
- `scripts/doctor.py`：凭据 / token / ffmpeg 体检，缺项退出码 1。
- 实测：真实上传图片拿到 `image_key`；75 秒语音被拦；35 MB 文件被拦。
