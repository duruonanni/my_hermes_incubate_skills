# Changelog

版本号只跟这个 Skill 包（SKILL.md / 脚本 / 人读页）走，不跟模型或引擎版本。

## 1.3.3 — 2026-11-28

- 新增第 9 节「技术要点与踩过的坑」：6 条要点（参考音 > 模型、中频、逐字文本、4 步扩散、不要用 speed 对齐语速、后期固定配方）+ 4 条走过的弯路。全部只写结论与依据，不写开发时间线。
- `_page/md.py` 支持 `ul` / `ol` 块，README 与 HTML 都能渲染列表。

## 1.3.2 — 2026-11-28

- §7 写清“云端”是谁：阿里云百炼（DashScope）CosyVoice 声音复刻、模型 `cosyvoice-v3.5-plus`、上传参考音换 `voice_id`、1.5 元/万字符、权重不可下载。
- 修正 §3.1 的 GPU 说法：不是“预编译二进制没有 GPU 通道”，而是**本项目装的发布包只带 CPU 后端**；上游支持 CUDA/Vulkan/Metal/SYCL，但没实测过。

## 1.3.1 — 2026-11-28

- `README.md` 改为由 `page.json` 生成（`_page/md.py --splice`），内容与人读页同源，不再两份真值；手写区（安装命令、包里有什么、许可）保留在标记之外。
- 「怎么用」第 5 步的 `--prompt-en` 标为可选：只有英文长稿或排查混读句时才加，和 `docs/voice-profile.md` 的口径一致。

## 1.3.0 — 2026-11-28

- 新增 `docs/voice-profile.md`：怎么把一个音色固定成可复现的 profile（prompt / speed / steps / 后期链各管什么，为什么 `speed` 不能拿来对齐时长，盲听验收的三个数）。
- 新增 `profiles/example-profile.json` 模板。
- 本地生产脚本 `say_voice.py` 增加 `DURUO_SPEED` 环境变量（默认 1.0），语速从此走配置而不是手敲参数。

## 1.2.5 — 2026-11-27

- **修掉一处由我引入的隐私残留**：`assets/pronunciation.json` 的 `_examples` 里还留着一条“作者人名 → 中文读法”的真实例子，被 `check_no_private.sh` 抓到；已换成占位示例。
- **校验从「我记得」变成「机器不放行」**：新增 `scripts/verify.sh`（语法 / 生成物与 page.json 一致 / preflight / 脱敏 / 残留文件，一条命令四类检查）、`.github/workflows/verify.yml`（每次 push 和 PR 跑同一份）、以及仓库本地 `pre-commit` 钩子（不过不许提交）。

## 1.2.4 — 2026-11-27

Grok 第四轮复审，五条全部成立（其中一条是上一版我声称改了、实际没改）：

- **`measure_timbre.py` 的失效引用真的删了**：上一版替换串没匹配上，第 8 行仍指向本包不存在的 `references/timbre-fix-chains.md`；这次按原文改。
- **页面「怎么用」的文本来源写清**：`ref_zh.txt` 是校正后的文本；开 `--asr` 只会得到 `ref_zh.asr-draft.txt` 初稿，必须另存成 `ref_zh.txt` 再喂 `make_prompt.py`。
- **`install.sh` 结束提示统一**：第 3 步的 `--audio` 由 `<选中的段>.wav` 改成 `ref_zh.wav`，与 `--text-file ref_zh.txt` 一致。
- **`expand` 默认关闭**：`Hermes → Hermes Agent` 不再默认改写别人的稿子，降级进 `_examples` 作为“确实需要时再开”的示例。
- **`apt` 命令恢复 `sudo`**：上一版为躲安全扫描去掉 sudo，导致非 root 用户直接复制会失败；正确性优先于扫描分。
- **WSL2 说明改准**：`install.sh` 原来把 WSL2 说成“需要另写处理”，实际 WSL2 内核报 Linux 会通过检查；现在写成“可能可用但未验证”。

## 1.2.3 — 2026-11-27

Grok 第三轮复审后修的六处（它这轮三条关键判断都成立，上一版我判错了两条）：

- **`--ref` 补进所有入口**：页面「怎么用」与 `install.sh` 结束提示都改成 `--ref 7 --ref-name zh`，不再让人照文档走到 `ref_zh.wav` 找不到。
- **`--ref` + `--asr` 会自动写 `ref_<name>.asr-draft.txt` 初稿**（不直接叫 `.txt`，避免把错字初稿喂进建音色）；终端提示校对后另存成 `ref_zh.txt`。没有 ASR 时提示手写。
- **`QUANT` 贯通**：`doctor.py` / `say_voice.py` 的模型名不再写死 `Q8_0`，改为 `CosyVoice3-2512_${QUANT:-Q8_0}.gguf`，与 `install.sh` 的 `QUANT` 变量一致。上一版 CHANGELOG 说“QUANT 是记错”，表述不准确，这里更正。
- **官方安装命令写进 README**：`hermes skills install duruonanni/my_hermes_incubate_skills/voice-clone-offline --yes --force`，并说明为什么需要 `--force`、装完必须再跑一次 `install.sh`（否则没有引擎和模型）。这三点是上一版方式二的真实缺口。
- **`measure_timbre.py` 里指向本包不存在文件的引用**删掉（`references/timbre-fix-chains.md` 属于内库，不在这个包里）。
- **默认发音表瘦身**：只留通用缩写（NUC/API/AI/CPU/GPU/SSD/USB/IDE），我自己的词全部降级到 `_examples` 里当格式示例；pip 依赖改为按 `requirements.txt` 装（带版本，避免 unpinned 告警）。

## 1.2.2 — 2026-11-27

Grok 二次复审后统一的命名与安装体验（逐条核对，两条它记错的没改）：

- **文件名统一**：切句脚导出的是 `work/refs/ref_zh.wav`，文档却写 `my-voice-zh.wav` —— 全部统一成脚本真实产出的 `ref_zh.wav` / `ref_zh.txt`；音色文件名统一成默认值 `prompts/my-voice.gguf`（之前文档写 `my-voice-zh.gguf`）。
- **安装器先验前置命令**：缺 python3 / curl / tar / ffmpeg / ffprobe 时直接退出并给安装命令，不再下完 2 GB 才失败。
- **下载加 GGUF 头校验**，并把 sha256 前 16 位打进日志，便于回溯。
- 新增 `requirements.txt`（numpy / soundfile，`faster-whisper` 为注释可选项）。
- SKILL 写明 `--asr` 首次运行会从 Hugging Face 下载 whisper base（约 150 MB）；去掉 frontmatter 里指向仓库外的 `related_skills`；`make_prompt.py` 注释里的人名示例换成 `my-voice`。
- 根 README 补三种安装方式（单 Skill / 装进 `~/.hermes/skills` / 整仓克隆）并更新版本号。

记错、未采纳：「`QUANT=Q4_0`」（install.sh 是 `Q8_0`）、「缺 `references/timbre-fix-chains.md`」（SKILL/README 都没有引用它）。

## 1.2.1 — 2026-11-27

Grok（cursor-agent，`grok-4.6`）复审后补的两处：

- SKILL 第 1 节补「录音文件怎么到这台机器」（U 盘 / `scp`）与统一文件名 `take.m4a`。
- SKILL 第 5 节写明**包里不带相似度计算工具**：campplus 打分脚本未随包发布，要算得自己接 sherpa-onnx 的说话人模型，否则只看谱质心 + 人耳。

## 1.2.0 — 2026-11-27

- 新增第 7 节「和云端复刻比」：同一段参考音上的相似度 / 声音去向 / 拿到什么 / 单价 / 速度对照，并写明"本地不是更好听的那一档"。
- 技术栈一节加网络提示：引擎与 libggml 只走 GitHub，模型与前端默认 ModelScope（`MIRROR=hf` 可切）；GitHub 卡住时的两种解法。
- 页面版本号改为从 `SKILL.md` frontmatter 读取（`version_from`），meta 与页脚不再手写，避免两处漂移。

## 1.1.0 — 2026-11-27

对外分享前的修订版，由 Codex（`gpt-6.1-terra`，只读）与 Cursor（`cursor-agent`）双复审后逐条核对修改。

**修掉的真实缺陷**

- `install.sh` 用 `dirname "$0"` 找 Skill 目录，`cd` 进引擎目录后失效，末尾体检静默跳过 → 改用 `BASH_SOURCE` 绝对路径，体检失败以 1 退出。
- 下载直接写最终文件名，中断残包会被当成“已下载” → 改成 `.part` + 大小校验 + 原子改名。
- 安装器在 macOS 上照搬 Linux 的 `libggml.so` / `LD_LIBRARY_PATH` → 明确只支持 Linux x86_64，其他平台直接拒绝。
- `doctor.py` 缺 numpy/soundfile/ffmpeg 仍报“环境就绪” → 改判硬缺口；顺带修掉缺依赖时仍打印“都在”的分支错位。
- 文档说短轨必须两遍 loudnorm，`say_voice.py` 只跑一遍 → 实现两遍并打印实测 LUFS/真峰。
- 文档说“含拉丁字母的句子走英文 prompt”，入口没有这个参数 → 新增 `--prompt-en`，按句切换。
- `segment_reference.py` 的 docstring 提到 `--make-ref` 而命令行没实现 → 实现为 `--ref N --ref-name X`；`--asr` 改为转 16k 喂数组（绕开 PyAV 版本坑）。
- 路径三处不一致（相对路径 / 家目录 / 页面示例）→ 统一 `~/voice-clone/*` 绝对路径，SKILL 顶部加路径约定，新增 `README.md`。

**内容**

- 删除“这个 Skill 怎么做出来的”整节；开工前准备拆成 硬件 / 软件 / 素材，素材一节按“在哪录、用什么录、读什么字、为什么读这么长”四问答。
- 新增环境体检：装完第一件事跑 `doctor.py`，`install.sh` 末尾自动调用。
- **移除作者本人的声音试听**（`assets/demo_voice_clone.*` 与页面 `<audio>`）：公开包不带任何音频，效果由使用者自己跑十秒切片验证。
- 数字统一：内存 15 GB、模型 944 MB（十进制）、单段 55 字、碎片阈值 0.5s；相似度写明作者实测 0.866 未达 0.90 目标。
- 绝对化表述改成“我的实测/观察”。

## 1.0.0 — 2026-11-27

首版：录音协议、零样本建音色、一条命令出整轨、判据与踩坑，配一页人读 HTML。
