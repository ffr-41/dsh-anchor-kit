# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 bincheck.py（sha256:d3920ea8）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""bincheck.py —— 验「bin 副本能从工作区跑」（闸）。

为什么需要它（2026-11-29）：一天里同一类错踩了三次 —— `report editlog` 报「涉及 0 个文件」、
`report owner` 找不到 `.db`、`build chgindex` 报「一行变更记录都没解析到」（差点把库写空）。
病根都是：**脚本拿「自己所在目录」当工作区**，而 bin 副本的目录不是项目。

修法是让它们认 `ANCHOR_WS`（`anchor.mjs` 会导出）。但「改了」≠「以后不会再坏」，所以加这道闸，
并且**成对验、看内容而不是只看退出码**：

    cwd 故意设成 BIN（模拟 CLI 从 bin 调起副本）
      · 给 ANCHOR_WS → 输出里必须出现「真数据」的标记；
      · 不给 → 必须找不到（标记不出现，或退出码非 0）。

第一版只看退出码，结果两种都给 0 —— 因为这些脚本「读不到也优雅退出」，
**退出码对这件事没有分辨力**（这条本身值得记）。
"""
import os
import subprocess
import sys

WS = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.join(WS, "plugins", "anchor-kit", "bin")

# (脚本, 参数, 「读到真数据」的标记)
CASES = [
    ("cardstat.py", [], "张"),
    ("finder.py", ["锚"], "评估-锚"),   # 用「真命中到的文件名」当标记；"扫 N 行" 正负两边都有，没分辨力
]


def run(script, args, with_env):
    env = dict(os.environ)
    if with_env:
        env["ANCHOR_WS"] = WS
    else:
        env.pop("ANCHOR_WS", None)
    r = subprocess.run([sys.executable, os.path.join(BIN, script)] + args,
                       cwd=BIN, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _genbin_check():
    """2026-12-03：把「副本与源一致」收进来 —— 原来 `genbin --check` 是独立一件体检，
    与 `bincheck`（副本能不能跑）守的是同一件事的两个侧面，看红要跳两处。
    现在合成一件：先验一致，再验能跑。"""
    import subprocess
    import sys
    g = os.path.join(WS, "plugins", "anchor-kit", "genbin.py")
    if not os.path.exists(g):
        print("  （没有 genbin.py，跳过一致性那半）")
        return 0
    r = subprocess.run([sys.executable, g, "--check"], capture_output=True, text=True)
    out = (r.stdout or "") + (r.stderr or "")
    print("  " + "\n  ".join(l for l in out.strip().split("\n")[-3:] if l.strip()))
    return r.returncode


def main():
    if _genbin_check() != 0:
        print('bin 副本与源不一致 → 先跑 genbin.py')
        return 1
    if not os.path.isdir(BIN):
        print("bin/ 不存在（未打包）—— SKIP")
        return 2
    bad = 0
    for script, args, marker in CASES:
        if not os.path.exists(os.path.join(BIN, script)):
            print("  ? %-14s 不在 bin 里，跳过" % script)
            continue
        pos_rc, pos_out = run(script, args, True)
        neg_rc, neg_out = run(script, args, False)
        pos_ok = pos_rc == 0 and marker in pos_out
        neg_ok = neg_rc != 0 or marker not in neg_out
        if pos_ok and neg_ok:
            print("  ✓ %-14s 给 ANCHOR_WS 读到数据、不给就读不到（成对成立）" % script)
        else:
            bad += 1
            if not pos_ok:
                print("  FAIL %-14s 给了 ANCHOR_WS 仍读不到（exit=%d，找不到标记「%s」）：%s"
                      % (script, pos_rc, marker, pos_out.strip()[-120:]))
            if not neg_ok:
                print("  FAIL %-14s 不给 ANCHOR_WS 也读到了 —— 本闸失去分辨力"
                      "（它可能用了别的路径，或标记选得不对）" % script)
    print("\nbincheck：%d 组%s" % (len(CASES), "全对" if not bad else "，%d 组不对" % bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
