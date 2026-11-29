# 分享用 Skill 人读页（模板）

每个要对外分享的 Skill，根目录都放一个同名 HTML：`<skill>.html`。
它由 `page.json` 生成，**不要手改 HTML**——改数据，重跑一条命令。

样式直接沿用用户给的参考页（`page.css` 从 `VIBE_ENTERPRISE_POC_STANDARD.html` 抽出来），
所以所有分享页看起来是同一套东西：顶部语言切换、hero + Skill 定位、左侧粘性目录、分节正文、页脚。

## 三步给新 Skill 加一页

```bash
# 1. 写 page.json（照着 voice-clone-offline/page.json 改）
#    所有可见文案都写成 {"en": "...", "zh": "..."}，页面里可切换
#    代码块不翻译，原样写进 text
#    "version_from": "SKILL.md" → 版本号从 SKILL.md frontmatter 读，页面里写 {{VERSION}} 即可

# 2. 生成（在仓库根执行）
cd <repo>/<skill>
python3 ../_page/build.py page.json --out <skill>.html
```

样式与生成器全仓库只有一份，放在根目录 `_page/`；不要复制进各个 skill。

## README 也由 page.json 生成（别写两遍）

`README.md` 里放一对标记，区块由 `md.py` 从同一份 `page.json` 生成：

```bash
cd <repo>/<skill>
python3 ../_page/md.py page.json --lang zh --splice README.md     # 只替换标记之间
python3 ../_page/md.py page.json --lang en --out README.en.md     # 需要英文版时
```

标记之外的安装命令、包内容、许可是手写区，随便改；标记之内改 `page.json` 重跑，别手改——
否则就是两份真值，HTML 和 README 迟早说不一样的话。

## page.json 结构

| 键 | 说明 |
|---|---|
| `skill` / `doc_title` | 目录名、浏览器标题 |
| `css` | `page.css` 相对路径 |
| `default_lang` | `"zh"` 或 `"en"` |
| `eyebrow` / `title` / `lead` | 首屏三件 |
| `meta` | `[英标签, 中标签, 英值, 中值]` 四元组；值不分语种时可只写三元组 |
| `meta_title` / `nav_title` / `footer` | 侧栏标题、目录标题、页脚 |
| `sections[]` | `id` + `nav` + `title` + `blocks[]` |

块类型：`p`、`sub`、`ul`、`ol`、`kpi`、`table`、`code`、`audio`、`callout`。
`kpi` 的 items 是 `[大数字, 英文说明, 中文说明]`；`callout.kind` 取 `""`（红）、`check`（绿）、`warn`（橙）。

## 内容口径（写之前先看这条）

按读者的四个问题分节，别按"我做了什么"罗列：

1. 它做什么（一句话 + 关键数字）
2. 用了什么技术（组件 / 体积 / 许可 / 出处链接）
3. 开工前准备：硬件（我的机器 vs 建议）、软件（系统 / 前置工具 / 装完先体检）、素材（这项技能里要人做的那一步）
4. 怎么用（第 0 步环境体检 + 可直接复制的命令块）
5. 效果怎么判断（指标表 + 两条自测命令；写清"我替你验不了什么"）
6. 会崩的地方（症状 / 真因 / 修法）
7. 和同类方案比（云端 / 现成工具，写清本地不是更好听的那一档，以及什么时候该选对方）
8. 复用边界（适合 / 不要用于 / 数据归属）

不要在页面里写"这个 Skill 是怎么做出来的"——过程属于开发记录，不属交付物；用户要的是能不能用、怎么用、会崩在哪。

`audio` 块生成器支持，但**默认不放作者本人的声音**（生物特征不随包发布）；要给试听就用非本人样本，或在页面里改成"自己跑一遍"的命令。

发布前跑 `scripts/check_no_private.sh <skill 目录>`，六项全 PASS 才算干净：密钥、绝对路径、内网 IP、SSH、个人音色名、大录音文件。
