#!/usr/bin/env python3
"""把一段真声录音做成 cosyvoice.cpp 的 prompt（音色）文件。

用法：
  python scripts/make_prompt.py --audio R.wav --text "与录音逐字一致的文本" --out prompt_xxx.gguf
  python scripts/make_prompt.py --audio R.wav --text-file R.text --out prompt_xxx.gguf --name my-voice

要点（踩过的坑）：
  - 文本必须与音频**逐字一致**，否则音色明显退化；
  - 参考音 5–12s（8–10s 最佳），单人、干净、无背景音乐；
  - 只传音频不传文本 = 出不来，这里直接拦住；
  - 输出 .gguf 只有 120–170 KB，秒级生成，不需要跑模型。
全程本地：录音不出机器。
"""
import argparse, os, subprocess, sys, time

WORK = os.path.expanduser(os.environ.get("VOICE_CLONE_HOME", "~/voice-clone"))
CPP = os.path.expanduser(os.environ.get("VOICE_CLONE_ENGINE", f"{WORK}/engine"))
CLI = f"{CPP}/cosyvoice-cli"
TOKENIZER = os.environ.get("VOICE_CLONE_TOKENIZER", f"{CPP}/frontend/speech_tokenizer_v3.onnx")
CAMPLUS = os.environ.get("VOICE_CLONE_CAMPLUS", f"{CPP}/frontend/campplus.onnx")


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "format=duration:stream=sample_rate,channels",
                          "-of", "default=nw=1", path],
                         capture_output=True, text=True).stdout
    d = {}
    for ln in out.strip().splitlines():
        k, _, v = ln.partition("=")
        d[k] = v
    return float(d.get("duration", 0)), int(d.get("sample_rate", 0)), int(d.get("channels", 0))


def peak(path):
    r = subprocess.run(["ffmpeg", "-v", "info", "-i", path, "-af", "volumedetect",
                        "-f", "null", "-"], capture_output=True, text=True)
    for ln in r.stderr.splitlines():
        if "max_volume" in ln:
            return ln.split("max_volume:")[1].strip()
    return "?"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", required=True, help="参考录音（wav/m4a 皆可，内部不转码，直接喂前端）")
    ap.add_argument("--text", help="与录音逐字一致的文本")
    ap.add_argument("--text-file", help="同上，从文件读（推荐：每段录音配一个 .text）")
    ap.add_argument("--out", required=True, help="输出 .gguf 路径")
    ap.add_argument("--name", default="", help="音色 id，写进输出日志，便于台账")
    a = ap.parse_args()

    text = (a.text or "").strip()
    if not text and a.text_file:
        text = open(a.text_file, encoding="utf-8").read().strip()
    if not text:
        sys.exit("缺 --text/--text-file：参考文本必须与录音逐字一致，不能省。")

    dur, sr, ch = probe(a.audio)
    print(f"[check] {os.path.basename(a.audio)}  {dur:.2f}s  {sr}Hz  {ch}ch  峰值 {peak(a.audio)}")
    if dur < 5:
        print("[warn] 参考音 <5s，音色会不稳；建议 8–10s。")
    elif dur > 15:
        print("[warn] 参考音 >15s，尾部口误/停顿会污染音色；建议 8–10s。")
    if ch > 1:
        print("[info] 多声道，前端会自己取单声道。")

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    cmd = [CLI, "--frontend-only",
           "--speech-tokenizer", TOKENIZER, "--campplus", CAMPLUS,
           "--prompt-audio", os.path.abspath(a.audio),
           "--prompt-text", text,
           "--prompt-speech-output", os.path.abspath(a.out)]
    t0 = time.time()
    r = subprocess.run(cmd, cwd=CPP, capture_output=True, text=True,
                       env={**os.environ, "LD_LIBRARY_PATH": "."})
    if r.returncode != 0 or not os.path.exists(a.out):
        tail = (r.stderr or r.stdout)[-800:]
        sys.exit(f"生成失败：{tail}")
    kb = os.path.getsize(a.out) / 1024
    print(f"[ok] {a.name or 'prompt'} → {a.out}  {kb:.1f} KB  用时 {time.time()-t0:.1f}s")
    print(f"     试音：python3 scripts/say_voice.py --prompt {a.out} --text \"测试一句。\" --out smoke_{a.name or 'x'}")


if __name__ == "__main__":
    main()
