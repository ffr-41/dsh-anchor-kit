# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 chgdb.py（sha256:716b83c6）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""chgdb.py —— 变更索引的存储层：**sqlite3 + FTS5**（2026-11-29 换轮子）。

为什么换（原来是自己拼 `锚-变更索引.jsonl`，752 行 / 568 KB）：
  · 每次刷新都是**全量重写** 568 KB，两个会话同时刷还可能撞；
  · 检索只能整文件读进内存再 `in` 匹配，`chg.py` 每次都要解析 568 KB；
  · 没有索引，查「某个词」靠扫。
sqlite3 是 **Python 标准库自带**（这台机器没有 git/rg/npm/pytest，装不了别的）——
所以这是唯一「不装任何东西就能换掉」的轮子。

设计取舍：
  · **对外仍是同一份 rows**（date/time/who/body/kw/src/line 的 dict），消费者语义不变；
  · FTS5 用 **trigram 分词**（SQLite ≥3.34）：中文没有空格，`unicode61` 会把整句当一个词，
    而 trigram 支持任意脚本的子串匹配；查不足 3 字时退回 `LIKE`；
  · 写入用**单事务**替换，避免「写了半个索引」。
"""
import json
import os
import pathlib
import re
import sqlite3

# 2026-11-29：**先认 ANCHOR_WS**（`anchor.mjs` 会导出当前工作区）——否则 bin/ 里的副本
# 会把 bin 当成工作区去找 `.db`，`report owner` 就报「没有 锚-变更索引.db」。
ROOT = pathlib.Path(os.environ.get("ANCHOR_WS") or pathlib.Path(__file__).resolve().parent)
DBNAME = "锚-变更索引.db"


def _cfg(root=None):
    r = pathlib.Path(root or ROOT)
    try:
        return json.loads((r / "记账.json").read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def db_path(root=None):
    r = pathlib.Path(root or ROOT)
    return r / (_cfg(root).get("index_db") or DBNAME)


def connect(root=None):
    p = db_path(root)
    con = sqlite3.connect(str(p))
    con.execute("""CREATE TABLE IF NOT EXISTS chg(
        seq INTEGER PRIMARY KEY, date TEXT, time TEXT, who TEXT,
        body TEXT, kw TEXT, src TEXT, line INTEGER)""")
    con.execute("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)")
    con.execute("CREATE INDEX IF NOT EXISTS chg_date ON chg(date)")
    # 2026-11-29：**不建 FTS**。752 行规模下 LIKE 扫描是微秒级，
    # 而 trigram MATCH 实测与旧口径差 1~2 条（未查清），验收标准是「结果完全一致」→ 宁可不要它。
    return con


def has_db(root=None):
    return db_path(root).exists()


def write(rows, meta, root=None):
    """全量重建（源本身是「归档 + 变更表」，增量意义不大；关键是**单事务**）。"""
    con = connect(root)
    try:
        with con:
            con.execute("DELETE FROM chg")
            con.execute("DELETE FROM meta")
            con.executemany(
                "INSERT INTO chg(seq,date,time,who,body,kw,src,line) VALUES(?,?,?,?,?,?,?,?)",
                [(i + 1, r.get("date") or "", r.get("time") or "", r.get("who") or "",
                  r.get("body") or "", " ".join(r.get("kw") or []),
                  r.get("src") or "", int(r.get("line") or 0)) for i, r in enumerate(rows)])
            con.execute("INSERT INTO meta(k,v) VALUES('json',?)",
                        (json.dumps(meta, ensure_ascii=False),))
    finally:
        con.close()
    return len(rows)


def load_rows(root=None):
    """返回与 jsonl 时期**同形**的 rows；没有库就返回 None（消费者据此报 SKIP，不冒充空）。"""
    p = db_path(root)
    if not p.exists():
        return None
    con = connect(root)
    try:
        cur = con.execute("SELECT date,time,who,body,kw,src,line FROM chg ORDER BY date,time,seq")
        out = []
        for d, t, w, b, kw, s, ln in cur:
            out.append({"date": d, "time": t, "who": w, "body": b,
                        "kw": (kw or "").split(), "src": s, "line": ln})
        return out
    finally:
        con.close()


def read_meta(root=None):
    p = db_path(root)
    if not p.exists():
        return None
    con = connect(root)
    try:
        r = con.execute("SELECT v FROM meta WHERE k='json'").fetchone()
        return json.loads(r[0]) if r else None
    except Exception:
        return None
    finally:
        con.close()


def search(terms=None, file=None, who=None, root=None, limit=None):
    """返回命中 rows（按 date,time 升序）。terms 是全要命中的词（大小写不敏感）。"""
    p = db_path(root)
    if not p.exists():
        return None
    con = connect(root)
    try:
        where, args = [], []
        # 2026-11-29：全部走 LIKE（与 jsonl 时期**逐字等价**；752 行无所谓性能）
        for t in (terms or []):
            where.append("lower(body) LIKE ?")
            args.append("%" + t.lower() + "%")
        if file:
            where.append("body LIKE ?")
            args.append("%" + file + "%")
        if who:
            where.append("who LIKE ?")
            args.append("%" + who + "%")
        sql = "SELECT date,time,who,body,kw,src,line FROM chg"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY date,time,seq"
        if limit:
            sql += " LIMIT %d" % int(limit)
        return [{"date": d, "time": t, "who": w, "body": b, "kw": (kw or "").split(),
                 "src": s, "line": ln}
                for d, t, w, b, kw, s, ln in con.execute(sql, args)]
    finally:
        con.close()
