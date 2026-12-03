# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 depscheck.py（sha256:03c992bb）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""depscheck.py —— **依赖哨**：环境依赖自检，缺什么给补法但**不替你装**。

为什么要有（2026-12-03）：
    锚有 39 条判据、14 件体检，**没有一条查依赖**。缺 numpy 时 `check.py` 照样全绿，
    要等下次真去听音乐才炸 —— 而那时已经过了十几轮，很难把「崩」和「缺 numpy」联起来。
    wt 的做法值得抄：**逐条列：名称 / 状态 / 版本**，缺了给命令，**但不自动装**。

三层依赖（不是一类东西）：
    ① 运行时底限  —— **主体 ≥3.12**（查已有索引够用）；**建索引要 ≥3.14 或第三方 zstandard**（读 `.zstd` 会话日志）。**注意：DSH 自带运行时是 3.12**，所以这道门槛高于宿主本身。
    ② 第三方包    —— numpy（听音乐三件）· yt_dlp（歌词库）
    ③ 外部二进制  —— ffmpeg / ffprobe（音频）· git（提交）· node（插件侧，可选）

用法：
    python depscheck.py                 # 人看
    python depscheck.py --json          # 机器读（设置面板的 API 用它）
    python depscheck.py --json --pressure   # 顺带把水位读进来（会多花 1–2 秒）
退出码：0 全绿 / 1 有缺 / 2 只验到 SKIP
"""
import argparse
import json
import shutil
import subprocess
import sys


def _ver_of(cmd, flag="--version"):
    p = shutil.which(cmd)
    if not p:
        return None, None
    try:
        r = subprocess.run([cmd, flag], capture_output=True, timeout=10)
        out = (r.stdout or r.stderr or b"").decode("utf-8", "replace").strip()
        return p, (out.split("\n")[0][:70] if out else "(版本读不到)")
    except Exception:
        return p, "(版本读不到)"


def _mod(name):
    try:
        m = __import__(name)
        return True, getattr(m, "__version__", "") or "✓"
    except Exception as e:
        return False, type(e).__name__


def collect(root="."):
    items = []

    # ① 运行时底限
    py = "%d.%d.%d" % sys.version_info[:3]
    ok_py = sys.version_info >= (3, 14)
    items.append({"name": "Python", "ok": ok_py, "detail":
                  "%s（要求 ≥3.14 —— `compression.zstd` 需要）" % py,
                  "fix": "装 Python 3.14+：https://www.python.org/downloads/"})

    ok_z, zv = _mod("compression.zstd")
    # ---- 宿主压缩后端（锚的压后通知的唯一事件来源）----
    # 判据：**读不到 ≠ 没有**。刚才实测 python 读 ~/.dsh/sessions 被沙箱拒（PermissionError），
    # 若把异常吞掉就会得到「未观测到」—— 那是在替读不到的证据下结论。
    _zstate, _zhits, _zprobe = None, 0, 0
    try:
        import glob as _g
        import os as _os
        _sess = _g.glob(_os.path.join(_os.path.expanduser("~"), ".dsh", "sessions", "*", "session-*"))
        _sess = sorted(_sess, key=lambda x: _os.path.getmtime(x), reverse=True)[:40]
        for _s in _sess:
            _zprobe += 1
            try:
                _b = io.open(_s, "rb").read()
            except PermissionError:
                continue                      # 被沙箱挡，不算「没有」
            if b"compaction/summary" in _b:
                _zhits += 1
        _zstate = "ok" if _zhits else ("empty" if _zprobe else "none")
    except Exception:
        _zstate = None
    if _zhits:
        items.append({"name": "宿主压缩后端", "ok": True,
                      "detail": "最近 40 个会话里 %d 个有 compaction/summary —— 压后通知有事件源" % _zhits})
    elif _zstate == "empty":
        items.append({"name": "宿主压缩后端", "ok": False, "optional": True,
                      "detail": "会话日志可读但**没观测到** compaction/summary（可能只是这些会话都没压过）—— "
                                "锚只认 `dsh-compaction-basic` 发的这个事件；只装 tool-result-pruner / image-offload 时通知不会响，也不会报错"})
    else:
        items.append({"name": "宿主压缩后端", "ok": False, "optional": True,
                      "detail": "**读不到会话日志**（沙箱不给 `~/.dsh/sessions` 读权限）—— "
                                "**这不是「没有」**，是测不了。要核这条，用宿主工具：`plugin_manager list_plugins` 看有没有 "
                                "`@deepseek-ai/dsh-compaction-basic`（运行中），或压一次看会不会收到压后通知"})

    # ---- jieba（**可选增强**，不是必需）----
    # 2026-12-03：用户拿 PyPI 数据纠正了我 —— jieba 月下载 625 万，是 numpy 的 1/186，本机三个 python 环境一个都没有。
    # 但缺了**只是 --recall 抽词退化成 2-gram 碎片**，不是整块瘫痪（对比 ffmpeg 缺了陪看全废）→ 软依赖。
    _jj = False
    try:
        import importlib.util as _ilu
        _jj = bool(_ilu.find_spec("jieba"))
    except Exception:
        _jj = False
    items.append({"name": "jieba", "ok": _jj, "optional": True,
                  "detail": ("已装 —— `--recall` 用真分词抽关键词" if _jj
                             else "**未装（不影响主体功能）**：`--recall` 退化成 2-gram，可能抽到碎片；"
                                  "要更好的召回就 `pip install jieba`（约 20 MB）。**锚不会自动装。**")})

    items.append({"name": "compression.zstd", "ok": ok_z,
                  "detail": "✓ 内建" if ok_z else "**缺失**（%s）" % zv,
                  "fix": "升级到 Python 3.14+"})

    # ② 第三方包
    ok_np, npv = _mod("numpy")
    items.append({"name": "numpy", "ok": ok_np,
                  "detail": (npv if ok_np else "**没装**（%s）" % npv) + " · music/segmusic/segscan",
                  "fix": "pip install numpy"})

    ok_yt, ytv = _mod("yt_dlp")
    items.append({"name": "yt_dlp", "ok": ok_yt,
                  "detail": (ytv if ok_yt else "**没装**（%s）" % ytv) + " · lyrics.py",
                  "fix": "pip install yt-dlp", "optional": False})

    # ③ 外部二进制
    for cmd, use, fix, optional in (
            ("ffmpeg", "音频抽取 / 转码", "winget install Gyan.FFmpeg", False),
            ("ffprobe", "片长 / 段边界", "随 ffmpeg 一起装", False),
            ("git", "gitsync 提交", "https://git-scm.com/download/win", False),
            ("node", "插件侧（genbin / 面板）", "https://nodejs.org/", True)):
        p, v = _ver_of(cmd)
        items.append({"name": cmd, "ok": bool(p), "optional": optional,
                      "detail": (v or "") + ("" if not p else " · " + use) if p else "**没装** · " + use,
                      "fix": fix})

    npass = sum(1 for i in items if i["ok"])
    nfail = sum(1 for i in items if not i["ok"] and not i.get("optional"))
    nopt = sum(1 for i in items if not i["ok"] and i.get("optional"))
    return {"ok": nfail == 0, "items": items,
            "summary": {"pass": npass, "fail": nfail, "optional": nopt},
            "root": root}


def _newest_session():
    """没有 DSH_SESSION_ID 时，猜「最近在写的会话」—— 压力读数要的就是一个活会话。

    为什么不要求调用方传：插件在**工具调用那一刻**拿不到可靠的 session id，
    而接口参数一多，页面就更难被独立打开。**能自己找的，别让上游背。**
    """
    import glob
    import os
    base = os.path.expanduser("~/.dsh/sessions")
    if not os.path.isdir(base):
        return ""
    # 注意：`sessions/` 下面一层是**工作区目录**（如 `--E-xxxx--`），会话 id 目录在再下一层。
    # 第一版只扫一层，于是把工作区别名当成了会话 id → check.py 认不出 → 压力仍为空。
    best, best_m = "", -1
    for d in glob.glob(os.path.join(base, "*", "session-*")):
        if not os.path.isdir(d):
            continue
        try:
            m = max(os.path.getmtime(os.path.join(d, f)) for f in os.listdir(d))
        except Exception:
            continue
        if m > best_m:
            best, best_m = os.path.basename(d), m
    return best


def pressure(root="."):
    """顺带把水位读进来（页面上「水位 60%」那一行）。"""
    try:
        import os
        env = dict(os.environ)
        if not env.get("DSH_SESSION_ID"):
            sid = os.environ.get("DSH_SESSION_ID") or _newest_session()
            if sid:
                env["DSH_SESSION_ID"] = sid
        r = subprocess.run([sys.executable, "check.py", "--pressure"], cwd=root,
                           capture_output=True, timeout=120, env=env)
        for line in (r.stdout or b"").decode("utf-8", "replace").split("\n"):
            if "阈值进度" in line:
                import re
                m = re.search(r"([\d.]+)%", line)
                if m:
                    return float(m.group(1)), line.strip()[:90]
    except Exception:
        pass
    return None, ""



def main():
    ap = argparse.ArgumentParser(description="锚的环境依赖自检（缺了给命令，不自动装）")
    ap.add_argument("--root", default=".", help="工作区根目录")
    ap.add_argument("--json", action="store_true", help="机器可读输出（设置面板用）")
    ap.add_argument("--pressure", action="store_true", help="顺带读水位（多花 1–2 秒）")
    a = ap.parse_args()
    data = collect(a.root)
    if a.pressure:
        pct, line = pressure(a.root)
        data["pressure"] = {"pct": pct, "line": line}

    if a.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print("== 锚 · 环境依赖 ==")
        for it in data["items"]:
            flag = "OK  " if it["ok"] else ("SKIP" if it.get("optional") else "FAIL")
            print("  %-4s %-20s %s" % (flag, it["name"][:20], it["detail"][:96]))
        s = data["summary"]
        print("\n  %d 通过 · %d 缺失 · %d 可选未装" % (s["pass"], s["fail"], s["optional"]))
        miss = [i for i in data["items"] if not i["ok"] and not i.get("optional")]
        if miss:
            print("  补法（**锚不会替你装**）：")
            for i in miss:
                print("    %-12s %s" % (i["name"], i["fix"]))
        if "pressure" in data and data["pressure"]["pct"] is not None:
            print("  水位 %.1f%%" % data["pressure"]["pct"])

    s = data["summary"]
    return 0 if s["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
