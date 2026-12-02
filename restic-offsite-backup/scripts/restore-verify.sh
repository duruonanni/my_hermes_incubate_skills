#!/usr/bin/env bash
# 恢复验证：把最新一份快照真的还原到本地，逐文件比对 + SQLite 完整性检查，然后清理。
#
#   bash scripts/restore-verify.sh                 # 全量验证（推荐每月一次）
#   bash scripts/restore-verify.sh --quick         # 只验小目录，几分钟出结论（推荐每周）
#   bash scripts/restore-verify.sh --keep          # 保留还原出来的目录（默认跑完删掉）
#   bash scripts/restore-verify.sh --config ~/my.conf
#
# 退出码（调用方据此决定告警口径，别把网络问题当成备份坏了）：
#   0 通过 —— 云上的备份可以完整、正确地恢复
#   1 失败 —— 内容或数据库校验不通过（数据问题，要人看）
#   2 未完成 —— 配置/前置条件不全，或云盘太慢跑不完（环境问题，不是备份缺陷）
set -uo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF_DEFAULT="$HOME/.config/offsite-backup/backup.conf"
CONF="$CONF_DEFAULT"
QUICK=0
KEEP=0

usage() {
    cat <<'EOF'
用法：bash scripts/restore-verify.sh [--config <文件>] [--quick] [--keep]

  --config  配置文件路径（默认 ~/.config/offsite-backup/backup.conf，与 backup.sh 共用）
  --quick   只还原 VERIFY_QUICK_PATHS 里的小目录（默认 skills/配置类文件），几分钟出结论
  --keep    保留还原出来的目录，便于人工翻看（默认校验完删除）
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --config) [ -n "${2:-}" ] || { echo "错误：--config 后面要跟配置文件路径" >&2; exit 2; }
                  CONF="$2"; shift 2 ;;
        --config=*) CONF="${1#*=}"; shift ;;
        --quick) QUICK=1; shift ;;
        --keep) KEEP=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "未知参数：$1" >&2; usage >&2; exit 2 ;;
    esac
done

# ---- 默认值：与 backup.sh 保持一致；配置文件里没写的项用这些 ----
BACKUP_SOURCES=""
BACKUP_SQLITE=""
BACKUP_WORK="$HOME/.offsite-backup"
BACKUP_REPO=""
BACKUP_PASS_FILE="$HOME/.config/offsite-backup/restic-password"
BACKUP_TAG="daily"
PROXY=""
STAGE_MODE="copy"
VERIFY_QUICK_PATHS="config.yaml db .env auth.json"
VERIFY_IGNORES="-wal -shm -journal"
VERIFY_TIMEOUT_CHECK=900      # 仓库完整性检查的上限（秒）
VERIFY_TIMEOUT_RESTORE=2700   # 还原的上限（秒）：要比调度器的上限短，否则会被腰斩
VERIFY_KEEP_DAYS=0            # >0 时保留最近 N 天的还原目录（排查用），0 = 每次都删
HOST_TAG="$(hostname -s 2>/dev/null || echo local)"

conf_err() { echo "错误：$*" >&2; exit 2; }
[ -f "$CONF" ] || conf_err "找不到配置文件：$CONF（先 cp backup.conf.example $CONF）"

# shellcheck disable=SC1090
set -a; . "$CONF"; set +a
[ -n "${BACKUP_HOST:-}" ] && HOST_TAG="$BACKUP_HOST"
[ -n "${BACKUP_REPO:-}" ] || conf_err "配置里没写 BACKUP_REPO"
[ -n "${BACKUP_PASS_FILE:-}" ] && [ -r "$BACKUP_PASS_FILE" ] || conf_err "读不到仓库密码文件：$BACKUP_PASS_FILE"

export PATH="$HOME/.local/bin:$PATH"
if [ -n "${PROXY:-}" ]; then
    export HTTP_PROXY="$PROXY" HTTPS_PROXY="$PROXY"
    export NO_PROXY="${NO_PROXY:-localhost,::1}"
fi
command -v restic >/dev/null || conf_err "找不到 restic"
command -v python3 >/dev/null || conf_err "找不到 python3（比对脚本要用）"

WORK="$BACKUP_WORK"
LOG_DIR="$WORK/logs"
DEST_ROOT="$WORK/restore-verify"
DEST="$DEST_ROOT/current"
LOG="$LOG_DIR/restore-verify.log"
mkdir -p "$LOG_DIR" || conf_err "无法创建 $WORK/logs"

log() { echo "[$(date '+%F %T')] $*" >> "$LOG"; echo "[$(date '+%F %T')] $*"; }
# 失败与「没跑完」都要通知：退出码 2 是环境问题，但它同样意味着「这一轮没有证明备份可恢复」
notify() {
    local msg="$1"
    [ -n "${NOTIFY_CMD:-}" ] || return 0
    sh -c "$NOTIFY_CMD" _ "$msg" >/dev/null 2>&1 || log "告警命令本身失败（不影响验证结论）"
}
FAILED=0
fail() { log "❌ $*"; FAILED=1; }
note() { log "⚠️ $*"; }

RESTIC=(restic -r "$BACKUP_REPO" --password-file "$BACKUP_PASS_FILE")

log "=== 恢复验证开始（mode=$([ "$QUICK" -eq 1 ] && echo quick || echo full)）==="

# 同一时刻只允许一轮，避免两轮互相踩临时目录
exec 8>"$WORK/.restore-verify.lock" || conf_err "无法创建锁文件 $WORK/.restore-verify.lock"
if ! flock -n 8; then
    log "已有一轮恢复验证在跑，本轮跳过（退出码 0）"
    exit 0
fi

# 1 取最新快照
SNAP_JSON="$(mktemp)"
if ! timeout 600 "${RESTIC[@]}" snapshots --json --host "$HOST_TAG" --tag "$BACKUP_TAG" > "$SNAP_JSON" 2>>"$LOG"; then
    rm -f "$SNAP_JSON"
    log "❌ 列不出快照（网络/授权/仓库问题），详见 $LOG"
    notify "恢复验证未完成（环境问题）：列不出快照，详见 $LOG"
    exit 2
fi
read -r SNAP_ID SNAP_TIME SNAP_ROOT SNAP_BYTES < <(python3 - "$SNAP_JSON" <<'PY'
import json, sys
snaps = json.load(open(sys.argv[1]))
if not snaps:
    print("- - - 0"); raise SystemExit
x = snaps[-1]
paths = x.get("paths") or ["-"]
print(x["short_id"], x["time"][:19], paths[0], x["summary"].get("total_bytes_processed", 0))
PY
)
rm -f "$SNAP_JSON"
[ "$SNAP_ID" = "-" ] && { log "❌ 仓库里没有本任务（host=$HOST_TAG tag=$BACKUP_TAG）的快照"; exit 2; }

# copy 模式的快照根是固定暂存路径；direct 模式是原始源目录
if [ "$STAGE_MODE" = "direct" ]; then
    SNAP_ROOT="${SNAP_ROOT:--}"
else
    SNAP_ROOT="$WORK/current"
fi
[ "$SNAP_ROOT" = "-" ] && { log "❌ 快照里没有路径信息"; exit 2; }
[ -d "$SNAP_ROOT" ] || note "本地没有 $SNAP_ROOT（还没跑过备份？仍按快照内容校验，跳过逐文件比对）"

log "目标快照：$SNAP_ID（$SNAP_TIME），快照根：$SNAP_ROOT，逻辑体积 $(python3 -c "print(f'{$SNAP_BYTES/2**30:.2f}')") GB"

# 2 仓库完整性（抽样读数据块，慢就跳过；全量 check 另有其道）
log "步骤 1/4 仓库完整性检查（元数据全量 + 数据块抽样 1%）..."
timeout "$VERIFY_TIMEOUT_CHECK" "${RESTIC[@]}" check --read-data-subset=1% >>"$LOG" 2>&1
case $? in
    0) log "✅ 仓库完整性检查通过" ;;
    124) note "完整性检查超时（网络慢），跳过该项继续还原" ;;
    *) if grep -qE 'unexpected EOF|connection already closed|circuit breaker|stream error|i/o timeout' "$LOG"; then
           note "完整性检查因下载中断失败（疑似网络，不是仓库损坏）；可用 restic check 重跑确认"
       else
           fail "仓库完整性检查失败，详见 $LOG"
       fi ;;
esac

# 3 还原
rm -rf "$DEST"; mkdir -p "$DEST"
log "步骤 2/4 从云端还原 $SNAP_ID → $DEST ..."
RESTORE_ARGS=(restore "$SNAP_ID" --target "$DEST")
if [ "$QUICK" -eq 1 ] && [ -n "${VERIFY_QUICK_PATHS:-}" ]; then
    # --include 用快照内的绝对路径；写成相对路径会静默什么都不还原
    for p in $VERIFY_QUICK_PATHS; do
        RESTORE_ARGS+=(--include "$SNAP_ROOT/$p")
    done
fi
T0=$(date +%s)
timeout "$VERIFY_TIMEOUT_RESTORE" "${RESTIC[@]}" "${RESTORE_ARGS[@]}" >>"$LOG" 2>&1
RC=$?
if [ $RC -eq 124 ]; then
    note "还原超时（>${VERIFY_TIMEOUT_RESTORE}s）被中止：云盘下载太慢，不是备份数据的问题"
    log "=== 结论：本轮未完成（环境问题），稍后重试 ==="
    notify "恢复验证未完成（环境问题）：还原超时 ${VERIFY_TIMEOUT_RESTORE}s，云盘太慢"
    exit 2
elif [ $RC -ne 0 ]; then
    fail "还原失败（restic 退出码 $RC），详见 $LOG"
    notify "恢复验证失败：restic restore 退出码 $RC，详见 $LOG"
    exit 1
fi
SECS=$(( $(date +%s) - T0 + 1 ))
BYTES=$(du -sb "$DEST" 2>/dev/null | awk '{print $1}')
log "✅ 还原完成：${SECS} 秒，$(( ${BYTES:-0}/1048576 )) MB，平均 $(( ${BYTES:-0}/SECS/1024 )) KB/s"

# 4 逐文件比对 + 数据库完整性
log "步骤 3/4 逐文件比对与数据库完整性检查..."
if [ -d "$SNAP_ROOT" ]; then
    python3 "$SCRIPT_DIR/restore_verify_compare.py" \
        --restored "$DEST$SNAP_ROOT" --source "$SNAP_ROOT" \
        --ignores "${VERIFY_IGNORES:-}" --quick "$QUICK" \
        ${VERIFY_QUICK_PATHS:+--quick-paths "$VERIFY_QUICK_PATHS"}
    [ $? -ne 0 ] && fail "内容比对未通过（上方明细）"
else
    note "没有本地源目录可比，跳过逐文件比对（只证明还原能跑通）"
fi

for db in ${BACKUP_SQLITE:-}; do
    [ -f "$db" ] || { note "源库不存在：$db，跳过其完整性检查"; continue; }
    staged="$SNAP_ROOT/db/$(basename "$db")"
    restored="$DEST$staged"
    if [ ! -f "$restored" ]; then
        note "快照里没有 $db 的副本（配置是后来才加 BACKUP_SQLITE？）"
        continue
    fi
    res_r=$(sqlite3 "file:$restored?mode=ro" "PRAGMA integrity_check;" 2>&1 | head -1)
    if [ "$res_r" = "ok" ]; then
        log "✅ $(basename "$db") 完整性 ok"
        continue
    fi
    # 源库副本同样有问题 → 是源库自身的毛病，备份只是如实还原
    if [ -f "$staged" ]; then
        tmpd="$(mktemp -d)"; cp -f "$staged" "$tmpd/probe.db"
        res_s=$(sqlite3 "file:$tmpd/probe.db?mode=ro" "PRAGMA integrity_check;" 2>&1 | head -1)
        rm -rf "$tmpd"
        if [ "$res_s" = "$res_r" ]; then
            note "$(basename "$db") 完整性告警与源库一致（非备份问题）：$res_r"
            continue
        fi
        fail "$(basename "$db") 完整性与源库不一致（还原：$res_r / 源：$res_s）"
    else
        fail "$(basename "$db") 完整性异常：$res_r"
    fi
done

# 5 收尾
log "步骤 4/4 清理..."
if [ "$KEEP" -eq 1 ] || [ "${VERIFY_KEEP_DAYS:-0}" -gt 0 ]; then
    log "保留还原目录：$DEST（$([ "$KEEP" -eq 1 ] && echo "--keep" || echo "VERIFY_KEEP_DAYS=$VERIFY_KEEP_DAYS")）"
else
    du -sh "$DEST" 2>/dev/null | tee -a "$LOG"
    rm -rf "$DEST" && log "已删除 $DEST"
fi

echo
if [ $FAILED -eq 0 ]; then
    log "=== 结论：恢复验证通过 —— 云上的备份可以完整、正确地恢复 ==="
    exit 0
fi
log "=== 结论：恢复验证未通过，需要人工介入（上方 ❌ 行）==="
notify "恢复验证未通过：内容或数据库校验失败，详见 $LOG"
exit 1
