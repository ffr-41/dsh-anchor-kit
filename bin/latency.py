# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 latency.py（sha256:c1a7820f）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""latency.py —— 从会话日志算「每步慢在哪」，不用手工拆 zstd 帧。

为什么要有它（2026-11-29）：今天两次靠"慢"做决策 ——
  · 「max 档慢约 3 倍」：官方 high 5.5s / 官方 max 16.5s / 网关 max 18.8s；
  · 「网关再叠一层重试」：5 步里 10 次 TRANSPORT。
两次都是临时写脚本拆 `session.v4.jsonl.zstd`，拆完就扔。这个动作该固化。

口径（写死在这里，别处引用别改）：
  · **一步** = `step/start` → `step/end` 的墙钟差（含模型往返 + 工具执行）；
  · **模型/档位** 取自该步最后一次 `request/header` 的 config；
  · **重试** 数该步内 `llm/retry` 条数；
  · 只报**实测**，不推算；样本 < 3 步的分组照报但标 ⚠ 样本少。

用法：
    python latency.py                      # 本会话（DSH_SESSION_ID 或自动找最新的）
    python latency.py --session f2345b1c   # 指定前缀
    python latency.py --all                # 同工作区所有会话
    python latency.py --turn 9             # 只看某一轮
    python latency.py --recent 50          # 只统计最近 N 步
"""
import argparse
import json
import os
import statistics
import sys
import time

try:
    from compression import zstd
except ImportError:                       # pragma: no cover
    sys.exit("这个脚本要 Python 3.14+（compression.zstd）；本机 python 太老")

HOME = os.environ.get("USERPROFILE") or os.path.expanduser("~")
SESS = os.path.join(HOME, ".dsh", "sessions")


def find_logs(session, all_sessions):
    """返回 [(标签, 日志路径)]。"""
    out = []
    if not os.path.isdir(SESS):
        return out
    for ws in os.listdir(SESS):
        root = os.path.join(SESS, ws)
        if not os.path.isdir(root):
            continue
        for d in sorted(os.listdir(root)):
            p = os.path.join(root, d, "session.v4.jsonl.zstd")
            if not os.path.exists(p):
                continue
            if not all_sessions and session and session not in d:
                continue
            out.append((d.replace("session-", "")[:18], p))
    if not all_sessions and session and not out:
        return out
    if not all_sessions:
        # 没指定就取最近修改的那个
        out.sort(key=lambda x: os.path.getmtime(x[1]), reverse=True)
        out = out[:1]
    return out


def scan(path, only_turn=None):
    """流式扫一遍，返回 [ {turn, step, ms, model, effort, retries} ]。"""
    steps = []
    # ⚠ 模型**跨步沿用**：实测本会话只有 98 条 request/header（几千步），
    # header 只在配置出现/变化时记 —— 按「每步内找 header」一律得到「?」。
    state = {"model": None, "effort": None}
    cur = {"start": None, "retries": 0, "turn": None, "step": None}
    with zstd.open(path, "rb") as f:
        for line in f:
            # 先做廉价的字节过滤，再 json 解析（1e6 行级别时这是 10 倍差距）
            if b'"type":"step/start"' in line:
                e = json.loads(line)
                d = e.get("data") or {}
                cur = {"start": e.get("time"), "retries": 0,
                       "turn": d.get("turn"), "step": d.get("step")}
            elif b'"type":"request/header"' in line:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                cfg = (((e.get("data") or {}).get("header") or {}).get("config") or {})
                if cfg:
                    state["model"] = cfg.get("model")
                    state["effort"] = cfg.get("reasoningEffort")
            elif b'"type":"llm/retry"' in line:
                cur["retries"] += 1
            elif b'"type":"step/end"' in line:
                if cur.get("start"):
                    e = json.loads(line)
                    d = e.get("data") or {}
                    if only_turn is None or d.get("turn") == only_turn:
                        steps.append({
                            "turn": d.get("turn"), "step": d.get("step"),
                            "ms": e.get("time", 0) - cur["start"],
                            "model": state["model"] or "?", "effort": state["effort"] or "-",
                            "retries": cur["retries"],
                        })
                cur["start"] = None
    return steps


def pct(vals, q):
    if not vals:
        return 0.0
    vals = sorted(vals)
    i = min(len(vals) - 1, int(round((len(vals) - 1) * q)))
    return vals[i]


def main():
    ap = argparse.ArgumentParser(description="会话延迟统计（实测，不推算）")
    ap.add_argument("--session", default=os.environ.get("DSH_SESSION_ID"))
    ap.add_argument("--all", action="store_true", help="同工作区所有会话")
    ap.add_argument("--turn", type=int, default=None)
    ap.add_argument("--recent", type=int, default=0, help="只算最近 N 步")
    a = ap.parse_args()

    logs = find_logs(a.session, a.all)
    if not logs:
        sys.exit("没找到会话日志（--session 前缀不对？）")

    rows = []
    for tag, p in logs:
        rows += [dict(r, tag=tag) for r in scan(p, a.turn)]
    if a.recent:
        rows = rows[-a.recent:]
    if not rows:
        sys.exit("日志里没有成对的 step/start→step/end（--turn 过滤太严？）")

    ms = [r["ms"] for r in rows]
    print("== latency · %d 步（%d 个会话）==" % (len(rows), len(logs)))
    print("  中位 %.1fs · P90 %.1fs · 最慢 %.1fs · 最快 %.1fs"
          % (statistics.median(ms) / 1000, pct(ms, 0.9) / 1000, max(ms) / 1000, min(ms) / 1000))

    # 按「模型 + 档」分组
    groups = {}
    for r in rows:
        groups.setdefault((r["model"], r["effort"]), []).append(r)
    print("\n  按模型/档（按中位排）：")
    print("    %-26s %5s %8s %8s %7s %7s" % ("模型 / 档", "步", "中位", "P90", "重试", "重试率"))
    for (model, effort), rs in sorted(groups.items(), key=lambda kv: statistics.median([x["ms"] for x in kv[1]])):
        g = [x["ms"] for x in rs]
        ret = sum(x["retries"] for x in rs)
        flag = "  ⚠ 样本少" if len(rs) < 3 else ""
        print("    %-26s %5d %7.1fs %7.1fs %7d %6.0f%%%s"
              % ("%s / %s" % (model, effort), len(rs), statistics.median(g) / 1000,
                 pct(g, 0.9) / 1000, ret, 100.0 * ret / len(rs), flag))

    # 最慢的几步 —— 定位「哪一步卡住」
    print("\n  最慢 5 步：")
    for r in sorted(rows, key=lambda x: -x["ms"])[:5]:
        print("    turn %-4s step %-3s %6.1fs  %s/%s  重试 %d"
              % (r["turn"], r["step"], r["ms"] / 1000, r["model"], r["effort"], r["retries"]))

    # 一句话结论（只陈述实测，不做因果推断）
    if len(groups) > 1:
        fast = min(groups.items(), key=lambda kv: statistics.median([x["ms"] for x in kv[1]]))
        slow = max(groups.items(), key=lambda kv: statistics.median([x["ms"] for x in kv[1]]))
        fm = statistics.median([x["ms"] for x in fast[1]]) / 1000
        sm = statistics.median([x["ms"] for x in slow[1]]) / 1000
        print("\n  一句话：%s/%s 中位 %.1fs，比 %s/%s 的 %.1fs 快 %.1f 倍（都按实测）"
              % (fast[0][0], fast[0][1], fm, slow[0][0], slow[0][1], sm, sm / fm if fm else 0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
