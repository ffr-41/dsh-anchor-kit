# -*- coding: utf-8 -*-
# ！！发布副本，别在这里改功能。来源：根目录 acfg.py（sha256:ba57fd0e）。
#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
"""acfg.py —— 主锚链共用的一小份「名字表」：把硬编码文件名收进声明。

为什么有它（2026-11-28）：`cardstat` / `rollmail` / `rollchangelog` / `finder` /
`debts` / `syncwatch` / `owner` 这七件都只依赖**抽象概念**（摘要、变更、信箱、归档），
但名字是写死的 —— 于是它们只能留在陪看工作区，带不走。

读法：`记账.json` 优先，其次 `anchor.json`，都没有就用下面 DEFAULTS。
**任何脚本 import 失败都要能继续跑**（用户可能只拷了一个脚本），所以调用方要 try/except。
"""
import io
import json
import os

DEFAULTS = {
    "changelog": "会话-变更.md",
    "changelog_archive": "archive/会话-变更-归档.md",
    "mailbox": "鱼-信箱.md",
    "mailbox_archive": "archive/鱼-信箱-归档.md",
    "roster": "系列-大肥鱼.md",
    "summary_prefix": "摘要-",
    "summary_suffix": ".md",
    "archive_dir": "archive/摘要",
    "ledger": "台词-片账.md",
    "quickref": "陪看-速查.md",
    "handoff": "陪看-交接.md",
    "envdoc": "陪看-环境交接.md",
    "agents": "AGENTS.md",
    "catalog": "台词-目录.md",
    "iteration": "台词-迭代.md",
    "iteration_archive": "台词-迭代-归档.md",
    "summary": "摘要-初号机.md",
    "index_dir": "archive/摘要",
    "cap": 15000,
    "keep": 30,
    "mailbox_keep": 10,
}


def _read_json(p):
    try:
        with io.open(p, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return {}


def load(root="."):
    """返回名字表（带默认值）。只读，不建文件。"""
    out = dict(DEFAULTS)
    jizhang = _read_json(os.path.join(root, "记账.json"))
    anchor = _read_json(os.path.join(root, "anchor.json"))
    files = anchor.get("files") or {}

    def take(key, val):
        if isinstance(val, str) and val:
            out[key] = val

    # 2026-11-29：**名字表里的键，记账.json 有就认**。原来只 take 了 9 个，

    # 于是 `quickref` / `ledger` / `iteration` 写了也不生效 —— 换项目测试当场抓到

    # （声明了 `速查B.md`，doccheck 仍去读写死的 `陪看-速查.md`，直接 FileNotFound）。

    for _k in list(out):

        take(_k, jizhang.get(_k))


    take("changelog", jizhang.get("changelog"))
    take("changelog_archive", jizhang.get("archive"))
    take("mailbox", jizhang.get("mailbox"))
    take("mailbox_archive", jizhang.get("mailbox_archive"))
    take("roster", jizhang.get("roster"))
    take("handoff", jizhang.get("handoff"))
    take("envdoc", jizhang.get("envdoc"))
    take("catalog", jizhang.get("catalog"))
    take("iteration", jizhang.get("iteration"))
    take("summary", files.get("summary") or jizhang.get("summary"))
    take("archive_dir", jizhang.get("archive_dir") or anchor.get("index_dir"))
    take("index_dir", anchor.get("index_dir") or jizhang.get("archive_dir"))
    if isinstance(jizhang.get("cap"), int):
        out["cap"] = jizhang["cap"]
    if isinstance(jizhang.get("keep"), int):
        out["keep"] = jizhang["keep"]
    if isinstance(jizhang.get("mailbox_keep"), int):
        out["mailbox_keep"] = jizhang["mailbox_keep"]

    # 摘要按 files.summary 的真实前缀推（`摘要-鱼5.md` → `摘要-`），推不出就用默认
    s = files.get("summary") or ""
    if isinstance(s, str) and s.endswith(".md") and "-" in os.path.basename(s):
        base = os.path.basename(s)
        out["summary_prefix"] = base[:base.rindex("-") + 1]
    return out


def is_summary(name, cfg):
    return name.startswith(cfg["summary_prefix"]) and name.endswith(cfg["summary_suffix"])


if __name__ == "__main__":
    print(json.dumps(load(), ensure_ascii=False, indent=2))
