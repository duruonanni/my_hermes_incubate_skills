#!/usr/bin/env python3
"""备份台账：对比最近两份快照，生成一页能看懂「昨天到底备份了什么」的文档。

由 scripts/backup.sh 在 restic backup / forget 之后调用，也可以手动跑：

  python3 scripts/ledger.py                       # 登记最新快照 + 重画 + 上传
  python3 scripts/ledger.py --init                # 只把当前快照登记为基线（首次用）
  python3 scripts/ledger.py --rebuild             # 不查快照，用已有台账重画
  python3 scripts/ledger.py --no-upload           # 只生成本地文件
  python3 scripts/ledger.py --config ~/my.conf    # 指定配置

产物（默认在 $BACKUP_WORK/docs/）：
  使用说明.md      备份说明（恢复步骤、验活方法）+ 台账
  index.html      看板 + 说明 + 台账（浏览器打开）
  备份台账.md      逐日台账纯文本版
  ledger.json     机器可读（供监控/后续分析）

restic 自己的 forget 输出只回答「删了几份」，回答不了「昨天新增了什么、哪几份被删」。
台账补的就是这一块：新增/改动/删除的文件、删掉的旧快照、仓库与云盘余量。
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from datetime import datetime, timezone

MAX_RUNS = 60          # 台账保留天数（超出丢最老的）
BIG_BATCH = 20         # 新增文件超过这个数，按目录汇总，别把一页塞满


# ---------------------------------------------------------------- 配置与环境
def load_conf(path: str) -> dict:
    """读 KEY=VALUE 形式的 shell 配置：去引号、展开 $HOME，不做 shell 执行。"""
    conf: dict[str, str] = {}
    if not os.path.isfile(path):
        sys.exit(f"找不到配置文件：{path}")
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        conf[k.strip()] = os.path.expandvars(v)
    return conf


def run(cmd: list[str], timeout: int = 3600, env: dict | None = None) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError:
        return 127, f"命令不存在：{cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, f"超时：{' '.join(cmd[:3])}"


def human(n) -> str:
    if n is None:
        return "—"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def parse_time(s: str) -> datetime:
    s = s.replace("Z", "+00:00")
    dt = datetime.fromisoformat(s)
    return dt.astimezone()


class Env:
    def __init__(self, conf: dict):
        base = os.path.expanduser("~")
        self.work = conf.get("BACKUP_WORK") or os.path.join(base, ".offsite-backup")
        self.repo = conf.get("BACKUP_REPO", "")
        self.pass_file = conf.get("BACKUP_PASS_FILE") or os.path.join(
            base, ".config", "offsite-backup", "restic-password")
        self.stage = conf.get("STAGE") or os.path.join(self.work, "current")
        self.stage_mode = conf.get("STAGE_MODE", "copy")
        self.tag = conf.get("BACKUP_TAG", "daily")
        # 与 backup.sh 用同一个 hostname：优先 `hostname -s`，拿不到再退回 socket
        rc, out = run(["hostname", "-s"], timeout=5)
        self.host = conf.get("BACKUP_HOST") or (out.strip() if rc == 0 and out.strip() else
                                                socket.gethostname().split(".")[0])
        self.upload = conf.get("LEDGER_UPLOAD", "")
        self.repo_root = conf.get("LEDGER_REPO_ROOT", "")
        # 允许写 restic 风格的 rclone:remote:path，也允许直接写 rclone CLI 的 remote:path
        if self.upload.startswith("rclone:"):
            self.upload = self.upload[len("rclone:"):]
        if self.repo_root.startswith("rclone:"):
            self.repo_root = self.repo_root[len("rclone:"):]
        self.keep_daily = conf.get("KEEP_DAILY", "14")
        self.keep_weekly = conf.get("KEEP_WEEKLY", "8")
        self.proxy = conf.get("PROXY", "")
        self.state_dir = os.path.join(self.work, "state")
        self.docs_dir = os.path.join(self.work, "docs")
        self.state_file = os.path.join(self.state_dir, "backup-ledger.json")
        self.restic = shutil.which("restic") or "restic"
        self.rclone = shutil.which("rclone") or "rclone"
        if not self.repo:
            sys.exit("配置缺 BACKUP_REPO")
        os.makedirs(self.state_dir, exist_ok=True)
        os.makedirs(self.docs_dir, exist_ok=True)

    def restic_cmd(self, *args: str) -> list[str]:
        return [self.restic, "-r", self.repo, "--password-file", self.pass_file, *args]

    @property
    def env(self) -> dict:
        e = dict(os.environ)
        if self.proxy:
            e.update({"HTTP_PROXY": self.proxy, "HTTPS_PROXY": self.proxy})
        if self.repo.startswith("rclone:"):
            exe = os.path.dirname(shutil.which(self.rclone) or "/usr/local/bin/rclone")
            e["PATH"] = exe + ":" + e.get("PATH", "")
        return e

    def run_restic(self, *args: str, timeout: int = 3600) -> tuple[int, str]:
        # 带上 PROXY 与 PATH：单独跑 ledger.py 时不依赖外部环境变量
        return run(self.restic_cmd(*args), timeout=timeout, env=self.env)


# ---------------------------------------------------------------- 快照与差异
def snapshots(env: Env) -> list[dict]:
    """只取本任务（host + tag）的快照：仓库里可能有别的任务，别拿它们的快照当基线。"""
    args = ["snapshots", "--json"]
    if env.host:
        args += ["--host", env.host]
    if env.tag:
        args += ["--tag", env.tag]
    rc, out = env.run_restic(*args, timeout=600)
    if rc != 0:
        sys.exit(f"restic snapshots 失败：{out.strip()[:300]}")
    try:
        snaps = json.loads(out or "[]")
    except json.JSONDecodeError:
        sys.exit(f"restic snapshots 输出无法解析：{out[:200]}")
    return sorted(snaps, key=lambda s: s.get("time", ""))


def strip_root(path: str, root: str) -> str:
    root = root.rstrip("/")
    if not root:
        return path
    if path == root:
        return "."
    if path.startswith(root + "/"):
        return path[len(root) + 1:]
    return path


def listing(env: Env, snap_id: str, root: str, timeout: int = 1800) -> dict[str, tuple] | None:
    """返回 {相对路径: (大小, mtime)}，只收文件。目录不参与差异。

    `restic ls` 要拉整棵树，经云盘时一次几十秒，所以按快照 id 落一份缓存；
    恢复/重建台账时就不用再拉一遍。
    """
    cache = os.path.join(env.state_dir, f"listing-{snap_id[:12]}.json")
    if os.path.isfile(cache):
        try:
            data = json.load(open(cache, encoding="utf-8"))
            if data.get("root") == root:
                return {k: (v[0], v[1]) for k, v in data["files"].items()}
        except (json.JSONDecodeError, OSError, KeyError, TypeError):
            pass

    rc, out = env.run_restic("ls", "--json", snap_id, timeout=timeout)
    if rc != 0:
        return None   # 读不出来就明确失败；当成空目录会把整轮报成「全新增/全删除」
    files: dict[str, tuple] = {}
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            node = json.loads(line)
        except json.JSONDecodeError:
            continue
        if node.get("struct_type") != "node" or node.get("type") != "file":
            continue
        p = strip_root(node.get("path", ""), root)
        files[p] = (node.get("size"), node.get("mtime"))

    try:
        json.dump({"root": root, "files": {k: list(v) for k, v in files.items()}},
                  open(cache, "w", encoding="utf-8"), ensure_ascii=False)
        olds = sorted((os.path.join(env.state_dir, f) for f in os.listdir(env.state_dir)
                       if f.startswith("listing-")), key=os.path.getmtime)
        for f in olds[:-3]:
            os.remove(f)
    except (OSError, TypeError):
        pass
    return files


def diff(prev: dict, cur: dict) -> dict:
    added = sorted(set(cur) - set(prev))
    removed = sorted(set(prev) - set(cur))
    changed = sorted(p for p in set(prev) & set(cur) if prev[p] != cur[p])
    return {"added": added, "removed": removed, "changed": changed}


def group(paths: list[str], depth: int = 2) -> list[list]:
    counts: dict[str, int] = {}
    for p in paths:
        parts = p.split("/")
        key = "/".join(parts[:depth]) if len(parts) > 1 else p
        counts[key] = counts.get(key, 0) + 1
    return [[k, v] for k, v in sorted(counts.items(), key=lambda kv: -kv[1])]


def summarize(paths: list[str]) -> tuple[list[list], int]:
    """小批量给文件名，大批量给目录汇总（一天几千个 skills 文件，逐条列没人看）。"""
    if len(paths) <= BIG_BATCH:
        return [[p, 1] for p in paths[:BIG_BATCH]], len(paths)
    return group(paths)[:12], len(paths)


def repo_size(env: Env):
    rc, out = env.run_restic("stats", "--json", "--mode", "raw-data", timeout=900)
    if rc != 0:
        return None
    try:
        return int(json.loads(out).get("total_size") or 0)
    except (json.JSONDecodeError, ValueError, TypeError):
        return None


def remote_free(env: Env):
    """云盘余量：backend 不支持 about 时返回 None，别当失败。"""
    if not env.repo.startswith("rclone:"):
        return None
    remote = env.repo.split(":", 2)[1]
    rc, out = run([env.rclone, "about", f"{remote}:", "--json"], timeout=120)
    if rc != 0:
        return None
    try:
        d = json.loads(out)
        return {"total": d.get("total"), "used": d.get("used"), "free": d.get("free")}
    except json.JSONDecodeError:
        return None


def backup_output_stats(env: Env) -> dict:
    """从 restic backup --json 的 summary 里取本次新增文件数与上传字节数（拿不到就留空）。"""
    path = os.path.join(env.state_dir, "last-backup.json")
    stats: dict[str, int | None] = {"uploaded": None, "files_new": None}
    if not os.path.isfile(path):
        return stats
    try:
        for line in open(path, encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if d.get("message_type") == "summary":
                stats["uploaded"] = d.get("data_added")
                stats["files_new"] = d.get("files_new")
    except OSError:
        pass
    return stats


# ---------------------------------------------------------------- 台账状态
def load_state(path: str) -> dict:
    if not os.path.isfile(path):
        return {"runs": [], "known": [], "removed_snapshots": []}
    try:
        d = json.load(open(path, encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"runs": [], "known": [], "removed_snapshots": []}
    d.setdefault("runs", [])
    d.setdefault("known", [])
    d.setdefault("removed_snapshots", [])
    return d


def save_state(path: str, state: dict) -> None:
    state["runs"] = state["runs"][-MAX_RUNS:]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---------------------------------------------------------------- 渲染
def render_html(env: Env, state: dict, now: datetime) -> str:
    runs = list(reversed(state["runs"]))
    last = runs[0] if runs else {}
    free = last.get("remote_free") or {}
    snaps_known = len(state["known"])

    def pct(f):
        if not free or not free.get("total"):
            return "—"
        return f"{100.0 * f / free['total']:.0f}%"

    rows = []
    for r in runs[:30]:
        rows.append(
            "<tr>"
            f"<td>{html.escape(r['time'][:16].replace('T', ' '))}</td>"
            f"<td class='mono'>{html.escape((r.get('id') or '')[:8])}</td>"
            f"<td class='num'>+{r.get('added', 0)}</td>"
            f"<td class='num'>~{r.get('changed', 0)}</td>"
            f"<td class='num'>-{r.get('removed', 0)}</td>"
            f"<td class='num'>{human(r.get('uploaded'))}</td>"
            f"<td class='num'>{human(r.get('repo_size'))}</td>"
            "</tr>")

    blocks = []
    for r in runs[:14]:
        items = []
        for label, key, sign in (("新增", "added_top", "加"), ("改动", "changed_top", "改"),
                                 ("删除", "removed_top", "删")):
            top = r.get(key) or []
            if not top:
                continue
            lis = "".join(
                f"<li><span class='mono'>{html.escape(str(p))}</span>"
                f"{'' if c == 1 else f' <b>×{c}</b>'}</li>" for p, c in top[:12])
            items.append(f"<div class='col'><h4>{label}</h4><ul>{lis}</ul></div>")
        if not items:
            continue
        blocks.append(
            f"<details{' open' if r is runs[0] else ''}>"
            f"<summary>{html.escape(r['time'][:16].replace('T', ' '))} · "
            f"+{r.get('added', 0)} / ~{r.get('changed', 0)} / -{r.get('removed', 0)}</summary>"
            f"{'<p class=note>' + html.escape(r['note']) + '</p>' if r.get('note') else ''}"
            f"<div class='cols'>{''.join(items)}</div></details>")

    removed = state.get("removed_snapshots") or []
    removed_html = "".join(
        f"<li><span class='mono'>{html.escape((r.get('id') or '')[:8])}</span> "
        f"{html.escape((r.get('time') or '')[:16].replace('T', ' '))} 的快照，"
        f"于 {html.escape((r.get('removed_at') or '')[:16].replace('T', ' '))} 按保留策略删除</li>"
        for r in removed[-10:])

    repo = env.repo
    restore_cmd = (f"restic -r {repo} --password-file {env.pass_file} "
                   f"restore latest --target {os.path.join(env.work, 'restore')}")
    root_docs_li = (
        f"<li>网盘仓库根目录另存一份 <span class='mono'>使用说明.html</span> 与 "
        f"<span class='mono'>备份台账.md</span>，可直接点开；除固定文档外不要往仓库目录放其他文件。</li>"
        if env.repo_root else "")
    upload_li = (
        f"<li>完整文档上传到 <span class='mono'>{html.escape(env.upload)}</span>。</li>"
        if env.upload else "")

    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>备份台账 · {html.escape(env.repo)}</title>
<style>
:root {{ --paper:#faf7f2; --ink:#26221d; --muted:#6f675c; --line:#e3dccf; --green:#2d4a3e; --gold:#b08d4f; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--paper); color:var(--ink);
  font:15px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans CJK SC",sans-serif; }}
main {{ max-width:1000px; margin:0 auto; padding:40px 20px 80px; }}
h1 {{ font-size:24px; margin:0 0 4px; }}
.sub {{ color:var(--muted); font-size:13px; margin-bottom:28px; }}
.kpi {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; margin-bottom:28px; }}
.kpi div {{ background:#fff; border:1px solid var(--line); border-radius:10px; padding:14px 16px; }}
.kpi strong {{ display:block; font-size:22px; color:var(--green); }}
.kpi span {{ color:var(--muted); font-size:12px; }}
h2 {{ font-size:16px; margin:32px 0 12px; padding-bottom:6px; border-bottom:1px solid var(--line); }}
table {{ width:100%; border-collapse:collapse; background:#fff; border:1px solid var(--line);
  border-radius:10px; overflow:hidden; font-size:13px; }}
th,td {{ padding:8px 10px; text-align:left; border-bottom:1px solid var(--line); }}
th {{ background:#f3eee4; font-weight:600; color:var(--muted); white-space:nowrap; }}
tr:last-child td {{ border-bottom:none; }}
td.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
.mono {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; }}
details {{ background:#fff; border:1px solid var(--line); border-radius:10px; padding:10px 14px; margin-bottom:8px; }}
summary {{ cursor:pointer; font-weight:600; font-size:13px; }}
.cols {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:16px; margin-top:10px; }}
.col h4 {{ margin:0 0 6px; font-size:12px; color:var(--gold); }}
.col ul {{ margin:0; padding-left:16px; font-size:12px; color:var(--muted); }}
pre {{ background:#26221d; color:#f5efe2; padding:12px 14px; border-radius:8px; overflow-x:auto; font-size:12px; }}
.note {{ color:var(--muted); font-size:12px; }}
ul.plain {{ background:#fff; border:1px solid var(--line); border-radius:10px; padding:12px 16px 12px 32px; }}
</style></head><body><main>
<h1>备份使用说明 / 台账</h1>
<div class="sub">仓库 {html.escape(env.repo)} · 生成于 {now.strftime('%Y-%m-%d %H:%M')} · 本页由 scripts/ledger.py 生成，别手改</div>

<h2>这份备份是什么</h2>
<p class="note">每份快照都是那一刻的完整目录树；restic 在存储层加密、去重，所以上传量通常远小于逻辑体积。
保留策略：每日保留最近 {html.escape(str(env.keep_daily))} 份、每周保留最近 {html.escape(str(env.keep_weekly))} 份。
同目录的 <span class="mono">使用说明.md</span> 是可复制的纯文本说明。</p>
<ul class="plain">
<li>恢复前先还原到空目录，不要直接覆盖正在使用的文件。</li>
<li>台账逐日记录新增/改动/删除与删掉的旧快照；重复项与历史明细见下表。</li>
{root_docs_li}
{upload_li}
</ul>

<h2>现状</h2>
<div class="kpi">
  <div><strong>{snaps_known}</strong><span>仓库里的快照数</span></div>
  <div><strong>{human(last.get('repo_size'))}</strong><span>仓库占用</span></div>
  <div><strong>{human(free.get('free'))}</strong><span>云端剩余（已用 {pct(free.get('used'))}）</span></div>
  <div><strong>{human(last.get('uploaded'))}</strong><span>最近一次上传</span></div>
</div>

<h2>逐日台账</h2>
<table><thead><tr><th>时间</th><th>快照</th><th>新增</th><th>改动</th><th>删除</th>
<th>上传</th><th>仓库</th></tr></thead><tbody>
{''.join(rows) or '<tr><td colspan="7">还没有记录</td></tr>'}
</tbody></table>

<h2>每天到底变了什么</h2>
{''.join(blocks) or '<p class="note">暂无变更记录。首次备份之后这里会出现逐日明细。</p>'}

<h2>按保留策略删掉的旧快照</h2>
<ul class="plain">{removed_html or '<li class="note">还没有删除过快照</li>'}</ul>

<h2>恢复</h2>
<p class="note">先列快照，再恢复某一份；恢复会写到一个空目录，不会覆盖现有文件。</p>
<pre>restic -r {html.escape(repo)} --password-file {html.escape(env.pass_file)} snapshots
{html.escape(restore_cmd)}</pre>
</main></body></html>
"""


def render_md(env: Env, state: dict, now: datetime) -> str:
    runs = list(reversed(state["runs"]))
    last = runs[0] if runs else {}
    free = last.get("remote_free") or {}
    lines = [
        "# 备份台账",
        "",
        f"- 仓库：`{env.repo}`",
        f"- 生成：{now.strftime('%Y-%m-%d %H:%M')}（由 scripts/ledger.py 生成）",
        f"- 快照数：{len(state['known'])}　仓库占用：{human(last.get('repo_size'))}　"
        f"云端剩余：{human(free.get('free'))}",
        "",
        "| 时间 | 快照 | 新增 | 改动 | 删除 | 上传 | 仓库 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in runs[:30]:
        lines.append(
            f"| {r['time'][:16].replace('T', ' ')} | {(r.get('id') or '')[:8]} | "
            f"+{r.get('added', 0)} | ~{r.get('changed', 0)} | -{r.get('removed', 0)} | "
            f"{human(r.get('uploaded'))} | {human(r.get('repo_size'))} |")
    if not runs:
        lines.append("| — | — | — | — | — | — | — |")

    lines += ["", "## 每天到底变了什么", ""]
    for r in runs[:14]:
        lines.append(f"### {r['time'][:16].replace('T', ' ')}（+{r.get('added', 0)} / "
                     f"~{r.get('changed', 0)} / -{r.get('removed', 0)}）")
        if r.get("note"):
            lines.append(f">{r['note']}")
            lines.append("")
        for label, key in (("新增", "added_top"), ("改动", "changed_top"), ("删除", "removed_top")):
            top = r.get(key) or []
            if not top:
                continue
            lines.append(f"- {label}：" + "，".join(
                f"`{p}`" if c == 1 else f"`{p}` ×{c}" for p, c in top[:10]))
        lines.append("")

    removed = state.get("removed_snapshots") or []
    lines += ["## 按保留策略删掉的旧快照", ""]
    if removed:
        for r in removed[-10:]:
            lines.append(f"- {(r.get('id') or '')[:8]} · {(r.get('time') or '')[:16]} "
                         f"· 删除于 {(r.get('removed_at') or '')[:16]}")
    else:
        lines.append("还没有删除过快照。")
    lines += ["", "## 恢复", "", "```bash",
              f"restic -r {env.repo} --password-file {env.pass_file} snapshots",
              f"restic -r {env.repo} --password-file {env.pass_file} restore latest "
              f"--target {os.path.join(env.work, 'restore')}",
              "```", ""]
    return "\n".join(lines)


def render_usage_md(env: Env, state: dict, now: datetime) -> str:
    """纯文本使用说明：给手机或任意编辑器看，不依赖浏览器。"""
    runs = list(reversed(state["runs"]))
    last = runs[0] if runs else {}
    free = last.get("remote_free") or {}
    docs_remote = env.upload or "（未配置 LEDGER_UPLOAD，文档只保留在本机 docs/ 目录）"
    lines = [
        "# 备份使用说明 / 台账",
        "",
        "这份文件说明备份仓库里有什么、怎么恢复，以及每天备份到底改动了什么。"
        "由 `scripts/ledger.py` 在每次备份结束后生成。",
        "",
        "## 现状速览",
        "",
        f"- 生成时间：{now.strftime('%Y-%m-%d %H:%M')}",
        f"- 备份仓库：`{env.repo}`",
        f"- 保留策略：每日最近 {env.keep_daily} 份、每周最近 {env.keep_weekly} 份",
        f"- 台账记录快照数：{len(state['known'])}　仓库占用：{human(last.get('repo_size'))}　"
        f"云端剩余：{human(free.get('free'))}",
        f"- 完整文档目录：{docs_remote}",
        "",
        "## 读之前先知道",
        "",
        "- 每份快照都是那一刻的**完整目录树**，任意一份都能单独恢复；"
        "restic 在存储层做内容去重和加密，所以实际上传量通常远小于逻辑体积。",
        "- `parent snapshot` 只是加速读取的提示，不是数据依赖；删掉中间某份不影响其他份。",
        "- 保留策略由 `scripts/backup.sh` 每晚执行，只作用于本任务的 host + tag 范围。",
    ]
    if env.repo_root:
        lines += [
            "- 网盘仓库根目录放了两份便签文档：`使用说明.html`（看板）与 `备份台账.md`。"
            "其余是 restic 自己管理的 config/data/index/keys/locks/snapshots，"
            "除这两份固定文档外，不要往仓库目录放其他文件。",
        ]
    lines += ["", "## 怎么恢复", "",
              "先恢复到空目录，核对无误后再替换正在使用的文件。", "",
              "```bash",
              f"restic -r {env.repo} --password-file {env.pass_file} snapshots",
              f"restic -r {env.repo} --password-file {env.pass_file} restore latest "
              f"--target {os.path.join(env.work, 'restore')}",
              "```", "",
              "只捞一个文件时在 `restore` 后加 `--include`（路径要在快照里能匹配到）：", "",
              "```bash",
              f"restic -r {env.repo} --password-file {env.pass_file} restore latest "
              f"--target {os.path.join(env.work, 'restore')} --include '**/config.yaml'",
              "```", "",
              "恢复后先停掉会写这份数据的服务，再改写文件；数据库恢复后跑一次完整性检查。", "",
              "## 怎么确认备份还活着", "",
              "```bash",
              f"tail -3 {os.path.join(env.work, 'logs', 'backup.log')}",
              "systemctl --user show offsite-backup.service -p Result -p ExecMainStatus --value",
              "bash scripts/restore-verify.sh --quick   # 还原小目录并逐文件比对",
              "```", "",
              "---", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- 主流程
def main() -> int:
    ap = argparse.ArgumentParser(description="生成备份台账（对比最近两份快照）")
    ap.add_argument("--config", default=os.path.expanduser("~/.config/offsite-backup/backup.conf"))
    ap.add_argument("--init", action="store_true", help="只把当前快照登记为基线")
    ap.add_argument("--rebuild", action="store_true", help="不查仓库，用已有台账重画")
    ap.add_argument("--no-upload", action="store_true", help="只生成本地文件")
    a = ap.parse_args()

    env = Env(load_conf(a.config))
    now = datetime.now().astimezone()
    state = load_state(env.state_file)

    if not a.rebuild:
        snaps = snapshots(env)
        if not snaps:
            print("仓库里还没有快照，先跑一次备份。")
            return 1

        def sid(s: dict) -> str:
            return str(s.get("id") or s.get("short_id") or "")

        ids = [sid(s) for s in snaps]
        latest = snaps[-1]
        newest_id = sid(latest)
        # 快照自己记录的路径才是差异基准；direct 模式与多源模式都靠它，不猜配置
        root = (latest.get("paths") or [env.stage])[0]

        # 基线优先用「我们自己上一次记的那份」：保留策略可能把仓库里倒数第二份删掉，
        # 那样直接取 snaps[-2] 会把一整轮变更重复报成新增。
        baseline_id = state.get("last_snapshot")
        baseline_missing = ""
        prev = None
        if baseline_id and baseline_id != newest_id:
            if baseline_id in ids:
                prev = next(s for s in snaps if sid(s) == baseline_id)
            else:
                baseline_missing = "上次记录的基线快照已被保留策略删除，本次对比的是现存的上一条"
        if prev is None and len(snaps) > 1:
            prev = snaps[-2]

        if newest_id in [r.get("id") for r in state["runs"]]:
            print("最新快照已在台账里，跳过登记")
        else:
            cur = listing(env, newest_id, root)
            if cur is None:
                print("读不出最新快照的文件列表（restic ls 失败），本轮不登记，避免把整轮报成全新增")
                return 1
            if a.init:
                d = {"added": sorted(cur), "removed": [], "changed": []}
                note = "基线（首次登记，不当作变更）"
            elif prev is not None:
                before = listing(env, sid(prev), root)
                if before is None:
                    print("读不出基线快照的文件列表（restic ls 失败），本轮不登记")
                    return 1
                d = diff(before, cur)
                note = baseline_missing
            else:
                d = {"added": sorted(cur), "removed": [], "changed": []}
                note = "仓库里只有这一份快照，全部按新增记录"

            added_top, added_n = summarize(d["added"])
            changed_top, changed_n = summarize(d["changed"])
            removed_top, removed_n = summarize(d["removed"])
            extra = backup_output_stats(env)
            gone = [i for i in state["known"] if i not in ids]
            meta = state.get("known_meta", {})
            for gid in gone:
                state["removed_snapshots"].append({"id": gid, "time": meta.get(gid, ""),
                                                   "removed_at": now.isoformat(timespec="seconds")})
            state["runs"].append({
                "id": newest_id,
                "time": latest.get("time", now.isoformat()),
                "added": added_n, "changed": changed_n, "removed": removed_n,
                "added_top": added_top, "changed_top": changed_top, "removed_top": removed_top,
                "uploaded": extra["uploaded"], "files_new": extra["files_new"],
                "repo_size": repo_size(env), "remote_free": remote_free(env),
                "note": note,
            })
            print(f"已登记：{newest_id[:8]} +{added_n} ~{changed_n} -{removed_n}")

        state["known"] = ids
        state["known_meta"] = {sid(s): s.get("time", "") for s in snaps}
        state["last_snapshot"] = newest_id
        save_state(env.state_file, state)

    # 渲染（rebuild 也走这里）
    if not state["runs"]:
        print("台账里还没有记录，先跑一次备份或 --init。")
        return 1
    last = state["runs"][-1]
    if not a.rebuild and last.get("repo_size") is None:
        last["repo_size"] = repo_size(env)
        last["remote_free"] = last.get("remote_free") or remote_free(env)
        save_state(env.state_file, state)

    idx = os.path.join(env.docs_dir, "index.html")
    md = os.path.join(env.docs_dir, "备份台账.md")
    usage = os.path.join(env.docs_dir, "使用说明.md")
    js = os.path.join(env.docs_dir, "ledger.json")
    ledger_md = render_md(env, state, now)
    open(idx, "w", encoding="utf-8").write(render_html(env, state, now))
    open(md, "w", encoding="utf-8").write(ledger_md)
    open(usage, "w", encoding="utf-8").write(
        render_usage_md(env, state, now) + "\n" + ledger_md)
    json.dump({"generated": now.isoformat(timespec="seconds"), "repo": env.repo,
               "known": state["known"], "runs": state["runs"],
               "removed_snapshots": state["removed_snapshots"]},
              open(js, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"已生成：{idx}")

    if (env.upload or env.repo_root) and not a.no_upload:
        if env.upload:
            rc, out = run([env.rclone, "copy", env.docs_dir, env.upload, "--update"], timeout=900)
            if rc != 0:
                print(f"文档上传失败：{out.strip()[:200]}")
                return 1
            print(f"已上传文档到：{env.upload}")
        if env.repo_root:
            # 只复制这两份固定文档到仓库根目录；不要往这里拷贝整个 docs 目录或修改仓库结构。
            pairs = [(idx, f"{env.repo_root}/使用说明.html"),
                     (md, f"{env.repo_root}/备份台账.md")]
            for src, dst in pairs:
                rc, out = run([env.rclone, "copyto", src, dst, "--update"], timeout=600)
                if rc != 0:
                    print(f"仓库根目录文档上传失败（{dst}）：{out.strip()[:200]}")
                    return 1
            print(f"已复制使用说明与台账到仓库根目录：{env.repo_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
