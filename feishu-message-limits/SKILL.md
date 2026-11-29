---
name: feishu-message-limits
description: 飞书发消息的硬限制与踩坑：体积、错误码、话题、语音、表格。
version: 1.1.6
author: duruo
x-source: self-built
license: MIT
metadata:
  hermes:
    triggers: ["飞书发文件", "飞书消息", "文件没收到", "99992402", "234006", "234037", "230055", "飞书语音"]
    tags: [feishu, lark, api, messaging, limits]
    related_skills: []
---

# 飞书发消息：硬限制与错误码

飞书 IM API 有一组**不是权限问题**的硬限制。每条都能用错误码或返回体确认，也都对应一个确定的修法。
本包只做一件事：让你在写发送代码之前就知道会撞到哪面墙。

## When to Use

- 要给飞书发文件、图片、视频、语音，且不确定体积/接口/消息类型怎么选
- 用户说「没收到」、日志里有 `99992402` / `234006` / `234037` / `230027` / `230055`
- 要在话题（thread）里发东西，或要读话题历史消息
- 想让长文/表格在飞书里正常显示

**不适用**：业务编排、机器人准入策略、卡片交互回调——这些不在本包范围内。

## 0 一条判据

**先查表，再写代码。** 每条限制都标了出处：官方文档写的、还是本项目自设的。撞上之后的报错普遍指向错误的方向
（token、权限、路径），按报错字面排查会走很久。

## 1 硬限制表

| 限制 | 表现 | 修法 |
|---|---|---|
| **机器人上传**图片 ≤ **10 MB**（官方） | 拒收；实测 19.4 MB PNG 回 `234001 Invalid request param`、12.4 MB JPEG 回 `234006`（同一个限制，码随格式不同，别只认一个）；0 字节也不收。**客户端发图不受此限**：13.3 MB / 8064px 走客户端照样落地 | 压缩/转码，或当文件发（文件上限 30 MB） |
| 文件 ≤ **30 MB**（官方） | `{"code":234006,"msg":"The file size exceed the max value."}`；经网关时可能只是空响应 + 客户端 `JSONDecodeError` | 分卷（每卷 <25 MB 留余量）或改用网盘/共享盘 |
| 机器人下载用户发来的文件 ≤ **100 MB**（官方） | `{"code":234037,"msg":"Downloaded file size exceeds limit"}`，SDK 侧往往只在 DEBUG 日志留一行 | 让用户走共享盘/网盘，或拆分；先查「文件有没有落地」，别猜「用户没发成功」 |
| `receive_id_type` 只接受 `open_id` / `user_id` / `union_id` / `email` / `chat_id` | 传 `thread_id` 稳定回 `99992402 field validation failed` | 话题内发消息用 `POST /im/v1/messages/{anchor}/reply` + `reply_in_thread:true` |
| 读话题消息要 `im:message.group_msg` 权限 | 群话题回 `230027`；DM 话题通常能读 | 发消息时自己缓存锚点 `(chat_id, thread_id)`，别依赖读历史 |
| **语音的 `msg_type` 是 `audio`** | `media` 是视频；上传类型与消息类型不匹配会回 `230055` | 按类型分派：语音 `audio`、视频 `media`、普通文件 `file` |
| 语音必须 `.opus` | `file_name=xxx.mp3` + `file_type=opus` 回 HTTP 400 | 先转码，且**文件名也要是 `.opus`** |
| 上传时传 `duration`（毫秒） | 不传 → 气泡显示 **0:00**（能点开播，进度条不动，看着像文件坏了）；回读 `body.content.duration` 是 `0` | 用 `ffprobe` 读时长塞进**上传体**；消息 `content` 里再写一遍可有可无 |
| 语音时长：**平台没有限制**，脚本默认 60 秒 | 2026-11-29 复核：上传 / 发送 / 消息内容三页都没写语音秒数；实测 74.6 秒语音正常发送（气泡显示 1:14，消息体 `duration:74626`）。常见的「60 秒」出自语音识别 `file_recognize` 的「less than 60s」，那是 ASR 不是 IM | 60 秒是脚本的 UX 默认值，`--max-audio-sec` 可调；长内容建议发文件 |
| 图片和文件是两个接口 | 图片走 `/im/v1/images`（`image_type=message`），文件走 `/im/v1/files`；混用拿不到 key | 按类型分派，别用同一个上传函数 |
| 消息含 markdown 痕迹会被转成 `post` | 单个换行变软换行、短横线列表被合并成一行 | 长报告写文档，消息只发链接 + 三行结论 |
| 表格单元格里不能放 markdown | `**`、反引号、`[]()` 会原样显示或把整行拆坏 | 单元格纯文本；强调写在表格外 |
| 普通消息表格 ≤4 列才好读 | 手机端横向滚动 | 更多列用 Card JSON 2.0 `table` 组件（上限 50 列） |
| 话题标题 = 首条消息正文，头像 = 首条发送者 | `GET/PATCH /im/v1/threads/<id>` 返回 `404 page not found`（端点不存在，不是权限） | 没有接口可改；要固定的名字就建独立群，群名可用 `PUT /im/v1/chats/<chat_id>` 修改 |

> **0:00 气泡怎么定位（2026-11-29 实测三组合）**：同一个 opus、同一个话题，只改上传体与消息体的 `duration`——
> ① 两处都不给 → 读回 `duration: 0`，气泡 0:00；② 只在上传体给 `3486`、`content` 只写 `file_key` → 读回 `3486`，气泡正常；
> ③ 两处都给 → 同样 `3486`。结论：**上传体那条是关键**，`content` 里的 `duration` 可有可无。
> 判据固定用 `GET /im/v1/messages/{id}` 看 `body.content.duration` 是否为 0，别凭「能不能播」判断（0:00 的气泡照样能播）。

## 2 用脚本发（不用自己拼 multipart）

```bash
# 体检：凭据、token、ffmpeg、已知上限
python3 scripts/doctor.py --env .env

# 发文件 / 图片 / 视频 / 语音（位置参数：文件、chat_id）
python3 scripts/feishu_send.py ~/a.pdf oc_CHAT_ID --env .env
python3 scripts/feishu_send.py ~/a.png oc_CHAT_ID --env .env --as image

# 发到话题：--thread 自动取话题最新一条作锚点，或用 --reply-to 指定消息
python3 scripts/feishu_send.py ~/a.mp4 oc_CHAT_ID --env .env --thread omt_THREAD_ID

# 只验证凭据与上传接口，不发消息
python3 scripts/feishu_send.py ~/a.png oc_CHAT_ID --env .env --upload-only

# 只打印上传与发送两个请求（不读文件内容、不联网；体积检查照样生效）
python3 scripts/feishu_send.py ~/a.png oc_CHAT_ID --dry-run
```

脚本内置：图片 10 MB / 文件 30 MB 前置拦截、语音自动转 opus 并带 `duration`、话题回复带 `reply_in_thread`、
发送前 ≤5 QPS 限速、发完回读最近 3 条消息核对 `msg_type`。

环境变量：`FEISHU_APP_ID` / `FEISHU_APP_SECRET`（必需）、`FEISHU_BASE_URL`（国际版 Lark 用
`https://open.larksuite.com/open-apis`，默认飞书中国版）。

## 3 排障决策树

```
用户说「没收到」
├─ 是图片？ → 走了 /im/v1/images 吗？≤10 MB 吗？→ 用 --upload-only 复现在哪一步
├─ 是语音？ → msg_type 是 audio 吗？文件名 .opus 吗？带 duration 吗？→ 230055 = 上传类型与消息类型不匹配
├─ 是文件？ → 大小？>30MB 就是 234006，分卷
├─ 在话题里？ → 报 99992402 = 用了 receive_id_type=thread_id，改 reply + reply_in_thread
└─ 都不对 → 拉最近消息列表核对 msg_type 与 message_id
```

**媒体消息在列表里显示 `nonsupport` 是正常的**（列表接口不解析媒体体），不要据此判断失败；
核对以脚本返回的 `message_id` + 回读结果为准。

**另外：`GET /im/v1/messages/{id}` 查「媒体（视频）」消息会回 HTTP 500 / `code 2200 Internal Error`。**
2026-11-29 实测：同一个接口、同一个会话里，`image` / `audio` / `text` / `post` 四种消息都返回 200（audio 还能拿到 `file_key` + `duration`），只有两条视频消息（列表里显示 `nonsupport`）稳定 500，两轮复现一致。
所以核对视频不要用单条详情接口：以发送返回的 `msg_type` / `thread_id` 加会话列表回读为准。

## 4 验收：发完自己看一遍

```bash
# 列表回读（page_size ≤50），看到预期 msg_type 与文件名才算落地
GET /open-apis/im/v1/messages?container_id_type=chat&container_id=<chat_id>&sort_type=ByCreateTimeDesc&page_size=3
```

`feishu_send.py` 发完会自动打印这一行；把它贴进交付说明，比「已发送」可信。

## 5 复用边界

- 适合：自建应用（tenant_access_token）往会话/话题发消息；需要一次性处理体积与消息类型选择。
- 不要用于：他人声音/人脸等生物特征相关的媒体分发；没有用户授权的群发。
- 凭据只从环境变量或本地 env 文件读，**不要写进脚本、日志、提交记录**；`.env` 已在 `.gitignore` 里。
