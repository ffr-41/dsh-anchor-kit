# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 logchange.py（sha256:15229c43）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""logchange.py —— 用机器时钟给 `会话-变更.md` 追加一行（`MM-DD HH:MM`），并顺手滚动到 20 条。

用法：
    python logchange.py "正文（不写日期/时间和会话名，p= 由 --p 给）" [--p 36k] [--who 初号机（f2345b1c）]
    python logchange.py --dry-run "正文"

正文写法（2026-11-26 加）：**用单引号**传，别在正文里用反引号包代码（PowerShell 双引号会把
反引号当转义：`r→回车、`t→制表符，行会被劈成两条、还吃掉字母）。正文含控制字符会被**拒写（exit 5）**，
判据是**任何** C0 字符或 DEL（2026-11-29 从「列 5 个」改成范围判：漏了 0x08，鱼2 那条带
`\\b` 的正文被 python 普通字符串吃成退格，写进账后 behavior D 红）；在 python 里拼正文用 `r"..."`。

为什么存在（2026-11-23）：
  行首时间由**人估**时，全舰队统一超前 3~10 分钟（22:45↔22:42:16、22:12↔22:08:24、21:05↔20:54:53）。
  标签是排序依据，估错就会把旧结论当新结论念。这里时间交给 `datetime.now()`，人只管正文。
  追加完自动调 rollchangelog（默认留 30 条，2026-11-27 从 20 提到 30：一天就写 42 条，20 条留不住「昨天」）。

日期（2026-11-26 加）：
  原来行首只有 HH:MM，滚动进 `archive/会话-变更-归档.md` 后**无法判断是哪一天** —— 归档块标题写的
  是打包时刻，不是行的时间（为了查「11-25 20:30 说了什么」卡住）。现在写成 `MM-DD HH:MM`，
  日期和时间同样由 `datetime.now()` 取，仍然不要人估。历史行（无日期）不回填。

并发（2026-11-23 23:50）：追加前拿同一把锁 `.tmp/changelog.lock`，滚动时把 `DSH_CHANGELOG_LOCKED=1`
传给子进程，避免自己把自己锁死。锁超时（15s）不写，直接退出 3 —— 宁可让人重跑，也不半写。
"""
import argparse
import datetime
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import time

ROOT = pathlib.Path(os.environ.get("ANCHOR_WS") or pathlib.Path(__file__).resolve().parent)  # ANCHOR_WS 优先（bin 副本别当自己是项目）
CH = ROOT / "会话-变更.md"
LOCK = ROOT / ".tmp" / "changelog.lock"
DEFAULT_WHO = "初号机（f2345b1c）"
LOCK_ENV = "DSH_CHANGELOG_LOCKED"
# 换项目只换 `记账.json`（2026-11-27 立）：族谱名、上限、留几条都从这里读，读不到就用默认值
# —— 默认值与改动前**完全一致**，所以本工作区行为不变。
_CFG = {}
try:
    _cp = ROOT / "记账.json"
    if _cp.exists():
        _CFG = json.loads(_cp.read_text(encoding="utf-8-sig"))
except Exception:
    _CFG = {}
ROSTER = str(ROOT / (_CFG.get("roster") or "系列-大肥鱼.md"))
CAP = int(_CFG.get("cap") or 15000)  # `会话-变更.md` 的体量上限（B 层；2026-11-27 从 10k 放宽到 15k）
KEEP = int(_CFG.get("keep") or 30)   # 留几条（2026-11-27 从 20 提到 30：一天能写 42 条）
FLOOR = 8    # 滚到只剩 8 条还超标 = 这条正文太长，报出来让人拆开写


def size():
    return len(CH.read_text(encoding="utf-8"))


def acquire(timeout=15.0, poll=0.15, stale=60.0):
    import time
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + timeout
    while True:
        try:
            fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, ("%d %.3f" % (os.getpid(), time.time())).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                pid, ts = LOCK.read_text(encoding="utf-8").split()
                if time.time() - float(ts) > stale:
                    LOCK.unlink(missing_ok=True)
                    continue
            except (ValueError, FileNotFoundError):
                LOCK.unlink(missing_ok=True)
                continue
            if time.time() > deadline:
                return False
            time.sleep(poll)


def release():
    LOCK.unlink(missing_ok=True)


def detect_who():
    """从 `DSH_SESSION_ID` + 族谱推出「代号（短 id）」。

    2026-11-26 加（学习鱼-2 报的 bug）：`--who` 原来默认写死初号机，**别人的变更行会被
    标成初号机** —— 15:32 那条「初号机（f2345b1c） 鱼5（c7a5bd6f） 摘要-鱼5.md 按模板…」
    就是鱼5 干的活签了我的名。历史行不能改，但默认值不能再错：
    **推不出会话就拒写，签错名字比没写更糟。**
    """
    m = re.search(r"session-([0-9a-f]{8})", os.environ.get("DSH_SESSION_ID", ""))
    if not m:
        return None
    short = m.group(1)
    try:
        for line in pathlib.Path(ROSTER).read_text(encoding="utf-8").splitlines():
            mm = re.match(r"^\|\s*\**([^|*]+?)\**\s*\|\s*`?session-" + short, line)
            if mm:
                code = mm.group(1).strip()
                name = ("大肥鱼-" + code[1:]) if code.startswith("鱼") else code
                return "%s（%s）" % (name, short)
    except OSError:
        pass
    return "会话%s" % short


def _node():
    import glob
    import shutil
    p = shutil.which("node")
    if p:
        return p
    c = sorted(glob.glob(os.path.expanduser(
        r"~/.dsh/dsh-runtimes/*/dependencies/node/bin/node.exe")))
    return c[0] if c else None


def measure_steps():
    """返回 '  步=N'（自上次 logchange 起本会话走了几步），读不到返回 ''。"""
    sid = os.environ.get("DSH_SESSION_ID", "").strip()
    if not sid:
        return ""
    side = os.path.join(".tmp", "lastlog.json")
    now = time.time()
    prev = None
    if os.path.exists(side):
        try:
            with open(side, encoding="utf-8") as f:
                prev = json.load(f)
        except Exception:
            prev = None
    os.makedirs(".tmp", exist_ok=True)
    with open(side, "w", encoding="utf-8") as f:
        json.dump({"sid": sid, "at": now}, f)
    if not prev or prev.get("sid") != sid:
        return ""                      # 第一次记账：没有基线，不写
    node = _node()
    if not node or not os.path.exists("steps.js"):
        return ""
    since = int(float(prev.get("at") or 0) * 1000)
    r = subprocess.run([node, "steps.js", sid, str(since)],
                       capture_output=True, timeout=30)
    d = json.loads((r.stdout or b"{}").decode("utf-8", "replace") or "{}")
    n = int(d.get("steps") or 0)
    return ("  步=%d" % n) if n > 0 else ""


def warn_shared(body, who):
    """写时自检（11-27）：这一行提到的文件，最近有没有**别人**动过。

    为什么（②）：锚所有信息都是「拉」——别人改了共享文件我不知道，直到撞车。
    11-26 我就两次去写鱼1 正在用的文件。推送要常驻进程（那是被否掉的插件），
    所以改成**写完时的一行回声**：只警告，不拦，不需要任何人在线。
    """
    try:
        import chgindex
        chgindex.refresh_if_stale()
        rows = []
        with open(chgindex.OUTJ, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if ln:
                    o = json.loads(ln)
                    if "_meta" not in o:
                        rows.append(o)
        me = who.split("（")[0].strip()
        files = {f for f in re.findall(r"[\w\u4e00-\u9fa5.\-]+\.(?:md|py|js)", body)}
        msgs = []
        for fn in sorted(files):
            others = [r for r in rows
                      if fn in (r.get("body") or "") and (r.get("who") or "") != me]
            if others:
                last = others[-1]
                msgs.append("%s ← 最后是 %s（%s %s）"
                            % (fn, last.get("who"), last.get("date") or "—", last.get("time")))
        if msgs:
            print("  ⚠ 写时自检：这些文件最近被别人动过，确认没人在改再收工 ——")
            for m in msgs[:4]:
                print("      " + m)
    except Exception:
        pass          # 自检失败绝不影响写盘


def _auto_pressure():
    """算出这一行该写的 p= 值（k 为单位）。

    为什么要在工具里算（2026-11-30）：我自己传 `--p` **一天估错三次**（96k 实际 259k、
    530k 实际 538k、590k 实际 580k）—— 三次都是「顺手写个觉得差不多的数」。
    错的不在人，在接口：`p=` 是工具自己就能算的量，却要人传。
    所以这里**直接问 `check.py --pressure`**（0.05 秒），**不复制实现** —— 复制就会漂。
    """
    try:
        r = subprocess.run([sys.executable, "check.py", "--pressure"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        m = re.search(r"pressure ([\d,]+)", r.stdout or "")
        if m:
            return int(m.group(1).replace(",", ""))
    except Exception:
        pass
    return None


STALE_MIN = 10          # 体文件的「陈旧」阈值（分钟）


def _check_body_fresh(path):
    """体文件是**手写在 .tmp/ 里的临时件**，重名复用会把旧内容当成新事实。
    2026-12-03 实测：body2.txt 是 11-30 16:04 的残留，被当成新变更追加，
    commit 标题变成三天前那件事。判据：**临时文件名不是身份。**
    """
    import os as _os
    import time as _time
    try:
        age_min = (_time.time() - _os.path.getmtime(path)) / 60.0
    except OSError:
        return True
    if age_min > STALE_MIN:
        print("拒绝写入：体文件 `%s` 已是 %.0f 分钟前的旧件（阈值 %d 分钟）——\n"
              "  多半是生成脚本失败、没写入，而你复用了同名文件。\n"
              "  修：重写该文件，或换一个新文件名。本次未写入。"
              % (path, age_min, STALE_MIN))
        return False
    return True


def main() -> int:
    # 依赖缺失就**别半成功**（2026-11-27 第二工作区实验：把脚本复制到陌生目录后，
    # rollchangelog.py 不在，报了一行错却照样把变更行写了进去 —— 滚动没做、也没人拦）。
    # 宁可不写，也不要写出一个「没有滚动、没有上限」的账。
    if not (ROOT / "rollchangelog.py").exists():
        print("拒绝写入：同目录缺 rollchangelog.py（滚动是这行的另一半，缺了会写出没上限的账）。"
              "把 rollchangelog.py 一起复制过去，或用 --dry-run 只看不写。")
        return 3
    ap = argparse.ArgumentParser()
    ap.add_argument("body", nargs="?", default="",
                    help="正文，不含时间/会话名/p=。**含反引号或百分号时改用 --file**")
    ap.add_argument("--file", default="",
                    help="从文件读正文（UTF-8）。**PowerShell 会把反引号当转义吃掉**"
                         "（`a → BEL），百分号在 %% 格式化里也常被吃 —— 长正文一律走这个，绕开 shell 解析")
    ap.add_argument("--who", default=None,
                    help="不传就从 DSH_SESSION_ID 推；推不出就拒写（别签别人的名）")
    ap.add_argument("--p", default="")
    ap.add_argument("--ref", default="",
                    help="可选：这次动了哪几条结论，如 `43,47` 或 `#43,#47`。"
                         "写进变更行 `refs=#43,#47`，供 heat.py 数「结论还有没有人用」")
    ap.add_argument("--keep", type=int, default=KEEP)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    who = a.who or detect_who()
    if not who:
        print("拒绝写入：没传 --who，也拿不到 DSH_SESSION_ID。"
              "变更行签错名字比没写更糟（15:32 那条就把鱼5 的活签成了初号机）")
        return 4

    # 2026-11-30：正文优先从 `--file` 读 —— PowerShell 会吃掉反引号（`a → BEL），
    # 长正文走命令行时这个坑今晚踩了三次（反引号吃字 / % 格式化 / replace 静默失效）。
    # 从文件读是**根治**：一个字节都不经过 shell。
    if a.file:
        try:
            if not _check_body_fresh(a.file):
                return 2
            body = io.open(a.file, encoding="utf-8").read().strip()
        except OSError as e:
            print("拒绝写入：读不了 --file %s（%s）" % (a.file, e))
            return 5
    else:
        body = (a.body or "").strip()
    if not body:
        print("拒绝写入：正文为空（位置参数和 --file 都没给）")
        return 5
    if body.startswith("- "):
        body = body[2:].strip()
    # 防呆（2026-11-24，我自己犯了两次：13:44 的「名字 名字」、14:08/14:11 的「p=72k p=72k」）：
    # 正文里若带了会话名或结尾的 p=，这里剥掉——工具的拼法是 `- 时间  who  正文  p=`。
    if body.startswith(who):
        body = body[len(who):].strip()
    _i = body.rfind("p=")
    # 正文尾巴上带 p=<数字>k 就剥掉，**不管前面是什么标点**（11-27 我又贴了一次，
    # 上一版只认前面是空格或括号，于是那一行变成了 `p=535k  p=535k`）。
    if _i >= 6 and len(body) - _i <= 8 and re.fullmatch(r"p=\d+k", body[_i:]):
        body = body[:_i].rstrip(" 　。(（,，")
    # 拒收控制字符（2026-11-26 加，用户「执行」）。起因：我传了一段含反引号的正文，
    # PowerShell 双引号把 `r 转成回车、`t 转成制表符 —— 那一行被劈成两条，还吃掉了
    # rollchangelog 的 r、tail_entries 的 t。**工具该挡的，不该靠人记。**
    # 判据：正文里出现控制字符就是被 shell / 字符串转义动过手脚，拒写比写半行好。
    # 2026-11-29 改成**范围判**：原来只列 \r\n\t\x00\x0b\x0c，**漏了 0x08 退格** ——
    # 鱼2 20:32 那条正文里的 `browserPort` 是在 python 普通字符串里拼的，`\b` 被当成退格，
    # 写进去后 behavior D「根目录文档/脚本无控制字符」变红，靠鱼1 按字节原位改回。
    # 列白名单式判据漏一个就漏一类，改成 ord(c) < 0x20 或 DEL。
    _bad = [i for i, c in enumerate(body) if ord(c) < 0x20 or ord(c) == 0x7F]
    if _bad:
        print("拒绝写入：正文第 %s 个字符是控制字符 0x%02X（多半是转义被提前吃掉了："
              "PowerShell 双引号里 `r→回车、`t→制表符；python 普通字符串里 \\b→退格、\\n→换行）。"
              "三个修法：① 正文用**单引号**传给 logchange；② 别用反引号包代码，改用「」；"
              "③ 在 python 里拼正文用 raw 字符串 r\"...\"。本次未写入。"
              % (str(_bad[:3]), ord(body[_bad[0]])))
        return 5
    stamp = datetime.datetime.now().strftime("%m-%d %H:%M")
    # 「本段花了多少步」：给估工时留基线（11-27 试）。
    # 口径 = 本会话自上次记账以来的 assistant/message 条数（与 tokstat 同源）。
    # **读不到就不写**，不猜 —— 估出来的数比没有更能骗人。
    try:
        steps_tag = "" if a.dry_run else measure_steps()
    except Exception:
        steps_tag = ""
    # --ref：这次动了哪几条结论（`43,47` / `#43,#47`）→ 写进 `refs=#43,#47`
    refs_tag = ""
    if a.ref:
        nums = [x.strip().lstrip("#") for x in str(a.ref).replace(" ", "").split(",") if x.strip()]
        nums = [x for x in nums if x.isdigit()]
        if nums:
            refs_tag = "  refs=" + ",".join("#" + x for x in nums)
    if not a.p:
        _pv = _auto_pressure()
        if _pv:
            a.p = "%dk" % (_pv // 1000)
            print("（p 自动取：%s = %d）" % (a.p, _pv))
        else:
            print("⚠ 算不出 pressure，这条没写 p= —— anchor 15 会红；先跑一次 check.py --pressure")
    tail = (f"  p={a.p}" if a.p else "") + steps_tag + refs_tag
    line = f"- {stamp}  {who}  {body}{tail}"

    if a.dry_run:
        print("[dry-run] 将追加：")
        print(line)
        return 0

    if not acquire():
        print("另一个会话正持有变更锁（15 秒未释放），本次不写；稍后重跑即可")
        return 3
    try:
        text = CH.read_text(encoding="utf-8").rstrip("\n")
        CH.write_text(text + "\n\n" + line + "\n", encoding="utf-8")
        print(f"已追加（日期+时间由机器取）：{stamp}")
        if not a.dry_run:
            warn_shared(body, who)
            # E（2026-11-27 加）：正文像在认错、却没打 错:<形态> 标记 → 提示一句。
            # 为什么只提示不拦：认错的措辞太多，拦了会误伤；errlog 只数标记，关键词当不了计数。
            if ("错:" not in body) and re.search(
                    r"错了|更正|应为|写错|数错|假红|翻车|对不上|不一致", body):
                print("提示：正文像在认错，但没打 错:<形态> 标记 —— errlog 只数标记。"
                      "例：错:数字 / 错:机检 / 错:引号 / 错:读（读错内容或编码）")

        env = dict(os.environ, **{LOCK_ENV: "1"})
        keep = a.keep
        while True:
            r = subprocess.run([sys.executable, str(ROOT / "rollchangelog.py"), "--keep", str(keep),
                                "--who", str(who or "")],
                               capture_output=True, text=True, env=env)
            out = (r.stdout or "").strip() or (r.stderr or "").strip()
            n = size()
            if n <= CAP or keep <= FLOOR:
                break
            keep -= 1  # 超上限：再滚掉一条，直到进线（不低于 FLOOR 条，别把上下文滚没）
            # 2026-11-30 加：下调 keep 必须**喊一声**。原来这一步是静默的，
            # 于是 11-30 那次 27 → 9 条滚完之后，谁也说不清是「谁、用什么参数」滚的。
            print(f"⚠ 体量 {n} > 上限 {CAP}：keep 下调到 {keep} 再滚一次（每下调一次就多丢一条历史）")
        print(out)
        if n <= CAP:
            print(f"体量 {n} / 上限 {CAP} 字（余 {CAP - n}，留 {keep} 条）")
        else:
            print(f"体量 {n} 字 > 上限 {CAP}，已滚到 {keep} 条仍超标 —— 这条正文太长，下次拆开写")
        # 2026-11-29 加：顺手报摘要热层占用。
        # 起因：压缩阈值按模型 maxTokens 算，网关模型下只有 54%（五档都到不了），
        # 也就是**压缩随时可能无预警发生**。那「等水位过线再更新摘要」这个前提就不成立，
        # 所以改成每次写变更行时顺带看一眼摘要有多满。
        try:
            import json as _j
            _cap = 18000
            try:
                # 2026-12-02 修：这里原来读 `记账.json` 的 cap —— 那是**变更表**的体量上限
                # （rollchangelog 用的同一个键），拿它当**摘要热层**的分母。12-02 摘要预算提到 18k，
                # 两个预算不再相等，混用会报出偏高的百分比。改成读 anchor.json 的「热」层 budget。
                _an0 = _j.load(io.open(ROOT / "anchor.json", encoding="utf-8-sig"))
                _hot = [x for x in (_an0.get("layers") or []) if x.get("name") == "热"]
                if _hot:
                    _cap = int(_hot[0].get("budget") or 18000)
            except Exception:
                pass
            _summ = None
            _an = _j.load(io.open(ROOT / "anchor.json", encoding="utf-8-sig"))
            _summ = (_an.get("files") or {}).get("summary")
            if not _summ:
                _c = [x for x in os.listdir(ROOT) if x.startswith("摘要-") and x.endswith(".md")]
                _summ = _c[0] if len(_c) == 1 else None
            if _summ:
                _n = len(io.open(ROOT / _summ, encoding="utf-8").read())
                _p = 100.0 * _n / _cap
                if _p >= 85:
                    print(f"摘要热层 {_n}/{_cap} = {_p:.0f}%（≥85%）—— 该增量更新或毕业，"
                          f"别等水位（压缩可能无预警）")
                else:
                    print(f"摘要热层 {_n}/{_cap} = {_p:.0f}%")
        except Exception:
            pass
        return r.returncode
    finally:
        release()


if __name__ == "__main__":
    raise SystemExit(main())
