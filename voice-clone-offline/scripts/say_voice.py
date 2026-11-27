#!/usr/bin/env python3
"""Voice Clone Offline 出片入口：稿子 → 分句 → 合成 → 后处理 → 整轨/SRT/时间轴/报告

用法：
  python scripts/say_voice.py --script 稿子.md --out ep03
  python scripts/say_voice.py --text "单句测试" --out test1
  python scripts/say_voice.py --script 稿子.md --out ep03 --dry-run   # 只打印分句与注音结果

约定：
  - 稿子里以「旁白：」开头的行会被读出；也接受「**1.** 文本」这种编号行
  - 全局注音表在 assets/pronunciation.json，spoken（送模型）与 display（字幕）分离
  - 引擎/模型路径可用环境变量覆盖：VOICE_CLONE_HOME / VOICE_CLONE_ENGINE / VOICE_CLONE_MODEL / VOICE_CLONE_PROMPT
"""
import argparse, json, os, re, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # skill 目录
WORK = os.path.expanduser(os.environ.get("VOICE_CLONE_HOME", "~/voice-clone"))   # 引擎/模型/成品放这里
CPP = os.path.expanduser(os.environ.get("VOICE_CLONE_ENGINE", f"{WORK}/engine"))
MODEL = os.path.expanduser(os.environ.get("VOICE_CLONE_MODEL", f"{CPP}/CosyVoice3-2512_{os.environ.get('QUANT', 'Q8_0')}.gguf"))
PROMPT_DIR = os.path.expanduser(os.environ.get("VOICE_CLONE_PROMPTS", f"{WORK}/prompts"))
DEFAULT_PROMPT = os.environ.get("VOICE_CLONE_PROMPT", f"{PROMPT_DIR}/my-voice.gguf")
THREADS = os.environ.get("VOICE_CLONE_THREADS", "8")
STEPS = os.environ.get("VOICE_CLONE_STEPS", "4")   # 扩散步数：4 步 RTF 4.18 vs 10 步 7.58，ASR 无差
PRON = os.environ.get("VOICE_CLONE_PRON", f"{ROOT}/assets/pronunciation.json")
EQ = "highpass=f=75,equalizer=f=180:t=q:w=1.0:g=-1.5,equalizer=f=3000:t=q:w=1.4:g=1.2"
LOUD = "loudnorm=I=-16:TP=-1.5:LRA=11"
MAX_CHARS = 55
GAP = 0.45


def load_pron():
    try:
        return json.load(open(PRON, encoding="utf-8")).get("map", {})
    except FileNotFoundError:
        return {}


def load_protect():
    try:
        return json.load(open(PRON, encoding="utf-8")).get("no_split", [])
    except FileNotFoundError:
        return []


PROTECT = load_protect()


# 补词：某些术语单独出现时模型会吞掉尾音（Hermes → 丢掉 s），统一补成完整形态。
# 已被完整形态跟随时跳过，避免 "Hermes Agent Agent"。
EXPAND = None


def load_expand():
    try:
        return json.load(open(PRON, encoding="utf-8")).get("expand", {})
    except FileNotFoundError:
        return {}


def apply_expand(text, rules):
    spoken, used = text, []
    for k, v in rules.items():
        # 只在「句末/分句末」补词：Hermes 后面紧跟中文标点或到句尾时，模型会吞掉 s。
        # 句中（后接中文词）不加，避免把全片每一处 Hermes 都改口。
        new = re.sub(rf"\b{re.escape(k)}\b(?=\s*[，。？！、]|\s*$)", v, spoken, flags=re.IGNORECASE)
        if new != spoken:
            used.append(f"{k}→{v}(补词)")
            spoken = new
    return spoken, used


def apply_pron(text, table):
    spoken, used = text, []
    protect = set(PROTECT)
    for k, v in sorted(table.items(), key=lambda x: -len(x[0])):
        if k in protect:                            # no_split：按词连读，原样保留
            continue
        if re.fullmatch(r"[A-Za-z]+", k):          # 纯英文词用词边界，避免 MAIL 里的 AI 被替换
            # 大小写不敏感：稿子里 Nuc / nuc / NUC 混写很常见（Nuc 曾被读成 "napi"）
            new = re.sub(rf"\b{re.escape(k)}\b", v, spoken, flags=re.IGNORECASE)
        else:
            new = spoken.replace(k, v)
        if new != spoken:
            used.append(f"{k}→{v}")
            spoken = new
    return spoken, used


def split_long(text, maxc=MAX_CHARS):
    parts = [s for s in re.split(r"(?<=[。！？；])", text) if s.strip()]
    out, cur = [], ""
    for s in parts:
        if len(cur) + len(s) <= maxc or not cur:
            cur += s
        else:
            out.append(cur); cur = s
    if cur:
        out.append(cur)
    return out


def parse_script(path):
    lines = []
    for ln in open(path, encoding="utf-8").read().splitlines():
        s = ln.strip()
        if s.startswith("旁白："):
            lines.append(s.split("旁白：", 1)[1].strip())
        elif re.match(r"^\*\*\d+\.\*\*\s", s):
            lines.append(re.sub(r"^\*\*\d+\.\*\*\s*", "", s).strip())
    return [l for l in lines if l]


def synth(text, out_path, prompt):
    cmd = [f"{CPP}/cosyvoice-cli", "--model", MODEL, "--prompt-speech", prompt,
           "--text", text, "--threads", THREADS,
           "--disable-fast-split", "--disable-text-splitting",
           "--diffusion-steps", STEPS, "--output", out_path]
    r = subprocess.run(cmd, cwd=CPP, capture_output=True, text=True,
                       env={**os.environ, "LD_LIBRARY_PATH": "."})
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-600:] or "cosyvoice-cli 失败")


def measure_loudness(path):
    """返回 (integrated LUFS, true peak dBFS)，用 ebur128 的最终汇总行。"""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", path, "-af", "ebur128=peak=true",
                        "-f", "null", "-"], capture_output=True, text=True)
    lufs = peak = "?"
    for ln in r.stderr.splitlines():
        s = ln.strip()
        if s.startswith("I:") and "LUFS" in s:
            lufs = s.split()[1]
        elif s.startswith("Peak:") and "dBFS" in s:
            peak = s.split()[1]
    return lufs, peak


def loudnorm_two_pass(src, target="I=-16:TP=-1.5:LRA=11"):
    """短轨单遍收不准（实测 8.9s 轨只到 -16.2 LUFS / 峰值 -2.2），必须先测再套。"""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", src, "-af",
                        f"loudnorm={target}:print_format=json", "-f", "null", "-"],
                       capture_output=True, text=True)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S)
    if not m:
        return target
    d = json.loads(m.group(0))
    return (f"loudnorm={target}:measured_I={d['input_i']}:measured_TP={d['input_tp']}:"
            f"measured_LRA={d['input_lra']}:measured_thresh={d['input_thresh']}:"
            f"offset={d['target_offset']}")


def ff(src, dst, af):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-af", af,
                    "-ar", "48000", "-c:a", "pcm_s24le", dst], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script")
    ap.add_argument("--text")
    ap.add_argument("--out", required=True, help="输出目录名，落在 out/rounds/<out>/")
    ap.add_argument("--prompt", default=DEFAULT_PROMPT)
    ap.add_argument("--prompt-en", default=None,
                    help="含拉丁字母的句子用它（中英混读会崩，按句换参考音是唯一可靠做法）")
    ap.add_argument("--gap", type=float, default=GAP)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    table = load_pron()
    EXPAND = load_expand()
    raw_lines = [a.text] if a.text else parse_script(a.script)
    if not raw_lines:
        sys.exit("没找到文本：用 --script（含「旁白：」行）或 --text")

    plan = []
    for i, line in enumerate(raw_lines, 1):
        for j, seg in enumerate(split_long(line), 1):
            spoken, used = apply_expand(seg, EXPAND)
            spoken2, used2 = apply_pron(spoken, table)
            spoken, used = spoken2, used + used2
            plan.append({"id": f"l{i:02d}_{j}", "display": seg, "spoken": spoken, "pron": used})

    if a.dry_run:
        for p in plan:
            kept = [w for w in PROTECT if w in p['display']]
            tag = [f"{'，'.join(p['pron'])}"] if p['pron'] else []
            if kept:
                tag.append("连读不拆:" + "/".join(kept))
            print(f"{p['id']} 注音{('[' + '，'.join(tag) + ']') if tag else '无'}  {p['spoken'][:40]}")
        return

    outdir = os.path.join(WORK, "out", "rounds", a.out)
    os.makedirs(outdir, exist_ok=True)
    import numpy as np, soundfile as sf

    t0 = time.time(); pieces = []; timing = []; cur = 0.0
    for p in plan:
        raw = f"{outdir}/{p['id']}_raw.wav"; norm = f"{outdir}/{p['id']}.wav"
        use = a.prompt
        if a.prompt_en and re.search(r"[A-Za-z]", p["spoken"]):
            use = a.prompt_en
        t1 = time.time(); synth(p["spoken"], raw, use); gen = time.time() - t1
        ff(raw, norm, EQ)
        d = sf.info(norm).duration
        pieces.append(norm)
        timing.append({"id": p["id"], "display": p["display"], "spoken": p["spoken"],
                       "pron": p["pron"], "dur": round(d, 2),
                       "start": round(cur, 2), "end": round(cur + d, 2),
                       "gen_s": round(gen, 1), "rtf": round(gen / max(d, .01), 2)})
        cur += d + a.gap
        print(f"{p['id']} {d:5.2f}s RTF {gen/max(d,.01):4.1f}  {p['display'][:24]}", flush=True)

    segs = []
    for f in pieces:
        x, _ = sf.read(f, dtype="float32", always_2d=True)
        segs.append(x.mean(1) if x.shape[1] > 1 else x[:, 0])
        segs.append(np.zeros(int(a.gap * 48000), dtype=np.float32))
    sf.write(f"{outdir}/full_raw.wav", np.concatenate(segs[:-1]), 48000, subtype="PCM_24")
    track = f"{outdir}/full_track.wav"
    ff(f"{outdir}/full_raw.wav", track, loudnorm_two_pass(f"{outdir}/full_raw.wav"))
    lufs, peak = measure_loudness(track)
    print(f"整轨 {lufs} LUFS / 峰值 {peak} dBFS", flush=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", track, "-c:a", "libopus",
                    "-b:a", "96k", f"{outdir}/full_track.ogg"], check=True)

    def ts(t):
        return f"{int(t//3600):02d}:{int(t%3600//60):02d}:{t%60:06.3f}".replace(".", ",")

    srt, idx = [], 1
    for t in timing:
        parts = [x for x in re.split(r"(?<=[，。！？；：])", t["display"]) if x.strip()]
        span = t["end"] - t["start"]; total = sum(len(x) for x in parts) or 1; c = t["start"]
        for part in parts:
            d = span * len(part) / total
            srt.append(f"{idx}\n{ts(c)} --> {ts(min(c+d, t['end']))}\n{part.strip()}\n"); idx += 1; c += d
    open(f"{outdir}/subs.srt", "w", encoding="utf-8").write("\n".join(srt))
    json.dump(timing, open(f"{outdir}/timing.json", "w"), ensure_ascii=False, indent=1)

    total = sf.info(track).duration
    rep = [f"# 音色出片报告 · {a.out}", "",
           f"- 段数 {len(timing)}｜时长 {total:.1f}s｜耗时 {time.time()-t0:.0f}s｜成本 ¥0（全本地）",
           f"- 参考音 `{os.path.basename(a.prompt)}`" +
           (f" / 英文 `{os.path.basename(a.prompt_en)}`" if a.prompt_en else "") +
           f"｜扩散步数 {STEPS}｜EQ 温补｜两遍 loudnorm 到 {LOUD}", "",
           "| # | 时长 | RTF | 注音 | 文本 |", "|---|---|---|---|---|"]
    for t in timing:
        rep.append(f"| {t['id']} | {t['dur']}s | {t['rtf']} | {'，'.join(t['pron']) or '—'} | {t['display'][:26]} |")
    rep += ["", "## 文件", "- `full_track.wav` 整轨 48k/24bit｜`full_track.ogg` 试听",
            "- `l*.wav` 分句｜`subs.srt` 字幕｜`timing.json` 时间轴", "",
            "> 发布请标注「AI 生成」。注音表在 assets/pronunciation.json，发现读错就往里加一条。"]
    open(f"{outdir}/REPORT.md", "w", encoding="utf-8").write("\n".join(rep))
    print(f"\n完成：{track}\n报告：{outdir}/REPORT.md")


if __name__ == "__main__":
    main()
