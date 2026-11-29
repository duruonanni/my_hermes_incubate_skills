#!/usr/bin/env python3
"""page.json → Markdown，让 README 与 HTML 共用同一份内容源。

  python3 md.py page.json --lang zh --out README.body.md
  python3 md.py page.json --lang zh --splice README.md   # 只替换标记之间的区块

README 里保留手写区（安装命令、包里有什么、许可），中间那一段由本脚本生成，
避免“HTML 改了、README 没改”的两份真值。
"""
import argparse
import json
import re
import sys

MARK_BEGIN = "<!-- BEGIN GENERATED: _page/md.py from page.json -->"
MARK_END = "<!-- END GENERATED -->"


def pick(v, lang):
    """单元格可能是 str / {en,zh} / {"text": {en,zh}} 三种形态。"""
    if isinstance(v, dict):
        if "text" in v and not any(k in v for k in ("en", "zh")):
            return pick(v["text"], lang)
        return v.get(lang) or v.get("zh") or v.get("en") or ""
    return v or ""


def esc(s):
    # 表格单元格里的竖线要转义，否则整行会错列
    return str(s).replace("|", "\\|").strip()


def render_table(head, rows, lang):
    out = ["| " + " | ".join(esc(pick(h, lang)) for h in head) + " |",
           "|" + "|".join(["---"] * len(head)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(esc(pick(c, lang)) for c in r) + " |")
    return "\n".join(out)


def render(page, lang):
    parts = []
    for sec in page.get("sections", []):
        parts.append(f"## {pick(sec.get('title', {}), lang)}")
        for b in sec.get("blocks", []):
            t = b.get("type")
            if t == "p":
                parts.append(pick(b.get("text", ""), lang))
            elif t == "sub":
                parts.append(f"### {pick(b.get('text', ''), lang)}")
            elif t == "kpi":
                rows = [[v, f"{pick(lab, lang)}"] for v, _en, lab in b.get("items", [])]
                parts.append(render_table(["数值", "含义"], rows, lang))
            elif t in ("ul", "ol"):
                for i, item in enumerate(b.get("items", []), 1):
                    bullet = f"{i}." if t == "ol" else "-"
                    parts.append(f"{bullet} {pick(item, lang)}")
            elif t == "table":
                parts.append(render_table(b.get("head", []), b.get("rows", []), lang))
            elif t == "callout":
                title = pick(b.get("title", ""), lang)
                body = pick(b.get("body", ""), lang)
                quote = f"> **{title}**\n>\n> {body}" if title else f"> {body}"
                parts.append(quote)
            elif t == "code":
                blocks = b.get("text")
                if isinstance(blocks, dict):
                    blocks = [pick(blocks, lang)]
                elif isinstance(blocks, str):
                    blocks = [blocks]
                for code in blocks or []:
                    parts.append("```" + (b.get("lang") or "") + "\n" + code.rstrip() + "\n```")
            else:
                parts.append(f"<!-- 未支持的块类型：{t} -->")
    return "\n\n".join(parts).strip() + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("page", help="page.json 路径")
    ap.add_argument("--lang", default="zh", choices=["zh", "en"])
    ap.add_argument("--out", help="输出完整的 body markdown")
    ap.add_argument("--splice", help="把标记之间的区块替换进这个文件")
    a = ap.parse_args()
    page = json.load(open(a.page, encoding="utf-8"))
    body = render(page, a.lang)

    if a.out:
        open(a.out, "w", encoding="utf-8").write(body)
        print(f"wrote {a.out} ({len(body)} chars)")

    if a.splice:
        text = open(a.splice, encoding="utf-8").read()
        pat = re.compile(re.escape(MARK_BEGIN) + r".*?" + re.escape(MARK_END), re.S)
        if not pat.search(text):
            sys.exit(f"{a.splice} 里找不到生成区块标记，先手动加：\n{MARK_BEGIN}\n{MARK_END}")
        new = f"{MARK_BEGIN}\n\n{body}\n{MARK_END}"
        open(a.splice, "w", encoding="utf-8").write(pat.sub(new, text, count=1))
        print(f"spliced {a.splice} ({len(body)} chars of body)")


if __name__ == "__main__":
    main()
