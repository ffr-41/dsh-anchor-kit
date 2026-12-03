# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 rollchangelog.py（sha256:37fbc962）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""rollchangelog.py —— 把 `会话-变更.md` 滚到 N 条（默认 20），多出来的搬进归档。

用法：
    python rollchangelog.py            # 留 20 条（默认）
    python rollchangelog.py --keep 15
    python rollchangelog.py --dry-run  # 只报会滚哪几条，不动文件

规矩（2026-11-23 立）：
  * 只认行首 `- [MM-DD ]HH:MM` 的条目（2026-11-26 起新行带日期，历史行不带，两种都认）；
    文件头（说明 + 归档指引）永远不动。
  * **保留最新的 N 条**（条目升序 ⇒ 保留尾部、滚出头部）。第一版写反过，别再犯。
  * 滚出去的按今天日期开一个新块，追加到 `archive/会话-变更-归档.md`；不改写已有归档块。
  * **加锁**（2026-11-23 23:50）：多个会话会同时写这个文件，读-改-写必须有锁；
    锁是 `.tmp/changelog.lock`（内容 `pid 时间戳`），超过 60 秒视为陈旧锁可抢占。
  * 自带断言：写完回读，主文件条目数必须 == **实际写出去的那份**（按体量收敛时请求的 N 会被下调，
    拿请求的 N 比会在「刚过 95% 线」时假失败，2026-11-29 修）；归档块标题也写实际条数。
"""
import argparse
import datetime
import os
import pathlib
import re
import sys
import time

ROOT = pathlib.Path(os.environ.get("ANCHOR_WS") or pathlib.Path(__file__).resolve().parent)  # ANCHOR_WS 优先（bin 副本别当自己是项目）
# --- 名字表（2026-11-28 参数化）：能 import 就用声明，不能就退回本文件里的默认 ---
try:
    import acfg as _acfg
    CFG = _acfg.load(WS if "WS" in dir() else ".")
except Exception:
    CFG = {}


def _n(key, default):
    return CFG.get(key) or default

CH = ROOT / _n("changelog", "会话-变更.md")
ARCH = ROOT / _n("changelog_archive", "archive/会话-变更-归档.md")
LOCK = ROOT / ".tmp" / "changelog.lock"
ENTRY = re.compile(r"^- (?:\d\d-\d\d )?\d\d:\d\d")
LOCK_ENV = "DSH_CHANGELOG_LOCKED"


def acquire(timeout=15.0, poll=0.15, stale=60.0):
    """拿锁；陈旧锁（>stale 秒）直接抢占。返回 True/False。"""
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + timeout
    while True:
        try:
            fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, ("%d %.3f" % (os.getpid(), time.time())).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                pid, ts = LOCK.read_text(encoding="utf-8").split()
                if time.time() - float(ts) > stale:
                    LOCK.unlink(missing_ok=True)
                    continue
            except (ValueError, FileNotFoundError):
                LOCK.unlink(missing_ok=True)
                continue
            if time.time() > deadline:
                return False
            time.sleep(poll)


def release():
    LOCK.unlink(missing_ok=True)


def entries_of(lines):
    return [l for l in lines if ENTRY.match(l)]


FLOOR = 5          # 保底条数：别把上下文滚没
RATIO = 0.95       # 与 anchor 43 类同一条线（超 cap*0.95 就算超）


def _cap():
    """体量上限：优先读 记账.json 的 cap，退回 15000。"""
    try:
        import json
        return int(json.loads((ROOT / "记账.json").read_text(encoding="utf-8-sig")).get("cap") or 15000)
    except Exception:
        return 15000


def _assemble(header, kept):
    return "\n".join(header).rstrip("\n") + "\n\n" + "\n".join(kept).rstrip("\n") + "\n"


def work(keep, dry_run, cap=None, who=None):
    lines = CH.read_text(encoding="utf-8").split("\n")
    idx = [i for i, l in enumerate(lines) if ENTRY.match(l)]
    if not idx:
        print("没找到 `- [MM-DD ]HH:MM` 条目，不动")
        return 1

    cap = cap or _cap()
    limit = int(cap * RATIO)
    first_entry = idx[0]
    header = lines[:first_entry]

    # 滚动**前**的状态（2026-11-30 加）：闸 58 要用它判「该滚才滚」。
    # 不测这一对数，闸就只能看滚动后的结果，永远说不清「当时超没超」。
    orig_n = len(idx)
    orig_len = len(_assemble(header, lines))

    # 2026-11-29：两个判据都收 —— 条数 ≤ keep **且** 体量 ≤ cap×0.95。
    # 只按条数判的话，anchor 43 类（看体量）会红、而本脚本说「不动」，两边打架。
    k = max(1, min(keep, len(idx)))
    while True:
        split = idx[len(idx) - k]
        kept = lines[split:]
        body = _assemble(header, kept)
        if (len(body) <= limit and len(entries_of(kept)) <= keep) or k <= FLOOR:
            break
        k -= 1

    if len(idx) <= keep and len(_assemble(header, lines)) <= limit:
        print(f"变更 {len(idx)} 条 / {len(_assemble(header, lines))} 字，"
              f"都没超（条 ≤{keep} · 体 ≤{limit}），不动")
        return 0

    rolled = entries_of(lines[first_entry:split])
    if k != keep:
        print(f"  按体量收敛：keep {keep} → {k}（体量上限 {limit} 字，cap {cap} × 95%）")

    print(f"变更 {len(idx)} → {len(entries_of(kept))} 条，滚出 {len(rolled)} 条"
          + ("（dry-run，未写文件）" if dry_run else ""))
    if dry_run:
        for l in rolled:
            print("  roll:", l[:40])
        return 0

    # 2026-11-30 加：把**滚动前的状态**写进归档块，做成一行机器可读的凭据。
    # 由来：这天把变更表从 27 条滚到 9 条，事后**说不清是谁、用什么参数滚的**
    # （归档块只写了「留 N 条」）。判据「该滚才滚」要能被闸重算，就必须先记下
    # 原条数 / 原体量 / keep / cap / limit —— 闸 58 拿这几个数重算一遍，对不上就红。
    over = orig_n > keep or orig_len > limit
    decl = ("<!-- roll %s 原 %d 条 / %d 字 → 留 %d 条｜滚出 %d 条｜keep %d · cap %d · limit %d"
            " · 超限 %s%s -->"
            % (time.strftime("%Y-%m-%d %H:%M"), orig_n, orig_len, len(entries_of(kept)),
               len(rolled), keep, cap, limit, "是" if over else "否",
               (" · who " + who) if who else ""))
    block = ([f"## 滚动归档（{datetime.date.today()}，留 {len(entries_of(kept))} 条）", "", decl]
             + rolled)
    arch = ARCH.read_text(encoding="utf-8").rstrip("\n")
    ARCH.write_text(arch + "\n\n" + "\n".join(block).rstrip("\n") + "\n", encoding="utf-8")

    body = "\n".join(header).rstrip("\n") + "\n\n" + "\n".join(kept).rstrip("\n") + "\n"
    CH.write_text(body, encoding="utf-8")

    after = entries_of(CH.read_text(encoding="utf-8").split("\n"))
    # 2026-11-29 修：原来写的是 `== keep`（**请求**留几条），而上面循环会把 keep 按体量
    # 收敛成 k（k<keep）—— 于是「刚过 95% 线」那一刻断言必炸：文件其实写对了、exit=1，
    # 调用方（logchange.py）把这一行算成失败。改成跟**实际写出去的那份**比。
    want = len(entries_of(kept))
    assert len(after) == want, f"回读 {len(after)} 条，应留 {want}"
    print(f"回读校验 OK：主文件 {len(after)} 条；归档块 {datetime.date.today()} 新增 {len(rolled)} 条")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    # 2026-12-01 修：默认值原写 20，与 `anchor.json` 的 roll_gate.keep=30 **不一致** ——
    # 我裸跑一次就把「keep 20」写进滚动块，闸 58 当场红（正是它抓学习鱼-2 那次的那条）。
    # 判据：**工具的默认值必须等于约定值**，否则"照默认跑"就是一次违规。
    ap.add_argument("--keep", type=int, default=30)
    ap.add_argument("--cap", type=int, default=None,
                    help="体量上限（字符），默认读 记账.json 的 cap=15000；超 cap×0.95 就继续滚")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--who", default=None, help="谁滚的（写进归档凭据，闸 58 报错时才追得到人）")
    a = ap.parse_args()
    who = a.who or os.environ.get("ANCHOR_ROLL_WHO") or os.environ.get("DSH_SESSION_ID")

    if a.dry_run or os.environ.get(LOCK_ENV) == "1":
        return work(a.keep, a.dry_run, a.cap, who)
    if not acquire():
        print("另一个会话正持有变更锁（15 秒未释放），本次不滚；稍后重跑即可")
        return 3
    try:
        return work(a.keep, a.dry_run, a.cap, who)
    finally:
        release()


if __name__ == "__main__":
    raise SystemExit(main())
