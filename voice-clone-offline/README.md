# voice-clone-offline

纯离线的个人音色克隆：一段 3.5–4 分钟录音 → 一个 127 KB 的音色文件 → 用你自己的声音念稿子出整轨。只吃 CPU，不上传。

- 人读版（含试听、指标、坑）：[`voice-clone-offline.html`](voice-clone-offline.html)
- 给 AI 执行的步骤：[`SKILL.md`](SKILL.md)

## 装

```bash
bash install.sh          # 约 2 GB：引擎 + libggml + 模型 + 前端；末尾自动体检
python3 scripts/doctor.py --fix   # 之后随时可重跑；退出码 1 = 还有缺口
```

只在 **Linux x86_64** 验证过。macOS / Windows(WSL2) 未验证，安装器会直接拒绝而不是装一半。

## 两个目录，别混

| 位置 | 放什么 |
|---|---|
| 本目录（Skill） | `scripts/`、`assets/pronunciation.json`、文档 |
| `~/voice-clone/`（可用 `VOICE_CLONE_HOME` 改） | `engine/` 引擎与模型、`recording/` 你的录音、`work/` 切句结果、`prompts/` 音色、`out/` 成品 |

所有命令在本目录敲；`--audio` / `--prompt` 一律写 `~/voice-clone/...` 的绝对路径。

## 五步

1. 录 3.5–4 分钟（一次念完，详见 SKILL.md 第 1 节），wav + 逐字文本放 `~/voice-clone/recording/`
2. 切句挑片：`python3 scripts/segment_reference.py ~/voice-clone/recording/take.wav ~/voice-clone/work --ref 7 --ref-name zh`
   （产出 `work/refs/ref_zh.wav`；把这一段念的文字存成同目录 `ref_zh.txt`，一个字都不能差）
3. 建音色：`python3 scripts/make_prompt.py --audio ~/voice-clone/work/refs/ref_zh.wav --text-file <该段逐字文本> --out ~/voice-clone/prompts/my-voice.gguf`
4. 试音：`python3 scripts/say_voice.py --prompt ~/voice-clone/prompts/my-voice.gguf --text "先试一句。" --out smoke`
5. 出片：`python3 scripts/say_voice.py --prompt ... --script script.md --out ep01`

成品在 `~/voice-clone/out/rounds/<out>/`：48 kHz/24bit WAV、逐句 wav、SRT、时间轴、REPORT。

## 包里没有什么

没有模型（`install.sh` 现下）、**没有任何音频**（无录音、无音色文件、无试听）、没有凭据。
作者本人的声音刻意不公开；效果自己拿十秒切片跑一遍看。

## 许可

代码 MIT。运行时 cosyvoice.cpp（MIT）、模型 Fun-CosyVoice3-0.5B-2512（Apache-2.0）见 `LICENSE`。
