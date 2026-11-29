# feishu-message-limits

飞书 IM API 里那类**不是权限问题**的硬限制，收成一张表 + 一个把这些限制写进代码的发送脚本：单文件 30 MB、单条语音 60 秒、语音必须 `.opus`、`thread_id` 不是合法 `receive_id_type`、图片和文件是两个上传接口。

- 人读版（中英双语）：[`feishu-message-limits.html`](feishu-message-limits.html)
- 给 AI 执行的步骤：[`SKILL.md`](SKILL.md)
- 版本：**1.1.6**

## 装

```bash
# 方式一（推荐，实测 1.6 秒）：只取这一个目录
git clone --depth 1 https://github.com/duruonanni/my_hermes_incubate_skills.git /tmp/incubate
cp -r /tmp/incubate/feishu-message-limits ~/feishu-message-limits
cd ~/feishu-message-limits && python3 scripts/doctor.py --env <你的 env 文件>

# 方式二：Hermes 官方安装命令（装进 skills 目录，让 agent 自动加载）
hermes skills install duruonanni/my_hermes_incubate_skills/feishu-message-limits --yes --force
cd ~/.hermes/skills/feishu-message-limits && python3 scripts/doctor.py --env <你的 env 文件>
```

只需要 Python ≥3.9，没有第三方依赖；发语音才需要 ffmpeg。

**方式二的两个注意点**

- 若停在 `Fetching:` 不动：那是 skills hub 的源不可达（本机实测 `clawhub.dev` 超时，GitHub 本身 0.6 秒可达），不是这个包的问题——换方式一。
- `--force`：本包脚本会调外部 HTTP 接口与 ffmpeg 子进程，Hermes 的安装安全扫描会把这类包判成 high-risk，不加 `--force` 会被拦下。扫描拦的是**能力**不是恶意行为；代码只有两个脚本，可自行通读。

国际版 Lark：设 `FEISHU_BASE_URL=https://open.larksuite.com/open-apis`。

## 两样东西，别混

| 东西 | 从哪来 | 放哪 |
|---|---|---|
| 凭据 `FEISHU_APP_ID` / `FEISHU_APP_SECRET` | 飞书自建应用后台 | 环境变量或本地 env 文件（`chmod 600`），不要进脚本/日志/提交 |
| 目标 id | `chat_id`（`oc_…`）发会话；消息 id 或话题 id（`omt_…`）在话题内回复 | 命令行参数 |

<!-- BEGIN GENERATED: _page/md.py from page.json -->

## 1. 它做什么

飞书 IM API 有一组硬限制，它们不是权限问题。每条都有可复现的错误码，也只有一个正确修法。这个包把它们收成一张表，外加一个把这些限制写进代码的发送脚本，免得你在线上才发现。

| 数值 | 含义 |
|---|---|
| 14 | 条可复现的硬限制 |
| 30 MB | 单文件上限 |
| 60 s | 单条语音上限 |
| 0 | 额外 Python 依赖 |

> **报错普遍指错方向**
>
> 30 MB 超限可能只表现为空响应；234037 这类下载上限只在 DEBUG 日志里留一行；话题 id 用错只回一个笼统的字段校验错误。照报错字面去查 token 和权限，会查很久，而那两样都是好的。

## 2. 会撞到的墙

| 限制 | 表现 | 修法 |
|---|---|---|
| 机器人上传图片 ≤ 10 MB（官方） | 拒收；19.4 MB PNG 回 234001、12.4 MB JPEG 回 234006（同一限制，码随格式）。客户端发图不受此限，13.3 MB 实测可达 | 压缩/转码，或当文件发（文件上限 30 MB） |
| 文件 ≤ 30 MB（官方） | 234006 超限；经网关时可能只是空响应 + 客户端 JSONDecodeError | 分卷（每卷 <25 MB）或改用共享盘 |
| 机器人下载限额 100 MB | 234037 官方文档写明 100 MB 上限；SDK 侧通常只在 DEBUG 日志留一行 | 走共享盘或拆分；先确认文件到底有没有落地 |
| receive_id_type 取值 | 传 thread_id → 99992402，每次都失败 | 用 reply 接口 + reply_in_thread: true |
| 读话题历史 | 群话题回 230027（要 im:message.group_msg）；DM 话题通常能读 | 发送时按 (chat_id, thread_id) 缓存锚点，不依赖读历史 |
| 语音的 msg_type 是 audio | 语音用 msg_type=audio；media 是视频。与上传类型不匹配会回 230055 | 按类型分派：语音 audio、视频 media |
| 语音必须是 .opus | 文件名 xxx.mp3 配 file_type=opus → HTTP 400 | 先转码，上传名也改成 .opus |
| 上传带 duration | 上传接口接受 duration（毫秒）；不传则气泡显示 0:00（能播、进度条不动） | 用 ffprobe 读出时长塞进上传体；content 里再写一遍可有可无 |
| 语音时长：平台没有限制，脚本默认 60 秒 | 2026-11-29 复核：上传 / 发送 / 消息内容三页都没写语音秒数；实测 74.6 秒语音正常发送（气泡显示 1:14，消息体 duration:74626）。常见的「60 秒」出自语音识别 file_recognize 的「less than 60s」，那是 ASR 不是 IM | 60 秒是脚本的 UX 默认值，--max-audio-sec 可调；长内容建议发文件 |
| 两个上传接口 | 图片走 /im/v1/images，文件走 /im/v1/files；混用拿不到 key | 按类型分派，不要一个函数通吃 |
| markdown 会被识别成 post | 单个换行变软换行，短横线列表被合并成一行 | 长报告写文档，消息只发链接 + 三行结论 |
| 表格单元格 | 格子里写加粗、反引号或链接会原样显示或把整行拆坏 | 单元格纯文本，强调写在表格外 |
| 表格列数 | ≥5 列在手机上要横向滚动 | ≤4 列；更多列用 Card JSON 2.0 表格组件（上限 50 列） |
| 话题标题与头像 | GET/PATCH /im/v1/threads/<id> 返回 404 page not found——端点不存在 | 没有接口可改：标题=首条正文，头像=首条发送者。要固定名字就用独立群 |

## 3. 开工前准备

### 3.1 要什么

| 项 | 要求 |
|---|---|
| 应用凭据 | 自建应用的 app_id + app_secret，具备发消息与上传文件的权限 |
| 目标 id | 发会话要 chat_id（oc_…）；在话题里回要消息 id 或话题 id |
| 运行环境 | Python ≥3.9，只用标准库；仅在发语音时需要 ffmpeg/ffprobe |
| 禁止事项 | 把凭据写进脚本、日志或提交记录 |
| 接口地址（国际版） | FEISHU_BASE_URL 可选，默认 https://open.feishu.cn/open-apis；国际版 Lark 用 https://open.larksuite.com/open-apis |

### 3.2 先体检

```bash
python3 scripts/doctor.py --env .env
# ok   凭据     app_id=cli_aa… / secret 已设置
# ok   ffmpeg   /usr/bin/ffmpeg
# ok   token    取到（有效期约 4926 秒）
# 结论：环境就绪
```

## 4. 怎么用

位置参数：文件、chat_id。脚本按文件类型选上传接口、自动转语音、拦体积与时长、发完回读列表核对。

```bash
# 文件 / 图片 / 语音
python3 scripts/feishu_send.py ~/report.pdf oc_CHAT_ID --env .env
python3 scripts/feishu_send.py ~/shot.png oc_CHAT_ID --env .env --as image
python3 scripts/feishu_send.py ~/voice.mp3 oc_CHAT_ID --env .env --as audio

# 话题内：--thread 自动取话题最新一条当锚点（或用 --reply-to 指定）
python3 scripts/feishu_send.py ~/clip.mp4 oc_CHAT_ID --env .env --thread omt_THREAD_ID

# 只验证上传、不发消息；只打印请求
python3 scripts/feishu_send.py ~/shot.png oc_CHAT_ID --env .env --upload-only
python3 scripts/feishu_send.py ~/shot.png oc_CHAT_ID --dry-run
```

成功时会打印 message_id、落在哪个话题，以及该会话最近三条消息。最后那行就是送达证据——交付时贴它，而不是写“已发送”。

## 5. 怎么验证送达

```bash
GET /open-apis/im/v1/messages?container_id_type=chat&container_id=<chat_id>&sort_type=ByCreateTimeDesc&page_size=3
# 期望：看到刚发的 msg_type（file / image / media）与正确文件名
```

> **看到 nonsupport 不是失败**
>
> 列表接口不解析媒体体，所以视频/图片消息在列表里显示 nonsupport。判定标准是发送调用返回的 message_id 与用户侧实际看到的内容，不是这个字段。

## 6. 会崩的地方

| 症状 | 真因 | 修法 |
|---|---|---|
| 用户说“没收到” | 超过 30 MB，或路径不在发送方允许的范围内 | 先查体积，再查上传返回体，不要从会话设置查起 |
| 同一目标每次都 99992402 | 用了 receive_id_type=thread_id | 改成 reply + reply_in_thread |
| 偶发 99992402 | 接口/SDK 侧抖动，与消息内容无关 | 直连 REST 重发一次；不要改写内容 |
| 发语音回 230055 | 上传按 opus，但发消息用的 msg_type=media | 语音要用 msg_type=audio；media 是视频 |
| 发语音回 400 | file_type=opus 但文件名是 .mp3 | 转码后把文件名也改成 .opus |
| 长报告变成一大坨 | 任意 markdown 痕迹都会转成 post；列表被压平 | 正文写文档，消息只留三行 |
| 表格里出现星号 | 单元格里写了 markdown | 去掉格子里的格式标记 |

## 7. 复用边界

> **适合**
>
> 自建应用往会话或话题发消息；一次性脚本，不想再被体积、类型、话题规则绊住。

> **不要用于**
>
> 未经同意的群发；分发他人声音或人脸的媒体；绕过租户策略。

包里没有音频、凭据、聊天 id 或个人数据；脚本从环境变量读凭据，目标 id 由命令行传入。

<!-- END GENERATED -->

## 包里有什么

`SKILL.md`（AI 执行手册）、`README.md`（本页）、`feishu-message-limits.html`（人读页）、`page.json`（内容源）、
`scripts/feishu_send.py`（发文件/图片/视频/语音，含体积与时长拦截、话题锚点、发后回读）、
`scripts/doctor.py`（凭据、token、ffmpeg 体检）。

## 包里没有什么

没有凭据、没有聊天 id、没有任何音频或图片、没有第三方依赖。
脚本只从环境变量读凭据，目标 id 一律命令行传入——所以拿到这个包什么也发不出去，得用你自己的应用。

## 许可

代码 MIT。
