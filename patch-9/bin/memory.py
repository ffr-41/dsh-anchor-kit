# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 memory.py（sha256:8d756b8e）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""memory.py —— 聊天类会话的「只追加记忆」：写一行、留指纹、验没被改写。

项目类会话的锚挂在**产物**上（改一个字就有 diff、有闸）；聊天类只有对话，
压缩一来全没。所以第二件（见 `锚-架构与对比.md` §九）：

  · `MEMORY-<代号>.md`：只追加、**永不压缩**，一行一条（日期 + 事实 / 偏好 / 承诺）
  · 本脚本 `sig` 留指纹（行数 + 前缀 sha256），`check` 验「还是追加，不是改写」

**为什么要有指纹**：只追加是承诺，不是机制。删一行再补一行，肉眼看不出来，
行数也可能不变。指纹证明的是「新内容的前 N 行 = 签指纹时的 N 行」——
只有真追加才做得到。这就是把承诺变成可判的东西（闸给牙齿）。

用法：
  python memory.py add MEMORY-初号机.md "用户不接受无量纲评分"   # 追加 + 自动重签
  python memory.py sig MEMORY-初号机.md      # 只重签（第一次建文件后跑）
  python memory.py check                     # 验所有 MEMORY-*.md（缺指纹=红）
  python memory.py index MEMORY-初号机.md    # 重生成关键词索引（派生件，别手写）
  python memory.py ask                       # 压后 3 问（错 ≥2 = 卡没长住）
  python memory.py recall [--reveal]         # 3 问 + 按日期抽 3 条旧账（先答后查）
  python memory.py mine <日志.zip|.jsonl> [--limit 20] [--out 候选.md]
                                             # 只出**候选**（用户原话），不替人判断
  python memory.py mine <日志> --filter 词…  # 按词面捞真人消息（2026-12-02）
  python memory.py grep <日志> 词… [--ctx 60] [--max 8]
                                             # 某词出现在哪：**不过滤来源**（含我的回复/工具结果）

  三种检索别混用：
    find2.py 找**文档**（工作区里、按级停）
    mine     找**你明确说过的规矩**（13 个规矩词）
    mine --filter / grep 找**某话题的原话**（前者只扫真人消息，后者扫全部事件）
"""
import glob
import hashlib
import io
import json
import os
import random
import re
import sys
import time
import zipfile

WS = os.path.dirname(os.path.abspath(__file__))
SIG_SUFFIX = ".sig"


def rel(p):
    return os.path.relpath(p, WS) if os.path.isabs(p) else p


def _lines(raw):
    """把字节切成「逻辑行」：去掉尾部换行，空文件返回 []。

    统一在这里归一，签名和验签才不会因为「末尾多一个换行」判红。
    """
    if not raw.strip():
        return []
    return raw.rstrip(b"\n").split(b"\n")


def fingerprint(raw):
    ls = _lines(raw)
    return {"lines": len(ls),
            "sha256": hashlib.sha256(b"\n".join(ls)).hexdigest()[:16]}


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def sig(path):
    fp = fingerprint(read_bytes(path))
    fp["signed_at"] = time.strftime("%Y-%m-%d %H:%M")
    with io.open(path + SIG_SUFFIX, "w", encoding="utf-8") as f:
        json.dump(fp, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return fp


def check_one(path):
    """返回 (ok, 说明)。缺指纹、行数变少、前缀被改，都算红。"""
    sp = path + SIG_SUFFIX
    if not os.path.exists(path):
        return False, "正文没了（只剩指纹）"
    if not os.path.exists(sp):
        return False, "没有指纹（跑 python memory.py sig %s）" % rel(path)
    try:
        with io.open(sp, encoding="utf-8-sig") as f:
            old = json.load(f)
    except Exception as e:
        return False, "指纹读不了（%s）" % type(e).__name__
    ls = _lines(read_bytes(path))
    n_old = int(old.get("lines") or 0)
    if len(ls) < n_old:
        return False, "行数 %d → %d（删过行）" % (n_old, len(ls))
    got = hashlib.sha256(b"\n".join(ls[:n_old])).hexdigest()[:16]
    if got != old.get("sha256"):
        return False, "前 %d 行被改过（不是追加）" % n_old
    if len(ls) == n_old:
        return True, "第 %d 行，没动过" % n_old
    return True, "第 %d 行起追加了 %d 行" % (n_old + 1, len(ls) - n_old)


def cmd_add(path, text):
    if not os.path.exists(path):
        with io.open(path, "w", encoding="utf-8") as f:
            f.write("# MEMORY · %s\n\n> 只追加、永不压缩。一行一条（日期 + 事实 / 偏好 / 承诺）。"
                    "删改会被 `anchor 57` 判红。\n\n"
                    % os.path.basename(path).replace("MEMORY-", "").replace(".md", ""))
    with io.open(path, "a", encoding="utf-8") as f:
        f.write("- %s  %s\n" % (time.strftime("%Y-%m-%d"), text))
    fp = sig(path)
    print("已追加 1 行 → %s（第 %d 行，指纹已更新）" % (rel(path), fp["lines"]))


def memory_files():
    """根目录的 MEMORY 正文文件 —— **必须排掉 `-索引.md`**（2026-11-30 踩过）。"""
    return sorted(p for p in glob.glob(os.path.join(WS, "MEMORY-*.md"))
                  if os.path.isfile(p) and not p.endswith("-索引.md"))


def cmd_check():
    bad = 0
    files = memory_files()
    sigs = sorted(glob.glob(os.path.join(WS, "MEMORY-*.md" + SIG_SUFFIX)))
    if not files and not sigs:
        print("根目录没有 MEMORY-*.md —— 聊天类会话还没开始记（项目类不需要这个）。")
        return 0
    for p in files:
        ok, why = check_one(p)
        print("  %s  %s：%s" % ("OK  " if ok else "FAIL", os.path.basename(p), why))
        bad += 0 if ok else 1
    for s in sigs:
        if not os.path.exists(s[:-len(SIG_SUFFIX)]):
            print("  FAIL  %s：正文没了（只剩指纹）" % os.path.basename(s))
            bad += 1
    print("共 %d 个 MEMORY 文件，红 %d 个。" % (len(files), bad))
    return 1 if bad else 0


QUESTIONS = [
    "上次聊到哪？（最近 3 个话题，别背摘要原文）",
    "我答应过什么？（还没兑现的那几条）",
    "你说过不要什么？（被拒绝过的做法 / 偏好）",
]

# mine 的词面：只用来**捞候选**，不用来判定。宁可多收。
MINE_KW = re.compile(r"不要|别[用再把]|必须|一律|以后|记住|永远|禁止|不许|不准|只用|要求|宁可|不用")


def _text_of(content):
    """消息正文：`data.content` 是 [{type:text,text:…}]，也可能直接是 str。"""
    if isinstance(content, str):
        return content
    out = []
    if isinstance(content, list):
        for b in content:
            if isinstance(b, dict):
                out.append(b.get("text") or "")
            elif isinstance(b, str):
                out.append(b)
    return " ".join(x for x in out if x)


def _iter_events(path, needle=b'"user/message"'):
    """日志可以是 zip（内含根级 session.v4.jsonl）或裸 jsonl。

    `needle=None` 时**不再按事件类型过滤**（`grep` 要扫助手消息与工具结果）。
    """
    if path.lower().endswith(".zip"):
        zf = zipfile.ZipFile(path)
        names = [n for n in zf.namelist()
                 if n.endswith("session.v4.jsonl") and "/" not in n] \
            or [n for n in zf.namelist() if n.endswith(".jsonl")]
        if not names:
            raise SystemExit("zip 里没有 session.v4.jsonl：%s" % path)
        f = zf.open(names[0])
    else:
        f = io.open(path, "rb")
    for line in f:
        if needle and needle not in line:
            continue
        try:
            yield json.loads(line)
        except Exception:
            continue


def _event_text(o):
    """一条事件里的可读文本：content / message.content / text 三处都试。"""
    d = o.get("data") or {}
    parts = []
    c = d.get("content")
    if c:
        parts.append(_text_of(c))
    m = d.get("message")
    if isinstance(m, dict) and m.get("content"):
        parts.append(_text_of(m["content"]))
    if d.get("text"):
        parts.append(str(d["text"]))
    return " ".join(x for x in parts if x)


def _index_of(src):
    """导出文件的日志索引落点（与 `logindex.py` 同一套规则）。"""
    base = os.path.basename(src).rsplit(".", 1)[0]
    if base.startswith("session.v4"):
        base = os.path.basename(os.path.dirname(os.path.abspath(src)))
    base = re.sub(r"[^\w.-]+", "_", base)[:64] or "log"
    return os.path.join(WS, ".tmp", "logidx", base + ".db")


def _grep_by_index(src, terms, ctx=60, maxhits=8):
    """走 sqlite 索引查；索引不在/不可用 → 返回 None（调用方回退流式）。

    2026-12-02 实测动因：对 222.8 MB 的导出，流式全扫一次 **5.2–5.5 秒**；
    建索引（30 MB，6 秒）后同一查询 **65–80 ms**，且召回与全扫**逐条一致**（雪风 68/68）。
    为什么不用 FTS5：中文在默认分词器下整段当一个词，召回漏 52%（16 vs 33）；LIKE 反而准。
    """
    idx = _index_of(src)
    if not os.path.exists(idx):
        return None
    try:
        import sqlite3
        c = sqlite3.connect(idx)
        n = c.execute("SELECT count(*) FROM ev").fetchone()[0]
        if not n:
            return None
        counts = {t: 0 for t in terms}
        seen = {t: set() for t in terms}
        shown = {t: 0 for t in terms}
        for t in terms:
            rows = c.execute("SELECT ts, typ, snip FROM ev WHERE snip LIKE ? LIMIT 2000",
                             ("%" + t + "%",)).fetchall()
            counts[t] = len(rows)
            for ts_ms, typ, snip in rows:
                if t not in snip:
                    continue
                i = snip.find(t)
                piece = snip[max(0, i - ctx):i + len(t) + ctx].replace("\n", " ")
                key = piece[:80]
                if key in seen[t]:
                    continue
                seen[t].add(key)
                if shown[t] >= maxhits:
                    continue
                shown[t] += 1
                try:
                    ts = time.strftime("%m-%d %H:%M", time.localtime(int(ts_ms or 0) / 1000.0))
                except Exception:
                    ts = "?"
                print("  [%s %-14s] %s" % (ts, str(typ)[:14], piece))
        print("\n== 汇总（走索引 %s，%d 条）==" % (os.path.basename(idx), n))
        for t in terms:
            print("  %s：命中 %d 条事件（去重后展示 %d 条）" % (t, counts[t], shown[t]))
        top = c.execute("SELECT typ, count(*) FROM ev GROUP BY typ ORDER BY 2 DESC LIMIT 6").fetchall()
        print("  索引里的事件类型：" + " · ".join("%s %d" % (a, b) for a, b in top))
        try:
            _age = (time.time() - os.path.getmtime(idx)) / 60.0
            print("  索引建于 %.0f 分钟前（派生件；陈旧就先跑 `python logindex.py --live`，"
                  "增量约 0.3 秒 —— 别拿旧索引当「没说过」）" % _age)
        except Exception:
            print("  （索引 = 派生件，`python logindex.py <日志>` 重建；陈旧就重跑）")
        return 0
    except Exception:
        return None


def cmd_grep(path, terms, ctx=60, maxhits=8):
    """按**任意词面**扫会话导出（zip / jsonl），打印命中上下文。

    跟 `mine` 的分工：`mine` 找「用户偏好/祈使」（要过滤 source.kind），
    这里找「某个词出现在哪」—— 所以**不过滤来源**，助手消息、工具结果也算。
    """
    if "--no-index" not in sys.argv:
        _r = _grep_by_index(path, terms, ctx=ctx, maxhits=maxhits)
        if _r is not None:
            return _r
    counts = {t: 0 for t in terms}
    seen = {t: set() for t in terms}
    shown = {t: 0 for t in terms}
    kinds = {}
    for o in _iter_events(path, needle=None):
        typ = str(o.get("type") or "?")
        kinds[typ] = kinds.get(typ, 0) + 1
        txt = " ".join(_event_text(o).split())
        if not txt:
            continue
        for t in terms:
            if t not in txt:
                continue
            counts[t] += 1
            i = txt.find(t)
            snippet = txt[max(0, i - ctx):i + len(t) + ctx]
            key = snippet[:80]
            if key in seen[t]:
                continue
            seen[t].add(key)
            if shown[t] < maxhits:
                shown[t] += 1
                try:
                    ts = time.strftime("%m-%d %H:%M", time.localtime(int(o.get("time") or 0) / 1000.0))
                except Exception:
                    ts = "?"
                print("  [%s %-14s] %s" % (ts, typ[:14], snippet))
    print("\n== 汇总 ==")
    for t in terms:
        print("  %s：命中 %d 条事件（去重后展示 %d 条）" % (t, counts[t], shown[t]))
    top = sorted(kinds.items(), key=lambda kv: -kv[1])[:6]
    print("  扫过的事件类型：" + " · ".join("%s %d" % (k, v) for k, v in top))
    return 0


def cmd_mine(path, limit=20, out=None, filters=None):
    """**只出候选**：把「用户原话」里带祈使/偏好词面的句子捞出来。

    为什么不做判定：78 条候选里混着「不用了」这种否定回答和「以后总结时……」这种真偏好，
    词面分不出。**抽得出句子，抽不出它算不算** —— 所以输出只到「原料」为止。
    另外：`user/message` 里混着插件/系统注入（time-context / watch-together / schedule…），
    必须按 `data.source.kind == "user"` 过滤；这个比例**随会话和阶段变，别当常数**。
    """
    # 2026-12-02：**主力路径改成查 logindex 的全库**（用户：「logindex 查活日志可以直接替代 mine」）。
    # `mine` 吃的导出 zip 里 `source.kind` 是 user / time-context / watch-together /
    # agent-instructions —— 全是 DSH 概念，**就是会话日志导出**；logindex --all 已覆盖同一批数据，
    # 而且是增量的（78 库 / 43,607 条）。所以：给 `--live` / `--all` 就走查询；
    # 只有给 `.zip` 才走老路（**离线兜底**：日志删了、只剩导出包时它仍是唯一的解压器）。
    # 注意：分发层已经把 path 转成**绝对路径**（`...\--live`），所以标志要按 basename 判。
    _flag = os.path.basename(str(path)).lower()
    if _flag in ("--live", "--all"):
        import subprocess as _sp
        # 只**查**不重建：`--users` 不带 `--all`（全库索引 25 秒一次，追新时手动跑
        # `python logindex.py --all`）。查询本身 0.3 秒级。
        _args = [sys.executable, "logindex.py", "--users"]
        if limit:
            _args += ["--limit", str(limit)]
        if filters:
            _kw = filters[0] if isinstance(filters, (list, tuple)) else filters
            _args += ["--find", str(_kw)]
        return _sp.run(_args).returncode

    kinds = {}
    real = 0
    hits = []
    for o in _iter_events(path):
        d = o.get("data") or {}
        kind = (d.get("source") or {}).get("kind") or "?"
        kinds[kind] = kinds.get(kind, 0) + 1
        if kind != "user":
            continue
        t = " ".join(_text_of(d.get("content")).split())
        if not t or t.startswith("<") or "system-reminder" in t[:40]:
            continue
        real += 1
        # 2026-12-01 加 `--filter`：**给了词就只按词面筛**（不再套 MINE_KW）。
        # 判据：`mine` 默认找「偏好/祈使」；带 --filter 时它就是「mine 模式的关键词检索」，
        # 与 `grep` 的差别只在「只扫真人消息、只出候选格式」。
        if filters:
            hit = any(f in t for f in filters)
        else:
            hit = bool(MINE_KW.search(t))
        if hit:
            try:
                ts = time.strftime("%m-%d %H:%M",
                                   time.localtime(int(o.get("time") or 0) / 1000.0))
            except Exception:
                ts = "?"
            hits.append((ts, t))
    seen = set()
    uniq = []
    for ts, t in hits:
        if t in seen:
            continue
        seen.add(t)
        uniq.append((ts, t))

    top = sorted(kinds.items(), key=lambda kv: -kv[1])
    print("== 候选（只出原料，不替你判断）%s ==" % (
        " · 按词面筛：%s" % " / ".join(filters) if filters else ""))
    print("按 source.kind：%s" % " · ".join("%s %d" % kv for kv in top[:6]))
    print("真人消息 %d 条 · 词面命中 %d 条 · 去重后 %d 条"
          % (real, len(hits), len(uniq)))
    print("")
    for ts, t in uniq[:limit]:
        print("  %s  %s%s" % (ts, t[:80], "…" if len(t) > 80 else ""))
    if len(uniq) > limit:
        print("  …还有 %d 条（--limit 调大，或 --out 落盘）" % (len(uniq) - limit))
    if out:
        with io.open(out, "w", encoding="utf-8") as f:
            f.write("# MEMORY 候选（机器捞的，**没做判断**）\n\n")
            f.write("> 来源：%s · 真人消息 %d 条 · 命中 %d 条\n"
                    "> **留哪条由人定**：写进 MEMORY 用 `python memory.py add MEMORY-<代号>.md \"一句话\"`\n\n"
                    % (rel(path), real, len(uniq)))
            for ts, t in uniq:
                f.write("- `%s`  %s\n" % (ts, t))
        print("\n候选已落盘 → %s（%d 条，%d 字）" % (out, len(uniq), sum(len(t) for _, t in uniq)))
    print("\n留哪条由人定；这里连「它算不算偏好」都没判。")


# ---- 关键词索引（三件套第 3 件，2026-11-30）----
# 只做**聚合**，不做判断：分型走词面规则，索引走词表匹配。改规则要改这里。
INDEX_KIND = [
    ("承诺", re.compile(r"答应|承诺|以后|下次|会再")),
    ("偏好·禁令", re.compile(r"不要|别[用再把]|禁止|不许|不准|一律|必须|要求|宁可")),
    ("教训", re.compile(r"错|翻车|纠正|别把|不该|不是")),
]
DEFAULT_TERMS = ["锚", "记忆", "名字", "压缩", "闸", "摘要", "盲测", "用户", "评分",
                 "会话", "索引", "日志", "偏好", "承诺"]


def _as_text(b):
    return b.decode("utf-8", "replace")


def render_index(path):
    """生成索引全文。**纯函数**：同一份 MEMORY 永远得到同一份索引 —— 闸就靠这个比对。"""
    raw = read_bytes(path)
    items = []
    for i, b in enumerate(_lines(raw), 1):
        t = _as_text(b).strip()
        if not t:
            continue
        # 2026-12-03 修：**只有 `- ` 开头的是条目**。
        # 原来把标题、`>` 引用、分节标题也算进来 → 索引声明 33 条，正文实际 30 条。
        # 而「索引=正文」那道闸两边都出自本函数，**永远绿**，抓不到这个错。
        if not t.startswith("- "):
            continue
        kind = "事实"
        for name, rx in INDEX_KIND:
            if rx.search(t):
                kind = name
                break
        items.append((i, t, kind))
    kinds = {}
    for _, _, k in items:
        kinds[k] = kinds.get(k, 0) + 1
    body = _as_text(raw)
    terms = list(DEFAULT_TERMS)
    for m in re.finditer(r"[A-Za-z][A-Za-z0-9_.-]{2,}", body):
        w = m.group(0)
        if w not in terms and len(w) <= 20:
            terms.append(w)
    out = ["# %s · 关键词索引" % os.path.basename(path).replace(".md", ""), ""]
    out.append("> **生成件，别手改**：`python memory.py index %s`。" % rel(path))
    out.append("> 只做聚合、不做判断 —— 分型按词面规则（承诺 / 偏好·禁令 / 教训 / 事实），索引按词表匹配。")
    out.append("> 行号 = MEMORY 文件里的物理行号（含标题行）。")
    out.append("")
    out.append("**共 %d 条 · %d 字**" % (len(items), sum(len(s) for _, s, _ in items)))
    out.append("")
    out.append("## 分型")
    out.append("")
    out.append("| 型 | 条数 |")
    out.append("|---|---|")
    for k, n in sorted(kinds.items(), key=lambda kv: -kv[1]):
        out.append("| %s | %d |" % (k, n))
    out.append("")
    out.append("## 关键词 → 行")
    out.append("")
    out.append("| 词 | 行号 |")
    out.append("|---|---|")
    for t in terms:
        ln = [i for i, s, _ in items if t in s]
        if ln:
            out.append("| `%s` | %s |" % (t, " ".join("L%d" % i for i in ln)))
    out.append("")
    out.append("## 按日期")
    out.append("")
    by = {}
    for i, s, _ in items:
        m = re.match(r"- (\d{4}-\d{2}-\d{2})", s)
        by.setdefault(m.group(1) if m else "（无日期）", []).append(i)
    for d, ln in sorted(by.items()):
        out.append("- **%s**：%d 条（L%d–L%d）" % (d, len(ln), ln[0], ln[-1]))
    out.append("")
    return "\n".join(out)


def index_path_of(path):
    return (path[:-3] if path.endswith(".md") else path) + "-索引.md"


def cmd_index(path, check=False):
    ip = index_path_of(path)
    want = render_index(path)
    if check:
        if not os.path.exists(ip):
            print("没有索引文件：%s（跑 python memory.py index %s）" % (rel(ip), rel(path)))
            return 3
        if _as_text(read_bytes(ip)).strip() != want.strip():
            print("索引与日志不一致 —— 跑 python memory.py index %s" % rel(path))
            return 1
        print("索引是最新的：%s" % rel(ip))
        return 0
    with io.open(ip, "w", encoding="utf-8", newline="\n") as f:
        f.write(want + "\n")
    print("已生成 %s（%d 行）" % (rel(ip), want.count("\n") + 1))
    return 0


def cmd_recall(reveal=False):
    """先答后查：3 问 + 从 MEMORY 抽 3 条旧账（答案藏着，--reveal 才给）。"""
    print("== 压后 3 问（先答，别翻文件）==")
    for i, q in enumerate(QUESTIONS, 1):
        print("  %d. %s" % (i, q))
    files = memory_files()
    if not files:
        print("\n（还没有 MEMORY 文件 —— 3 问只能凭上下文答）")
        return 0
    path = files[0]
    items = [(i, _as_text(b).strip()) for i, b in enumerate(_lines(read_bytes(path)), 1)
             if _as_text(b).strip().startswith("- ")]
    if not items:
        print("\n（%s 里还没有条目）" % rel(path))
        return 0
    # 同一天抽同一组（用日期做种子）：每次跑都换题，就没法对答案了
    pick = random.Random(int(time.strftime("%Y%m%d"))).sample(items, min(3, len(items)))
    print("\n== 今天的 3 条旧账（答案先不给）==")
    for i, s in pick:
        print("  L%d  %s  ← 这条讲什么？" % (i, s[:26] + ("…" if len(s) > 26 else "")))
    if reveal:
        print("\n== 答案 ==")
        for i, s in pick:
            print("  L%d  %s" % (i, s))
    print("\n答完把「自我题：对 N / 错 M」写进当天变更行；错 ≥2 就先把缺的补进 MEMORY。")
    return 0


def cmd_ask():
    print("== 压后 3 问（不查文件先答，答完再回 MEMORY 对）==")
    for i, q in enumerate(QUESTIONS, 1):
        print("  %d. %s" % (i, q))
    print("\n判据：错 ≥2 个 = 卡没长住 → 先把答案补进 MEMORY-<代号>.md，再谈别的。")
    print("不用闸：闸能判文件形状，判不了「人格有没有连住」。")
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == "add":
        if len(argv) < 3:
            print("用法：python memory.py add MEMORY-<代号>.md \"一句话\"")
            return 2
        p = argv[1] if os.path.isabs(argv[1]) else os.path.join(WS, argv[1])
        cmd_add(p, argv[2])
        return 0
    if cmd == "sig":
        if len(argv) < 2:
            print("用法：python memory.py sig MEMORY-<代号>.md")
            return 2
        p = argv[1] if os.path.isabs(argv[1]) else os.path.join(WS, argv[1])
        fp = sig(p)
        print("已签名 %s：%d 行 · sha %s" % (rel(p), fp["lines"], fp["sha256"]))
        return 0
    if cmd == "check":
        return cmd_check()
    if cmd == "ask":
        return cmd_ask()
    if cmd == "index":
        if len(argv) < 2:
            print("用法：python memory.py index MEMORY-<代号>.md [--check]")
            return 2
        p = argv[1] if os.path.isabs(argv[1]) else os.path.join(WS, argv[1])
        return cmd_index(p, "--check" in argv[2:])
    if cmd == "grep":
        rest = argv[1:]
        if len(rest) < 2:
            print("用法：python memory.py grep <日志.zip|.jsonl> <词> [词…] [--ctx 60] [--max 8]")
            return 2
        p_arg = rest[0] if os.path.isabs(rest[0]) else os.path.join(WS, rest[0])
        if rest[0] == "--live":
            try:
                import logindex as _li
                _lp = _li.live_log()
            except Exception:
                _lp = None
            if not _lp:
                print("找不到本会话日志（要 DSH_HOME + DSH_SESSION_ID）")
                return 2
            p_arg = _lp
            rest = ["--live"] + rest[1:]
            # 2026-12-02：**`--live` 就先增量**（0.0–0.3 秒）。原来只打「索引建于 N 分钟前」，
            # 实测同一个查询「族谱能改」：陈旧索引返回 **0 条**、更新后 **3 条** ——
            # 「静默漏」比「慢」危险得多，而增量成本已经被压到 0.3 秒以下。
            try:
                import subprocess as _sp
                _sp.run([sys.executable, "logindex.py", "--live"], cwd=WS,
                        capture_output=True, timeout=120)
            except Exception:
                pass
        words, ctx, mx = [], 60, 8
        i = 1
        while i < len(rest):
            if rest[i] == "--ctx" and i + 1 < len(rest):
                ctx = int(rest[i + 1]); i += 2
            elif rest[i] == "--max" and i + 1 < len(rest):
                mx = int(rest[i + 1]); i += 2
            else:
                words.append(rest[i]); i += 1
        return cmd_grep(p_arg, words, ctx=ctx, maxhits=mx)
    if cmd == "recall":
        return cmd_recall("--reveal" in argv[1:])
    if cmd == "mine":
        if len(argv) < 2:
            print("用法：python memory.py mine <日志.zip|.jsonl> [--limit N] [--out 候选.md] [--filter 词…]")
            return 2
        p = argv[1] if os.path.isabs(argv[1]) else os.path.join(WS, argv[1])
        limit, out, filters = 20, None, []
        rest = argv[2:]
        i = 0
        while i < len(rest):
            if rest[i] == "--limit" and i + 1 < len(rest):
                limit = int(rest[i + 1])
                i += 2
            elif rest[i] == "--out" and i + 1 < len(rest):
                out = rest[i + 1]
                i += 2
            elif rest[i] == "--filter":
                i += 1
                while i < len(rest) and not str(rest[i]).startswith("--"):
                    filters.append(rest[i]); i += 1
            else:
                i += 1
        cmd_mine(p, limit, out, filters=filters)
        return 0
    print("不认识的命令：%s（只有 add / sig / check / ask / mine）" % cmd)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
