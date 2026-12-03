# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 genclaim.py（sha256:a4f5fbd1）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""声明生成器（2026-12-01 立，治「写死数字必腐」）。

问题：文档里写死的数（速查 212 行、交接单 505 行、doccheck 35 项…）**每次改结构都要人工追一遍**，
今天为此返工了四轮（250→187→210→212、415→496→503→505）。

做法（照 `文件清单.md` 的路子）：把「声明」收进 `声明源.json` —— 每条形如
  {id, 说明, 源: {file, how: lines|chars|count, regex?}, 声明: [{file, regex}]}
真值**现算**，然后：
  python genclaim.py --check   只比对，不写；不一致 exit 1（给 check.py 用）
  python genclaim.py --apply   把声明处的数字改写成真值（改完仍要跑 check.py）

**判据**：真值只来自「现算」，声明只是它的投影；投影坏了就重算，不手改。
"""
import argparse
import glob
import io
import json
import os
import re
import sys

WS = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(WS, "声明源.json")


def read(p):
    return io.open(os.path.join(WS, p), encoding="utf-8").read()


def compute(spec):
    """按 spec 算真值：lines / chars / count(正则) / files(glob)"""
    how = spec.get("how", "lines")
    if how == "files":
        return len(glob.glob(os.path.join(WS, spec["glob"]), recursive=True))
    t = read(spec["file"])
    if how == "lines":
        return len(t.splitlines())
    if how == "chars":
        return len(t)
    if how == "count":
        return len(re.findall(spec["regex"], t, re.M))
    if how == "count_section":
        # 2026-12-03：从闸 55 迁入时补的两条 —— 它的数法是「某个二级节里数条目/数表行 + offset」，
        # 而 genclaim 原来只支持整文件。**合并的前提是引擎能表达对方的口径**，否则合了也是假合。
        sec = spec.get("section") or ""
        i = t.find(sec)
        if i < 0:
            raise SystemExit("count_section 找不到节：%s（%s）" % (sec, spec.get("file")))
        j = t.find("\n## ", i + len(sec))
        body = t[i: j if j != -1 else len(t)]
        mode = spec.get("count") or "numbered_items"
        if mode == "numbered_items":
            n = len(re.findall(r"^\d+\.\s", body, re.M))
        elif mode == "table_rows":
            rows = [l for l in body.split("\n") if l.strip().startswith("|")]
            n = max(0, len(rows) - 2)      # 去掉表头与分隔行
        else:
            raise SystemExit("未知 count 方式：%s" % mode)
        return n + int(spec.get("offset") or 0)
    raise SystemExit("未知 how: %s" % how)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if not os.path.exists(SRC):
        print("没有 声明源.json，跳过")
        return 0

    claims = json.load(io.open(SRC, encoding="utf-8"))["claims"]
    bad, fixed, total = [], 0, 0
    dead = []
    for c in claims:
        v = compute(c["源"])
        for d in c["声明"]:
            path = os.path.join(WS, d["file"])
            if not os.path.exists(path):
                continue
            t = io.open(path, encoding="utf-8").read()
            hits = list(re.finditer(d["regex"], t))
            if not hits:
                # 2026-12-03：**从闸 55 迁入时保住它的下限能力**。
                # 原来这里 `continue` —— 正则漂了、文档不再写这个数时**静默跳过**，
                # 「以为在守、其实早失效」可以存在很久（闸 55 的 require_min 就是治这个）。
                if int(c.get("require_min") or 1) > 0:
                    dead.append("%s: 声明处 0 命中（.%s 的 %r 一条都没匹配）"
                                % (c.get("说明"), d["file"], d["regex"][:40]))
                continue
            total += 1
            for m in hits:
                got = int(m.group(1))
                if got == v:
                    continue
                if a.apply:
                    t = t[:m.start(1)] + str(v) + t[m.end(1):]
                    hits = list(re.finditer(d["regex"], t))
                else:
                    bad.append("%s: %s 写 %d（应 %d）" % (d["file"], c["说明"], got, v))
            if a.apply:
                io.open(path, "w", encoding="utf-8", newline="\n").write(t)
                fixed += 1

    if a.apply:
        print("声明生成：扫 %d 处，改写了 %d 个文件" % (total, fixed))
        return 0
    if dead:
        print("**声明处 0 命中 %d 条**（正则漂了，或文档已不再写这个数 —— 前者要改正则，后者该删声明）："
              % len(dead))
        for d0 in dead:
            print("  · " + d0)
        return 1
    if bad:
        print("声明过期 %d 处：" % len(bad))
        for b in bad:
            print("  - " + b)
        return 1
    print("声明全部新鲜（%d 处，真值现算）" % total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
