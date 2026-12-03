# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 archidx.py（sha256:ec62a82e）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""archidx.py —— 给 `archive/摘要/结论-归档.md` 生成**关键词索引**。

为什么（2026-11-26）：归档 25 条结论只有正文里的〔关键词：…〕标记，**没有总表**——
要查某件事在不在冷层，只能凭记忆 grep 关键词。这是记忆体系里最后一个「只能靠运气」的环节。

用法：
    python archidx.py            # 生成/覆盖 archive/摘要/结论-关键词索引.md
    python archidx.py --check    # 只核对：条目编号集合 = 索引编号集合（doccheck 第 33 类也查这个）
    python archidx.py --fix-counts   # 把「N 条」声明改成实际条数（闸 19 查的那几处）

判据：索引里的编号并集必须等于归档正文里的编号集合，一条不漏不重。
"""
import glob
import io
import os
import re
import sys

ARC = os.path.join("archive", "摘要", "结论-归档.md")
OUT = os.path.join("archive", "摘要", "结论-关键词索引.md")


def parse():
    rows = []
    for line in io.open(ARC, encoding="utf-8"):
        m = re.match(r"^(\d+)\.\s*〔关键词：(.+?)〕", line)
        if not m:
            continue
        num = int(m.group(1))
        kws = [k.strip() for k in re.split(r"[/·、]", m.group(2)) if k.strip()]
        rows.append((num, kws))
    return rows


def build(rows):
    idx = {}
    for num, kws in rows:
        for k in kws:
            idx.setdefault(k, []).append(num)
    lines = [
        "# 冷层关键词索引（由 `python archidx.py` 生成，别手改）",
        "",
        "> 用途：想知道「某件事是不是已经毕业进冷层了」，先查这里，再去 `结论-归档.md` 读原文。",
        "> 机检：`doccheck` 第 33 类核「索引编号并集 = 归档编号集合」。",
        "",
        "| 关键词 | 结论编号 |",
        "|---|---|",
    ]
    for k in sorted(idx):
        lines.append("| %s | %s |" % (k, " · ".join("#%d" % n for n in sorted(idx[k]))))
    nums = sorted(n for n, _ in rows)
    lines += ["", "共 **%d** 条结论 / **%d** 个关键词。" % (len(nums), len(idx)), ""]
    return "\n".join(lines)


def fix_counts(n):
    """把「N 条」声明改成实际条数。

    2026-12-02 加：毕业一次要改四处「N 条」——归档自身两处、摘要两处（`已毕业 N 条` /
    `原编号保留**、N 条（`）。手改必漏（当天就漏过），闸 19 会红但修起来要四处找。
    索性由这条命令一次改齐：**判断留给毕业那一刻，数字交给这里**。
    """
    changed = []
    arc = io.open(ARC, encoding="utf-8").read()
    a2 = re.sub(r"（\d+ 条，一次读完不贵）", "（%d 条，一次读完不贵）" % n, arc)
    a2 = re.sub(r"毕业正文（\d+ 条，原编号）", "毕业正文（%d 条，原编号）" % n, a2)
    if a2 != arc:
        io.open(ARC, "w", encoding="utf-8", newline="\n").write(a2)
        changed.append(os.path.basename(ARC))
    for p in sorted(glob.glob("摘要-*.md")):
        t0 = io.open(p, encoding="utf-8").read()
        t1 = re.sub(r"已毕业 \d+ 条", "已毕业 %d 条" % n, t0)
        t1 = re.sub(r"原编号保留\*\*、\d+ 条（", "原编号保留**、%d 条（" % n, t1)
        if t1 != t0:
            io.open(p, "w", encoding="utf-8", newline="\n").write(t1)
            changed.append(os.path.basename(p))
    return changed


def main():
    if not os.path.exists(ARC):
        print("找不到 %s" % ARC)
        return 1
    rows = parse()
    if not rows:
        print("解析不到任何带〔关键词：〕的条目 —— 守卫失效，先看归档格式")
        return 1
    if "--check" in sys.argv:
        if not os.path.exists(OUT):
            print("索引不存在：%s" % OUT)
            return 1
        got = set()
        for line in io.open(OUT, encoding="utf-8"):
            for m in re.finditer(r"#(\d+)", line):
                got.add(int(m.group(1)))
        want = {n for n, _ in rows}
        if got == want:
            print("索引与归档一致：%d 条结论 / %d 个编号" % (len(rows), len(want)))
            return 0
        print("不一致：索引多 %s / 少 %s" % (sorted(got - want), sorted(want - got)))
        return 1
    if "--fix-counts" in sys.argv:
        ch = fix_counts(len(rows))
        print("条数声明：%s" % ("改了 %s" % "、".join(ch) if ch else "已是最新，无需改"))
        return 0
    with io.open(OUT, "w", encoding="utf-8") as f:
        f.write(build(rows))
    print("已写 %s：%d 条结论 / %d 个关键词" % (OUT, len(rows), len({k for _, ks in rows for k in ks})))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
