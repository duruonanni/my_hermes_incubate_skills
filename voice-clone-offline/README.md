# voice-clone-offline

给它一份稿子，它用**你自己的声音**念出来，全程在你自己机器上：一段 3.5–4 分钟录音 → 一个 127 KB 的音色文件 → 48 kHz 整轨旁白 + SRT。只吃 CPU，不训练、不微调、不上传、不注册账号。

- 人读版（中英双语，含实测指标与踩坑）：[`voice-clone-offline.html`](voice-clone-offline.html)
- 给 AI 执行的步骤：[`SKILL.md`](SKILL.md)
- 音色怎么固定成可复现配置：[`docs/voice-profile.md`](docs/voice-profile.md)
- 版本：**1.3.3**

## 装（三行）

```bash
hermes skills install duruonanni/my_hermes_incubate_skills/voice-clone-offline --yes --force
cd ~/.hermes/skills/voice-clone-offline && bash install.sh    # 约 2 GB：引擎 + libggml + 模型 + 两个 ONNX 前端
python3 scripts/doctor.py --fix                               # 随时可重跑；退出码 1 = 还有缺口
```

不用 Hermes 也能装：把本目录拷到任意位置，直接跑 `bash install.sh`。

只在 **Linux x86_64** 验证过。macOS / Windows(WSL2) 未验证，`install.sh` 会直接拒绝，不会装一半。

## 两个目录，别混

| 位置 | 放什么 |
|---|---|
| 本目录（Skill） | `scripts/`、`assets/pronunciation.json`、`docs/`、文档 |
| `~/voice-clone/`（`VOICE_CLONE_HOME` 可改） | `engine/` 引擎与模型、`recording/` 你的录音、`work/` 切句结果、`prompts/` 音色、`out/` 成品 |

命令在本目录敲；`--audio` / `--prompt` 一律写 `~/voice-clone/...` 的绝对路径。

<!-- BEGIN GENERATED: _page/md.py from page.json -->

## 1. 它做什么

给它一份稿子，它用你自己的声音念出来，全程在你自己机器上。一段录音就够——不用训练、不用微调、不用注册任何账号。

| 数值 | 含义 |
|---|---|
| 127 KB | 音色文件大小 |
| 3 s | 建这个文件要的时间 |
| 4.5× | CPU 上的实时倍数 |
| 0 ¥ | 每次合成成本 |

> **音色不是模型**
>
> 你的音色是一个 127 KB 的 prompt 文件，由 8–10 秒录音生成。943 MB 的模型被所有音色共用，从头到尾不重训。

## 2. 用了什么技术

四件东西，全部公开。没有一件是租的或托管在别人服务器上的。

| 组件 | 作用 | 体积／许可 |
|---|---|---|
| cosyvoice.cpp | CosyVoice3 的 C++/GGML 移植，整套推理都跑在 CPU 上。 | MIT · 14 MB 二进制 |
| Fun-CosyVoice3-0.5B-2512 GGUF | 模型本体：文本 → 语音 token → 扩散解码器 → 音频。 | Q8_0 · 943 MB · Apache-2.0 |
| campplus + speech_tokenizer_v3 | 前端 ONNX：说话人向量与音频 tokenizer，建音色 prompt 时用。 | 28 MB + 969 MB |
| llama.cpp b12469 | 提供 libggml，运行时链接它。 | MIT |

> **模型来源**
>
> 这套 GGUF 是社区对官方 FunAudioLLM 权重的非官方发布，Hugging Face 与 ModelScope 都有镜像。模型卡自己推荐 Q8_0 当默认档。

> **网络：两个不同的下载源**
>
> 引擎与 libggml 只能从 GitHub releases 取；模型和两个前端 ONNX 默认走 ModelScope（MIRROR=hf 可切 Hugging Face）。GitHub 卡住就先配代理，或把两个 .tgz 手动放进 engine/ 再重跑——安装器会跳过已完整的文件。

## 3. 开工前准备

### 3.1 硬件

| 我的硬件 | 硬件建议 |
|---|---|
| i5-8259U · 4 核 8 线程 · 15 GB · 无显卡 · Ubuntu | 物理核 ≥4；内存 ≥8 GB；可用磁盘 ≥5 GB；必须支持 AVX2 |
| 模型 943 MB + 前端 1 GB；生成时内存峰值约 1.5 GB | 本项目装的发布包只带 CPU 后端；上游 cosyvoice.cpp 也支持 CUDA / Vulkan / Metal / SYCL，需另下对应后端库。作者没在 GPU 上跑过推理，所有实测数字都是 CPU 的 |
| 单句 RTF 4.5；4 分钟旁白要跑 20–35 分钟 | 更快的 CPU 只是等得短一点，不改变音质 |

### 3.2 软件

| 项目 | 要什么 |
|---|---|
| 系统 | 只验证过 Linux x86_64；macOS 与 Windows(WSL2) 未验证，install.sh 会直接拒绝，不会装一半。 |
| 前置工具 | ffmpeg + ffprobe（拼接与响度）、python3 ≥3.9、curl、tar |
| 一条命令 | bash install.sh —— 引擎、libggml、模型、前端 ONNX |
| 装完第一件事 | python3 scripts/doctor.py --fix —— 检查 CPU/AVX2/内存/磁盘/python/ffmpeg/引擎/模型，缺 pip 依赖自动装、目录自动建；有硬缺口退出码 1 |

```
$ python3 scripts/doctor.py --fix
ok   系统     Linux x86_64，4 核 / 8 线程 → 建议线程 8
ok   AVX2     有
ok   内存     15.0 GB
ok   依赖     numpy / soundfile 都在
ok   引擎     .../engine/cosyvoice-cli
ok   模型     CosyVoice3-2512_Q8_0.gguf 900MB
warn 录音     0 个文件（还没录）
结论：环境就绪
```

### 3.3 素材：录音

> **这是唯一必须人做的部分**
>
> 其余都是命令。结果像不像你，几乎全由这四个问题决定，下面逐条说清。

| 问题 | 答案 |
|---|---|
| 在哪录 | 安静房间、面前有衣柜吸音最好；关空调风扇，手机调静音（振动也算噪声）。空荡的硬墙房间会让声音发浑。 |
| 用什么录 | 手机自带录音机。有 WAV 选 WAV，否则最高质量 m4a。关掉任何「AI 降噪／人声增强／美声」——它削掉齿音，克隆学到的就是处理过的假音色。站着录，嘴距 15–20 cm、略偏轴。用文件发，别用语音气泡（会被转码）。 |
| 读什么字 | 读你平时真会说出口的话——自己的游记、自己的工作故事。句子里要有问句、破折号、两三个重音词。主体用中文，末尾加一段干净的英文（要英文输出才需要）。 |
| 为什么读这么长 | 音色只用其中 8–10 秒，但你事先不知道哪 10 秒是干净的。224 秒能切出 28 句，我再挑一句。更短的那次（100 秒、分句录、每句三遍）相似度只到 0.84–0.88，本人评价「像但不对」。一口气念下来语气连贯，这段同时是以后微调语料，只录一次就够。 |

> **记住一句**
>
> 一次念完，一份逐字文本。我的实测里，文本和音频不一致会让音色明显退化。

## 4. 怎么用

从空机器到成品音轨六步。第 0 步是环境体检；下面路径以 VOICE_CLONE_HOME=~/voice-clone 为准。

```bash
# 1. Engine + model + frontend  (~2 GB; install.sh runs doctor at the end)
bash install.sh

# 2. Environment check — rerun any time, exits 1 if something is missing
python3 scripts/doctor.py --fix

# 3. Split the long take, export ONE slice, then build the voice from it
python3 scripts/segment_reference.py ~/voice-clone/recording/take.wav ~/voice-clone/work --ref 7 --ref-name zh
#   -> refs/ref_zh.wav; with --asr you also get refs/ref_zh.asr-draft.txt (a draft, not the final text)
#   hand-write or fix the draft, then save it as refs/ref_zh.txt -- that is what step 3 reads
python3 scripts/make_prompt.py \
  --audio ~/voice-clone/work/refs/ref_zh.wav \
  --text-file ~/voice-clone/work/refs/ref_zh.txt \
  --out ~/voice-clone/prompts/my-voice.gguf --name my-voice

# 4. Smoke test: one sentence
python3 scripts/say_voice.py --prompt ~/voice-clone/prompts/my-voice.gguf \
  --text "先试一句，听听像不像。" --out smoke

# 5. Full episode: script -> track + SRT + timeline
python3 scripts/say_voice.py --prompt ~/voice-clone/prompts/my-voice.gguf \
  --script script.md --out ep01
#   outputs land in ~/voice-clone/out/rounds/ep01/
#   只在英文长稿、或混读句崩了要排查时才加 --prompt-en <英文音色>；日常只用一个参考音

# 6. Measure before you trust it
python3 scripts/measure_timbre.py ~/voice-clone/out/rounds/ep01/full_track.wav
```

稿子里用前缀标记旁白行；工具按标点分句、过注音表、逐句合成、裁静音、归到 −16 LUFS，最后写 48 kHz / 24-bit 成品。

## 5. 效果怎么判断

这个包里没有试听：音色是作者本人的，不公开。想判断效果，用十秒切片自己跑一遍（30 秒出结果），下面这张表拿来做对照。

```
python3 scripts/make_prompt.py --audio ~/voice-clone/work/refs/ref_zh.wav \
  --text-file ~/voice-clone/work/refs/ref_zh.txt --out ~/voice-clone/prompts/my-voice.gguf
python3 scripts/say_voice.py --prompt ~/voice-clone/prompts/my-voice.gguf \
  --text "先试一句，听听像不像。" --out smoke
# 成品：~/voice-clone/out/rounds/smoke/full_track.wav
```

| 指标 | 实测 | 怎么读 |
|---|---|---|
| 相似度（与另一段真声比） | 0.866 | ≥0.90 才算像本人；0.85 上下就是「像但不对」 |
| 谱质心 | 425 Hz | 克隆 ≈ 参考音 −10–20 Hz；≥500 Hz 才算亮 |
| 单句 RTF | 4.5× | 1 分钟音频约 4.5 分钟 |
| 4 分钟旁白 | 20–35 分钟 | 后台跑，按这个时长排期 |
| 整轨响度（单句实跑，2026-11-27） | −15.9 LUFS / 峰值 −1.5 dBFS | 两遍 loudnorm，每次跑完自动打印 |

> **我替你验不了的部分**
>
> 像不像本人只能人耳判断。数字能证明链路跑通、音频干净，证明不了好听，也证明不了熟人听得出是同一个人。

## 6. 会崩的地方

| 症状 | 真因 | 修法 |
|---|---|---|
| 声音发闷、像捂着嘴 | 手机贴太近：近场效应压掉一半 500–2k（质心 536 → 370 Hz） | 退后 5 cm 重录，别用 EQ 救 |
| 中英混排句糊掉 | 同一句里切语种，英文词后面那个词被吞 | 切参考音前先修参考音：混读句崩时才临时开 --prompt-en 定位，定位完修参考音，日常只用单一参考音 |
| 不同批次音色漂移 | 参考音分段录，或文本没逐字对齐 | 一次录完、一份逐字文本、一个 prompt，然后冻结 |
| 句内冒出短停顿 | 长句被模型再切段后直接拼接 | 单段压到 55 字以内，或把接缝切掉 |

## 7. 和云端复刻比

本地不是效果更好的那一档，它是“录音不出机器、重跑不花钱”的那一档。同一段参考音上的实测对比：

这里的“云端”特指**阿里云百炼（DashScope）的 CosyVoice 声音复刻**，模型 `cosyvoice-v3.5-plus`：上传一段参考音 → 平台返回一个 `voice_id` → 之后按这个 id 合成。1.5 元/万字符（折算约 0.045 元/分钟），秒级出声。代价是参考音上传到阿里云、音色托管在厂商、权重拿不到、断网不可用。

|  | 本地（本 Skill） | 云端复刻 |
|---|---|---|
| 相似度 | 0.866（我这批录音） | 0.914–0.926 |
| 声音去哪 | 不出你的机器 | 上传到厂商服务器 |
| 你拿到什么 | 127 KB 的音色文件，归你 | 只有音频，权重不可下载 |
| 价格 | 0 元／次 | 约 0.045 元／分钟 |
| 速度 | RTF 4.5（4 分钟旁白 20–35 分钟） | 秒级 |

> **我怎么选**
>
> 要马上出、稿子一小时改五遍，云端赢；声音不能出机器、等得起，本地赢。这个 Skill 是为第二种情况写的，不是“本地更好听”的主张。

## 8. 复用边界

> **适合**
>
> 给自己的视频配旁白、用你本人的声音；能接受 4 倍实时耗时的长音频；录音不允许离开本机的场景。

> **不要用于**
>
> 没有书面许可的他人声音；不标 AI 生成的公开发布；实时或交互式语音（RTF 4.5）。

这份 Skill 不含任何个人录音、音色文件或私有路径。录音你自己带；里面只有流程、脚本和判据。

## 9. 技术要点与踩过的坑

### 9.1 六个技术要点（按重要性排，不是按流程排）

1. 参考音比模型重要。同一个人、同一个模型，只换参考音：它的谱质心 431→536 Hz，克隆跟着 422→519 Hz。先花时间挑参考音，别急着换模型。

2. “像不像”卡在中频。500–2k 占比本机 5.9%、本人 10.1%——这是“闷”的量化根因，只有重录把中频补回来才消失。

3. 参考音一次念完 + 逐字文本对齐。文本差一个字，音色明显退化；反过来“每句都录到完美”的分句版更差（0.84–0.88）。

4. 扩散步数 4 步就够。4 步 RTF 4.18，10 步 7.58，ASR 复核无差别——多等 1.8 倍时间换不到东西。

5. 不要拿 speed 去对齐语速。1.11 让时长对上了（5.40→4.74 秒），但谱质心 2057→1884 Hz，听着更闷。锁在 1.0。

6. 后期是固定配方：highpass 75 Hz → 180 Hz −1.5 dB → 3 kHz +1.2 dB，然后两遍 loudnorm 到 −16 LUFS / −1.5 dBFS。短轨单遍 loudnorm 收不准。

### 9.2 走过的四条弯路

- 分句录、每句三遍求“完美”：语气断裂，分数反而更低。一次念完的长录音赢了。

- 指望微调解决“不够像”：训了三代、花了两天和一张租来的卡，最后还是零样本更好；而且语料本身是合成音时，微调只会把上限焊死。

- 想用 EQ 救“闷”：中频是被近场效应压掉的（质心 536→370 Hz），EQ 补不回来。退后 5 厘米重录才是解法。

- 用 speed 追真人语速：数字变好看了，听感被本人当场否掉（见 9.1）。

<!-- END GENERATED -->

## 包里有什么

`SKILL.md`（AI 执行手册）、`README.md`（本页）、`voice-clone-offline.html`（人读页）、
`page.json`（页面内容源）、`docs/voice-profile.md`（音色固定规范）、`profiles/example-profile.json`（配置模板）、
`install.sh`（装引擎/模型/前端）、`requirements.txt`、
`scripts/`：`doctor.py` 体检、`segment_reference.py` 切句取片、`make_prompt.py` 建音色、
`say_voice.py` 出整轨、`assemble_lines.py` 拼接、`measure_timbre.py` 量音色、`check_no_private.sh` 发布前脱敏、
`assets/pronunciation.json` 注音表。

## 包里没有什么

没有模型权重（`install.sh` 现下）、**没有任何音频**（无录音、无音色文件、无试听）、没有凭据。
作者本人的声音刻意不公开；效果自己拿十秒切片跑一遍就知道了。

## 许可

代码 MIT；运行时 cosyvoice.cpp（MIT）、模型 Fun-CosyVoice3-0.5B-2512（Apache-2.0），详见 `LICENSE`。
