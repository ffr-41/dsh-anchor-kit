# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 spotcheck.py（sha256:c98c2aef）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""spotcheck.py —— **抽检账本**：「抽检 3 条」的记账，用来量热层结论的陈旧率。

为什么（2026-11-26）：压后 7 步里写着「抽检 3 条，结果写进当天变更行」，但这是**人肉、易漏、
无法汇总**的。抽检的价值是给出一个数：热层里写的结论，现在还有几条是真的。

用法：
    python spotcheck.py add 3 2 "摘要 233→239 错，其余两条对"   # 抽 3 条，命中 2 条，备注
    python spotcheck.py            # 看最近 5 次的命中率 + 判据
    python spotcheck.py --all

判据（立在脚本里）：最近 5 次合并命中率 < 90% → **热层在说假话**，该整层复核，而不是逐条修。

2026-11-30 加 `--kind`：**这个账本只管「文档题」**（抽 §1 的摘要结论去对原文）。
「自我题」（压后 3 问：上次聊到哪 / 答应过什么 / 你说过不要什么）**不进这个陈旧率** ——
它错的含义是「卡没长住」，不是「摘要腐了」。自我题用 `--kind self` 单记，方便数，不参与 90% 线。
"""
import argparse
import io
import json
import os
import time

LOG = os.path.join(".tmp", "spotcheck.log")


def load():
    rows = []
    if not os.path.exists(LOG):
        return rows
    for line in io.open(LOG, encoding="utf-8"):
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", default="show")
    ap.add_argument("n", nargs="?", type=int, default=0)
    ap.add_argument("hit", nargs="?", type=int, default=0)
    ap.add_argument("note", nargs="?", default="")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--kind", choices=["doc", "self"], default="doc",
                    help="doc=文档题（进 90%% 陈旧率）· self=自我题（压后 3 问，不进）")
    a = ap.parse_args()

    rows = load()
    if a.cmd == "add":
        if a.n <= 0 or a.hit < 0 or a.hit > a.n:
            print("用法：python spotcheck.py add <抽了几条> <对了几条> \"备注\"")
            return 2
        row = {"ts": time.strftime("%Y-%m-%d %H:%M"), "n": a.n, "hit": a.hit,
               "kind": a.kind, "note": a.note}
        os.makedirs(".tmp", exist_ok=True)
        with io.open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print("已记（%s）：抽 %d / 对 %d —— %s" % (a.kind, a.n, a.hit, row["ts"]))
        rows = load()

    if not rows:
        print("还没有记录。抽检一次：python spotcheck.py add 3 3 \"压后抽了哪三条\"")
        return 0
    show = rows if a.all else rows[-5:]
    docs = [r for r in show if r.get("kind", "doc") == "doc"]
    selfs = [r for r in show if r.get("kind") == "self"]
    n = sum(r["n"] for r in docs)
    hit = sum(r["hit"] for r in docs)
    rate = 100.0 * hit / n if n else 0.0
    print("== spotcheck（最近 %d 次）==" % len(show))
    for r in show:
        print("  %s  [%s] 抽 %d 对 %d  %.0f%%  %s"
              % (r["ts"], r.get("kind", "doc"), r["n"], r["hit"],
                 100.0 * r["hit"] / r["n"], r["note"][:40]))
    print("\n文档题合计：抽 %d / 对 %d = **%.1f%%**（90%% 线只算这个）" % (n, hit, rate))
    if selfs:
        sn = sum(r["n"] for r in selfs)
        sh = sum(r["hit"] for r in selfs)
        print("自我题：%d 次 · 抽 %d 对 %d（%.0f%%）—— 它错 = 卡没长住，不是摘要腐"
              % (len(selfs), sn, sh, 100.0 * sh / sn if sn else 0.0))
    if not n:
        print("（还没有文档题记录 —— 90% 线判不了）")
    elif rate < 90:
        print("⚠ 低于 90% —— 按判据：不是逐条修，是**整层复核热层**（摘要 §1 与实际对一遍）。")
    else:
        print("≥ 90%，热层暂时可信。")
    print("账本 2026-11-26 建，之前的抽检没有记录。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
