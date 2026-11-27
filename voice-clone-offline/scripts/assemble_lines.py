#!/usr/bin/env python3
"""拼轨 + 两遍 loudnorm + ebur128 自检 + 导 ogg。

用法：
python assemble_lines.py --files l1.wav l2.wav l3.wav --gaps 0.8 0.45 --out delivery/demo
python assemble_lines.py --dir run1 --pattern 'proc_zh_l*.wav' --out delivery/zh

每行文件按传入/排序顺序拼接；先逐行 trim 首尾静音、峰值降到 -3dBFS，
再按 --chain（默认 L：只高通 75 + 3:1 压缩，领导规格）处理，最后两遍 loudnorm。
输出：<out>.wav (48kHz/24bit) + <out>.ogg (libopus 72k 单声道，飞书试听用)。
"""
import argparse, glob, json, os, re, subprocess, sys
import numpy as np
import soundfile as sf

CHAIN = {
    "L": "highpass=f=75,acompressor=threshold=-18dB:ratio=3:attack=8:release=180",
    "none": "anull",
}


def run(cmd, capture=False):
    r = subprocess.run(cmd, check=True, capture_output=capture, text=capture)
    return r.stderr if capture else ""


def trim(a, sr, keep=0.06, thr_db=-45.0):
    hop = int(0.01 * sr)
    n = len(a) // hop
    r = 20 * np.log10(np.maximum(np.sqrt((a[: n * hop].reshape(n, hop) ** 2).mean(1)), 1e-12))
    v = np.where(r > thr_db)[0]
    if len(v) == 0:
        return a
    s = max(0, int(v[0] * 0.01 * sr) - int(keep * sr))
    e = min(len(a), int(v[-1] * 0.01 * sr) + int(keep * sr))
    return a[s:e]


def prep(path, out_wav, chain, sr=48000):
    a, in_sr = sf.read(path, dtype="float32", always_2d=False)
    if a.ndim > 1:
        a = a.mean(1)
    a = trim(a, in_sr)
    tmp = out_wav + ".tmp.wav"
    sf.write(tmp, a, in_sr, subtype="FLOAT")
    run(["ffmpeg", "-y", "-v", "error", "-i", tmp, "-af", chain,
         "-ar", str(sr), "-ac", "1", "-c:a", "pcm_s24le", out_wav])
    os.remove(tmp)
    b, _ = sf.read(out_wav, dtype="float32")
    peak = float(np.abs(b).max()) or 1e-9
    sf.write(out_wav, b * (10 ** (-3 / 20) / peak), sr, subtype="PCM_24")
    return out_wav


def loudnorm_2pass(src, dst, i=-16.0, tp=-1.5, lra=11.0):
    base = f"loudnorm=I={i}:TP={tp}:LRA={lra}"
    err = run(["ffmpeg", "-hide_banner", "-nostats", "-i", src, "-af",
               base + ":print_format=json", "-f", "null", "-"], capture=True)
    m = re.findall(r"\{[^{}]*\}", err)
    if not m:
        raise RuntimeError("loudnorm 第一遍没拿到测量 JSON")
    d = json.loads(m[-1])
    second = (base + f":measured_I={d['input_i']}:measured_TP={d['input_tp']}"
              f":measured_LRA={d['input_lra']}:measured_thresh={d['input_thresh']}"
              f":offset={d['target_offset']}:linear=true")
    run(["ffmpeg", "-y", "-v", "error", "-i", src, "-af", second,
         "-ar", "48000", "-c:a", "pcm_s24le", dst])
    return d


def report(path):
    err = run(["ffmpeg", "-hide_banner", "-nostats", "-i", path,
               "-af", "ebur128=peak=true", "-f", "null", "-"], capture=True)
    i = re.findall(r"I:\s+(-?[\d.]+) LUFS", err)
    p = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", err)
    a, sr = sf.read(path, dtype="float32")
    return dict(dur=round(len(a) / sr, 2), lufs=float(i[-1]) if i else None,
                peak=float(p[-1]) if p else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--files", nargs="*", default=None)
    ap.add_argument("--dir")
    ap.add_argument("--pattern", default="*.wav")
    ap.add_argument("--gaps", nargs="*", type=float, default=[0.45])
    ap.add_argument("--out", required=True)
    ap.add_argument("--chain", default="L", choices=list(CHAIN))
    ap.add_argument("--speed", type=float, default=1.0, help="整轨 tempo（>1 更快）")
    args = ap.parse_args()

    files = args.files or sorted(glob.glob(os.path.join(args.dir, args.pattern)))
    files = [f for f in files if f.endswith(".wav") and "_raw" not in f]
    if len(files) < 1:
        sys.exit("没找到输入 wav")
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    work = args.out + "_lines"
    os.makedirs(work, exist_ok=True)

    parts, sr = [], 48000
    for k, f in enumerate(files):
        p = prep(f, os.path.join(work, f"l{k + 1:02d}.wav"), CHAIN[args.chain])
        a, sr = sf.read(p, dtype="float32")
        parts.append(a)
        if k < len(files) - 1:
            g = args.gaps[min(k, len(args.gaps) - 1)]
            parts.append(np.zeros(int(g * sr), np.float32))

    raw = args.out + "_raw.wav"
    sf.write(raw, np.concatenate(parts), sr, subtype="PCM_24")
    src = raw
    if abs(args.speed - 1.0) > 1e-3:
        sp = args.out + "_speed.wav"
        run(["ffmpeg", "-y", "-v", "error", "-i", raw, "-af",
             f"rubberband=tempo={args.speed}", "-c:a", "pcm_s24le", sp])
        src = sp

    loudnorm_2pass(src, args.out + ".wav")
    run(["ffmpeg", "-y", "-v", "error", "-i", args.out + ".wav", "-c:a", "libopus",
         "-b:a", "72k", "-ac", "1", args.out + ".ogg"])
    info = report(args.out + ".wav")
    print(json.dumps(dict(out=args.out, files=len(files), **info), ensure_ascii=False))
    if info["peak"] is not None and info["peak"] > -1.0:
        print("警告：峰值高于 -1dBTP，检查 loudnorm 第二遍参数", file=sys.stderr)
    os.remove(raw)
    if src != raw:
        os.remove(src)


if __name__ == "__main__":
    main()
