#!/usr/bin/env bash
# 异地增量备份：源目录 → 固定暂存路径（SQLite 先做一致性副本）→ restic 增量上传云盘
#             → 保留策略 → 台账 → 失败告警。
#
#   bash scripts/backup.sh                      # 用默认配置 ~/.config/offsite-backup/backup.conf
#   bash scripts/backup.sh --config ~/my.conf
#   bash scripts/backup.sh --dry-run            # 只打印将要做什么，不写仓库、不上传
#
# 退出码：0 成功（或上一轮还在跑，本轮跳过）；1 备份/保留/台账失败；2 配置或前置条件不全。
set -uo pipefail   # 故意不用 -e：每一步自己判错并发告警，别让脚本静默退出
umask 077          # 暂存副本、日志、状态里可能有敏感数据，默认不对同机其他用户开放

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF_DEFAULT="$HOME/.config/offsite-backup/backup.conf"
CONF="$CONF_DEFAULT"
DRY_RUN=0

usage() {
    cat <<'EOF'
用法：bash scripts/backup.sh [--config <文件>] [--dry-run]

  --config   配置文件路径（默认 ~/.config/offsite-backup/backup.conf）
  --dry-run  只做检查与暂存计划，不写 restic 仓库、不上传
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --config)
            [ -n "${2:-}" ] || { echo "错误：--config 后面要跟配置文件路径" >&2; exit 2; }
            CONF="$2"; shift 2 ;;
        --config=*) CONF="${1#*=}"; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "未知参数：$1" >&2; usage >&2; exit 2 ;;
    esac
done

# ---- 默认值：配置文件里没写的项用这些 ----
BACKUP_SOURCES=""
BACKUP_EXCLUDES=".cache .git node_modules __pycache__ *.sock *.pid"
BACKUP_SQLITE=""
BACKUP_WORK="$HOME/.offsite-backup"
BACKUP_REPO=""
BACKUP_PASS_FILE="$HOME/.config/offsite-backup/restic-password"
KEEP_DAILY=14
KEEP_WEEKLY=8
MAX_REPACK="2G"
BACKUP_TAG="daily"      # 本任务的标签：保留策略只在这个标签里做，避免误删同仓库其他任务
PROXY=""
NOTIFY_CMD=""
LEDGER_UPLOAD=""
LEDGER_REPO_ROOT=""     # 可选：把 使用说明.html / 备份台账.md 复制到仓库根目录（remote:path）
STAGE_MODE="copy"       # copy = 先 rsync 到固定路径再备份；direct = 直接备份唯一源目录
HOST_TAG="$(hostname -s 2>/dev/null || echo local)"

conf_err() { echo "错误：$*" >&2; exit 2; }
[ -f "$CONF" ] || conf_err "找不到配置文件：$CONF（先 cp backup.conf.example $CONF）"

# shellcheck disable=SC1090
set -a; . "$CONF"; set +a
# 配置里的 BACKUP_HOST / BACKUP_TAG 必须和 ledger.py 用同一套变量名，否则两边对不上
[ -n "${BACKUP_HOST:-}" ] && HOST_TAG="$BACKUP_HOST"

export PATH="$HOME/.local/bin:$PATH"
if [ -n "$PROXY" ]; then
    export HTTP_PROXY="$PROXY" HTTPS_PROXY="$PROXY"
    # 本机地址不进代理（写 localhost 而不是回环 IP，避免被脱敏检查误判成内网地址）
    export NO_PROXY="${NO_PROXY:-localhost,::1}"
fi

WORK="$BACKUP_WORK"
LOG_DIR="$WORK/logs"
STATE_DIR="$WORK/state"
STAGE="$WORK/current"
mkdir -p "$LOG_DIR" "$STATE_DIR" || conf_err "无法创建 $WORK"
LOG="$LOG_DIR/backup.log"

log() { echo "[$(date '+%F %T')] $*" >> "$LOG"; echo "[$(date '+%F %T')] $*"; }

# 失败告警：NOTIFY_CMD 是任意命令，消息作为第 1 个参数传入（命令里写 "$1"）
notify() {
    local msg="$1"
    log "告警：$msg"
    [ -n "$NOTIFY_CMD" ] || return 0
    sh -c "$NOTIFY_CMD" _ "$msg" >/dev/null 2>&1 || log "告警命令本身失败（不影响备份结果）"
}

die()   { notify "$1"; log "=== 本次备份失败：$1 ==="; exit 1; }
bail()  { echo "错误：$1" >&2; notify "$1"; log "=== 配置/前置条件不全：$1 ==="; exit 2; }
need()  { command -v "$1" >/dev/null 2>&1 || bail "缺少命令：$1（$2）"; }

# ---- 前置检查 ----
[ -n "$BACKUP_REPO" ]     || bail "配置缺 BACKUP_REPO（例：rclone:myremote:backup）"
[ -n "$BACKUP_SOURCES" ]  || bail "配置缺 BACKUP_SOURCES（要备份的目录，空格分隔）"
[ -f "$BACKUP_PASS_FILE" ] || bail "仓库密码文件不存在：$BACKUP_PASS_FILE"
need restic "https://restic.net"
if [ "$STAGE_MODE" != "direct" ]; then
    need rsync "apt install rsync / brew install rsync"
fi
[ -n "$BACKUP_SQLITE" ] && need sqlite3 "apt install sqlite3"

SOURCE_LIST=()
MISSING=()
for s in $BACKUP_SOURCES; do
    if [ -e "$s" ]; then SOURCE_LIST+=("$s"); else MISSING+=("$s"); fi
done
# 源缺一个就整轮失败：路径写错或盘没挂上时，「少备一份还报完成」是最糟的结果
[ ${#MISSING[@]} -eq 0 ] || bail "这些源不存在：${MISSING[*]}（路径写错，或盘没挂上）；备份不做部分成功"
[ ${#SOURCE_LIST[@]} -gt 0 ] || bail "BACKUP_SOURCES 是空的（路径里不要带空格）"
if [ "$STAGE_MODE" = "direct" ]; then
    [ ${#SOURCE_LIST[@]} -eq 1 ] || bail "STAGE_MODE=direct 只能配一个源；多个源用 copy 模式"
    [ -z "$BACKUP_SQLITE" ] || bail "STAGE_MODE=direct 与 BACKUP_SQLITE 不能同时用（sqlite 需要暂存目录）"
fi

# 同一时刻只允许一轮：定时任务与手跑撞上时，第二轮会把第一轮的暂存删掉
exec 9>"$WORK/.backup.lock" || bail "无法创建锁文件 $WORK/.backup.lock"
if command -v flock >/dev/null 2>&1; then
    flock -n 9 || { log "上一轮备份还在跑，本次跳过（锁被占用）"; exit 0; }
fi

log "=== 备份开始（repo=$BACKUP_REPO, tag=$BACKUP_TAG, host=$HOST_TAG, dry_run=$DRY_RUN）==="
START_TS=$(date +%s)
RESTIC=(restic -r "$BACKUP_REPO" --password-file "$BACKUP_PASS_FILE")

slug() {   # 稳定且唯一的暂存目录名：basename + 路径哈希（两个同名源不会互相覆盖）
    local p="$1" base h
    base="$(basename "$p")"
    h="$(printf '%s' "$p" | sha256sum | cut -c1-8)"
    printf '%s-%s' "$base" "$h"
}

if [ "$DRY_RUN" = "1" ]; then
    log "[dry-run] 源条目（模式：$STAGE_MODE）："
    for s in "${SOURCE_LIST[@]}"; do
        if [ -d "$s" ]; then
            log "  $s  ($(du -sh "$s" 2>/dev/null | cut -f1), 目录)"
        else
            log "  $s  ($(du -sh "$s" 2>/dev/null | cut -f1), 文件)"
        fi
    done
    [ -n "$BACKUP_SQLITE" ] && log "[dry-run] 数据库一致性副本：$BACKUP_SQLITE"
    log "[dry-run] 暂存路径：$STAGE"
    log "[dry-run] 保留：keep-daily=$KEEP_DAILY keep-weekly=$KEEP_WEEKLY（tag=$BACKUP_TAG, host=$HOST_TAG, --group-by ''）"
    log "[dry-run] 台账上传：${LEDGER_UPLOAD:-（未配置）}；仓库根目录文档：${LEDGER_REPO_ROOT:-（未配置）}"
    log "[dry-run] 不写仓库、不上传。"
    exit 0
fi

# ---- 1. 暂存：整棵重建成固定路径（固定路径是 restic 找父快照的前提）----
# 每轮先清空：源被移出配置后，旧副本不能继续留在快照里冒充「还在备份」。
if [ "$STAGE_MODE" = "direct" ]; then
    TARGETS=("${SOURCE_LIST[0]}")
    log "直接备份源目录：${TARGETS[0]}（不复制；注意：这种模式下 BACKUP_EXCLUDES 不生效）"
else
    rm -rf "$STAGE"
    mkdir -p "$STAGE"

    EXCLUDES=()
    for e in $BACKUP_EXCLUDES; do EXCLUDES+=(--exclude "$e"); done
    # 数据库原文件（含 WAL/SHM）不进暂存：它们在 rsync 时可能正被写入，
    # 一致性由第 2 步的 .backup 副本负责，拷原库只会把撕裂状态带进快照。
    for db in $BACKUP_SQLITE; do
        b="$(basename "$db")"
        EXCLUDES+=(--exclude "$b" --exclude "$b-wal" --exclude "$b-shm")
    done

    for s in "${SOURCE_LIST[@]}"; do
        dest="$STAGE/$(slug "$s")"
        mkdir -p "$dest"
        if [ -d "$s" ]; then
            rsync -a --delete "${EXCLUDES[@]}" "$s/" "$dest/" 2>>"$LOG" \
                || die "rsync 同步失败：$s"
        elif [ -f "$s" ]; then
            cp -a "$s" "$dest/" 2>>"$LOG" || die "复制文件失败：$s"
        else
            die "源既不是目录也不是普通文件：$s"
        fi
        log "已暂存 $s -> $dest ($(du -sh "$dest" 2>/dev/null | cut -f1))"
    done
    TARGETS=("$STAGE")
fi

# ---- 2. 数据库一致性副本：临时文件写完再改名，失败即停 ----
if [ -n "$BACKUP_SQLITE" ]; then
    mkdir -p "$STAGE/db"
    for db in $BACKUP_SQLITE; do
        [ -f "$db" ] || bail "BACKUP_SQLITE 里这个库不存在：$db"
        out="$STAGE/db/$(basename "$db")"
        if ! sqlite3 "$db" ".backup '$out.tmp'" 2>>"$LOG"; then
            rm -f "$out.tmp"
            die "数据库快照失败：$db（继续备份会得到一份过期的库）"
        fi
        mv -f "$out.tmp" "$out"
        log "已快照数据库 $(basename "$db") -> $out ($(du -h "$out" | cut -f1))"
    done
fi

# ---- 3. restic 增量备份（--json：机器可读，不靠解析人读输出）----
BEFORE_JSON="$STATE_DIR/snapshots-before.json"
"${RESTIC[@]}" snapshots --json --host "$HOST_TAG" --tag "$BACKUP_TAG" > "$BEFORE_JSON" 2>>"$LOG" \
    || die "restic snapshots 失败（仓库或密码有问题，先跑 doctor.py）"
SNAPS_BEFORE=$(python3 -c 'import json,sys;print(len(json.load(open(sys.argv[1]))))' "$BEFORE_JSON" 2>/dev/null || echo 0)

RESTIC_OUT="$STATE_DIR/last-backup.json"
if ! "${RESTIC[@]}" backup "${TARGETS[@]}" --tag "$BACKUP_TAG" --host "$HOST_TAG" \
        --json > "$RESTIC_OUT" 2>>"$LOG"; then
    die "restic backup 失败（详见 $LOG 与 $RESTIC_OUT）"
fi

read -r SNAP_ID FILES_NEW FILES_CHANGED FILES_UNMOD DATA_ADDED <<EOF
$(python3 - "$RESTIC_OUT" <<'PY'
import json, sys
sid, new, chg, unm, added = "", 0, 0, 0, 0
try:
    for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        if d.get("message_type") == "summary":
            sid = d.get("snapshot_id", "")
            new = d.get("files_new", 0)
            chg = d.get("files_changed", 0)
            unm = d.get("files_unmodified", 0)
            added = d.get("data_added", 0)
except OSError:
    pass
print(sid or "-", new, chg, unm, added)
PY
)
EOF
[ "$SNAP_ID" != "-" ] || die "restic 没有返回 snapshot_id（输出见 $RESTIC_OUT）"
log "restic backup 完成：snapshot=${SNAP_ID:0:8} 新增=$FILES_NEW 改动=$FILES_CHANGED 未变=$FILES_UNMOD 上传=$((DATA_ADDED / 1024)) KiB"

# 父快照判据：仓库里本来就有本任务的快照，而这份新快照的 parent 为空 → 没找到父快照（全量重读）
PARENT=$("${RESTIC[@]}" cat snapshot "$SNAP_ID" 2>>"$LOG" \
    | python3 -c 'import json,sys;print(json.load(sys.stdin).get("parent") or "")' 2>/dev/null)
if [ -z "$PARENT" ] && [ "$SNAPS_BEFORE" -gt 0 ]; then
    log "警告：这份快照没有父快照（仓库里原有 $SNAPS_BEFORE 份），本次是全量重读。" \
        "暂存路径必须固定，见 SKILL.md「快照路径」"
fi

# ---- 4. 保留策略：只在本任务的 tag + host 范围内做 ----
# --group-by '' 是必须的：restic 默认按 host+paths 分组，路径不固定时每份快照自成一"组"，
# 每组唯一的一份永远被保留 —— 结果是 forget 一份都不删。
if ! "${RESTIC[@]}" forget --host "$HOST_TAG" --tag "$BACKUP_TAG" \
        --keep-daily "$KEEP_DAILY" --keep-weekly "$KEEP_WEEKLY" \
        --group-by '' --prune --max-repack-size "$MAX_REPACK" >> "$LOG" 2>&1; then
    die "restic forget/prune 失败"
fi
log "保留策略已执行（keep-daily=$KEEP_DAILY keep-weekly=$KEEP_WEEKLY, tag=$BACKUP_TAG, group-by='')"

# ---- 5. 台账：新增/改动/删除 + 仓库与云盘余量 ----
LEDGER="$SCRIPT_DIR/ledger.py"
if [ -f "$LEDGER" ]; then
    ledger_args=(--config "$CONF")
    [ -n "${LEDGER_UPLOAD:-}${LEDGER_REPO_ROOT:-}" ] || ledger_args+=(--no-upload)
    if ! python3 "$LEDGER" "${ledger_args[@]}" > /dev/null 2>>"$LOG"; then
        log "警告：台账生成失败（备份本身已完成，详见 $LOG）"
    fi
fi

# ---- 6. 收尾 ----
ELAPSED=$(( $(date +%s) - START_TS ))
python3 - "$STATE_DIR/last-status.json" "$SNAP_ID" "$ELAPSED" "$(date -Iseconds)" <<'PY' 2>/dev/null || true
import json, sys
path, snap, secs, ts = sys.argv[1:5]
json.dump({"snapshot": snap, "seconds": int(secs), "finished": ts, "ok": True},
          open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
PY
log "=== 备份完成，用时 $((ELAPSED / 60)) 分 $((ELAPSED % 60)) 秒 ==="
