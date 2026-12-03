# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 duekit.py（sha256:2f0d17c7）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""duekit.py —— L4 调度的**核心扫描**，抽出来共享（2026-11-30）。

为什么抽出来：`anchor.py due` 和 `check.py` 都要回答「哪个工具该跑没跑」。
昨晚把 due 挂进 `check.py` 用的是 `subprocess`，结果体检从 8 秒涨到 11 秒 ——
**代价全在「起一个 python 进程」**（约 0.6 秒），而 due 本身只要 0.12 秒。
现在两边都 import 这个模块，**零子进程、零重复实现**。

口径（写死，改这里就是改两边）：
  · 一条声明 = {name, every_days, artifact, layer, why}
  · **没有产物的工具等于没有记录** —— 找不到 artifact 报 `age=None`（「从没跑过」），
    绝不报「0 天前」（跟「不许拿空列表冒充没有」同一条原则）；
  · `over = age - every_days`；`over > 0` 才是过期；`age is None` 最严重。
  · 过期不等于失败（节奏是人的），判不判红由调用方决定。
"""
import os
import time


def load_items(cfg):
    """从 anchor.json 的 cfg 里取 due.items（没有就返回空列表）。"""
    return ((cfg or {}).get("due") or {}).get("items") or []


def scan(root, cfg, now=None):
    """返回每条的扫描结果（已排序：从没跑过排最前，其余按超期降序）。

    每项 = dict(name, days, art, age, over, state, why, layer)
      age  = 产物多少天前（None = 产物缺失 = 从没跑过）
      over = age - days（None 时也是 None）
    """
    now = time.time() if now is None else now
    rows = []
    for it in load_items(cfg):
        name = str(it.get("name") or "?")
        days = float(it.get("every_days") or 0)
        art = str(it.get("artifact") or "")
        why = it.get("why") or ""
        layer = str(it.get("layer") or "anchor")
        p = os.path.join(root, art) if art else ""
        if not p or not os.path.exists(p):
            rows.append({"name": name, "days": days, "art": art, "age": None,
                         "over": None, "state": "从没跑过", "why": why, "layer": layer})
            continue
        age = (now - os.path.getmtime(p)) / 86400.0
        over = age - days
        rows.append({"name": name, "days": days, "art": art, "age": age,
                     "over": over,
                     "state": ("过期 %.1f 天" % over) if over > 0 else ("正常（%.1f 天前）" % age),
                     "why": why, "layer": layer})
    # 从没跑过（age is None）排最前，其余按超期天数降序
    rows.sort(key=lambda r: (r["age"] is not None, -(r["over"] or 0)))
    return rows


def summarize(rows, labels=None):
    """按层汇总成一行，例如「锚 0/4 · 项目 1/1 · side 0/1」。"""
    labels = labels or {"anchor": "锚", "project": "项目"}
    order, per = [], {}
    for r in rows:
        L = r["layer"]
        if L not in per:
            per[L] = [0, 0]
            order.append(L)
        per[L][1] += 1
        if r["over"] is None or r["over"] > 0:
            per[L][0] += 1
    out = " · ".join("%s %d / %d 需要跑" % (labels.get(L, L), per[L][0], per[L][1]) for L in order)
    # 缺失条数**现算**，不写示例数：原来调用方在本行后面拼了「产物缺失 = 1 个洞」，
    # 6 个产物全在的日子也照打，读起来像「今天有 1 个洞」（2026-11-30 实测发现）。
    missing = sum(1 for r in rows if r["over"] is None)
    if missing:
        out += "（产物缺失 %d 条 = 从没跑过，比过期严重）" % missing
    return out


def overdue_count(rows):
    """有多少条过期或从没跑过。"""
    return sum(1 for r in rows if r["over"] is None or r["over"] > 0)
