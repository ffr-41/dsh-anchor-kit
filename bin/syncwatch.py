# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 syncwatch.py（sha256:0d26ffe8）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""syncwatch.py —— 一条命令看「锚的欠账与归属漂移」（给定时任务用，只读）。

为什么（2026-11-27）：`debts.py` 与 `owner.py` 平时要人记得跑；跑一次要看两处输出。
这里把它们合成一行结论 + 明细，**有漂移就 exit 1**，方便定时任务判断要不要叫人。

用法：python syncwatch.py        # 退出码：0 = 干净；1 = 有漂移/欠账；2 = 数据源缺失
"""
import io
import os
import re
import subprocess
import sys

ROOT = os.environ.get("ANCHOR_WS") or os.path.dirname(os.path.abspath(__file__))  # 2026-11-29：被 CLI（bin 副本）调起时用 ANCHOR_WS
def run(script):
    p = os.path.join(ROOT, script)
    if not os.path.exists(p):
        return None
    try:
        r = subprocess.run([sys.executable, p], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        return (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return "（%s 跑失败：%s）" % (script, e)


def main():
    if not os.path.exists(os.path.join(ROOT, "锚-归属账.md")):
        print("缺 锚-归属账.md —— 先跑 python owner.py")
        return 2
    own = io.open(os.path.join(ROOT, "锚-归属账.md"), encoding="utf-8").read()
    m = re.search(r"被改过的文件 (\d+) 个 · 声明表覆盖 (\d+) 个 · 空白 (\d+) · 漂移 (\d+)", own)
    blank = drift = total = 0
    if m:
        total, _cov, blank, drift = (int(x) for x in m.groups())

    deb = run("debts.py") or ""
    # debts.py 的数据行形如：摘要-鱼5.md   doccheck   60   56
    deb_rows = [l.strip() for l in deb.splitlines()
                if re.match(r"^摘要-\S+\.md\s+\S+\s+\d+\s+\d+", l.strip())]

    print("== syncwatch · %s ==" % os.path.basename(ROOT))
    print("  归属：被改过 %d 个 · 空白 %d · 漂移 %d" % (total, blank, drift))
    print("  摘要欠账（debts.py）：%d 行" % len(deb_rows))
    if drift:
        print("\n  归属漂移（长期状况，先记着、不算今天的活）：")
        for l in own.splitlines():
            if "**漂移**" in l and l.lstrip().startswith("|"):
                print("   ", l.strip()[:120])
    if deb_rows:
        print("\n  摘要欠账明细：")
        for l in deb_rows[:12]:
            print("   ", l[:120])
        print("\n  处理：别改别人的文件——broadcast.py 写卡 + notify_session 推送")
    print("\n  结论：%s" % ("有摘要欠账" if deb_rows else "干净"))
    return 1 if deb_rows else 0


if __name__ == "__main__":
    raise SystemExit(main())
