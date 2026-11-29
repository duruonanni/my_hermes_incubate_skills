#!/usr/bin/env python3
"""备份前的环境体检：命令、配置、仓库密码、仓库可达性、云盘可达性、定时器超时余量。

  python3 scripts/doctor.py                    # 用默认配置
  python3 scripts/doctor.py --config ~/my.conf
  python3 scripts/doctor.py --fix              # 缺东西时打印安装/初始化命令（不会替你执行）

退出码 1 = 有硬缺口（缺命令 / 配置不全 / 仓库开不了）。云盘余量、定时器余量这类只警告。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone

DEFAULTS = {
    "BACKUP_WORK": os.path.expanduser("~/.offsite-backup"),
    "BACKUP_PASS_FILE": os.path.expanduser("~/.config/offsite-backup/restic-password"),
}
problems: list[str] = []
warns: list[str] = []


def load_conf(path: str) -> dict:
    conf: dict[str, str] = {}
    if not os.path.isfile(path):
        problems.append(f"配置文件不存在：{path}（先 cp backup.conf.example {path}）")
        return conf
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        conf[k.strip()] = os.path.expandvars(v)
    print(f"ok   配置       {path}")
    return conf


def run(cmd: list[str], timeout: int = 120, env: dict | None = None) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError:
        return 127, f"命令不存在：{cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "超时"


def parse_systemd_time(value: str) -> int | None:
    """systemd 的时间值可能是 14400 / 4h / 90min / 1h 30min / infinity，别只抓数字。"""
    value = (value or "").strip()
    if not value or value == "infinity":
        return None
    if value.isdigit():
        return int(value)
    units = {"us": 1e-6, "ms": 1e-3, "s": 1, "sec": 1, "m": 60, "min": 60,
             "h": 3600, "hr": 3600, "d": 86400}
    total, found = 0.0, False
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(us|ms|s|sec|m|min|h|hr|d)", value):
        total += float(num) * units[unit]
        found = True
    return int(total) if found else None


def human(n) -> str:
    if n is None:
        return "—"
    n = float(n)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024
    return f"{n:.1f} TB"


def main() -> int:
    ap = argparse.ArgumentParser(description="异地备份环境体检")
    ap.add_argument("--config", default=os.path.expanduser("~/.config/offsite-backup/backup.conf"))
    ap.add_argument("--fix", action="store_true", help="缺东西时打印安装/初始化命令")
    a = ap.parse_args()

    print(f"ok   Python     {sys.version.split()[0]}")
    if sys.version_info < (3, 9):
        problems.append("需要 Python ≥3.9")
    conf = load_conf(a.config)
    if not conf:
        print("结论：配置缺失，先把 backup.conf.example 复制过去再跑")
        return 1

    for key, default in DEFAULTS.items():
        conf.setdefault(key, default)

    sqlite_needed = bool(conf.get("BACKUP_SQLITE"))
    tools = {"restic": "https://restic.net", "rclone": "https://rclone.org",
             "rsync": "apt install rsync（需管理员权限）"}
    if sqlite_needed:
        tools["sqlite3"] = "apt install sqlite3（需管理员权限）"
    for tool, hint in tools.items():
        path = shutil.which(tool)
        if path:
            print(f"ok   {tool:9} {path}")
        else:
            problems.append(f"缺 {tool}（{hint}）")

    # 发行版仓库里的 rclone 常常偏旧（Debian 13 是 1.60.1），iCloud Drive 要 ≥1.69
    ver = {}
    rc, out = run(["rclone", "version"], timeout=15)
    if rc == 0:
        m = re.search(r"rclone v(\d+)\.(\d+)", out)
        if m:
            ver["rclone"] = (int(m.group(1)), int(m.group(2)))
    rc, out = run(["restic", "version"], timeout=15)
    if rc == 0:
        m = re.search(r"restic (\d+)\.(\d+)", out)
        if m:
            ver["restic"] = (int(m.group(1)), int(m.group(2)))
    if "restic" in ver and ver["restic"] < (0, 16):
        problems.append(f"restic {ver['restic'][0]}.{ver['restic'][1]} 太旧（需要 ≥0.16；用官方单文件版）")
    if "rclone" in ver and ver["rclone"] < (1, 65):
        warns.append(f"rclone {ver['rclone'][0]}.{ver['rclone'][1]} 偏旧（建议 ≥1.65；Debian 13 仓库里是 1.60.1，"
                     f"用官方单文件版放 ~/.local/bin）")
    if "rclone" in ver and ver["rclone"] < (1, 69) and "iclouddrive" in conf.get("BACKUP_REPO", ""):
        problems.append("iCloud Drive 后端要 rclone ≥1.69，当前版本不够（apt 装的通常是 1.60.x）")

    repo = conf.get("BACKUP_REPO", "")
    if not repo:
        problems.append("配置缺 BACKUP_REPO（例：rclone:myremote:backup）")
    else:
        print(f"ok   仓库       {repo}")

    sources = [s for s in conf.get("BACKUP_SOURCES", "").split() if s]
    if not sources:
        problems.append("配置缺 BACKUP_SOURCES（要备份的目录）")
    for s in sources:
        if os.path.exists(s):
            print(f"ok   源目录     {s}")
        else:
            problems.append(f"源目录不存在：{s}")

    pass_file = conf["BACKUP_PASS_FILE"]
    if os.path.isfile(pass_file):
        mode = os.stat(pass_file).st_mode & 0o777
        if mode & 0o077:
            warns.append(f"仓库密码文件权限是 {oct(mode)}，建议 chmod 600（丢了密码 = 备份永久打不开）")
        else:
            print(f"ok   密码文件   {pass_file}（600）")
    else:
        problems.append(f"仓库密码文件不存在：{pass_file}（restic init 之前自己写一个随机密码进去）")

    work = conf["BACKUP_WORK"]
    if os.path.isdir(work):
        print(f"ok   工作目录   {work}")
    else:
        warns.append(f"工作目录还不存在：{work}（首次备份会自动创建）")

    # 暂存要占一份磁盘（direct 模式除外）
    if conf.get("STAGE_MODE", "copy") != "direct" and sources:
        try:
            src_bytes = sum(
                os.path.getsize(os.path.join(dp, f))
                for s in sources if os.path.isdir(s)
                for dp, _, fs in os.walk(s) for f in fs)
            free = shutil.disk_usage(os.path.dirname(work) or "/").free
            if src_bytes and free < src_bytes * 1.2:
                warns.append(f"暂存需要约 {human(src_bytes)}，所在分区只剩 {human(free)}；"
                             f"可以把 BACKUP_WORK 换到更大的盘，或设 STAGE_MODE=direct（仅单源可用）")
            else:
                print(f"ok   磁盘余量   源 {human(src_bytes)} / 可用 {human(free)}")
        except OSError:
            pass

    # 仓库能不能开（这是最硬的检查：密码或仓库路径错，备份一定失败）
    if repo and os.path.isfile(pass_file) and shutil.which("restic"):
        env = dict(os.environ)
        if conf.get("PROXY"):
            env.update({"HTTP_PROXY": conf["PROXY"], "HTTPS_PROXY": conf["PROXY"]})
        restic_bin = shutil.which("restic") or "restic"
        rc, out = run([restic_bin, "-r", repo, "--password-file", pass_file,
                       "snapshots", "--json", "--latest", "1"], timeout=180, env=env)
        if rc == 0:
            try:
                snaps = json.loads(out or "[]")
                print(f"ok   仓库可读   {len(snaps)} 份快照可列")
            except json.JSONDecodeError:
                print("ok   仓库可读")
        elif "unable to open config file" in out or "wrong password" in out:
            problems.append(f"仓库开不了（密码或路径错）：{out.strip()[:160]}")
        else:
            problems.append(f"仓库访问失败：{out.strip()[:200]}")

    # 云盘 reachable + 余量（rclone 后端）
    if repo.startswith("rclone:") and shutil.which("rclone"):
        remote = repo.split(":", 2)[1]
        env = dict(os.environ)
        if conf.get("PROXY"):
            env.update({"HTTP_PROXY": conf["PROXY"], "HTTPS_PROXY": conf["PROXY"],
                        "NO_PROXY": env.get("NO_PROXY", "localhost,::1")})
        rclone_bin = shutil.which("rclone") or "rclone"
        rc, out = run([rclone_bin, "about", f"{remote}:", "--json"], timeout=120, env=env)
        if rc == 0:
            try:
                d = json.loads(out)
                total, free = d.get("total"), d.get("free")
                print(f"ok   云盘余量   {human(free)} 可用 / 共 {human(total)}")
                if total and free is not None and free < total * 0.1:
                    warns.append("云盘剩余不足 10%，下调 KEEP_DAILY 或换更大容量")
            except json.JSONDecodeError:
                print("ok   云盘可访问（该后端不返回容量）")
        else:
            # 有些后端不支持 about（例如 S3 的部分实现），能列目录就算可达；
            # 只有连目录都列不出来才算硬缺口。
            rc2, out2 = run([rclone_bin, "lsd", f"{remote}:"], timeout=120, env=env)
            if rc2 == 0:
                print(f"ok   云盘可访问（{remote}: 不支持用量查询，已用目录列表验证）")
                warns.append(f"{remote}: 不返回配额，台账里的「云端剩余」会是空值")
            else:
                problems.append(f"云盘访问失败（{remote}:）：{out2.strip()[:160]}；"
                                f"先单独跑 rclone lsd {remote}: 定位授权/网络")

    # 定时器超时必须大于最慢一次备份，否则会被中途杀掉并留锁
    unit = os.path.expanduser("~/.config/systemd/user/offsite-backup.service")
    status = os.path.join(work, "state", "last-status.json")
    if os.path.isfile(unit):
        timeout_s = None
        loaded = False
        if shutil.which("systemctl"):
            # 只有 unit 真被 systemd 加载了，systemctl 给的值才算数；
            # 没加载时它会回默认的 90s，那不是这个文件里的配置。
            rc_ls, out_ls = run(["systemctl", "--user", "show", "offsite-backup.service",
                                 "-p", "LoadState", "--value"], timeout=15)
            loaded = rc_ls == 0 and out_ls.strip() == "loaded"
            if loaded:
                rc, out = run(["systemctl", "--user", "show", "offsite-backup.service",
                               "-p", "TimeoutStartUSec", "--value"], timeout=15)
                if rc == 0:
                    timeout_s = parse_systemd_time(out)
        if timeout_s is None:
            m = re.search(r"^TimeoutStartSec=(.*)$", open(unit, encoding="utf-8", errors="replace").read(), re.M)
            timeout_s = parse_systemd_time(m.group(1)) if m else 90 * 60
        if timeout_s is None:
            timeout_s = 90 * 60
        if os.path.isfile(status):
            try:
                secs = int(json.load(open(status, encoding="utf-8")).get("seconds") or 0)
                if secs and timeout_s < secs * 1.5:
                    warns.append(f"TimeoutStartSec={timeout_s}s，而实测一次备份 {secs}s；历史教训就是这条把备份链"
                                 f"静默杀掉两个月，建议设到真实耗时的 1.5–2 倍")
                else:
                    print(f"ok   定时器余量 TimeoutStartSec={timeout_s}s / 实测 {secs}s")
            except (json.JSONDecodeError, OSError, ValueError, TypeError):
                pass
        else:
            print(f"ok   定时器      TimeoutStartSec={timeout_s}s（还没有实测耗时，跑过一次再复检）")

    # 最后一次成功有多久了 —— 这条正是本包想抓住的「静默停摆」
    if os.path.isfile(status):
        try:
            d = json.load(open(status, encoding="utf-8"))
            finished = d.get("finished", "")
            print(f"ok   最近成功   {finished or '—'}（{d.get('seconds', '?')} 秒）")
            if finished:
                ts = datetime.fromisoformat(str(finished).replace("Z", "+00:00"))
                age_days = (datetime.now(timezone.utc) - ts.astimezone(timezone.utc)).days
                if age_days >= 3:
                    problems.append(f"上次成功备份在 {age_days} 天前：备份可能已经停了。"
                                    f"别只看 is-enabled，按 SKILL.md 第 8 节的顺序排查")
                else:
                    print(f"ok   备份时效   {age_days} 天前成功过")
        except (json.JSONDecodeError, OSError, ValueError, TypeError):
            pass

    # 定时器与用户管理器：is-enabled 会骗人，is-active 才是真的
    # 注意分寸：**还没启用定时器**只是提醒（文档第 6 步才 enable，之前跑体检不该报错）；
    # 已启用却没在跑，才是真的静默停摆。
    if shutil.which("systemctl") and os.path.isfile(unit):
        rc, out = run(["systemctl", "--user", "is-active", "offsite-backup.timer"], timeout=15)
        active = out.strip()
        rc2, out2 = run(["systemctl", "--user", "is-enabled", "offsite-backup.timer"], timeout=15)
        enabled = out2.strip()
        enabled_now = enabled in ("enabled", "enabled-runtime", "static")
        if active == "active":
            print(f"ok   定时器     active（enabled={enabled or '?'}）")
        elif enabled_now:
            problems.append(f"定时器已启用（{enabled}）但状态是 {active or '未知'}：这就是静默停摆；"
                            f"systemctl --user restart offsite-backup.timer 重新武装")
        else:
            warns.append(f"定时器还没启用（enabled={enabled or 'disabled'}）：按第 6 步 "
                         f"systemctl --user enable --now offsite-backup.timer；启用前这条只是提醒")
        if shutil.which("loginctl"):
            rc3, out3 = run(["loginctl", "show-user", os.environ.get("USER", ""),
                             "-p", "Linger", "--value"], timeout=10)
            if rc3 == 0 and out3.strip().lower() not in ("yes", "1"):
                msg = ("loginctl Linger=no：用户级 --user 单元在会话结束后可能被停；"
                       "无桌面机器必须 loginctl enable-linger <用户名>，否则「每天都跑」不成立")
                if enabled_now or active == "active":
                    problems.append(msg)
                else:
                    warns.append(msg)

    print("\n已知硬约束（脚本已按这些设计）：")
    for line in ("TimeoutStartSec 必须大于最慢一次备份的 1.5–2 倍，RestartSec 必须大于一次备份耗时",
                 "restic forget 必须带 --group-by ''，否则保留策略一份都不删",
                 "暂存路径必须固定，路径带时间戳会让每次备份都全量重读",
                 "sqlite 用 .backup 快照，别直接拷 .db（WAL 没合并，恢复会撕裂）",
                 "restic 报 …does not exist 不一定是仓库坏了，先看云盘是不是 401"):
        print("  •", line)

    if warns:
        print(f"\n警告 {len(warns)} 条：")
        for w in warns:
            print("  -", w)
    if problems:
        print(f"\n结论：还差 {len(problems)} 项（退出码 1）")
        for p in problems:
            print("  -", p)
        if a.fix:
            print("\n修法提示（已存在的文件不要覆盖）：")
            if not os.path.isfile(os.path.expanduser(
                    conf.get("BACKUP_PASS_FILE") or "~/.config/offsite-backup/restic-password")):
                print("  openssl rand -base64 32 > ~/.config/offsite-backup/restic-password"
                      " && chmod 600 ~/.config/offsite-backup/restic-password")
                print("      # 这是新建；已经有了就别重跑，覆盖等于把仓库锁死")
            if not os.path.isfile(a.config):
                print("  cp backup.conf.example ~/.config/offsite-backup/backup.conf"
                      "   # 再改 BACKUP_SOURCES / BACKUP_REPO")
            print("  rclone config          # 建一个 remote，名字要和 BACKUP_REPO 里的一致")
            print('  restic -r "<BACKUP_REPO>" --password-file "<BACKUP_PASS_FILE>" init'
                  '    # 只做一次；密码文件就是配置里那个路径')
        return 1
    print(f"\n结论：环境就绪（{len(warns)} 条警告，不影响备份）" if warns else "\n结论：环境就绪")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
