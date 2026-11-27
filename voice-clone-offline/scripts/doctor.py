#!/usr/bin/env python3
"""环境体检：装完第一件事就跑这个。

  python3 scripts/doctor.py          # 只看，不改任何东西
  python3 scripts/doctor.py --fix    # 缺什么装什么（pip 依赖、目录），装不了的说清怎么装

退出码：0 = 可以开工；1 = 有硬缺口（缺引擎/模型/ffmpeg/AVX2）

都不改配置，不动系统包；需要 sudo 的只打印命令，不代跑。
"""
import argparse
import os
import platform
import shutil
import subprocess
import sys

WORK = os.path.expanduser(os.environ.get("VOICE_CLONE_HOME", "~/voice-clone"))
ENGINE = os.path.expanduser(os.environ.get("VOICE_CLONE_ENGINE", f"{WORK}/engine"))
MODEL = os.path.expanduser(os.environ.get("VOICE_CLONE_MODEL", f"{ENGINE}/CosyVoice3-2512_{os.environ.get('QUANT', 'Q8_0')}.gguf"))
PROMPTS = os.path.expanduser(os.environ.get("VOICE_CLONE_PROMPTS", f"{WORK}/prompts"))

OK, WARN, BAD = "ok  ", "warn", "FAIL"


def physical_cores():
    """物理核（4C/8T 的 8 是线程数，报核数会误导）。"""
    try:
        seen = set()
        phys = core = None
        for line in open("/proc/cpuinfo", encoding="utf-8", errors="ignore"):
            if line.startswith("physical id"):
                phys = line.split(":")[1].strip()
            elif line.startswith("core id"):
                core = line.split(":")[1].strip()
                if phys is not None and core is not None:
                    seen.add((phys, core))
        return len(seen) or None
    except OSError:
        return None


def has_avx2():
    try:
        for line in open("/proc/cpuinfo", encoding="utf-8", errors="ignore"):
            if line.startswith("flags"):
                return " avx2 " in f" {line} "
        return None            # 非 Linux，未知
    except OSError:
        return None


def human(nbytes):
    for unit in ("B", "KB", "MB", "GB", "TB"):   # 十进制，和模型卡上的 943 MB 对得上
        if nbytes < 1000:
            return f"{nbytes:.0f}{unit}"
        nbytes /= 1000
    return f"{nbytes:.1f}PB"


def cmd_ok(cmd):
    return shutil.which(cmd) is not None


def pip_has(mod):
    return subprocess.run([sys.executable, "-c", f"import {mod}"],
                          capture_output=True).returncode == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fix", action="store_true", help="自动装缺失的 pip 依赖、建目录")
    a = ap.parse_args()

    probs, warns = [], []
    print("== 环境体检 ==")

    # 1 系统 / CPU
    cpu = platform.machine()
    osname = platform.system()
    phys = physical_cores()
    logical = os.cpu_count() or 0
    cores = phys or logical
    avx2 = has_avx2()
    threads = max(1, min(8, logical))
    shape = f"{cores} 核 / {logical} 线程" if phys else f"{logical} 线程"
    print(f"{OK if cores >= 4 else WARN} 系统     {osname} {cpu}，{shape} → 建议线程 {threads}")
    if cores < 4:
        warns.append("物理核 < 4：能跑，但会明显更慢")
    print(f"{OK if avx2 in (True, None) else BAD} AVX2     {'有' if avx2 else ('未知（非 Linux）' if avx2 is None else '缺')}")
    if avx2 is False:
        probs.append("CPU 不支持 AVX2，预编译二进制跑不起来")

    # 2 内存 / 磁盘
    try:
        mem = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3
        print(f"{OK if mem >= 8 else WARN} 内存     {mem:.1f} GB（建议 ≥8）")
        if mem < 8:
            warns.append("内存 < 8 GB：能跑但余量小，生成时别开别的重活")
    except (ValueError, OSError):
        pass
    target = WORK if os.path.isdir(WORK) else os.path.dirname(WORK)
    try:
        free = shutil.disk_usage(target).free
        print(f"{OK if free > 5 * 1024**3 else WARN} 磁盘     可用 {human(free)}（模型约 2 GB + 音频）")
        if free < 5 * 1024**3:
            warns.append("磁盘剩余 < 5 GB")
    except OSError:
        pass

    # 3 Python 与依赖
    print(f"{OK if sys.version_info >= (3, 9) else BAD} Python   {sys.version.split()[0]}")
    if sys.version_info < (3, 9):
        probs.append("Python < 3.9")
    missing = [m for m in ("numpy", "soundfile") if not pip_has(m)]
    if not missing:
        print(f"{OK} 依赖     numpy / soundfile 都在")
    else:
        print(f"{BAD} 依赖     缺 {', '.join(missing)}")
        if a.fix:
            req = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "requirements.txt")
            pkgs = ["-r", req] if os.path.isfile(req) else missing
            r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", *pkgs],
                               capture_output=True)
            if r.returncode != 0 and cmd_ok("uv"):
                print(f"{WARN} pip 不可用，改用 uv")
                r = subprocess.run(["uv", "pip", "install", "--python", sys.executable,
                                    "--quiet", *pkgs], capture_output=True)
            still = [m for m in missing if not pip_has(m)]
            if still:
                print(f"{BAD} 依赖     仍缺 {', '.join(still)}")
                probs.append("pip 依赖装不上：" + ", ".join(still) +
                             "（手动：uv pip install --python " + sys.executable + " " + " ".join(still) + "）")
            else:
                print(f"{OK} 依赖     已装好 {', '.join(missing)}")
        else:
            probs.append(f"缺 pip 依赖：{', '.join(missing)}（加 --fix 自动装）")

    for mod, why in (("faster_whisper", "--asr 逐句核对（可选）"),):
        ok = pip_has(mod)
        print(f"{OK if ok else WARN} {mod:<8} {'在' if ok else '缺'}（{why}）")

    for tool, why in (("ffmpeg", "拼接与响度处理"), ("ffprobe", "读时长")):
        ok = cmd_ok(tool)
        print(f"{OK if ok else BAD} {tool:<8} {'在' if ok else '缺'}（{why}）")
        if not ok:
            probs.append(f"缺 {tool}：Debian/Ubuntu `sudo apt install ffmpeg`，macOS `brew install ffmpeg`")

    # 4 引擎与模型
    cli = os.path.join(ENGINE, "cosyvoice-cli")
    libs = [f for f in os.listdir(ENGINE)] if os.path.isdir(ENGINE) else []
    ok_cli = os.path.isfile(cli) and os.access(cli, os.X_OK)
    ok_lib = any(f.startswith("libggml.so") for f in libs)
    print(f"{OK if ok_cli else BAD} 引擎     {cli}{'' if ok_cli else '（缺，先跑 bash install.sh）'}")
    print(f"{OK if ok_lib else BAD} libggml  {'在' if ok_lib else '缺（release 包不带，install.sh 会单独下 llama.cpp）'}")
    if not ok_cli:
        probs.append("缺 cosyvoice-cli：bash install.sh")
    if not ok_lib:
        probs.append("缺 libggml：bash install.sh")

    ok_model = os.path.isfile(MODEL)
    size = human(os.path.getsize(MODEL)) if ok_model else "-"
    print(f"{OK if ok_model else BAD} 模型     {os.path.basename(MODEL)} {size}")
    if not ok_model:
        probs.append(f"缺模型 {MODEL}：bash install.sh")
    fr = os.path.join(ENGINE, "frontend")
    for f in ("campplus.onnx", "speech_tokenizer_v3.onnx"):
        p = os.path.join(fr, f)
        ok = os.path.isfile(p)
        print(f"{OK if ok else BAD} 前端     {f} {human(os.path.getsize(p)) if ok else '缺'}")
        if not ok:
            probs.append(f"缺前端 {f}：bash install.sh")

    # 5 素材（录音与音色）
    rec = os.path.join(WORK, "recording")
    wavs = sorted(f for f in os.listdir(rec) if f.endswith((".wav", ".m4a"))) if os.path.isdir(rec) else []
    print(f"{OK if wavs else WARN} 录音     {len(wavs)} 个文件在 {rec}")
    if not wavs:
        warns.append("还没有录音：按 SKILL.md 第 1 节录 3.5–4 分钟，一次念完")
    prompts = sorted(f for f in os.listdir(PROMPTS) if f.endswith(".gguf")) if os.path.isdir(PROMPTS) else []
    print(f"{OK if prompts else WARN} 音色     {len(prompts)} 个 prompt {prompts if prompts else '（还没建：scripts/make_prompt.py）'}")

    if a.fix:
        for d in (WORK, PROMPTS, rec, os.path.join(WORK, "out")):
            os.makedirs(d, exist_ok=True)
        print(f"{OK} 目录     已确保存在：{WORK}/{{prompts,recording,out}}")

    print()
    if probs:
        print("结论：还差 %d 项才能开工" % len(probs))
        for p in probs:
            print("  - " + p)
    else:
        print("结论：环境就绪" + ("，可以开始录音/建音色" if not prompts else ""))
    for w in warns:
        print("  提示：" + w)
    return 1 if probs else 0


if __name__ == "__main__":
    raise SystemExit(main())
