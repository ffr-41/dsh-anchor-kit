# -*- coding: utf-8 -*-
"""anchor_init.py —— 一条命令开一个「锚」项目。

它做五件，人只填内容：

  1. 把可移植脚本拷进目标目录（anchor / shape / chg / chgindex / logchange / rollchangelog / archidx / check）
  2. 跑 `shape.py --new <代号>` 长出 11 份骨架（摘要 / 交接 / 地图 / 变更 / 冷层三份 / 三份声明）
  3. 把 `anchor-<代号>.json` 改名成 `anchor.json`（这样 `python anchor.py check` 不用带 --config）
  4. 写一份最小 `checks.json`（只有 anchor 一件 —— 新项目还没有别的检查器）
  5. 立刻跑一次体检，并把退出码翻译成人话

用法：
    python anchor_init.py --dir <目录> --code <代号> [--session session-xxxxxxxx] [--force] [--no-check]
"""
import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# 拷什么：bin/ 里的**全部文件**，除了本脚本和 CLI 包装。
# 2026-11-29 改：原来是一份手写清单，和 syncbin.py 的清单是两份 —— 当天就漂了
# （bin 里的 anchor.py 还是 26 个检查点，根目录已 28，于是新项目 expect_checks 对不上）。
SKIP_COPY = {"anchor_init.py", "anchor.mjs"}


def scripts_to_copy():
    here = os.path.dirname(os.path.abspath(__file__))
    out = []
    for f in sorted(os.listdir(here)):
        if f in SKIP_COPY or f.startswith("."):
            continue
        if os.path.isfile(os.path.join(here, f)):
            out.append(f)
    return out

MIN_CHECKS = {
    "_说明": "体检清单：check.py 只执行这里。新项目先只有 anchor 一件，长出自己的检查器后往 items 里加。",
    "items": [{"name": "anchor", "cmd": ["anchor.py", "check", "--root", "."]}],
}


def run(cmd, cwd):
    p = subprocess.run([sys.executable] + cmd, cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout or ""), (p.stderr or "")


def main():
    ap = argparse.ArgumentParser(description="一条命令开一个「锚」项目")
    ap.add_argument("--dir", required=True, help="目标目录（不存在就建）")
    ap.add_argument("--code", required=True, help="代号，例：学习鱼")
    ap.add_argument("--session", default="session-xxxxxxxx", help="会话 id（占位，之后改）")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的脚本/骨架")
    ap.add_argument("--no-check", action="store_true", help="装完不跑体检")
    a = ap.parse_args()

    root = os.path.abspath(a.dir)
    if root == os.getcwd():
        print("拒绝：--dir 不要指向当前目录（会把演示文件撒进来）")
        return 2
    os.makedirs(root, exist_ok=True)

    print("== anchor init · %s → %s ==" % (a.code, root))

    # 1) 骨架 —— **必须先做**：shape.py 拒绝在「自己所在目录」生成，
    #    而脚本一旦先拷进 root，bin/shape.py 的 __file__ 就还在 bin、但 root 里那份会变成
    #    “自己所在目录”。所以用 bin 里那份、在拷贝之前跑。
    # 已初始化过就别再长一遍骨架：shape.py 会把 `anchor-<代号>.json` 又生成一份
    # （第一轮已改名成 anchor.json），留下两个声明文件互相打架。
    already = os.path.exists(os.path.join(root, "anchor.json")) and not a.force
    if already:
        made = 0
        print("  骨架：已初始化（anchor.json 在），跳过；--force 可覆盖")
    else:
        code, out, err = run([os.path.join(HERE, "shape.py"), "--new", a.code,
                              "--dir", root, "--session", a.session], cwd=root)
        if code != 0:
            print("  !! shape.py 失败（exit=%d）\n%s\n%s" % (code, out, err))
            return 2
        made = sum(1 for l in out.splitlines() if l.strip().startswith("+ "))
        # 2026-12-02：把 shape 的**跳过/改写**说给用户听。原来只数「+ 」行，
        # 于是「AGENTS.md 被跳过」这条静默消失 —— 接入已有项目时这恰恰是最要紧的一条。
        for _l in out.splitlines():
            _s = _l.strip()
            # 透传规则（2026-12-02 第二次修）：`! ` 一律报；`= `（已存在、跳过）只在涉及
            # AGENTS / 锚-入口 时报 —— 第一次的条件要求同时含「跳过」，把
            # 「AGENTS.local.md 也已存在 → 请手动加一行」这句吞了。
            if _s.startswith("! ") or (_s.startswith("= ") and ("AGENTS" in _s or "锚-入口" in _s)):
                print("  " + _s)

    # 2) 拷脚本
    copied, kept = [], []
    for n in scripts_to_copy():
        src, dst = os.path.join(HERE, n), os.path.join(root, n)
        if not os.path.exists(src):
            print("  !! bin 里缺 %s（插件装坏了？）" % n)
            return 2
        if os.path.exists(dst) and not a.force:
            kept.append(n)
            continue
        shutil.copy2(src, dst)
        copied.append(n)
    print("  脚本：拷 %d 个%s" % (len(copied), ("，跳过已存在 %d 个（--force 覆盖）" % len(kept)) if kept else ""))

    # 3) anchor-<代号>.json → anchor.json
    old_cfg = os.path.join(root, "anchor-%s.json" % a.code)
    new_cfg = os.path.join(root, "anchor.json")
    renamed = False
    if os.path.exists(old_cfg) and not os.path.exists(new_cfg):
        os.replace(old_cfg, new_cfg)
        renamed = True

    # 4) 最小清单
    chk = os.path.join(root, "checks.json")
    if not os.path.exists(chk) or a.force:
        with io.open(chk, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(MIN_CHECKS, ensure_ascii=False, indent=2) + "\n")

    if not already:
        print("  骨架：新增 %d 份%s" % (made, "；声明改名 anchor-%s.json → anchor.json" % a.code if renamed else ""))

    # 3.4) MEMORY 索引对齐 —— 骨架刚生成的 `MEMORY-<代号>-索引.md` 与正文**出生即不一致**，
    #      闸 57「记忆只追加」会当场红。2026-12-02 端到端复现抓到：新项目首次体检
    #      PASS 24 / FAIL 1，唯一 FAIL 就是这条。索引是**派生件**，没理由留给人补。
    mem = os.path.join(root, "MEMORY-%s.md" % a.code)
    if os.path.exists(mem):
        rc, out, err = run(["memory.py", "index", "MEMORY-%s.md" % a.code], root)
        if rc == 0:
            print("  记忆索引：已对齐（memory.py index）")
        else:
            _m = (err or out).strip().splitlines()
            print("  !! 记忆索引对齐失败：%s" % (_m[-1][:120] if _m else "无输出"))

    # 3.5) 两处「机器能判」的填空自动做完 —— 它们不是判断，只是对账，没理由留给人工：
    #      ① expect_checks：拿一次体检里 check 13 报的「实际 N」写回声明
    #      ② 地图：把 root 里所有 .md/.py/.js 自动登记一行（内容仍要人补一句它是干什么的）
    fixed_notes = []
    _code, _out, _err = run(["anchor.py", "check", "--root", "."], cwd=root)
    m = re.search(r"实际\s*(\d+)", _out or "")
    if m and os.path.exists(new_cfg):
        actual = int(m.group(1))
        try:
            cfg_txt = io.open(new_cfg, encoding="utf-8-sig").read()
            new_txt = re.sub(r'"expect_checks"\s*:\s*\d+', '"expect_checks": %d' % actual, cfg_txt, count=1)
            if new_txt != cfg_txt:
                io.open(new_cfg, "w", encoding="utf-8", newline="\n").write(new_txt)
                fixed_notes.append("expect_checks → %d" % actual)
        except Exception as e:
            print("  !! expect_checks 写不回：%s" % e)

    mp = os.path.join(root, "地图-%s.md" % a.code)
    if os.path.exists(mp):
        body = io.open(mp, encoding="utf-8-sig").read()
        here = sorted(f for f in os.listdir(root)
                      if f.endswith((".md", ".py", ".js")) and f != "checks.json")
        missing = [f for f in here if f not in body]
        if missing:
            add = ("\n## 自动登记（anchor init 扫出来的，**每行补一句它是干什么的**）\n\n"
                   + "".join("- `%s` —— （待补：它是干什么的）\n" % f for f in missing))
            io.open(mp, "w", encoding="utf-8", newline="\n").write(body.rstrip("\n") + "\n" + add)
            fixed_notes.append("地图自动登记 %d 个文件" % len(missing))
    if fixed_notes:
        print("  自动对账：" + "；".join(fixed_notes) + "（这两项是机器能判的，不留给人）")

    # 5) 体检
    if not a.no_check:
        code, out, err = run(["anchor.py", "check", "--root", "."], cwd=root)
        tail = [l for l in out.splitlines() if l.strip()][-3:]
        print("\n  ── 首次体检（exit=%d）──" % code)
        for l in tail:
            print("  " + l)
        meaning = {
            0: "全绿：结构类都过了（内容对不对它不管）",
            1: "有 FAIL：正常 —— 模板里还有占位，按下面清单填完就绿",
            2: "**一条都没验证**：不是通过，是配置/文件名对不上（跑 `anchor.py fix` 看建议）",
        }.get(code, "未知退出码")
        print("  → exit=%d 意思是：%s" % (code, meaning))

    print("""
== 接下来人只填这几处（不填会红或空转）==
  1. 摘要-%(c)s.md §1：把「模板占位结论」换成你的第一条真结论，**必须带盘上真有的锚点**
  2. 同文件 §0.5：压后 7 步改写成你自己的（模板只 1 步）
  3. 同文件 `<!-- must-read: N -->`：改成你真正压后必看的编号
  4. 地图-%(c)s.md 的「自动登记」段：每行补一句**它是干什么的**（文件已列全，缺的是说明）
  5. 多会话了才需要族谱：跑 `python lineage.py` 对账（**单会话项目不需要 `系列-*.md`，本骨架不预生成**）
  6. 查东西前先建 `别名.json`（主名 → 别名 / 旧名 / ASR 变体），填完跑 `python find2.py --check`：
     别名必须在**本项目语料里真出现过**，否则红（anchor 59 也判这一条）。别一次填二十组，用到再加。

== 之后常用 ==
  python check.py --list          # 看体检清单（来源 + 件名）
  python check.py                 # 跑清单
  python find2.py <词>            # 别名展开 + 分级命中（先扫根目录 md，命中即停）
  python memory.py add MEMORY-<代号>.md "一件事"   # 只有聊天类会话需要（项目类不用）
  python anchor.py fix            # 声明文件名对不上时先看建议，--apply 写回
""" % {"c": a.code})
    return 0


if __name__ == "__main__":
    sys.exit(main())
