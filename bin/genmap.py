# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 genmap.py（sha256:fe43a81a）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""genmap.py —— 从脚本本身生成 `脚本清单.md`（文件地图 §7 的替代）。

为什么（2026-11-29）：`文件地图.md` 里 §7 脚本清单占 **73 行 / 11.7k 字符（全文 55%）**，
而它是最容易腐的一段 —— 加个脚本忘了登记、改了用途没改描述，全靠人记。
现在这段由脚本自己长出来：**一句话取文件首个 docstring 行，行数现数**。

`--check`：生成结果与盘上不一致就退出 1（进 `checks.json`，当闸用）；
不存在时退出 2（新项目还没生成，算 SKIP，不误报）。
"""
import glob
import io
import os
import re
import sys

WS = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(WS, "文件清单.md")
HEAD = """# 文件清单（**自动生成，别手改**）

> 由 `python genmap.py` 生成：一句话取首个 docstring/首行标题，行数现数；**覆盖根目录所有 .py/.md/.js/.mjs**。
> 改脚本 = 改这里；`checks.json` 的 `genmap --check` 会抓「加了脚本没重新生成」。
> 按角色分类见 `文件地图.md` §7（那里只写**为什么**，不写清单）。

| 文件 | 一句话 | 有 CLI |
|---|---|---|
"""


def one_liner(path):
    try:
        text = io.open(path, encoding="utf-8-sig", errors="replace").read()
    except OSError:
        return ""
    m = re.search(r'^\s*(?:"""|\'\'\')\s*(.+?)\s*(?:"""|\'\'\')', text, re.S | re.M)
    if m:
        line = m.group(1).splitlines()[0].strip()
        if line:
            return line.replace("|", "／")
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("#") and not s.startswith("#!"):
            s = s.lstrip("#").strip()
            if s and "coding" not in s:
                return s.replace("|", "／")
    return "（没有 docstring）"


def build():
    rows = []
    pats = ("*.py", "*.md", "*.js", "*.mjs")
    paths = []
    for pat in pats:
        paths += glob.glob(os.path.join(WS, pat))
    for p in sorted(set(paths)):
        name = os.path.basename(p)
        if name in ("genmap.py", "文件清单.md", "脚本清单.md"):
            continue
        text = io.open(p, encoding="utf-8-sig", errors="replace").read()
        rows.append((name, one_liner(p), len(text.splitlines()),
                     "✓" if "__main__" in text else ""))
    # 2026-11-29：**去掉行数列** —— 会话-变更.md 每写一行就变，闸会天天红；
    # 行数要看就现数（`wc -l` 或 genmap 的详细模式），别进清单。
    body = "".join("| `%s` | %s | %s |\n" % (r[0], r[1], r[3]) for r in rows)
    return HEAD + body, len(rows)


def main():
    text, n = build()
    if "--check" in sys.argv:
        if not os.path.exists(OUT):
            print("文件清单.md 不存在（新项目未生成）—— SKIP")
            return 2
        cur = io.open(OUT, encoding="utf-8-sig").read()
        if cur == text:
            print("文件清单：%d 个文件，与盘上一致" % n)
            return 0
        # 指出差异（少了谁 / 行数变了），别只说"不一致"
        cur_rows = set(re.findall(r"^\| `([^`]+)`", cur, re.M))
        new_rows = set(re.findall(r"^\| `([^`]+)`", text, re.M))
        miss = sorted(new_rows - cur_rows)
        extra = sorted(cur_rows - new_rows)
        bits = []
        if miss:
            bits.append("新增未登记 %d 个：%s" % (len(miss), " ".join(miss[:5])))
        if extra:
            bits.append("清单里有、盘上没了 %d 个：%s" % (len(extra), " ".join(extra[:5])))
        if not bits:
            bits.append("行数或描述变了（%d 个脚本）" % n)
        print("FAIL 文件清单与盘上不一致：" + "；".join(bits))
        print("     修：python genmap.py")
        return 1
    changed = (not os.path.exists(OUT)) or (io.open(OUT, encoding="utf-8").read() != text)
    io.open(OUT, "w", encoding="utf-8", newline="\n").write(text)
    print("已生成 %s：%d 个文件 / %d 字符" % (os.path.basename(OUT), n, len(text)))
    # 2026-12-03：**派生件重生成自己记账** —— 闸 40「改动须点名」每次都因它红，
    # 而派生件是**机械结果**、没有可确认的东西。判据：**能推导的改动不手点名**。
    # best-effort：记不上不影响生成。
    if changed:
        try:
            import subprocess as _sp
            import sys as _sys
            import tempfile as _tf
            note = ("**派生件重生成：`文件清单.md`（%d 文件 / %d 字符）**（自动记账，闸 40 不必再点它的名）—— "
                    "源变了派生件就变；判据：**能推导的改动不手点名**。" % (n, len(text)))
            with _tf.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
                f.write(note + "\n")
                tmp = f.name
            _sp.run([_sys.executable, "logchange.py", "--file", tmp], capture_output=True, timeout=60)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
