# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 logindex.py（sha256:83c2c181）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""logindex.py —— **存档检索**：会话日志的全文索引与两种召回（时间邻近 / 话题相关）。

**最常用的一件：看你自己刚才干了什么。**
  `--recent N`（最近几小时，不用关键词）· `--window -2h --by-turn`（压后第一步：回原文）
  · `--recall`（按你最近一句话去翻旧账，只给指针）· `--find <词>`（全库搜）

**和宿主的五个只读跨会话工具是分工，不是替代**（session_search / session_event_search /
session_event_read / session_trace / session_event_trace，背后是 dsh-session-query-sqlite 的 FTS5）：
  · **看自己 / 按时间看 / 按轮次看** → 用本脚本（--recent / --window / --by-turn）
  · **跨会话按关键词找** → 两边都行，宿主工具更省事
  · **离线（没有 DSH 的机器）+ 分叉判定（--defork，轮次号是主信号）** → 只有本脚本能做

为什么（2026-12-02 实测）：`memory.py grep` 对导出是**流式全扫**——
222.8 MB 的 `session.v4.jsonl`，一次查询 **5.3–5.5 秒**，而且每查一次都要重扫。
按 11-18 至今 14 天 222 MB（≈16 MB/天）推，3 个月后一次查询约 35 秒。
**这不属于「向量 vs 词面」那个争议** —— 那说的是「找得准不准」，这里是「找得快不快」，
索引的正确解是 sqlite FTS5，不是向量。

用法：
    python logindex.py <日志.zip|.jsonl> [--db PATH] [--snippet 300] [--limit N]
    python logindex.py <日志> --check      # 只报现状（行数 / 体积 / 上次入库到哪）

判据：
    · 入库是**增量**的：`meta.last_line` 记到哪，下次只扫新增；
    · snippet 只存**前 N 字**（默认 300）+ `byte_offset`，命中后按偏移**回读原文**，
      不把 222 MB 塞进索引；
    · 只 print 三行 summary —— **扫描在子进程里，不进模型上下文**。
"""
import argparse
import io
import json
import os
import re
import sqlite3
import sys
import time
import zipfile


try:                                     # ① 3.14 起内建
    import compression.zstd as _ZSTD_BUILTIN
except Exception:
    _ZSTD_BUILTIN = None
try:                                     # ② 第三方兜底（可选增强）
    import zstandard as _ZSTD_PKG
except Exception:
    _ZSTD_PKG = None


class _NoZstd(Exception):
    """读 .zstd 的三种来源都不可用。"""


def zstd_open(path, mode="rb"):
    """按「内建 → 第三方 → 报错说明」三档打开 .zstd。"""
    if _ZSTD_BUILTIN is not None:
        return _ZSTD_BUILTIN.open(path, mode)
    if _ZSTD_PKG is not None:
        import contextlib
        raw = open(path, mode)
        try:
            # zstandard 的流式 reader 逐帧解压，语义与 ZstdFile 等价
            reader = _ZSTD_PKG.ZstdDecompressor().stream_reader(raw, read_across_frames=True)
            return contextlib.closing(reader)
        except Exception:
            raw.close()
            raise
    raise _NoZstd("读 .zstd 需要 `compression.zstd`（Python 3.14+）或 `pip install zstandard`；"
                  "两者都没有时，只能用未压缩的 .jsonl 导出。")


def default_db(src):
    """索引落点：`.tmp/logidx/<源名>.db`。

    2026-12-02 定：索引是**可重建的派生件**（像 `文件清单.md` / 结论索引），
    建一次 6 秒 —— 所以不放根目录、不进 git；`.tmp` 被清也不心疼。
    """
    base = os.path.basename(src).rsplit(".", 1)[0]
    if base.startswith("session.v4"):
        # 活日志文件名永远叫 session.v4.jsonl → 用**父目录名（会话 id）**区分
        base = os.path.basename(os.path.dirname(os.path.abspath(src)))
    base = re.sub(r"[^\w.-]+", "_", base)[:64] or "log"
    d = os.path.join(".tmp", "logidx")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, base + ".db")



def live_log():
    """本会话**正在写**的日志（不必等用户导出）。

    2026-12-02 实测：`~/.dsh/sessions/<编码工作区>/<session-id>/session.v4.jsonl.zstd`
    —— 当时 80.1 MB 且 mtime 就是"现在"；`compression.zstd.ZstdFile` 能连读多帧，
    全量解压 **233.3 MB / 1.9 秒**（一次性 `decompress()` 只解第一帧，那是坑）。
    """
    home = os.environ.get("DSH_HOME")
    sid = os.environ.get("DSH_SESSION_ID") or ""
    if not home or not sid:
        return None
    import glob
    for p in glob.glob(os.path.join(home, "sessions", "*", sid, "session.v4.jsonl.zstd")):
        return p
    return None



def _iter_frames(path, start=0):
    """从**压缩字节偏移** start 起逐帧解压 `.zstd`，产出 (帧起始, 帧结束, 解出的字节)。

    为什么需要它（2026-12-02）：`--live` 原来每次都解压整份 80 MB（8.6 秒），而日志是
    **只追加**的。真增量必须按**压缩帧**续读 —— 「解完再按行号跳过」还是全解。
    注意：`get_frame_size()` 只能对**缓冲切片**调用；对整份文件调用是 O(n²)（今天踩过）。
    """
    if _ZSTD_BUILTIN is None:
        # 第三方 zstandard 没有 get_frame_size 的等价物；用 stream_reader 全解再切片会失真，
        # 所以这里**明确降级**：逐帧偏移模式只在内建可用时提供。
        raise _NoZstd("逐帧偏移读法需要 `compression.zstd`（Python 3.14+）；"
                      "若只有第三方 zstandard，请用整份读法（不带 --from）。")
    _z = _ZSTD_BUILTIN
    pos = start
    buf = b""
    with open(path, "rb") as f:
        f.seek(start)
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                while buf:
                    try:
                        n = _z.get_frame_size(buf)
                    except Exception:
                        break
                    if not n or n > len(buf):
                        break
                    yield pos, pos + n, _z.decompress(buf[:n])
                    pos += n
                    buf = buf[n:]
                return
            buf += chunk
            while True:
                try:
                    n = _z.get_frame_size(buf)
                except Exception:
                    n = 0
                if not n or n > len(buf):
                    break
                yield pos, pos + n, _z.decompress(buf[:n])
                pos += n
                buf = buf[n:]

def iter_lines(path):
    """流式产出 (行号, byte_offset, 行文本)。zip 里取根级 session.v4.jsonl。"""
    if path.lower().endswith(".zip"):
        zf = zipfile.ZipFile(path)
        names = [n for n in zf.namelist()
                 if n.endswith("session.v4.jsonl") and "/" not in n]
        if not names:
            raise SystemExit("zip 里没有根级 session.v4.jsonl：%s" % path)
        f = zf.open(names[0])
    elif path.lower().endswith(".zstd"):
        f = zstd_open(path, "rb")        # 内建 3.14+ / 第三方 zstandard 均可
    else:
        f = io.open(path, "rb")
    off = 0
    for i, raw in enumerate(f, 1):
        yield i, off, raw
        off += len(raw)


def text_of(o):
    """一条事件里的可读文本：message.content / content / text 三处都试。"""
    d = o.get("data") or {}
    parts = []
    m = d.get("message")
    if isinstance(m, dict) and m.get("content"):
        parts.append(_blocks(m["content"]))
    if d.get("content"):
        parts.append(_blocks(d["content"]))
    if d.get("text"):
        parts.append(str(d["text"]))
    return " ".join(x for x in parts if x)


def _blocks(c):
    """与 `memory.py` 的 `_text_of` **同一口径**：不看 block 类型，一律取 `text` 字段。

    2026-12-02 教训：我第一版只收 `type == "text"`，而 `assistant/message` 里
    **reasoning 10,890 块 / text 只有 2,274 块** —— 于是索引比流式**漏 33%**
    （雪风 68 vs 101）。**两条路必须给同一个答案**，否则「快」是用「漏」换来的。
    """
    if isinstance(c, str):
        return c
    out = []
    if isinstance(c, list):
        for b in c:
            if isinstance(b, dict):
                out.append(b.get("text") or "")
            elif isinstance(b, str):
                out.append(b)
    return " ".join(x for x in out if x)


# ===== 2026-12-02 新增：`--all` 全库（用户「不是也能看其它会话日志吗」）=====
# 背景：`logindex.py [src]` 本来就接受**任意一份**日志（`--live` 只是"我自己这份"的快捷方式），
# 但**没有"一次覆盖全部会话"的入口** —— 78 份日志（17 主 + 61 子代理）要一份份手动跑。
# 实现取舍（零风险版）：**一份日志一个 db**，复用已验证的单份逻辑（子进程调用自身），
# 不改进表结构 —— 跨库查询在 Python 里合并后按时间排序。
# 首次全库约 20 秒（147 MB），之后按各库 meta 增量，秒级。
def _all(a):
    import glob as _g
    import subprocess as _sp
    logs = sorted(_g.glob(os.path.expanduser(
        os.path.join("~", ".dsh", "sessions", "*", "*", "session.v4.jsonl.zstd"))))
    if not logs:
        print("没找到会话日志（~/.dsh/sessions/*/*/session.v4.jsonl.zstd）")
        return 2
    print("== 全库索引：%d 份会话日志 ==" % len(logs))
    for i, lp in enumerate(logs, 1):
        sid = os.path.basename(os.path.dirname(lp))
        db = os.path.join(".tmp", "logidx", sid + ".db")
        os.makedirs(os.path.dirname(db), exist_ok=True)
        r = _sp.run([sys.executable, os.path.abspath(__file__), lp, "--db", db,
                     "--snippet", str(a.snippet)],
                    capture_output=True, text=True, encoding="utf-8", errors="replace")
        ok = "ok" if r.returncode == 0 else "FAIL(%d)" % r.returncode
        if i % 10 == 0 or i == len(logs) or r.returncode != 0:
            print("  [%d/%d] %-24s %s" % (i, len(logs), sid[:24], ok))
    print("== 全库索引完成 ==")
    if a.users:
        return _users_all(a)
    if a.find:
        return _find_all(a)
    return 0


def _users_all(a):
    """只列真人用户消息（`source.kind == "user"`），替代 `memory.py mine` 的主力用法。

    2026-12-02：用户指出「logindex 查活日志能直接替代 mine」—— 对。
    `mine` 那份 172MB zip 里的 `source.kind` 是 user / time-context / watch-together /
    agent-instructions，**全是 DSH 概念**，就是会话日志导出；logindex 已覆盖同一批数据，
    而且是**增量**。所以这条查询取代它，zip 那条路只留作离线兜底。
    """
    import glob as _g
    import sqlite3 as _sq
    hits = []
    for db in sorted(_g.glob(os.path.join(".tmp", "logidx", "*.db"))):
        sid = os.path.basename(db)[:-3]
        try:
            c = _sq.connect(db)
            sql = "SELECT ts, snip FROM ev WHERE typ='user/message' AND kind='user'"
            args = ()
            if a.find:
                _frag, args = snip_where(c, a.find)
                sql += " AND " + _frag
            for ts, snip in c.execute(sql + " ORDER BY ts", args):
                s = " ".join((snip or "").split())
                if not s or s.startswith("<") or "system-reminder" in s[:40]:
                    continue
                hits.append((ts or 0, sid, s))
        except Exception:
            continue
    hits.sort(reverse=True)
    lim = a.limit or 30
    print("== 全库真人消息：%d 条%s（时间倒序前 %d）=="
          % (len(hits), ("含「%s」" % a.find) if a.find else "", min(lim, len(hits))))
    for ts, sid, s in hits[:lim]:
        hm = time.strftime("%m-%d %H:%M", time.localtime((ts or 0) / 1000.0))
        print("  %s %-10s %s" % (hm, sid[:10], s[:96]))
    return 0


# 注入件前缀（这些文本天然重复，不能当分叉证据）
TEMPLATE_PREFIX = ("[一起看", "<system-reminder>", "[model changed", "(empty message)",
                   "[信箱·", "[storyboard", "【压后", "【收尾", "【一起看",
                   # 2026-12-03 加：压缩检查点是**平台注入**，天然每轮重复 —— 它长得像"同一起点"
                   "This is an automatically generated checkpoint",
                   "This is an automatically generated summary",
                   "<available_skills>", "[handoff]", "【信箱")

FORK_FOLLOW = 6          # 起点之后要比对几步
FORK_HIT = 4             # 至少几步内容也重合才算一次分叉


def _norm(text):
    """归一化：去空白、截断，只留可比对的部分"""
    s = " ".join(str(text or "").split())
    return s[:400]


def _msg_text(d):
    c = d.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(x.get("text", "") for x in c if isinstance(x, dict))
    return ""


def _defork(path):
    """读原始日志，返回 (统计, 分叉候选列表)。不写索引，只做推断。"""
    import hashlib
    import json as _json
    _z = _ZSTD_BUILTIN

    evs = []          # [(seq, type, norm_text)]
    turns = []        # [(seq, turn)]   —— 轮次号是 rewind 的**主信号**
    with _z.open(path, "rb") as f:
        for line in f:
            try:
                ev = _json.loads(line)
            except Exception:
                continue
            ty = ev.get("type")
            d = ev.get("data") or {}
            if ty == "turn/start":
                tn = d.get("turn")
                if isinstance(tn, int):
                    turns.append((ev.get("seq") or 0, tn))
                continue
            if ty == "user/message":
                txt = _norm(_msg_text(d))
            elif ty == "assistant/message":
                txt = _norm(_msg_text(d))
            else:
                continue
            if not txt:
                continue
            evs.append((ev.get("seq") or 0, ty, txt))

    # **主信号：轮次号是否回退或重复**（rewind = 回到同一轮重跑）
    tnum = [n for _, n in turns]
    back = [(turns[i - 1], turns[i]) for i in range(1, len(turns)) if turns[i][1] <= turns[i - 1][1]]
    turn_stat = {"n": len(turns), "min": min(tnum) if tnum else 0, "max": max(tnum) if tnum else 0,
                 "backward": len(back)}

    # 只拿「自由文本」的 user/message 当起点（排除注入件）
    starts = []
    for i, (seq, ty, txt) in enumerate(evs):
        if ty != "user/message":
            continue
        if any(txt.startswith(pre) for pre in TEMPLATE_PREFIX):
            continue
        if len(txt) < 8:
            continue
        starts.append((i, seq, hashlib.md5(txt.encode("utf-8")).hexdigest(), txt))

    by_hash = {}
    for i, seq, h, txt in starts:
        by_hash.setdefault(h, []).append((i, seq, txt))

    cands = []
    for h, group in by_hash.items():
        if len(group) < 2:
            continue
        # 对每一对出现，比对「起点之后 FORK_FOLLOW 条」的重合度
        for a in range(len(group)):
            for b in range(a + 1, len(group)):
                i1, s1, txt1 = group[a]
                i2, s2, txt2 = group[b]
                # 尾部比对也要排除模板：否则 `<system-reminder>` 互相匹配，全是假分叉
                # （2026-12-03 实测：不排除时报 9 个候选，全部来自压缩检查点 + 系统注入）
                def _free(lst):
                    return [(ty, x) for ty, x in lst
                            if not any(x.startswith(pre) for pre in TEMPLATE_PREFIX)]
                tail1 = _free([(t, x) for _, t, x in evs[i1 + 1:i1 + 1 + FORK_FOLLOW * 2]])
                tail2 = _free([(t, x) for _, t, x in evs[i2 + 1:i2 + 1 + FORK_FOLLOW * 2]])
                tail1 = tail1[:FORK_FOLLOW]
                tail2 = tail2[:FORK_FOLLOW]
                hit = sum(1 for x in tail1 if x in tail2)
                if hit >= FORK_HIT:
                    cands.append({"seq": s2, "from_seq": s1, "text": txt1[:70],
                                  "follow_hit": hit, "follow_n": len(tail1),
                                  "tail": [x[1][:60] for x in tail2[:3]]})
    # 给候选补上各自的轮次号，供人一眼定性
    def turn_of(seq):
        cur = None
        for s, n in turns:
            if s <= seq:
                cur = n
            else:
                break
        return cur

    for c in cands:
        c["turn_from"] = turn_of(c["from_seq"])
        c["turn_to"] = turn_of(c["seq"])
    return ({"events": len(evs), "starts": len(starts),
             "dup_free": sum(1 for g in by_hash.values() if len(g) > 1), "turn": turn_stat}, cands)


def _defork_cmd(a):
    path = live_log()
    if not path or not os.path.exists(path):
        print("defork：读不到本会话日志")
        return 2
    stat, cands = _defork(path)
    print("== rewind 分叉探测（双条件：同起点 + 其后 %d 步重合 ≥%d）==" % (FORK_FOLLOW, FORK_HIT))
    ts = stat["turn"]
    print("  事件 %d 条 · 自由文本起点 %d 个 · 内容重复的自由文本 %d 组"
          % (stat["events"], stat["starts"], stat["dup_free"]))
    print("  已排除：注入件 %d 类前缀（nudge / system-reminder / 压缩检查点 / 信箱 …）" % len(TEMPLATE_PREFIX))
    print("\n  【主信号】轮次号：%d 条 · %d…%d · **回退/重复 %d 处**"
          % (ts["n"], ts["min"], ts["max"], ts["backward"]))
    if ts["backward"] == 0:
        print("  → 轮次严格递增 ⇒ **从未 rewind**（内容候选一律视为「重发」，不是分叉）")
    else:
        print("  → 有 %d 处轮次回退 ⇒ **确实 rewind 过**，重新执行的是那些轮次" % ts["backward"])

    print("\n  【辅证】内容重合候选 %d 个（只提候选，定性看上面的轮次）:" % len(cands))
    if not cands:
        print("    无")
    for c in cands[:10]:
        gap = (c["turn_to"] - c["turn_from"]) if (c["turn_to"] and c["turn_from"]) else None
        verdict = ("**轮次回退 → 像 rewind**" if (ts["backward"] and gap is not None and gap <= 0)
                   else "轮次连续 → 更像同一句话被重发")
        print("    seq %d(turn %s) → %d(turn %s) · 其后 %d/%d 步重合 · 「%s」"
              % (c["from_seq"], c["turn_from"], c["seq"], c["turn_to"],
                 c["follow_hit"], c["follow_n"], c["text"]))
        print("        %s" % verdict)
    return 0


def _parse_hhmm(s, base_day=None):
    """'10:30' / '-90m' / '2h' → epoch 秒"""
    import time as _t
    s = (s or "").strip()
    m = re.fullmatch(r"-(\d+)([mh])", s)
    if m:
        n = int(m.group(1))
        return _t.time() - n * (60 if m.group(2) == "m" else 3600)
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", s)
    if m:
        lt = _t.localtime()
        return _t.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday,
                          int(m.group(1)), int(m.group(2)), 0, 0, 0, -1))
    raise ValueError("时间写法要 'HH:MM' 或 '-Nm'/'-Nh'：%s" % s)


def _window_cmd(a):
    """按时间窗取事件；--full 出全文，--by-turn 按轮次串。

    轮次的近似口径：**每条 user/message 开始一个新轮次**（DB 里没有 turn 列，
    但压缩遮蔽的正是「一段对话」，按用户发言切分与真实轮次高度一致）。
    """
    import glob as _g
    import sqlite3 as _sq
    import time as _t
    w = str(a.window).strip()
    # 三种写法：`-90m` / `-2h`（最近 N 分钟/小时）· `HH:MM-HH:MM`（当日区间）
    m = re.fullmatch(r"-(\d+)([mh])?", w)
    if m:
        n = int(m.group(1))
        t1 = _t.time()
        t0 = t1 - n * (3600 if (m.group(2) or "m") == "h" else 60)
        to_s = "now"
    else:
        try:
            frm_s, to_s = w.split("-", 1)
        except ValueError:
            print("window 要写成 `-90m` 或 `10:30-11:10`")
            return 2
        try:
            t0 = _parse_hhmm(frm_s)
        except ValueError:
            print("起时间写法不对：%s" % frm_s)
            return 2
        try:
            t1 = _parse_hhmm(to_s) if to_s.strip() else _t.time()
        except ValueError:
            print("止时间写法不对：%s" % to_s)
            return 2
    if t0 > t1:
        t0, t1 = t1, t0
    lo, hi = int(t0 * 1000), int(t1 * 1000)

    rows = []
    dbs = [a.db] if getattr(a, "db", "") else sorted(_g.glob(os.path.join(".tmp", "logidx", "*.db")))
    for db in dbs:
        try:
            c = _sq.connect(db)
            for ts, seq, typ, kind, snip in c.execute(
                    "SELECT ts, seq, typ, kind, snip FROM ev WHERE ts BETWEEN ? AND ? ORDER BY seq",
                    (lo, hi)):
                rows.append((ts or 0, seq or 0, typ or "", kind or "", snip or ""))
        except Exception:
            continue
    rows.sort()
    if not rows:
        print("== %.0f–%.0f 之间没有事件（试试更宽的窗，或先 `--live`/`--all` 追平索引）==" % (t0, t1))
        return 0

    tw = (len(rows), os.path.basename(dbs[0])[:20]) if len(dbs) == 1 else (len(rows), "%d 库" % len(dbs))
    print("== 时间窗 %s–%s：%d 条事件（%s）==" % (a.window, to_s or "now", tw[0], tw[1]))

    def one(r):
        ts, seq, typ, kind, snip = r
        hm = time.strftime("%H:%M:%S", time.localtime(ts / 1000.0))
        body = snip if a.full else " ".join(snip.split())[:110]
        return "  %s seq%-7d %-18s %s" % (hm, seq, (typ + ("/" + kind if kind else ""))[:18], body)

    if a.by_turn:
        turn = 0
        for r in rows:
            if r[2] == "user/message" and (r[3] == "user" or not r[3]):
                turn += 1
                print("\n-- 轮次 %d --" % turn)
            print(one(r))
    else:
        for r in rows:
            print(one(r))
    if not a.full:
        print("\n（只显示前 110 字；要全文加 `--full`，按轮次加 `--by-turn`）")
    return 0


def _recent_all(a):
    """按时间倒序列事件，**不需要任何关键词**（2026-12-02，用户「补」）。

    为什么需要它：压缩丢的不是事实，是**索引线索** —— 压完之后我知道"发生过很多事"，
    但想不起该 grep 什么词，`--find` 就无从下手。这个入口只按时间窗扫，
    让"最近几小时发生了什么"不依赖记忆。
    判据：**线索断了就查不到，所以必须有一个不依赖线索的入口。**
    """
    import glob as _g
    import sqlite3 as _sq
    hours = float(a.recent) if a.recent else 2.0
    # **先自我增量**：不刷的话看到的全是旧索引（实测第一次跑就是 0 条）。
    # 只刷本会话（`--live` 能定位到自己那份）；其它会话要手动 `--all`。
    _note_shown = False
    try:
        import subprocess as _sp
        _r = _sp.run([sys.executable, os.path.abspath(__file__), "--live"],
                     capture_output=True, timeout=120)
        _note_shown = b"\xe6\x96\xb0\xe5\xa2\x9e" in (_r.stdout or b"")   # 「新增」
    except Exception:
        _note_shown = False
    # 2026-12-03（用户问「用户能注意到吗」）：索引体积原来只在 `--live`/`--db` 的输出里，
    # 而 `--recent` 用 capture_output 吃掉了它 —— **用户永远看不到磁盘上多出来的那几十 MB**。
    # 在真正建/长索引的这一次说出来，之后不重复。
    if _note_shown:
        try:
            import glob as _g0
            _sid0 = (os.environ.get("DSH_SESSION_ID") or "").strip()
            _pat = os.path.join(".tmp", "logidx", ("%s.db" % _sid0) if _sid0 else "*.db")
            _hits = [q for q in _g0.glob(_pat) if os.path.exists(q)]
            if _hits:
                _bsz = os.path.getsize(_hits[0])
                print("（索引已更新：%.1f MB · 落在 .tmp/logidx/ · **可随时删，下次会重建**）"
                      % (_bsz / 1048576.0))
        except Exception:
            pass
    cutoff = (time.time() - hours * 3600) * 1000
    rows = []
    for db in sorted(_g.glob(os.path.join(".tmp", "logidx", "*.db"))):
        sid = os.path.basename(db)[:-3]
        try:
            c = _sq.connect(db)
            for ts, typ, snip in c.execute(
                    "SELECT ts, typ, snip FROM ev WHERE ts >= ? ORDER BY ts DESC", (cutoff,)):
                rows.append((ts or 0, sid, typ, snip or ""))
        except Exception:
            continue
    rows.sort(reverse=True)
    lim = a.limit or 30
    print("== 最近 %.1f 小时：%d 条事件（跨 %d 个会话库，时间倒序前 %d）=="
          % (hours, len(rows), len({r[1] for r in rows}), min(lim, len(rows))))
    for ts, sid, typ, snip in rows[:lim]:
        hm = time.strftime("%m-%d %H:%M", time.localtime(ts / 1000.0))
        s = " ".join(snip.split())[:88]
        print("  %s %-10s %-16s %s" % (hm, sid[:10], typ[:16], s))
    return 0


try:                                     # 可选增强：装了 jieba 就用真分词
    import jieba as _jieba              # noqa: F401
    _HAS_JIEBA = True
except Exception:                        # 没装 / 装了但初始化失败，都安静降级
    _jieba = None
    _HAS_JIEBA = False


_MODE = []                                # 最近一次抽词用的是哪一档


def _zh_keywords(text, k=6):
    """粗抽关键词，不引第三方分词。

    规则（都是可解释的）：
      · ASCII / 数字串（长度 ≥3）：BV 号、文件名、版本、英文术语 —— 命中率最高
      · 中文 2 字组合：按字频排，取出现 ≥2 次且不在停用词里的
    判据：**词抽歪了要看得出来** —— 所以调用方会把词打出来。
    """
    text = str(text or "")
    kw = []
    for m in re.finditer(r"[A-Za-z][A-Za-z0-9_\-\.]{2,}|[A-Za-z0-9]{3,}", text):
        w = m.group(0)
        if w.lower() not in ("the", "and", "for", "this", "that", "with"):
            kw.append(w)
    stop = set("的了是我你他她它这那有在和与就不都也很还个上下来去到说要想会因为所以但是如果"
               "然后现在可以什么怎么这样那样我们他们你们一个没有已经或者就是".replace(" ", ""))
    zh = re.sub(r"[^\u4e00-\u9fff]", "", text)
    if _HAS_JIEBA and zh:
        # 真分词：只留 ≥2 字的词，按出现频次与长度排（更长的词信息量通常更大）
        _freq = {}
        try:
            for w in _jieba.cut(zh):
                w = str(w).strip()
                if len(w) < 2 or any(ch in stop for ch in w):
                    continue
                _freq[w] = _freq.get(w, 0) + 1
        except Exception:
            _freq = {}
        for w, n in sorted(_freq.items(), key=lambda x: (-x[1], -len(x[0]))):
            kw.append(w)
        _MODE.append("jieba")
        _out, _seen = [], set()
        for w in kw:
            if w in _seen:
                continue
            _seen.add(w)
            _out.append(w)
        return _out[:k]
    _MODE.append("2-gram")
    # 2026-12-03：**只用 2 字组合**。
    # 试过 4/3/2 字「长词优先」—— 滑窗切出来的是 `做的是自` `回什么时` 这种非词，
    # 召回反而更差。**宁可碎一点，让下游的稀有度过滤去筛**（实测 2 字能召回对的东西）。
    freq = {}
    for i in range(len(zh) - 1):
        g = zh[i:i + 2]
        if g[0] in stop or g[1] in stop:
            continue
        freq[g] = freq.get(g, 0) + 1
    # 2026-12-03：**不再要求出现 ≥2 次** —— 一段话里 2 字组合几乎都只出现一次，
    # 那条限制会把中文关键词全滤掉（实测只剩 ASCII 的 `logindex`）。
    # 交给下游的「稀有度过滤」去筛：命中 >200 的丢掉，剩下的自然是有区分度的。
    for g, n in sorted(freq.items(), key=lambda x: (-x[1], -len(x[0]))):
        kw.append(g)
    # 去重保序，取前 k
    out, seen = [], set()
    for w in kw:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out[:k]


def _first_user_text(sid, last=False):
    # last=False → 开头几条（这一场在干什么）；last=True → 最后一条（你现在在问什么）
    # 默认用 last：召回的價值在对得上「当前问题」，不是开场白。
    """从本会话日志里取真人消息（跳过时间注入等模板件）。"""
    import glob as _g
    path = ""
    for f in _g.glob(os.path.expanduser("~/.dsh/sessions/*/%s/session*.zstd" % (sid or "*"))):
        path = f
        break
    if not path and sid:
        for f in _g.glob(os.path.expanduser("~/.dsh/sessions/*/*/session*.zstd")):
            if sid in f:
                path = f
                break
    if not path:
        return ""
    import json as _j
    _z = _ZSTD_BUILTIN
    parts, n = [], 0
    try:
        with _z.open(path, "rb") as f:
            for line in f:
                if b"user/message" not in line:
                    continue
                try:
                    ev = _j.loads(line)
                except Exception:
                    continue
                if ev.get("type") != "user/message":
                    continue
                d = ev.get("data") or {}
                c = d.get("content")
                txt = c if isinstance(c, str) else "".join(
                    x.get("text", "") for x in (c or []) if isinstance(x, dict))
                txt = " ".join((txt or "").split())
                if len(txt) < 8:
                    continue
                # 跳过注入件（时间注入 / 系统提醒 / 锚的通知）
                if txt.startswith(("Time sampled", "Elapsed since", "Browser time zone",
                                   "<system-reminder>", "【压后", "【收尾", "[一起看",
                                   "This is an automatically generated")):
                    continue
                parts.append(txt[:400])
                n += 1
                if not last and n >= 3:
                    break
    except Exception:
        return ""
    return parts[-1] if last and parts else " ".join(parts)


def _recall_cmd(a):
    import glob as _g
    import sqlite3 as _sq
    sid = os.environ.get("DSH_SESSION_ID", "")
    text = a.query or _first_user_text(sid, last=not a.first)
    if not text:
        print("== 开工召回：拿不到本会话的第一句（DSH_SESSION_ID=%s）==" % (sid or "空"))
        print("   可以手动给：python logindex.py --recall --query \"一句话描述你在找什么\"")
        return 2
    kws = _zh_keywords(text, k=a.limit or 12)
    if not kws:
        print("== 开工召回：这段话里没抽出可用关键词（太短或全是虚词）==")
        return 2
    label = "本会话第一句" if a.first else "你最近问的一句"
    print("== 话题相关召回（%s：%s…）==" % (label, text[:60].replace("\n", " ")))
    # 2026-12-03：**把「这次用哪一档抽词」打出来** —— 降级要写在输出里，别只写在注释里。
    _mode = (_MODE[-1] if _MODE else "?")
    print("   抽词方式：%s" % ("**jieba 分词**" if _mode == "jieba"
                              else "**2-gram（未装 jieba，可能含碎片）**"))
    print("   抽到的词：%s" % " / ".join(kws))

    dbs = []
    for db in sorted(_g.glob(os.path.join(".tmp", "logidx", "*.db"))):
        try:
            dbs.append((os.path.basename(db)[:-3].replace("session-", ""), _sq.connect(db)))
        except Exception:
            continue
    # 判据：**概念命中的两头都要砍** ——
    #   · 太多（>200）：没有区分度，搜了等于没搜
    #   · 太少（<2）：2-gram 滑窗切出来的偶然组合（实测出过「道能 / 看自 / 志吗」），
    #     拿去全库搜既搜不到又白花时间（一次 --recall 4.4 秒，多半花在这些词上）
    too_common, too_rare, used = [], [], []
    _kw_count = {}
    for kw in kws:
        cnt = 0
        for _dsid, c in dbs:
            try:
                _frag, _args = snip_where(c, kw)
                _csql = ("SELECT count(*) FROM ev WHERE " + _frag + " "
                         + ("" if a.in_tool else "AND typ IN ('user/message','assistant/message') "))
                cnt += c.execute(_csql, _args).fetchone()[0]
            except Exception:
                pass
            if cnt > 200:
                break
        _kw_count[kw] = cnt
        if cnt > 200:
            too_common.append(kw)
        elif cnt < 2:
            too_rare.append(kw)
        else:
            used.append(kw)
    if too_common:
        print("   太泛、已跳过（全库命中 >200）：%s" % " / ".join(too_common))
    if too_rare:
        print("   太稀有、已跳过（全库命中 <2，像是 2-gram 切出来的碎片）：%s" % " / ".join(too_rare))
    if not used:
        print("   剩下的词全被判定为太泛 —— 换个说法，或直接 `--find <具体词>`")
        return 2
    # 2026-12-03：**2-gram 滑窗抽不出词边界**（实测出过「道能 / 看自 / 志吗」这类碎片，
    # 全库命中 11–40，跟真词「用锚」25 无法用频次区分）。没有分词库时能做两件事：
    #   ① **限条数**：最多 4 个，按（长度, 全库命中）排，少而准优于多而杂
    #   ② **标嫌疑**：命中 <50 的 2 字词，提示可能是碎片 —— 别让人以为它准
    used.sort(key=lambda w: (-len(w), -_kw_count.get(w, 0)))
    _suspect = [w for w in used if len(w) == 2 and _kw_count.get(w, 0) < 50]
    used = used[:4]
    print("   实际用于检索：%s" % " / ".join(used))
    if _suspect:
        print("   ⚠ 其中 %s 全库命中 <50，可能是 2-gram 碎片（分词库缺失时的已知误差）"
              % " / ".join(w for w in _suspect if w in used))
    kws = used

    hits = {}
    for dsid, c in dbs:
        for kw in kws:
            try:
                # 2026-12-03：**召回默认不搜工具输出**。实测关键词命中里 tool/result 占 52%，
                # 而工具输出中位占字数 37%（文件 dump / JSON / 日志）—— 匹配到那里证据很弱。
                # 判据：**两种检索、两种默认** —— 召回要精度（只搜人话），`--find` 要召回率（全搜）。
                _frag, _args = snip_where(c, kw)
                _sql = ("SELECT ts, typ, snip FROM ev WHERE " + _frag + " "
                        + ("" if a.in_tool else "AND typ IN ('user/message','assistant/message') ")
                        + "ORDER BY ts DESC LIMIT 40")
                rows = c.execute(_sql, _args).fetchall()
            except Exception:
                continue
            for ts, typ, snip in rows:
                key = (dsid, (snip or "")[:60])
                cur = hits.get(key)
                score = (cur[0] if cur else 0) + 1
                if not cur or ts > cur[1]:
                    hits[key] = (score, ts or 0, dsid, typ, snip, kw)
    if not hits:
        print("   全库没有命中 —— 要么确实是新问题，要么词抽歪了（看上面那几个词）")
        return 0
    # 同一会话同一分钟的多条命中折叠成一条（否则 3 条名额会被同一段对话占满）
    seen_min, uniq = set(), []
    for item in sorted(hits.values(), key=lambda x: (-x[0], -x[1])):
        key = (item[2], item[1] // 60000)
        if key in seen_min:
            continue
        seen_min.add(key)
        uniq.append(item)
        if len(uniq) >= 3:
            break
    ranked = uniq
    print("   %d 条候选（按命中词数 × 时间排序，**只给指针**）：" % len(ranked))
    for score, ts, dsid, typ, snip, kw in ranked:
        import time as _t
        hm = _t.strftime("%m-%d %H:%M", _t.localtime(ts / 1000.0)) if ts else "时间未知"
        mark = "本会话" if ("session-" + dsid).startswith(sid[:16]) and sid else dsid[:12]
        i = (snip or "").find(kw)
        seg = " ".join((snip or "")[max(0, i - 40):i + 50].split())
        print("     %s · %-12s · 命中 %d 词 · …%s…" % (hm, mark[:12], score, seg[:70]))
    print("   要看全文：python logindex.py --find \"<上面某个词>\"")
    return 0


def _find_all(a):
    import glob as _g
    import sqlite3 as _sq
    hits = []
    for db in sorted(_g.glob(os.path.join(".tmp", "logidx", "*.db"))):
        sid = os.path.basename(db)[:-3]
        try:
            c = _sq.connect(db)
            rows = c.execute(
                "SELECT ts, typ, snip FROM ev WHERE " + snip_where(c, a.find)[0] + " ORDER BY ts",
                snip_where(c, a.find)[1]).fetchall()
        except Exception:
            continue
        for ts, typ, snip in rows:
            hits.append((ts or 0, sid, typ, snip))
    hits.sort(reverse=True)
    lim = a.limit or 10
    print("== 全库命中「%s」：%d 条（按时间倒序前 %d）==" % (a.find, len(hits), min(lim, len(hits))))
    for ts, sid, typ, snip in hits[:lim]:
        hm = time.strftime("%m-%d %H:%M", time.localtime((ts or 0) / 1000.0))
        i = snip.find(a.find)
        seg = snip[max(0, i - 45):i + 55].replace("\n", " ")
        print("  %s %-10s %-18s …%s…" % (hm, sid[:10], typ[:18], seg))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", nargs="?", default="", help="导出 zip / jsonl / .zstd；也可用 --live")
    ap.add_argument("--db", default="", help="默认 .tmp/logidx/<源文件名>.db")
    ap.add_argument("--snippet", type=int, default=0,
                    help="0 = 存全文（默认）。截断会漏命中：实测 300 字时「雪风」33 条，全文 68 条")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--live", action="store_true", help="直接读本会话正在写的日志（不必导出）")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--index-fts", action="store_true",
                    help="给索引库建 trigram 索引（+211%% 空间，换约 120 倍检索速度；默认不建）")
    ap.add_argument("--vacuum", action="store_true",
                    help="对所有索引库做 VACUUM（删掉旧 fts 后把空间真正收回来）")
    ap.add_argument("--all", action="store_true", help="全库：索引 ~/.dsh/sessions 下所有会话日志")
    ap.add_argument("--find", default="", help="配合 --all：跨库按关键词查")
    ap.add_argument("--recall", action="store_true",
                    help="开工召回：按本会话第一句抽词，去全库找相关的旧事（只给指针）")
    ap.add_argument("--query", default="", help="配合 --recall：手动给一段话")
    ap.add_argument("--in-tool", dest="in_tool", action="store_true",
                    help="召回时也搜工具输出（默认不搜：工具输出占命中一半以上，是噪声）")
    ap.add_argument("--first", action="store_true",
                    help="召回看「本会话第一句」而不是最近一条")
    ap.add_argument("--window", default="",
                    help="时间窗：10:30-11:10 或 -90m；配 --full / --by-turn")
    ap.add_argument("--full", action="store_true", help="时间窗模式下出全文（不截 110 字）")
    ap.add_argument("--by-turn", dest="by_turn", action="store_true",
                    help="按轮次分组（每条 user/message 起一个新轮次）")
    ap.add_argument("--defork", action="store_true",
                    help="探测 rewind 分叉（双条件：同起点 + 其后若干步也重合；排除注入件）")
    ap.add_argument("--recent", type=float, default=0,
                    help="按时间倒序列最近 N 小时的事件（**不需要关键词** —— 对抗「压缩后想不起词」）")
    ap.add_argument("--users", action="store_true",
                    help="只列**真人用户消息**（source.kind=user）—— 取代 `memory.py mine` 的主力用法")
    a = ap.parse_args()
    if a.index_fts:
        return _maintain("fts")
    if a.vacuum:
        return _maintain("vacuum")
    if a.all:
        return _all(a)
    if a.users and not a.all:
        return _users_all(a)
    # 2026-12-02：`--find` 原来**必须配 `--all`**，单用就静默什么都不做（用户「logindex 一下幻灯片」
    # 时撞到：命令退出 0、零输出）。改成和 `--users` 一样：不带 `--all` 就查已有库。
    if a.recall:
        return _recall_cmd(a)
    if a.window:
        try:
            import subprocess as _sp
            _sp.run([sys.executable, os.path.abspath(__file__), "--live"],
                    capture_output=True, timeout=180)
        except Exception:
            pass
        return _window_cmd(a)
    if a.defork:
        return _defork_cmd(a)
    if a.recent:
        return _recent_all(a)
    if a.find and not a.all:
        return _find_all(a)
    if a.live and not a.src:
        _lp = live_log()
        if not _lp:
            print("找不到本会话日志（要 DSH_HOME + DSH_SESSION_ID）：%s"
                  % os.path.join("~", ".dsh", "sessions", "*", "<sid>"))
            return 2
        a.src = _lp
    if not a.db:
        a.db = default_db(a.src)

    if a.check:
        if not os.path.exists(a.db):
            print("索引不存在：%s" % a.db)
            return 1
        c = sqlite3.connect(a.db)
        n = c.execute("SELECT count(*) FROM ev").fetchone()[0]
        last = c.execute("SELECT v FROM meta WHERE k='last_line'").fetchone()
        nb = c.execute("SELECT v FROM meta WHERE k='last_bytes'").fetchone()
        print("索引 %s：%.1f MB · %d 条 · 已入库到第 %s 行 / 第 %s 字节"
              % (a.db, os.path.getsize(a.db) / 1e6, n,
                 last[0] if last else 0, nb[0] if nb else 0))
        return 0

    t0 = time.time()
    c = sqlite3.connect(a.db)
    c.executescript("""
        CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS ev(
            id INTEGER PRIMARY KEY, seq INT, ts INT, typ TEXT, kind TEXT,
            off INT, snip TEXT);
        -- 2026-12-03：这里原来建 `fts5(snip)`（默认 unicode61 分词器）。
    -- 中文没有空格 → 整句被当一个 token → MATCH 命中率暴跌（实测同一查询 462 vs LIKE 的 2820），
    -- 于是查询全走 LIKE，**fts 建了、维护了、一次没查过**，白占 29%。
    -- 现在默认不建；要速度就 `--index-fts` 建 trigram 版（代价 +211% 空间，实测换 120 倍速度）。
    """)

    def _meta(k, dflt=0):
        r = c.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return int(r[0]) if r else dflt

    start = _meta("last_line")          # 已入库到第几行
    startb = _meta("last_bytes")        # 已入库到第几**压缩字节**（帧边界）
    nid = c.execute("SELECT coalesce(max(id),0) FROM ev").fetchone()[0]

    rows = []
    _idseq = [nid]
    stat = {"lines": 0, "kept": 0, "last_line": start, "last_byte": startb}

    def take(raw, lineno):
        """把一行事件变成 ev 行（不够格就丢掉）。"""
        try:
            o = json.loads(raw)
        except Exception:
            return
        txt = text_of(o)
        if not txt:
            return
        d = o.get("data") or {}
        kind = ((d.get("source") or {}).get("kind")
                or ("user" if "user/message" in str(o.get("type")) else ""))
        body = txt if a.snippet <= 0 else txt[:a.snippet]
        _idseq[0] += 1          # 独立计数器：`len(rows)` 在 flush 后会归零 → 重号（踩过）
        rows.append((_idseq[0], lineno, int(o.get("time") or 0),
                     str(o.get("type") or ""), str(kind or ""), stat["last_byte"], body))
        stat["kept"] += 1

    def flush(force=False):
        if rows and (force or len(rows) >= 2000):
            _flush(c, list(rows))
            c.commit()
            rows.clear()

    if str(a.src).lower().endswith(".zstd"):
        # **增量**：从上次的压缩偏移续读；解出的文本按行切，未完成的尾行跨帧累积。
        acc = ""
        for bpos, bend, chunk in _iter_frames(a.src, startb):
            acc += chunk.decode("utf-8", "replace")
            while "\n" in acc:
                one, acc = acc.split("\n", 1)
                stat["lines"] += 1
                stat["last_line"] += 1
                stat["last_byte"] = bend
                take(one, stat["last_line"])
                flush()
                if a.limit and stat["lines"] >= a.limit:
                    flush(force=True)
                    break
            if a.limit and stat["lines"] >= a.limit:
                break
    else:
        for i, off, raw in iter_lines(a.src):
            if i <= start:
                continue
            stat["lines"] += 1
            stat["last_line"] = i
            stat["last_byte"] = off
            take(raw, i)
            flush()
            if a.limit and stat["lines"] >= a.limit:
                break
    flush(force=True)

    c.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('last_line',?)", (str(stat["last_line"]),))
    c.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('last_bytes',?)", (str(stat["last_byte"]),))
    c.commit()
    dt = time.time() - t0
    print("新增 %d 行 / 入库 %d 条（累计 %d 行）· %.1f 秒 · 索引 %.1f MB"
          % (stat["lines"], stat["kept"], stat["last_line"], dt,
             os.path.getsize(a.db) / 1e6))
    return 0


def _fts_mode(conn):
    """(是否 trigram, 说明)。没有 fts 表时返回 (False, 'none')。"""
    try:
        r = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='fts'").fetchone()
    except Exception:
        return (False, "none")
    if not r or not r[0]:
        return (False, "none")
    return ("trigram" in str(r[0]).lower(), "fts")


def snip_where(conn, kw, col="snip"):
    """返回 (SQL 片段, 参数元组)。**双通道**：

      · 有 trigram 索引 **且** 关键词 ≥3 字 → 走 MATCH（trigram 至少要 3 字才命中，实测 2 字必空）
      · 否则回落 LIKE —— 中文两字词（压缩 / 星轨 / 台词）是高频查询，不能丢
    """
    if kw and len(kw) >= 3:
        ok, _ = _fts_mode(conn)
        if ok:
            phrase = '"' + str(kw).replace('"', '""') + '"'
            return ("ev.id IN (SELECT rowid FROM fts WHERE fts MATCH ?)", (phrase,))
    return (col + " LIKE ?", ("%" + str(kw) + "%",))


def _maintain(kind, only_all=True):
    """--index-fts / --vacuum 的实现。kind: 'fts' | 'vacuum'。"""
    import glob as _g
    import sqlite3 as _sq
    tot0 = tot1 = 0
    for db in sorted(_g.glob(os.path.join(".tmp", "logidx", "*.db"))):
        try:
            tot0 += os.path.getsize(db)
            c = _sq.connect(db)
            if kind == "fts":
                c.execute("DROP TABLE IF EXISTS fts")
                c.execute("CREATE VIRTUAL TABLE fts USING fts5("
                          "snip, content='ev', content_rowid='id', tokenize='trigram')")
                c.execute("INSERT INTO fts(fts) VALUES('rebuild')")
            if kind == "vacuum":
                # 2026-12-03：**先删掉只有默认分词器的旧 fts**（它一次都没被查过，白占 29%），
                # 再 VACUUM 才收得回空间。trigram 版保留 —— 那是用户主动建的。
                _r = c.execute("SELECT sql FROM sqlite_master WHERE name='fts'").fetchone()
                if _r and "trigram" not in str(_r[0]).lower():
                    c.execute("DROP TABLE IF EXISTS fts")
            if kind in ("fts", "vacuum"):
                c.commit()
                c.execute("VACUUM")
            c.close()
            tot1 += os.path.getsize(db)
        except Exception as e:
            print("  %s 跳过（%s）" % (os.path.basename(db), str(e)[:60]))
    print("%s 完成：%.1f MB → %.1f MB（%+.1f MB）"
          % ("建 trigram 索引" if kind == "fts" else "VACUUM", tot0 / 1048576.0,
             tot1 / 1048576.0, (tot1 - tot0) / 1048576.0))
    return 0


def _flush(c, rows):
    c.executemany("INSERT INTO ev(id,seq,ts,typ,kind,off,snip) VALUES(?,?,?,?,?,?,?)", rows)
    # 2026-12-03：fts 不再默认存在；若用户用 --index-fts 建了 trigram 版，
    # 增量写入也要跟上（否则新事件搜不到）。
    try:
        _r = c.execute("SELECT 1 FROM sqlite_master WHERE name='fts'").fetchone()
        if _r:
            c.executemany("INSERT INTO fts(rowid,snip) VALUES(?,?)", [(r[0], r[6]) for r in rows])
    except Exception:
        pass


if __name__ == "__main__":
    try:
        sys.exit(main())
    except _NoZstd as _e:
        # 2026-12-03：**别让 traceback 冒充“插件坏了”** —— DSH 自带运行时是 3.12，
        # 而建索引要 3.14 或第三方 zstandard。这里给一句话 + 两条修法。
        print("== 读不了压缩的会话日志 ==")
        print("  " + str(_e))
        print("  修法（二选一）：")
        print("    ① 换 Python 3.14+（`compression.zstd` 内建）")
        print("    ② `pip install zstandard`（约 1 MB，锚不会自动装）")
        print("  已有索引库时可照常查询（--recent / --find / --window），只是**建不了新索引**。")
        sys.exit(3)
