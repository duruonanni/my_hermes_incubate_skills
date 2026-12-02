#!/usr/bin/env bash
# 安装：检查前置命令 → 生成配置与仓库密码 → 生成 systemd 用户单元 → 体检。
#
#   bash install.sh                  # 全套（不启用定时器）
#   bash install.sh --enable-timer   # 顺手启用每日 03:00 的定时器
#   bash install.sh --no-units       # 只建配置和密码文件，不碰 systemd
#
# 不需要 root：全部装在用户目录下，systemd 用 --user。
set -uo pipefail
umask 077     # 配置与密码文件只给本人读

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF_DIR="$HOME/.config/offsite-backup"
CONF="$CONF_DIR/backup.conf"
PASS="$CONF_DIR/restic-password"
UNIT_DIR="$HOME/.config/systemd/user"
MAKE_UNITS=1
ENABLE_TIMER=0
FORCE_UNITS=0

for arg in "$@"; do
    case "$arg" in
        --no-units) MAKE_UNITS=0 ;;
        --enable-timer) ENABLE_TIMER=1 ;;
        --force-units) FORCE_UNITS=1 ;;
        -h|--help)
            echo "用法：bash install.sh [--no-units] [--enable-timer] [--force-units]"
            echo "  --no-units      只建配置与密码文件，不生成 systemd 单元"
            echo "  --enable-timer  生成单元后 systemctl --user enable --now offsite-backup.timer"
            echo "  --force-units   覆盖已存在的单元（会先备份成 .bak-时间戳）；默认不覆盖"
            exit 0 ;;
        *) echo "未知参数：$arg" >&2; exit 2 ;;
    esac
done

say() { printf '%s\n' "$*"; }
die() { printf '错误：%s\n' "$1" >&2; exit 1; }

# ---- 1. 前置命令：先查，别等跑起来才发现 ----
missing=0
for t in bash rsync restic rclone python3; do
    if command -v "$t" >/dev/null 2>&1; then
        say "ok   $t  $(command -v "$t")"
    else
        say "缺   $t"
        missing=1
    fi
done
if [ "$missing" = 1 ]; then
    say ""
    say "先装缺的命令（不需要 root 的可以用官方单文件版）："
    say "  restic  https://restic.net   → 解压后放到 ~/.local/bin"
    say "  rclone  https://rclone.org   → 同上（推荐官方单文件版；Debian 13 仓库里是 1.60.1，iCloud 要 ≥1.69）"
    say "  rsync   apt install rsync（需管理员权限）"
    exit 1
fi
command -v sqlite3 >/dev/null 2>&1 || say "提示：没装 sqlite3，只有需要备份 .db 时才必须装"
command -v flock  >/dev/null 2>&1 || say "提示：没装 flock（util-linux），备份脚本会失去「同一时刻只跑一轮」的保护"

# ---- 2. 配置 ----
mkdir -p "$CONF_DIR" || die "无法创建 $CONF_DIR"
if [ -f "$CONF" ]; then
    say "ok   配置已存在，不覆盖：$CONF"
else
    cp "$SCRIPT_DIR/backup.conf.example" "$CONF" || die "复制配置模板失败"
    chmod 600 "$CONF"
    say "ok   已生成配置：$CONF（必须改 BACKUP_SOURCES 与 BACKUP_REPO）"
fi

if [ -f "$PASS" ]; then
    say "ok   仓库密码已存在：$PASS"
else
    tmp="$PASS.tmp"
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -base64 32 | tr -d '\n' > "$tmp"
    else
        python3 -c 'import secrets;print(secrets.token_urlsafe(32))' > "$tmp"
    fi
    if [ ! -s "$tmp" ]; then
        rm -f "$tmp"
        die "生成仓库密码失败（$PASS 没写入）；装好 openssl 或 python3 后重跑"
    fi
    mv -f "$tmp" "$PASS"
    chmod 600 "$PASS"
    say "ok   已生成仓库密码：$PASS"
    say "     这份密码丢了，备份就永久打不开 —— 另存一份到密码管理器"
fi

# ---- 3. systemd 用户单元 ----
if [ "$MAKE_UNITS" = 1 ]; then
    if command -v systemctl >/dev/null 2>&1; then
        mkdir -p "$UNIT_DIR"
        for u in offsite-backup.service offsite-backup.timer \
                 offsite-restore-verify.service offsite-restore-verify.timer; do
            src="$SCRIPT_DIR/templates/$u"
            [ -f "$src" ] || die "缺少模板：$src"
            if [ -f "$UNIT_DIR/$u" ] && [ "$FORCE_UNITS" = 0 ]; then
                say "ok   $UNIT_DIR/$u 已存在，不覆盖（你改过的超时/时间会保留；要重装加 --force-units）"
                continue
            fi
            if [ -f "$UNIT_DIR/$u" ]; then
                cp -a "$UNIT_DIR/$u" "$UNIT_DIR/$u.bak-$(date +%Y%m%d-%H%M%S)"
                say "ok   已备份旧单元：$UNIT_DIR/$u.bak-*"
            fi
            sed -e "s|__SCRIPT__|$SCRIPT_DIR/scripts/backup.sh|g" \
                -e "s|__VERIFY_SCRIPT__|$SCRIPT_DIR/scripts/restore-verify.sh|g" \
                -e "s|__CONF__|$CONF|g" "$src" > "$UNIT_DIR/$u.tmp" || die "写单元失败：$u"
            mv -f "$UNIT_DIR/$u.tmp" "$UNIT_DIR/$u"
            say "ok   已生成 $UNIT_DIR/$u"
        done
        if systemctl --user daemon-reload 2>/dev/null; then say "ok   systemd --user 已重载"; fi
        say "     启用每日备份：systemctl --user enable --now offsite-backup.timer"
        say "     立即跑一次：  systemctl --user start offsite-backup.service"
        if [ "$ENABLE_TIMER" = 1 ]; then
            systemctl --user enable --now offsite-backup.timer \
                && say "ok   定时器已启用" || say "警告：定时器启用失败（在没有 systemd 会话的环境里会这样）"
        fi
    else
        say "提示：没有 systemctl，跳过定时器；用 cron 跑 scripts/backup.sh 也行"
    fi
fi

# ---- 4. 体检（新装的机器缺配置是预期结果，退出码 1 表示还有事要做）----
say ""
say "== 体检 =="
python3 "$SCRIPT_DIR/scripts/doctor.py" --config "$CONF" --fix
rc=$?
say ""
say "下一步："
say "  1) 改 $CONF（BACKUP_SOURCES / BACKUP_REPO）"
say "  2) 建 remote：rclone config（名字与 BACKUP_REPO 里的一致）"
say "  3) 只做一次：restic -r \"<BACKUP_REPO>\" --password-file \"$PASS\" init（密码就用这份文件）"
say "  4) 复检：python3 scripts/doctor.py --config $CONF"
say "  5) 手动跑一次：bash scripts/backup.sh --dry-run，再去掉 --dry-run 真跑"
if [ "$rc" -ne 0 ]; then
    say ""
    say "安装完成，但体检还有缺口（见上面「还差 N 项」）—— 刚装的机器这是预期的，配置还没填。"
    exit 1
fi
exit 0
