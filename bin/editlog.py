# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 editlog.py（sha256:e4e609ee）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""editlog.py —— 读「anchoredit」插件的流水，回答两个问题：

  1. **今天我改过哪些文件、还没被变更行点名？**（`--pending`）
     anchor 40 类只在体检时按 mtime 对比；它看不到「改了几次、先后顺序」，
     而插件是每次 write/edit 都记一行。
  2. **今天有没有文件被吃掉一大块？**（`--drops`）
     插件在编辑前后各量一次行数/字符数，掉超阈值（行 ≥max(5,20%) 或 字符 ≥max(300,20%)）就记一行。

日志位置：`~/.dsh/anchoredit/edits-YYYYMMDD.jsonl` 与 `drops-YYYYMMDD.jsonl`
（插件目录可用 `DSH_ANCHOREDIT_DIR` 或 `--dir` 覆盖；沙箱里跑单测时用它指向工作区）。

用法：
  python editlog.py                 # 今天：改了几个文件 / 几次 / 有没有大掉块
  python editlog.py --pending       # 只列「改了但今天变更行没点名」的（按 40 类同一套别名）
  python editlog.py --drops         # 只列大掉块
  python editlog.py --dir <目录> --date 20261127
"""
import argparse
import io
import json
import os
import sys
import time

ROOT = os.environ.get("ANCHOR_WS") or os.path.dirname(os.path.abspath(__file__))  # 2026-11-29：被 CLI（bin 副本）调起时用 ANCHOR_WS
def log_dir(arg=""):
    if arg:
        return arg
    return os.environ.get("DSH_ANCHOREDIT_DIR") or os.path.join(
        os.environ.get("USERPROFILE") or os.path.expanduser("~"), ".dsh", "anchoredit")


def jrows(p):
    out = []
    if not os.path.exists(p):
        return out
    for ln in io.open(p, encoding="utf-8", errors="replace"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


def aliases():
    """沿用 anchor 40 的别名表 + 记账.json 的说法，判「点名」用。"""
    out = {}
    try:
        cfg = json.load(io.open(os.path.join(ROOT, "anchor.json"), encoding="utf-8-sig"))
        for f, al in (cfg.get("chg_aliases") or {}).items():
            out[f] = list(al)
    except Exception:
        pass
    return out


def today_bodies():
    # 2026-11-29：索引换成 sqlite（原 jsonl 已退役）；没有库就当没有今天的变更行。
    try:
        import chgdb
        rows = chgdb.load_rows() or []
    except Exception:
        return ""
    today = time.strftime("%m-%d")
    return "\n".join((r.get("body") or "") for r in rows if (r.get("date") or "") == today)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="")
    ap.add_argument("--date", default=time.strftime("%Y%m%d"))
    ap.add_argument("--pending", action="store_true")
    ap.add_argument("--drops", action="store_true")
    ap.add_argument("--all", action="store_true", help="含 .tmp/plugins 等子目录（默认只看工作区根，与 anchor 40 同范围）")
    a = ap.parse_args()
    d = log_dir(a.dir)
    edits = jrows(os.path.join(d, "edits-%s.jsonl" % a.date))
    drops = jrows(os.path.join(d, "drops-%s.jsonl" % a.date))

    if a.drops:
        if not drops:
            print("今天没有大掉块记录（%s）" % d)
            return 0
        for x in drops:
            print("  %s  %s  %s → %s 行 / %s → %s 字符  (%s)" % (
                x.get("ts", "")[11:19], os.path.basename(x.get("path", "")),
                str(x.get("lines", "?")).split("→")[0], str(x.get("lines", "?")).split("→")[-1],
                str(x.get("chars", "?")).split("→")[0], str(x.get("chars", "?")).split("→")[-1],
                x.get("why", "")))
        return 0

    # 按文件聚合
    agg = {}
    for x in edits:
        p = x.get("path") or ""
        if not p:
            continue
        if not a.all and os.path.dirname(os.path.abspath(p)) != ROOT:
            continue          # 40 类只看根目录；子目录的编辑不参与「点名」对账
        e = agg.setdefault(p, {"n": 0, "last": "", "lines": None})
        e["n"] += 1
        e["last"] = max(e["last"], x.get("ts") or "")
        e["lines"] = x.get("lines")
    body = today_bodies()
    al = aliases()
    pend = []
    for p, e in sorted(agg.items(), key=lambda kv: -kv[1]["n"]):
        base = os.path.basename(p)
        stem = os.path.splitext(base)[0]
        names = [base] + list(al.get(base) or [])
        if len(stem) >= 4:
            names.append(stem)
        hit = any(n and n in body for n in names)
        if not hit:
            pend.append((base, e["n"], e["last"][11:19]))

    print("== anchoredit · %s（%s）==" % (a.date, d))
    print("  编辑记录 %d 条 · 涉及 %d 个文件 · 大掉块 %d 次" % (len(edits), len(agg), len(drops)))
    if pend:
        print("\n== 改了但今天变更行没点名（%d 个）==" % len(pend))
        for base, n, last in pend:
            print("  %-28s %2d 次  最后 %s" % (base, n, last))
        print("\n  修复：`python logchange.py \"...\" --p <k>`，正文里写上文件名（否则 chg.py --file 查不到）")
    else:
        print("\n  今天改过的文件都被变更行点名了。")
    if drops:
        print("\n== 大掉块（%d 次，用 --drops 看细节）==" % len(drops))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
