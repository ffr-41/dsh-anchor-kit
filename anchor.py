# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 anchor.py（sha256:990f584e）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""anchor.py —— 「锚」的通用检查器（原型）。

    python anchor.py check --root . --summary 摘要-初号机.md
    python anchor.py check --root <别的目录> --summary <那份摘要>
    python anchor.py check --root . --json

它不替代 doccheck，只回答一个问题：**这些守卫离开本项目还成不成立。**
所以这里**不认任何项目专名**——不认「陪看-速查」「鱼1」「248 行」「61 项」，
只认结构：§1 结论区 / 「N. ★|○」条目 / ★○ 段头 / must-read 注释 /
结论-归档的编号 / 带锚点的引用。

三条原则（跟锚本身一样）：
  1. 结构缺失一律 SKIP 并说清缺哪一样，**不许拿「没找到」当「通过」**；
  2. 每个 FAIL 都要说人话（哪一条、差什么）；
  3. 阈值全部走参数，不写死在代码里。
"""
import argparse
import hashlib
import io
import json
import os
import re
import sys
import time

try:
    import duekit          # L4 调度的核心扫描（2026-11-30 抽出，check.py 也 import 它）
except ImportError:        # 单独拷 anchor.py 出去时不该崩 —— 见 due() 里的降级
    duekit = None

# ---- 阈值（全部可被命令行覆盖，代码里只留默认值）----
DEFAULTS = {
    "stale_sec": 120,        # 21 类：声明比 mtime 旧多少秒算红
    "must_read_mark": "must-read",
}

NOISE = ("archive/", ".tmp/", ".snapshots/", "node_modules/", "__pycache__/")

FAILS = []
SKIPS = []
PASSES = []
SEEN = set()
SKIP_CFG = set()          # 按 --skip 跳过的类前缀（**声称**由 doccheck 覆盖 —— 11-29 实测并非都真覆盖）
SKIPPED_BY_CFG = []

# 2026-12-02 退役（用户「闸是不是太多了」→「做」）：下面 10 项**从没红过**，
# 而且坏掉也不影响「压后能不能接着干」—— 它们是排版/格式类，不是判据。
# 判据（交接单 §3.5.2）：从没红过的项，要么补一句「它本该拦住什么」，要么删。
# 这 10 条一句都补不出 → 退役。**代码暂留（不动断逻辑），下一轮清理**；
# 退役不是「通过」，所以收尾会单独打一行「R0 退役闸」说明，不静默消失。
# ===== 闸登记表（2026-12-02 重构：名字只写这一处）=====
# 原来同一个名字写三遍：代码里的 `say(..., "NN 名字", ...)`、`EXPECTED` 清单、`RETIRED` 名单。
# 今天这一串 bug 全是这个结构的产物：
#   · 8 处 `say()` 漏了 name（把计数串当名字）→ 真跑该分支就 TypeError
#   · `RETIRED` 被一次全局 replace 清空 → R0 报「0 项已退役」
#   · `13 项数守恒` 反复红（声明与代码不同步）
# 现在：**GATES 是唯一真相**，EXPECTED 由它派生；`say()` 遇未登记的名字会红（不再静默）。
GATES = [
    "11 §1 每条带锚点",
    "63 族谱=盘上",
    "64 正文不重复",
    "R0 退役闸",
    "R1 闸名未登记",
    "18 编号守恒",
    "19 条数声明",
    "16 锚点文件存在",
    "21 版本时间 vs mtime",
    "35 口径变更须有依据",
    "6 目录行号",
    "9 分层体量预算",
    "13 项数守恒",
    "14 冷层索引",
    "15 变更行带 p=",
    "25 推翻边",
    "27 地图覆盖率",
    "28 行数声明",
    "33 关键词索引 = 归档",
    "38 相对时间词须带锚",
    "40 改动须点名",
    "41 结论须带证",
    "42 摘要当前值须现跑",
    "43 变更表体量",
    "44 未定到期",
    "45 压后必读",
    "48 摘要新鲜度",
    "49 每轮成本",
    "50 单条 token",
    "51 常量一致",
    "52 文档节密度",
    "53 体检件数声明",
    "56 速查日更留凭据",
    "57 记忆只追加",
    "58 变更表该滚才滚",
    "59 别名表可用",
    "60 权威范围头注",
    "61 发布副本可解析",
    "62 插件声明自洽",
]

# 组级 SKIP：不对应单个闸（个体由收尾补报）。它们只用来在早退时说清原因。
GROUP_SKIPS = ["11/17/35 结论区", "11/17/35 条目", "全部"]

# 退役：带理由（交接单 §3.5.2 的判据 —— 说不出事故就退）。
RETIRED = {
    "17 每条带 ★/○": "排版：★/○ 标记缺失不影响「压后能不能接着干」",
    "23 must-read = ★": "排版：两边集合一致，缺了不影响阅读顺序",
    "20 ★ 段头声明": "排版：段头声明数",
    "20 ○ 段头声明": "排版：段头声明数",
    "37 骨架行齐全": "排版：摘要骨架行 —— 缺行走闸 19/21 会另有报",
    "39 行内粘连": "排版：句末标点紧跟冒号",
    "46 引号类污染": "排版：美元符号+数字导致引号被吃",
    "47 同段连写": "排版：同段连写两条",
    "36 决策须记边": "真空转：摘要里从没有「推翻 #N」条目，前提永不成立",
    "54 待办须带判据": "真空转：§3 待办无编号条目，前提永不成立",
    "55 计数声明一致": "已合并：两条声明迁进 `声明源.json`（genclaim），引擎合一 —— 同一判据两处实现必然漂",
}

EXPECTED = list(GATES)          # 派生，不再单写一份
_GATE_SET = set(GATES)
_GROUP_SET = set(GROUP_SKIPS)
_RETIRED_SET = set(RETIRED)




def read(p):
    """读一份文档。**故意不加缓存**（2026-11-30 实测后撤掉）。

    试过加进程内缓存（模块级 dict），结果：**更慢（4.16s vs 3.80s）**，而且
    **SKIP 从 1 变 2** —— 有检查点依赖「重新读一次」的行为变了。
    盘上文件本来就在系统缓存里，Python 层再缓存省不了什么，反而多一次 hash/查表；
    真正贵的是解析（正则），不是读。
    **教训**：性能优化必须先测，且要连「有没有把检查搞坏」一起看 —— 只看秒数会漏掉 SKIP。
    """
    with io.open(p, encoding="utf-8-sig") as f:
        return f.read()


UNDECLARED = []      # 2026-12-02：代码里说了、登记表里没有的闸名（漂移）


def say(ok, name, detail="", skip=None):
    if name not in _GATE_SET and name not in _GROUP_SET and name not in _RETIRED_SET:
        # 名字漂移必须大声报：今天 8 处 `say()` 把计数串当 name、RO 报 0 项，都是这类。
        # 不 raise（那会打断整轮体检），但收尾会把它算 FAIL。
        UNDECLARED.append("%s（第 %d 次）" % (name, UNDECLARED.count(name) + 1))
        return
    if name in _RETIRED_SET:      # 2026-12-02 退役的判据不再报告（也不进账）
        return
    """ok=None 表示 SKIP。"""
    SEEN.add(name)
    # --skip：日常体检里不重复跑「声称」由 doccheck 覆盖的那几类。
#   2026-11-29 教训：这个「覆盖」是**手写的断言，没有任何闸验证**。当天 19 类（条数声明）
#   就在 skip 列表里，而 doccheck 19 类查的是别的事 —— 「摘要写 32/实测 35」一路全绿。
#   现在 check.py 已不带 skip（全跑 0.7s，和带 skip 一样快）；本参数保留只为应急。
    # 但**不许静默**——被跳过的会集中打一行，说明"是配置跳过，不是没跑"。
    if SKIP_CFG and name.split(" ")[0] in SKIP_CFG:
        SKIPPED_BY_CFG.append(name)
        return
    if skip:
        SKIPS.append((name, skip))
    elif ok:
        PASSES.append((name, detail))
    else:
        FAILS.append((name, detail))


# ---------------------------------------------------------------- 解析
def parse_summary(text):
    """只认结构，不认内容。缺什么就把什么留空，由各检查自己报 SKIP。"""
    lines = text.splitlines()
    out = {"items": [], "stars": set(), "circles": set(), "must_read": None,
           "declared": {}, "version": None, "has_section": False, "path": None}

    # §1 结论区：从 `## 1.` 到下一个 `## `（不认 ### ）
    start = None
    for i, ln in enumerate(lines):
        if re.match(r"^##\s+1[.、]", ln):
            start = i
            break
    if start is not None:
        out["has_section"] = True
        end = len(lines)
        for j in range(start + 1, len(lines)):
            if re.match(r"^##\s", lines[j]):
                end = j
                break
        for k in range(start + 1, end):
            m = re.match(r"^(\d+)\.\s*(★|○)\s*(.*)$", lines[k].strip())
            if m:
                out["items"].append({"n": int(m.group(1)), "mark": m.group(2),
                                     "text": m.group(3), "line": k + 1})
        # 没有 ★/○ 标记的编号行也算条目（17 类要抓它）
        for k in range(start + 1, end):
            ln = lines[k].strip()
            m = re.match(r"^(\d+)\.\s+(.*)$", ln)
            if m and not re.match(r"^(\d+)\.\s*(★|○)", ln):
                out["items"].append({"n": int(m.group(1)), "mark": "", "text": m.group(2), "line": k + 1})

    for it in out["items"]:
        if it["mark"] == "★":
            out["stars"].add(it["n"])
        elif it["mark"] == "○":
            out["circles"].add(it["n"])

    # 段头声明：「★ 压后必看（7 条）」「○ 常备（7 条）」
    for m in re.finditer(r"(★|○)[^（(\n]{0,20}[（(]\s*(\d+)\s*条", text):
        out["declared"][m.group(1)] = int(m.group(2))

    # must-read 注释
    m = re.search(r"<!--\s*" + re.escape(DEFAULTS["must_read_mark"]) + r"\s*[:：]\s*([\d,\s]+)", text)
    if m:
        out["must_read"] = set(int(x) for x in re.findall(r"\d+", m.group(1)))

    # 版本时间：**优先认标记** `本页最后更新 MM-DD HH:MM`，找不到才退回「头部区块最大日期」。
    # 2026-12-03 修（这是第二次因窗口不够误报）：
    #   11-29 §1 被推到 L32 → 窗口 25 不够，改成 40；
    #   12-03 我给 §0.5 加了 2 行 → §1 到 L42，40 又不够了 → 报「差 +227923 秒」。
    # **判据：闸不该靠「第几行」定位** —— 行号会随任何一处增删漂，而声明有唯一标记。
    # 长格式和短格式都要认（`s1edit --stamp` 写的是短格式 `11-26 21:36`）。
    def _mkdate(y, mo, d, hh, mm):
        try:
            return time.mktime((y, int(mo), int(d), int(hh), int(mm), 0, 0, 0, -1))
        except (ValueError, OverflowError):
            return None

    best = None
    now_year = time.localtime().tm_year
    m_mark = re.search(r"本页最后更新\s+(?:(\d{4})-)?(\d{1,2})-(\d{1,2})\s+(\d{2}):(\d{2})", text)
    if m_mark:
        y = int(m_mark.group(1)) if m_mark.group(1) else now_year
        best = _mkdate(y, m_mark.group(2), m_mark.group(3), m_mark.group(4), m_mark.group(5))
    if best is None:
        # 退化路径：仍然扫头部区块（40 行），取最大日期
        for ln in lines[:40]:
            for m in re.finditer(r"(?:(\d{4})-)?(\d{1,2})-(\d{1,2})\s+(\d{2}):(\d{2})", ln):
                y = int(m.group(1)) if m.group(1) else now_year
                t = _mkdate(y, m.group(2), m.group(3), m.group(4), m.group(5))
                if t is None:
                    continue
                if best is None or t > best:
                    best = t
    out["version"] = best
    return out


def archive_numbers(path):
    if not path or not os.path.exists(path):
        return None
    nums = set()
    for ln in read(path).splitlines():
        m = re.match(r"^(\d+)\.\s", ln.strip())
        if m:
            nums.add(int(m.group(1)))
    return nums


# ---------------------------------------------------------------- 9 类检查
def expand_cfg(cfg):
    """把 `files` 块展开成老键，再递归替换 "$name" 占位符（2026-11-27 加）。

    来由：摘要文件名原来在 `summary` / `layers.files` / `guard_files` /
    `claim_gate.files` 里**各写一遍（4 份）**，改一次名要改四处——正是锚最恨的
    「同一事实两处真相」。现在只写 `files` 一处，其余写 "$summary" 引用。
    兼容：老配置没有 files 块也没有占位符，原样返回（老项目零改动）。
    """
    fb = cfg.get("files")
    if not isinstance(fb, dict):
        return cfg
    for k in ("summary", "archive", "keyword_index", "changelog", "map"):
        if k not in cfg and fb.get(k):
            cfg[k] = fb[k]
    if "toc" not in cfg and fb.get("toc"):
        cfg["toc"] = {"file": fb["toc"]}

    def _exp(v):
        if isinstance(v, str):
            return fb[v[1:]] if v.startswith("$") and v[1:] in fb else v
        if isinstance(v, list):
            return [_exp(x) for x in v]
        if isinstance(v, dict):
            return {k: _exp(x) for k, x in v.items()}
        return v
    return _exp(cfg)


def run_checks(root, summary_path, archive_path, opt):
    text = read(summary_path) if summary_path and os.path.exists(summary_path) else ""
    if not text:
        say(None, "全部", skip="找不到摘要文件：%s" % summary_path)
        return
    S = parse_summary(text)
    items = S["items"]

    if not S["has_section"]:
        say(None, "11/17/35 结论区", skip="摘要里没有「## 1.」格式的结论区，无法定位条目")
    if not items:
        say(None, "11/17/35 条目", skip="结论区里没有「N. ★|○」条目")

    # 11 每条带锚点（或显式标「无原文」）
    if items:
        # 什么算「锚点」是这个体系的核心约定，不是随手写的正则：
        # 能一指指回原文的东西 —— turn/seq、行号 L28、时间 21:36、文件名、
        # 「python X / node X」这种可重跑命令、BV 号、或显式写「无原文」。
        anch = re.compile(r"(turn ?\d|seq ?\d|L\d{2,}|\.py\b|\.js\b|\.mjs|\.log\b|\.md\b|\.json\b"
                          r"|BV[0-9A-Za-z]{10}|\d{2}:\d{2}|无原文|出处|锚点|python \w|node \w|§\s*\d)")
        bad = [it for it in items if not anch.search(it["text"])]
        say(not bad, "11 §1 每条带锚点", "%d 条全带" % len(items) if not bad
            else "缺锚点 %d 条：%s" % (len(bad), " ".join("#%d(L%d)" % (i["n"], i["line"]) for i in bad[:8])))

    # 17 每条必须有 ★/○
    if items:
        bad = [("#%d" % it["n"]) for it in items if not it["mark"]]
        # [退役 2026-12-02] 17 每条带 ★/○ —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
        say(not bad, "17 每条带 ★/○", "★%d ○%d" % (len(S["stars"]), len(S["circles"])) if not bad
            else "没标记 %d 条：%s" % (len(bad), " ".join(bad[:8])))

    # 23 must-read = ★ 集合
    if S["must_read"] is None:
        # [退役 2026-12-02] 23 must-read = ★ —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
        say(None, "23 must-read = ★", skip="没有 must-read 注释")
    elif not S["stars"]:
        # [退役 2026-12-02] 23 must-read = ★ —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
        say(None, "23 must-read = ★", skip="没有 ★ 条目")
    else:
        # [退役 2026-12-02] 23 must-read = ★ —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
        say(S["must_read"] == S["stars"], "23 must-read = ★",
            "两边都是 %d 条" % len(S["stars"]) if S["must_read"] == S["stars"]
            else "注释多 %s / ★ 多 %s" % (sorted(S["must_read"] - S["stars"]), sorted(S["stars"] - S["must_read"])))

    # 20 段头声明 = 实测
    for mark, got in (("★", S["stars"]), ("○", S["circles"])):
        if mark not in S["declared"]:
            say(None, "20 %s 段头声明" % mark, skip="段头没写「%s …（N 条）」" % mark)
        else:
            say(S["declared"][mark] == len(got), "20 %s 段头声明" % mark,
                "声明 %d = 实测 %d（L%d…）" % (S["declared"][mark], len(got), 0) if S["declared"][mark] == len(got)
                else "声明 %d，实测 %d" % (S["declared"][mark], len(got)))

    # 18 编号守恒：§1 ∪ 归档 = 1..N 各一次
    arch = archive_numbers(archive_path)
    if not items:
        pass
    elif arch is None:
        say(None, "18 编号守恒", skip="没有归档文件（%s）" % archive_path)
    else:
        allnums = [it["n"] for it in items] + sorted(arch)
        dup = sorted({n for n in allnums if allnums.count(n) > 1})
        top = max(allnums) if allnums else 0
        missing = [n for n in range(1, top + 1) if n not in allnums]
        say(not dup and not missing, "18 编号守恒",
            "1..%d 各一次（§1 %d + 归档 %d）" % (top, len(items), len(arch))
            if not dup and not missing else
            "重复 %s 缺号 %s" % (dup or "无", missing or "无"))

    # 19 条数声明 = 实测（归档条数）
    # 「哪句话算声明」必须收窄，否则会把**描述检查规则的句子**当成声明：
    # 摘要 §1 里有一句在解释 19 类，正文引用了「（16 条）」当例子，全文扫（N 条）就会拿它去比 25。
    # 现在的判据：带归档文件**链接**的行，或写了「现 N 条」的行；再加上归档文件自己内部的（N 条。
    if arch is not None:
        decls = []
        for i, ln in enumerate(text.splitlines(), 1):
            if "归档" not in ln:
                continue
            if "](" not in ln and "现" not in ln:
                continue
            for mm in re.finditer(r"(\d+)\s*条", ln):
                decls.append(("摘要 L%d" % i, int(mm.group(1))))
        if archive_path and os.path.exists(archive_path):
            for mm in re.finditer(r"[（(]\s*(\d+)\s*条", read(archive_path)):
                decls.append(("归档自身", int(mm.group(1))))
        if not decls:
            say(None, "19 条数声明", skip="没找到指向归档条数的声明")
        else:
            bad = [d for d in decls if d[1] != len(arch)]
            say(not bad, "19 条数声明",
                "%d 处声明全 = %d 条" % (len(decls), len(arch)) if not bad
                else "；".join("%s 写 %d" % d for d in bad) + "，实测 %d" % len(arch))

    # 16 §1 锚点里的文件存在
    if items:
        refs = set()
        for it in items:
            # 只从**反引号里的命令**取最后一个路径样 token：
            # 直接对整行抓 `xxx.py` 会把「python check.py」整个当成文件名（真踩过），
            # 于是报出「找不到 python check.py」这种自己造出来的错。
            for m in re.finditer(r"`([^`]*)`", it["text"]):
                mm = re.search(r"([\w.\-]+\.(?:md|py|js|mjs|json|log|yml|toml))\b", m.group(1))
                if mm:
                    refs.add(mm.group(1))
        if not refs:
            say(None, "16 锚点文件存在", skip="条目里没有可解析的文件名")
        else:
            # 外部证据（插件源码、别的工作区）本来就不在 root 里。**只能按声明豁免**，
            # 不许靠「看起来像子路径」去猜——猜宽了会静默放过真丢的文件。
            # 豁免必须成对报告（「N 个按声明豁免」），否则就是另一种假绿。
            ex = set((opt.get("cfg") or {}).get("anchor_refs_exempt") or [])
            # 2026-11-30：**根目录之外还有两个真实位置** —— 插件源码与它的发布副本。
            # 起因：把 `python plugins/anchor-kit/genbin.py --check` 写进反引号，本闸报
            # 「找不到 genbin.py」（上面正则只取到第一个带扩展名的 token，再拼 root）。
            # 修法**不是**放宽正则（放宽会静默放过真丢的文件），而是多试两个已知目录：
            # 文件仍必须在真实存在的三个位置之一，否则照样红。
            _dirs16 = ("", "plugins/anchor-kit", "plugins/anchor-kit/bin")
            missed = sorted(r for r in refs if r not in ex
                            and not any(os.path.exists(os.path.join(root, _d, r))
                                        for _d in _dirs16))
            skipped_refs = sorted(refs & ex)
            tail16 = ("（另有 %d 个外部证据按声明豁免：%s）"
                      % (len(skipped_refs), " ".join(skipped_refs[:4]))) if skipped_refs else ""
            say(not missed, "16 锚点文件存在",
                ("%d 个引用都在盘上" % (len(refs) - len(skipped_refs))) + tail16 if not missed
                else "找不到 %d 个：%s" % (len(missed), " ".join(missed[:8])) + tail16)

    # 21 版本时间 vs mtime
    if S["version"] is None:
        say(None, "21 版本时间 vs mtime", skip="摘要头部没有 YYYY-MM-DD HH:MM")
    else:
        mt = os.path.getmtime(summary_path)
        d = mt - S["version"]
        say(abs(d) <= opt["stale_sec"], "21 版本时间 vs mtime",
            "差 %+d 秒（容差 %d）" % (d, opt["stale_sec"]))

    # 35 含「→」的结论必须能追到依据
    if items:
        bad = []
        for it in items:
            if "→" not in it["text"]:
                continue
            t = it["text"]
            if not ("因为" in t or "理由" in t or "锚点" in t or "出处" in t
                    or re.search(r"(turn|seq)\s*\d", t) or re.search(r"`[^`]*\.(md|py|js)`", t)
                    or re.search(r"（[^）]*\.(md|py|js)", t)
                    or re.search(r"§\s*\d", t) or "〔未核〕" in t):
                bad.append("#%d" % it["n"])
        say(not bad, "35 口径变更须有依据",
            "含「→」的条目全有依据" if not bad else "缺依据 %d 条：%s" % (len(bad), " ".join(bad[:8])))


    # ---------------- 以下 9 类全部靠 anchor.json 声明 ----------------
    # 这一段的每一行都不认识「陪看」「鱼1」「248 行」——只认识配置里的键。
    cfg = opt.get("cfg") or {}
    cfg = expand_cfg(cfg)    # 11-27 盘点结论：22 个键里只有 11 个真需要人填
    # anchor_refs_exempt + layers.files + line_claims 的映射）。另外 8 个是**固定默认值**——
    # 不写也该跑，否则「换个项目」要先抄 15 个键才有一条检查会响，等于没默认。
    # 只补 config 里**没有**的键，显式写的一律优先（含显式空列表：用 `in cfg` 判，不判真假）。
    for _k, _v in (
        ("stale_sec", 120),
        ("map_exts", [".js", ".md"]),          # 2026-11-29：脚本归 `脚本清单.md`（genmap 生成）
        ("skeleton", ["★ 压后必看", "○ 常备", "must-read", "已毕业", "本页最后更新"]),
        ("edges", {"decision": ["推翻", "更正", "作废", "替代", "改判", "翻案"]}),
        ("reltime", {"words": ["昨晚", "昨天", "前天", "刚才", "刚刚", "上次", "前几天", "那天"],
                     "files": [cfg.get("summary")] if cfg.get("summary") else [],
                     "exempt": ["别写", "禁忌", "相对时间词"],
                     "anchor_pattern": r"\d{1,2}-\d{1,2}|\d{1,2}:\d{2}"}),
        ("glue", {"files": "all", "pattern": r"[。！？][：:]",
                  "exempt": "行内粘连|形状|pattern|禁忌|别写"}),
        ("chg_named", {"enable": True, "exts": [".md", ".py", ".js"],
                       "exempt": ["_tmp_", "锚-", "会话-变更", "摘要-"]}),
    ):
        if _k not in cfg:
            cfg[_k] = _v

    def rp(rel):
        return os.path.join(root, rel)

    def has(rel):
        return bool(rel) and os.path.exists(rp(rel))

    # 6 目录行号：目录里写的 L<n> 必须落在该文件的一个标题行上
    tf = (cfg.get("toc") or {}).get("file")
    if not has(tf):
        say(None, "6 目录行号", skip="配置里没有 toc.file 或文件不存在")
    else:
        tl = read(rp(tf)).splitlines()
        n6, bad6 = 0, []
        for ln in tl:
            m = re.search(r"｜\s*L(\d+)", ln)
            if not m:
                continue
            n6 += 1
            k = int(m.group(1))
            if k < 1 or k > len(tl) or not re.match(r"^#{1,6}\s", tl[k - 1].strip()):
                bad6.append("L%d" % k)
        if not n6:
            say(None, "6 目录行号", skip="%s 里没有「｜ L%%d」格式的目录" % tf)
        else:
            say(not bad6, "6 目录行号", "%d 条都落在标题上" % n6 if not bad6
                else "不落标题：%s" % " ".join(bad6[:6]))

    # 9 分层体量预算：每层文件存在，单文件与整层都不超预算
    layers = cfg.get("layers") or []
    if not layers:
        say(None, "9 分层体量预算", skip="配置里没有 layers")
    else:
        bad9, parts9 = [], []
        for ly in layers:
            files = ly.get("files") or []
            bud = ly.get("budget") or 10 ** 9
            tot = 0
            for f in files:
                if not has(f):
                    bad9.append("缺 %s" % f)
                    continue
                c = len(read(rp(f)))
                tot += c
                if len(files) == 1 and c > bud:
                    bad9.append("%s %d>%d" % (f, c, bud))
            if tot > bud:
                bad9.append("%s层合计 %d>%d" % (ly.get("name", "?"), tot, bud))
            parts9.append("%s %d/%d" % (ly.get("name", "?"), tot, bud))
        say(not bad9, "9 分层体量预算", " · ".join(parts9) if not bad9 else "；".join(bad9[:4]))

    # 14 冷层索引：索引提到的文件名必须真的在盘上（指向不许悬空）
    dd = cfg.get("index_dir")
    if not dd or not os.path.isdir(rp(dd)):
        say(None, "14 冷层索引", skip="配置里没有 index_dir 或目录不存在")
    else:
        iname = [f for f in os.listdir(rp(dd)) if f.lower().endswith(".md") and "索引" in f]
        if not iname:
            say(None, "14 冷层索引", skip="%s 里没有名字含「索引」的 md" % dd)
        else:
            itx = "\n".join(read(rp(os.path.join(dd, f))) for f in iname)
            refs14 = set(re.findall(r"([\w\-]+\.md)", itx))
            # 索引里引的归档件常在别的子目录（archive/ 根下、更早的归档目录），
            # 所以按**整棵树里的文件名**核，而不是只核 index_dir 那一层。
            allnames = set()
            for dp, dn, fn in os.walk(root):
                dn[:] = [x for x in dn
                         if x not in (".snapshots", ".tmp", "node_modules", "__pycache__", ".git")]
                allnames.update(fn)
            miss14 = [f for f in refs14 if f not in allnames]
            say(not miss14, "14 冷层索引", "%d 个索引引用都在盘上" % len(refs14) if not miss14
                else "索引指向不存在：%s" % " ".join(miss14[:5]))

    # 15 变更行带 p=（留痕纪律）
    cl = cfg.get("changelog")
    if not has(cl):
        say(None, "15 变更行带 p=", skip="配置里没有 changelog 或文件不存在")
    else:
        n15, bad15 = 0, []
        for i, ln in enumerate(read(rp(cl)).splitlines(), 1):
            if re.match(r"^- (\d{2}-\d{2} )?\d{2}:\d{2}", ln.strip()):
                n15 += 1
                if "p=" not in ln:
                    bad15.append("L%d" % i)
        if not n15:
            say(None, "15 变更行带 p=", skip="%s 里没有「- HH:MM」格式的行" % cl)
        else:
            say(not bad15, "15 变更行带 p=", "%d 行都带" % n15 if not bad15
                else "缺 p= %d 行：%s" % (len(bad15), " ".join(bad15[:5])))

    # 25 推翻边：「推翻 #N」的 N 必须真实存在（§1 ∪ 归档）
    #
    # 2026-11-27 补**文本边**：这套机制原来只认 `推翻 #N`，而 §1 里明明写着
    # 「推翻：陪看-交接.md §3.5.1 的旧数」这种带文件名的边 —— 25 类数不到它们，
    # 于是永远报 SKIP「没有这种边」，实际上光 11-26/27 就推翻过三次（成本口径、
    # 样本规则、跨零点格式）。**一条检查永远 SKIP，等于它守的东西从来没有被验证过。**
    # 现在两种边都认：编号边要求 N 在 §1∪归档里；文本边要求文件真的存在，
    # 写了 §节 还要在那份文件里查得到这个节标记（指不到就 FAIL，不是 SKIP）。
    if items and arch is not None:
        edges = set()
        for it in items:
            edges |= {int(m.group(1)) for m in re.finditer(r"推翻\s*#\s*(\d+)", it["text"])}
        text_edges, bad_edges = [], []
        # 边是跨会话的事实：编号边只在主摘要里（编号体系只有一套），
        # 但文本边（推翻：文件 §节）应该允许每个会话在自己的 摘要-*.md 里记 ——
        # 否则「谁推翻过什么」只能由主摘要一个人代笔，其余会话记了也不算数。
        _edge_srcs = [("摘要", it["text"]) for it in items]
        for _p in sorted(os.listdir(".")):
            if not (_p.startswith("摘要-") and _p.endswith(".md")):
                continue
            try:
                _edge_srcs.append((_p, io.open(_p, encoding="utf-8").read()))
            except OSError:
                continue
        for _where, _txt in _edge_srcs:
            for m in re.finditer(r"(?:推翻|更正|作废|替代|改判|翻案)\s*[:：]\s*([\w\-./§]+)", _txt):
                ref = m.group(1)
                fn = ref.split("§")[0]
                if not fn.lower().endswith((".md", ".py", ".json")):
                    continue
                if not os.path.exists(fn):
                    bad_edges.append("%s（%s 指的文件不存在）" % (fn, _where))
                    continue
                if "§" in ref:
                    sec = ref.split("§", 1)[1]
                    body = io.open(fn, encoding="utf-8").read()
                    if sec not in body:
                        bad_edges.append("%s（%s 指的节查不到）" % (ref, _where))
                        continue
                if ref not in text_edges:
                    text_edges.append(ref)
        miss25 = sorted(edges - ({it["n"] for it in items} | set(arch)))
        if bad_edges:
            say(False, "25 推翻边", "指不到对象：%s" % " · ".join(sorted(set(bad_edges))[:3]))
        elif not edges and not text_edges:
            say(None, "25 推翻边", skip="没有推翻/更正这类边")
        elif miss25:
            say(False, "25 推翻边", "悬空编号 %s" % miss25)
        else:
            say(True, "25 推翻边", "都落得住（编号边 %d · 文本边 %d）" % (len(edges), len(text_edges)))

    # 27 地图覆盖率：根目录的代码/文档必须在地图里出现过
    mp = cfg.get("map")
    # 2026-11-29：**脚本不进这张表了** —— `脚本清单.md` 由 `genmap.py` 自动生成并有闸（genmap --check）；
    # 地图只负责**文档/前端件**（这些需要人判断归属，自动生成没有意义）。
    exts = tuple(cfg.get("map_exts") or (".js", ".md"))
    if not has(mp):
        say(None, "27 地图覆盖率", skip="配置里没有 map 或文件不存在")
    else:
        maptx = read(rp(mp))
        files27 = [f for f in os.listdir(root)
                   if os.path.isfile(os.path.join(root, f)) and f.lower().endswith(exts)
                   and not f.startswith("_tmp_") and f != mp]
        miss27 = [f for f in files27 if not re.search(re.escape(f), maptx)]
        say(not miss27, "27 地图覆盖率", "%d 个文件都登记了" % len(files27) if not miss27
            else "未登记 %d 个：%s" % (len(miss27), " ".join(miss27[:6])))

    # 28 行数声明：别名 → 文件，声明与实测差超 ±3% 就红
    lc = cfg.get("line_claims")
    if not isinstance(lc, dict) or not lc:
        say(None, "28 行数声明", skip="配置里没有 line_claims（别名→文件）")
    else:
        decls28 = []
        for f, aliases in lc.items():
            if not has(f):
                continue
            real = len(read(rp(f)).splitlines())
            # 2026-11-29：扫描面进声明 —— 原来只扫「文件清单 + 摘要」，
            # 而 AGENTS / 系列卡 / 速查里同样写着「速查 N 行 / 交接单 N 行」（doccheck 那边各有一份实现）。
            # 同一判据两处实现必然漂，所以扩这里、删那边。
            _lcd = [x for x in (cfg.get("line_claims_docs") or [mp, cfg.get("summary")]) if x]
            for src in _lcd:
                if not has(src):
                    continue
                for i, ln in enumerate(read(rp(src)).splitlines(), 1):
                    for al in aliases:
                        for m in re.finditer(re.escape(al) + r"[^\n]{0,14}?(\d+)\s*行", ln):
                            decls28.append((src, i, f, int(m.group(1)), real))
        bad28 = [(s, i, f, n, r) for (s, i, f, n, r) in decls28
                 if abs(r - n) > max(2, r * 0.03)]
        if not decls28:
            say(None, "28 行数声明", skip="地图/摘要里没找到「别名 … N 行」")
        else:
            say(not bad28, "28 行数声明",
                "%d 处都在 ±3%% 内" % len(decls28) if not bad28
                else "；".join("%s:%d %s 写 %d 实测 %d" % b for b in bad28[:4]))

    # 33 关键词索引 = 归档（编号集合必须相等）
    ki = cfg.get("keyword_index")
    if not has(ki) or arch is None:
        say(None, "33 关键词索引 = 归档", skip="配置里没有 keyword_index 或缺归档")
    else:
        # 索引是「| 关键词 | #编号 |」的表格，编号写成 #27 而不是 27. ——
        # 只认 `^\d+.` 会把它当成「没有编号」，于是 SKIP 掉一条本该红的检查。
        kn = set()
        for ln in read(rp(ki)).splitlines():
            if ln.strip().startswith("|"):
                kn |= {int(m.group(1)) for m in re.finditer(r"#(\d+)", ln)}
        if not kn:
            say(None, "33 关键词索引 = 归档", skip="关键词索引里没解析到编号")
        else:
            say(kn == arch, "33 关键词索引 = 归档", "两边都是 %d 条" % len(kn) if kn == arch
                else "索引多 %s / 归档多 %s" % (sorted(kn - arch)[:5], sorted(arch - kn)[:5]))

    # 36 决策须记边（锚自己的扩展，doccheck 没有这一类）
    # 由来：归档 #32 ④ 说夏园四代最后落到「五元组 + 图」，而它的价值是**关系**不是检索；
    # 我们缺的正是「边」——全库只有 `推翻 #N` 一种边，历史 0 条。
    # 判据：§1 里凡是**动过别人结论**的条目（推翻/更正/作废/替代/改判/翻案），
    # 必须点名对象 —— `推翻 #N`，或 `推翻：<文件> §<节>`（对象不在编号体系里时用后一种）。
    # 这条不逼每条结论都带边，只逼「改变结论的结论」留关系。
    ed = cfg.get("edges") or {}
    kws36 = ed.get("decision") or []
    if not kws36:
        # [退役 2026-12-02] 36 决策须记边 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
        say(None, "36 决策须记边", skip="配置里没有 edges.decision 关键词")
    elif items:
        n36, bad36 = 0, []
        for it in items:
            t = it["text"]
            # 只看**条目的粗体标题**：标题才是「这条结论在说什么」。
            # 第一版扫全文，结果把 #35 里「被推翻写 `推翻 #N`」这种**解释规则**的句子
            # 当成了决策（描述检查 ≠ 执行检查，今天第二次栽在同一个形状上）。
            m36 = re.match(r"\*\*(.+?)\*\*", t)
            head = m36.group(1) if m36 else t[:40]
            if not any(k in head for k in kws36):
                continue
            n36 += 1
            if not re.search(r"(推翻|更正|作废|替代|改判|翻案)\s*(?:#\s*\d+|[:：]\s*\S)", t):
                bad36.append("#%d" % it["n"])
        if not n36:
            # [退役 2026-12-02] 36 决策须记边 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
            say(None, "36 决策须记边", skip="§1 里没有动过别人结论的条目")
        else:
            # [退役 2026-12-02] 36 决策须记边 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
            say(not bad36, "36 决策须记边",
                "%d 条决策都点了名" % n36 if not bad36
                else "没点名 %d 条：%s（补 `推翻 #N` 或 `推翻：文件 §节`）"
                     % (len(bad36), " ".join(bad36[:6])))

    # 13 项数守恒：声明多少项，就必须真的产出多少项（防止检查被悄悄删掉）
    exp = cfg.get("expect_checks")
    if not exp:
        say(None, "13 项数守恒", skip="配置里没有 expect_checks")
    else:
        say(exp == len(EXPECTED), "13 项数守恒",
            "声明 %d = 实际 %d" % (exp, len(EXPECTED)) if exp == len(EXPECTED)
            else "声明 %d，实际 %d（有检查被删/加而没改声明）" % (exp, len(EXPECTED)))

    # 37 骨架行齐全：摘要的"骨架"必须还在
    # 由来（2026-11-26 23:2x 自伤）：我用整行替换加 #41，把紧跟其后的
    # 「已毕业 25 条在…」那一行**一起吃了** —— 新内容里没带旧行。
    # 编号守恒（18 类）只看号、不看文本，所以它绿着；是我下一次编辑才发现。
    # 这类「编辑手法把结构删掉」的伤，必须有一条**只看骨架在不在**的检查。
    sk = cfg.get("skeleton") or []
    if not sk:
        # [退役 2026-12-02] 37 骨架行齐全 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
        say(None, "37 骨架行齐全", skip="配置里没有 skeleton 骨架清单")
    elif not text:
        pass  # 收尾补 SKIP
    else:
        miss37 = [k for k in sk if k not in text]
        # [退役 2026-12-02] 37 骨架行齐全 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
        say(not miss37, "37 骨架行齐全",
            "%d 条骨架都在" % len(sk) if not miss37
            else "缺 %d 条：%s（多半是编辑时被整段替换吃掉）" % (len(miss37), "、".join(miss37)))

    # 38 相对时间词必须有绝对锚点
    # 由来（11-26 23:0x，我第二次犯）：把二十分钟前说成「昨晚」，还写进了变更行。
    # **不禁止相对时间词** —— 禁了人会换别的模糊说法（「前一阵」「刚才那会儿」），治标不治本，
    # 而且逼人猜绝对时间，那是另一种错（`p=430k（估）` 就是这么来的）。
    # 判据：**成对**——出现相对词的行，必须同时有 `MM-DD` 或 `HH:MM`。
    rt = cfg.get("reltime") or {}
    words = rt.get("words") or []
    rtfiles = rt.get("files") or []
    if not words or not rtfiles:
        say(None, "38 相对时间词须带锚", skip="配置里没有 reltime.words / reltime.files")
    else:
        pat = re.compile(rt.get("anchor_pattern") or r"\d{1,2}-\d{1,2}|\d{1,2}:\d{2}")
        exempt = rt.get("exempt") or []
        bad38, seen38, n38 = [], 0, 0
        for f in rtfiles:
            fp = os.path.join(root, f)
            if not os.path.exists(fp):
                continue
            for i, ln in enumerate(read(fp).splitlines(), 1):
                hitw = [w for w in words if w in ln]
                if not hitw:
                    continue
                seen38 += 1
                if any(e in ln for e in exempt):
                    continue          # 讲规则的句子（「别写『昨晚』」）不算
                if pat.search(ln):
                    continue          # 成对：带了 MM-DD 或 HH:MM
                n38 += 1
                if len(bad38) < 6:
                    bad38.append("%s:%d「%s」" % (f, i, hitw[0]))
        if not seen38:
            say(None, "38 相对时间词须带锚", skip="两个文件里都没有相对时间词")
        else:
            say(not n38, "38 相对时间词须带锚",
                "%d 处相对时间词都带了绝对时间" % seen38 if not n38
                else "缺绝对时间 %d 处：%s（补 MM-DD 或 HH:MM，别改成别的模糊说法）"
                     % (n38, "、".join(bad38)))

    # 39 行内粘连：句末标点紧跟冒号
    # 由来（11-26 23:2x → 11-27 13:1x，**同一手法第 4 次**）：用整行替换插新条目时，
    # 把下一条的开头一起吃掉，留下「…反方向**。：11-26…」这种粘连。
    # 前三次全靠人眼，第 4 次才想到：**它有形状** —— `。：` 在中文里几乎不会自然出现。
    gl = cfg.get("glue") or {}
    gfiles, gpat = gl.get("files") or [], gl.get("pattern") or ""
    # **白名单靠人记 = 覆盖必然漏**。11-27 第 5 次犯：吃掉 `台词-迭代.md` 20:25 那条的头，
    # 留下「…12 行）。：`transcriptOnly`…」——形状明明是 `。：`，39 类却没响，
    # 因为 glue.files 只列了 5 份文档，台词-迭代 不在里面。所以 `"files": "all"` 表示**全扫根目录 .md**：
    # 这个形状在中文里几乎不存在，全扫的噪声成本是 0，而漏一个文件就白搭。
    if gfiles == "all":
        gfiles = sorted(f for f in os.listdir(root) if f.endswith(".md"))
    if not gfiles or not gpat:
        # [退役 2026-12-02] 39 行内粘连 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
        say(None, "39 行内粘连", skip="配置里没有 glue.files / glue.pattern")
    else:
        try:
            grx = re.compile(gpat)
        except re.error:
            # [退役 2026-12-02] 39 行内粘连 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
            say(None, "39 行内粘连", skip="glue.pattern 不是合法正则")
            grx = None
        if grx:
            bad39, n39 = [], 0
            _gex = gl.get("exempt") or ""
            try:
                gex = re.compile(_gex) if _gex else None
            except re.error:
                gex = None
            for f in gfiles:
                fp = os.path.join(root, f)
                if not os.path.exists(fp):
                    continue
                for i, ln in enumerate(read(fp).splitlines(), 1):
                    # 讲这个坑的句子必然要**写出**这个形状（「句末标点紧跟冒号 `。：` 判红」）——
                    # 不豁免就会把说明文字当事故。判据同 34 类：行里出现「在说它」的词就跳过。
                    if gex and gex.search(ln):
                        continue
                    for m in grx.finditer(ln):
                        n39 += 1
                        if len(bad39) < 6:
                            bad39.append("%s:%d「%s」" % (f, i, m.group(0)))
            # [退役 2026-12-02] 39 行内粘连 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
            say(not n39, "39 行内粘连",
                "没有「句末标点紧跟冒号」" if not n39
                else "%d 处粘连：%s（多半是整行替换吃掉下一条的开头）" % (n39, "、".join(bad39)))

    # 40 今天的改动必须在变更行里被点名（2026-11-27 加）
    # 由来：拿会话导出（108MB 主日志）重算「今天 write/edit 过哪些文件」→ **31 个**，
    # 而变更表 11-27 的 32 条只点出 **19 个（61%）**。唯一真漏是 `postcompact.js`：
    # 今天改了 **11 次**（口径重写），变更行一条都没写文件名 —— 于是 `chg.py --file` 查不到。
    # 这类错不违反任何现有判据：变更行写得很像样（说了为什么改、改完数变了多少），
    # **就是查不到**。所以判据只能按「文件被改过 且 名字没出现」来核。
    cg = cfg.get("chg_named") or {}
    if not cg.get("enable"):
        say(None, "40 改动须点名", skip="配置里没有 chg_named.enable")
    else:
        if not os.path.exists(os.path.join(root, "锚-变更索引.db")):
            say(None, "40 改动须点名", skip="没有 锚-变更索引.db（先跑 chgindex.py）")
        else:
            today_s = time.strftime("%m-%d")
            # 2026-11-29：从 sqlite 读（原来是解析 568 KB 的 jsonl）
            bodies = []
            try:
                import chgdb as _chgdb40
                _rows40 = _chgdb40.load_rows(root) or []
                bodies = [x.get("body") or "" for x in _rows40
                          if (x.get("date") or "") == today_s]
            except Exception:
                bodies = []
            blob = "\n".join(bodies)
            exts = tuple(cg.get("exts") or [".md", ".py", ".js"])
            exempt = cg.get("exempt") or []
            aliases = cfg.get("chg_aliases") or {}
            today_abs = time.strftime("%Y-%m-%d")
            checked, missing = 0, []
            for fn in sorted(os.listdir(root)):
                fp = os.path.join(root, fn)
                if not fn.endswith(exts) or not os.path.isfile(fp):
                    continue
                if any(fn.startswith(x) for x in exempt):
                    continue
                if time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(fp))) != today_abs:
                    continue
                checked += 1
                stem = os.path.splitext(fn)[0]
                names = [fn] + list(aliases.get(fn) or [])
                # 变更行里常写简称（`catalog_sync`、`chgindex`、`doccheck`），不写扩展名。
                # 只认全名会把「已经点过名」误判成「没点名」—— 10 个假阳性就是这么来的。
                # 词边界只按 ASCII 字母数字下划线：中文相邻不算粘连（「`doccheck` 40 类」要能命中）。
                if len(stem) >= 4:
                    names.append(stem)
                hit_any = False
                for nm in names:
                    if re.search(r"(?<![A-Za-z0-9_])" + re.escape(nm) + r"(?![A-Za-z0-9_])", blob):
                        hit_any = True
                        break
                if not hit_any:
                    missing.append(fn)
            if not bodies:
                # 2026-12-04：**跨零点空档** —— 昨天写了变更行、今天 00:0x 又改了文件，
                # 于是「今天的变更行」为空。原来这里一律 SKIP，结果是**该红的被静默跳过**
                # （而它还合并进「记账卫生」组显示 PASS）。判据：**有改动、没账 → 红；没改动、没账 → 才灰。**
                if checked:
                    say(False, "40 改动须点名",
                        "今天改了 %d 个文件，但没有一条今天的变更行（跨零点常见：昨天的行不算今天）"
                        "—— 先写变更行，否则 `chg.py --file` 查不到" % checked)
                else:
                    say(None, "40 改动须点名",
                        skip="今天既没改文件、也没有变更行（跨零点空档）")
            else:
                say(not missing, "40 改动须点名",
                    "今天 %d 个改动文件都被变更行点到" % checked if not missing
                    else "%d/%d 个改了却没被点名：%s（`chg.py --file` 会查不到）"
                         % (len(missing), checked, "、".join(missing[:5])))
    # 41 结论句必须带证（2026-11-27 加）
    # 由来：今天 6 条判断错（币种 / "全是 PNG" / 17 条 / 结构没进展 / 3 的歧义 / 8 绿 1 红），
    # **没有一条被闸拦住** —— 闸核的全是形状（文件在不在、两处数对不对得上），不核
    # 「这句话是谁跑出来的、什么时候跑的」。于是加了最窄的一种格式闸：
    #   在声明文件里，一行**同时有数字 + 断言词**，就必须在同一行带下面之一：
    #     ① 反引号里的命令/路径（`python check.py` / `doccheck.py` / `a.json`）
    #     ② 文件行锚点（`#L74`，能翻回原处）
    #     ③ 时点（11-27 / 20:10 / 实测 / 现跑 / 记录）—— 带日期就允许它过期，但不许无日期
    #     ④ 〔未核〕—— **允许你现在不知道，不允许你不说**
    # 判据故意窄：宽口径（所有文档所有数字）今天实测 397 行候选、125 行没证（31%），
    # 一上线就常红，常红 = 会被关掉。窄口径只在「判断类文档」上跑，今天 30 行候选。
    cgm = cfg.get("claim_gate") or {}
    if not cgm.get("files"):
        say(None, "41 结论须带证", skip="配置里没有 claim_gate.files")
    else:
        try:
            re_num = re.compile(cgm.get("num") or r"\d[\d,]*(?:\.\d+)?\s*(?:%|项|条|行|次|张|个|份|字)")
            re_assert = re.compile(cgm.get("assert") or
                                   r"成立|不成立|全绿|可信|已验|验证过|已验证|结论|判定|占|命中|覆盖")
            re_ev = re.compile(cgm.get("evidence") or
                               r"`[^`]*(?:python|\.py|--|\.js|\.md|\.json)[^`]*`|#L\d+"
                               r"|未核|实测|现跑|现查|记录|旧口径|\d{1,2}-\d{1,2}|\d{1,2}:\d{2}")
        except re.error as e:
            say(None, "41 结论须带证", skip="claim_gate 里的正则不合法：%s" % e)
        else:
            exempt41 = cgm.get("exempt") or []
            bad41, scanned41, n41 = [], 0, 0
            for fn in cgm["files"]:
                fp = os.path.join(root, fn)
                if not os.path.exists(fp):
                    continue
                for i, ln in enumerate(read(fp).splitlines()):
                    s = ln.strip()
                    if not s or s.startswith("|") or s.startswith("```"):
                        continue
                    if not (re_num.search(s) and re_assert.search(s)):
                        continue
                    scanned41 += 1
                    if re_ev.search(s) or any(x in s for x in exempt41):
                        continue
                    n41 += 1
                    if len(bad41) < 6:
                        bad41.append("%s:%d「%s」" % (fn, i + 1, s[:50]))
            if not scanned41:
                say(None, "41 结论须带证", skip="声明文件里没有「数字+断言」的行（路径可能不对）")
            else:
                say(not n41, "41 结论须带证",
                    "扫 %d 行，都有证（命令/`#L`/时点/〔未核〕）" % scanned41 if not n41
                    else "%d/%d 行有数没证：%s（补命令 / `#L` / 时点 / 〔未核〕）"
                         % (n41, scanned41, "、".join(bad41)))

    # 42 摘要当前值须现跑（2026-11-27 加）
    # 由来：通读 6 份摘要，4 份把「体检六件 / 片账 28 / doccheck 60」各抄了一遍，而闸只认
    # 摘要-初号机.md（doccheck 13 类硬编码 + 17/19/20/21/23/37 只认 anchor 指的那份），
    # 另外 5 份写旧了没人管；13 类还有个日期盲区——行里带 YYYY-MM-DD 就整行跳过。
    # 判据：所有 摘要-*.md 里写成「当前值」的量必须等于现算；带日期且 >7 天前的算历史。
    # 2026-12-03 退役「速查行数」这一项：它当天红了 5 次、每次只是数字变化（体量不是语义），
    # 体量交给 doccheck 的热层百分比；留下的一变动就说明语义变了。
    # 别人的摘要我改不了 → 走「债」：锚-摘要债.json 逐条登记，报告里说清「几处新过期 / 几条已登记」。
    cv42 = cfg.get("current_values") or {}
    if cv42.get("enable") is False:
        say(None, "42 摘要当前值须现跑", skip="current_values.enable=false")
    else:
        import glob as _glob42
        meas42, P42 = {}, {}
        # 2026-11-29：度量表搬进 `anchor.json` 的 `current_values.metrics`。原来这 6 项
        # （doccheck / 片账 / 速查 / 迭代 / 检查点 / 件数）把**项目文件名写死在主锚链里** ——
        # 而 `anchor.py` 正是「能带走」的那一半：带到没有《台词-片账 / 陪看-速查 / 台词-迭代》
        # 的项目里，42 会退化成只剩「检查点数」的空壳（靠 `if os.path.exists` 兜着才没崩），
        # 这不是兼容设计，是碰巧没崩。
        # 现在声明一条 = pattern（文中写法，第 1 组是数字）+ 现算来源（src 或 file+count）。
        def _measure42(_m):
            _src = _m.get("src")
            if _src == "expect_checks":
                return len(EXPECTED)
            if _src == "mutate-last":
                # 2026-12-02 加：§一 写「共 22 案」，这个数只有 mutate.py 知道；
                # 产物在 .tmp/mutate-last.json（total / ok / bad）。
                try:
                    _d = json.load(io.open(os.path.join(root, ".tmp", "mutate-last.json"),
                                           encoding="utf-8"))
                    return int(_d.get(_m.get("field") or "total") or 0) or None
                except Exception:
                    return None
            if _src == "doccheck-last":
                try:
                    _d = json.load(io.open(os.path.join(root, ".tmp", "doccheck-last.json"),
                                           encoding="utf-8"))
                    return int(_d.get(_m.get("field") or "total") or 0) or None
                except Exception:
                    return None
            _rel = str(_m.get("file") or "")
            if _rel.startswith("$"):
                _rel = (cfg.get("files") or {}).get(_rel[1:]) or ""
            if not _rel:
                return None
            _fp = os.path.join(root, _rel)
            if not os.path.exists(_fp):
                return None
            _txt = read(_fp)
            _how = _m.get("count") or "lines"
            if _how == "lines":
                return len(_txt.splitlines())
            if _how == "bv_rows":
                return sum(1 for _l in _txt.splitlines() if _l.startswith("| BV")) - 2
            if _how == "num_items":
                # 冷层归档是「NN. 正文」，`lines` 会把正文段落一起数。
                return sum(1 for _l in _txt.splitlines() if re.match(r"^\d+\. ", _l)) or None
            if _how == "dash_items":
                return sum(1 for _l in _txt.splitlines() if _l.startswith("- "))
            if _how == "items":
                try:
                    return len(json.loads(_txt)["items"])
                except Exception:
                    return None
            return None

        for _m in (cv42.get("metrics") or []):
            _k = _m.get("key")
            if not _k:
                continue
            if _m.get("pattern"):
                P42[_k] = (_m["pattern"], int(_m.get("tol") or 0))
            meas42[_k] = _measure42(_m)
        if not meas42:
            # 声明里没有 metrics（老项目没升级）→ 只保一条 doccheck，且**明确只查这一项**
            P42 = {"doccheck": (r"doccheck[^0-9\n\]\|→·]{0,10}(\d+)\s*项", 0)}
            try:
                _d = json.load(io.open(os.path.join(root, ".tmp", "doccheck-last.json"),
                                       encoding="utf-8"))
                meas42["doccheck"] = int(_d.get("total") or 0) or None
            except Exception:
                meas42["doccheck"] = None

        EX42 = ("旧数", "作废", "历史", "别再", "当初", "那天", "已知不做", "别再写")
        bad42, seen42 = [], 0
        _hit42 = {}          # 2026-12-02：逐指标命中数（验下限用）
        # 2026-12-02 加 **作用域**：一个指标的命中必须落在它该在的文件里。
        # 起因：闸 42 的「件数」下限曾经是**别的会话的摘要**在替它作证（收窄扫描面后命中归零才暴露）。
        # 声明写法：metrics[].in = ["$summary"] / ["锚-架构与对比.md"]（`$summary` 由 expand_cfg 展开）。
        # 越界命中**不计入下限**，只报出来 —— 想让它判红就给该指标加 strict_out_of_scope。
        _ms42 = (cfg.get("current_values") or {}).get("metrics") or []
        _in42 = {m.get("key"): set(m.get("in") or []) for m in _ms42}
        _strict42 = {m.get("key") for m in _ms42 if m.get("strict_out_of_scope")}
        _out42 = []
        # 2026-11-29：扫描面进声明 —— 原来只扫 `摘要-*.md`，而「速查 N 行 / doccheck N 项 / 迭代 N 条」
        # 这些当前值也写在速查/目录/AGENTS/地图里（doccheck 那边各有一份实现）。同一判据两处实现必然漂。
        _cv_docs42 = [os.path.join(root, x) for x in
                      (cfg.get("current_values") or {}).get("docs") or []]
        # 2026-12-02：**只扫本项目那份摘要**。原来 glob 所有 `摘要-*.md`，把**别的会话**的摘要
        # 也一起核 —— 语义上那些不归我管（该 `debts`/`notify` 处理），代价实测 **1.3 秒**/次。
        # 没声明 `files.summary` 就退回旧行为（别人的老配置照跑）。
        _sum42 = cfg.get("summary") or ""
        if _sum42 and os.path.exists(os.path.join(root, _sum42)):
            _scan42 = [os.path.join(root, _sum42)]
        else:
            _scan42 = sorted(_glob42.glob(os.path.join(root, "摘要-*.md")))
        for _x in _cv_docs42:
            if os.path.exists(_x) and _x not in _scan42:
                _scan42.append(_x)
        _blk42 = re.compile(r"<!--\s*anchor:\s*([^>]*?)-->")
        for _fp in _scan42:
            _fn = os.path.basename(_fp)
            _txt42 = read(_fp)
            _bm42 = _blk42.search(_txt42)
            if _bm42:
                # 2026-12-02 **注释块优先**（候选 2）：`<!-- anchor: key=value, key2=value2 -->`
                # 机器可读的值只写这一处，正则不再去散文里猜措辞 —— 今天为一次措辞改了 3 次正则。
                # 有块的文件**完全跳过散文扫描**：块是契约，散文只是给人看的。
                for _pair42 in re.split(r"[,，]", _bm42.group(1)):
                    if "=" not in _pair42:
                        continue
                    _kv = _pair42.split("=", 1)
                    _k42, _v42 = _kv[0].strip(), _kv[1].strip()
                    _cur = meas42.get(_k42)
                    if _cur is None:
                        continue
                    _d42 = re.sub(r"[^0-9]", "", _v42)
                    if not _d42:
                        continue
                    seen42 += 1
                    _hit42[_k42] = _hit42.get(_k42, 0) + 1
                    if os.environ.get("ANCHOR_DEBUG42"):
                        print("  [42命中·块] %-16s %s" % (_k42, _fn))
                    if abs(int(_d42) - _cur) > 0:
                        bad42.append((_fn, 1, _k42, int(_d42), _cur))
                continue          # 有块就不扫散文
            for _i, _l in enumerate(_txt42.splitlines(), 1):
                if any(_w in _l for _w in EX42):
                    continue
                _dm = re.search(r"(20\d{2})-(\d{2})-(\d{2})", _l)
                if _dm:
                    try:
                        import datetime as _dt42
                        _d0 = _dt42.date(int(_dm.group(1)), int(_dm.group(2)), int(_dm.group(3)))
                        if (time.time() - time.mktime(_d0.timetuple())) > 7 * 86400:
                            continue
                    except Exception:
                        pass
                # 2026-11-29：**按文档分辨指标** —— 摘要那套正则套到别的文档上会假阳性
                # （速查「迭代 20 条」是滚动触发线、「最近 100 个检查点」是 rewind 的、
                #   交接单「各 1 行」是写法说明）。非摘要文档只核 `doccheck N 项` 一项。
                _dr42 = ((cv42.get("doc_rules") or {}).get(_fn) or [])    # 2026-12-02：默认不再套已删的 doccheck 键；要核就在 doc_rules 里点名
                # 2026-12-02 加 doc_rules：非摘要文档默认只核 doccheck，可按文件追加指标。
                _rules42 = P42.items() if _fn.startswith("摘要-") else [
                    (_k, P42[_k]) for _k in _dr42 if _k in P42]
                for _k, (_pat, _tol) in _rules42:
                    _cur = meas42.get(_k)
                    if not _cur:
                        continue
                    for _mm in re.finditer(_pat, _l):
                        _raw = _mm.group(1)
                        _n = {"六": 6, "七": 7, "八": 8, "九": 9, "十": 10}.get(_raw) or int(_raw)
                        _pre = _l[max(0, _mm.start(1) - 3):_mm.start(1)]
                        if any(_c in _pre for _c in "≤<≥>"):
                            continue          # 阈值（「正文 ≤20 条」）不是当前值
                        _seen42 = 1
                        _tol2 = _tol
                        if "约" in _l[max(0, _mm.start(1) - 8):_mm.start(1)] or "左右" in _l:
                            _tol2 = max(_tol, int(round(_cur * 0.10)))
                        seen42 += _seen42
                        _scope42 = _in42.get(_k) or set()
                        if _scope42 and _fn not in _scope42:
                            _out42.append("%s:%d %s" % (_fn, _i, _k))
                            continue          # 越界：不计入下限，也不算过期
                        _hit42[_k] = _hit42.get(_k, 0) + 1
                        if os.environ.get("ANCHOR_DEBUG42"):
                            print("  [42命中] %-18s %s:%d" % (_k, _fn, _i))
                        if abs(_n - _cur) > _tol2:
                            bad42.append((_fn, _i, _k, _n, _cur))
        _debt42 = {}
        _dp42 = os.path.join(root, "锚-摘要债.json")
        try:
            _debt42 = json.load(io.open(_dp42, encoding="utf-8-sig")).get("entries") or {}
        except Exception:
            _debt42 = {}
        known42, fresh42 = [], []
        for _fn, _i, _k, _n, _cur in bad42:
            _key = "%s|%s|%d" % (_fn, _k, _n)
            if _key in _debt42:
                known42.append(_key)
            else:
                fresh42.append("%s:%d %s 写 %d（现 %d）" % (_fn, _i, _k, _n, _cur))
        # 2026-12-02 加：**逐指标命中下限**。原来只报「新过期」——某个正则一条都不命中时**不报**，
        # 于是「我以为在守、其实早失效」可以静默存在很久。照 `constants` 的 require_min 写法，
        # 命中数低于声明的下限就红。下限 = 建表当天实测值（配在 anchor.json 的 metrics 里）。
        _minbad42 = []
        for _m in (cv42.get("metrics") or []):
            _need = int(_m.get("require_min") or 0)
            if _need and _hit42.get(_m.get("key"), 0) < _need:
                _minbad42.append("%s 命中 %d < 下限 %d" % (_m.get("key"), _hit42.get(_m.get("key"), 0), _need))
        if not seen42:
            say(None, "42 摘要当前值须现跑", skip="摘要里没找到「当前值」写法")
        else:
            _strict_bad42 = [x for x in _out42 if x.rsplit(" ", 1)[-1] in _strict42]
            _out_note42 = ("；越界 %d 处（不计入下限%s）：%s"
                           % (len(_out42),
                              "，其中 %d 处从严判红" % len(_strict_bad42) if _strict_bad42 else "",
                              "、".join(_out42[:5]))) if _out42 else ""
            say(not fresh42 and not _minbad42 and not _strict_bad42, "42 摘要当前值须现跑",
                ("扫 %d 处当前值，全等于现算（另有 %d 条已登记债）%s" % (seen42, len(known42), _out_note42)
                 if not _minbad42 else
                 "**度量表失效**：%s（正则漂了或文档改了措辞）" % "；".join(_minbad42))
                if not fresh42 else
                "%d 处新过期：%s（别人的摘要登记进 锚-摘要债.json，别改别人的文件）"
                % (len(fresh42), "、".join(fresh42[:20])))

    # 43 变更表体量（2026-11-29 加）
    # 起因：`记账.json` 有 keep=30、`rollchangelog.py` 能滚，但**没有任何闸** ——
    # 变更表贴到 14,962/15,000（余 38）时才发现，下一条必然溢出。
    # 「规则写了没闸 = 恒红噪声或永久沉默」，这条补的是后者。
    _cap43, _keep43 = 15000, 30
    try:
        _jz43 = json.load(io.open(os.path.join(root, "记账.json"), encoding="utf-8-sig"))
        _cap43 = int(_jz43.get("cap") or 15000)
        _keep43 = int(_jz43.get("keep") or 30)
    except Exception:
        pass
    _chg43 = (cfg.get("files") or {}).get("changelog") or "会话-变更.md"
    _p43 = os.path.join(root, _chg43)
    if not os.path.exists(_p43):
        say(None, "43 变更表体量", skip="配置里没有 changelog 或文件不存在")
    else:
        _txt43 = io.open(_p43, encoding="utf-8-sig").read()
        _n43 = len(_txt43)
        _lines43 = sum(1 for l in _txt43.splitlines() if l.startswith("- "))
        _lim43 = int(_cap43 * 0.95)
        say(_n43 <= _lim43, "43 变更表体量",
            "%d / %d 字（%.0f%%，%d 条，留 %d 条）"
            % (_n43, _cap43, 100.0 * _n43 / _cap43, _lines43, _keep43)
            if _n43 <= _lim43 else
            "%d / %d 字（%.0f%%，%d 条）**超 95%% 线** —— 跑 `python rollchangelog.py`"
            "（它同时看条数与体量，必要时自动减 keep；原来建议 `--keep %d` 是 no-op，"
            "因为 rollchangelog 只按条数判）" % (_n43, _cap43, 100.0 * _n43 / _cap43,
                                                    _lines43, _keep43))

    # 44 未定到期（2026-11-29 加）
    # 起因：今天那个「压缩阈值 56%~80% 取哪支**未定**」在摘要里躺了两天，
    # 数据早就可得，**没有任何闸提醒去验** —— 是你追问才收敛的。
    # 判据：摘要里标〔未定〕/〔待测〕/〔未核〕且**同一行带日期**、超过 7 天 → FAIL。
    _pat44 = re.compile(r"〔(未定|待测|未核)[^〕]*〕")
    _stale44 = []
    _seen44 = 0
    for _i, _l in enumerate(read(summary_path).splitlines(), 1):
        # 2026-12-02 修：**定义行不算「未定条目」**。§1 的「读法」是块引用，正文里
        # 解释〔未核〕/〔临a时·现查〕各是什么；它旁边恰好有「11-25 加」的日期 →
        # 跨过 7 天就被判「未核超期」。那是**在解释规矩，不是在欠债**。
        if _l.lstrip().startswith(">"):
            continue
        for _m in _pat44.finditer(_l):
            _seen44 += 1
            _d = re.search(r"(\d{1,2})-(\d{1,2})", _l)
            if not _d:
                continue                       # 没日期就没法判新旧，不算到期（但要能数到）
            try:
                import datetime as _dt
                _when = _dt.date(2026, int(_d.group(1)), int(_d.group(2)))
                _age = (_dt.date.today() - _when).days
            except Exception:
                continue
            if _age >= 7:
                _stale44.append("L%d %s（%d 天）" % (_i, _m.group(0), _age))
    if not _seen44:
        say(None, "44 未定到期", skip="摘要里没有〔未定〕/〔待测〕/〔未核〕标记")
    else:
        say(not _stale44, "44 未定到期",
            "%d 处未定，最久的没超 7 天" % _seen44 if not _stale44 else
            "%d 处超 7 天：%s —— **数据可得就去验，别让「未定」变成永久状态**"
            % (len(_stale44), "、".join(_stale44[:6])))

    # 45 压后必读（2026-11-29 加）
    # 起因：`锚-压后记账.md` 记了「前12步没读」却**没人管** —— 记账不是闸。
    # 口径改成「自上次压缩以来，任何一步读了就算」：比 12 步公平，且**可自清**
    # （现在去读 §0.5/§1A，这一项立刻变绿）。
    # 不读就一直红 —— 直到账上出现一次真读。
    _sid45 = os.environ.get("DSH_SESSION_ID", "").strip()
    _pc45 = os.path.join(root, "postcompact.py")
    if not os.path.exists(_pc45):
        say(None, "45 压后必读", skip="没有 postcompact.py（0.2.0 之前的项目）")
    else:
        try:
            import subprocess as _sp45
            import sys as _sys45
            # 2026-11-29：**总要 --here** —— 否则新项目会读到别的工作区的压缩（鱼2 实测的假 PASS）。
            # 同时：若 DSH_SESSION_ID 属于别的工作区，`--here` 会把它过滤掉，落到 SKIP（正确）。
            # 2026-12-02：**缓存「已确认 PASS」**。`--since` 要整份解压 80 MB 日志（实测 **5.78 秒**，
            # 体检第二大开销），但它只在**压缩后**才可能变 —— N 分钟内重复确认没意义。
            # **只缓存 PASS**：缓存绝不能把「没查」说成 FAIL，也绝不能让旧 FAIL 盖住新 PASS。
            _c45p = os.path.join(root, ".tmp", "postcompact-since.json")
            _cached45 = None
            try:
                _j45c = json.load(io.open(_c45p, encoding="utf-8"))
                _ttl45 = int((cfg.get("postcompact_gate") or {}).get("pass_ttl_sec") or 1800)
                if _j45c.get("read") == "yes" and (time.time() - float(_j45c.get("at") or 0)) < _ttl45:
                    _cached45 = _j45c
            except Exception:
                _cached45 = None
            if _cached45:
                # 伪造**同形输出**，让后面的解析逻辑原样跑（少一处分支就少一份漂）
                _o45 = ("since=%s read=yes calls=%s at=%s"
                        % (_cached45.get("when"), _cached45.get("calls"),
                           _cached45.get("at_step") or "0"))
                _r45 = type("R45", (), {"returncode": 0})()
            else:
                _cmd45 = [_sys45.executable, _pc45, "--since", "--here"]
                if _sid45:
                    _cmd45 += ["--session", _sid45]
                _r45 = _sp45.run(_cmd45, cwd=root, capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", timeout=120)
                _o45 = (_r45.stdout or "") + (_r45.stderr or "")
            _m45 = re.search(r"since=(\S+ \S+) read=(\w+) calls=(\d+)(?: at=(\S+))?", _o45)
            if not _m45:
                # exit 2 = 本工作区没有压缩记录（新项目常态）；其它才可能是版本旧/解析漂
                if _r45.returncode == 2:
                    say(None, "45 压后必读", skip="本工作区还没有压缩记录（新项目正常，压过一次就会判）")
                else:
                    say(None, "45 压后必读", skip="读不到 --since 输出（exit=%d，postcompact 版本旧？）" % _r45.returncode)
            else:
                _when45, _read45, _calls45, _at45 = _m45.groups()
                if _read45 == "yes":
                    try:
                        os.makedirs(os.path.join(root, ".tmp"), exist_ok=True)
                        io.open(_c45p, "w", encoding="utf-8", newline="\n").write(
                            json.dumps({"at": time.time(), "read": "yes", "when": _when45,
                                        "at_step": _at45, "calls": _calls45}, ensure_ascii=False))
                    except Exception:
                        pass
                    say(True, "45 压后必读",
                        "上次压缩 %s 之后第 %s 步读过摘要（共 %s 次工具调用）"
                        % (_when45, _at45 or "?", _calls45))
                else:
                    say(False, "45 压后必读",
                        "上次压缩 %s 之后 **%s 次工具调用都没读摘要** —— "
                        "现在去读 `%s` 的 §0.5 + §1A，这一项才会绿"
                        % (_when45, _calls45, os.path.basename(summary_path)))
        except Exception as _e45:
            say(None, "45 压后必读", skip="跑 postcompact 失败（%s）" % type(_e45).__name__)

    # 46 引号类污染（2026-11-29 从 doccheck 34 类上移：判据里没有陪看专名，属通用）
    # 根因是 PowerShell 双引号：`$0.003` 会被当变量吃掉存成 `.003`，`\`doccheck\`` 存成 `\doccheck\`。
    # 这两种中招后**渲染和机检都看不见**，只在阅读时暴露。
    # 反斜杠规则**不收**：Windows 路径全是假阳性（25 处命中 22 处是路径）——
    # 宁可窄一点，也别制造噪声（噪声会训练人无视红色）。
    _q_files = []
    for _k in ("$summary", "$toc", "$map"):
        _v = (cfg.get("files") or {}).get(_k[1:]) if _k.startswith("$") else None
        if _v:
            _q_files.append(_v)
    for _v in (cfg.get("guard_files") or []):
        if _v.startswith("$"):
            _v = (cfg.get("files") or {}).get(_v[1:]) or ""
        if _v and _v not in _q_files:
            _q_files.append(_v)
    if os.path.exists(os.path.join(root, "AGENTS.md")):
        _q_files.append("AGENTS.md")
    _q_bad = []
    for _f in _q_files:
        _p = _f if os.path.isabs(_f) else os.path.join(root, _f)
        if not os.path.exists(_p):
            continue
        for _i, _l in enumerate(read(_p).splitlines(), 1):
            # 豁免「就是在讲这个坑」的句子
            if re.search(r"\$\d", _l) and not re.search(r"别写|禁忌|中招|根因|禁写", _l):
                _q_bad.append("%s:%d" % (os.path.basename(_f), _i))
    if not _q_files:
        # [退役 2026-12-02] 46 引号类污染 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
        say(None, "46 引号类污染", skip="配置里没有可扫的文件")
    else:
        # [退役 2026-12-02] 46 引号类污染 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
        say(not _q_bad, "46 引号类污染",
            "扫 %d 份，没有「美元符号+数字」" % len(_q_files) if not _q_bad else
            "%d 处：%s —— 改成 USD 前缀 / 用反引号或「」"
            % (len(_q_bad), "、".join(_q_bad[:4])))

    # 47 同段连写（2026-11-29 从 doccheck 40 类上移：判据纯排版，属通用）
    # 防的是「整行替换/粘贴时重复了」——一行里同一段 20 字出现 ≥3 次。
    _dup_bad = []
    for _f in _q_files:
        _p = _f if os.path.isabs(_f) else os.path.join(root, _f)
        if not os.path.exists(_p):
            continue
        for _i, _l in enumerate(read(_p).splitlines(), 1):
            _ld = _l.strip()
            if len(_ld) < 60:
                continue
            for _k in range(0, len(_ld) - 20):
                _seg = _ld[_k:_k + 20]
                if _ld.count(_seg) >= 3:
                    _dup_bad.append("%s:%d「%s…」" % (os.path.basename(_f), _i, _seg[:14]))
                    break
    if not _q_files:
        # [退役 2026-12-02] 47 同段连写 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
        say(None, "47 同段连写", skip="配置里没有可扫的文件")
    else:
        # 2026-12-02：这里原来**漏了 name**（把详情串当名字）—— `47 同段连写` 已退役，
        # 所以它从没被"未登记"校验抓到；登记表上线第一轮就把它揪出来了。
        # [退役 2026-12-02] 47 同段连写 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
        say(not _dup_bad, "47 同段连写",
            ("扫 %d 份，没有重复段" % len(_q_files)) if not _dup_bad else
            ("%d 处：%s —— 整行替换时重复了，删到一处"
             % (len(_dup_bad), "、".join(_dup_bad[:4]))))

    # 48 摘要新鲜度（2026-11-29 从 doccheck 8 类上移：判据是「文件多久没动 + 首页有没有日期」，
    # 与陪看无关。压后按过期结论接着干，是锚最想防的事之一）
    _fresh_days = int(cfg.get("fresh_days") or 7)
    _max_sums = int(cfg.get("max_summaries") or 7)
    # 摘要前缀从声明推（摘要-鱼5.md → 摘要-），别写死
    _sp48 = "摘要-"
    _sname48 = os.path.basename(str((cfg.get("files") or {}).get("summary") or ""))
    if _sname48.endswith(".md") and "-" in _sname48:
        _sp48 = _sname48[:_sname48.rindex("-") + 1]
    _sums = sorted(f for f in os.listdir(root)
                   if f.startswith(_sp48) and f.endswith(".md"))
    if not _sums:
        say(None, "48 摘要新鲜度", skip="根目录没有 %s*.md" % _sp48)
    else:
        import time as _time48
        _now48 = _time48.time()
        _stale48, _oldest48 = [], 0.0
        for _f in _sums:
            _age = (_now48 - os.path.getmtime(os.path.join(root, _f))) / 86400.0
            _head = read(os.path.join(root, _f)).splitlines()[:3]
            _hasdate = any(re.search(r"\d{4}-\d{2}-\d{2}", _l) for _l in _head)
            _oldest48 = max(_oldest48, _age)
            if _age > _fresh_days or not _hasdate:
                _stale48.append("%s（%.1f 天%s）" % (_f, _age, "" if _hasdate else "，首页无日期"))
        _over48 = len(_sums) > _max_sums
        say(not _stale48 and not _over48, "48 摘要新鲜度",
            "%d 份（上限 %d），最旧 %.1f 天，都有日期" % (len(_sums), _max_sums, _oldest48)
            if not _stale48 and not _over48 else
            "；".join(filter(None, [
                ("%d 份超上限 %d —— 归档旧的" % (len(_sums), _max_sums)) if _over48 else "",
                ("超 %d 天/缺日期：%s" % (_fresh_days, "、".join(_stale48[:4]))) if _stale48 else "",
            ])))

    # 49 / 50 token 预算（2026-11-29 从 doccheck 9 类 A/C 上移）
    # 判据是「多大的文本每轮/每次跳读要付多少」，与陪看无关；
    # 换算沿用项目实测口径 `len * 0.59 / 1000`（中文按 0.59 k token/千字）。
    def _kof(_txt):
        return len(_txt) * 0.59 / 1000.0

    _tb = cfg.get("token_budget") or {}
    _agents_k = float(_tb.get("agents_k") or 3.0)
    _item_k = float(_tb.get("item_k") or 2.0)
    # 2026-12-02：口径从「只量 AGENTS.md」改成「量**注入链**」。起因：`AGENTS.local.md`
    # 按 `dsh-agent-instructions` 的实现**也会每轮注入**（localInstructionFileCandidates，
    # 加载在基础文件之后），旧闸只读 AGENTS.md —— 内容挪进 local 就**绕过闸照样付费**（假绿）。
    _chain49 = [("AGENTS.md", os.path.join(root, "AGENTS.md")),
                ("AGENTS.local.md", os.path.join(root, "AGENTS.local.md"))]
    _ap49 = _chain49[0][1]
    if not os.path.exists(_ap49):
        say(None, "49 每轮成本", skip="没有 AGENTS.md")
    else:
        _parts49 = [(n, read(pth)) for n, pth in _chain49 if os.path.exists(pth)]
        _ak = sum(_kof(tx) for _n, tx in _parts49)
        _brk49 = " + ".join("%s %.1fk" % (_n, _kof(_tx)) for _n, _tx in _parts49)
        say(_ak <= _agents_k, "49 每轮成本",
            ("注入链 %.1fk（%s）≤ %.1fk（每步都在上下文里，超了就永久抬价）"
             % (_ak, _brk49, _agents_k)) if _ak <= _agents_k else
            ("注入链 %.1fk（%s）**超 %.1fk** —— 长期规矩搬进文档，别塞 AGENTS"
             % (_ak, _brk49, _agents_k)))

    # 50 单条 token：把 guard 文件按 `N. ` 切块，取最大那一块
    if not _q_files:
        say(None, "50 单条 token", skip="配置里没有可扫的文件")
    else:
        _worst50 = (0.0, "（没有编号条目）")
        _seen50 = 0
        for _f in _q_files:
            _p = _f if os.path.isabs(_f) else os.path.join(root, _f)
            if not os.path.exists(_p):
                continue
            _lines = read(_p).splitlines()
            _idx = [i for i, _l in enumerate(_lines) if re.match(r"^\d+\. ", _l)]
            _heads = [i for i, _l in enumerate(_lines) if re.match(r"^#{1,3} ", _l)]
            for _j, _s in enumerate(_idx):
                # 2026-11-29 修：条目结束点要**同时**受「下一个条目」和「下一个标题」约束。
                # 只看下一个条目的话，一节里的最后一条会把后面整节都吞进去 —— 实测量出 3.2k 的假超标。
                _e = _idx[_j + 1] if _j + 1 < len(_idx) else len(_lines)
                _nh = next((h for h in _heads if h > _s), None)
                if _nh is not None and _nh < _e:
                    _e = _nh
                _item = "\n".join(_lines[_s:_e]).strip()
                _k = _kof(_item)
                _seen50 += 1
                if _k > _worst50[0]:
                    _worst50 = (_k, _lines[_s][:22])
        if not _seen50:
            say(None, "50 单条 token", skip="这些文件里没有 `N. ` 条目")
        else:
            say(_worst50[0] <= _item_k, "50 单条 token",
                "扫 %d 条，最大 %.1fk ≤ %.1fk（%s）" % (_seen50, _worst50[0], _item_k, _worst50[1])
                if _worst50[0] <= _item_k else
                "最大条目 %.1fk **超 %.1fk**：%s —— 跳读一条读不完，拆开写"
                % (_worst50[0], _item_k, _worst50[1]))

    # 51 常量一致（2026-11-29）：**数字随项目变，所以它们进声明；检查器只认形状**。
    # 形状 = 「某个数在 N 份文档里出现，必须都等于声明值」。
    # 数据 = anchor.json 的 constants：[{name, value, scale?, require_min, docs:[[file, regex], …]}]
    # 起源：同一个阈值散在 4 处，今天把摘要 10k→15k 时速查漏改，而检查器已按 15k 判 —— 全绿但口径分叉。
    _consts = cfg.get("constants") or []
    if not _consts:
        say(None, "51 常量一致", skip="anchor.json 里没有 constants（新项目可不声明）")
    else:
        _bad51, _hit51, _names51 = [], 0, []
        for _c in _consts:
            _name51 = str(_c.get("name") or "?")
            _val51 = _c.get("value")
            _scale51 = int(_c.get("scale") or 0)
            _want51 = int(_val51) // _scale51 if _scale51 else int(_val51)
            _need51 = int(_c.get("require_min") or 1)
            _n51 = 0
            for _pair in (_c.get("docs") or []):
                try:
                    _file51, _rx51 = _pair[0], _pair[1]
                except Exception:
                    continue
                _p51 = _file51 if os.path.isabs(_file51) else os.path.join(root, _file51)
                if not os.path.exists(_p51):
                    continue
                for _m51 in re.finditer(_rx51, read(_p51)):
                    _n51 += 1
                    _got51 = _m51.group(1) if _m51.groups() else _m51.group(0)
                    try:
                        if int(_got51) != _want51:
                            _bad51.append("%s:%s 写 %s（应 %d）" % (_file51, _name51, _got51, _want51))
                    except Exception:
                        _bad51.append("%s:%s 抓不到数字" % (_file51, _name51))
            _hit51 += _n51
            _names51.append("%s=%s(%d 处)" % (_name51, _val51, _n51))
            if _n51 < _need51:
                # 守卫失效：正则漂了/文案改了 → 这条检查会**静默变松**，比红更危险
                _bad51.append("%s 只命中 %d 处（要求 ≥%d）：正则漂了？" % (_name51, _n51, _need51))
        say(not _bad51, "51 常量一致",
            "%d 个常量 / %d 处命中，全等于声明（%s）"
            % (len(_consts), _hit51, " ".join(_names51)) if not _bad51 else
            "；".join(_bad51[:6]))

    # 52 文档节密度（2026-11-29 从 doccheck 2 类上移）
    # 起因：交接单从「限总行数」改成「按节查」——**按节查的文档，单节太长等于整节被跳过**。
    # 判据通用：「每份按节查的文档，任一二级节 ≤ N 行、节数 ≤ M」。
    # 数字与文档清单都进声明：section_budget + read_modes.section（后者本来就在 anchor.json 里）。
    _sb = cfg.get("section_budget") or {}
    _sec_docs = ((cfg.get("read_modes") or {}).get("section") or [])
    if not _sec_docs or not _sb:
        say(None, "52 文档节密度", skip="没声明 read_modes.section 或 section_budget")
    else:
        _maxl = int(_sb.get("max_lines") or 120)
        _maxn = int(_sb.get("max_sections") or 15)
        _bad52, _detail52 = [], []
        for _f in _sec_docs:
            _p = _f if os.path.isabs(_f) else os.path.join(root, _f)
            if not os.path.exists(_p):
                continue
            _ls = read(_p).splitlines()
            _hs = [(_i, _l[3:].strip()) for _i, _l in enumerate(_ls) if _l.startswith("## ")]
            _sz = []
            for _k, (_i2, _nm) in enumerate(_hs):
                _e = _hs[_k + 1][0] if _k + 1 < len(_hs) else len(_ls)
                if not _nm.startswith("目录"):        # 目录节不计（它本身是索引）
                    _sz.append((_nm, _e - _i2))
            _over = [(n, c) for n, c in _sz if c > _maxl]
            if _over:
                _bad52.append("%s 有 %d 节超 %d 行：%s"
                              % (os.path.basename(_f), len(_over), _maxl,
                                 "；".join("%s %d 行" % (n[:16], c) for n, c in _over[:3])))
            if len(_sz) > _maxn:
                _bad52.append("%s 有 %d 个二级节（上限 %d）：一节一个主题，别堆"
                              % (os.path.basename(_f), len(_sz), _maxn))
            _detail52.append("%s %d 节/最大 %d 行"
                             % (os.path.basename(_f), len(_sz), max((c for _, c in _sz), default=0)))
        if not _detail52:
            say(None, "52 文档节密度", skip="声明的按节文档都不在盘上")
        else:
            say(not _bad52, "52 文档节密度",
                "%s（各节 ≤%d 行 / ≤%d 节）" % ("；".join(_detail52), _maxl, _maxn)
                if not _bad52 else "；".join(_bad52[:4]))

    # 53 体检件数声明（2026-11-29 新增）
    # 起因：体检从 9 加到 11，十处文档还在写 9，**没有任何闸在管这个数**（19 类只核归档条数）。
    _cj = os.path.join(root, "checks.json")
    if not os.path.exists(_cj):
        say(None, "53 体检件数声明", skip="没有 checks.json")
    else:
        try:
            _n53 = len(json.loads(read(_cj))["items"])
        except Exception:
            say(False, "53 体检件数声明", "checks.json 解析不了，数不出件数")
            _n53 = None
        if _n53 is not None:
            # 只看活文档：变更表与 archive 里的旧数是历史，不是声明
            _docs53 = (cfg.get("count_claim_docs") or
                       ["摘要", "陪看-速查.md", "交接-锚线.md", "压缩摘要-模板.md",
                        "文件地图.md", "锚-架构与对比.md", "锚-架构与对比.md"])
            _hits53 = []
            for _d in _docs53:
                _p = _d if os.path.isabs(_d) else os.path.join(root, _d)
                if not os.path.isfile(_p):
                    continue
                for _i, _l in enumerate(read(_p).splitlines(), 1):
                    for _m in re.finditer(r"check\.py[^\n]{0,30}?(\d+)\s*件", _l):
                        _hits53.append((os.path.basename(_p), _i, int(_m.group(1))))
            if not _hits53:
                say(None, "53 体检件数声明", skip="活文档里没有「check.py N 件」这类声明")
            else:
                _bad53 = [(f, i, v) for (f, i, v) in _hits53 if v != _n53]
                say(not _bad53, "53 体检件数声明",
                    "%d 处声明全 = %d 件" % (len(_hits53), _n53)
                    if not _bad53 else
                    "写错 %d 处：%s（实测 %d 件）"
                    % (len(_bad53), " ".join("%s:L%d 写 %d" % x for x in _bad53[:5]), _n53))

    # 54 待办须带判据（2026-11-29）
    # 起因：用户指着 §3 里「11-26 清掉三条」问「怎么还在」—— 那条是**完成记录**，不是待办。
    # 不加「禁词」式的文字闸（误伤且可绕过），改验**结构**：每条待办要么写了「判据」，
    # 要么带〔到期 YYYY-MM-DD〕。没有可验之话的条目，本来就不该躺在待办里。
    _sm54 = (cfg.get("files") or {}).get("summary")
    if not has(_sm54):
        # [退役 2026-12-02] 54 待办须带判据 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
        say(None, "54 待办须带判据", skip="配置里没有 files.summary")
    else:
        _t54 = read(rp(_sm54))
        _m54 = re.search(r"^## 3\. 待办.*?(?=^## 4\.)", _t54, re.S | re.M)
        if not _m54:
            # [退役 2026-12-02] 54 待办须带判据 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
            say(None, "54 待办须带判据", skip="没有 §3 待办段")
        else:
            _items54 = [l for l in _m54.group(0).splitlines() if re.match(r"^\d+\. ", l)]
            if not _items54:
                # [退役 2026-12-02] 54 待办须带判据 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
                say(None, "54 待办须带判据", skip="§3 里没有编号条目")
            else:
                _bad54 = []
                for _l in _items54:
                    if "判据" in _l or re.search(r"〔[^〕]*到期[^〕]*〕", _l):
                        continue
                    _bad54.append(_l.strip()[:38])
                # [退役 2026-12-02] 54 待办须带判据 —— 不再判，下次大改时整段删（理由见 RETIRED 字典）
                say(not _bad54, "54 待办须带判据",
                    "%d 条待办都带判据或到期日" % len(_items54)
                    if not _bad54 else
                    "%d 条没判据（要么补一句可验的，要么它该搬走）：%s"
                    % (len(_bad54), " ／ ".join(_bad54[:3])))

    # 64 正文不重复（2026-12-03 立）
    # 由来：同一天里「三成 / 不照抄」写在 3 个文件、兼容表差点写两处、版本号与「23%」各写两遍 ——
    # 全都属于「同一事实写两处」，而**没有任何闸看它**。判据：**两处必漂，漂了没人知道。**
    import glob as _glob64
    _md64 = []
    for _f in sorted(_glob64.glob(os.path.join(root, "*.md"))):
        _md64.append(_f)
    _pk64 = os.path.join(root, "plugins", "anchor-kit")
    for _f in sorted(_glob64.glob(os.path.join(_pk64, "**", "*.md"), recursive=True)):
        _md64.append(_f)
    _paras64 = []      # (归一化文本, 文件, 行号, 原文前 40 字)
    for _f in _md64:
        try:
            _lines = io.open(_f, encoding="utf-8", errors="replace").read().split("\n")
        except Exception:
            continue
        _buf, _start = [], 0
        for _i, _ln in enumerate(_lines + [""], 1):
            _s = _ln.strip()
            _is_prose = bool(_s) and not _s.startswith(("#", "|", "```", "-", "*", ">", "1.", "2.", "3."))
            if _is_prose:
                if not _buf:
                    _start = _i
                _buf.append(_s)
            else:
                # 2026-12-03 修：原来要求 `len(_buf) >= 2`（至少两行），
                # 于是**一行写满 100 字的长段会被漏掉**（实测变异测试因此没抓到）。
                # 判据改成按**归一化后的字数**，与行数无关。
                if len("".join(_buf)) >= 80:
                    _txt = "".join(_buf)
                    _norm = re.sub(r"\s+", "", _txt)
                    if len(_norm) >= 80:
                        _paras64.append((_norm, os.path.relpath(_f, root), _start, _txt[:40]))
                _buf = []
    _dup64 = []
    _seen64 = {}
    for _norm, _rel, _ln, _head in _paras64:
        _seen64.setdefault(_norm, []).append((_rel, _ln))
    for _k, _v in _seen64.items():
        if len(_v) > 1:
            _dup64.append((_v[0][0], _v[0][1], _v[1][0], _v[1][1], _k[:34]))
    # 近似重复：前 24 字同桶，桶内再比（避免全量 O(n^2)）
    import difflib as _dl
    _buck = {}
    for _norm, _rel, _ln, _head in _paras64:
        _buck.setdefault(_norm[:24], []).append((_norm, _rel, _ln))
    for _b, _items in _buck.items():
        if len(_items) < 2 or len(_items) > 12:
            continue
        for _x in range(len(_items)):
            for _y in range(_x + 1, len(_items)):
                _a, _fa, _la = _items[_x]
                _bb, _fb, _lb = _items[_y]
                if _a == _bb:
                    continue          # 精确重复已在上面记过
                if _dl.SequenceMatcher(None, _a, _bb).ratio() >= 0.92:
                    _dup64.append((_fa, _la, _fb, _lb, _a[:34]))
    say(not _dup64, "64 正文不重复",
        ("%d 段散文（≥80 字）互不重复" % len(_paras64)) if not _dup64 else
        "疑似重复 %d 处（**同一事实只留一处**）：%s"
        % (len(_dup64), "；".join("%s:%d ≈ %s:%d（%s…）" % d for d in _dup64[:2])))

    # 55 计数声明一致（2026-11-29）：把**最常见的一类判据**抽成声明。
    # 为什么：75 项闸里 **44% 是「数一个数、跟现算比」**（坑数 / 体检件数 / 片账行数 / 族谱行数…），
    # 但每一处都各写各的正则与扫描面 —— 形态明明一样。抽成声明后，加一条计数闸 = 加一条数据。
    # 声明一条 = {name, file, pattern, target:{file, section, count, offset}}：
    #   从 `file` 里按 `pattern` 抓数（第 1 组），必须等于 `target.file` 的 `section` 里
    #   按 `count` 方式数出的条目数（+ offset）。
    # **只做试点一条**（坑数）：先证明模式跑得通，再谈把 33 项计数闸迁过来 —— 迁移是另一件事。
    _cc55 = cfg.get("count_claims") or []
    if not _cc55:
        say(None, "55 计数声明一致", skip="配置里没有 count_claims")
    else:
        _bad55, _seen55 = [], 0
        for _c in _cc55:
            _nm = _c.get("name") or "?"
            _sf = str(_c.get("file") or "")
            _sf = ((cfg.get("files") or {}).get(_sf[1:]) or "") if _sf.startswith("$") else _sf
            _tgt = _c.get("target") or {}
            _tf = str(_tgt.get("file") or "")
            _tf = ((cfg.get("files") or {}).get(_tf[1:]) or "") if _tf.startswith("$") else _tf
            if not (_sf and _tf and os.path.exists(os.path.join(root, _sf))
                    and os.path.exists(os.path.join(root, _tf))):
                _bad55.append("%s：文件缺（%s / %s）" % (_nm, _sf, _tf))
                continue
            _m55 = re.search(_c.get("pattern") or r"(\d+)", read(os.path.join(root, _sf)))
            if not _m55:
                _bad55.append("%s：%s 里没找到写法" % (_nm, _sf))
                continue
            _want = int(_m55.group(1))
            _tt = read(os.path.join(root, _tf))
            _sec = str(_tgt.get("section") or "")
            if _sec:
                # 2026-11-29：**不能用 str.split**——`"## 5."` 作为纯字符串，在 `### 5.1` 里
                # 也出现（从第 2 个字符起），split 一开就把段切碎，实测只数到 1 条。
                # 换成行首正则 + 截到下一个二级标题。
                _m55s = re.search(r"(?m)^" + re.escape(_sec) + r".*?(?=^## )", _tt, re.S)
                _tt = _m55s.group(0) if _m55s else ""
            _how = _tgt.get("count") or "numbered_items"
            if _how == "numbered_items":
                _got = len(re.findall(r"(?m)^\d+\. ", _tt))
            elif _how == "dash_items":
                _got = len(re.findall(r"(?m)^- ", _tt))
            elif _how == "table_rows":
                _got = max(0, len(re.findall(r"(?m)^\|", _tt)) - 2)
            else:
                _got = -1
            _got += int(_tgt.get("offset") or 0)
            _seen55 += 1
            if _got != _want:
                _bad55.append("%s：%s 写 %d，现算 %d" % (_nm, _sf, _want, _got))
        say(not _bad55, "55 计数声明一致",
            "%d 条计数声明全等于现算" % _seen55 if not _bad55
            else "%d 条不符：%s" % (len(_bad55), "；".join(_bad55[:3])))

    # 56 速查日更留凭据（2026-11-30 加，**警告先行**）
    # 由来：交接单 §1 的「速查日更：改了 N 处 / 无需改」从 11-22 就写进了收工清单，
    # 但**没有任何闸看它** —— 实测 11-28 起 344 条变更行里，动过速查的会话一次都没留痕
    # （文档线 170 条 0 条）。规矩没被执行不是人不听话，是它从来没进过任何检查。
    # 判据：速查当天有改动（mtime）→ 当天变更行里必须出现「速查日更」。
    # 警告期：`quickref_gate.warn_until` 之前只打 ⚠（仍算 PASS），到点才判红 ——
    # 新闸直接上线会挡住别人收工；`ANCHOR_QR_ENFORCE=1` 可提前强制（破坏性测试用）。
    _qg = cfg.get("quickref_gate") or {}
    if not _qg.get("enable"):
        say(None, "56 速查日更留凭据", skip="配置里没有 quickref_gate.enable")
    else:
        _qr = os.path.join(root, (cfg.get("files") or {}).get("quickref") or "陪看-速查.md")
        if not os.path.exists(_qr):
            say(None, "56 速查日更留凭据", skip="没有速查文件")
        else:
            _d56 = time.strftime("%m-%d")
            _abs56 = time.strftime("%Y-%m-%d")
            _touched = time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(_qr))) == _abs56
            _rows56 = []
            try:
                import chgdb as _c56
                _rows56 = _c56.load_rows(root) or []
            except Exception:
                _rows56 = []
            _kw56 = str(_qg.get("evidence_keyword") or "速查日更")
            _b56 = [x.get("body") or "" for x in _rows56 if (x.get("date") or "") == _d56]
            _has56 = any(_kw56 in b for b in _b56)
            _warn_until = str(_qg.get("warn_until") or "9999-12-31")
            _enforce = _abs56 >= _warn_until or os.environ.get("ANCHOR_QR_ENFORCE") == "1"
            if not _touched:
                say(True, "56 速查日更留凭据", "今天没动速查，无需凭据")
            elif _has56:
                say(True, "56 速查日更留凭据", "动过速查，变更行里有凭据")
            elif _enforce:
                say(False, "56 速查日更留凭据",
                    "今天动过 `%s` 却没留「%s：改了 N 处 / 无需改」"
                    % (os.path.basename(_qr), _kw56))
            else:
                say(True, "56 速查日更留凭据",
                    "⚠ 今天动过速查却没留凭据（警告期到 %s，之后判红）" % _warn_until)

    # 57 记忆只追加（2026-11-30 加，聊天类会话的第二件，见 `锚-架构与对比.md` §九）
    # 由来：聊天类没有产物可挂，压完就断；`MEMORY-<代号>.md`「只追加」是**承诺**——
    # 删一行再补一行，肉眼看不出、行数也可能不变。所以用指纹（行数 + 前 N 行 sha256）
    # 把它变成可判：**新内容的前 N 行必须等于签名时那 N 行**，只有真追加才做得到。
    # 逻辑不在这儿重写一份（`memory.py` 是唯一实现；bin 副本里没有它时 SKIP，不许假绿）。
    _mg = cfg.get("memory") or {}
    if not _mg.get("enable"):
        say(None, "57 记忆只追加", skip="配置里没有 memory.enable")
    else:
        try:
            import memory as _m57
        except Exception as _e57:
            _m57 = None
            say(None, "57 记忆只追加",
                skip="导不进 memory.py（%s：这份副本旁边没有它）" % type(_e57).__name__)
        if _m57 is not None:
            import glob as _g57
            _pat57 = os.path.join(root, str(_mg.get("glob") or "MEMORY-*.md"))
            _f57 = sorted(p for p in _g57.glob(_pat57)
                          if os.path.isfile(p) and not p.endswith("-索引.md"))
            _s57 = sorted(_g57.glob(_pat57 + ".sig"))
            if not _f57 and not _s57:
                say(None, "57 记忆只追加", skip="根目录没有 MEMORY-*.md（项目类不需要这个）")
            else:
                _bad57 = []
                for _p57 in _f57:
                    _ok57, _why57 = _m57.check_one(_p57)
                    if not _ok57:
                        _bad57.append("%s：%s" % (os.path.basename(_p57), _why57))
                    # 第三件（关键词索引）也要有闸：派生件一律生成，生成物一旧就是假绿。
                    # 判据：索引文件存在 ⇒ 必须等于「拿当前 MEMORY 重新生成的那份」。
                    _ip57 = _m57.index_path_of(_p57)
                    if os.path.exists(_ip57):
                        try:
                            if (read(_ip57).strip()
                                    != _m57.render_index(_p57).strip()):
                                _bad57.append("%s：索引与日志不一致（跑 python memory.py index %s）"
                                              % (os.path.basename(_ip57),
                                                 os.path.basename(_p57)))
                        except Exception as _e57i:
                            _bad57.append("%s：索引比对失败（%s）"
                                          % (os.path.basename(_ip57), type(_e57i).__name__))
                for _s57 in _s57:
                    if not os.path.exists(_s57[:-4]):
                        _bad57.append("%s：正文没了（只剩指纹）"
                                      % os.path.basename(_s57[:-4]))
                say(not _bad57, "57 记忆只追加",
                    "%d 个文件都还是追加（没被改写）" % len(_f57) if not _bad57
                    else "；".join(_bad57[:3]))

    # 58 变更表该滚才滚（2026-11-30 加）
    # 由来：这天变更表被从 27 条滚到 9 条，**没超上限却滚了**；更糟的是事后查不出
    # 是谁、用什么参数滚的（归档块只写「留 N 条」）。两步修：
    #   ① `rollchangelog` 现在把**滚动前**的状态写成一行凭据：
    #      `<!-- roll 日期 时间 原 N 条 / M 字 → 留 K 条｜滚出 R 条｜keep a · cap b · limit c · 超限 是否 · who X -->`
    #   ② 本闸拿这几个数**重算**一遍超限条件：不超限却滚了、或声明与重算不符 → 红。
    # 边界：闸只重算声明里的数，**不猜动机**；声明本身可不可信靠 git（谁写的一查就知道）。
    _rg = cfg.get("roll_gate") or {}
    if not _rg.get("enable"):
        say(None, "58 变更表该滚才滚", skip="配置里没有 roll_gate.enable")
    else:
        _f58 = []
        for _k58, _d58 in (("changelog", "会话-变更.md"),
                           ("changelog_archive", "archive/会话-变更-归档.md")):
            _p58 = os.path.join(root, str((cfg.get("files") or {}).get(_k58)
                                          or _rg.get(_k58) or _d58))
            if os.path.exists(_p58):
                _f58.append(_p58)
        if not _f58:
            say(None, "58 变更表该滚才滚", skip="变更表与归档都不在盘上")
        else:
            _txt58 = "\n".join(read(p) for p in _f58)
            _today58 = time.strftime("%Y-%m-%d")
            _RE58 = re.compile(
                r"<!--\s*roll\s+(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}\s+"
                r"原\s*(\d+)\s*条\s*/\s*(\d+)\s*字\s*→\s*留\s*(\d+)\s*条｜"
                r"滚出\s*(\d+)\s*条｜keep\s*(\d+)\s*·\s*cap\s*(\d+)\s*·\s*limit\s*(\d+)"
                r"\s*·\s*超限\s*(是|否)(?:\s*·\s*who\s*(\S+))?\s*-->")
            _rows58 = [m for m in _RE58.finditer(_txt58) if m.group(1) == _today58]
            _blk58 = len(re.findall(r"## 滚动归档（" + re.escape(_today58), _txt58))
            if not _rows58:
                _since58 = str(_rg.get("since") or _today58)
                if _blk58 and _today58 > _since58:
                    say(False, "58 变更表该滚才滚",
                        "今天滚过 %d 次却没留凭据（就是那条 `<!-- roll … -->`）" % _blk58)
                elif _blk58:
                    say(True, "58 变更表该滚才滚",
                        "⚠ 今天有 %d 个滚动块但没凭据（闸上线前的历史，不可判）" % _blk58)
                else:
                    say(True, "58 变更表该滚才滚", "今天没有滚动")
            else:
                _bad58 = []
                _warn58 = []
                _kc58 = int(_rg.get("keep") or 0)
                _enf58 = (_today58 >= str(_rg.get("keep_enforce_from") or "9999-12-31")
                          or os.environ.get("ANCHOR_ROLL_ENFORCE") == "1")
                for _m58 in _rows58:
                    _g58 = _m58.groups()
                    _on, _ol, _rn, _kp, _lim = (int(_g58[i]) for i in (1, 2, 4, 5, 7))
                    _over = (_on > _kp) or (_ol > _lim)
                    if _rn > 0 and not _over:
                        _bad58.append("滚了 %d 条但滚动前没超限（原 %d 条 / %d 字 · keep %d · limit %d）"
                                      % (_rn, _on, _ol, _kp, _lim))
                    elif (_g58[8] == "是") != _over:
                        _bad58.append("声明「超限 %s」与重算不符（原 %d 条 / %d 字 · keep %d · limit %d）"
                                      % (_g58[8], _on, _ol, _kp, _lim))
                    # keep 偏离约定（2026-11-30 现查到的真实事故）：学习鱼-2 用 `--keep 8` 滚了
                    # 共享账本，一次就替全队删掉 3 条历史。上一条「没超限却滚了」抓不到它 ——
                    # 因为按它自己的 keep 8 算，11 条确实"超限"。所以必须拿**约定的 keep** 比。
                    if _kc58 and _kp != _kc58:
                        _msg58 = ("keep 用了 %d，约定 %d（who %s）—— 共享账本上写低 keep = 替全队删历史"
                                  % (_kp, _kc58, (_g58[9] if len(_g58) > 9 and _g58[9] else "?")))
                        (_bad58 if _enf58 else _warn58).append(_msg58)
                say(not _bad58, "58 变更表该滚才滚",
                    ("今天 %d 次滚动都超限过（重算一致）" % len(_rows58) if not _bad58
                     else "；".join(_bad58[:2]))
                    + ("；⚠ " + "；".join(_warn58[:2]) if _warn58 else ""))

    # 59 别名表可用（2026-11-30 加）
    # 由来：做「不上向量的检索优化」时加了 `别名.json`（主名→别名/旧名/ASR 变体），
    # 但一张没人管的表必然腐：别名在语料里消失、两个组抢同一个别名。
    # 逻辑在 `find2.check_alias()`（不重写一份），本闸只判它返回的问题列表。
    _ag = cfg.get("alias_gate") or {}
    if not _ag.get("enable"):
        say(None, "59 别名表可用", skip="配置里没有 alias_gate.enable")
    else:
        try:
            import find2 as _f59
        except Exception as _e59:
            _f59 = None
            say(None, "59 别名表可用",
                skip="导不进 find2.py（%s：这份副本旁边没有它）" % type(_e59).__name__)
        if _f59 is not None:
            try:
                # 2026-12-02：按**语料指纹**缓存（实测 2.51 秒，扫 578 个文件）。
                # 指纹只取 stat（路径+mtime_ns+size），不读内容；语料一变就重算。
                _fp59 = hashlib.md5()
                for _dp59, _dn59, _fn59 in os.walk(root):
                    if any(_x in _dp59 for _x in NOISE):
                        continue
                    for _f59n in sorted(_fn59):
                        if _f59n.endswith((".md", ".py", ".js", ".json", ".yml", ".txt")):
                            _p59 = os.path.join(_dp59, _f59n)
                            try:
                                _s59 = os.stat(_p59)
                                _fp59.update(("%s|%d|%d" % (_p59, _s59.st_mtime_ns, _s59.st_size)).encode())
                            except Exception:
                                pass
                _sig59 = _fp59.hexdigest()
                _c59p = os.path.join(root, ".tmp", "alias-check.json")
                _hit59 = None
                try:
                    _j59 = json.load(io.open(_c59p, encoding="utf-8"))
                    if _j59.get("sig") == _sig59:
                        _hit59 = _j59
                except Exception:
                    _hit59 = None
                if _hit59:
                    _ng59, _nt59, _nf59, _bad59 = (_hit59["g"], _hit59["t"], _hit59["f"], _hit59["bad"])
                    _note59 = "（语料未变，用指纹缓存）"
                else:
                    _note59 = ""
                    _ng59, _nt59, _nf59, _bad59 = _f59.check_alias(root)
                    try:
                        os.makedirs(os.path.join(root, ".tmp"), exist_ok=True)
                        io.open(_c59p, "w", encoding="utf-8", newline="\n").write(
                            json.dumps({"sig": _sig59, "g": _ng59, "t": _nt59, "f": _nf59,
                                        "bad": _bad59}, ensure_ascii=False))
                    except Exception:
                        pass
            except Exception as _e59b:
                _ng59, _nt59, _nf59, _bad59 = 0, 0, 0, ["体检崩了：%s" % type(_e59b).__name__]
            if _ng59 == 0:
                say(None, "59 别名表可用", skip="没有 别名.json（新项目正常）")
            else:
                say(not _bad59, "59 别名表可用",
                    ("%d 组 / %d 词，在 %d 个文件里都能找到" % (_ng59, _nt59, _nf59)) + _note59
                    if not _bad59 else "；".join(_bad59[:2]))

    # 60 权威范围头注（2026-12-01 加）
    # 由来：缺点 ⑦「没有权威性索引」—— 同一口径散在几份文档里，grep 给几条命中，却不告诉该信谁。
    # 做法：入口页指向的文档，开头必须有一行 `> **权威范围**：本页管 X；Y 在 Z；冲突信哪份`。
    # 白名单**现读**入口页 §11「剩下的去哪查」里的 `.md` 链接 + 入口页自己 —— **不写死名字**：
    # 名单会变（今天从 5 份加到 13 份），判据不变（被入口页指向的，就是别人会信的那份）。
    # 判据必须是**行首标记**，不能是「文件里出现过这四个字」——2026-12-01 我按「出现过」统计得 16 份，
    # 实际只有 13 份：另外 3 份是变更行 / 交接卡里**提到了**这四个字（错:机检 的变种）。
    _cg = cfg.get("cover_gate") or {}
    _entry_c = _cg.get("entry", "陪看-速查.md")
    _ep_c = os.path.join(root, _entry_c)
    if not os.path.exists(_ep_c):
        say(None, "60 权威范围头注", skip="没有入口页 %s（本项目不靠入口页索引）" % _entry_c)
    else:
        _et_c = read(_ep_c)
        _at_c = _et_c.find(_cg.get("section", "## 11."))
        _body_c = _et_c[_at_c:] if _at_c >= 0 else ""
        _cut_c = _body_c.find("\n## ", 1)
        if _cut_c > 0:
            _body_c = _body_c[:_cut_c]
        _links_c = []
        for _m_c in re.finditer(r"\]\(([^)\s#]+\.md)", _body_c):
            if _m_c.group(1) not in _links_c:
                _links_c.append(_m_c.group(1))
        _mark_c = _cg.get("marker", "> **权威范围**")
        _miss_c = []
        for _d_c in [_entry_c] + _links_c:
            _p_c = os.path.join(root, _d_c)
            if not os.path.exists(_p_c):
                continue
            _h_c = read(_p_c).split("\n")[:_cg.get("scan_lines", 20)]
            if not any(_l_c.startswith(_mark_c) for _l_c in _h_c):
                _miss_c.append(_d_c)
        say(not _miss_c, "60 权威范围头注",
            ("%d 份入口文档行首都有「权威范围」（白名单现读 %s，%d 条链接）"
             % (len(_links_c) + 1, _cg.get("section", "## 11."), len(_links_c)))
            if not _miss_c
            else "缺头注 %d 份：%s" % (len(_miss_c), "、".join(_miss_c[:5])))

    # 61 发布副本可解析（2026-12-02）：`genbin` 曾给**所有**文件加 3 行 `#` 注释头 ——
    # 对 `.py` 是注释，对 `.json` **直接破坏格式**：`bin/anchor-skeleton.json` 从此解析不出，
    # `shape.py` 合并骨架失败却不报错（退回内联 12 段），新项目**只带走 35 段里的 12 段**，
    # 而 `genbin --check` 比的是「头+正文」，两边一致 → **一直绿**。
    # 判据：**副本的变形必须按文件类型成立** —— 注释头只适用于代码文件。
    _bin61 = os.path.join(root, "plugins", "anchor-kit", "bin")
    _fb61 = [x for x in (cfg.get("bin_files") or [])
             if isinstance(x, (list, tuple)) and len(x) == 2]
    if not _fb61:
        say(None, "61 发布副本可解析", skip="配置里没有 bin_files（本项目不发布插件）")
    elif not os.path.isdir(_bin61):
        say(None, "61 发布副本可解析", skip="没有 plugins/anchor-kit/bin/（未打包状态）")
    else:
        _bad61, _chk61 = [], 0
        for _src61, _dst61 in _fb61:
            _p61 = os.path.join(_bin61, str(_dst61))
            if not os.path.exists(_p61):
                continue      # 「缺失」归 `genbin --check` 管；这里只管「在、但坏」
            _chk61 += 1
            try:
                if str(_dst61).endswith(".json"):
                    json.load(io.open(_p61, encoding="utf-8-sig"))
                elif str(_dst61).endswith(".py"):
                    compile(io.open(_p61, encoding="utf-8").read(), str(_dst61), "exec")
            except Exception as _e61:
                _bad61.append("%s（%s）" % (_dst61, type(_e61).__name__))
        say(not _bad61, "61 发布副本可解析",
            ("%d 份副本按类型都能解析（json 可载入 / py 可编译）" % _chk61)
            if not _bad61 else "坏 %d 份：%s" % (len(_bad61), "、".join(_bad61[:3])))

    # 62 插件声明自洽（2026-12-02 立，代价是**一次重启**）：给 v0.3.5 加工具时，我把
    # `cordis.patch.yml` 里那两个新键缩进写成 10 空格（其余键 8）→ YAML 解析失败 →
    # **整个 bundle 被丢**，连 `anchor_brief` 都没了，而**没有任何日志**（只能靠「工具凭空消失」发现）。
    # 判据：声明三件必须自洽 —— 版本一致 · `config:` 下的键**缩进一致** · 每个开关在 index.js 里真有。
    _pk = os.path.join(root, "plugins", "anchor-kit")
    if not os.path.isdir(_pk):
        say(None, "62 插件声明自洽", skip="没有 plugins/anchor-kit/（本项目不发布插件）")
    else:
        _bad62, _note62 = [], []
        _ver = {}
        for _f in ("package.json", "dsh.plugin.json"):
            try:
                _d = json.load(io.open(os.path.join(_pk, _f), encoding="utf-8-sig"))
                _ver[_f] = str(_d.get("version") or "")
            except Exception as _e:
                _bad62.append("%s 解析失败（%s）" % (_f, type(_e).__name__))
        if len(set(v for v in _ver.values() if v)) > 1:
            _bad62.append("版本不一致：%s" % _ver)
        # 2026-12-03：**项目里的 bin 是哪个版本**。缺这条，「闸变了」和「记录坏了」永远分不清。
        # 只报、不自动升级 —— 自动升级闸是禁区（闸一变，昨天的绿就失去意义）。
        _ckv = str(cfg.get("kit_version") or "").strip()
        _pver = str(_ver.get("package.json") or "").strip()
        if not _ckv:
            _bad62.append("anchor.json 缺 kit_version（项目 bin 版本不可查 → 跑 "
                          "`python plugins/anchor-kit/genbin.py`）")
        elif _pver and _ckv != _pver:
            _bad62.append("项目 bin 落后：anchor.json kit_version=%s ≠ 插件 %s"
                          "（跑 `python plugins/anchor-kit/genbin.py`，**别手改**）" % (_ckv, _pver))
        # 2026-12-03 加：**定义了没挂 = 静默失效**。
        # 实撞：`registerSyncBins` 写完了但 apply 里没调用，`node --check` 和加载冒烟都绿，
        # 日志里连失败都看不到 —— 工具凭空不存在。
        _idx62 = os.path.join(_pk, "index.js")
        if os.path.exists(_idx62):
            _js62 = io.open(_idx62, encoding="utf-8").read()
            _defs = set(re.findall(r"async function (register\w+)\s*\(", _js62))
            # 去注释行再找调用：`// registerX(ctx,...)` 文本还在文件里，正则照样匹配 →
            # 变异测试注释掉调用时闸仍 PASS（2026-12-03 实测踩到）。**闸没被验证过 = 没写。**
            _code62 = "\n".join(_ln for _ln in _js62.splitlines()
                                 if not _ln.strip().startswith("//"))
            _unwired = sorted(n for n in _defs
                              if not re.search(r"\b" + n + r"\(ctx\b",
                                               _code62.replace("async function " + n, "")))
            if _unwired:
                _bad62.append("定义了但 apply 里没调用：%s（工具会**静默不存在**）"
                              % " ".join(_unwired))
        # 2026-12-03：详情文档不许写死版本号 / 件数 —— 它会随每次发布变成假话。
        # 2026-12-03：**对外文档**不许写死版本号 / 件数 —— 它会随每次发布变成假话。
        # 先查 DETAIL，再查 README（README 原来就写着 `v0.3.0`，而实际早已 0.4.x）。
        for _doc62 in (os.path.join(_pk, "docs", "DETAIL.md"),
                       os.path.join(_pk, "README.md")):
            if not os.path.exists(_doc62):
                continue
            _dt = io.open(_doc62, encoding="utf-8", errors="replace").read()
            _hits62 = []
            if re.search(r"\bv\d+\.\d+", _dt):
                _hits62.append("版本号")
            if re.search(r"[一二三四五六七八九十\d]+\s*件合一", _dt):
                _hits62.append("件数")
            if _hits62:
                _bad62.append("%s 写死了 %s —— 每次发布都会变成假话"
                              "（版本看 dsh.plugin.json / 页面，数量现读）"
                              % (os.path.relpath(_doc62, _pk), "、".join(_hits62)))
        # 2026-12-03 补：**对外可见的不止两篇文档** —— manifest 里的 `description` 是插件页第一眼那句。
        # 实撞：package.json 还写着「三件合一」，而锚早不是三件。**这句写死件数，与 README 写死版本同罪。**
        for _mf62 in ("package.json", "dsh.plugin.json"):
            _mp = os.path.join(_pk, _mf62)
            if not os.path.exists(_mp):
                continue
            try:
                _md62 = json.load(io.open(_mp, encoding="utf-8-sig"))
            except Exception:
                continue
            _ds62 = str(_md62.get("description") or "")
            _hd62 = []
            if re.search(r"\bv\d+\.\d+", _ds62):
                _hd62.append("版本号")
            if re.search(r"[一二三四五六七八九十\d]+\s*件合一", _ds62):
                _hd62.append("件数")
            if _hd62:
                _bad62.append("%s 的 description 写死了 %s —— 插件页第一眼那句会变成假话"
                              % (_mf62, "、".join(_hd62)))

        _cfg_ind62 = [None]
        # YAML 结构：`config:` 之后的所有子键必须同一缩进（拿不到 PyYAML，就查这条最容易错的结构）
        _yml = os.path.join(_pk, "cordis.patch.yml")
        if os.path.exists(_yml):
            _cl = io.open(_yml, encoding="utf-8").read().splitlines()
            _base = None
            for _l in _cl:
                if not _l.strip() or _l.lstrip().startswith("#"):
                    continue
                if _l.strip() == "config:":
                    _base = len(_l) - len(_l.lstrip())
                    continue
                if _base is None:
                    continue
                _ind = len(_l) - len(_l.lstrip())
                if _ind <= _base:
                    _base = None          # config 块结束
                    continue
                if _base is not None:
                    if _cfg_ind62[0] is None:
                        _cfg_ind62[0] = _ind
                    elif _ind != _cfg_ind62[0]:
                        _bad62.append("%s 缩进 %d ≠ %d：%s"
                                      % (os.path.basename(_yml), _ind, _cfg_ind62[0], _l.strip()))
        # 每个 config 开关在 index.js 里必须真有（防「配了但代码不认」）
        _idx = os.path.join(_pk, "index.js")
        _cfg_keys = []
        if os.path.exists(_yml) and os.path.exists(_idx):
            _js = io.open(_idx, encoding="utf-8").read()
            _b2, _keys = None, []
            for _l in io.open(_yml, encoding="utf-8"):
                if _l.strip() == "config:":
                    _b2 = len(_l) - len(_l.lstrip())
                    continue
                if _b2 is None or not _l.strip():
                    continue
                _ind = len(_l) - len(_l.lstrip())
                if _ind <= _b2:
                    _b2 = None
                    continue
                _k = _l.strip().split(":")[0].strip()
                if _k:
                    _keys.append(_k)
            _miss = [k for k in _keys if ("config." + k) not in _js]
            if _miss:
                _bad62.append("index.js 里没有这些开关：%s" % "、".join(_miss))
            _cfg_keys = _keys
        # 2026-12-02 二次加：**加载冒烟**。今天那两次重启就是缺它 —— YAML 坏了（缩进 10 ≠ 8）
        # → 整个 bundle 消失、**零日志**、连 anchor_brief 都没了。判据：入口能 import 且导出 apply 是函数。
        # node 不在 PATH 就 SKIP（**不许假装过**）。
        try:
            import subprocess as _sp62
            _js62 = ("import(require('node:url').pathToFileURL(process.argv[1]).href)"
                     ".then(m=>{const k=typeof m.apply==='function';"
                     "console.log(k?'ok':'no-apply');process.exit(k?0:1)})"
                     ".catch(e=>{console.log('import-fail '+(e.code||e.name));process.exit(2)})")
            _r62 = _sp62.run(["node", "-e", _js62, _idx], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=20)
            _o62 = ((_r62.stdout or "") + (_r62.stderr or "")).strip().splitlines()
            _tail62 = _o62[-1] if _o62 else ""
            if _r62.returncode != 0:
                _bad62.append("插件入口加载失败（%s）" % (_tail62[:80] or ("exit=%d" % _r62.returncode)))
            else:
                _note62.append("加载冒烟通过")
        except FileNotFoundError:
            _note62.append("node 不在 PATH（加载冒烟跳过）")
        except Exception as _e62:
            _note62.append("加载冒烟异常（%s）" % type(_e62).__name__)

        say(not _bad62, "62 插件声明自洽",
            ("版本 %s 一致 · cordis.patch.yml 的 %d 个开关缩进一致且 index.js 都认%s"
             % (list(_ver.values())[0], len(_cfg_keys),
                ("；" + "、".join(_note62)) if _note62 else "")
             if not _bad62 else "；".join(_bad62[:3])))

    say(True, "R0 退役闸",
        "%d 项已退役（%s）—— 不是通过，是**不再守**；理由见 RETIRED 注释"
        % (len(RETIRED), "、".join(sorted(x.split()[0] for x in RETIRED))))

    # 63 族谱生成区须与盘上一致（2026-12-02）：族谱改成了「事实生成 + 判断可选」，
    # 生成区带一个**目录指纹**（只 stat 17 个目录，成本约 0）；这里比对文档里那个指纹。
    # 陈旧就红 —— 派生件必须有闸（今天的规矩）。
    _ser63 = sorted(_glob42.glob(os.path.join(root, "系列-*.md")))
    if not _ser63:
        say(None, "63 族谱=盘上", skip="没有 系列-*.md（单会话项目不需要）")
    else:
        _m63 = re.search(r"<!--\s*lineage-fp:\s*([0-9a-f]+)\s*-->", read(_ser63[0]))
        if not _m63:
            say(None, "63 族谱=盘上", skip="系列文件里没有生成区（跑 `python lineage.py --gen`）")
        else:
            try:
                import subprocess as _sp63
                _r63 = _sp63.run([sys.executable, "lineage.py", "--fp"], cwd=root,
                                 capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", timeout=30)
                _fp63 = ((_r63.stdout or "").strip().splitlines() or [""])[-1].strip()
            except Exception as _e63:
                _fp63 = ""
            say(bool(_fp63) and _fp63 == _m63.group(1), "63 族谱=盘上",
                ("生成区指纹 %s 与盘上一致" % _m63.group(1)) if _fp63 == _m63.group(1)
                else "生成区已陈旧（文档 %s / 盘上 %s）—— 跑 `python lineage.py --gen`"
                     % (_m63.group(1), _fp63 or "取不到"))

    # 收尾：**一条都不许静默消失**。没结构的检查必须报 SKIP，
    # 否则「这项没跑」和「这项通过了」在输出上一模一样——这正是锚最恨的那种假绿。
    # R1（2026-12-02 新增）：**闸名漂移守卫**。登记表没登记的名字一律算红 ——
    # 今天一共揪出 12 处（先 8 处漏 name，登记表上线又抓到第 12 处：`47 同段连写` 的收尾把详情串当名字）。
    say(not UNDECLARED, "R1 闸名未登记",
        ("%d 个闸名都在登记表里（GATES %d / 组级 %d / 退役 %d）"
         % (len(_GATE_SET) + len(_GROUP_SET) + len(_RETIRED_SET),
            len(_GATE_SET), len(_GROUP_SET), len(_RETIRED_SET)))
        if not UNDECLARED else
        "**%d 个闸名没在登记表里**：%s —— 名字漂移，先登记再 say"
        % (len(UNDECLARED), "、".join(UNDECLARED[:5])))
    for nm in EXPECTED:
        if nm not in SEEN:
            say(None, nm, skip="没有可检查的对象（缺对应结构）")


def hot_files(root, recent=80, min_sessions=2):
    """返回 (最近 recent 条里的跨会话文件, 全史的跨会话文件)。

    为什么不用「最近 24 小时」：450 条变更里 430 条**旧格式没有日期**（只有 HH:MM），
    按时间窗筛会把它们全丢掉 —— 算出来永远是「没有热文件」，而那是**假的安静**。
    改成按「最近 N 条」切，不依赖日期；两个数一起报：今天撞没撞 + 历史上哪些文件最容易撞。

    **读不到索引就返回 None**，绝不拿空列表冒充「没有」。
    """
    if not os.path.exists(os.path.join(root, "锚-变更索引.db")):
        return None
    # 账比源旧就先重建一次 —— 派生件最危险的形态是旧账长得跟新账一样。
    try:
        import chgindex
        chgindex.refresh_if_stale()
    except Exception:
        pass
    # 2026-11-29 修：这里原来还在 `io.open(p)` 读 jsonl —— `p` 在换 sqlite 时就不存在了，
    # 于是 `anchor.py brief` 一律 NameError 崩掉，而 `check.py` 全绿（brief 没有任何闸跑它）。
    # 现在走与消费者同一条读法，`load_rows()` 没库返回 None，不许拿空列表冒充「没有」。
    import chgdb
    rows = chgdb.load_rows(root)
    if rows is None:
        return None

    def group(rs):
        g = {}
        for r in rs:
            for k in r.get("kw") or []:
                if re.search(r"\.(md|py|js|json)$", k):
                    g.setdefault(k, set()).add(r.get("who") or "?")
        return g

    # 「最近 N 条」只算**改文件的**：界面改名（锚-标题索引）一进来就是 73 条，
    # 会把真正的文件编辑全挤出窗口 —— 那样②永远报 0，又是一次「假的安静」。
    edits = [r for r in rows if r.get("src") != "锚-标题索引.jsonl"]

    def top(g):
        out = [(f, sorted(s)) for f, s in g.items() if len(s) >= min_sessions]
        out.sort(key=lambda x: (-len(x[1]), x[0]))
        return out

    return top(group(edits[-recent:])), top(group(edits)), len(edits)


def brief(a):
    """开工一条命令：值班 / 热文件 / 口径漂移 / 摘要欠账。四行，各指向一个已有工具。"""
    root = os.path.abspath(a.root)

    # ① 值班：优先问 fish.py；问不到就如实说问不到
    duty = "读不到 —— 自己跑 `python fish.py status`"
    try:
        import subprocess
        import sys as _sys
        r = subprocess.run([_sys.executable, "fish.py", "status"], cwd=root,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20)
        txt = (r.stdout or b"").decode("utf-8", "replace").strip().splitlines()
        if txt:
            duty = txt[0].replace("值班：", "").strip()
    except Exception as exc:  # 沙箱可能不许开管道
        duty = "读不到（%s）—— 自己跑 `python fish.py status`" % type(exc).__name__

    # ② 热文件
    got = hot_files(root, recent=a.recent)
    if got is None:
        l2 = "读不到 —— 先跑 `python chgindex.py`"
    else:
        recent_hot, all_hot, total = got
        if all_hot:
            worst = "、".join("%s(%d 会话)" % (f, len(s)) for f, s in all_hot[:3])
            l2 = ("近 %d 条里 %d 个跨会话文件；**全史 %d 个**，最热 %s —— "
                  "**这些文件本轮禁改**（除非先 claim 或确认没人在动），要动先 `python chg.py --file <名字>`"
                  % (a.recent, len(recent_hot), len(all_hot), worst))
        else:
            l2 = "近 %d 条里没有跨会话共改的文件（索引共 %d 条）" % (a.recent, total)

    # ③ 口径漂移
    l3 = "读不到 —— 自己跑 `python debts.py`"
    try:
        import subprocess
        import sys as _sys
        r = subprocess.run([_sys.executable, "debts.py"], cwd=root,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
        lines = [x for x in (r.stdout or b"").decode("utf-8", "replace").splitlines() if x.strip()]
        # 别拿 "== debts（只读报告）==" 这种标题当结论：先挑「实测：」那一行，再挑带「漂」的
        body = [x for x in lines if not x.strip().startswith("==")]
        pick = ([x for x in body if "实测" in x] or [x for x in body if "漂" in x]
                or [x for x in body if "欠" in x] or body[:1])
        if pick:
            l3 = pick[0].strip()
    except Exception as exc:
        l3 = "读不到（%s）—— 自己跑 `python debts.py`" % type(exc).__name__

    # ④ 摘要欠账（2026-11-28 从「每日 09:00 定时任务」折进来）：宿主没开时定时器只会迟到
    # （实测 09:00 → 10:52 才投），而「开工第一条命令」必然执行。debts.py 实测 0.19 秒。
    try:
        import subprocess as _sp4
        import sys as _sys4
        _r4 = _sp4.run([_sys4.executable, os.path.join(root, "debts.py")], cwd=root,
                       stdout=_sp4.PIPE, stderr=_sp4.DEVNULL, timeout=20)
        _t4 = (_r4.stdout or b"").decode("utf-8", "replace")
        _rows4 = [x for x in _t4.splitlines() if re.match(r"^摘要-\S+\.md\s+\S+\s+\d+\s+\d+", x.strip())]
        l4 = ("%d 条（明细 python syncwatch.py；**别人的文件只贴卡，不改**）" % len(_rows4)) if _rows4 else "0 条（干净）"
    except Exception as exc:
        l4 = "读不到（%s）—— 自己跑 python debts.py" % type(exc).__name__

    print("== 锚 · 开工（%s）==" % os.path.basename(root))
    print(" ① 值班：%s" % duty)
    print(" ② 热文件：%s" % l2)
    print(" ③ 口径漂移：%s" % l3)
    print(" ④ 摘要欠账：%s" % l4)
    # ⑤ 工具索引（2026-12-02 加）：写了四次新工具、三次发现「早就存在」——
    # 判据挂在 AGENTS 里救不了我（4.8k 字符会略读），必须挂在**每次开工第一条命令**上。
    try:
        _n5 = len([f for f in os.listdir(root) if f.endswith(".py")])
        print(" ⑤ 工具索引：根目录 %d 个 .py —— **写新工具前先** `python find2.py --tools <动词>`" % _n5)
    except Exception:
        print(" ⑤ 工具索引：`python find2.py --tools <动词>`（写新工具前先查）")
    # ⑥ SKIP 名单（2026-12-02 加）：闸只教「SKIP≠PASS」，但**没人定期看这张名单** ——
    # 于是「验不到」可以躺很久（今天实测 4 项，其中 2 项因文档形状不满足前提、从来没验过）。
    try:
        _al = json.load(io.open(os.path.join(root, ".tmp", "anchor-last.json"), encoding="utf-8"))
        _sk = []
        for _x in (_al.get("skip") or []):
            # 落盘格式是 [[name, detail], …]（列表），而 `--json` 分支是 dict —— 两种都认
            if isinstance(_x, dict):
                _sk.append(str(_x.get("name", "?")))
            elif isinstance(_x, (list, tuple)) and _x:
                _sk.append(str(_x[0]))
        if _sk:
            print(" ⑥ 未验到（SKIP %d 项）：%s —— SKIP≠PASS，定期看" % (len(_sk), " · ".join(_sk[:4])))
        else:
            print(" ⑥ 未验到：0 项")
    except Exception:
        print(" ⑥ 未验到：读不到 .tmp/anchor-last.json（先跑 python anchor.py check）")
    # ⑦ 旧事召回（2026-12-03 加）：**话题相关**的那一层，之前只有压后的时间邻近召回。
    # 出现在开工这条命令里，是因为「以前遇到过但没想起来」是今天反复出现的错法。
    print(" ⑦ 旧事召回：`python logindex.py --recall`（按你最近一句抽词，全库找，**只给指针**）")
    return 0


def snap_path(root):
    return os.path.join(root, ".tmp", "filesnap.json")


def snap_load(root):
    try:
        return json.load(io.open(snap_path(root), encoding="utf-8"))
    except Exception:
        return {}


def snap_save(root, d):
    p = snap_path(root)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    io.open(tmp, "w", encoding="utf-8", newline="\n").write(
        json.dumps(d, ensure_ascii=False, indent=1))
    os.replace(tmp, p)


def guard(a):
    """文件突变守卫（①B+C 合成一个机制）。

    同一份基线 `.tmp/filesnap.json`，两个触发点：
      · 手改完立刻 `anchor.py guard <file>` —— 把「下次体检」缩到「改完那一刻」（B）
      · 体检时 `anchor.py guard --all` —— 兜住我忘了手动跑的情况（C）
    判据：行数变化 ≥max(5, 20%)，或字符变化 ≥max(300, 20%)。
    注意：它抓的是**体量突变**（吞掉整段/整行替换），抓不到「改了一个字但改错」。
    """
    root = os.path.abspath(a.root)
    if a.all:
        files = []
        try:
            cfg = expand_cfg(json.load(io.open(os.path.join(root, "anchor.json"), encoding="utf-8-sig")))
            files = cfg.get("guard_files") or []
        except Exception:
            pass
    else:
        files = a.files or []
    if not files:
        print("guard：既没给文件，anchor.json 里也没有 guard_files")
        return 2
    snap = snap_load(root)
    bad, seen = [], 0
    for f in files:
        p = os.path.join(root, f)
        if not os.path.exists(p):
            continue
        t = read(p)
        cur = {"lines": len(t.splitlines()), "chars": len(t)}
        old = snap.get(f)
        seen += 1
        if old:
            dl, dc = cur["lines"] - old.get("lines", 0), cur["chars"] - old.get("chars", 0)
            if abs(dl) >= max(5, old.get("lines", 0) * 0.2) or \
               abs(dc) >= max(300, old.get("chars", 0) * 0.2):
                bad.append("%s 行 %+d / 字符 %+d（上次 %d 行）"
                           % (f, dl, dc, old.get("lines", 0)))
        snap[f] = cur
    snap_save(root, snap)
    print("== 文件突变守卫（%d 个文件）==" % seen)
    for b in bad:
        print("  FAIL  " + b)
    if not bad:
        print("  没有超阈值的改动（阈值：行 ≥max(5, 20%%) · 字符 ≥max(300, 20%%)）")
    return 1 if bad else 0



# ---------------------------------------------------------------- 声明文件自检 / 自愈
# 槽位 → (在哪些目录里找, 认什么名字)。顺序不影响逻辑，只影响报错时的提示。
SLOTS = {
    "summary":      ("", r"^摘要-.*\.md$"),
    "toc":          ("", r"^交接-.*\.md$"),
    "map":          ("", r"^地图-.*\.md$"),
    "changelog":    ("", r"^变更-.*\.md$"),
    "archive":      (r"archive[\\/]摘要", r"^结论-归档.*\.md$"),
    "keyword_index": (r"archive[\\/]摘要", r"^结论-关键词索引.*\.md$"),
}


def _slot_candidates(root, slot):
    """某个槽位在“该在的目录”里能找到哪些文件（相对 root 的路径）。"""
    pat = SLOTS[slot]
    base = os.path.join(root, pat[0]) if pat[0] else root
    rx = re.compile(pat[1])
    out = []
    try:
        for f in sorted(os.listdir(base)):
            if rx.match(f) and os.path.isfile(os.path.join(base, f)):
                out.append(os.path.join(pat[0], f) if pat[0] else f)
    except OSError:
        pass
    return out


def declared_missing(root, cfg):
    """返回 [(槽位, 声明的路径, 提示)]；只有**声明了但盘上真没有**的才算。"""
    files = cfg.get("files") or {}
    if not isinstance(files, dict):
        return []
    out = []
    for slot, want in files.items():
        if not isinstance(want, str) or not want:
            continue
        p = want if os.path.isabs(want) else os.path.join(root, want)
        if os.path.exists(p):
            continue
        cands = _slot_candidates(root, slot) if slot in SLOTS else []
        hint = ("→ 建议改成 %s（唯一候选，可 `anchor.py fix --apply`）" % cands[0]) if len(cands) == 1 \
            else (("→ 候选 %d 个，先人工定：%s" % (len(cands), cands[:3])) if cands else "→ 盘上也没有同名的，检查是否删了")
        out.append((slot, want, hint))
    return out


def fix(a):
    """按槽位约定，把 anchor.json 里对不上的文件名改回来（默认 dry-run）。"""
    root = os.path.abspath(a.root)
    cpath = a.config or os.path.join(root, "anchor.json")
    if not os.path.exists(cpath):
        print("没有 %s，无从修（先跑 `python shape.py --new`）" % cpath)
        return 2
    raw = io.open(cpath, encoding="utf-8-sig").read()
    try:
        cfg = json.load(io.open(cpath, encoding="utf-8-sig"))
    except Exception as e:
        print("anchor.json 解析失败：%s" % e)
        return 2
    files = cfg.get("files") or {}
    miss = declared_missing(root, cfg)
    if not miss:
        print("== 声明文件自检（%s）==" % root)
        print("  %d 个槽位声明全在盘上，不用修。" % len(files))
        return 0
    print("== 声明文件自愈（%s）%s ==" % (root, "" if a.apply else "  [dry-run，加 --apply 才写]"))
    changed = []
    for slot, want, _hint in miss:
        cands = _slot_candidates(root, slot) if slot in SLOTS else []
        mark = "?"
        if len(cands) == 1:
            mark = "改"
            changed.append((want, cands[0]))
        elif cands:
            mark = "多"
        else:
            mark = "无"
        print("  %-14s %-34s → %-3s %s" % (slot, want, mark, (cands[0] if len(cands) == 1 else (cands or "（无候选）"))))
    if not changed:
        print("  没有唯一候选，不自动改。")
        return 1
    if not a.apply:
        print("\n  将改写 %d 处；确认无误后跑 `python anchor.py fix --apply`" % len(changed))
        return 0
    for old, newf in changed:
        raw = raw.replace('"%s"' % old, '"%s"' % newf)
    io.open(cpath, "w", encoding="utf-8", newline="\n").write(raw)
    print("\n  已改写 %d 处到 %s" % (len(changed), cpath))
    print("  下一步：python anchor.py check --root %s" % root)
    return 0


def due(a):
    """L4 调度层：按**产物 mtime** 报「该跑没跑」。

    为什么单独一层（2026-11-29 立）：L1 管派生件与源一致（genbin / genmap / bincopy）、
    L2 管「闸会不会红」（mutate）、L3 管「闸响过没有」（checklog，只有 doccheck 有）——
    而**「该跑没跑」这一层一直是空的**。今晚两个洞都落在这里：
    `anchor.py brief` 从首次提交就崩，四轮压缩没人知道（它不是闸，没人体检它）；
    `~/.dsh/line-trace.log` 消失三天没人知道（没人问「这个工具还在不在」）。

    口径（写死）：**没有产物的工具等于没有记录** —— 找不到产物报「从没跑过」，
    绝不报「0 天前」（跟「不许拿空列表冒充没有」同一条原则）。
    过期不等于失败（节奏是人的），所以默认 exit 0，只有 `--strict` 才判。
    """
    root = os.path.abspath(a.root)
    cfg = {}
    try:
        cfg = json.load(io.open(os.path.join(root, "anchor.json"), encoding="utf-8-sig"))
    except Exception:
        pass
    if duekit is None:
        print("缺 duekit.py（L4 调度的扫描模块）—— 它在锚的根目录，跟 anchor.py 一起拷")
        return 2
    if not duekit.load_items(cfg):
        print("anchor.json 里没有 due.items —— 先声明「哪些工具该多久跑一次、产物是谁」")
        return 2
    # 2026-11-30：扫描逻辑抽到 `duekit.py`，`check.py` 也 import 它 ——
    # 昨晚为了把 L4 挂进体检用了 subprocess，代价 0.6 秒/次（due 本身只 0.12 秒），
    # 现在两边共享同一份实现，**零子进程、零重复**。
    rows = duekit.scan(root, cfg)
    print("== 锚 · 调度到期（L4：该跑没跑）==")
    print("  %-8s %-10s %5s %9s  %s" % ("层", "工具", "周期", "上次", "状态"))
    labels = {"anchor": "锚", "project": "项目"}
    for r in rows:
        print("  %s %-10s %4d天 %9s  %s —— %s" % (
            "[%s]" % labels.get(r["layer"], r["layer"]),
            r["name"], r["days"], "-" if r["age"] is None else "%.1f天" % r["age"],
            ("**%s**" % r["state"]) if r["state"] == "从没跑过" else r["state"], r["why"]))
    # 2026-11-29：按层分开计数 —— 「锚能带走」问的是主锚链，项目层/侧线的账带不走，
    # 混成一个总数会让人以为「锚这边没问题」，其实可能全是项目项在过期。
    bad = duekit.overdue_count(rows)
    print("\n" + duekit.summarize(rows))
    if bad:
        print("到期就照着跑一遍；跑完产物 mtime 自己会更新，不用人记时间。")
    return 1 if (bad and a.strict) else 0


def main():
    ap = argparse.ArgumentParser(description="锚的通用检查器（原型）")
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("check", help="跑 9 类通用守卫")
    c.add_argument("--root", default=".", help="工作区根目录")
    c.add_argument("--summary", default=None, help="摘要文件（相对 root）；不给就找根目录唯一一份 摘要-*.md")
    c.add_argument("--archive", default=None, help="结论归档文件（相对 root）")
    c.add_argument("--config", default=None, help="声明文件（默认 <root>/anchor.json，没有就只跑不依赖配置的类）")
    c.add_argument("--stale-sec", type=int, default=DEFAULTS["stale_sec"])
    c.add_argument("--json", action="store_true")
    c.add_argument("--timing", action="store_true",
                   help="逐类耗时（按 say() 调用间隔近似；用来找真正的慢闸，别凭猜）")
    c.add_argument("--skip", default="", help="逗号分隔的类号，跳过（**慎用**：被跳过的类没有任何闸替它看，11-29 就漏过 19 类）")

    b = sub.add_parser("brief", help="开工四行：值班 / 热文件 / 口径漂移 / 摘要欠账")
    b.add_argument("--root", default=".")
    b.add_argument("--recent", type=int, default=80, help="「最近」按变更条数算，不按小时（旧格式没日期）")

    fx = sub.add_parser("fix", help="声明自愈：anchor.json 的 files.* 与盘上文件名对不上时改回来")
    fx.add_argument("--root", default=".")
    fx.add_argument("--config", default=None, help="声明文件（默认 <root>/anchor.json）")
    fx.add_argument("--apply", action="store_true", help="真写回（默认只打印建议）")

    g = sub.add_parser("guard", help="文件突变守卫：改完立刻查（或体检时 --all）")
    g.add_argument("files", nargs="*")
    g.add_argument("--all", action="store_true", help="用 anchor.json 的 guard_files")
    g.add_argument("--root", default=".")

    du = sub.add_parser("due", help="L4 调度到期：该跑没跑的工具（按产物 mtime，产物缺失=从没跑过）")
    du.add_argument("--root", default=".")
    du.add_argument("--strict", action="store_true", help="有过期/从没跑就 exit 1（默认只报不判）")

    a = ap.parse_args()

    if a.cmd == "brief":
        return brief(a)
    if a.cmd == "guard":
        return guard(a)
    if a.cmd == "fix":
        return fix(a)
    if a.cmd == "due":
        return due(a)
    if a.cmd != "check":
        ap.print_help()
        return 2

    root = os.path.abspath(a.root)
    if not os.path.isdir(root):
        print("root 不是目录：%s" % root)
        return 2

    cfg = {}
    cpath = a.config or os.path.join(root, "anchor.json")
    if os.path.exists(cpath):
        try:
            cfg = json.load(io.open(cpath, encoding="utf-8-sig"))
        except Exception as e:  # 声明文件坏了就停，别猜
            print("anchor.json 解析失败（%s）：%s" % (cpath, e))
            return 2
    cfg = expand_cfg(cfg)

    # 2026-12-02：`--timing` —— 让「哪条闸慢」有数，而不是靠 `--skip` 二分去猜。
    # 实现取巧但够用：拿相邻两次 `say()` 的间隔当上一类的耗时（闸是顺序跑的）。
    _tacc = []
    if getattr(a, "timing", False):
        _orig_say = say
        _tlast = [time.time()]

        def _timed_say(ok, name, detail="", skip=None):
            _now = time.time()
            _tacc.append((_now - _tlast[0], name))
            _tlast[0] = _now
            return _orig_say(ok, name, detail, skip)

        globals()["say"] = _timed_say

    summ = a.summary or cfg.get("summary")
    if summ is None:
        cands = [f for f in sorted(os.listdir(root)) if re.match(r"^摘要-.*\.md$", f)]
        if len(cands) != 1:
            print("== 锚 · 通用检查（%s）==" % root)
            print("给 --summary：根目录找到 %d 份 摘要-*.md %s" % (len(cands), cands[:6]))
            return 2
        summ = cands[0]
    sp = os.path.join(root, summ)
    arch = a.archive or cfg.get("archive") or os.path.join("archive", "摘要", "结论-归档.md")
    apth = arch if os.path.isabs(arch) else os.path.join(root, arch)

    for _x in (a.skip or "").split(","):
        _x = _x.strip()
        if _x:
            SKIP_CFG.add(_x)

    # ③-1（2026-11-28）：声明了却不在盘上的文件 → **报 FAIL，不再静默 SKIP**。
    # 起因：`files.*` 一改名，六七个类同时 SKIP，退出码可能是 0/2，看着像没事。
    # 这条**不进 SEEN / 不进 EXPECTED**：它是前置条件，不是一条检查点（避免项数守恒级联）。
    _missing = declared_missing(root, cfg)
    if _missing:
        print("== 声明文件缺失（%s）==" % root)
        for slot, want, hint in _missing:
            print("  %-14s 声明 %-34s %s" % (slot, want, hint))
        print("  → 改名了就跑 `python anchor.py fix`（先看建议，`--apply` 才写回）")
        FAILS.append(("0 声明文件全在盘上", "缺 %d 个：%s" % (len(_missing), ", ".join(m[1] for m in _missing[:3]))))

    run_checks(root, sp, apth, {"stale_sec": a.stale_sec, "cfg": cfg})

    if a.json:
        print(json.dumps({
            "root": root, "summary": summ,
            "pass": [{"name": n, "detail": d} for n, d in PASSES],
            "fail": [{"name": n, "detail": d} for n, d in FAILS],
            "skip": [{"name": n, "detail": d} for n, d in SKIPS],
            "total": len(PASSES) + len(FAILS) + len(SKIPS),
        }, ensure_ascii=False, indent=1))
    else:
        print("== 锚 · 通用检查（%s）==" % root)
        print("   摘要：%s" % summ)
        # 2026-12-03：**记账类三条收成一个显示行**。
        # 起因（实测 .tmp/anchor-hits.log 342 次红）：闸 40（108）/ 21（69）/ 42（62）合计 **70% 的红**，
        # 而它们抓的都是「我忘了补记账」，不是项目缺陷 —— 真缺陷闸（62 / 41）只有 ~7%。
        # **警报器被当闹钟，红点就不值钱了。** 闸名与编号一律不动（改名会引发一串引用同步，那正是要减的记事）。
        # 2026-12-03：名单搬进数据文件（`闸-红因.json` 的「记账」类），一处声明两处用。
        _BK = ("21 版本时间", "40 改动须点名", "42 摘要当前值")   # 兜底：读不到配置时用这三个
        try:
            _bkcfg = json.load(io.open(os.path.join(root, "闸-红因.json"), encoding="utf-8-sig"))
            _bklist = [x for x in (_bkcfg.get("记账") or []) if isinstance(x, str) and x.strip()]
            if _bklist:
                _BK = tuple(_bklist)
        except Exception:
            pass
        def _is_bk(_n):
            return any(_n.startswith(_pfx) for _pfx in _BK)
        _bk = []          # [(状态, 名, 详情)] —— 只收**绿/灰**，红一律逐条打印
        # 2026-12-03 追加判据：**绿可以合并，红必须具体**。
        # 第一版把红的也合了，结果 `mutate.py` 匹配不到闸名（C2 报「红了别的」）——
        # 合并展示的前提是「还能定位」，否则等于把可诊断性换成了整齐。
        for _st, _lst in (("PASS", PASSES), ("FAIL", FAILS), ("SKIP", SKIPS)):
            for n, d in _lst:
                if _is_bk(n) and _st != "FAIL":
                    _bk.append((_st, n, d))
                else:
                    print("  %-5s %-22s %s" % (_st, n, d))
        if _bk:
            _bad = [x for x in _bk if x[0] == "FAIL"]
            _grey = [x for x in _bk if x[0] == "SKIP"]
            # 2026-12-04：**三态标签**。原来「全灰才 SKIP，否则 PASS」——
            # 「6 绿 1 灰」显示 PASS，那条灰被绿掩盖（今天正是闸 40 跨零点静默跳过）。
            # 判据：**绿可以合并、红必须具体，灰也不能藏进绿里。**
            _flagname = "FAIL" if _bad else ("SKIP" if _grey else "PASS")
            if _bad:
                _note = "；".join("%s：%s" % (n.split(" ", 1)[-1], d.split("（")[0][:34])
                                  for _s, n, d in _bad)
            elif _grey:
                _note = ("%d 项绿 · **%d 项灰（灰 ≠ 绿）**：%s"
                         % (len(_bk) - len(_grey), len(_grey),
                            "；".join("%s（%s）" % (n.split(" ", 1)[-1], d.split("（")[0][:30])
                                     for _s, n, d in _grey)))
            else:
                _note = "%d 项全部正常（时间戳 / 点名 / 声明数）" % len(_bk)
            print("  %-5s %-22s %s" % (_flagname, "记账卫生（%d 项合并）" % len(_bk), _note))
        print("\n汇总：PASS %d · FAIL %d · SKIP %d%s"
              % (len(PASSES), len(FAILS), len(SKIPS),
                 (" · 按 --skip 跳过 %d 条（**声称**由 doccheck 覆盖；11-29 实测并非都覆盖，别当已验）" % len(SKIPPED_BY_CFG))
                 if SKIPPED_BY_CFG else ""))
        if SKIPS:
            print("（SKIP = 这份文档没有那个结构，不是通过。）")
        if _tacc:
            _top = sorted(_tacc, reverse=True)[:10]
            print("\n== 逐类耗时（近似：相邻 say() 间隔；合计 %.1f 秒）==" % sum(x[0] for x in _tacc))
            for _d, _n in _top:
                print("  %6.2f 秒  %s" % (_d, _n))

    # 2026-11-29 加（L3 记录层）：把检查点的 PASS/FAIL 落盘，供 `checklog --src anchor`
    # 回答「38 个检查点里哪些从没红过」。为什么必须落盘：`anchor` 的检查大多是
    # 骨架 / 声明 / 对账类，**很少会崩**——而「很少崩」和「永远不红（假闸）」在没有账的时候
    # 长得一模一样。今晚 `brief` 崩了四轮没人知道，就是这一层空着的直接后果。
    # 口径与 doccheck 一致：last 存全量、hits 只追加 FAIL，且**只写纯名字**（不带 detail）——
    # 否则两边归一键对不上（doccheck 今晚刚栽在「名字+详情」上）。
    try:
        # 2026-11-29：`ANCHOR_NO_LOG=1` 不落盘 —— `mutate.py` 跑破坏性测试时必须设，
        # 否则「21 版本时间红过 8 次」这类数字里混的全是测试次数，真事故被淹没。
        if os.environ.get("ANCHOR_NO_LOG"):
            raise OSError("ANCHOR_NO_LOG")
        os.makedirs(os.path.join(root, ".tmp"), exist_ok=True)
        _ts = time.strftime("%Y-%m-%d %H:%M")
        with io.open(os.path.join(root, ".tmp", "anchor-last.json"), "w",
                     encoding="utf-8", newline="\n") as _f:
            _f.write(json.dumps({
                "ts": _ts,
                "total": len(PASSES) + len(FAILS) + len(SKIPS),
                "ok": len(PASSES),
                "results": ([[n, True] for n, _d in PASSES]
                            + [[n, False] for n, _d in FAILS]),
                # 2026-12-02 加：**SKIP 也要落盘**。原来只有 `--json` 才带 skip，
                # 于是 `.tmp/anchor-last.json` 里看不出「哪些没验到」—— brief 的 ⑥ 只能是 0。
                "skip": [[n, d] for n, d in SKIPS],
            }, ensure_ascii=False) + "\n")
        if FAILS:
            with io.open(os.path.join(root, ".tmp", "anchor-hits.log"), "a",
                         encoding="utf-8", newline="\n") as _f:
                for _n, _d in FAILS:
                    _f.write("%s\t%s\n" % (_ts, _n[:70]))
    except OSError:
        pass

    # 退出码语义（2026-11-27 冷启动实验发现的口子）：
    #   PASS>0 且无 FAIL → 0（通过）
    #   有 FAIL          → 1（不合格）
    #   **一条都没 PASS**（全是 SKIP）→ 2（无法判定）
    # 原来「0 PASS / 0 FAIL / 26 SKIP」也返回 0，与真正全绿不可区分——
    # 只看退出码的验收方会把「什么都没验证」读成「验收通过」。SKIP 不是通过，退出码也不该说是。
    if FAILS:
        return 1
    if not PASSES:
        print("\n⚠ 一条都没验证（全部 SKIP）—— 退出码 **2 = 无法判定**，"
              "别把它当成通过（SKIP = 没有那个结构，不是通过）。")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
