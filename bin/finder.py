# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 finder.py（sha256:430cc608）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""finder.py —— 只读的「轻量语义检索」：按字符 n-gram + IDF 找最相关的行。

为什么（2026-11-28）：`grep` 要求你记得原词（「锚」会命中所有比喻），向量检索又要模型/后端。
这里用纯 Python 的字符 bigram + IDF 做个**近似**：中文按字切、英文按词切，算 TF-IDF 余弦，
返回「文件:行 + 原文」。**只读**：不建库、不改文件、不联网；每次现扫（33 份文档 ≈ 0.1 秒）。

它不是 embedding：同义词（「欠账」vs「欠债」）要靠字面重叠才命中；但比 grep 宽、比向量便宜，
正好补「我记得大概意思、但想不起原词」这个场景。

用法：
  python finder.py "压后不读摘要"
  python finder.py "币种 USD" --n 8
  python finder.py "插件 注入" --files "*.md"
  python finder.py "欠账" --no-archive      # 不扫 archive/摘要
"""
import argparse
import glob
import io
import math
import os
import re
import sys

ROOT = os.environ.get("ANCHOR_WS") or os.path.dirname(os.path.abspath(__file__))  # 2026-11-29：被 CLI（bin 副本）调起时用 ANCHOR_WS
# --- 名字表（2026-11-28 参数化）：能 import 就用声明，不能就退回本文件里的默认 ---
try:
    import acfg as _acfg
    CFG = _acfg.load(WS if "WS" in dir() else ".")
except Exception:
    CFG = {}


def _n(key, default):
    return CFG.get(key) or default

SKIP = {_n("changelog", "会话-变更.md")}          # 流水账噪声大，默认不扫（要扫用 --all）


def tokens(s):
    s = s.lower()
    out = []
    # 英文词/数字串
    for w in re.findall(r"[a-z0-9_]{3,}", s):
        out.append(w)
    # 中文：连续汉字段取 bigram（单字段也保留单字）
    for seg in re.findall(r"[\u4e00-\u9fff]+", s):
        if len(seg) == 1:
            out.append(seg)
        else:
            out.extend(seg[i:i + 2] for i in range(len(seg) - 1))
    return out


def load(include_archive, all_files, pattern):
    files = []
    if pattern:
        files += [f for f in glob.glob(os.path.join(ROOT, pattern)) if os.path.isfile(f)]
    else:
        files += [os.path.join(ROOT, f) for f in sorted(os.listdir(ROOT))
                  if f.endswith(".md") and os.path.isfile(os.path.join(ROOT, f))
                  and (all_files or f not in SKIP)]
        if include_archive:
            files += sorted(glob.glob(os.path.join(ROOT, "archive", "摘要", "*.md")))
    docs = []
    for p in files:
        try:
            text = io.open(p, encoding="utf-8-sig", errors="replace").read()
        except Exception:
            continue
        for i, ln in enumerate(text.splitlines(), 1):
            s = ln.strip()
            if len(s) < 6 or s.startswith("```"):
                continue
            t = tokens(s)
            if t:
                docs.append((os.path.relpath(p, ROOT).replace("\\", "/"), i, s, t))
    return docs


def score_docs(docs, query):
    q = tokens(query)
    if not q:
        return []
    df = {}
    for _, _, _, t in docs:
        for w in set(t):
            df[w] = df.get(w, 0) + 1
    N = len(docs)
    idf = {w: math.log((N + 1) / (df.get(w, 0) + 1)) + 1 for w in df}
    qv = {}
    for w in q:
        qv[w] = qv.get(w, 0) + 1.0
    qn = math.sqrt(sum((v * idf.get(w, 1)) ** 2 for w, v in qv.items())) or 1.0
    out = []
    for f, i, s, t in docs:
        tv = {}
        for w in t:
            tv[w] = tv.get(w, 0) + 1.0
        dot, dn = 0.0, 0.0
        for w, v in tv.items():
            if w in qv:
                dot += qv[w] * v * (idf.get(w, 1) ** 2)
            dn += (v * idf.get(w, 1)) ** 2
        if dot <= 0:
            continue
        out.append((dot / (qn * (math.sqrt(dn) or 1.0)), f, i, s))
    out.sort(key=lambda x: -x[0])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--files", default="", help="只扫匹配的文件，如 '*.md'")
    ap.add_argument("--no-archive", action="store_true")
    ap.add_argument("--all", action="store_true", help="连 会话-变更.md 也扫")
    ap.add_argument("--min", type=float, default=0.08)
    a = ap.parse_args()
    docs = load(not a.no_archive, a.all, a.files)
    hits = score_docs(docs, a.query)
    print("== finder · %s（扫 %d 行）==" % (a.query, len(docs)))
    n = 0
    for sc, f, i, s in hits:
        if sc < a.min or n >= a.n:
            break
        n += 1
        print("  %.2f  %s:%d  %s" % (sc, f, i, s[:110]))
    if not n:
        print("  （没命中——换个说法，或加 --all / --files '*.md'）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
