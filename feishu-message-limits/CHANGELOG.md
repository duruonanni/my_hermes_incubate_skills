# CHANGELOG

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
