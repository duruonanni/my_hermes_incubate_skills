#!/usr/bin/env bash
# NOTIFY_CMD 用的 webhook 发送器：把告警消息 JSON 编码后 POST 出去（不用手拼 JSON 引号）。
#
#   NOTIFY_CMD='bash ~/restic-offsite-backup/scripts/notify-webhook.sh https://example.com/hook "$1"'
#
# 第 1 个参数是 webhook 地址，第 2 个是消息本体（由 backup.sh 传进来）。
set -uo pipefail
url="${1:-}"
msg="${2:-}"
if [ -z "$url" ]; then
    echo "用法：notify-webhook.sh <url> <message>" >&2
    exit 2
fi

python3 - "$url" "$msg" <<'PY'
import json
import sys
import urllib.error
import urllib.request

url, msg = sys.argv[1], sys.argv[2]
body = json.dumps({"text": msg}).encode("utf-8")
req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
try:
    with urllib.request.urlopen(req, timeout=15) as r:
        sys.exit(0 if r.status < 400 else 1)
except urllib.error.HTTPError as e:
    print(f"webhook HTTP {e.code}", file=sys.stderr)
    sys.exit(1)
except Exception as e:  # noqa: BLE001
    print(f"webhook 发送失败：{e}", file=sys.stderr)
    sys.exit(1)
PY
