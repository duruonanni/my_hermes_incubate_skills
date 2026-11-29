#!/usr/bin/env python3
"""发飞书消息前的环境体检：凭据、token、ffmpeg、体积上限。

  python3 scripts/doctor.py                 # 读环境变量
  python3 scripts/doctor.py --env .env      # 读指定 env 文件
退出码 1 = 有硬缺口（Python <3.9 / 缺凭据 / token 取不到）。ffmpeg 只在发语音时需要，缺了只警告。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

BASE = (os.environ.get("FEISHU_BASE_URL") or "https://open.feishu.cn/open-apis").rstrip("/")
problems: list[str] = []


def load_env(path: str | None):
    if not path:
        return
    if not os.path.isfile(path):
        problems.append(f"env 文件不存在：{path}")
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--env")
    ap.add_argument("--fix", action="store_true", help="缺 ffmpeg 时打印安装命令（不会自动装）")
    a = ap.parse_args()
    load_env(a.env)

    print(f"ok   Python   {sys.version.split()[0]}")
    if sys.version_info < (3, 9):
        problems.append("Python 需要 ≥3.9")

    app_id, secret = os.environ.get("FEISHU_APP_ID"), os.environ.get("FEISHU_APP_SECRET")
    if app_id and secret:
        print(f"ok   凭据     app_id={app_id[:6]}… / secret 已设置")
        print(f"ok   接口     {BASE}")
    else:
        problems.append("缺 FEISHU_APP_ID / FEISHU_APP_SECRET（环境变量或 --env 文件里）")

    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool):
            print(f"ok   {tool:8} {shutil.which(tool)}")
        else:
            print(f"warn {tool:8} 不在 PATH（只有发语音/读时长时才需要）")
            if a.fix:
                print("     安装：apt install ffmpeg（需要管理员权限）或 brew install ffmpeg")

    if app_id and secret:
        try:
            req = urllib.request.Request(
                f"{BASE}/auth/v3/tenant_access_token/internal",
                data=json.dumps({"app_id": app_id, "app_secret": secret}).encode(),
                headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read())
            if data.get("code") == 0:
                print(f"ok   token    取到（有效期约 {data.get('expire', 0)} 秒）")
            else:
                problems.append(f"token 取不到：code={data.get('code')} msg={data.get('msg')}")
        except urllib.error.HTTPError as e:
            problems.append(f"token 请求 HTTP {e.code}：{e.read().decode('utf-8','replace')[:160]}")
        except Exception as e:  # noqa: BLE001
            problems.append(f"token 请求失败：{e}")

    print("\n已知硬限制（脚本已内置拦截）：")
    for line in ("图片 ≤10 MB；文件 ≤30 MB（超了 234006）",
                 "语音 file_name 必须 .opus、file_type=opus；msg_type 用 audio 不是 media",
                 "IM 不限制语音时长（实测 74.6s 可发）：60 秒只是脚本 UX 默认值（--max-audio-sec）",
                 "receive_id_type 不接受 thread_id（99992402）→ 话题内只能 reply + reply_in_thread",
                 "群话题读消息要 im:message.group_msg；自建应用常拿不到（230027）"):
        print("  •", line)

    if problems:
        print("\n结论：还差 %d 项" % len(problems))
        for p in problems:
            print("  -", p)
        raise SystemExit(1)
    print("\n结论：环境就绪")


if __name__ == "__main__":
    main()
