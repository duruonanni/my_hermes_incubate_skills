#!/usr/bin/env bash
# 一条命令验完这个仓库里所有 Skill。本地 pre-commit 与 GitHub Actions 跑的是同一份。
#   bash scripts/verify.sh
# 退出码 1 = 有项没通过，不许交付。
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fail=0

note() { printf '\n\033[1m== %s ==\033[0m\n' "$1"; }
bad()  { printf '  \033[31mFAIL\033[0m %s\n' "$1"; fail=1; }

note "1/4 语法：所有 Python / Shell"
while IFS= read -r f; do
  python3 -c "import ast,sys; ast.parse(open(sys.argv[1],encoding='utf-8').read())" "$f" \
    || bad "python 语法：${f#$ROOT/}"
done < <(find "$ROOT" -name '*.py' -not -path '*/.git/*' -not -path '*/node_modules/*')
while IFS= read -r f; do
  bash -n "$f" || bad "shell 语法：${f#$ROOT/}"
done < <(find "$ROOT" -name '*.sh' -not -path '*/.git/*')
echo "  （无输出即通过）"

note "2/4 生成物与源一致：page.json → *.html"
for d in "$ROOT"/*/; do
  [ -f "$d/page.json" ] || continue
  name="$(basename "$d")"
  tmp="$(mktemp)"
  if ! (cd "$d" && python3 "$ROOT/_page/build.py" page.json --out "$tmp" >/dev/null 2>&1); then
    bad "$name：page.json 渲染失败"; rm -f "$tmp"; continue
  fi
  if ! diff -q <(sed 's/[[:space:]]*$//' "$tmp") <(sed 's/[[:space:]]*$//' "$d/$name.html") >/dev/null; then
    bad "$name：$name.html 与 page.json 不一致（改了 JSON 没重新生成）"
  else
    echo "  ok   $name/$name.html 与 page.json 一致"
  fi
  rm -f "$tmp"
done

note "3/4 机械自检 + 脱敏"
for d in "$ROOT"/*/; do
  [ -f "$d/SKILL.md" ] || continue
  name="$(basename "$d")"
  python3 "$ROOT/_page/preflight.py" "$d" || bad "$name：preflight 未过"
  if [ -f "$d/scripts/check_no_private.sh" ]; then
    bash "$d/scripts/check_no_private.sh" "$d" >/dev/null || bad "$name：脱敏检查未过"
    echo "  ok   $name 脱敏检查 PASS"
  fi
done

note "4/4 仓库级：无残留临时文件"
if find "$ROOT" -name '*.part' -o -name '*.orig' -o -name '*.rej' | grep -q .; then
  bad "仓库里有 .part/.orig/.rej 残留"
else
  echo "  ok   无残留"
fi

echo
if [ "$fail" -ne 0 ]; then
  echo "结论：未通过，禁止交付 / 禁止 commit"
  exit 1
fi
echo "结论：全部通过"
