# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 chg.py（sha256:d853acae）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""chg.py —— 查「我们改过什么」（读 chgindex.py 建的索引）。

    python chg.py 67            # 全文含「67」
    python chg.py 59 项          # 多个词 = 都要含
    python chg.py --file 摘要-初号机.md
    python chg.py --who 鱼1
    python chg.py --today        # 只列今天的变更行，按会话分组
    python chg.py 压缩 --limit 5

为什么要有它：锚的所有检查都在查「**盘上现在是什么**」，没有一样在查
「**谁在什么时候把它改成这样**」。今天三次翻车都栽在这半边。
"""
import argparse
import io
import json
import os
import pathlib

# 与 chgindex.py 同一约定：**根 = 脚本所在目录**（2026-11-27 统一；原来用 cwd，
# 从别处调用会去查调用者目录里的索引，换项目就串台）。
ROOT = pathlib.Path(os.environ.get("ANCHOR_WS") or pathlib.Path(__file__).resolve().parent)  # ANCHOR_WS 优先（bin 副本别当自己是项目）
_CFG = {}
try:
    _cp = ROOT / "记账.json"
    if _cp.exists():
        _CFG = json.loads(_cp.read_text(encoding="utf-8-sig"))
except Exception:
    _CFG = {}
import chgdb  # noqa: E402  （2026-11-29：机读层换成 sqlite）


def main():
    ap = argparse.ArgumentParser(description="查变更索引")
    ap.add_argument("terms", nargs="*", help="要同时命中的关键词（不区分大小写）")
    ap.add_argument("--file", default=None, help="只查提到某个文件的记录")
    ap.add_argument("--who", default=None, help="只查某个会话")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--all", action="store_true", help="打印命中条数，不截断")
    ap.add_argument("--no-refresh", action="store_true", help="不自动重建账（调试用）")
    ap.add_argument("--today", action="store_true",
                    help="只列今天的变更行，按会话分组（压后开工用：变更表尾 5 条会被陪看记录挤掉）")
    a = ap.parse_args()

    if not chgdb.has_db():
        print("没有 %s —— 先跑 python chgindex.py" % chgdb.db_path().name)
        return 2

    # 账比源旧就重建一次（B），并把「本账生成于 X」打出来（A）——
    # 派生件最危险的形态是**旧账长得跟新账一样**，不会报错。
    try:
        import chgindex
        if not a.no_refresh and chgindex.refresh_if_stale():
            print("（账比源旧 → 已自动重建）")
    except Exception as exc:
        print("（自动刷新失败：%s —— 读到的是旧账，自己跑 python chgindex.py）" % type(exc).__name__)

    rows = chgdb.load_rows() or []
    meta = chgdb.read_meta()
    if meta:
        print("（账生成于 %s · 源最后变更 %s）"
              % (meta.get("at_local", "?"),
                 __import__("time").strftime("%m-%d %H:%M", __import__("time").localtime(meta.get("src_max") or 0))))

    terms = [t.lower() for t in a.terms]
    hit = []
    for r in rows:
        hay = (r.get("body") or "").lower()
        if terms and not all(t in hay for t in terms):
            continue
        if a.file and a.file not in (r.get("body") or ""):
            continue
        if a.who and a.who not in (r.get("who") or ""):
            continue
        hit.append(r)

    # --today：2026-11-27 加。起因是我压后开工时按规矩读了「变更表尾 5 条」，
    # 但那 5 条已经被鱼1 的陪看记录占满（她一场片写 8 条）——早上 12:21/12:32 的锚工作
    # 早已滚出视野，于是我把「今天做过的结构活」说成「今天没进展」。
    # 尾 5 条这个入口在长陪看后必然失效，所以给一个不依赖「表里还剩什么」的入口。
    if a.today:
        import time as _t
        _d = _t.strftime("%m-%d")
        hit = [r for r in hit if (r.get("date") or "") == _d]
        hit.sort(key=lambda r: (r.get("time") or ""))
        print("== 今天（%s）的变更：%d 条 · %d 个会话 =="
              % (_d, len(hit), len({r.get("who") for r in hit})))
        bywho = {}
        for r in hit:
            bywho.setdefault(r.get("who") or "?", []).append(r)
        for w, rs in sorted(bywho.items(), key=lambda kv: -len(kv[1])):
            print("  %-22s %2d 条  %s–%s"
                  % (w, len(rs), rs[0].get("time"), rs[-1].get("time")))
        print("")
        for w, rs in sorted(bywho.items(), key=lambda kv: -len(kv[1])):
            print("[%s]" % w)
            for r in (rs if a.all else rs[:3]):
                print("  %s  %s" % (r.get("time"),
                                    (r.get("body") or "").replace("\n", " ")[:80]))
            if not a.all and len(rs) > 3:
                print("  …… 还有 %d 条（--all 看全部）" % (len(rs) - 3))
        return 0

    print("命中 %d 条（索引共 %d 条）" % (len(hit), len(rows)))
    show = hit if a.all else hit[-a.limit:]
    for r in show:
        body = (r.get("body") or "").replace("\n", " ")
        print("  %s %s  %-10s %s" % (r.get("date") or "  -  ", r.get("time"),
                                     r.get("who"), body[:110]))
    if not a.all and len(hit) > len(show):
        print("  …… 只显示最后 %d 条，加 --all 看全部" % len(show))

    # --file 时补「谁动过它 + 现在谁在值班」（5 的呈现：数据早就有，缺的是摆到眼前）
    if a.file:
        who = {}
        for r in hit:
            who.setdefault(r.get("who") or "?", []).append(
                # 旧格式没日期：用 0000-00 打底，否则 "??-??" 按字符串会排到最新
                "%s %s" % (r.get("date") or "0000-00", r.get("time")))
        if who:
            top = sorted(who.items(), key=lambda kv: len(kv[1]), reverse=True)[:5]
            print("\n动过 %s 的会话（次数 · 最后一次）：" % a.file)
            for w, stamps in top:
                last = max(stamps).replace("0000-00 ", "— ")
                print("  %-10s %2d 次 · %s" % (w, len(stamps), last))
        duty = "读不到"
        try:
            import subprocess
            import sys as _sys
            rr = subprocess.run([_sys.executable, "fish.py", "status"], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=15)
            ls = (rr.stdout or b"").decode("utf-8", "replace").splitlines()
            if ls:
                duty = ls[0].replace("值班：", "").strip()
        except Exception as exc:
            duty = "读不到（%s）" % type(exc).__name__
        print("值班：%s" % duty)
        if duty and duty not in ("空",) and not duty.startswith("读不到"):
            print("  ⚠ 有人拿着值班 —— 这个文件可能正在被改。动手前先确认，别像 11-26 那样抢着写。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
