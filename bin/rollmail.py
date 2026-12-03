# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 rollmail.py（sha256:102c5640）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""把 鱼-信箱.md 里已勾（- [x]）的卡整块搬进 archive/鱼-信箱-归档.md。

用法：
    python .tmp/mailbox_roll.py            # dry-run：只打印会搬什么
    python .tmp/mailbox_roll.py --apply    # 真搬
规矩：卡片块 = 从 `- [x]`/`- [ ]` 那行起，到下一张卡之前；卡前的说明文字不动。
（2026-11-25 从 `.tmp` 提升到根目录；把鱼-信箱.md 里已勾的卡整块搬进 archive/鱼-信箱-归档.md）
"""
import datetime
import io
import os
import re
import shutil
import sys


# --- 名字表（2026-11-28 参数化）：能 import 就用声明，不能就退回本文件里的默认 ---
try:
    import acfg as _acfg
    CFG = _acfg.load(WS if "WS" in dir() else ".")
except Exception:
    CFG = {}


def _n(key, default):
    return CFG.get(key) or default

WL = _n("mailbox", "鱼-信箱.md")
AR = _n("mailbox_archive", "archive/鱼-信箱-归档.md")
CARD = re.compile(r"^- \[[ x]\]")
NOW = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
APPLY = "--apply" in sys.argv

lines = io.open(WL, encoding="utf-8").read().split("\n")
idx = [i for i, l in enumerate(lines) if CARD.match(l)]
if not idx:
    print("没有卡片")
    sys.exit(0)
head = lines[:idx[0]]
blocks = []
for k, s in enumerate(idx):
    e = idx[k + 1] if k + 1 < len(idx) else len(lines)
    blocks.append(lines[s:e])

done = [b for b in blocks if b[0].startswith("- [x]")]
todo = [b for b in blocks if not b[0].startswith("- [x]")]
print("卡 %d 张：已勾 %d / 未勾 %d" % (len(blocks), len(done), len(todo)))
for b in done:
    print("  搬：" + b[0][:60])
print("未勾的首行（留在原地）：")
for b in todo:
    print("  " + b[0][:60])

if not APPLY:
    print("\n(dry-run) 加 --apply 才写回")
    sys.exit(0)

if not done:
    print("没有已勾的卡，不写。")
    sys.exit(0)

shutil.copy(WL, ".tmp/mailbox.bak")
shutil.copy(AR, ".tmp/mailbox-arch.bak")

# 未勾的卡留下，卡前的说明文字（head）保留
new = head + [l for b in todo for l in b]
# 去掉尾部空行，保持文件以单个换行结尾
while new and new[-1].strip() == "":
    new.pop()
io.open(WL, "w", encoding="utf-8", newline="\n").write("\n".join(new) + "\n")

blk = ["", "---", "",
       "# 归档块（%s 滚动，已完成 %d 条，自 鱼-信箱.md 搬入）" % (NOW, len(done)), ""]
for b in done:
    blk.extend(b)
    if b[-1].strip() != "":
        blk.append("")
old = io.open(AR, encoding="utf-8").read().rstrip("\n")
io.open(AR, "w", encoding="utf-8", newline="\n").write(old + "\n" + "\n".join(blk).rstrip("\n") + "\n")

print("\n已搬 %d 张；信箱剩 %d 张" % (len(done), len(todo)))
print("信箱 %d → %d 字符" % (os.path.getsize(".tmp/mailbox.bak"), os.path.getsize(WL)))
