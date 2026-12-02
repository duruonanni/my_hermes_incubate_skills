#!/usr/bin/env python3
"""把 restic 还原出来的目录与本地源目录逐文件比对（大小 + SHA256）。

被 scripts/restore-verify.sh 调用，也可单独用：

    python3 scripts/restore_verify_compare.py --restored /tmp/r/current --source ~/.offsite-backup/current

退出码：0 一致（允许源里已删、快照里还留着的“多余文件”，只提示）；
        1 有缺失/大小不一致/内容不一致（真问题）。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys


def walk(root: str, ignores: tuple[str, ...]) -> dict[str, tuple[int, str]]:
    out: dict[str, tuple[int, str]] = {}
    for base, _dirs, files in os.walk(root):
        for name in files:
            if name.endswith(ignores):
                continue
            full = os.path.join(base, name)
            if os.path.islink(full):
                continue
            try:
                st = os.stat(full)
            except OSError:
                continue
            out[os.path.relpath(full, root)] = (st.st_size, full)
    return out


def sha256(path: str, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            b = fh.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--restored", required=True)
    ap.add_argument("--source", required=True)
    ap.add_argument("--ignores", default="",
                    help="按后缀忽略，空格分隔，例如 '-wal -shm -journal'")
    ap.add_argument("--quick", type=int, default=0, help="1 = 只比对 --quick-paths 列出的顶层条目")
    ap.add_argument("--quick-paths", default="", help="quick 模式下要比的顶层路径，空格分隔")
    a = ap.parse_args()

    ignores = tuple(x for x in a.ignores.split() if x)
    fails = 0

    def ok(msg: str) -> None:
        print(f"✅ {msg}")

    def bad(msg: str) -> None:
        nonlocal fails
        fails += 1
        print(f"❌ {msg}")

    def warn(msg: str) -> None:
        print(f"⚠️  {msg}")

    if not os.path.isdir(a.restored):
        bad(f"还原目录不存在：{a.restored}")
        return 1
    if not os.path.isdir(a.source):
        bad(f"源目录不存在：{a.source}")
        return 1

    rest = walk(a.restored, ignores)
    src = walk(a.source, ignores)

    if a.quick:
        tops = tuple(a.quick_paths.split()) or ("",)

        def keep(rel: str) -> bool:
            head = rel.split(os.sep)[0]
            return any(head == t or rel.startswith(t.rstrip("/") + os.sep) for t in tops)

        rest = {k: v for k, v in rest.items() if keep(k)}
        src = {k: v for k, v in src.items() if keep(k)}

    print(f"文件数：还原 {len(rest)} / 源 {len(src)}")

    missing = sorted(set(src) - set(rest))
    extra = sorted(set(rest) - set(src))
    if missing:
        bad(f"还原缺少 {len(missing)} 个文件（源有、快照没有），前 5 个：{missing[:5]}")
    if extra:
        warn(f"还原多出 {len(extra)} 个文件（通常是源里后来删掉的），前 3 个：{extra[:3]}")

    size_diff: list[str] = []
    hash_diff: list[str] = []
    err: list[str] = []
    total = 0
    for rel in sorted(set(rest) & set(src)):
        rs, rp = rest[rel]
        ss, sp = src[rel]
        total += rs
        if rs != ss:
            size_diff.append(f"{rel}（还原 {rs} / 源 {ss}）")
            continue
        try:
            if sha256(rp) != sha256(sp):
                hash_diff.append(rel)
        except OSError as e:
            err.append(f"{rel}: {e}")

    if size_diff:
        bad(f"大小不一致 {len(size_diff)} 个，前 5 个：{size_diff[:5]}")
    if hash_diff:
        bad(f"SHA256 不一致 {len(hash_diff)} 个，前 5 个：{hash_diff[:5]}")
    if err:
        bad(f"读取失败 {len(err)} 个，前 3 个：{err[:3]}")
    if not (missing or size_diff or hash_diff or err):
        common = len(set(rest) & set(src))
        ok(f"逐文件比对通过：{common} 个文件大小与 SHA256 全部一致（共 {total / 2**20:.1f} MB）")

    print()
    print("比对结论：" + ("有未通过项" if fails else "内容一致"))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
