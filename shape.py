# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 shape.py（sha256:b894d7e3）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""shape.py —— 给一个新项目**一条命令长出锚的形状**（2026-11-27 建）。

为什么有它：
  换项目要造的「形状」有六样，其中四样本来就该机器写：
    ① 摘要骨架（★ 压后必看 / ○ 常备 / must-read / 已毕业 / 本页最后更新）
    ② 目录（**只写节名**，行号 2026-12-01 已退役）
    ③ 冷层索引（archive/摘要/索引.md + 结论-归档）
    ④ 三份声明（anchor-<代号>.json / 记账.json / 禁忌-判据.json）
  人只该填 §1 的**内容**（编号、哪条毕业、哪条打 ★）—— 这两样是判断，机器不许代笔。

用法：
  python shape.py --new 学习鱼 --dir .tmp/shape-demo
  python shape.py --new 学习鱼 --dir .tmp/shape-demo --force      # 覆盖已存在的

生成后自检：
  python anchor.py check --root <dir> --config <dir>/anchor-<代号>.json

设计约束：
  * **不写根目录**：必须给 --dir，避免手滑把演示文件撒进正在用的工作区；
  * 声明里只留**真必须人填**的 7 个键，其余 15 个给默认（11-27 盘点的结论）；
  * 生成的 §1 只有 1 条占位结论，锚点指向**本目录里真存在的文件**，不是假红。
"""
import argparse
import io
import json
import os
import re
import sys
import time

TODAY = time.strftime("%Y-%m-%d")
SHORT = time.strftime("%m-%d")
HM = time.strftime("%H:%M")


def w(path, text):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text if text.endswith("\n") else text + "\n")


SKEL_NOTE = ""


def build(code, session):
    summ = "摘要-%s.md" % code
    toc = "交接-%s.md" % code
    mp = "地图-%s.md" % code
    # 2026-12-03：**变更表改成工作区级**（原 `变更-<代号>.md` = 会话级）。
    # 改动原因（用户问「小锚该是会话级还是工作区级」）：变更表是**对账**用的 ——
    # 闸 40 要判「今天改动的文件都被变更行点名」，它看的是 `git` 的**工作区**改动；
    # 若按会话各开一本，多会话并行时谁也判不了谁。
    # 判据：**记录对账用的账本必须与它对账的对象同层级** —— 对象是工作区，账本就不能是会话。
    chg = "会话-变更.md"
    arch = "archive/摘要/结论-归档.md"
    kidx = "archive/摘要/结论-关键词索引.md"
    aidx = "archive/摘要/索引.md"
    files = {}

    files[summ] = """# 摘要 · {code}（`{session}`）· **{today} 版**

> 压后先读本页 → [{toc}]({toc}) → `python chg.py --today`。
> **§1 结论硬线 30 条**：到 30 就把最老的整块搬 `archive/摘要/`（11-27 定）。
> **读法**：标〔未核〕的引用前必须现跑；标〔偏好·可覆盖〕的是用户某天的要求，会被新要求覆盖。
> **缺号去哪**：全部在 [结论-归档](archive/摘要/结论-归档.md)（条数现数那个文件，别抄数）。

## 0.5 压后必读（先把主项目 §0.5 整段抄来，再改成你的）

1. 读 **★ 段** → `python check.py` → 先问「今天干什么：接片还是弄文档」。

## 0. 我是谁

- 代号 **{code}**，会话 `{session}`，签名 `{code}`。

## 1. 结论（{today} → **{short} {hm}** 本页最后更新，每条带锚点；缺号＝已毕业）

<!-- must-read: 1 — 改 ★ 标记必须同时改这一行 -->

### 1A ★ 压后必看（1 条）

1. ★ **模板占位结论**：换成你的第一条真结论；每条必须带**盘上真有的**锚点（锚点：`{mp}`）。（生成于 {short}）

### 1B ○ 常备（0 条）

## 2. 坐标卡 → 见 [{mp}]({mp})

## 3. 待办

- [ ] 把 §1 的占位结论换掉；给每条真结论配一条能现跑的命令。

## 4. 禁忌

- **别把偏好写成事实**（{short}）：§1 里「用户某天的要求」要标〔偏好·可覆盖〕，别写成事实。
""".format(code=code, session=session, today=TODAY, short=SHORT, hm=HM, toc=toc, mp=mp)

    files[toc] = """# {code} · 交接（新会话先读这一页）

**目录**（行号由 `python tocfix.py {toc}` 维护，别手改）

- 一、入口
- 二、参数
- 三、坑

## 一、入口

- 摘要：[{summ}]({summ})

## 二、参数

- 接片参数写这里（主项目的速查 §2/§2.5 是模板）。

## 三、坑

- 坑 1：（把你踩过的写下来，写清「现象 → 原因 → 改法」）
""".format(code=code, toc=toc, summ=summ)

    files[mp] = """# {code} · 文件地图

> 根目录每个 .md/.py/.js 都要在这里出现一次（`anchor.py` 27 类现查，漏一个就红）。

## 记忆三件套（`shape.py` 生成，2026-12-02 起自动列出）

- `MEMORY-{code}.md` —— 只追加记忆（写入口令 `python memory.py add`）
- `MEMORY-{code}.md.sig` —— 指纹（`memory.py sig` 写）
- `MEMORY-{code}-索引.md` —— 关键词索引（`memory.py index` 生成）

- `AGENTS.md` —— 每轮注入的常驻指令（开工三步 / 按需读三份 / 记忆礼节 / 水位）

- [{summ}]({summ}) —— 热层：结论 + 待办 + 禁忌
- [{toc}]({toc}) —— 细则：入口 / 参数 / 坑
- [{chg}]({chg}) —— 账本：一行一改，必须带 `p=`
- [{mp}]({mp}) —— 本页
""".format(code=code, summ=summ, toc=toc, chg=chg, mp=mp)

    files[chg] = ("# {code} · 变更\n\n"
                  "> 一行一改：`HH:MM 代号 改了什么 p=<水位k> 步=N`；由 `python logchange.py` 追加，别手写。\n\n"
                  "- {hm} {code} 建项目：shape.py 生成骨架、目录、索引、三份声明（生成于 {short}）  p=8k  步=1\n"
                  ).format(code=code, hm=HM, short=SHORT)

    files[arch] = """# {code} · 结论归档（冷层）

> 从 `{summ}` §1 毕业下来的整块结论，**原编号保留**。

共 （0 条；缺号＝已毕业，§1 与这里的编号并集必须恰好连续）。
""".format(code=code, summ=summ)

    files[kidx] = "# {code} · 关键词索引\n\n共 0 条（由 `python archidx.py` 从〔关键词：…〕生成，别手写）。\n".format(code=code)

    files[aidx] = "# {code} · 冷层索引\n\n- [{arch}]({arch}) —— 结论归档（0 条）\n".format(code=code, arch=arch)

    files["记账.json"] = json.dumps({
        "_说明": "记账体系声明：换项目只换这份；四个脚本以脚本所在目录为根。",
        "changelog": chg,
        "archive": "archive/会话-变更-归档-%s.md" % code,
        "index_db": "锚-变更索引-%s.db" % code,
        "index_md": "锚-变更索引-%s.md" % code,
        "titles_index": "锚-标题索引-%s.jsonl" % code,
        "roster": "系列-%s.md" % code,
        "cap": 15000,
        "keep": 30,
    }, ensure_ascii=False, indent=2) + "\n"

    # 2026-12-03：`anchor.py`/`acfg.py` **写死读 `anchor.json`**，生成代号名等于用不上。
    files["anchor.json"] = json.dumps({
        "_说明": "锚的声明：检查器只读本文件，不认识任何专名。文件名只在 files 里写一遍，别处用 $name 引用；其余吃默认。",
        "files": {
            "summary": summ,
            "archive": arch,
            "keyword_index": kidx,
            "changelog": chg,
            "map": mp,
            "toc": toc,
        },
        "index_dir": "archive/摘要",
        "layers": [
            {"name": "热", "budget": 15000, "files": ["$summary"]},
            {"name": "温", "budget": 15000, "files": ["$toc"]},
        ],
        "guard_files": ["$summary", "$toc", "$map"],
        "anchor_refs_exempt": [],
        "pressure_tiers": [55, 60, 70, 80, 90],
        "claim_gate": {"files": ["$summary", "$toc", "$map"], "exempt": ["别写", "禁忌"]},
        "memory": {"enable": True, "glob": "MEMORY-*.md"},
        "alias_gate": {"enable": True},
        "roll_gate": {"enable": True, "keep": 30, "since": ""},
        "expect_checks": 25,
    }, ensure_ascii=False, indent=2) + "\n"

    # 2026-12-01 加：**记忆三件套的起手**。设计要求早就在 anchor.json 里
    # （memory.enable + glob=MEMORY-*.md），但骨架一直没生成文件 ——
    # 于是「记忆」这套在设计上有、新项目里没有，全靠人记得跑 memory.py sig。
    mem = "MEMORY-" + code + ".md"
    files[mem] = (
        "# MEMORY · " + code + "\n\n"
        "> 只追加、永不压缩。一行一条（日期 + 事实 / 偏好 / 承诺）。删改会被 `anchor 57` 判红。\n"
        "> 这不是摘要：摘要写「我现在知道什么」，这里写「我怎么变成现在这样的」。\n"
        "> 写入口令：`python memory.py add " + mem + " 「一句话」`（同时更新指纹与索引）。\n"
        "> 压后 3 问：`python memory.py recall` · 捞旧账：`mine` / `mine --filter 词` / `grep 词`。\n\n"
        "- " + TODAY + "  〔占位〕把这条换成「用户明确说过的一件事」（偏好 / 承诺 / 教训都行）；没有就删掉本行。\n"
    )

    # 2026-12-02：**给新项目的 AGENTS.md** —— 没有它，`anchor init` 出的项目就是个空壳：
    # 摘要/交接/地图全在，但**没有一份每轮注入的指令**告诉新会话「先跑什么、按什么顺序改」。
    # 用户原话：「能让装了锚的其它鱼知道该怎么做吗」。内容刻意短（每轮注入要花 token），
    # 只放五件事：开工三步 · 按需读三份 · 改文档六步 · **记忆礼节** · 水位怎么看。
# 2026-12-03 补第五件（成熟度 ③）：原来只有「入口」没有「记忆怎么养」——
# 新项目照这份跑，摘要会单向膨胀、交接卡会写成日记。**这一段只三句，一条一个命令。**
    files["AGENTS.md"] = """# AGENTS.md — 本工作区的常驻指令（由 `anchor init` 生成，可改）

**开工三步**：`python anchor.py brief` → `python check.py`（件数现读，**全绿再动手**）→ 看 `{chg}` 尾 5 行（别只看 mtime）。
**按需读三份，别整读**：`{summ}`（**压后第一读**：§0.5 七步 + §1A ★）· `{toc}`（细则与待办，按节查）· `{mp}`（文件坐标）。
**改文档六步**：`python anchor.py guard <文件>` → 改 → `python check.py` →（根目录增删了文件才）`python genmap.py` → `python logchange.py \"时间 会话 改了什么 p=<k>\"` → `python gitsync.py`。
**压后**：先读摘要 §0.5/§1A，再做 §0.5 第 3 步的抽检；**别整篇重写摘要** —— 压后记忆是残的，要改只许追加，整篇重写留给压前。
**记忆礼节（三条，别只记不管）**：
① **落**：到 60% 就落一条到 `{summ}`，**只追加不改结构**；一条 = 一个结论 + 出处（`能现跑的命令` 或 `文件#L`），写完跑 `python logchange.py`。
② **毕业**：摘要热层 **≥85% 就先搬再追加** —— 已结案的 ○ 条搬 `archive/摘要/结论-归档.md` → `python archidx.py` → `python archidx.py --fix-counts`；**别追加到 89% 还在加**。
③ **交接**：换班/收工写交接卡，**只写三样**：**归属与在途**（谁在改什么、有没有半截的活） / **未来意图** / **权威指针** —— 事实与论证不写（它们查得到）。（若本项目另有值班锁之类的机制，那也记在第一条里。）
**水位**：只看 `python check.py --pressure` 报的「**阈值进度**」（阈值口径，不是窗口百分比）。**85% 开始收尾但不必停手**（开新任务前先落一句摘要）；**90% 先落摘要，手上这件可以做完** —— 自动压缩会留一部分尾部原文、工具调用是原子的，压缩不是灾难。**别手动压缩** —— 它留的尾部比自动少得多，还同样付重算。
""".format(summ=summ, toc=toc, mp=mp, chg=chg)

    files["禁忌-判据.json"] = json.dumps({
        "_说明": "§4 每条禁忌的判据；violation 是关键词，check 指哪个闸，graduated=已内化。",
        "taboos": [],
    }, ensure_ascii=False, indent=2) + "\n"

    # 2026-12-02 加：**完整声明骨架**。原来这里只有 12 个 key，而锚在主项目里已长到 39 个 ——
    # `shape.py --new` 建出的项目会缺 current_values / constants / token_budget / due 等一大半声明，
    # 对应的闸只能 SKIP 或退化，「带得走」实际只带走 31%（100% 目标见 anchor-skeleton.json）。
    # 现在从 `anchor-skeleton.json` 合并；缺文件就退回旧的内联最小版并明说。
    _sk = os.path.join(os.path.dirname(os.path.abspath(__file__)), "anchor-skeleton.json")
    _note = "内联最小版（没找到 anchor-skeleton.json）"
    if os.path.exists(_sk):
        try:
            import json as _json
            _d = _json.load(io.open(_sk, encoding="utf-8-sig"))
            _map = {"__SUMMARY__": summ, "__TOC__": toc, "__MAP__": mp,
                    "__CHANGELOG__": chg, "__QUICKREF__": "陪看-速查.md",
                    "__LEDGER__": "台词-片账.md", "__ITER__": "台词-迭代.md",
                    "__ROSTER__": "系列-%s.md" % code}
            def _fix(x):
                if isinstance(x, dict):
                    return {k: _fix(v) for k, v in x.items()}
                if isinstance(x, list):
                    return [_fix(v) for v in x]
                if isinstance(x, str):
                    for _a, _b in _map.items():
                        x = x.replace(_a, _b)
                    return x
                return x
            _d = _fix(_d)
            _base = _json.loads(files["anchor.json"])
            _base.update(_d)
            # 2026-12-02：`expect_checks` 原来写死 25，而 anchor.py 现在 44 点 → 闸 13 必红。
            # 「声明必须等于实际」的道理：生成时现算，别抄一个数。
            try:
                import anchor as _anchor
                _base["expect_checks"] = len(getattr(_anchor, "EXPECTED", []) or [])
            except Exception:
                _base.pop("expect_checks", None)
            files["anchor.json"] = _json.dumps(_base, ensure_ascii=False, indent=1) + "\n"
            _note = "完整骨架（%d 段，来自 anchor-skeleton.json）" % len(_base)
        except Exception as _e:
            _note = "骨架合并失败（%s），退回内联最小版" % type(_e).__name__
    global SKEL_NOTE
    SKEL_NOTE = _note

    # 2026-12-03：**把运行时脚本一起拷过去** —— 否则新项目没有 anchor.py，
    # AGENTS 里第一条命令就跑不起来（「能带走」= 0）。
    # 清单取 `anchor.json` 的 `bin_files`（发布副本 = 权威清单），源头优先 `plugins/anchor-kit/bin/`。
    _root = os.path.dirname(os.path.abspath(__file__))
    _bin = os.path.join(_root, "plugins", "anchor-kit", "bin")
    _bf = []
    try:
        _cfg = json.load(io.open(os.path.join(_root, "anchor.json"), encoding="utf-8-sig"))
        _bf = [x for x in (_cfg.get("bin_files") or []) if isinstance(x, (list, tuple)) and len(x) == 2]
    except Exception:
        _bf = []
    if not _bf:      # 退路：至少带上最关键的几个，别生成一个跑不起来的空壳
        _bf = [(n, n) for n in ("anchor.py", "check.py", "acfg.py", "logchange.py", "chg.py", "genmap.py")]
    _copied = 0
    for _src, _dst in _bf:
        _from = os.path.join(_bin, str(_dst))
        if not os.path.exists(_from):
            _from = os.path.join(_root, str(_src))
        if not os.path.exists(_from):
            continue
        try:
            files[str(_dst)] = io.open(_from, encoding="utf-8").read()
            _copied += 1
        except Exception:
            continue
    global SKEL_COPY_NOTE
    SKEL_COPY_NOTE = "运行时脚本 %d 份（清单来自 anchor.json 的 bin_files）" % _copied

    return files


def fix_toc(path):
    """把 `- 小节 ｜ L<n>` 的行号对到真实标题行（逻辑与 tocfix.py 一致，不插不删）。"""
    L = io.open(path, encoding="utf-8").read().splitlines()
    pos = {}
    for i, l in enumerate(L, 1):
        m = re.match(r"^#{2,3} (.+)$", l)
        if m:
            pos[m.group(1).strip()] = i
    n = 0
    for i, l in enumerate(L):
        m = re.match(r"^- (.+?)(?: ｜ L(\d+))?$", l)
        if not m:
            continue
        nm, cur = m.group(1).strip(), m.group(2)
        # 2026-12-01 修：**行号已退役**，目录只留节名。原实现无条件 int(group(2))，
        # 而退役后模板里的条目**没有** `｜ L<n>` → int(None) 直接 TypeError（今天实测崩过一次）。
        if nm not in pos:
            L[i] = "- %s ｜ L?" % nm
            n += 1
        elif cur is not None:
            L[i] = "- %s" % nm
            n += 1
    if n:
        w(path, "\n".join(L) + "\n")
    return n


def main():
    ap = argparse.ArgumentParser(description="给新项目一条命令长出锚的形状")
    ap.add_argument("--new", dest="code", required=True, help="代号，例：学习鱼")
    ap.add_argument("--dir", required=True, help="目标目录（必填，别写根目录）")
    ap.add_argument("--session", default="session-xxxxxxxx",
                    help="会话 id（默认占位，之后改成真 id）")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的文件")
    a = ap.parse_args()

    root = os.path.abspath(a.dir)
    if os.path.abspath(root) == os.path.abspath(os.path.dirname(__file__)):
        sys.exit("拒绝在脚本所在目录生成（会把演示文件撒进工作区）；请给 --dir 子目录")

    files = build(a.code, a.session)
    made, skipped = [], []
    for name, text in files.items():
        p = os.path.join(root, name)
        if os.path.exists(p) and not a.force:
            # 2026-12-02：**接入已有项目**时最常见的一幕 —— 用户早有自己的 AGENTS.md。
            # 覆盖它绝不允许（那是别人的规矩）；但静默跳过等于「锚挂了却没人知道怎么用」。
            # 折中：改写 `锚-入口.md`，并明说要往用户自己的 AGENTS.md 里加一行。
            if name == "AGENTS.md":
                # 2026-12-02 三层接入（查过 `@deepseek-ai/dsh-agent-instructions` 的实现）：
                # 候选顺序 = AGENTS.md / CLAUDE.md（项目）→ AGENTS.local.md / CLAUDE.local.md（本地覆盖，
                # 通常不进 git）。所以「往用户的 AGENTS.md 里塞一行」是下策；**本地覆盖才是最软的落点**。
                entry = os.path.join(root, "锚-入口.md")
                if not os.path.exists(entry):
                    w(entry, text)
                    print("  ! AGENTS.md 已存在 → 内容改写到 **锚-入口.md**（不动你的主文件）")
                local = os.path.join(root, "AGENTS.local.md")
                if os.path.exists(local):
                    print("  = AGENTS.local.md 也已存在 → 请手动加一行："
                          "「开工先读 锚-入口.md」（本地覆盖，默认不进 git）")
                else:
                    w(local, "# 本地覆盖（不进 git）—— 由 anchor init 生成\n\n"
                             "- 开工先读 `锚-入口.md`（锚的入口：开工三步 / 读哪三份 / 改文档六步）\n")
                    print("  + AGENTS.local.md  ← **只加一行指针**，不动你的 AGENTS.md（本地覆盖默认不进 git）")
                continue
            skipped.append(name)
            continue
        w(p, text)
        made.append(name)
    n = fix_toc(os.path.join(root, "交接-%s.md" % a.code))

    # 记忆三件套的第 2、3 件：指纹 + 关键词索引（由 memory.py 生成，别手写）
    mem_note = "（未生成：旁边没有 memory.py）"
    mem_path = os.path.join(root, "MEMORY-%s.md" % a.code)
    if os.path.exists(mem_path):
        try:
            # 2026-12-03 修：原来 `import memory as _mem` 用的是**工作区那份**，
            # 而 memory.py 以 `__file__` 目录当根 → 索引被写进工作区，项目里留下手写空壳，
            # 闸 57「索引与日志不一致」必红（手跑能修，正是因为用的是项目里那份）。
            # 判据：**生成别人的项目，就必须跑别人的那份工具**。
            import subprocess as _sp
            _ok = True
            for _argv in (["sig", "MEMORY-%s.md" % a.code],
                          ["index", "MEMORY-%s.md" % a.code]):
                _r = _sp.run([sys.executable, "memory.py"] + _argv,
                             cwd=root, capture_output=True, timeout=60)
                if _r.returncode != 0:
                    _ok = False
            mem_note = "指纹 + 索引已生成" if _ok else "指纹/索引退出非零（闸 57 会红）"
        except Exception as _e:
            mem_note = "指纹/索引生成失败：%s" % type(_e).__name__

    print("== shape · %s → %s ==" % (a.code, root))
    for name in made:
        p = os.path.join(root, name)
        print("  + %-26s %6d 字符" % (name, len(io.open(p, encoding="utf-8").read())))
    for name in skipped:
        print("  = %-26s 已存在，跳过（--force 覆盖）" % name)
    print("  目录行号：校正 %d 条" % n)
    print("  记忆三件套：%s（动它只走 `python memory.py add`）" % mem_note)
    print("  声明骨架：%s" % SKEL_NOTE)
    print("\n自检：python anchor.py check --root %s --config %s"
          % (a.dir, os.path.join(a.dir, "anchor.json")))
    print("人只填两样：§1 的**内容**（编号 / 哪条毕业 / 哪条打 ★）—— 这两样是判断，机器不代笔。")


if __name__ == "__main__":
    main()
