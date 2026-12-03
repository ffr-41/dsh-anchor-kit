# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 find2.py（sha256:5f5b5f99）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""find2.py —— 别名展开 + 分级检索：**不上向量**的检索优化（2026-11-30）。

为什么（用户「不用向量能优化吗」）：实测全库 grep 只要 245 ms（504 文件 / 9.7 MB），
**CPU 从来不是瓶颈**；真正的成本是「往返次数 × 返回进上下文的 token」。
所以这个工具优化的是两件：① 一次查询覆盖多种写法（别名展开，少一轮试探）；
② 分级命中即停（先扫根目录 md，命中就不扫归档），返回行数也压住。

用法：
    python find2.py 夏园
    python find2.py 压后读回 --all          # 不按级停，四层都报
    python find2.py 向量 --max 5 --files *.md
    python find2.py --check                 # 验别名表：别名是否真在语料里出现过 + 有没有跨组重复

分级（命中即停）：
    1 hot  根目录 *.md               ≈ 17 ms
    2 idx  *索引*.md（含关键词索引）
    3 arch archive/**/*.md
    4 rest 其余 .md/.py/.js/.json    ≈ 245 ms

判据：同一个问题，往返 2→1、返回行 14→5 才算有效；只快不减量不算优化。
"""
import argparse
import glob
import io
import json
import os
import re
import sys
import time

WS = os.path.dirname(os.path.abspath(__file__))
SKIP_DIRS = {".tmp", "node_modules", "__pycache__", ".snapshots", "考研", ".git"}
EXTS = (".md", ".py", ".js", ".json")
# **2026-11-30 抓到的假绿**：别名表自己就在语料里，所以「每个别名都出现过」永远成立；
# `mutate.json` 里还存着注入用的假别名。两者都必须排除，否则这闸等于没判。
EXCLUDE_NAMES = {"别名.json", "mutate.json", "梗-索引.json"}
MEME_FILE = "梗-索引.json"
MEME_VERDICTS = ("禁抄", "可接", "认出")
CHAT_LOG = os.path.join(os.environ.get("LOCALAPPDATA", ""),
                        "dsh-video-storyboard", "cache", "chat.jsonl")


def load_alias(root=None):
    """别名表**跟着项目走**（2026-11-30 冒烟抓到）：原来固定读工具自己旁边的 `别名.json`，
    于是拿 `--root` 指向另一个项目时，会把本项目的别名拿去判人家，全红。"""
    p = os.path.join(root or WS, "别名.json")
    if not os.path.exists(p):
        return {}
    try:
        cfg = json.load(io.open(p, encoding="utf-8-sig"))
    except Exception:
        return {}
    return cfg.get("groups") or []


def expand(word, groups):
    """主名或任一别名命中 → 返回整组词（含主名）。没命中就只搜原词。"""
    w = word.lower()
    for g in groups:
        names = [g.get("name", "")] + list(g.get("alias") or [])
        if any(n and (n.lower() == w or n.lower() in w) for n in names):
            return g.get("name"), [n for n in names if n]
    return word, [word]


def walk(exts=EXTS, root=None):
    base = root or WS
    out = {"hot": [], "idx": [], "arch": [], "rest": []}
    for cur, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        rel = os.path.relpath(cur, base)
        for f in files:
            if not f.lower().endswith(exts) or f in EXCLUDE_NAMES:
                continue
            p = os.path.join(cur, f)
            if rel == "." and f.lower().endswith(".md"):
                out["hot"].append(p)
            elif "索引" in f:
                out["idx"].append(p)
            elif rel.replace("\\", "/").startswith("archive"):
                out["arch"].append(p)
            else:
                out["rest"].append(p)
    return out


def check_alias(root=None):
    """体检别名表：返回 (组数, 词数, 语料文件数, 问题列表)。给 `--check` 和 anchor 59 共用。"""
    base = root or WS
    groups = load_alias(base)
    cand = walk(root=base)
    files = cand["hot"] + cand["idx"] + cand["arch"] + cand["rest"]
    blob = ""
    for p in files:
        try:
            blob += io.open(p, encoding="utf-8-sig", errors="replace").read()
        except Exception:
            continue
    seen, bad = {}, []
    for g in groups:
        name = g.get("name") or ""
        for n in [name] + list(g.get("alias") or []):
            if not n:
                continue
            if n in seen and seen[n] != name:
                bad.append("别名 %s 同时属于 %s 与 %s" % (n, seen[n], name))
            seen[n] = name
            if n not in blob:
                bad.append("别名 %s（%s）在语料里从没出现过" % (n, name))
    return len(groups), len(seen), len(files), bad


def load_meme(root=None):
    """梗表**跟着项目走**（同 load_alias）：换项目就用那个项目的 `梗-索引.json`。"""
    p = os.path.join(root or WS, MEME_FILE)
    if not os.path.exists(p):
        return {}
    try:
        cfg = json.load(io.open(p, encoding="utf-8-sig"))
    except Exception:
        return {}
    return cfg


def check_meme(root=None):
    """体检梗表：返回 (条数, 语料文件数, 问题列表)。给 `--check-meme` 用。

    为什么单独一份判据（2026-11-30）：别名表用来「找到」，梗表用来「认出并提醒别照抄」，
    用途相反。共同的坑是**表自己就在语料里** —— 别名表栽过一次假绿
    （`EXCLUDE_NAMES` 修的就是它），梗表必然同样中招，所以 `梗-索引.json` 也排除。
    """
    base = root or WS
    cfg = load_meme(base)
    items = cfg.get("items") or []
    cand = walk(root=base)
    files = cand["hot"] + cand["idx"] + cand["arch"] + cand["rest"]
    blob = ""
    for p in files:
        try:
            blob += io.open(p, encoding="utf-8-sig", errors="replace").read()
        except Exception:
            continue
    chat = ""
    if os.path.exists(CHAT_LOG):
        try:
            chat = io.open(CHAT_LOG, encoding="utf-8-sig", errors="replace").read()
        except Exception:
            chat = ""
    allblob = blob + "\n" + chat
    seen, bad = set(), []
    for it in items:
        name = (it.get("梗") or "").strip()
        verdict = (it.get("判定") or "").strip()
        proof = (it.get("证据") or "").strip()
        if not name:
            bad.append("有条目没写「梗」")
            continue
        if name in seen:
            bad.append("梗「%s」重复" % name)
        seen.add(name)
        if verdict not in MEME_VERDICTS:
            bad.append("梗「%s」判定是「%s」，只能是 禁抄/可接/认出" % (name, verdict or "空"))
        if not proof:
            bad.append("梗「%s」没有「证据」字段，无法验证" % name)
        elif proof not in allblob:
            bad.append("梗「%s」的证据「%s」在语料里从没出现过（编的？）" % (name, proof))
    if len(items) > 20:
        bad.append("条数 %d > 20，超了约定上限（宁少勿假，先砍）" % len(items))
    return len(items), len(files) + (1 if chat else 0), bad


def grep(files, terms, max_lines):
    hits = []
    pat = re.compile("|".join(re.escape(t) for t in terms))
    for p in files:
        try:
            txt = io.open(p, encoding="utf-8-sig", errors="replace").read()
        except Exception:
            continue
        for i, ln in enumerate(txt.split("\n"), 1):
            if pat.search(ln):
                hits.append((os.path.relpath(p, WS), i, " ".join(ln.split())[:90]))
                if len(hits) >= max_lines:
                    return hits
    return hits


def tools_main(argv):
    """按功能找工具（2026-12-02）。

    起因：同一晚两次「没查就动手」——`archidx.py` 11-26 就在，我却手改它生成的索引、
    还打算新建个替代品。根因不是懒，是**84 个根目录脚本没有能力索引**：`文件清单.md` 按名字排，
    按「生成索引」「记变更」这种**动作**找东西，只能靠记忆或读代码。
    数据源直接用 `文件清单.md`（`genmap.py` 生成，已含每个脚本的 docstring 首句）—— **不新增第二份清单**。
    """
    mp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "文件清单.md")
    if not os.path.exists(mp):
        print("找不到 文件清单.md（先跑 python genmap.py）")
        return 2
    kw = [a for a in argv if not a.startswith("-")]
    rows = []
    for ln in io.open(mp, encoding="utf-8"):
        if not ln.strip().startswith("|"):
            continue
        c = [x.strip() for x in ln.strip().strip("|").split("|")]
        if len(c) < 2 or c[0].startswith("---") or c[0] == "文件":
            continue
        name, desc = c[0].strip("`"), c[1]
        if kw and not any(k.lower() in (name + " " + desc).lower() for k in kw):
            continue
        rows.append((name, desc))
    if not rows:
        print("没找到：%s —— 试更短的词，或 --tools 看全集" % " ".join(kw))
        return 3
    print("== 工具 %d 个%s ==" % (len(rows), "（筛：%s）" % " ".join(kw) if kw else ""))
    for name, desc in rows:
        print("  %-24s %s" % (name, desc[:96]))
    if kw:
        print("\n判据：**动手写新工具前先查这里** —— 同一个能力不该有两个脚本。")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("word", nargs="?", default="")
    ap.add_argument("--max", type=int, default=8)
    ap.add_argument("--all", action="store_true", help="不按级停，四层都报")
    ap.add_argument("--tier", default="", help="只搜某一层：hot/idx/arch/rest")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--tools", action="store_true", help="按功能找工具（读 文件清单.md）")
    ap.add_argument("--check-meme", dest="check_meme", action="store_true",
                    help="体检 梗-索引.json：判定合法、证据在语料里真出现过")
    if "--tools" in sys.argv[1:]:
        return tools_main([x for x in sys.argv[1:] if x != "--tools"])
    a = ap.parse_args()
    groups = load_alias()

    if a.check_meme:
        nm, nf, bad = check_meme()
        print("== 梗表体检 ==")
        print("  条 %d · 语料 %d 文件" % (nm, nf))
        if bad:
            for b in bad[:10]:
                print("  FAIL " + b)
            print("红 %d 条" % len(bad))
            return 1
        print("  全部梗都有判定、证据都在语料里出现过（%d 条）" % nm)
        return 0

    if a.check:
        ng, nt, nf, bad = check_alias()
        print("== 别名表体检 ==")
        print("  组 %d · 词 %d · 语料 %d 文件" % (ng, nt, nf))
        if bad:
            for b in bad[:10]:
                print("  FAIL " + b)
            print("红 %d 条" % len(bad))
            return 1
        print("  全部别名都在语料里出现过，且无跨组重名")
        return 0

    if not a.word:
        # 2026-12-02：无参大概率是「想找东西」。先把**找工具**这条路指出来 ——
        # 今天四次「新造的东西早就有」，全是没先查根目录。
        print("== 想找什么？==")
        print("  找**工具**（写新东西之前先看）：python find2.py --tools <动词，如 生成/记录/检查>")
        print("  找**文档里的话**：python find2.py <词>")
        print()
        print("用法：python find2.py <词> [--max N] [--all] [--tier hot|idx|arch|rest] [--check]")
        return 2
    name, terms = expand(a.word, groups)
    cand = walk()
    order = ["hot", "idx", "arch", "rest"] if not a.tier else [a.tier]
    t0 = time.time()
    for tier in order:
        files = cand.get(tier) or []
        hits = grep(files, terms, a.max)
        if hits:
            print("== %s → 「%s」（搜 %d 词：%s）==" % (name, a.word, len(terms), " / ".join(terms[:4])))
            print("   层 %s · %d 文件 · %.0f ms · 命中前 %d 行" % (tier, len(files),
                                                           (time.time() - t0) * 1000, len(hits)))
            for f, i, s in hits:
                print("  %s:%d  %s" % (f, i, s))
            if len(hits) >= a.max:
                print("  （到 --max=%d 截断；要看全用 --max 调大或 --all）" % a.max)
            if not a.all and not a.tier and tier != order[-1]:
                # 2026-11-30 自查：命中即停会给「局部真相」—— 只看到 hot 层就说「就这些」，
                # 正是我在 MEMORY 里记的那条「口径窄 ≠ 能力上限」。所以必须显式报「没扫哪几层」。
                rest_tiers = order[order.index(tier) + 1:]
                print("  （已停：%s 层命中；**未扫 %s** —— 要全量加 --all）"
                      % (tier, " / ".join(rest_tiers)))
            return 0
        if not a.all:
            continue
    print("没找到：「%s」（试过 %s；别名组：%s）" % (a.word, "→".join(order), " / ".join(terms[:4])))
    return 3


if __name__ == "__main__":
    sys.exit(main())
