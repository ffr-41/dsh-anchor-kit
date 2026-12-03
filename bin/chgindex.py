# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 chgindex.py（sha256:ffe52279）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""chgindex.py —— 把「变更行」抽成可检索的账（锚：给国王长眼睛）。

为什么有它（2026-11-26）：一天里三次栽在同一件事上——**搜不到自己的记录**。
  ① 我说「67→59 少 8 项、没有变更行记录」，记录就在 L14，我 grep 的是「67 项」、
     原文写「67 → 59 项」，措辞差一个箭头就找不到；
  ② 鱼1 22:26 报「片账 29→30」，我 22:2x 已经改完，它不知道；
  ③ 408 条归档变更行，今天一条都没被任何东西检索过。
变更表是**时间序**的，没人能按「谁改过哪个文件」查 —— 这个脚本补的就是那一维。

用法：
    python chgindex.py                 # 重建 锚-变更索引.jsonl + 锚-变更索引.md
    python chg.py 关键词              # 查（见 chg.py）
"""
import io
import json
import os
import pathlib
import re
import time

# 锚定方式统一（2026-11-27 第二工作区实验发现）：**一律以「脚本所在目录」为根**。
# 原来这里是 cwd 相对路径，而 logchange.py 用的是脚本目录 —— 于是把脚本复制到别的项目、
# 从别处调用时，logchange 写对了项目，chgindex 却去索引**调用者所在目录**的账，
# 甚至把索引写进那个目录。同一套“包”两种锚定，换项目必然串台。
ROOT = pathlib.Path(os.environ.get("ANCHOR_WS") or pathlib.Path(__file__).resolve().parent)  # ANCHOR_WS 优先（bin 副本别当自己是项目）
CFG = {}
try:
    _cfgp = ROOT / "记账.json"
    if _cfgp.exists():
        CFG = json.loads(_cfgp.read_text(encoding="utf-8-sig"))
except Exception:
    CFG = {}

CHANGELOG = CFG.get("changelog") or "会话-变更.md"
ARCHIVE = CFG.get("archive") or "archive/会话-变更-归档.md"
SRC = [str(ROOT / CHANGELOG), str(ROOT / ARCHIVE)]
TITLES = str(ROOT / (CFG.get("titles_index") or "锚-标题索引.jsonl"))
OUTM = str(ROOT / (CFG.get("index_md") or "锚-变更索引.md"))
# 2026-11-29：机读层从自制 jsonl 换成 sqlite3 + FTS5（标准库自带，不装东西）。
import chgdb  # noqa: E402  （同目录）

ENTRY = re.compile(r"^-\s+(?:(\d{2}-\d{2})\s+)?(\d{2}:\d{2})\s+(.+)$")
FILE = re.compile(r"[\w\u4e00-\u9fa5.\-]+\.(?:md|py|js|json|jsonl)")
NUMREF = re.compile(r"#(\d+)")
CLASS = re.compile(r"第\s*(\d+)\s*类")
PRES = re.compile(r"p=(\d+k)", re.I)


def parse(path):
    rows = []
    if not os.path.exists(path):
        return rows
    with io.open(path, encoding="utf-8-sig") as f:
        lines = f.read().splitlines()
    for i, ln in enumerate(lines, 1):
        m = ENTRY.match(ln)
        if not m:
            continue
        date, hm, rest = m.group(1) or "", m.group(2), m.group(3)
        parts = re.split(r"\s{2,}", rest, maxsplit=1)
        who = parts[0].strip()
        body = parts[1].strip() if len(parts) > 1 else ""
        who_short = re.sub(r"[（(].*?[)）]", "", who).strip() or who
        kw = []
        kw += FILE.findall(body)
        kw += ["#" + n for n in NUMREF.findall(body)[:6]]
        kw += ["类" + c for c in CLASS.findall(body)[:4]]
        kw += ["p=" + p for p in PRES.findall(body)]
        seen, kws = set(), []
        for x in kw:
            if x not in seen:
                seen.add(x)
                kws.append(x)
        rows.append({"date": date, "time": hm, "who": who_short, "body": body,
                     "kw": kws[:10], "src": os.path.basename(path), "line": i})
    return rows


def parse_titles(path):
    """界面层的改名历史。

    这一段补的是锚最大的一个盲区：**界面里做的事不进工作区、不进变更表**。
    用户说「大肥鱼这名字是我在 dsh 界面改的」，可全库 450 条变更行里一条都没记 ——
    但 DSH 自己把标题变更记成了 `session/title` 事件，titles.js 把它们捞出来。
    """
    rows = []
    if not os.path.exists(path):
        return rows
    with io.open(path, encoding="utf-8-sig") as f:
        for i, ln in enumerate(f, 1):
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            title = r.get("title") or ""
            rows.append({
                "date": r.get("date") or "", "time": r.get("time") or "",
                "who": "界面", "body": "会话改名（%s）：%s" % (r.get("sid") or "?", title),
                "kw": ["界面", r.get("sid") or "", title][:10],
                "src": "锚-标题索引.jsonl", "line": i,
            })
    return rows


def build_rows():
    rows, src_count = [], {}
    for p in SRC:
        got = parse(p)
        src_count[os.path.basename(p)] = len(got)
        rows += got
    got_t = parse_titles(TITLES)
    src_count["界面改名"] = len(got_t)
    rows += got_t
    rows.sort(key=lambda r: (r["date"] or "00-00", r["time"]))
    return rows, src_count


def meta_of(rows):
    srcs = {}
    for p in SRC + [TITLES]:
        if os.path.exists(p):
            srcs[os.path.basename(p)] = os.path.getmtime(p)
    at = time.time()
    return {"at": at, "at_local": time.strftime("%m-%d %H:%M", time.localtime(at)),
            "src_max": max(srcs.values()) if srcs else 0, "src": srcs, "rows": len(rows)}


def write_atomic(path, text):
    """原子替换：两个会话同时刷新时不会写出半个文件（原来是直接覆盖，理论上有竞态）。"""
    tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def read_meta():
    """元数据现在存在 sqlite 的 meta 表里（原来在 jsonl 第一行）。"""
    return chgdb.read_meta()


def is_stale():
    m = read_meta()
    if not m:
        return True
    now = 0
    for p in SRC + [TITLES]:
        if os.path.exists(p):
            now = max(now, os.path.getmtime(p))
    return now > (m.get("src_max") or 0) + 0.5


def refresh_if_stale():
    """源比账新就重建一次（**B**），并靠 meta 让人看见账多旧（**A**）。"""
    if not is_stale():
        return False
    rows, _ = build_rows()
    chgdb.write(rows, meta_of(rows))
    return True


def main():
    if not os.path.exists(TITLES):
        print("（没找到 %s —— 界面改名这一路没并进来，先跑 node titles.js）" % TITLES)
    rows, src_count = build_rows()
    if not rows:
        print("一行变更记录都没解析到 —— 先确认 %s 存在" % "、".join(SRC))
        return 2
    meta = meta_of(rows)
    chgdb.write(rows, meta)

    # 一个文件被几个不同会话改过 —— 「重复劳动」的实测口径
    by_file = {}
    for r in rows:
        for x in r["kw"]:
            if FILE.fullmatch(x):
                by_file.setdefault(x, set()).add(r["who"])
    shared = sorted(((f, w) for f, w in by_file.items() if len(w) >= 2),
                    key=lambda x: -len(x[1]))
    who_count = {}
    for r in rows:
        who_count[r["who"]] = who_count.get(r["who"], 0) + 1
    tops = sorted(who_count.items(), key=lambda x: -x[1])[:8]

    L = []
    L.append("# 锚 · 变更索引（由 `chgindex.py` 生成，别手改）")
    L.append("")
    L.append("> 用途：变更表是**时间序**的，这个索引补上按「**谁改过哪个文件 / 哪个结论 / 哪类**」查。")
    L.append("> 查法：`python chg.py 关键词`（见 [chg.py](chg.py)）；机读数据在 `锚-变更索引.jsonl`。")
    L.append("")
    L.append("**总条数 %d**（%s）" % (len(rows), " · ".join("%s %d" % (k, v) for k, v in src_count.items())))
    L.append("")
    L.append("## 按会话")
    L.append("")
    L.append("| 会话 | 条数 |")
    L.append("|---|---|")
    for w, n in tops:
        L.append("| %s | %d |" % (w, n))
    L.append("")
    L.append("## 被 ≥2 个会话改过的文件（重复劳动的实测口径）")
    L.append("")
    if shared:
        L.append("| 文件 | 会话数 | 谁 |")
        L.append("|---|---|---|")
        for f, ws in shared[:15]:
            L.append("| %s | %d | %s |" % (f, len(ws), " / ".join(sorted(ws))))
        L.append("")
        L.append("**共 %d 个文件被两个以上会话碰过。**" % len(shared))
    else:
        L.append("（没有）")
    L.append("")
    L.append("## 三条验收判据（现跑）")
    L.append("")
    arrow = [r for r in rows if "67 → 59" in r["body"] or "67→59" in r["body"]]
    L.append("1. **能找回「67 → 59」**：%s" % ("找到 %d 条（%s:%d）" % (len(arrow), arrow[0]["src"], arrow[0]["line"]) if arrow else "**没找到**"))
    mine = [r for r in rows if "摘要-初号机.md" in r["body"]]
    L.append("2. **谁改过 摘要-初号机.md**：%d 条，涉及 %d 个会话（%s）"
             % (len(mine), len({r["who"] for r in mine}), " / ".join(sorted({r["who"] for r in mine})) or "-"))
    L.append("3. **同一文件被两个会话改过**：%d 个文件" % len(shared))
    L.append("")
    with io.open(OUTM, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(L))

    print("== chgindex ==")
    print("条目 %d（%s）" % (len(rows), " · ".join("%s %d" % (k, v) for k, v in src_count.items())))
    print("会话 %d 个，前几名：%s" % (len(who_count), "、".join("%s %d" % t for t in tops[:5])))
    print("跨会话共改的文件：%d 个" % len(shared))
    for f, ws in shared[:5]:
        print("  %-28s %d 个会话：%s" % (f, len(ws), "/".join(sorted(ws))))
    print("已写 %s / %s" % (chgdb.db_path(), OUTM))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
