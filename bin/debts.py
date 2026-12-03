# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 debts.py（sha256:7308f269）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""debts.py —— 跨会话「摘要里的旧数」欠账表（只读，不改别人的文件）。

为什么（2026-11-26）：规则禁止我改别人的摘要，于是「别人的摘要里写着旧数」变成**无人问责**。
  能做的只有 notify，但 notify 之前得先知道差了什么。这个脚本把差距摊开：
  每个 `摘要-*.md` 里写死的 doccheck 项数 / 片账行数 / 速查行数，跟**实测**比。

用法：python debts.py
判据：有欠账就 exit 1（可以进 check.py，但目前只做报告，先观察一周再决定要不要变红）。
"""
import io
import json
import os
import re
import sys


def read(p):
    return io.open(p, encoding="utf-8").read()


def lines(p):
    return len(read(p).splitlines())


# --- 名字表（2026-11-28 参数化）：能 import 就用声明，不能就退回默认 ---
try:
    import acfg as _acfg
    CFG = _acfg.load(".")
except Exception:
    _acfg, CFG = None, {}


def _n(key, default):
    return CFG.get(key) or default


def _is_summary(x):
    if _acfg is not None:
        return _acfg.is_summary(x, CFG)
    return x.startswith("摘要-") and x.endswith(".md")


def live():
    """实测三数：doccheck 项数 / 片账行数 / 速查行数。算不出来给 None（不制造假欠账）。"""
    dc = None
    try:
        import subprocess
        p = subprocess.run([sys.executable, "doccheck.py"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        out = (p.stdout or "") + (p.stderr or "")
        # 只认汇总行「全部通过（N 项，FAIL 0）」—— 直接抓第一个 `N 项` 会抓到中途的
        # 「扫 23 项」之类，实测把 71 读成 23（2026-11-28 重建时踩到）。
        m = (re.search(r"全部通过（(\d+) 项", out)          # 全绿时的汇总行
             or re.search(r"共 (\d+) 项检查", out))          # 有红时的汇总行
        if m:
            dc = int(m.group(1))
    except Exception:
        dc = None
    ledger = _n("ledger", "台词-片账.md")
    plan = None
    if os.path.exists(ledger):
        plan = sum(1 for l in read(ledger).splitlines()
                   if re.match(r"^\|\s*`?BV[0-9A-Za-z]{10}`?", l))
    qr = _n("quickref", "陪看-速查.md")
    return {"doccheck": dc, "片账": plan, "速查": lines(qr) if os.path.exists(qr) else None}


def main() -> int:
    now = live()
    pats = [
        ("doccheck", re.compile(r"doccheck[^\n]{0,25}?(\d+)\s*项")),
        ("片账", re.compile(r"片账[^\n]{0,12}?(\d+)\s*行")),
        ("速查", re.compile(r"速查[^\n]{0,10}?(\d+)\s*行")),
    ]
    rows = []
    for f in sorted(x for x in os.listdir(".") if _is_summary(x)):
        txt = read(f)
        for name, pat in pats:
            want = now.get(name)
            if not want:
                continue
            for m in pat.finditer(txt):
                # 带日期的行是历史快照，不算欠账
                line_start = txt.rfind("\n", 0, m.start()) + 1
                line_end = txt.find("\n", m.end())
                line = txt[line_start:line_end if line_end > 0 else len(txt)]
                if re.search(r"20\d{2}-\d{2}-\d{2}", line):
                    continue
                claimed = int(m.group(1))
                tol = max(1, round(want * 0.03)) if "约" in line else 0
                if abs(claimed - want) > tol:
                    rows.append((f, name, claimed, want))

    print("== debts（%s）==" % "只读报告")
    print("实测：doccheck %s 项 · 片账 %s 行 · 速查 %s 行"
          % (now["doccheck"], now["片账"], now["速查"]))
    if not rows:
        print("\n没有欠账（或别人的摘要里没写死这些数）。")
        return 0
    print("\n%-24s %-9s %-8s %-8s" % ("摘要", "项", "写的", "实测"))
    for f, name, c, w in rows:
        print("%-24s %-9s %-8d %-8d" % (f, name, c, w))
    print("\n处理：**别直接改别人的文件**——用 `broadcast.py` 写卡 + `notify_session` 打给对应会话。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
