# -*- coding: utf-8 -*-
"""genbin.py —— 由**根目录脚本**生成 `bin/` 发布副本（P0：消灭第二份）。

和它替换掉的 `syncbin.py` 差在哪（2026-11-29）：
  · 旧版把「同步日」写进头 → **同一份源两天生成两次就不一样**，没法判等；
    新版写**源文件 sha256 前 8 位** → 同样的源永远生成同样的副本，可以 `--check`。
  · 旧版只能写；新版有 `--check`（0 一致 / 1 有差异 / **2 bin 不存在 = 未打包，算 SKIP**）。
  · 生成物**不再进 git**（`.gitignore` 已排除），唯一的源是根目录那 17 个文件 + `postcompact.js`。

用法：
    python plugins/anchor-kit/genbin.py            # 生成/刷新
    python plugins/anchor-kit/genbin.py --check    # 只比对（CI/体检用）
    python plugins/anchor-kit/genbin.py --dry      # 看清单不写盘
"""
import hashlib
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))      # 工作区根
BIN = os.path.join(HERE, "bin")

MODE_CHECK = "--check" in sys.argv
MODE_DRY = "--dry" in sys.argv

# (源文件名, 发布副本名)；只有 js→cjs 需要改名（包是 type: module）
# 2026-12-02：发布名单搬进 `anchor.json` 的 `bin_files`（声明层）。
# 判据：带什么必须是**可审计的数据**，不是脚本里的一段常量。
_MANIFEST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "anchor.json")
_DEFAULT = [
    ("anchor.py", "anchor.py"),
    ("check.py", "check.py"),
    ("chg.py", "chg.py"),
    ("acfg.py", "acfg.py"),
]


def _load_files():
    """从 anchor.json 读 `bin_files`；读不到就退回最小表并说明。"""
    try:
        import json as _json
        _d = _json.load(io.open(_MANIFEST, encoding="utf-8-sig"))
        _fl = _d.get("bin_files") or []
        if _fl:
            return [tuple(x) for x in _fl if len(x) == 2], "anchor.json"
    except Exception:
        pass
    return _DEFAULT, "内置最小表（没读到 anchor.json 的 bin_files）"


FILES, FILES_SRC = _load_files()

PY_HDR = ("# -*- coding: utf-8 -*-\n"
          "# ！！发布副本，别在这里改功能。来源：根目录 {src}（sha256:{h}）。\n"
          "#    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。\n")
JS_HDR = ("// ！！发布副本，别在这里改功能。来源：根目录 {src}（sha256:{h}）。\n"
          "//    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。\n")

STRIP = ("# -*- coding", "#!", "// ！！", "# ！！", "//    来源", "#    来源",
         "#    改法", "//    改法", "# ！！发布副本", "// ！！发布副本")


def render(src, dst):
    sp = os.path.join(ROOT, src)
    raw = io.open(sp, "rb").read()
    h = hashlib.sha256(raw).hexdigest()[:8]
    body = raw.decode("utf-8-sig")
    lines = body.splitlines()
    while lines and any(lines[0].startswith(p) for p in STRIP):
        lines = lines[1:]
    # 2026-12-02 **真 bug**：原来不分类型，一律加 3 行 `#` 头 —— 对 `.py` 是注释，
    # 对 **`.json` 直接破坏 JSON**：`bin/anchor-skeleton.json` 从此解析不出 →
    # `shape.py` 合并骨架抛 JSONDecodeError → 用 bin 播种的新项目**只带 12/35 段声明**
    # （`anchor_init.py` 打印的是「内联最小版」，没人注意）。而 `genbin --check` 比的是
    # 「头+正文」，两边一致 → **一直是绿的**。判据：**带注释的发布副本只适用于代码文件**。
    if dst.endswith(".json"):
        return body, h
    hdr = (JS_HDR if dst.endswith((".js", ".cjs", ".mjs")) else PY_HDR).format(src=src, h=h)
    return hdr + "\n".join(lines) + "\n", h


def _stamp_kit_version():
    """把「这批 bin 是从哪个版本生成的」写进 `anchor.json`。

    判据：**项目里的副本是哪个版本，必须可查** —— 否则「闸变了」和「记录坏了」永远分不清。
    只在真正生成时写；`--check` / `--dry` 是只读，不写。
    用**文本内插**而不是 `json.dumps` 整篇重写：整写会把 44 个键的排版全翻一遍，diff 没法看。
    """
    pkg = os.path.join(HERE, "package.json")
    man = os.path.normpath(_MANIFEST)
    try:
        ver = str(json.load(io.open(pkg, encoding="utf-8-sig")).get("version") or "")
        if not ver:
            return
        raw = io.open(man, encoding="utf-8-sig").read()
    except Exception as e:
        print("  \u26a0 kit_version 没写（%s）" % type(e).__name__)
        return
    _pat = r'"kit_version"\s*:\s*"[^"]*"'
    # 2026-12-03 修：**「没变化」不等于「不存在」**。
    # 旧写法 `sub → if new == raw: 插入`，在版本已经正确时 sub 是 no-op、new == raw，
    # 于是每次都多插一行；json.load 取最后一个键 → 读到旧值 → 闸 62 一直报落后。
    if re.search(_pat, raw):
        new = re.sub(_pat, '"kit_version": "%s"' % ver, raw, count=1)
    else:
        new = raw.replace("{\n", '{\n  "kit_version": "%s",\n' % ver, 1)
    if new == raw:
        if re.search(_pat, raw):
            return                      # 已经是这个版本，什么都不用做
        print("  \u26a0 kit_version 没写（anchor.json 结构不认识）")
        return
    io.open(man, "w", encoding="utf-8", newline="\n").write(new)
    # 写完自检：**只许有一行** —— 重复键会让 json.load 静默取最后一个
    if len(re.findall(_pat, new)) > 1:
        print("  \u26a0 anchor.json 里出现重复的 kit_version（%d 行）—— 请手工清成一行"
              % len(re.findall(_pat, new)))
        return
    print("  anchor.json: kit_version = %s" % ver)


def main():
    if not os.path.isdir(BIN):
        if MODE_CHECK:
            print("bin/ 不存在（未打包状态）—— 视为 SKIP")
            return 2
        os.makedirs(BIN, exist_ok=True)

    same, diff, missing = [], [], []
    for src, dst in FILES:
        sp = os.path.join(ROOT, src)
        if not os.path.exists(sp):
            print("  !! 缺源 %s（FILES 写错了？）" % src)
            return 1
        out, h = render(src, dst)
        dp = os.path.join(BIN, dst)
        if MODE_CHECK:
            if not os.path.exists(dp):
                missing.append(dst)
            elif io.open(dp, encoding="utf-8").read() != out:
                diff.append(dst)
            else:
                same.append(dst)
        elif MODE_DRY:
            print("  = %-18s ← %-18s sha %s" % (dst, src, h))
        else:
            io.open(dp, "w", encoding="utf-8", newline="\n").write(out)
            print("  + %-18s ← %-18s sha %s" % (dst, src, h))

    if MODE_CHECK:
        print("bin 一致 %d · 有差异 %d · 缺失 %d（共 %d）"
              % (len(same), len(diff), len(missing), len(FILES)))
        if diff:
            print("  FAIL 有差异：%s  → 跑 python plugins/anchor-kit/genbin.py" % " ".join(diff[:6]))
        if missing:
            print("  FAIL 缺失：%s" % " ".join(missing[:6]))
        # 2026-12-02 加：**名单外的多余文件也要报**。起因：`bin_files` 撤掉 `cardstat.py` 后
        # 这里仍报「一致 26 / 缺失 0」—— 名单是新的、目录里那份旧副本没人提，报绿等于说谎。
        # 只报不删（自动删文件太危险），由人确认后手动清。
        try:
            _want = {dst for _s, dst in FILES}
            try:
                _ok = set(json.load(io.open(os.path.join(HERE, "..", "..", "anchor.json"),
                                            encoding="utf-8-sig")).get("bin_extra_ok") or [])
            except Exception:
                _ok = set()
            _want |= _ok
            _extra = sorted(f for f in os.listdir(os.path.join(HERE, "bin"))
                            if f not in _want and not f.startswith(".") and f != "__pycache__")
        except Exception:
            _extra = []
        if _extra:
            print("  ⚠ 名单外 %d 个（bin 里是旧副本）：%s" % (len(_extra), " ".join(_extra[:8])))
            print("    → 确认后手动删，或把它们加回 anchor.json 的 bin_files")
        return 0 if not (diff or missing) else 1
    # 清掉 bin/__pycache__：直接跑过 bin 副本就会生成，而 `npm pack` 会把整目录打进包里
    # （实测多 2 个 .pyc；.npmignore 对 `files` 里的目录不管用，所以从源头清）
    _pyc = os.path.join(BIN, "__pycache__")
    if os.path.isdir(_pyc):
        import shutil
        shutil.rmtree(_pyc, ignore_errors=True)
        print("  已清 bin/__pycache__（免得被打进包）")
    if MODE_DRY:
        print("\n共 %d 个（dry-run，没写盘）" % len(FILES))
    else:
        print("\n生成 %d 个 → %s" % (len(FILES), BIN))
        _stamp_kit_version()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
