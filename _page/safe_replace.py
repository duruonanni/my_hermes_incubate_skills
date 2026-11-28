#!/usr/bin/env python3
"""带断言的替换：改代码/文档时，别用裸 replace（匹配不上会静默无操作）。

    python3 scripts/safe_replace.py 文件 旧串 新串            # 必须恰好命中 1 次
    python3 scripts/safe_replace.py 文件 旧串 新串 --count 3  # 必须恰好命中 3 次
    python3 scripts/safe_replace.py 文件 旧串 新串 --count 0  # 只校验"旧串已归零"，不写文件
    python3 scripts/safe_replace.py 文件 旧串 '' --dry-run    # 只看命中数

为什么要有它：实测两次「声称改了、实际没改」，都是替换串与文件里的原文不逐字一致，
replace() 什么都没做但也没报错，而结论已经写进了交付说明。
判据固定三条：命中数对得上 → 写盘 → 读回再数一次。
"""
import argparse
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("old")
    ap.add_argument("new")
    ap.add_argument("--count", type=int, default=1, help="期望命中次数，默认 1")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    try:
        text = open(a.path, encoding="utf-8").read()
    except OSError as e:
        sys.exit(f"读不到文件：{e}")

    hits = text.count(a.old)
    if a.count == 0:
        if hits == 0:
            print(f"ok   旧串已归零：{a.path}")
            return 0
        print(f"FAIL 仍残留 {hits} 处旧串：{a.path}")
        return 1

    if hits != a.count:
        print(f"FAIL 命中 {hits} 次，期望 {a.count} 次 —— 替换串与原文不一致，未写任何东西")
        print(f"     旧串前 80 字：{a.old[:80]!r}")
        return 1

    if a.dry_run:
        print(f"dry-run 命中 {hits} 次（未写盘）")
        return 0

    new_text = text.replace(a.old, a.new)
    with open(a.path, "w", encoding="utf-8") as f:
        f.write(new_text)

    back = open(a.path, encoding="utf-8").read()
    left = back.count(a.old)
    if left:
        print(f"FAIL 写盘后仍有 {left} 处旧串（可能被其它规则覆盖），请人工检查")
        return 1
    print(f"ok   {a.path}：命中 {hits} 次 → 已替换，读回旧串归零")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
