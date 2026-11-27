#!/usr/bin/env python3
"""音色体检：HNR / 分频段能量 / 谱质心 / 字间底噪。

用法：python measure_timbre.py ref.wav gen.wav [more.wav ...]
依赖：numpy, soundfile

读法：
- 500-2000Hz 占比偏低（<5%）+ 谱质心偏低 → 中频缺失（闷/沙），用 references/timbre-fix-chains.md 的 EQ 链。
- HNR 与参考音接近 → 沙哑来自本人音色，别调模型参数；HNR 明显低于参考音 → 声码器问题
  （换 fp32 模型 / 更高 num_steps 才可能改善，实测 int8 下 steps 4/8/16 无差别）。
- floor_db 只用于同响度对比：参考音 -60 以下、生成 -46~-50 即声码器嘶声。
"""
import sys
import json

import numpy as np
import soundfile as sf
from numpy.fft import rfft, rfftfreq


def load(p):
    a, sr = sf.read(p, dtype="float32", always_2d=False)
    if a.ndim > 1:
        a = a.mean(1)
    return a, sr


def hnr(a, sr, fmin=70, fmax=400):
    """自相关法 HNR（dB），只统计浊音帧。"""
    win, hop = int(0.04 * sr), int(0.02 * sr)
    lo, hi = int(sr / fmax), int(sr / fmin)
    vals = []
    for i in range(0, len(a) - win, hop):
        f = a[i:i + win]
        if np.sqrt((f ** 2).mean()) < 0.006:
            continue
        f = f - f.mean()
        ac = np.correlate(f, f, "full")[win - 1:]
        if ac[0] <= 0 or hi >= len(ac):
            continue
        r = ac[np.argmax(ac[lo:hi]) + lo] / ac[0]
        if r > 0.05:
            vals.append(10 * np.log10(r / (1 - r)))
    return (float(np.median(vals)) if vals else float("nan")), len(vals)


def spectral(a, sr):
    win, hop = 2048, 1024
    frames = [a[i:i + win] * np.hanning(win)
              for i in range(0, len(a) - win, hop)
              if np.sqrt((a[i:i + win] ** 2).mean()) > 0.006]
    if not frames:
        return {}
    S = np.abs(rfft(np.array(frames), axis=1)) ** 2
    f = rfftfreq(win, 1 / sr)
    tot = S.sum(1) + 1e-12

    def band(lo, hi):
        m = (f >= lo) & (f < hi)
        return float(np.median(S[:, m].sum(1) / tot))

    return dict(
        centroid=round(float(np.median((S * f).sum(1) / tot))),
        b0_500=round(band(0, 500) * 100, 1),
        b500_2k=round(band(500, 2000) * 100, 1),
        b2k_4k=round(band(2000, 4000) * 100, 1),
        b4k_8k=round(band(4000, 8000) * 100, 1),
        b8k_12k=round(band(8000, 12000) * 100, 1),
    )


def floor_db(a, sr):
    hop = int(0.02 * sr)
    n = len(a) // hop
    r = 20 * np.log10(np.maximum(np.sqrt((a[:n * hop].reshape(n, hop) ** 2).mean(1)), 1e-12))
    return round(float(np.percentile(r, 5)), 1)


for p in sys.argv[1:]:
    a, sr = load(p)
    h, nv = hnr(a, sr)
    print(json.dumps(dict(file=p.split("/")[-1], dur=round(len(a) / sr, 2), sr=sr,
                          hnr_db=round(h, 1), hnr_frames=nv, floor_db=floor_db(a, sr),
                          **spectral(a, sr)), ensure_ascii=False))
