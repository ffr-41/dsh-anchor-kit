# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 owner.py（sha256:564ccf0d）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""owner.py —— 文件归属判定：把「这文件该谁改」从历史里推出来，再跟手写的归属表对账。

为什么有它（2026-11-27）：归属现在**纯靠人记** —— 系列-大肥鱼.md 里那张表是 11-22
用户拍板写死的，之后 45 个文件被 ≥2 个会话改过，表里只覆盖 4 个。
而变更索引里早就有「谁在什么时候改了哪个文件」，够推了。

口径（写死，改口径要改这行）：
  「实际归属」= 近 window 天改动次数最多的会话；并列时取最近一次的那个。
  「声明归属」= 系列-大肥鱼.md §文件归属表第二列。
  判定：未声明 + ≥2 会话 → **空白**（最该补）；声明过但与历史不符 → **漂移**；一致 → 一致。

**这不是判据，是报告** —— 归属是人的决定，工具只负责把分歧摆出来。
用法：
    python owner.py                 # 全表 → 锚-归属账.md
    python owner.py 陪看-交接.md     # 只看一个
"""
import argparse
import collections
import io
import json
import os
import re
import time

ROSTER = "系列-大肥鱼.md"
AMBIG = set()          # 别名歧义：同一名字属于两个会话时，不归并，标出来
import chgdb  # 2026-11-29：索引换成 sqlite（原 jsonl 已退役）
OUT = "锚-归属账.md"


def declared():
    """从族谱卡的『文件归属』表读 (文件 → 声明者)。读不到返回 {}。"""
    if not os.path.exists(ROSTER):
        return {}
    txt = io.open(ROSTER, encoding="utf-8-sig").read()
    out = {}
    for ln in txt.splitlines():
        m = re.match(r"^\|\s*\[([^\]]+)\]\([^)]+\)\s*\|\s*(.+?)\s*\|", ln)
        if not m:
            continue
        f = m.group(1).strip()
        who = re.sub(r"\*\*|`", "", m.group(2)).strip()
        who = re.split(r"[（(]", who)[0].strip()
        if f and who and "文件" not in f:
            out[f] = who
    return out


def aliases():
    """代号 → 别名 反查表（同一会话的旧签名）。

    11-27 首跑就报了一次**假漂移**：`陪看-环境交接.md` 声明归「初号机」，
    历史里最多的是「学习线」—— 那是**同一个会话**（f2345b1c）的旧签名。
    族谱卡的「别名」列早写着这条分界（11-22 21:47 前叫学习线），所以别名必须归并。
    """
    if not os.path.exists(ROSTER):
        return {}
    out = {}
    for ln in io.open(ROSTER, encoding="utf-8-sig"):
        m = re.match(r"^\|\s*\**([^|*]+?)\**\s*\|\s*`?session-([0-9a-f]{8})", ln)
        if not m:
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        code = re.sub(r"\*\*", "", m.group(1)).strip()
        if len(cells) < 5:
            continue
        alias_cell = re.sub(r"[（(][^)）]*[)）]", "", cells[3])   # 去括号说明
        for al in re.split(r"[/、,，]", alias_cell):
            al = al.strip().strip("*` ")
            if not al or al == code:
                continue
            if al in out and out[al] != code:
                # 同一个名字属于两个会话（「学习线」既是初号机的旧签名，
                # 又是学习鱼-2 的新签名）——**不归并**，标出来，别猜。
                AMBIG.add(al)
                out.pop(al, None)
            elif al not in AMBIG:
                out[al] = code
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file", nargs="?")
    ap.add_argument("--days", type=int, default=30)
    a = ap.parse_args()

    if not chgdb.has_db():
        print("没有 %s —— 先跑 python chgindex.py" % chgdb.db_path().name)
        return 2
    rows = []
    rows_all = chgdb.load_rows() or []
    for o in rows_all:
        if o.get("src") == "锚-标题索引.jsonl":
            continue
        rows.append(o)

    now = time.time()
    cutoff = now - a.days * 86400
    ALIAS = aliases()
    per = collections.defaultdict(lambda: collections.Counter())
    last = {}
    for r in rows:
        ts = 0.0
        d, hm = r.get("date") or "", r.get("time") or ""
        if d:
            try:
                ts = time.mktime(time.strptime("%d-%s %s" % (time.localtime().tm_year, d, hm),
                                               "%Y-%m-%d %H:%M"))
            except ValueError:
                ts = 0.0
        if ts and ts < cutoff:
            continue
        body = r.get("body") or ""
        who = r.get("who") or "?"
        who = ALIAS.get(who, who)          # 旧签名归并到代号（否则报假漂移）
        # 只算 .md：脚本的归属不需要表（谁写的谁改），共享文档才需要。
        # 「摘要-*」每人独占一份，也不存在归属问题。
        for f in set(re.findall(r"[\w\u4e00-\u9fa5.\-]+\.md", body)):
            if f.startswith("摘要-"):
                continue
            per[f][who] += 1
            stamp = "%s %s" % (d or "—", hm)
            if stamp > (last.get(f) or ""):
                last[f] = stamp

    decl = declared()
    names = sorted(per) if not a.file else [a.file]
    out = []
    for f in names:
        c = per.get(f) or collections.Counter()
        total = sum(c.values())
        infer = c.most_common(1)[0][0] if c else ""
        d = decl.get(f, "")
        if not d and len(c) >= 2:
            verdict = "**空白**（多会话改过，没声明）"
        elif not d:
            verdict = "未声明（单人改）"
        elif infer and infer != d:
            verdict = "**漂移**（历史最多是 %s）" % infer
        elif d:
            verdict = "一致"
        else:
            verdict = "声明了但近 %d 天没动过" % a.days
        out.append((f, d or "—", infer or "—", total, last.get(f, "—"), verdict))

    out.sort(key=lambda x: (0 if "空白" in x[5] else 1 if "漂移" in x[5] else 2, -x[3]))
    blank = [x for x in out if "空白" in x[5]]
    drift = [x for x in out if "漂移" in x[5]]

    print("== 归属判定（近 %d 天 · %d 个被改过的文件 · 声明表覆盖 %d 个）==" % (a.days, len(per), len(decl)))
    if AMBIG:
        print("  ⚠ 别名歧义（同一名字属于两个会话，**不归并**）：%s" % "、".join(sorted(AMBIG)))
    print("**空白 %d 个**（多会话改过但没声明）· **漂移 %d 个**（声明与历史不符）" % (len(blank), len(drift)))
    for x in out[:8]:
        print("  %-22s 声明=%-6s 历史最多=%-6s %2d 次   %s" % (x[0][:22], x[1][:6], x[2][:6], x[3], x[5]))

    L = ["# 锚 · 归属账（从历史推出来的『该谁改』）", "",
         "> 由 `owner.py` 生成，别手改。**报告，不是判据** —— 归属是人的决定，工具只摆分歧。",
         "> 口径：「实际归属」= 近 %d 天改动次数最多的会话；「声明归属」= `系列-大肥鱼.md` §文件归属表。" % a.days,
         "> 判定：未声明 + ≥2 会话 = **空白**（最该补）· 声明与历史不符 = **漂移** · 其余 = 一致。", "",
         "**被改过的文件 %d 个 · 声明表覆盖 %d 个 · 空白 %d · 漂移 %d**"
         % (len(per), len(decl), len(blank), len(drift)), "",
         "| 文件 | 声明 | 历史最多 | 次数 | 最近一次 | 判定 |", "|---|---|---|---|---|---|"]
    for x in out:
        L.append("| %s | %s | %s | %d | %s | %s |" % x)
    io.open(OUT, "w", encoding="utf-8", newline="\n").write("\n".join(L) + "\n")
    print("已写 %s" % OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
