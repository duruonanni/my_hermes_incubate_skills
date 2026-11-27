#!/usr/bin/env python3
"""把 page.json 渲染成「Skill 人读页」（中英切换 + 侧栏目录 + 分节）。

用法：
  python3 build.py page.json > out.html
  python3 build.py page.json --out ../my-skill/my-skill.html

约定：
  - 每段文本都写成 {"en": "...", "zh": "..."}，渲染成 data-en/data-zh 属性，页面内切换语言。
  - 代码块不翻译，原样输出（中文注释也保留）。
  - 输出是单文件 HTML；音频等资源用相对路径 src（assets/xxx.ogg）。
"""
import html
import json
import os
import re
import sys

BLOCK = {
    "p", "kpi", "table", "code", "audio", "callout", "ul", "ol", "list_note", "sub"
}


def t(v):
    """接受 {"en","zh"} 或纯字符串。"""
    if isinstance(v, dict):
        return html.escape(v.get("en", "")), html.escape(v.get("zh", ""))
    s = html.escape(str(v))
    return s, s


def attr(v):
    en, zh = t(v)
    return f' data-en="{en}" data-zh="{zh}"'


def render_block(b):
    kind = b["type"]
    if kind == "p":
        en, zh = t(b["text"])
        return f'          <p data-en="{en}" data-zh="{zh}"></p>\n'
    if kind == "sub":
        en, zh = t(b["text"])
        return f'          <h3 data-en="{en}" data-zh="{zh}"></h3>\n'
    if kind == "kpi":
        cells = "".join(
            f'            <div><strong>{html.escape(item[0])}</strong>'
            f'<span{attr({"en": item[1], "zh": item[2]})}></span></div>\n'
            for item in b["items"])
        return f'          <div class="kpi">\n{cells}          </div>\n'
    if kind in ("ul", "ol"):
        tag = kind
        items = "".join(f'              <li{attr(i)}></li>\n' for i in b["items"])
        return f'          <{tag}>\n{items}          </{tag}>\n'
    if kind == "table":
        head = "".join(f"<th{attr(h)}></th>" for h in b["head"])
        rows = ""
        for row in b["rows"]:
            cells = "".join(
                '<td class="code"' + attr(c.get("text", c) if isinstance(c, dict) else c) + "></td>"
                if isinstance(c, dict) and c.get("code") else
                "<td" + attr(c.get("text", c) if isinstance(c, dict) else c) + "></td>"
                for c in row)
            rows += f"              <tr>{cells}</tr>\n"
        cls = ' class="two"' if len(b["head"]) == 2 else ""
        return (f'          <table{cls}>\n            <thead>\n              <tr>{head}</tr>\n'
                f'            </thead>\n            <tbody>\n{rows}            </tbody>\n          </table>\n')
    if kind == "code":
        return (f'          <pre><code>{html.escape(b["text"].rstrip())}</code></pre>\n')
    if kind == "audio":
        cap = f'          <p{attr(b["caption"])}></p>\n' if b.get("caption") else ""
        return (f'          <audio controls preload="metadata" src="{html.escape(b["src"])}"></audio>\n'
                + cap)
    if kind == "callout":
        cls = {"check": "callout check", "warn": "callout warn"}.get(b.get("kind"), "callout")
        en, zh = t(b["title"])
        ben, bzh = t(b["body"])
        return (f'          <div class="{cls}">\n'
                f'            <strong data-en="{en}" data-zh="{zh}"></strong>\n'
                f'            <p data-en="{ben}" data-zh="{bzh}"></p>\n'
                f'          </div>\n')
    raise ValueError(f"未知块类型：{kind}")


def build(page, css):
    def meta_row(r):
        dt = f'          <dt{attr({"en": r[0], "zh": r[1]})}></dt>\n'
        if len(r) >= 4:                      # 值也要分语种
            return dt + f'          <dd{attr({"en": r[2], "zh": r[3]})}></dd>\n'
        return dt + f'          <dd>{html.escape(r[2])}</dd>\n'

    meta = "".join(meta_row(r) for r in page["meta"])
    nav = "".join(
        f'        <a href="#{s["id"]}"{attr(s["nav"])}></a>\n' for s in page["sections"])
    secs = ""
    for s in page["sections"]:
        body = "".join(render_block(b) for b in s["blocks"])
        secs += (f'        <section id="{s["id"]}">\n'
                 f'          <h2{attr(s["title"])}></h2>\n{body}        </section>\n\n')
    lang = page.get("default_lang", "zh")
    return f"""<!doctype html>
<html lang="{'zh-CN' if lang == 'zh' else 'en'}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(page.get('doc_title', page['skill']))}</title>
  <style>
{css.rstrip()}
  </style>
</head>
<body>
  <div class="shell">
    <div class="topbar" aria-label="Language selector">
      <div class="language-switch">
        <button id="lang-en" type="button" aria-pressed="{'false' if lang == 'zh' else 'true'}">EN</button>
        <button id="lang-zh" type="button" aria-pressed="{'true' if lang == 'zh' else 'false'}">中文</button>
      </div>
    </div>

    <header class="hero">
      <div>
        <p class="eyebrow"{attr(page['eyebrow'])}></p>
        <h1{attr(page['title'])}></h1>
        <p class="lead"{attr(page['lead'])}></p>
      </div>
      <aside class="meta" aria-label="Skill profile">
        <h2{attr(page['meta_title'])}></h2>
        <dl>
{meta}        </dl>
      </aside>
    </header>

    <div class="layout">
      <nav aria-label="Table of contents">
        <h2{attr(page['nav_title'])}></h2>
{nav}      </nav>

      <main>
{secs}        <p class="footer"{attr(page['footer'])}></p>
      </main>
    </div>
  </div>

  <script>
    const languageButtons = {{
      en: document.getElementById("lang-en"),
      zh: document.getElementById("lang-zh")
    }};

    function setLanguage(language) {{
      const lang = language === "zh" ? "zh" : "en";
      document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
      document.querySelectorAll("[data-en][data-zh]").forEach((node) => {{
        node.textContent = node.dataset[lang];
      }});
      languageButtons.en.setAttribute("aria-pressed", String(lang === "en"));
      languageButtons.zh.setAttribute("aria-pressed", String(lang === "zh"));
    }}

    languageButtons.en.addEventListener("click", () => setLanguage("en"));
    languageButtons.zh.addEventListener("click", () => setLanguage("zh"));

    setLanguage("{lang}");
  </script>
</body>
</html>
"""


def read_version(page, src):
    """版本只有一个真值：page.json 里 version_from 指向的文件（通常是 SKILL.md 的 frontmatter）。"""
    ref = page.get("version_from")
    if not ref:
        return None
    path = os.path.join(os.path.dirname(os.path.abspath(src)), ref)
    try:
        head = open(path, encoding="utf-8").read(2000)
    except OSError:
        sys.exit(f"version_from 指向的文件不存在：{path}")
    m = re.search(r"^version:\s*([0-9][^\s]*)", head, re.M)
    if not m:
        sys.exit(f"{path} 的 frontmatter 里没有 version:")
    return m.group(1)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    src = sys.argv[1]
    page = json.load(open(src, encoding="utf-8"))
    css = open(page["css"], encoding="utf-8").read()
    out = build(page, css)
    version = read_version(page, src)
    if version:
        out = out.replace("{{VERSION}}", version)
        print(f"version {version} ← {page['version_from']}", file=sys.stderr)
    elif "{{VERSION}}" in out:
        sys.exit("页面里用了 {{VERSION}} 但没配 version_from")
    if "--out" in sys.argv:
        dst = sys.argv[sys.argv.index("--out") + 1]
        open(dst, "w", encoding="utf-8").write(out)
        print(f"wrote {dst}")
    else:
        sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
