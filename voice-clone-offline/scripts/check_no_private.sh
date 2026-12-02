#!/usr/bin/env bash
# 发布前跑一遍：任何一条命中就不许 push。
set -uo pipefail
DIR="${1:-.}"
fail=0
check() {  # $1 描述, $2 命令
  if eval "$2" >/dev/null 2>&1; then echo "FAIL  $1"; fail=1; else echo "ok    $1"; fi
}
check "无真实密钥 (sk-/ws-/AKIA/ghp_)"      "grep -rInE '(sk-[A-Za-z0-9]{16,}|ws-[A-Za-z0-9]{10,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,})' \"$DIR\" --exclude=check_no_private.sh"
check "无绝对家目录路径"                     "grep -rIn '/home/[a-z]\+\|/Users/[A-Za-z]\+' \"$DIR\" --exclude=check_no_private.sh"
check "无内网 IP"                            "grep -rInE '\\b(10|127|192\\.168|172\\.(1[6-9]|2[0-9]|3[01]))(\\.[0-9]{1,3}){2,3}\\b' \"$DIR\""
check "无 SSH 凭据"                          "grep -rInE 'root@|ssh -p [0-9]{2,}' \"$DIR\" --exclude=check_no_private.sh"

# 个人标识清单不要写进仓库（写进去等于把要防的东西一起发布了）。
# 依次找：$DIR/.private-words → ~/.private-words → PRIVATE_WORDS 环境变量。
# 音色/人名的具体词表由使用者自己维护，包内不出现任何真实姓名。
WORDS_FILE="$DIR/.private-words"
[ -f "$WORDS_FILE" ] || WORDS_FILE="$HOME/.private-words"
WORDS="${PRIVATE_WORDS:-}"
if [ -f "$WORDS_FILE" ]; then
    extra="$(grep -vE '^\s*(#|$)' "$WORDS_FILE" | paste -sd'|' -)"
    WORDS="${WORDS:+$WORDS|}$extra"
fi
if [ -n "$WORDS" ]; then
    check "无个人标识残留（PRIVATE_WORDS）"   "grep -rInE '($WORDS)' \"$DIR\" --exclude=check_no_private.sh --exclude=.private-words"
else
    echo "skip  个人标识检查（没有词表：\$DIR/.private-words、~/.private-words、PRIVATE_WORDS 都没有）"
fi
check "Duruo 只出现在作者/版权行"             "grep -rIn 'Duruo' \"$DIR\" | grep -vE '(LICENSE|SKILL\\.md:[0-9]+:author)'"
check "无真实录音文件"                       "find \"$DIR\" -type f \\( -name '*.wav' -o -name '*.m4a' \\) -size +2M | grep -v assets/"
[ "$fail" = 0 ] && echo "PASS  可以发布" || echo "有 FAIL，先清理"
exit "$fail"
