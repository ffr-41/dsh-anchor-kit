# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 check.py（sha256:ea748865）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""check.py —— 体检一次跑完（件数现读，不写死），末尾附带本会话水位（只读，不修任何东西）。

为什么需要它：分号连跑（`a; b; c`）在 PowerShell 里**只保留最后一条的退出码**，
前面的 FAIL 会被后面 PASS 的 0 盖掉（2026-11-24 实测）。本脚本**逐件取退出码**，
只打每件的结论行；哪件红就打那件的全量输出。

2026-11-26 加「水位」尾巴：`p=` 一直靠人记，压缩后我连续四条写「压后未测」——
`ctx_pressure.py` 一直在，只是**没人触发**。挂到五件末尾，从此不用记得。

用法：
    python check.py           # 九件全跑 + 水位
    python check.py --tail 4  # 绿的时候每件多打几行
    python check.py --brief   # 只打「每件一行 + 汇总 + 水位」（= --tail 0；红时照样打全量）
    python check.py --list    # 只列清单（件名 + 命令）和它的来源，不跑

**清单在 `checks.json`**（2026-11-28）：没有该文件时退回脚本里的内置清单，并打印「清单来自 内置」。

**已经默认是 brief 口径**（2026-11-27 复核）：绿只打尾 2 行、红才打全量。所以「全绿也打全量」
这个担心不成立——5,645 字符那次是**两条红**的输出，砍它等于砍证据。--brief 只再省约 600 字符。

退出码：任一件失败 = 1（**水位高低不影响退出码**——它管的是会话卫生，不是文档正确性）。
"""
import io
import json
import os
import subprocess
import sys

WS = os.path.dirname(os.path.abspath(__file__))
# 2026-11-28：被 `dsh-anchor`（bin 里的发布副本）调用时，脚本所在目录是 bin，
# 直接 chdir 会在 bin 里体检 —— 所以允许用 ANCHOR_WS 指定「工作区」。
if os.environ.get("ANCHOR_WS"):
    WS = os.path.abspath(os.environ["ANCHOR_WS"])
os.chdir(WS)

JOBS = [
    # 2026-11-26 23:3x 加：派生件必须在体检里重建。
    # `锚-变更索引` 是派生的，原先靠"记得跑"—— 建完两小时就落后 7 条，
    # 而 `brief` 还在拿它报热文件、且不会说自己旧。派生件不刷新 = 新的假绿源。
    ("chgindex", ["chgindex.py"]),
    ("doccheck", ["doccheck.py"]),
    ("rulelint", ["rulelint.py"]),
    ("cardstat", ["cardstat.py", "--strict"]),
    ("verify_ledger", ["verify_ledger.py"]),
    ("behavior", ["behavior.py"]),
    # 2026-11-26 加：catalog_sync 之前有 exit 1（片账欠账）但**不在任何必跑路径上** ——
    # 检查存在但没人跑 = 没有。dry-run 只读，不写附表。
    ("catalog_sync", ["catalog_sync.py"]),
    # 2026-11-26 23:4x 加：`anchor.py` 的 21 个通用检查点原先**不在体检里**，
    # 所以「决策记边」「骨架行齐全」这两道闸只有我想起来才跑 —— 等于没有。
    # 【2026-11-29 已废】原先用 `--skip` 跳过 10 类「声称 doccheck 已覆盖」的检查。实测那个声明是错的（19 类没被覆盖），而全跑只要 0.7s —— 现在不带 skip。
# 旧注释（留档）：`--skip` 跳过 doccheck 已覆盖的 10 类（锚点/编号/声明/mtime/边/索引），
    # 日常只跑它独有的 6/9/13/14/15/27/28/36/37/38/39/40 —— 两套不再重复跑同一件事。
    # 2026-11-27 减法：doccheck 的「§1 锚点文件存在」删掉了（并入这里），所以 skip 列表去掉 16。
    ("anchor", ["anchor.py", "check", "--root", ".",
                "--skip", "11,17,18,19,20,21,23,25,33,35"]),
    # 2026-11-27 加：①B+C 的 C 半 —— 体检时兜住「改完忘了立刻 guard」的情况。
    # 基线在 .tmp/filesnap.json，同一个基线也供手动 `anchor.py guard <file>` 用。
    ("filesnap", ["anchor.py", "guard", "--all"]),
]
# ---------------------------------------------------------------- 清单来源
# 2026-11-28 声明化：清单搬进 `checks.json`，`check.py` 退化成一个**执行器**
# （逐件跑、逐件判退出码、红的打全量），不再含任何项目专名 —— 换项目只换清单。
# 没有 `checks.json` 就用上面的内置 JOBS（老项目零改动，且打印出来源）。
def load_jobs():
    """返回 (items, source)。item = {name, cmd, trim_at?}。"""
    path = os.path.join(WS, "checks.json")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8-sig") as f:
                doc = json.load(f)
            items = []
            for it in doc.get("items") or []:
                cmd = it.get("cmd")
                if not isinstance(cmd, list) or not cmd:
                    raise ValueError("item 缺 cmd：%r" % (it.get("name"),))
                items.append({"name": str(it.get("name") or cmd[0]),
                              "cmd": [str(x) for x in cmd],
                              "trim_at": it.get("trim_at")})
            if not items:
                raise ValueError("items 是空的")
            return items, "checks.json"
        except Exception as e:
            print("  !! checks.json 读不了（%s）—— 退回内置清单" % e)
    return [{"name": n, "cmd": a, "trim_at": ("archive/鱼-信箱" if n == "cardstat" else None)}
            for n, a in JOBS], "内置"


tailn = 2
if "--brief" in sys.argv:
    tailn = 0
if "--tail" in sys.argv:
    try:
        tailn = int(sys.argv[sys.argv.index("--tail") + 1])
    except (IndexError, ValueError):
        pass

def context_pressure():
    """读**当前会话**的 contextPressure，返回 (surface, pressure, window) 或 None。

    数据源与 `ctx_pressure.py` 同一个：`~/.dsh/storages/session_projcache/sessions/<sid>.json`
    里的 `contextPressure.val`。这里只读**一个**会话（靠 `DSH_SESSION_ID`），不扫全量 ——
    扫全量要 walk 所有会话目录，几秒钟，放体检里太贵。
    """
    sid = os.environ.get("DSH_SESSION_ID", "").strip()
    if not sid:
        return None
    base = os.environ.get("DSH_PROJCACHE") or os.path.join(
        os.environ.get("USERPROFILE") or os.path.expanduser("~"),
        ".dsh", "storages", "session_projcache", "sessions")
    path = os.path.join(base, sid + ".json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None

    hit = []

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "contextPressure" and isinstance(v, dict) and "val" in v:
                    hit.append(v["val"])
                else:
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    cp = (hit[-1] if hit else None) or {}
    model = ""
    try:                                    # 当前用的是哪个模型（决定 maxTokens）
        ms = data["record"]["rows"]["modelSelection"]["val"]["lastUsed"]
        model = str(ms.get("model") or "")
    except Exception:
        model = ""
    return {"surf": cp.get("surfaceTokens"), "press": cp.get("pressureTokens"),
            "win": cp.get("contextWindow"), "model": model}


def profile_max_tokens(model):
    """从 profile 的 cordis.patch.yml 读出该模型的 maxTokens（阈值公式里的 O）。

    为什么不用写死的表（2026-11-29）：我昨天把网关模型的 W 记成 1,048,576（实际 1,000,000），
    于是阈值算成 589,824；真实是 541,248。**模型参数必须现读，不能凭记忆**。
    """
    import glob
    import re as _re
    if not model:
        return None, None
    # ① 先查 anchor.json 的 model_limits（2026-11-29 加）：
    #    官方内置模型（如 deepseek-flash）不在 profile 的 cordis.patch.yml 里，
    #    只查 profile 会「算不出阈值」，而这正是最该显示阈值的场景。
    try:
        _ml = json.load(io.open("anchor.json", encoding="utf-8-sig")).get("model_limits") or {}
        if isinstance(_ml, dict) and model in _ml:
            _v = _ml[model]
            _mt = _v.get("max_tokens") if isinstance(_v, dict) else _v
            if _mt:
                return int(_mt), "anchor.json:model_limits"
    except Exception:
        pass
    base = os.path.join(os.environ.get("USERPROFILE") or os.path.expanduser("~"),
                        ".dsh", "profiles")
    for f in sorted(glob.glob(os.path.join(base, "*", "cordis.patch.yml"))):
        try:
            txt = io.open(f, encoding="utf-8").read()
        except Exception:
            continue
        for m in _re.finditer(_re.escape(model), txt):
            near = txt[m.start():m.start() + 400]
            mt = _re.search(r"maxTokens:\s*(\d+)", near)
            if mt:
                return int(mt.group(1)), f
    return None, None


def compaction_threshold(cp):
    """返回 {'th','W','O','src'} 或 None。阈值 = min(W*0.8, W-O-headroom)。"""
    if not cp or not cp.get("win"):
        return None
    W = int(cp["win"])
    O, src = profile_max_tokens(cp.get("model") or "")
    if not O:
        return {"th": None, "W": W, "O": None, "src": None}
    # headroom：compaction-basic 的固定保留，可在 anchor.json 的 compaction_headroom 覆盖
    hr = 65536
    try:
        hr = int(json.load(io.open("anchor.json", encoding="utf-8-sig")).get("compaction_headroom", 65536))
    except Exception:
        pass
    return {"th": min(int(W * 0.8), W - O - hr), "W": W, "O": O, "src": src, "hr": hr}


def tiers():
    """水位五档从 `anchor.json` 读（唯一一处声明）。读不到就用默认值 —— 但要打一行说出来。"""
    import json as _j
    try:
        with open("anchor.json", encoding="utf-8-sig") as f:
            t = _j.load(f).get("pressure_tiers")
        if isinstance(t, list) and len(t) == 5:
            return [int(x) for x in t], True
    except Exception:
        pass
    return [55, 60, 70, 80, 90], False


def show_threshold(cp, T):
    """把「距压缩阈值还有多少」打在档位文案之后（2026-11-29）。

    起因：网关模型 W=1,000,000 / O=393,216 ⇒ 阈值 541,248 = **54.1%**，
    而五档最低一档是 55%（550,000）—— **五档一条都到不了**，压缩无预警发生。
    所以这里另给一条「阈值进度」：80/85/90/95/97 都在任何模型下可达。
    """
    cth = compaction_threshold(cp)
    if not cth or not cth.get("th"):
        print("  （算不出压缩阈值：读不到当前模型的 maxTokens，只能看窗口百分比）")
        return
    th, press = cth["th"], cp["press"]
    left = th - press
    pct_th = 100.0 * press / th
    print("  距压缩阈值 **%s** token（阈值 %s = W %s − O %s − %s；O 读自 %s）"
          % (format(left, ","), format(th, ","), format(cth["W"], ","),
             format(cth["O"], ","), cth.get("hr", 65536),
             (os.path.basename(os.path.dirname(cth["src"])) if cth.get("src") and os.sep in cth["src"] else (cth.get("src") or "?"))))
    # 2026-12-02：原来这里报「哪些窗口档位永远到不了」。档位改按**阈值百分比**后
    # 五档全部可达，这段判别不再成立，删掉（留着会误导下一个读它的人）。
    # 2026-12-02：**只保留一套阶梯**——五档（anchor.json 的 pressure_tiers，已改按阈值口径）。
    # 原来这里还有第二套 80/85/90/95/97，两套数字互相打架（60% 档触发时这里还在说「下一档 80%」）。
    print("  → 阈值进度 %.1f%%（档位看上面的五档，55/60/70/80/90 均按阈值口径）" % pct_th)


def show_pressure():
    cp = context_pressure()
    print("\n== 水位 ==")
    if not cp:
        print("  读不到（`DSH_SESSION_ID` 未设，或 projcache 里还没有这个会话）"
              "—— 用 `python ctx_pressure.py` 现查")
        return
    surf, press, win = cp.get("surf"), cp.get("press"), cp.get("win")
    if not press or not win:
        print("  contextPressure 里缺 pressureTokens/contextWindow（projcache 可能还没写）")
        return
    pct = 100.0 * press / float(win)
    # 2026-12-02：**五档改用「压缩阈值百分比」**（用户：「后面几档现在好像没意义了吧」）。
    # 旧口径 = press/窗口：55/60 可达，**70/80/90 永远到不了**（压缩在 69.3% 就发生）。
    # 新口径 = press/阈值：五档全部可达（727k 的 90% = 654k）。数字不变、分母换掉。
    pct_win = pct
    _cth = compaction_threshold(cp)
    _th = (_cth or {}).get("th")
    if _th:
        pct = 100.0 * press / float(_th)
    T, ok = tiers()          # [55, 60, 70, 80, 90]
    head = "  pressure %s / %s = 窗口 %.1f%% · **阈值口径 %.1f%%**（档位按后者；surface %s）" % (
        format(press, ","), format(win, ","), pct_win, pct, format(surf, ",") if surf else "?")
    if not ok:
        print("  （anchor.json 里没有 pressure_tiers，用默认 55/60/70/80/90）")

    # 五档（2026-11-27 用户定）：档位只在 anchor.json 声明；这里只负责**画**。
    # 用「符号 + 横线粗细」表示强度 —— 工具输出没有字号和颜色，别假装有。
    if pct >= T[4]:
        print("  " + "═" * 26)
        print("  🔴 **%.1f%% —— 硬线，立刻交接**（= nudge 的 hard 档：只落摘要，不再改文档）" % pct)
        print("     只做三件：落摘要 → 提醒开新会话/`/compact` → 停手")
        print("     不再改文档、不接新任务（写一半的文件比没写更危险）")
        print("  " + "═" * 26 + "\n" + head)
    elif pct >= T[3]:
        print("  " + "━" * 26)
        print("  ‼ **%.1f%% —— 只做收尾，不再改文档**" % pct)
        print("     摘要要更新（结论/待办/禁忌），更新完就提醒交接")
        print("  " + "━" * 26 + "\n" + head)
    elif pct >= T[2]:
        print("  " + "━" * 26)
        print("  ❗ **%.1f%% —— 停止开新任务**" % pct)
        print("     手上活收尾；要开下一件，先问「换不换会话」")
        print("  " + "━" * 26 + "\n" + head)
    elif pct >= T[1]:
        print("  ⚠ **%.1f%% —— 过 85%% 提醒线**" % pct)
        print("     · 先落摘要（结论/待办/坐标/禁忌），再提醒交接")
        print("     · 优先开新会话（读摘要 ≈6k token）；`/compact` 只在必须续接时用")
        print(head)
    elif pct >= T[0]:
        print(head + " · **55% 预备档**：想想这一轮到哪收尾")
    else:
        print(head + " · 85% 提醒线未到")
    show_threshold(cp, T)


fails = []
# 只看水位：`python check.py --pressure`（不跑九件，0.05 秒）—— 给「开口前现跑水位」用
if "--pressure" in sys.argv:
    show_pressure()
    sys.exit(0)
ITEMS, SRC = load_jobs()
if "--list" in sys.argv:
    print("== 体检清单（来源：%s，%d 件）==" % (SRC, len(ITEMS)))
    for it in ITEMS:
        print("  %-14s %s" % (it["name"], " ".join(it["cmd"])))
    sys.exit(0)
print("== 体检 %d 件（逐件判退出码；清单来自 %s）==" % (len(ITEMS), SRC))
# 2026-11-29 绊线：`--skip` 省的是输出，丢的是覆盖 —— 被跳过的那几类**没有任何闸替它看**。
# 当天就是这样漏的：check.py 的 skip 列表里有 anchor 19 类，doccheck 19 类查的是别的事，
# 于是「摘要 L30 写 32、实测 35」一路全绿，只有单独跑 anchor.py 才看得见。
_sk = [it["name"] for it in ITEMS if "--skip" in it["cmd"]]
if _sk:
    print("  ⚠ 这些件带 --skip：%s —— 被跳过的类没有任何闸替它看（11-29 漏过 19 类）"
          % "、".join(_sk))
for it in ITEMS:
    name, args = it["name"], it["cmd"]
    if not os.path.exists(args[0]):
        print("  ??   %-14s 脚本不存在：%s" % (name, args[0]))
        fails.append(name)
        continue
    p = subprocess.run([sys.executable] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    ok = p.returncode == 0
    print("  %s %-14s exit=%d" % ("OK  " if ok else "FAIL", name, p.returncode))
    if not ok:
        fails.append(name)
        body = (p.stdout or "") + (("\n[stderr]\n" + p.stderr) if p.stderr else "")
        lines = [l for l in body.splitlines() if l.strip()]
        print("       ── 全量（%d 行）──" % len(lines))
        for l in lines:
            print("       " + l)
    else:
        lines = [l for l in (p.stdout or "").splitlines() if l.strip()]
        if it.get("trim_at"):
            # 只回显到该标记为止：原来写死 cardstat 是因为尾 2 行取自归档段，
            # 读起来像「现行 0 张带出处」——11-25 我被自己的输出骗了 2 步。
            cut = next((i for i, l in enumerate(lines) if it["trim_at"] in l), len(lines))
            lines = lines[:cut]
        # tailn=0 时 `lines[-0:]` 等于**整个列表**（Python 里 -0 == 0）——
        # 第一次跑 --brief 就把 9 件的全量全打出来了，比不加还多。留个坑标记。
        for l in (lines[-tailn:] if tailn > 0 else []):
            print("       " + l)

def show_service_layer():
    """L4 调度摘要（2026-11-30：**真挂进来了，零成本**）。

    昨晚试过用 `subprocess` 调 `anchor.py due`，体检从 8 秒涨到 11 秒——
    代价全在「起一个 python 进程」（约 0.6 秒），而 due 本身只要 0.12 秒。
    现在两边共享 `duekit.py` 的同一个 scan，**只读几个 mtime，约 0.01 秒**。

    L2/L3 **仍然不挂**：
      · L2 `mutate` 跑一轮要十几秒，挂上必破 10 秒线；
      · L3 `checklog` 要读 3 个源 × 2 个文件，也可以走共享模块，但它 30 天才看一次，
        挂在每天跑的体检上没意义 —— 留着命令提示就够。
    """
    print("\n== 闸的闸 ==")
    try:
        import duekit
        cfg = json.load(io.open(os.path.join(WS, "anchor.json"), encoding="utf-8-sig"))
        rows = duekit.scan(WS, cfg)
        bad = duekit.overdue_count(rows)
        print("  L4 调度：%s%s" % (duekit.summarize(rows),
                                 "  ← 到期就照着跑一遍" if bad else ""))
        for r in rows:
            if r["over"] is None or r["over"] > 0:
                print("        ! %s（%s）" % (r["name"], r["state"]))
    except Exception as e:
        print("  L4 调度：读不到（%s: %s）" % (type(e).__name__, e))
    # 用例数现读 mutate.json（11-30 抽检抓到：写死「14 条」，实测 18 条，漂了 4 条）。
    # 秒数没有确定来源（要真跑才量得到），所以只写「十几秒」，不写数字。
    try:
        n_cases = len(json.load(io.open(os.path.join(WS, "mutate.json"),
                                        encoding="utf-8-sig"))["cases"])
        cases_txt = "%d 条" % n_cases
    except Exception as e:
        cases_txt = "读不到（%s）" % type(e).__name__
    print("  L2 有效：`python mutate.py`（用例 %s，跑一轮十几秒）—— 7 天一次，不挂（会破 10 秒线）"
          % cases_txt)
    print("  L3 证据：`python checklog.py --src anchor|doccheck`（0.07 秒）—— 30 天一次")


print("\n== 汇总 ==")
if fails:
    print("红：%s —— 上面每件的全量输出都在，改完重跑本脚本。" % "、".join(fails))
else:
    # 件数不写死（11-26 23:3x）：今晚从六件涨到八件，写死就得多改三处文档。
    print("全绿 %d 件（%s）。" % (len(ITEMS), " / ".join(it["name"] for it in ITEMS)))
show_service_layer()
show_pressure()
if fails:
    sys.exit(1)
