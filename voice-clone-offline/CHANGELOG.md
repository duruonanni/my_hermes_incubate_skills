# Changelog

版本号只跟这个 Skill 包（SKILL.md / 脚本 / 人读页）走，不跟模型或引擎版本。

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
