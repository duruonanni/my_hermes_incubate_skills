#!/usr/bin/env python3
"""发一条飞书消息：图片 / 文件 / 视频 / 语音，自动处理上传接口、体积限制与话题锚点。

用法
  feishu_send.py <文件> <chat_id> [--as image|file|video|audio]
                 [--thread omt_xxx | --reply-to om_xxx]
                 [--env <env文件>] [--dry-run] [--upload-only]

凭据
  环境变量 FEISHU_APP_ID / FEISHU_APP_SECRET；也可以用 --env 指向含这两行的文件。

为什么要这个脚本（每条都是实测踩过的）
  * 图片走 /im/v1/images，文件走 /im/v1/files，两个接口不能混用
  * 语音的 file_name 必须是 .opus，否则 400；file_type=opus
  * 单个文件上限 30 MB，超了上传接口回 234006；网关侧表现为空响应
  * receive_id_type 不接受 thread_id（99992402）；话题内只能 reply + reply_in_thread
  * 发完要回读列表核对，msg_type=file 才对得上；媒体消息在列表里显示 nonsupport 是正常的
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://open.feishu.cn/open-apis"
MAX_BYTES = 30 * 1024 * 1024
AUDIO_MAX_SEC = 60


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


def http(method: str, url: str, token: str | None = None, body: dict | None = None,
         files: dict | None = None, dry_run: bool = False):
    if dry_run:
        print(f"[dry-run] {method} {url}")
        if body is not None:
            print("[dry-run] body:", json.dumps(body, ensure_ascii=False)[:400])
        if files:
            print("[dry-run] files:", {k: (v[0] if isinstance(v, tuple) else v) for k, v in files.items()})
        return {}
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
        # dry-run 只打印请求，不碰网络——没配凭据也能先看形状
        print("[dry-run] POST /auth/v3/tenant_access_token/internal")
        if not app_id or not secret:
            print("[dry-run] 提示：当前没有 FEISHU_APP_ID / FEISHU_APP_SECRET，真实发送前要补上")
        return "DRY-RUN-TOKEN"
    if not app_id or not secret:
        die("缺 FEISHU_APP_ID / FEISHU_APP_SECRET（环境变量或 --env 文件）")
    # 注意：token 接口把 tenant_access_token 放在**顶层**，不在 data 里
    req = urllib.request.Request(f"{BASE}/auth/v3/tenant_access_token/internal",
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


def to_opus(path: str) -> str:
    out = os.path.join(tempfile.mkdtemp(), os.path.splitext(os.path.basename(path))[0] + ".opus")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", path, "-ac", "1", "-ar", "24000",
                    "-c:a", "libopus", "-b:a", "48k", out], check=True)
    return out


def audio_seconds(path: str) -> float:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "csv=p=0", path], capture_output=True, text=True, check=True).stdout
        return float(out.strip())
    except Exception:
        return 0.0


def latest_in_thread(token_: str, thread_id: str) -> str:
    q = urllib.parse.urlencode({"container_id_type": "thread", "container_id": thread_id,
                                "sort_type": "ByCreateTimeDesc", "page_size": 1})
    data = http("GET", f"{BASE}/im/v1/messages?{q}", token_)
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
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--upload-only", action="store_true", help="只上传拿 key，不发消息（用于验证凭据与接口）")
    a = ap.parse_args()

    load_env(a.env)
    if not os.path.isfile(a.file):
        die(f"文件不存在：{a.file}")
    size = os.path.getsize(a.file)
    if size > MAX_BYTES:
        die(f"文件 {size/1048576:.1f} MB 超过飞书 30 MB 上限（234006）——压缩、分卷或改用共享盘")
    kind = kind_of(a.file, a.forced)

    opus = None
    if kind == "audio":
        secs = audio_seconds(a.file)          # 先判时长，别白转一遍 75 秒的音频
        if secs > AUDIO_MAX_SEC:
            die(f"单条语音 {secs:.0f}s 超过 60s 上限——切段，或改发文件")
        if os.path.splitext(a.file)[1].lower() != ".opus":
            print("• 非 opus，转码中…")
            opus = to_opus(a.file) if not a.dry_run else a.file.replace(os.path.splitext(a.file)[1], ".opus")
        else:
            opus = a.file

    tok = token(a.dry_run)

    if kind == "image":
        raw = open(a.file, "rb").read()
        data = http("POST", f"{BASE}/im/v1/images", tok,
                    files={"image_type": "message", "image": (os.path.basename(a.file), raw, "application/octet-stream")},
                    dry_run=a.dry_run)
        key = data.get("image_key", "DRY-RUN-IMAGE-KEY")
        msg_content, msg_type = {"image_key": key}, "image"
    else:
        file_type = {"video": "mp4", "audio": "opus"}.get(kind, "stream")
        src = opus or a.file
        name = os.path.basename(src)
        raw = open(src, "rb").read()
        data = http("POST", f"{BASE}/im/v1/files", tok,
                    files={"file_type": file_type, "file_name": name,
                           "file": (name, raw, "application/octet-stream")},
                    dry_run=a.dry_run)
        key = data.get("file_key", "DRY-RUN-FILE-KEY")
        msg_content = {"file_key": key}
        msg_type = "media" if kind in ("video", "audio") else "file"

    if a.upload_only or a.dry_run:
        print(f"ok {kind} 上传{'（dry-run）' if a.dry_run else '成功'}：key={key}")
        return

    content = json.dumps(msg_content, ensure_ascii=False)
    if a.thread or a.reply_to:
        anchor = a.reply_to or latest_in_thread(tok, a.thread)
        data = http("POST", f"{BASE}/im/v1/messages/{anchor}/reply", tok,
                    body={"msg_type": msg_type, "content": content})
        where = f"话题 {a.thread or anchor}"
    else:
        data = http("POST", f"{BASE}/im/v1/messages?receive_id_type=chat_id", tok,
                    body={"receive_id": a.chat_id, "msg_type": msg_type, "content": content})
        where = f"会话 {a.chat_id}"
    print(f"ok 已发送到{where}：message_id={data.get('message_id')} thread_id={data.get('thread_id')}")

    # 回读核对：列表里看到预期 msg_type 才算落地（媒体消息显示 nonsupport 属正常）
    q = urllib.parse.urlencode({"container_id_type": "chat", "container_id": a.chat_id,
                                "sort_type": "ByCreateTimeDesc", "page_size": 3})
    tail = http("GET", f"{BASE}/im/v1/messages?{q}", tok).get("items") or []
    print("回读最近 3 条：" + ", ".join(f"{m.get('msg_type')}/{m.get('message_id','')[-6:]}" for m in tail))


if __name__ == "__main__":
    main()
