#!/usr/bin/env python3
"""发一条飞书消息：图片 / 文件 / 视频 / 语音，自动处理上传接口、体积限制与话题锚点。

用法
  feishu_send.py <文件> <chat_id> [--as image|file|video|audio]
                 [--thread omt_xxx | --reply-to om_xxx]
                 [--env <env文件>] [--dry-run] [--upload-only]
                 [--max-audio-sec 60] [--allow-unknown-duration]

凭据 / 环境
  FEISHU_APP_ID / FEISHU_APP_SECRET   必需（或 --env 指向含这两行的文件）
  FEISHU_BASE_URL                     可选，默认 https://open.feishu.cn/open-apis
                                      国际版 Lark 用 https://open.larksuite.com/open-apis

为什么要有这个脚本（每条都对应一次实测或一次官方文档核对）
  * 图片走 /im/v1/images（≤10 MB），文件走 /im/v1/files（≤30 MB），两个接口不能混用
  * 语音 msg_type 是 "audio"；"media" 是视频（用错会撞 230055：上传类型与消息类型不匹配）
  * 语音必须 file_type=opus，且 file_name 以 .opus 结尾（否则 HTTP 400）
  * 上传时带 duration（毫秒），否则播放器显示不出时长
  * receive_id_type 不接受 thread_id（99992402）；话题内只能 reply + reply_in_thread
  * 平台不限语音时长（2026-11-29 实测 74.6 秒可发、气泡显示 1:14）：脚本默认 60 秒只是 UX 约定，
    --max-audio-sec 可调；「60 秒」这个数出自语音识别 file_recognize（<60s），不是 IM
  * 发完回读列表核对；媒体消息在列表里显示 nonsupport 属正常
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE = "https://open.feishu.cn/open-apis"
IMAGE_MAX = 10 * 1024 * 1024      # 官方：图片 ≤10 MB，且不能是 0 字节
FILE_MAX = 30 * 1024 * 1024       # 官方：文件 ≤30 MB，且不能是空文件
MIN_INTERVAL = 1 / 5              # 自设限速：每次请求间隔 ≥200ms（平均 5 QPS；官方上限 50 QPS）

_last_call = 0.0


def die(msg: str, code: int = 1):
    print(f"FAIL {msg}", file=sys.stderr)
    raise SystemExit(code)


def load_env(path: str | None):
    if not path:
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def base_url() -> str:
    return (os.environ.get("FEISHU_BASE_URL") or DEFAULT_BASE).rstrip("/")


def throttle():
    global _last_call
    wait = MIN_INTERVAL - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()


def http(method: str, url: str, token: str | None = None, body: dict | None = None,
         files: dict | None = None):
    throttle()
    headers = {}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if files is not None:
        boundary = "----feishu" + os.urandom(8).hex()
        parts = []
        for name, val in files.items():
            if isinstance(val, tuple):
                fname, raw, ctype = val
                parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; "
                             f"filename=\"{fname}\"\r\nContent-Type: {ctype}\r\n\r\n".encode() + raw + b"\r\n")
            else:
                parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                             f"{val}\r\n".encode())
        parts.append(f"--{boundary}--\r\n".encode())
        data = b"".join(parts)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            payload = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        die(f"HTTP {e.code} {url} -> {raw[:300]}")
        return {}
    if payload.get("code") not in (0, None):
        die(f"API code={payload.get('code')} msg={payload.get('msg')} url={url}")
    return payload.get("data", {})


def token(dry_run: bool = False) -> str:
    app_id, secret = os.environ.get("FEISHU_APP_ID"), os.environ.get("FEISHU_APP_SECRET")
    if dry_run:
        print("[dry-run] POST /auth/v3/tenant_access_token/internal")
        if not app_id or not secret:
            print("[dry-run] 提示：未设置 FEISHU_APP_ID / FEISHU_APP_SECRET，真实发送前要补上")
        return "DRY-RUN-TOKEN"
    if not app_id or not secret:
        die("缺 FEISHU_APP_ID / FEISHU_APP_SECRET（环境变量或 --env 文件）")
    # token 接口把 tenant_access_token 放在顶层，不在 data 里
    throttle()
    req = urllib.request.Request(f"{base_url()}/auth/v3/tenant_access_token/internal",
                                 data=json.dumps({"app_id": app_id, "app_secret": secret}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        payload = json.loads(r.read() or b"{}")
    if payload.get("code") != 0 or "tenant_access_token" not in payload:
        die(f"取 token 失败：code={payload.get('code')} msg={payload.get('msg')}")
    return payload["tenant_access_token"]


def kind_of(path: str, forced: str | None) -> str:
    if forced:
        return forced
    ext = os.path.splitext(path)[1].lower()
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"):
        return "image"
    if ext in (".mp4", ".mov", ".m4v"):
        return "video"
    if ext in (".opus", ".ogg", ".mp3", ".wav", ".m4a", ".aac"):
        return "audio"
    return "file"


def probe_seconds(path: str) -> float | None:
    """读时长；ffprobe 缺失或读不出时返回 None，由调用方决定报错还是放行。"""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "csv=p=0", path], capture_output=True, text=True, check=True).stdout
        val = float(out.strip())
        return val if val > 0 else None
    except Exception:  # noqa: BLE001 —— ffprobe 缺失、文件损坏都落这里
        return None


def to_opus(path: str) -> str:
    out = os.path.join(tempfile.mkdtemp(), os.path.splitext(os.path.basename(path))[0] + ".opus")
    proc = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", path, "-ac", "1", "-ar", "24000",
                           "-c:a", "libopus", "-b:a", "48k", out],
                          capture_output=True, text=True)
    if proc.returncode != 0 or not os.path.isfile(out):
        tail = (proc.stderr or "").strip().splitlines()
        die("转码 opus 失败" + (f"：{tail[-1][:200]}" if tail else "") + "——确认源文件是有效音频，或用 --as file 直接发文件")
    return out


def latest_in_thread(token_: str, thread_id: str) -> str:
    q = urllib.parse.urlencode({"container_id_type": "thread", "container_id": thread_id,
                                "sort_type": "ByCreateTimeDesc", "page_size": 1})
    data = http("GET", f"{base_url()}/im/v1/messages?{q}", token_)
    items = data.get("items") or []
    if not items:
        die(f"话题 {thread_id} 里取不到锚点消息（可能是权限 230027，或话题为空）")
    return items[0]["message_id"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("chat_id")
    ap.add_argument("--as", dest="forced", choices=["image", "file", "video", "audio"])
    ap.add_argument("--thread")
    ap.add_argument("--reply-to")
    ap.add_argument("--env")
    ap.add_argument("--dry-run", action="store_true",
                    help="只打印上传与发送两个请求，不读文件内容、不联网；体积检查仍然生效")
    ap.add_argument("--upload-only", action="store_true", help="只上传拿 key，不发消息")
    ap.add_argument("--max-audio-sec", type=float, default=60.0,
                    help="语音默认上限（秒），默认 60；平台不限制时长，这只是 UX 约定")
    ap.add_argument("--allow-unknown-duration", action="store_true",
                    help="读不出时长时仍然发送（默认报错，避免静默跳过上限）")
    a = ap.parse_args()

    load_env(a.env)
    if not os.path.isfile(a.file):
        die(f"文件不存在：{a.file}")
    kind = kind_of(a.file, a.forced)

    # 体积：图片 10 MB、文件 30 MB（官方两个不同的上限）；dry-run 也照样查
    size = os.path.getsize(a.file)
    cap = IMAGE_MAX if kind == "image" else FILE_MAX
    if size == 0:
        print("FAIL 0 字节文件飞书拒收", file=sys.stderr)
        raise SystemExit(1)
    if size > cap:
        die(f"{kind} 文件 {size/1048576:.1f} MB 超过上游上限 {cap//1048576} MB"
            f"（官方：图片 10 MB / 文件 30 MB）——压缩、分卷或改用共享盘/网盘")

    duration_ms = 0
    upload_path, upload_name, file_type = a.file, os.path.basename(a.file), "stream"

    if kind == "audio":
        secs = probe_seconds(a.file)
        if secs is None:
            if not a.allow_unknown_duration:
                die("读不出音频时长（缺 ffprobe 或文件异常）——装 ffprobe，或加 --allow-unknown-duration 明确放行")
        else:
            if secs > a.max_audio_sec:
                die(f"语音 {secs:.0f}s 超过自设上限 {a.max_audio_sec:.0f}s——切段，或改发文件（--max-audio-sec 可调）")
            duration_ms = int(secs * 1000)
        file_type = "opus"
        if os.path.splitext(a.file)[1].lower() == ".opus":
            upload_name = os.path.basename(a.file)
        elif a.dry_run:
            upload_name = os.path.splitext(os.path.basename(a.file))[0] + ".opus"
        else:
            print("• 非 opus，转码中…")
            upload_path = to_opus(a.file)
            upload_name = os.path.basename(upload_path)
    elif kind == "video":
        file_type = "mp4"
        secs = probe_seconds(a.file)
        if secs:
            duration_ms = int(secs * 1000)

    tok = token(a.dry_run)
    base = base_url()

    if kind == "image":
        if a.dry_run:
            print(f"[dry-run] POST {base}/im/v1/images")
            print("[dry-run] files:", {"image_type": "message", "image": os.path.basename(a.file)})
            key, msg_type, content = "DRY-RUN-IMAGE-KEY", "image", {"image_key": "DRY-RUN-IMAGE-KEY"}
        else:
            raw = open(a.file, "rb").read()
            data = http("POST", f"{base}/im/v1/images", tok,
                        files={"image_type": "message",
                               "image": (os.path.basename(a.file), raw, "application/octet-stream")})
            key = data.get("image_key", "")
            msg_type, content = "image", {"image_key": key}
    else:
        fields = {"file_type": file_type, "file_name": upload_name}
        if duration_ms:
            fields["duration"] = str(duration_ms)
        if a.dry_run:
            shown = {k: v for k, v in fields.items() if k != "file_name"}
            shown["file"] = upload_name
            print(f"[dry-run] POST {base}/im/v1/files")
            print("[dry-run] files:", shown)
            key = "DRY-RUN-FILE-KEY"
        else:
            raw = open(upload_path, "rb").read()
            data = http("POST", f"{base}/im/v1/files", tok,
                        files={**fields, "file": (upload_name, raw, "application/octet-stream")})
            key = data.get("file_key", "")
        # 语音是 audio，视频才是 media —— 用错会撞 230055
        msg_type = {"audio": "audio", "video": "media"}.get(kind, "file")
        content = {"file_key": key}

    if a.upload_only:
        print(f"ok {kind} 上传成功：key={key}（msg_type 将是 {msg_type}，未发送）")
        return

    content_json = json.dumps(content, ensure_ascii=False)
    if a.thread or a.reply_to:
        anchor = a.reply_to or (None if a.dry_run else latest_in_thread(tok, a.thread))
        send_url = f"{base}/im/v1/messages/{anchor or '<话题最新一条>'}/reply"
        send_body = {"msg_type": msg_type, "content": content_json, "reply_in_thread": True}
    else:
        send_url = f"{base}/im/v1/messages?receive_id_type=chat_id"
        send_body = {"receive_id": a.chat_id, "msg_type": msg_type, "content": content_json}

    if a.dry_run:
        print(f"[dry-run] POST {send_url}")
        print("[dry-run] body:", json.dumps(send_body, ensure_ascii=False))
        print("ok dry-run：上面两个请求就是真实发送的形状")
        return

    data = http("POST", send_url, tok, body=send_body)
    print(f"ok 已发送：message_id={data.get('message_id')} "
          f"thread_id={data.get('thread_id') or '-'} msg_type={msg_type}")

    # 回读核对：列表里看到预期 msg_type 才算落地（媒体消息显示 nonsupport 属正常）
    q = urllib.parse.urlencode({"container_id_type": "chat", "container_id": a.chat_id,
                                "sort_type": "ByCreateTimeDesc", "page_size": 3})
    tail = http("GET", f"{base}/im/v1/messages?{q}", tok).get("items") or []
    print("回读最近 3 条：" + ", ".join(f"{m.get('msg_type')}/{m.get('message_id','')[-6:]}" for m in tail))


if __name__ == "__main__":
    main()
