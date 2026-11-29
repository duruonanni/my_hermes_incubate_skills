---
name: voice-clone-offline
description: Use when 要用某人的真声做纯离线配音（零样本音色克隆，CPU 可跑）。录音协议、建音色、出片、判据与坑。
version: 1.3.2
author: Duruo
license: MIT
metadata:
  hermes:
    tags: [tts, voice-cloning, offline, cpu, cosyvoice, narration]
    homepage: voice-clone-offline.html
---

# 纯离线音色克隆（CPU）

人读版规格：[`voice-clone-offline.html`](voice-clone-offline.html)（含试听、技术栈、实测数字）。
这一页由 `page.json` 生成：改内容改 JSON，然后 `python3 ../_page/build.py page.json --out voice-clone-offline.html`，别手改 HTML。
本文件是给 AI 执行用的：按顺序做，别跳步。

**路径约定**：`$VC` = `~/voice-clone`（可用 `VOICE_CLONE_HOME` 改）。装完后引擎、模型、录音、音色、成品都在 `$VC` 下面，
下面命令里的 `scripts/` 指本 Skill 目录里的脚本，两个位置不要混。

## 何时用

- 要给视频/播客配「本人音色」的旁白，且录音不允许上传。
- 没有 NVIDIA GPU，但能接受比实时慢 4–5 倍。
- 只需要中文（或「中文为主、英文按句单独处理」）。

不适用：实时对话、英文长篇、要动情绪的配音、没拿到本人书面许可的他人声音。

## 0 环境：装完先体检

```bash
bash install.sh                  # 引擎 + libggml + 模型 + 前端；约 2 GB（换机器可 --skip-model）
python3 scripts/doctor.py --fix   # 第一件事；退出码 1 = 还有硬缺口
```

`install.sh` 末尾会自动跑一次 `doctor.py --fix`；体检不过时安装器以 1 退出并打印缺口。
`doctor.py` 逐项报 CPU 物理核/AVX2、内存、磁盘、python、numpy/soundfile、ffmpeg/ffprobe、引擎、模型、前端、已有录音与音色。
**numpy / soundfile / ffmpeg 缺失算硬缺口**（后续每步都要用），`--fix` 会装 pip 依赖、建目录；它不改系统、不代跑 sudo。

**硬件**

| 项 | 我的机器 | 建议 |
|---|---|---|
| CPU | i5-8259U，4 核 8 线程 | 物理核 ≥4，必须 AVX2（预编译二进制没有 GPU 通道） |
| 内存 | 15 GB（生成时峰值约 1.5 GB） | ≥8 GB |
| 磁盘 | 模型 943 MB + 前端 1 GB | 可用 ≥5 GB |
| 速度 | 单句 RTF 4.5；按此推算 4 分钟旁白 20–35 分钟 | 更快的 CPU 只是等得短，不改变音质 |

**软件**

| 项 | 要求 |
|---|---|
| 系统 | **只在 Linux x86_64 验证过**；macOS / Windows(WSL2) 未验证，`install.sh` 会直接拒绝而不是装一半 |
| 前置工具 | ffmpeg + ffprobe（拼接与响度）、python3 ≥3.9、curl、tar |

## 1 素材：录音（唯一必须人做的部分）

**① 在哪录**：安静房间，面前有衣柜吸音最好；关空调风扇，手机调静音（振动也算噪声）。空荡硬墙房间会让声音发浑。

**② 用什么录**：手机自带录音机；有 WAV 选 WAV，否则最高质量 m4a。**关掉任何「AI 降噪／人声增强／美声」**——它削齿音，
克隆学到的是处理过的假音色。站着念，手机与嘴同高、15–20 cm、略偏轴。**用文件发送，不要语音气泡**（会被转码降采样）。

**③ 读什么字**：读本人平时真会说出口的话（自己的游记、自己的工作故事），句子里要有问句、破折号、两三个重音词；
主体中文，末尾加一段干净英文（要英文输出才需要）。参考音同时是表演样本——稿子写得平，克隆出来通常也平。

**④ 为什么读这么长**：音色只用其中 8–10 秒，但事先不知道哪 10 秒干净。实测：224 秒切成 28 句、挑 7.85 秒当参考 → 该版被本人认可；
更早那次（100 秒、分句录、每句三遍）相似度 0.84–0.88，本人评价「像但不对」。一口气念下来语气连贯，这段同时可当以后微调语料，只录一次。

录法：**一次念完 3.5–4 分钟**，句间停 1 秒，念错停 1 秒从本句开头接着说、不回退。
留存：原始录音 + **逐字文本** + 录制日期。文本与音频不一致会让音色明显退化（我的实测，不是普适定律）。

**文件怎么到这台机器上**：手机录完用 U 盘拷、或 `scp take.m4a 你的用户名@机器IP:~/voice-clone/recording/`；
统一命名成 `take.m4a`（或 `take.wav`），后面命令都按这个名字写。

m4a 先转 WAV 再进流程（切句脚本用 soundfile 读，m4a 能否读取决于本机 libsndfile）：

```bash
ffmpeg -i "$VC/recording/take.m4a" -ar 48000 -ac 1 -c:a pcm_s24le "$VC/recording/take.wav"
```

## 2 体检与切句

```bash
python3 scripts/segment_reference.py "$VC/recording/take.wav" "$VC/work" --ref 7 --ref-name zh
#   加 --asr 会写一份 ref_zh.asr-draft.txt 初稿（首次会从 HF 下 whisper base，约 150 MB）；
#   ASR 会错同音字/数字/英文词——对着音频改完另存成 ref_zh.txt 再喂 make_prompt.py
ls "$VC/work/takes" "$VC/work/refs"     # takes = 逐句切片；refs = 可用的参考音候选
```

- 看五项：峰值 −3~−6 dBFS、削波样本 0、底噪 ≤−55dB、SNR ≥30dB、句间停顿中位 ≥0.7s。
- 切句用「底噪+10dB、间隙 0.45s」；0.5 秒以下碎片丢掉（脚本默认 `--min 0.5`），**不拼接**。
- `--asr` 是可选项：需要 `faster_whisper`，且首次运行会从 Hugging Face 下载 whisper base（约 150 MB）。装不上或没网就跳过，用耳朵听切片。
- 挑参考音：8–10 秒、无口误、有起伏；**中英各挑一段**，并把该段的逐字文本存成同名 `.txt`。
  直接用脚本导出（推荐）：`python3 scripts/segment_reference.py "$VC/recording/take.wav" "$VC/work" --ref 7 --ref-name zh`
  手工剪也行：`ffmpeg -i "$VC/recording/take.wav" -ss 84.7 -to 94.3 -ar 24000 -ac 1 "$VC/work/refs/ref_zh.wav"`

## 3 建音色（3 秒）

用上一步挑出来的那一段（不是整段录音），文本取该段自己的逐字文本：

```bash
python3 scripts/make_prompt.py \
  --audio "$VC/work/refs/ref_zh.wav" \
  --text-file "$VC/work/refs/ref_zh.txt" \
  --out "$VC/prompts/my-voice.gguf" --name my-voice
# 英文同理，输出 my-voice-en.gguf
```

- 产出只有 120–170 KB：**音色不是模型**，是一个 prompt 文件；943 MB 的模型被所有音色共用。
- 参考文本必须与那段音频**逐字一致**；不一致时音色明显退化（我的实测）。
- 中英各一个 prompt；运行时长句用 `--prompt-en` 按句切换（见下一节）。

## 4 出片

```bash
# 中文为主
python3 scripts/say_voice.py --prompt "$VC/prompts/my-voice.gguf" --script script.md --out ep01

# 含英文词的句子按句换参考音
python3 scripts/say_voice.py --prompt "$VC/prompts/my-voice.gguf" \
  --prompt-en "$VC/prompts/my-voice-en.gguf" --script script.md --out ep01

# 单句试音
python3 scripts/say_voice.py --prompt "$VC/prompts/my-voice.gguf" --text "单句试音" --out smoke
```

最小稿子（存成 `script.md`，放在哪个目录都行，`--script` 给绝对路径）：

```markdown
旁白：先试一句，听听像不像。
旁白：这一句用来验证第二段的切分是否正确。
```

稿子里以 `旁白：` 开头（或 `**1.** ` 编号）的行会被读出；没有任何一行带前缀会直接报「没找到文本」。
输出落在 `$VC/out/rounds/<out>/`：`full_track.wav`（48k/24bit，两遍 loudnorm 到 −16 LUFS）+ 逐句 wav + `subs.srt` + `timing.json` + `REPORT.md`；
控制台会打印整轨的 LUFS 与真峰，不用自己再量。

路径与资源全部可环境变量覆盖：

| 变量 | 默认 | 作用 |
|---|---|---|
| `VOICE_CLONE_HOME` | `~/voice-clone` | 引擎、prompt、成品的根 |
| `VOICE_CLONE_ENGINE` | `$VC/engine` | cosyvoice-cli 所在目录 |
| `VOICE_CLONE_MODEL` | `$VC/engine/CosyVoice3-2512_Q8_0.gguf` | 模型 |
| `VOICE_CLONE_PROMPT` | `$VC/prompts/my-voice.gguf` | 默认音色 |
| `VOICE_CLONE_THREADS` / `_STEPS` | `8` / `4` | 线程、扩散步数 |

**把音色固定下来**：用 `profiles/example-profile.json` 记录 prompt / speed / steps / 后期链，用 `docs/voice-profile.md` 的流程做一次盲听验证；之后只改 profile，不手敲参数。

注音表 `assets/pronunciation.json`：逐字母念的缩写写进 `map`（`NUC → N U C`），按词连读的放 `no_split`（`NAS`）；
英文专名保持原文；中文单字被读错时加一条注音，**不改稿子**。
`expand` 默认是空的（它会改写稿子里的词，只在你自己确认要补时才开）；`_examples` 里给了三类真实例子。

## 5 判据（不要凭感觉）

| 指标 | 门槛 | 说明 |
|---|---|---|
| 相似度（campplus，与本人另一段真声比） | 目标 ≥0.90 | 我测到的 0.85 上下会被本人听成「像但不对」；本包作者音色实测 **0.866**，也未达 0.90——这是已知差距，不是你没配好 |
| 谱质心 | ≥500Hz 更亮；克隆约为参考音 −10~20Hz | 参考音偏暗就重录，别用 EQ 硬拉 |
| 中频 500–2k 占比 | 本人约 10%；本地常见 5–7% | 「闷/沙」的量化线索之一 |
| CER | 归一化后 <5% | 数字/繁简/标点先归一，否则假失败 |
| 响度 | −16 LUFS / 峰值 ≤−1.5 dBFS | `say_voice.py` 已做两遍 loudnorm 并打印实测值 |

自然度、情绪、像不像，只能人耳判；数字只能证明链路跑通、音频干净。上面的阈值是**我这台机器 + 我这批录音**上的观察值，不是普适门槛。

**包里不带相似度计算工具**：campplus 打分脚本没有随包发布。要算相似度得自己接 sherpa-onnx 的说话人向量模型
（`3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx`），拿同一人两段录音算余弦；没有它就看两条：谱质心（`measure_timbre.py`）和人耳。

## 6 会崩的地方

| 症状 | 真因 | 修法 |
|---|---|---|
| 发闷、像捂嘴 | 手机贴太近，近场效应吃掉一部分 500–2k（我测到质心 536→370Hz） | 退后 5cm 重录 |
| 中英混排句后半句糊 | 同句切语种，英文词后面那个词被吞 | `--prompt-en` 按句换参考音 |
| 音色逐批漂移 | 参考音分段录 / 文本没逐字对齐 | 一次录完、一份文本、一个 prompt，然后冻结 |
| 句内莫名短停顿 | 长句被模型再切段后直拼 | 单段 ≤55 字（`MAX_CHARS=55`），或切掉接缝 |
| 沙、嘶声 | 参考音本身带气声；声码器 6–8k 嘶声 | 先换中性参考音；再轻度 afftdn + 压缩，别重 EQ |
| 合成比预期慢很多 | CPU 被别的任务占用；模型加载是固定成本 | 后台跑，按「4 分钟旁白 20–35 分钟」排期 |

## 7 交付与合规

- 试听用 24kHz 单声道 ogg（语音气泡），成品交 48kHz/24bit WAV 文件。
- 发布必须标「AI 生成」；克隆他人声音需书面许可，本 Skill 只应使用自己的录音。
- **包里不带任何音频**：没有录音、没有音色 prompt、没有试听。作者本人的声音刻意不公开；
  判断效果的办法是自己拿十秒切片跑一遍（第 5 节有两条命令）。
- 本目录不含私人录音、音色 prompt 文件、凭据或私有绝对路径；`scripts/check_no_private.sh` 六项全绿才允许发布。
