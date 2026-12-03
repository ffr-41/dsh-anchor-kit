# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 postcompact.py（sha256:99cec5f2）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""postcompact 包装器：node 不在 PATH 也能跑（找 DSH 自带 runtime 的 node.exe）。

用法：python postcompact.py [--here|--debug]
2026-11-28 加：压后记账 11-28 缺了两次，根因就是直接敲 `node` 找不到。
"""
import glob
import os
import subprocess
import sys

HERE = os.environ.get("ANCHOR_WS") or os.path.dirname(os.path.abspath(__file__))  # ANCHOR_WS 优先
# 2026-11-29：插件包是 `type: module`，`.js` 在包里会被当 ESM（require 直接报错），
# 所以 bin 里的发布副本叫 `postcompact.cjs`；根目录仍是 .js。两种都找。
_cands = [os.path.join(HERE, "postcompact.cjs"), os.path.join(HERE, "postcompact.js")]
SCRIPT = next((p for p in _cands if os.path.exists(p)), _cands[1])


def find_node():
    exe = os.environ.get("DSH_NODE_EXECUTABLE", "")
    if exe and exe.lower().endswith("node.exe") and os.path.exists(exe):
        return exe
    pat = os.path.join(os.path.expanduser("~"), ".dsh", "dsh-runtimes", "*",
                       "dependencies", "node", "bin", "node.exe")
    hits = sorted(glob.glob(pat))
    if hits:
        return hits[0]
    raise SystemExit("找不到 node.exe：试过 DSH_NODE_EXECUTABLE 与 ~/.dsh/dsh-runtimes/**/node.exe")


def main():
    node = find_node()
    cmd = [node, SCRIPT] + sys.argv[1:]
    print("[postcompact] node =", node)

    return subprocess.call(cmd)


if __name__ == "__main__":
    sys.exit(main())
