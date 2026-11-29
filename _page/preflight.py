#!/usr/bin/env python3
"""发布前机械自检：把「复审反复命中的那几类错」变成可执行的检查。

    python3 scripts/preflight.py <skill 目录>

只读，不改任何文件。退出码 0 = 全部通过（WARN 不算失败）；1 = 有 FAIL。

检查项（每一条都对应一次真实翻车）：
  1 README 存在，且写明「包里没有什么」
  2 版本一致：SKILL.md frontmatter = CHANGELOG 首条 = 页面 vX.Y.Z
  3 文档里不出现相对路径示例（--audio/--prompt/--script/--text-file/--out 带 / 却不以 ~ 或 / 开头）
  4 文档里「本包脚本」命令行（python3 scripts/*.py、bash install.sh）的每个 --flag 在脚本里真的存在；
    外部 CLI（hermes/git/ffmpeg）的 flag 不查，否则 --yes/--force 会误报
  5 shell 里不用 dirname "$0"（cd 之后失效），必须 BASH_SOURCE
  6 下载不直接写最终文件名（要 .part + 改名）
  7 loudnorm 有两遍（脚本里出现 print_format=json）
  8 体检脚本把必需依赖算作硬缺口（probs/problems/gaps/fails.append 合计至少 3 处，变量名不限）
  9 包里没有音频（生物特征默认不发布）；文档/脚本引用的 references/ assets/ 文件必须真实存在
 10 文档里没有「必然 / 一定 / 立刻 / 总是」这类绝对化断言
"""
import os
import re
import sys

FAIL, WARN, OK = "FAIL", "WARN", "ok  "


def read(path):
    try:
        return open(path, encoding="utf-8").read()
    except OSError:
        return ""


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    root = os.path.abspath(root)
    name = os.path.basename(root.rstrip("/"))
    skill_md = read(os.path.join(root, "SKILL.md"))
    readme = read(os.path.join(root, "README.md"))
    changelog = read(os.path.join(root, "CHANGELOG.md"))
    page_json = read(os.path.join(root, "page.json"))
    html = ""
    for f in os.listdir(root):
        if f.endswith(".html"):
            html = read(os.path.join(root, f))
            break
    scripts = {}
    sdir = os.path.join(root, "scripts")
    if os.path.isdir(sdir):
        for f in sorted(os.listdir(sdir)):
            if f.endswith((".py", ".sh")):
                scripts[f] = read(os.path.join(sdir, f))
    install_sh = read(os.path.join(root, "install.sh"))

    problems = []

    def check(label, cond, detail="", level=FAIL):
        if cond:
            print(f"{OK} {label}")
        else:
            print(f"{level} {label}{(' — ' + detail) if detail else ''}")
            if level == FAIL:
                problems.append(label)

    print(f"== preflight: {name} ==")

    # 1 README
    check("README.md 存在且写了包内容", bool(readme) and "没有" in readme, "缺 README 或没写「包里没有什么」")

    # 2 版本一致
    v_skill = re.search(r"^version:\s*([0-9][^\s]*)", skill_md, re.M)
    v_skill = v_skill.group(1) if v_skill else None
    v_log = re.search(r"^##\s*v?([0-9][0-9.]*)", changelog, re.M)
    v_log = v_log.group(1) if v_log else None
    v_page = set(re.findall(r"v([0-9]+\.[0-9]+\.[0-9]+)", html)) if html else set()
    same = v_skill and v_skill == v_log and (not v_page or v_page == {v_skill})
    check("版本一致（SKILL.md / CHANGELOG / 页面）", bool(same),
          f"SKILL={v_skill} CHANGELOG={v_log} 页面={sorted(v_page) or '无'}")

    # 3 文档里的相对路径
    docs = {"SKILL.md": skill_md, "README.md": readme, "page.json": page_json}
    rel = []
    for fname, text in docs.items():
        for m in re.finditer(r"--(?:audio|prompt|prompt-en|script|text-file|out)\s+(\"[^\"]+\"|'[^']+'|\S+)", text):
            val = m.group(1).strip("\"'")
            if "/" in val and not val.startswith(("~", "/", "http", "$")):
                rel.append(f"{fname}: {val}")
    check("文档示例不含相对路径", not rel, "; ".join(sorted(set(rel))[:4]))

    # 4 文档提到的 flag 必须存在于脚本（只看本包脚本的命令行，外部 CLI 的 flag 不算）
    def our_flags(text):
        joined = re.sub(r"\\\s*\n", " ", text)          # 续行合并成一条命令
        found = set()
        for line in joined.splitlines():
            s = line.strip()
            if s.startswith("#"):
                continue
            if re.search(r"\b(python3?|bash|sh)\b[^\n]*(scripts/|install\.sh)", s):
                found |= set(re.findall(r"--([a-z][a-z0-9-]{2,})", s))
        return found

    doc_flags = set()
    for text in (skill_md, readme):
        doc_flags |= our_flags(text)
    code_flags = set()
    for text in list(scripts.values()) + [install_sh]:
        code_flags |= set(re.findall(r"--([a-z][a-z0-9-]{2,})", text))
    missing = sorted(doc_flags - code_flags - {"skip-model", "ref-name"})
    check("文档里每个 --flag 都在脚本中实现", not missing, "文档有、代码没有：" + ", ".join("--" + f for f in missing[:6]))

    # 5 dirname "$0"
    def strip_comments(text):          # 行首与行尾注释里提到旧写法都不算违规
        out = []
        for line in text.splitlines():
            code = line.split("#", 1)[0]
            out.append(code)
        return "\n".join(out)
    bad_dir = [f for f, t in {**scripts, "install.sh": install_sh}.items()
               if re.search(r'dirname\s+"?\$0', strip_comments(t))]
    check("shell 不用 dirname $0", not bad_dir, "改用 BASH_SOURCE：" + ", ".join(bad_dir))

    # 6 下载写 .part
    if install_sh:
        downloads = re.findall(r"curl[^\n]*-o\s+(\S+)", install_sh)
        no_part = [d for d in downloads if ".part" not in d and "$out" not in d]
        check("下载写 .part 再改名", not no_part, "直接写最终文件：" + ", ".join(no_part[:3]))

    # 7 loudnorm 两遍：只看「出整轨」的那个入口脚本，别被旁路脚本的写法蒙过去
    entry = [t for t in scripts.values() if "full_track" in t]
    if entry:
        has2 = all("print_format=json" in t for t in entry)
        check("loudnorm 是两遍（入口脚本里有 print_format=json 测量）", has2,
              "只测一档 → 短轨收不准；两遍写在别的脚本里不算")

    # 8 doctor 把依赖算硬缺口
    doc_py = "\n".join(t for f, t in scripts.items() if "doctor" in f)
    if doc_py:
        hard = len(re.findall(r"\b(?:probs|problems|gaps|fails)\.append\s*\(", doc_py))
        check("doctor 把必需依赖算硬缺口", hard >= 3, f"硬缺口收集只有 {hard} 处（probs/problems/gaps/fails.append）")

    # 9 包里没有音频
    audio = []
    for dirpath, _, files in os.walk(root):
        for f in files:
            if f.endswith((".wav", ".ogg", ".mp3", ".m4a", ".flac")):
                audio.append(os.path.relpath(os.path.join(dirpath, f), root))
    check("包里没有音频文件（生物特征默认不发布）", not audio, ", ".join(audio[:3]), level=WARN)

    # 9b 文档/脚本里引用的包内文件必须存在（references/*.md、assets/*.json）
    dead = []
    for fname, text in list(docs.items()) + list(scripts.items()):
        for m in re.finditer(r"\b(references|assets)/[A-Za-z0-9_./-]+\.(?:md|json)\b", text):
            rel = m.group(0)
            if not os.path.exists(os.path.join(root, rel)):
                dead.append(f"{fname}:{rel}")
    check("文档/脚本引用的包内文件都存在", not dead, ", ".join(sorted(set(dead))[:4]))

    # 10 绝对化说法
    abs_words = []
    for fname, text in docs.items():
        for w in ("必然", "一定会", "立刻", "总是", "100%", "肯定不会"):
            if w in text and f"{fname}:{w}" not in abs_words:
                abs_words.append(f"{fname}:{w}")
    check("文档不含绝对化断言", not abs_words, ", ".join(abs_words[:4]), level=WARN)

    print()
    if problems:
        print(f"结论：{len(problems)} 项未过，先修再发")
        return 1
    print("结论：机械项全过（WARN 需人看一遍）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
