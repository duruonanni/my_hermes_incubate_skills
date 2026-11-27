#!/usr/bin/env bash
# Voice Clone Offline — 安装器
#   引擎（cosyvoice.cpp 官方 release）+ libggml + 模型 + 前端 ONNX + 环境体检
#
# 用法：
#   bash install.sh                 # 装到 ~/voice-clone
#   VOICE_CLONE_HOME=~/vc bash install.sh
#   bash install.sh --skip-model    # 只装引擎（模型换机器时复用已有文件）
#   MIRROR=hf bash install.sh       # 模型走 Hugging Face（默认 ModelScope）
#
# 平台：只在 Linux x86_64（CPU）上验证过。macOS / Windows 请等验证，脚本会直接退出而不是装一半。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"   # 必须在任何 cd 之前取；用 dirname "$0" 会在 cd 后失效
WORK="${VOICE_CLONE_HOME:-$HOME/voice-clone}"
MIRROR="${MIRROR:-modelscope}"
QUANT="${QUANT:-Q8_0}"
SKIP_MODEL=0
for a in "$@"; do
  case "$a" in
    --skip-model) SKIP_MODEL=1 ;;
    *) echo "未知参数：$a"; exit 2 ;;
  esac
done

REL="v0.2.1"
MS="https://modelscope.cn/models/Lourdle/Fun-CosyVoice3-0.5B-2512-GGUF/resolve/master"
HF="https://huggingface.co/Lourdle/Fun-CosyVoice3-0.5B-2512-GGUF/resolve/main"
if [ "$MIRROR" = "hf" ]; then BASE="$HF"; else BASE="$MS"; fi

uname_s="$(uname -s)"; uname_m="$(uname -m)"
if [ "$uname_s/$uname_m" != "Linux/x86_64" ]; then
  echo "未支持平台：$uname_s/$uname_m。本安装器只在 Linux x86_64（CPU）上验证过，"
  echo "macOS 需要另写 .dylib 处理，暂不支持；Windows 请在 WSL2 里跑（内核报 Linux，可能可用但未验证）。"
  exit 1
fi
ASSET="cosyvoice-81ce60c-linux-x86_64-ffmpeg.tgz"
GGML="llama-b12469-bin-ubuntu-x64.tar.gz"

# 先验前置命令：缺一个就别下 2 GB 才发现
miss=""
for c in python3 curl tar ffmpeg ffprobe; do command -v "$c" >/dev/null 2>&1 || miss="$miss $c"; done
if [ -n "$miss" ]; then
  echo "缺前置命令：$miss"
  echo "Debian/Ubuntu：sudo apt install -y ffmpeg curl tar python3（提示：官方 skills 安全扫描会因 sudo 字样扣分，属正常）"
  exit 1
fi

mkdir -p "$WORK/engine" "$WORK/prompts" "$WORK/recording" "$WORK/out"
cd "$WORK/engine"

# 下载到 .part 再原子改名：中断留下的残包不会被下次当成"已下载"
fetch() {  # fetch <url> <out> <最小字节>
  local url="$1" out="$2" min="${3:-1024}"
  if [ -f "$out" ] && [ "$(stat -c%s "$out")" -ge "$min" ]; then
    echo "   已有 $(basename "$out")，跳过"
    return 0
  fi
  rm -f "$out.part"
  curl -fL --retry 3 --retry-delay 2 -o "$out.part" "$url"
  local got; got="$(stat -c%s "$out.part")"
  if [ "$got" -lt "$min" ]; then
    rm -f "$out.part"
    echo "   下载不完整（$got 字节，期望 ≥$min）：$url"
    return 1
  fi
  if [[ "$out" == *.gguf ]]; then
    head -c 4 "$out.part" | grep -q GGUF || { rm -f "$out.part"; echo "   不是合法 GGUF（头部校验失败）：$out"; return 1; }
  fi
  mv "$out.part" "$out"
  echo "   OK $(basename "$out") $((got/1024/1024)) MB  sha256=$(sha256sum "$out" | cut -c1-16)…"
}

echo "== 1/4 引擎：cosyvoice.cpp $REL"
fetch "https://github.com/Lourdle/cosyvoice.cpp/releases/download/$REL/$ASSET" cv3.tgz 10000000
tar xzf cv3.tgz && rm -f cv3.tgz && chmod +x cosyvoice-cli

echo "== 2/4 libggml：llama.cpp b12469（release 包里不带，必须单独取）"
fetch "https://github.com/ggml-org/llama.cpp/releases/download/b12469/$GGML" ggml.tgz 10000000
mkdir -p .ggml && tar xzf ggml.tgz -C .ggml && rm -f ggml.tgz
find .ggml -name 'libggml*' -exec cp -a {} . \; 2>/dev/null || true
rm -rf .ggml
ls libggml.so* >/dev/null 2>&1 || { echo "libggml 没拷出来，检查 tar 包内容"; exit 1; }
LD_LIBRARY_PATH=. ./cosyvoice-cli --list-backends | tail -3

if [ "$SKIP_MODEL" = "1" ]; then
  echo "== 3/4 跳过模型下载（--skip-model）"
else
  echo "== 3/4 模型：CosyVoice3-2512 $QUANT + 前端 ONNX（约 2 GB）"
  fetch "$BASE/CosyVoice3-2512_$QUANT.gguf" "CosyVoice3-2512_$QUANT.gguf" 500000000
  mkdir -p frontend
  fetch "$BASE/frontend-onnx/campplus.onnx" frontend/campplus.onnx 20000000
  fetch "$BASE/frontend-onnx/speech_tokenizer_v3.onnx" frontend/speech_tokenizer_v3.onnx 500000000
  ls -lh "CosyVoice3-2512_$QUANT.gguf" frontend/
fi

echo "== 4/4 自检"
LD_LIBRARY_PATH=. ./cosyvoice-cli --list-backends >/dev/null && echo "engine OK"

echo
echo "== 环境体检（缺什么会直接说，--fix 自动补 pip 依赖与目录）"
cd "$SCRIPT_DIR"
export VOICE_CLONE_HOME="$WORK"
if ! python3 scripts/doctor.py --fix; then
  echo
  if [ "$SKIP_MODEL" = "1" ] && [ ! -f "$WORK/engine/frontend/campplus.onnx" ]; then
    echo "说明：这次用了 --skip-model，但前端 ONNX 也缺。把 engine/frontend/ 下的"
    echo "     campplus.onnx 与 speech_tokenizer_v3.onnx 一起拷过来，或者不加 --skip-model 重跑。"
  fi
  echo "安装完成，但环境还有缺口（见上面 FAIL 行），按它给的命令补完再开工。"
  exit 1
fi

echo
echo "装好了。下一步（相对路径均以本 Skill 目录为基准）："
echo "  1) 录一段 3.5–4 分钟（一次念完），wav + 逐字文本放 $WORK/recording/"
echo "  2) python3 scripts/segment_reference.py $WORK/recording/take.wav $WORK/work --ref 7 --ref-name zh"
echo "       （导出 ref_zh.wav；加 --asr 会写 ref_zh.asr-draft.txt 初稿，改完另存 ref_zh.txt 再用）"
echo "  3) python3 scripts/make_prompt.py --audio $WORK/work/refs/ref_zh.wav \\"
echo "       --text-file $WORK/work/refs/ref_zh.txt --out $WORK/prompts/my-voice.gguf"
echo "  4) python3 scripts/say_voice.py --prompt $WORK/prompts/my-voice.gguf --text \"先试一句。\" --out smoke"
