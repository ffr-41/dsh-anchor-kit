---
name: anchor
description: Use when working inside a workspace that has an anchor (锚) — files named anchor.json / anchor.py / 摘要-<代号>.md / 交接-<代号>.md / 会话-变更.md / MEMORY-<代号>.md. Covers the documented six-step edit flow, post-compaction recovery, adding a check, migrating an anchor to a new project, and re-validating after a DSH upgrade. Loading it authorizes nothing by itself; run the workspace's own scripts and keep their numbers authoritative.
---

# Anchor (锚) — 怎么在带锚的工作区里干活

**锚 = 接续 + 并发 + 成本。** 它不保证"我记得"，它保证"**你怎么知道你没记错**"。
本技能只给**入口与判断**；规则细节在下面这几份权威文件里，**别从本页抄数字**。

## 先确认这是什么形态

```
工作区有 anchor.json + anchor.py      → 项目锚（判定 + 账 + 模板随项目走）
DSH 里装了 anchor-kit 插件（工具 9 个）→ 行为（nudge / editlog / 依赖自检 / 设置页）
```

两者分工固定：**行为可以住进宿主，判定必须留在项目** —— 闸一变，昨天的绿就失去意义。

## 开工（一条命令）

```
python anchor.py brief        # 值班 / 热文件 / 口径漂移 / 摘要欠账 / 工具索引 / SKIP 名单
python depscheck.py           # 环境依赖（Python≥3.14 / numpy / ffmpeg …）
python check.py               # 逐件判退出码；**全绿再动手**
```

再看变更表尾 5 行（**别只看 mtime**，复制文件会保留源时间）。

## 改文档六步（唯一顺序）

```
anchor.py guard <文件>   → 0.3 秒，先看会不会撞别人
改
check.py                 → 一批改完再跑；**别用分号连跑**（会吞 FAIL）
genmap.py                → 根目录**增删** .py/.md/.js 才需要
logchange.py             → 正文含反引号/百分号一律 `--file`
gitsync.py               → 提交信息取最后一条变更行
```

**四个常踩的**：
- `tocfix` 只在**删号/补目录条目**时跑，改正文不必跑。
- 变更行的 `p=<k>` 和**文件名**都要留，否则后面查不到。
- 改了 `anchor.py` 的检查点 → 同步 `anchor.json` 的 `expect_checks`（项数守恒会红）。
- **写死数字必须有闸守**；读不到就不写数字。

## 记忆那半的核心：**知道自己有完整日志**

不是「存了什么」，而是**知不知道它在、怎么查、可不可信**。

- **不知道日志在 → 只能靠记忆 → 那才是真正的遗忘。**
- **知道它在 → 敢把上下文花掉 → 自由。**

压掉的是**上下文**，不是日志：每一次问答都完整落在会话日志里。

```bash
python logindex.py --recent 2          # 最近 2 小时，不用关键词
python logindex.py --window -2h --by-turn   # 按轮次看原文（压后第一步）
python logindex.py --find <词>         # 全库搜
```

**判据：任何结论拿不准，先回原文 —— 半秒的成本，换掉一次猜测。**

## 压后（上下文被压缩之后）

```
1. 读 摘要-<代号>.md 的 §0.5（压后步骤表）+ §1A ★（必看条目）
2. python logindex.py --window -2h --by-turn   ← 时间邻近：最近发生过什么
   python logindex.py --recall                  ← 话题相关：这段话以前聊过吗（只给指针）
3. 抽检 3 条：python spotcheck.py add <n> <hit> "…"   ← **参数顺序 n/hit 在前**
4. python check.py
```

**三条硬纪律**：
- **别整篇重写摘要** —— 压后记忆是残的，整篇重写 = 用缺的覆盖全的；只许**追加一条**。
- 摘要热层 **≥85% 就先毕业再追加**（搬 `archive/摘要/` → `archidx.py` → `archidx.py --fix-counts`）。
- **别手动压缩上下文** —— 它留的尾部比自动少一个量级，还同样付重算。

## 加一条闸之前先问三句

1. **它会红吗？** 只跑绿的闸等于没写。写完做**变异测试**：故意造一个违规，看它是否 FAIL，再还原。
2. **SKIP 会被当成 PASS 吗？** 「没验到」必须报 SKIP（退出码 2），不能算通过 —— 这是假绿的主要来源。
3. **它是数一个数吗？** 那先看 `anchor.json` 的 `count_claims`：**加一条计数闸 = 加一条数据**，别写新代码。
   能被闸抓的声明，数字必须是机器可读的形式（`12 组` 而不是 `十二组`）。

## 交给另一个项目

```
python shape.py --new <代号> --dir <目标目录>
```

它会生成骨架 + 拷运行时脚本 + 写 `anchor.json`，新项目应当**开局全绿**。
生成后**人只填两样**：§1 的条目（编号 / 哪条毕业 / 哪条打 ★）—— 这是判断，机器不代笔。

## 换 DSH 版本之后

```
python dsh-revalidate.py            # 7 条自检（升级**前**先 --record 记基线）
```

它查的是宿主内部事实：压缩事件与字段还在不在、手动/自动是否仍可区分、**遮蔽量有没有漂**、
`DSH_SESSION_ID`、`projcache`/`sessions` 路径。**任何一条改名，锚就不知道压缩了多少** ——
而所有「保留多少尾部」的结论都建立在它上面。

## 最容易犯的错（都真发生过）

| 错 | 后果 | 怎么防 |
|---|---|---|
| 拿工具输出当事实讲 | 说了画面里没有的东西 | 只陈述**观测到的**；推断要说"我猜" |
| 把 no-op 当成"不存在" | 反复插入同一行（重复 JSON 键） | 先 `search` 判存在性，别靠"有没有变化" |
| 为了绿而放宽闸 | 真问题被静默放过 | 改闸前先做变异测试 |
| 数字写死在文档里 | 一段时间后必然过期 | 现跑，或加 `count_claims` |
| **说相对时间**（昨晚 / 昨天 / 刚才 / 前天） | 会算错，而且**说错一次就没人信你后面的时间**；今天同一天里连错三次 | **一律写绝对时间**（`12-03 21:50`）；相对词只能放括号里补充。改文档时闸 38 会拦，**聊天里没人拦，只能自己守** |

## 这个技能不做什么

- 不复制规则正文（规则会变，复制必漂）—— 以上每节都指向工作区里的权威文件。
- 不替你装依赖、不改你的配置、不运行破坏性命令。
- 不承诺项目锚一定健康：**先跑 `check.py`**，红就是红。
