#!/usr/bin/env python3
"""手机长录音 → 参考音体检 + 自动切段 + 建 24kHz/-3dBFS 参考音。

用法:
    python segment_reference.py REC.wav WORKDIR [--asr] [--min 0.5] [--ref 3] [--ref-name zh]

输出:
    WORKDIR/takes/uNN.wav      每段（带 0.2s 静音边，便于单独跑 ASR）
    WORKDIR/segments.json      段列表 + 每段时长
    WORKDIR/report.txt         声道 SNR / 峰值 / 每段时长 / 谱质心
    WORKDIR/refs/ref_<name>.wav 由 --ref i 导出的参考音（24kHz / -3dBFS，可直接喂 make_prompt.py）

设计要点（踩过的坑）:
  - 手机录音常是立体声且左右增益差几 dB；**取更响的声道，不要相加**（相加会梳状滤波）。
  - 切句阈值 = 底噪百分位 + 10dB，合并间隙 0.45s，丢弃 <0.5s 碎片（清嗓/咳嗽/重读碎片）。
  - 谱质心是最有用的单一指标：<440Hz 的参考音克隆出来必暗，应让用户重录而不是后期提亮。
"""
import json, os, subprocess, sys
import numpy as np
import soundfile as sf


def frame_rms(x, sr, hop_s=0.01):
    hop = max(1, int(hop_s * sr)); n = len(x) // hop
    if n == 0:
        return np.array([-120.0])
    fr = x[: n * hop].reshape(n, hop)
    return 20 * np.log10(np.maximum(np.sqrt((fr ** 2).mean(1)), 1e-12))


def centroid_and_bands(x, sr):
    win = 2048; hop = 1024
    frames = [x[i:i + win] * np.hanning(win) for i in range(0, len(x) - win, hop)
              if np.sqrt((x[i:i + win] ** 2).mean()) > 0.006]
    if not frames:
        return {}
    S = np.abs(np.fft.rfft(np.array(frames), axis=1)) ** 2
    f = np.fft.rfftfreq(win, 1 / sr)
    tot = S.sum(1) + 1e-12

    def band(lo, hi):
        m = (f >= lo) & (f < hi)
        return float(np.median(S[:, m].sum(1) / tot) * 100)

    return dict(centroid=round(float(np.median((S * f).sum(1) / tot))),
                b500_2k=round(band(500, 2000), 1), b2k_4k=round(band(2000, 4000), 1))


def trim(a, sr, keep=0.10, thr=-45):
    r = frame_rms(a, sr)
    v = np.where(r > thr)[0]
    if len(v) == 0:
        return a
    return a[max(0, int(v[0] * 0.01 * sr) - int(keep * sr)): min(len(a), int(v[-1] * 0.01 * sr) + int(keep * sr))]


def make_ref(src, dst, sr_target=24000):
    a, sr = sf.read(src, dtype="float32", always_2d=False)
    if a.ndim > 1:
        a = a.mean(1)
    a = trim(a, sr)
    tmp = dst + ".tmp.wav"
    sf.write(tmp, a, sr, subtype="FLOAT")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", tmp, "-af", "highpass=f=70",
                    "-ar", str(sr_target), "-ac", "1", "-c:a", "pcm_s16le", dst], check=True)
    os.remove(tmp)
    b, sr2 = sf.read(dst, dtype="float32")
    sf.write(dst, b * (10 ** (-3 / 20) / max(np.abs(b).max(), 1e-9)), sr2, subtype="PCM_16")
    return dst


def main():
    if len(sys.argv) < 3:
        print(__doc__); sys.exit(1)
    rec, work = sys.argv[1], sys.argv[2]
    want_asr = "--asr" in sys.argv
    min_len = 0.5
    ref_pick, ref_name = None, "ref"
    if "--ref" in sys.argv:
        ref_pick = int(sys.argv[sys.argv.index("--ref") + 1])
    if "--ref-name" in sys.argv:
        ref_name = sys.argv[sys.argv.index("--ref-name") + 1]
    if "--min" in sys.argv:
        min_len = float(sys.argv[sys.argv.index("--min") + 1])
    os.makedirs(f"{work}/takes", exist_ok=True)
    os.makedirs(f"{work}/refs", exist_ok=True)

    x, sr = sf.read(rec, dtype="float32", always_2d=True)
    lines = [f"file={rec}", f"dur={len(x)/sr:.2f}s sr={sr} ch={x.shape[1]}"]
    ch_stats = []
    for c in range(x.shape[1]):
        r = frame_rms(x[:, c], sr)
        floor = float(np.percentile(r, 10)); speech = float(np.median(r[r > np.percentile(r, 70)]))
        ch_stats.append((speech - floor, c, floor, speech))
        lines.append(f"ch{c}: floor={floor:.1f} speech={speech:.1f} SNR={speech-floor:.1f} "
                     f"peak={20*np.log10(max(np.abs(x[:,c]).max(),1e-9)):.1f}")
    ch = max(ch_stats)[1]
    m = x[:, ch]
    lines.append(f"used_ch={ch} (取更响声道，不相加)")

    r = frame_rms(m, sr)
    floor = float(np.percentile(r, 10)); thr = max(floor + 10, -50)
    voiced = r > thr
    segs, st = [], None
    for i, v in enumerate(voiced):
        if v and st is None:
            st = i
        if not v and st is not None:
            segs.append([st * 0.01, i * 0.01]); st = None
    if st is not None:
        segs.append([st * 0.01, len(voiced) * 0.01])
    merged = []
    for s, e in segs:
        if merged and s - merged[-1][1] < 0.45:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    merged = [(round(s, 2), round(e, 2)) for s, e in merged if e - s >= min_len]

    lines.append(f"thr={thr:.1f}dB gaps=0.45s min_len={min_len}s segments={len(merged)}")
    for i, (s, e) in enumerate(merged, 1):
        a = m[int(s * sr):int(e * sr)]
        pad = np.zeros(int(0.2 * sr), np.float32)
        out = f"{work}/takes/u{i:02d}.wav"
        sf.write(out, np.concatenate([pad, a, pad]), sr, subtype="PCM_16")
        st2 = centroid_and_bands(a, sr)
        lines.append(f"u{i:02d} {s:6.2f}-{e:6.2f} {e-s:5.2f}s "
                     f"centroid={st2.get('centroid','?')} b500_2k={st2.get('b500_2k','?')} "
                     f"b2k_4k={st2.get('b2k_4k','?')}")
    json.dump({"used_ch": ch, "segments": merged}, open(f"{work}/segments.json", "w"), indent=1)

    asr_txt = {}
    if want_asr:
        try:
            import tempfile
            from faster_whisper import WhisperModel
            am = WhisperModel("base", device="cpu", compute_type="int8", cpu_threads=4)
            for i in range(1, len(merged) + 1):
                src = f"{work}/takes/u{i:02d}.wav"
                tmp16 = os.path.join(tempfile.gettempdir(), f"asr_{i:02d}_16k.wav")
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-ar", "16000",
                                "-ac", "1", tmp16], check=True)
                pcm, _ = sf.read(tmp16, dtype="float32")   # 喂数组，不喂路径：绕过 PyAV 版本坑
                segs2, info = am.transcribe(pcm, language=None, beam_size=5)
                txt = " ".join(s.text.strip() for s in segs2)
                asr_txt[i] = txt
                lines.append(f"ASR u{i:02d} ({info.language} {info.language_probability:.2f}) {txt}")
        except Exception as e:
            lines.append(f"ASR skipped: {e!r}")

    lines.append("\n选参考音：谱质心 ≥500Hz 最好（亮），≤440Hz 请让用户重录；"
                 "同一批里挑最亮且 b500_2k 最高的那一遍，别挑最暗的。")
    report = "\n".join(lines)
    open(f"{work}/report.txt", "w").write(report)
    print(report)
    if ref_pick:
        src = f"{work}/takes/u{ref_pick:02d}.wav"
        dst = f"{work}/refs/ref_{ref_name}.wav"
        make_ref(src, dst)
        print(f"\n参考音已导出：{dst}  ← 用它跑 scripts/make_prompt.py（文本要逐字对上这一段）")
        if ref_pick in asr_txt:
            draft = f"{work}/refs/ref_{ref_name}.asr-draft.txt"
            open(draft, "w", encoding="utf-8").write(asr_txt[ref_pick] + "\n")
            print(f"ASR 初稿已写出：{draft}")
            print("  ASR 只是初稿（同音字/数字/英文词都会错）——对着音频逐字改，改完另存成")
            print(f"  {work}/refs/ref_{ref_name}.txt 再喂 make_prompt.py，别直接用初稿。")
        else:
            print(f"没有 ASR 结果，请手写 {work}/refs/ref_{ref_name}.txt（一个字都不能差）")
    else:
        print("\n建参考音：python3 scripts/segment_reference.py REC.wav WORK --ref 7 --ref-name zh")
        print("          （把 7 换成 report.txt 里谱质心最高、停顿干净的那一段）")


if __name__ == "__main__":
    main()
