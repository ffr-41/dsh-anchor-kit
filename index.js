/**
 * @local/dsh-anchor-kit — 锚的三件合一一包（v0.1.0，本地试验）。
 *
 * 三个特性，各自可单关（config.nudge / config.editlog / config.check）：
 *   1) nudge   ：compaction/end → 往同一会话注入「先读摘要 §0.5+§1A」
 *   2) editlog ：write/edit 记流水 + 掉块守卫（只写日志，不改文件、不发消息）
 *   3) check   ：工具 anchor_check —— 在会话工作目录跑 `python anchor.py check`
 *
 * 为什么合一：三件都属「锚」，分开发=三个版本号/三份配置/三个安装动作；
 * 合一的代价是爆炸半径变大，所以每个特性都独立 try/catch，一个挂了不影响另两个。
 */
import { execFile } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

export const name = 'anchor-kit';
export const inject = ['tools'];

const TRACE = path.join(os.homedir(), '.dsh', 'anchor-kit.log');
function trace(msg) {
  try {
    if (fs.existsSync(TRACE) && fs.statSync(TRACE).size > 200_000) fs.writeFileSync(TRACE, '');
    fs.appendFileSync(TRACE, new Date().toISOString() + '  ' + msg + '\n');
  } catch { /* 写不了就算了 */ }
}

function summaryFor(sessionId, cwd) {
  const dir = cwd || process.cwd();
  const sid8 = String(sessionId || '').replace(/^session-/, '').slice(0, 8);
  try {
    for (const f of fs.readdirSync(dir)) {
      if (!/^摘要-.*\.md$/.test(f)) continue;
      let head = '';
      try { head = fs.readFileSync(path.join(dir, f), 'utf8').slice(0, 800); } catch { continue; }
      const m = head.match(/session-([0-9a-f]{8})/i);
      if (m && sid8 && m[1].toLowerCase() === sid8.toLowerCase()) return f;
    }
  } catch { /* ignore */ }
  try {
    const cfg = JSON.parse(fs.readFileSync(path.join(dir, 'anchor.json'), 'utf8'));
    const f = cfg?.files?.summary || cfg?.summary;
    if (typeof f === 'string' && f) return f;
  } catch { /* ignore */ }
  try {
    const hits = fs.readdirSync(dir).filter((f) => /^摘要-.*\.md$/.test(f));
    if (hits.length === 1) return hits[0];
  } catch { /* ignore */ }
  return null;
}

/**
 * 唯一的注入实现（2026-11-29 合并）。
 *
 * 原来 nudge 与 notify 各写一份，只差 `source.kind` 和报错文案 —— 两条实现必然漂：
 * 一份写 `ctx.get(...)`、另一份写 `ctx.get?.(...)`，连兜底都不同。
 * 现在只有这一处：resolveAgent → followup → flush。**改注入行为只改这里。**
 *
 * 为什么叫 `injectInto` 而不是 `inject`：本文件已 `export const inject = ['tools']`（Cordis 的服务依赖
 * 声明），同名会 `Identifier 'inject' has already been declared`，**整包加载失败**（2026-11-29 合并时踩到）。
 *
 * @param {string} kind 写进事件的 `source.kind`，用来在会话日志里分清是谁注入的
 */
async function injectInto(ctx, sid, text, kind) {
  const { randomUUID } = await import('node:crypto');
  const sc = ctx.get?.('sessionController');
  if (!sc?.resolveAgent) throw new Error('宿主没有 sessionController');
  const resolved = await sc.resolveAgent(sid);
  if (!resolved || resolved.error || !resolved.agent) throw new Error('resolveAgent 失败');
  resolved.agent.followup({
    id: randomUUID(),
    role: 'user',
    content: [{ type: 'text', text: String(text ?? '') }],
    source: { kind: String(kind || 'anchor-kit') },
  });
  const sessions = ctx.get?.('sessions');
  if (sessions?.flush) await sessions.flush(resolved.agent.session);
}

/**
 * 摘要里的两个小计数现读，不写死。
 * 2026-11-30 实测：nudge 文案原来写死「压后 7 步」「★ 7 条」，而摘要实际是 6 条 ★ ——
 * 正是本仓库 #48 那条「派生件一律生成，不手写」的反例：数字只要有确定来源，第二份手写必漂。
 * 两个来源本身都有闸守（`anchor 20` 查 ★ 段头声明 = 实测），所以解析声明值是可信的。
 * 读不到就退回不带数字的说法 —— 绝不猜。
 */
function sectionCounts(cwd, sumFile) {
  try {
    const t = fs.readFileSync(path.join(cwd || process.cwd(), sumFile), 'utf8');
    const steps = (t.match(/^##\s*0\.5[^\n]*?(\d+)\s*步/m) || [])[1];
    const star = (t.match(/^###\s*1A[^\n]*?(\d+)\s*条/m) || [])[1];
    // 2026-12-03（P1-5）：**节号存在性**也要报 —— 解析不到数字 ≠ 这个节没有；
    // 而节真没有时，通知里还写「§0.5 必读」就是让人去找不存在的东西（读错节比不读更糟）。
    const has05 = /^##\s*0\.5/m.test(t);
    const has1A = /^###?\s*1A/m.test(t) || /must-read:/.test(t);
    return { steps, star, has05, has1A };
  } catch { return {}; }
}

/* ---------------- 1) nudge ---------------- */
function startNudge(ctx, config, log) {
  if (typeof ctx.on !== 'function') return null;
  const extra = String(config.text || '').trim();
  // 2026-12-03：缓存 compaction/summary 里的实数（end 事件本身没有 token 数）
  const CMP_CACHE = new Map();          // compactionId -> {tokens,start,end}
  const CMP_COUNT = { manual: 0, auto: 0 };  // 本会话压缩次数（手动/自动）
  const CMP_SEEN = { at: 0, last: '' };      // 最近一次看到 compaction 事件

  // 2026-12-02：**两级单向门**（用户「90%±2% 区间是不是更合理」→「改」）。
  // 为什么不用对称区间 [88,92]：压力不是均匀涨的（单轮实测能跳 3–6%），
  // 检查点 87% → 下个检查点 93% 就会**永远不推**。单向门（≥X 永久成立）才不会漏。
  // 为什么两级：90% 对「人」已经晚了 —— 落摘要本身要 3–5 轮、实测涨 1.1–1.2%，
  // 所以 85% 给「该收了」，90% 只给「别再动」。
  const LEVELS = [
    { key: 'soft', pct: 85, tag: '【收尾·85%】' },
    { key: 'hard', pct: 90, tag: '【收尾·90%】' },
  ];
  const firedThresholdNudge = new Set();   // 键 = `${sid}#${level.key}`，各推一次
  // 2026-12-03 修：原来是**一个全局变量**——任何会话（subagent / team / 另一个标签页）的 turn/end
  // 都会占用这 5 分钟窗口，把主会话自己的检查挤掉。节流必须**按会话**。
  const lastCheckBySid = new Map();        // sid -> 上次检查的毫秒
  const CHECK_EVERY_MS = 5 * 60 * 1000;    // 同一会话两次检查至少隔 5 分钟
  function maybeThresholdNudge(session) {
    try {
      const sid = session?.header?.id ?? session?.id;
      if (!sid) { trace('threshold nudge: 没有 sid，跳过'); return; }
      if (LEVELS.every((lv) => firedThresholdNudge.has(sid + '#' + lv.key))) return;
      const now = Date.now();
      if (now - (lastCheckBySid.get(sid) || 0) < CHECK_EVERY_MS) return;
      lastCheckBySid.set(sid, now);
      if (lastCheckBySid.size > 200) lastCheckBySid.clear();   // 防长跑泄漏（清空只是多查一次）
      // editlog 同款 fallback：宿主里会话 cwd 可能为空，`process.cwd()` 也能落到工作区
      const cwd = session?.header?.cwd || session?.cwd || config.cwd || process.cwd();
      trace('threshold check：cwd=' + cwd);
      runPy(ctx, { root: cwd, env: { DSH_SESSION_ID: String(sid) } },
        ['check.py', '--pressure'], 15000)
        .then((r) => {
          const out = String(r?.stdout || '');
          if (!r || r.ok === false) { trace('threshold check：runPy 失败 exit=' + String(r?.exit) + ' err=' + String(r?.stderr || '').slice(0, 120)); return; }
          const m = out.match(/阈值进度\s*([\d.]+)%/);
          if (!m) { trace('threshold check：输出里没有「阈值进度」，stdout 头=' + out.slice(0, 120)); return; }
          const pct = Number(m[1]);
          // 只推**跨过的最高一级**，并把更低的标记为已推（跨两档时不连珠炮）
          const crossed = LEVELS.filter((lv) => pct >= lv.pct && !firedThresholdNudge.has(sid + '#' + lv.key));
          if (!crossed.length) return;
          const top = crossed[crossed.length - 1];
          for (const lv of crossed) firedThresholdNudge.add(sid + '#' + lv.key);
          const body = top.key === 'soft'
            ? [
              top.tag + ' 阈值进度 ' + pct.toFixed(1) + '%（**阈值口径**，不是窗口百分比）。',
              '**开始准备收尾，但不必停手** —— 手上这件可以做完。**开新任务之前**先落一句摘要（只追加，3 行也算）。',
              '为什么不再要求立刻停：自动压缩会**按宿主配置保留一段最近上下文**（`retainRatio` 默认 0.16；**实测一次保留约 32%**）、工具调用是原子的、变更表已记；'
              + '压后 nudge 会提醒「用尾部核最近 3 条」。**压缩不是灾难，只是视线转移。**',
              '到 90% 我会再叫一次（那时改成：先落摘要，再做完手上这件）。',
            ].join('\n')
            : [
              top.tag + ' 阈值进度 ' + pct.toFixed(1) + '%（剩 ' + (100 - pct).toFixed(1) + '% 到压缩阈值）。',
              '**先落一句摘要**（§0.5 第 5 步：只追加、不改结构），然后**可以做完手上这一件** —— 不要求停手。',
              '依据：宿主压缩策略的 `retainRatio` 默认 **0.16**（相对「窗口 − 预留输出」）；工具调用**原子**，'
              + '不会「写一半」；变更表 + 日志都在。**别手动 /compact** —— 它保留的最近上下文明显少于自动压缩，还同样付全量重算。',
              '真要停就提醒开新会话（读摘要 ≈¥0.015 起步）；不强行要求。压后第一件事：'
              + '**用尾部原文核最近 3 条**；摘要热层 ≥85% 就先毕业再追加。',
              '本档每会话只推这一次。',
            ].join('\n');
          return Promise.resolve(injectInto(ctx, sid, body, 'anchor-kit'))
            .then(() => { log('threshold nudge injected', sid + ' ' + top.key); trace('threshold nudge ok sid=' + sid + ' level=' + top.key + ' pct=' + pct); })
            .catch((e) => trace('threshold nudge failed: ' + String(e?.message ?? e)));
        })
        .catch((e) => trace('threshold nudge error: ' + String(e?.message ?? e)));
    } catch (e) { trace('threshold nudge hook error: ' + String(e?.message ?? e)); }
  }
  const off = ctx.on('session/event', (session, event) => {
    try {
      const type = String(event?.type || '');
      // 2026-12-02 新增（用户「试试」）：**跨 90% 阈值推一次**（压前收尾提醒）。
      // 为什么是「事件驱动一次」而不是定时轮询：定时每 15 分钟唤醒一次 = 每次一整轮上下文，
      // 而 90% 只会跨过一次。挂在 `turn/end` 上、每会话只推一次、检查节流 5 分钟。
      // 2026-12-02 第二次修：只挂 `turn/end` 实测**一条 trace 都没有**（静默）；editlog 挂的
      // `tool/call`/`tool/result` 是确定会来的 → 两个都挂，节流兜住频率。
      if (type === 'turn/end' || type === 'tool/result') { maybeThresholdNudge(session); return; }
      // 2026-12-03：summary 事件才带 shadowedTokenCount / shadowedRange —— 先缓存，等 end 用
      if (type === 'compaction/summary' || type === 'compaction/end') {
        CMP_SEEN.at = Date.now();
        CMP_SEEN.last = type;
      }
      if (type === 'compaction/summary') {
        const dd = (event && event.data) || {};
        const rng = dd.shadowedRange || {};
        const cid = String(dd.compactionId || '');
        if (cid) CMP_CACHE.set(cid, { tokens: dd.shadowedTokenCount, start: rng.start, end: rng.end });
        return;
      }
      if (type !== 'compaction/end') return;
        // ---- 2026-12-03 重写：按「手动 / 自动」分叉，并带上本次实数 ----
        // 为什么分叉：手动压缩保留的最近上下文**明显少于自动**（体感差一个量级）。
  // 具体比例不写死：宿主 `retainRatio` 默认 0.16，实际量随窗口与预留输出变 —— 写死的数一定会过期。
        // 为什么带数：`compaction/end` 自己没有 token 数，数在 `compaction/summary` → 先缓存。
        const sid = session?.header?.id ?? session?.id;
        if (!sid) return;
        const cwd = session?.header?.cwd || session?.cwd || config.cwd || '';
        // 2026-12-03：**找不到摘要就不假装有**。原来这里兜底成占位名，通知会让模型去读不存在的文件；
      // 现在记下 null，下面走「聊天模式」（只说日志完好与怎么查）。
      const sumHit = summaryFor(sid, cwd);
      const sum = sumHit || '摘要-<代号>.md';
      const chatMode = !sumHit;
        const { steps, star, has05, has1A } = sectionCounts(cwd, sum);
        const at05 = steps ? `§0.5（压后 ${steps} 步）` : '§0.5（压后必读）';
        const at1A = star ? `§1A ★（${star} 条）` : '§1A ★（必看）';
        // 2026-12-03（P1-5）：三态 —— 两个节都在 / 只有一个 / 都没有（结构不同）。
        const hasNone = !has05 && !has1A;
        const readLine = hasNone
          ? `读 \`${sum}\`（**这份摘要的结构与默认不同：没有 §0.5 / §1A** —— 别去找节号，`
            + '改读两样：**标 ★ 的结论** 与任何带「压后」字样的段；都找不到就整读一遍，**别猜**），跑 `python check.py`。'
          : (has05 !== has1A)
            ? `读 \`${sum}\` 的 ${has05 ? at05 : at1A}（**另一个节这份摘要里没有，别找**），跑 \`python check.py\`。`
            : `读 \`${sum}\` 的 ${at05}和 ${at1A}，跑 \`python check.py\`。`;
        const ev = (event && event.data) || event || {};
        const byUser = Boolean(ev.sourceCommandId);
        const info = CMP_CACHE.get(String(ev.compactionId || '')) || {};
        CMP_CACHE.delete(String(ev.compactionId || ''));
        const nManual = byUser ? 1 : 0;
        const cnt = CMP_COUNT;
        cnt.manual += nManual;
        cnt.auto += byUser ? 0 : 1;
        // 摘要热层：直接量文件字符数（18000 是热层线），不跑子进程
        let sumPct = null;
        try {
          const fp = path.join(cwd, sum);
          if (fs.existsSync(fp)) sumPct = Math.round(fs.readFileSync(fp, 'utf8').length / 18000 * 100);
        } catch { /* 量不到就不写数字 */ }
        const head = byUser
          ? '【压后·指令】你自己敲的 `/compact` 完成了。'
          : '【压后·自动】上下文到线，平台自己压了一次。';
        const masked = (typeof info.tokens === 'number' && info.tokens > 0)
          ? `遮蔽 **${Math.round(info.tokens / 1000)}k token**`
            + (info.start != null ? `（seq ${info.start}→${info.end}）` : '')
          : '遮蔽量未取到（summary 事件没缓存上）';
        const prompt = [
          // 2026-12-03：本通知可能落进**子代理/分支会话**（宿主的 session/event 是全局的）。
          // 加一句显式自检：读不到就忽略，别按主会话的摘要硬套。
          '（若本会话里读不到下面这份摘要，说明这是子代理/分支会话 —— **直接忽略本条**，不要按主会话的摘要行事。）',
          // ② 聊天模式：没有摘要文件时**不提摘要、不提 check、不提抽检** —— 那是文档线的动作。
          chatMode
            ? `${head}这个工作区里没有本会话的摘要文件，所以**不用读摘要、也不用跑 check** —— 你只需要知道一件事：`
              + '**压掉的是上下文，不是日志。** 每一次问答都完整落在会话日志里，随时可查（半秒级）。'
            : `${head}第一件事：${readLine}`,
          `**这次压了多少**：${masked} · 本会话第 **${cnt.manual + cnt.auto}** 次压缩`
            + `（手动 ${cnt.manual} / 自动 ${cnt.auto}）。`,
          byUser
            ? '⚠ **你用的是手动 `/compact`：它保留的最近上下文明显少于自动压缩** —— '
              + '尾部基本没了，所以「用尾部核最近 3 条」这条**在这里用不了**，只能靠摘要 §0.5 + 变更表回检。'
              + '而且手动**同样付全量重算**，保真更少 ⇒ 下次到 85/90 就落摘要 + 开新会话，别等手动压。'
            : '✅ **这次是自动压缩：它按宿主配置保留了一段最近上下文**（`retainRatio` 默认 0.16，实际量随窗口变）—— 所以可以「**用尾部原文核最近 3 条**」'
              + '（刚压完、摘要刚被重读过，矛盾此刻最刺眼，比事后抽检便宜）。',
          // ① 2026-12-03：**每一版都加这一句事实**。知道日志在，才敢花上下文；
          // 不知道，就只能靠记忆 —— 那才是真正的遗忘。
          chatMode
            ? '查法（都不用关键词）：`python logindex.py --recent 2`（最近 2 小时）· '
              + '`--window -2h --by-turn`（按轮次看原文）· `--find <词>`（全库搜）。'
            : '**日志也完好**：压掉的是上下文，原文一直在 —— `python logindex.py --recent N` / `--window -2h` 随时可查。',
          // 2026-12-03：**聊天模式不做「压后三件」** —— 那三件都要求有摘要/文档账，
          // 没有摘要的工作区硬塞进去只会让模型去找不存在的文件。空串会被 .filter(Boolean) 滤掉。
          chatMode ? '' : ('压后三件：① ' + (byUser ? '回检摘要（无尾部）' : '用尾部核最近 3 条')
            + (has05 ? ' → 再 §0.5 第 3 步抽检 3 条（' : ' → 再抽检 3 条（')
            + '`python spotcheck.py add <n> <hit> "…" --kind doc|self`，'
            + '**参数顺序 n/hit 在前**，写错会静默不落盘）；② 补压后账 `python postcompact.py`；'
            + '③ 查旧事 `python logindex.py --recent N`（不用关键词）。'),
          chatMode ? '' : (sumPct == null
            ? '摘要热层：**量不到**（先 `python check.py` 看 `摘要热层 N/M`）—— 判据：≥85% 先毕业再追加。'
            : (sumPct >= 85
              ? `摘要热层 **${sumPct}%（≥85%）→ 先毕业再追加**：§1B 的 ○ 搬 \`archive/摘要/结论-归档.md\` → `
                + '`python archidx.py` → `python archidx.py --fix-counts`。**别追加到 89% 还在加**。'
              : `摘要热层 **${sumPct}%（<85%）→ 直接追加一条**即可，不必毕业。`)),
          chatMode ? '' : '⚠ 压后**别重写摘要** —— 现在记忆是残的（被遮蔽的细节全没了），整篇重写 = 用缺的覆盖全的；'
            + '要改只许**追加一条**并写变更行。',
          extra,
        ].filter(Boolean).join('\n');
      // 2026-12-03：**顺手把压后读数测出来**。
      // 起因：文案里那个「保留约 23%」是从一次压缩反推的、从未核过；撤掉后记了「待实测」，
      // 而「待实测」最容易变成「永远不测」。压缩这一刻是唯一的测量点 —— 让通知自己报。
      // 2026-12-03 修：原来这条「压后读数」读的是**压前**的值。
      // 证据：18:55 那次通知写「压后 99.9% / 726,659」，而压完实测是 228,826（31.5%）——
      // nudge 挂在 compaction/summary 上，那一刻新上下文还没重建，projcache 里仍是压前的数。
      // 现在拆成两次：**此刻读 = 压前**（准），**30 秒后读 = 压后**（宿主已重建），两条相减才是答案。
      const readPressure = () => runPy(ctx, { root: cwd, env: sid ? { DSH_SESSION_ID: String(sid) } : undefined },
        ['check.py', '--pressure'], 30000)
        .then((r) => {
          const out = String(r?.stdout || '');
          const m = out.match(/阈值进度\s*([\d.]+)%/);
          const pz = out.match(/pressure\s*([\d,]+)\s*\/\s*([\d,]+)/);
          if (!m) return null;
          return { pct: parseFloat(m[1]), tok: pz ? parseInt(pz[1].replace(/,/g, ''), 10) : null };
        })
        .catch(() => null);
      Promise.resolve(injectInto(ctx, sid, prompt, 'anchor-kit'))
        .then(() => { log('nudge injected', sid); trace('nudge ok sid=' + sid + ' sum=' + sum); })
        .catch((e) => trace('nudge failed: ' + String(e?.message ?? e)));
      // 压前 → 等 30 秒 → 压后 → 只补一条实测（不动主通知）
      readPressure().then((pre) => {
        if (!pre || !pre.tok) return;
        setTimeout(() => {
          readPressure().then((post) => {
            if (!post || !post.tok) return;
            if (post.tok >= pre.tok) return;           // 没降 = 还没重建完，不报假数
            const keep = (100 * post.tok / pre.tok).toFixed(1);
            const drop = pre.tok - post.tok;
            injectInto(ctx, sid,
              '【压后实测】压前 ' + pre.tok.toLocaleString('en-US') + '（' + pre.pct + '%）'
              + ' → 压后 ' + post.tok.toLocaleString('en-US') + '（' + post.pct + '%）'
              + ' · **本次保留 ≈ ' + keep + '%**（占压前）· 降幅 ' + drop.toLocaleString('en-US') + ' token。'
              + ' —— 这是「压缩到底留了多少」的实测值，记进摘要，别再靠估。', 'anchor-kit')
              .catch(() => {});
          }).catch(() => {});
        }, 30000);
      }).catch(() => {});
    } catch (e) { trace('nudge hook error: ' + String(e?.message ?? e)); }
  }, { global: true });
  return typeof off === 'function' ? off : null;
}

/* ---------------- 2) editlog ---------------- */
function startEditlog(ctx, config, log) {
  if (typeof ctx.on !== 'function') return null;
  const dir = String(config.dir || path.join(os.homedir(), '.dsh', 'anchoredit'));
  const EDIT_TOOLS = new Set(['write', 'edit', 'apply_patch']);
  const calls = new Map();
  const pre = new Map();
  const dayFile = (kind) => {
    const d = new Date();
    const p = (n) => String(n).padStart(2, '0');
    return path.join(dir, `${kind}-${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}.jsonl`);
  };
  const append = (kind, obj) => {
    try {
      if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });
      fs.appendFileSync(dayFile(kind), JSON.stringify(obj) + '\n');
    } catch { /* 日志失败不能影响宿主 */ }
  };
  const sizeOf = (p) => { try { const t = fs.readFileSync(p, 'utf8'); return { lines: t.split('\n').length, chars: t.length }; } catch { return null; } };

  const off = ctx.on('session/event', (session, ev) => {
    try {
      const ty = ev?.type;
      if (ty !== 'tool/call' && ty !== 'tool/result') return;
      const d = ev?.data || {};
      const sid = session?.header?.id ?? session?.id ?? '';
      const cwd = session?.header?.cwd || session?.cwd || config.cwd || process.cwd();
      if (ty === 'tool/call') {
        let args = {};
        try { args = typeof d.arguments === 'string' ? JSON.parse(d.arguments) : (d.arguments || {}); } catch { args = {}; }
        const tool = String(d.name || d.tool || '');
        const file = String(args.file_path || args.path || args.file || args.filename || '');
        if (!file || !EDIT_TOOLS.has(tool) || !d.callId) return;
        const abs = path.isAbsolute(file) ? file : path.resolve(cwd, file);
        calls.set(String(d.callId), { tool, file: abs });
        const s = sizeOf(abs);
        if (s) pre.set(String(d.callId), { file: abs, size: s });
        return;
      }
      const cid = String(d.toolCallId || d.message?.toolCallId || d.message?.source?.callId || '');
      const meta = calls.get(cid);
      if (!meta) return;
      calls.delete(cid);
      const before = pre.get(cid); pre.delete(cid);
      const after = sizeOf(meta.file);
      append('edits', { ts: new Date().toISOString(), tool: meta.tool, path: meta.file, session: String(sid), lines: after?.lines ?? null, chars: after?.chars ?? null });
      if (before && after) {
        const dl = before.size.lines - after.lines;
        const dc = before.size.chars - after.chars;
        const limL = Math.max(5, Math.round(before.size.lines * 0.2));
        const limC = Math.max(300, Math.round(before.size.chars * 0.2));
        if (dl >= limL || dc >= limC) {
          append('drops', { ts: new Date().toISOString(), path: meta.file, tool: meta.tool, session: String(sid), lines: `${before.size.lines}->${after.lines}`, chars: `${before.size.chars}->${after.chars}`, why: dl >= limL ? 'lines' : 'chars' });
          log('DROP', path.basename(meta.file), before.size.lines, '->', after.lines);
        }
      }
    } catch (e) { trace('editlog hook error: ' + String(e?.message ?? e)); }
  }, { global: true });
  return typeof off === 'function' ? off : null;
}


/**
 * 会话 cwd —— **必须 try/catch**（2026-12-02 实测）。
 *
 * 起因：`ctx?.agent?.session?.header?.cwd` 里的 `ctx.agent` 是个 getter，
 * 插件没声明 `inject: ["agent"]` 时**读它就抛**「cannot get property agent without inject」——
 * 可选链 `?.` 只挡 undefined，**挡不住 getter 抛异常**。于是 anchor_check / memory_recall /
 * anchor_brief 只要调用方不传 root 就整体失败（锚点工具自己先踩坑）。
 * 兜底到 process.cwd()：拿不到会话 cwd 时至少还能在启动目录跑。
 */
function _decodeWsName(name) {
  // 会话目录名 = 工作区路径的编码：`--E-~65B0~5EFA...-deepseek-harness-default-workspace--`
  // `~XXXX` 是该字符的 UTF-16 码元；`-` 既是分隔符**也**是名字里的字符 → 有歧义。
  const s = String(name).replace(/^-+|-+$/g, "")
    .replace(/~([0-9A-Fa-f]{4})/g, (_m, h) => String.fromCharCode(parseInt(h, 16)));
  return s;
}

function _wsCandidates(name) {
  // 枚举「把分段怎么拼回目录名」的所有分组（最多 2^(n-1) 种，路径短，够用）
  const s = _decodeWsName(name);
  const parts = s.split("-");
  if (parts.length < 2) return [];
  const drive = parts[0];
  if (!/^[A-Za-z]$/.test(drive)) return [];
  const seg = parts.slice(1);
  const out = [];
  const walk = (i, acc) => {
    if (i >= seg.length) { out.push(drive + ":\\" + acc.join("\\")); return; }
    for (let j = i + 1; j <= seg.length; j++) {
      walk(j, acc.concat(seg.slice(i, j).join("-")));
    }
  };
  walk(0, []);
  return out;
}


function _sessionIdFromCtx(ctx) {
  const shapes = [
    () => ctx?.agent?.session?.header?.id,
    () => ctx?.agent?.session?.id,
    () => ctx?.session?.header?.id,
    () => ctx?.session?.id,
    () => ctx?.agent?.sessionId,
  ];
  for (const f of shapes) {
    try { const v = f(); if (v) return String(v); } catch { /* 下一个 */ }
  }
  return "";
}

function _workspaceFromSessions(sidIn) {
  try {
    const home = process.env.DSH_HOME;
    // 注意：会话目录名**带** `session-` 前缀（`session-<uuid>`），别剥掉 ——
    // 2026-12-02 实测：剥了之后一个都匹配不上，`_workspaceFromSessions()` 静默返回 null。
    const sid = String(sidIn || process.env.DSH_SESSION_ID || "");
    if (!home || !sid) return null;
    const names = [sid, sid.replace(/^session-/, "")];
    const root = path.join(home, "sessions");
    for (const ws of fs.readdirSync(root)) {
      if (!names.some((n) => n && fs.existsSync(path.join(root, ws, n)))) continue;
      for (const cand of _wsCandidates(ws)) {
        try { if (fs.statSync(cand).isDirectory()) return cand; } catch { /* 下一个 */ }
      }
    }
  } catch { /* ignore */ }
  return null;
}

/**
 * 会话工作区解析（2026-12-02 三次迭代）。
 *
 * ① `ctx?.agent?.session?.header?.cwd` 是 getter：没 `inject:["agent"]` 时**读它就抛**
 *    （可选链 `?.` 只挡 undefined，挡不住 getter 抛）→ 必须 try。
 * ② 声明了 inject 之后它**仍然可能是 null**（本机实测 null），兜底 `process.cwd()` 拿到的是
 *    **应用目录**（`~/.dsh/profiles/desktop`），不是工作区 → 工具报「can't open file anchor.py」。
 * ③ 正解：`DSH_SESSION_ID` + `DSH_HOME` → 会话目录名**编码了工作区路径**，解码后枚举分组、
 *    用磁盘存在性消歧（`-` 既是分隔符也在名字里）。
 * 顺带缓存上次成功的路径，省掉每次枚举。
 */
const WS_CACHE = path.join(os.tmpdir(), "anchor-kit-ws.txt");

function sessionCwd(ctx) {
  const shapes = [
    () => ctx?.agent?.session?.header?.cwd,
    () => ctx?.agent?.session?.cwd,
    () => ctx?.session?.header?.cwd,
    () => ctx?.agent?.cwd,
  ];
  for (const f of shapes) {
    try { const v = f(); if (v) return String(v); } catch { /* 下一个 */ }
  }
  // 2026-12-03：**顺序改了** —— 按会话推导必须在全局缓存之前。
  // 起因（用户问「插件能跨工作区吗」）：插件是 profile 级、所有工作区共享；而这里原来是
  // 「全局缓存优先」，两个工作区并存时会把 A 的目录用在 B 的会话上，**静默答错项目**。
  const _sid = _sessionIdFromCtx(ctx);
  const fromSid = _workspaceFromSessions(_sid);
  if (fromSid) {
    try { fs.writeFileSync(WS_CACHE, fromSid); } catch { /* ignore */ }
    return fromSid;
  }
  // 兜底：连 sid 都拿不到才用缓存，并且**留痕** —— 不然「用了别人的目录」永远查不出来。
  try {
    const c = fs.readFileSync(WS_CACHE, "utf8").trim();
    if (c && fs.existsSync(path.join(c, "anchor.json"))) {
      trace('cwd=缓存兜底（本会话 cwd 与 sid 都拿不到）：' + c);
      return c;
    }
  } catch { /* ignore */ }
  const fromEnv = _workspaceFromSessions();
  if (fromEnv) {
    trace('cwd=env 兜底（无 sid）：' + fromEnv);
    try { fs.writeFileSync(WS_CACHE, fromEnv); } catch { /* ignore */ }
    return fromEnv;
  }
  trace('cwd=process.cwd 兜底（可能不是工作区）：' + process.cwd());
  return process.cwd();
}

/* ---------------- 3) anchor_check tool ---------------- */
async function loadDefineTool() {
  try {
    const mod = await import('@deepseek-ai/dsh-tools');
    if (mod?.defineTool) return mod.defineTool;
  } catch { /* 落到兜底 */ }
  const override = process.env.DSH_TOOLS_PATH;
  if (override) {
    try {
      const { pathToFileURL } = await import('node:url');
      const mod = await import(pathToFileURL(override).href);
      if (mod?.defineTool) return mod.defineTool;
    } catch { /* 继续 */ }
  }
  return (spec) => spec; // 兜底：工具照常能用，只少运行期参数校验（notify-session 同款）
}

async function registerCheck(ctx, config, log) {
  const defineTool = await loadDefineTool();
  const tool = defineTool({
    name: 'anchor_check',
    description: 'Run `python anchor.py check` in the session working directory and return its exit code + tail. '
      + 'Optional dependency: needs python3 + anchor.py/anchor.json in the workspace; missing python returns exit 127 (not an exception).',
    parameters: {
      root: { type: 'string', description: '建议显式传：工作区根目录。本宿主里插件拿不到会话 cwd（header.cwd 实测为 null），不传会先试解析、失败则明确报错' },
    },
    async execute(args) {
      const root = args?.root ? String(args.root) : sessionCwd(ctx);
      // 2026-12-02：**解析不到工作区就别跑 python** —— 原来会拿 process.cwd()（应用目录）去跑，
      // 报出来是「can't open file anchor.py」，把「取不到 cwd」伪装成「文件不存在」。
      if (!fs.existsSync(path.join(root, "anchor.json")) && !fs.existsSync(path.join(root, "anchor.py"))) {
        const _msg = "解析不到工作区（" + String(root) + " 下没有 anchor.json/anchor.py）—— "
          + "本宿主里插件拿不到会话 cwd，请显式传 root=<工作区绝对路径>";
        return { ok: false, exit: Number(2), root: String(root), stdout: String(""), stderr: String(_msg) };
      }
      try { if (fs.existsSync(path.join(root, 'anchor.json'))) fs.writeFileSync(WS_CACHE, root); } catch { /* ignore */ }
      return await new Promise((resolve) => {
        execFile('python', ['anchor.py', 'check'], { cwd: root, timeout: 30_000, maxBuffer: 4 * 1024 * 1024 },
          (err, stdout, stderr) => {
            const out = String(stdout || '').slice(-8000);
            const errOut = String(stderr || '').slice(-2000);
            resolve({
              ok: !err,
              // 2026-12-02 修：`err.code` 在 **spawn 失败**时是**字符串**（如 'ENOENT'），
              // 直接塞进 exit 会让宿主报「value.exit must be a number」，**把真因盖掉**
              // （实测：root 指向不存在的目录 → cwd 不存在 → ENOENT → 校验失败，看不到真错）。
              exit: (typeof err?.code === 'number') ? err.code : (err ? 1 : 0),
              root,
              stdout: out, stderr: errOut,
            });
          });
      });
    },
    output: {
      schema: {
        type: 'object',
        properties: {
          ok: { type: 'boolean' }, exit: { type: 'number' }, root: { type: 'string' },
          stdout: { type: 'string' }, stderr: { type: 'string' },
        },
        additionalProperties: false,
      },
      render: (_a, v) => [{ type: 'text', text: `anchor_check exit=${v.exit}\n${v.stdout}${v.stderr ? '\n[stderr]\n' + v.stderr : ''}` }],
    },
  });
  try {
    const dispose = ctx.tools.register(tool);
    log('anchor_check registered');
    trace('check tool registered');
    return () => { try { dispose?.(); } catch { /* ignore */ } };
  } catch (e) {
    trace('check register failed: ' + String(e?.message ?? e));
    return null;
  }
}

/**
 * anchor-kit 第四行：notify（2026-11-29 从 @local/notify-session 并入）。
 *
 * 为什么并进来：跨会话投递只依赖「有别的会话要叫醒」这个通用需求，
 * 和陪看零关系 —— 它属于主锚链。放在独立包里，发布时要装两个包。
 */
const NOTIFY_PROJCACHE = path.join(os.homedir(), '.dsh', 'storages', 'session_projcache', 'sessions');
const RATE_MS = 60_000;
const DUP_MS = 10 * 60_000;
const lastAt = new Map();
const lastText = new Map();

function guardCheck(sessionId, text, now = Date.now()) {
  const k = sessionId + '\u0000' + text;
  const t0 = lastText.get(k);
  if (t0 && now - t0 < DUP_MS) return 'dup';
  const a = lastAt.get(sessionId);
  if (a && now - a < RATE_MS) return 'rate';
  return null;
}

function guardMark(sessionId, text, now = Date.now()) {
  lastAt.set(sessionId, now);
  lastText.set(sessionId + '\u0000' + text, now);
  if (lastText.size > 500) {
    for (const [k, v] of lastText) if (now - v > DUP_MS) lastText.delete(k);
  }
}

/** 把「标题片段或会话 id」解析成 session id；解析不到就抛，别猜。 */
function resolveSession(needle) {
  const q = String(needle || '').trim();
  if (!q) throw new Error('缺少 session（会话 id 或标题片段）');
  if (/^session-[0-9a-f-]{8,}$/i.test(q)) return q;
  if (!fs.existsSync(NOTIFY_PROJCACHE)) throw new Error('找不到会话投影缓存目录');
  const hits = [];
  for (const file of fs.readdirSync(NOTIFY_PROJCACHE)) {
    if (!file.endsWith('.json')) continue;
    let title = '';
    try {
      const j = JSON.parse(fs.readFileSync(path.join(NOTIFY_PROJCACHE, file), 'utf8'));
      const rows = j?.record?.rows || {};
      const t = rows.title;
      title = (t && typeof t === 'object' && 'val' in t ? t.val : t) || '';
    } catch { continue; }
    if (title && String(title).includes(q)) {
      hits.push({ id: file.replace(/^session-/, '').replace(/\.json$/, ''), title });
    }
  }
  if (!hits.length) throw new Error('没有标题包含「' + q + '」的会话');
  if (hits.length > 1) throw new Error('标题匹配到多个会话：' + hits.map((h) => h.title).join(' / '));
  return 'session-' + hits[0].id;
}

function onceRrule(when) {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  const at = when ? new Date(when) : new Date(Date.now() + 60_000);
  if (Number.isNaN(at.getTime())) throw new Error('when 不是合法时间：' + when);
  const p = (n) => String(n).padStart(2, '0');
  const stamp = `${at.getFullYear()}${p(at.getMonth() + 1)}${p(at.getDate())}T${p(at.getHours())}${p(at.getMinutes())}00`;
  return `DTSTART;TZID=${zone}:${stamp}\nRRULE:FREQ=DAILY;COUNT=1`;
}

// 2026-11-29：注入实体已合并到 `inject()`，这里只保留一个带语义的别名。
const injectNowNotify = (ctx, sessionId, text) => injectInto(ctx, sessionId, text, 'anchor-kit-notify');

async function registerNotify(ctx, config, log) {
  const defineTool = await loadDefineTool();
  const from = String(config.notifyFrom || '通知');
  const tool = defineTool({
    name: 'notify_session',
    description: 'Deliver one message into an existing session now (one-off scheduled delivery). '
      + 'Use session id (session-xxxx) or a unique title fragment. The receiver gets it as a user message. '
      + "Pass when:'now' for immediate injection (no schedule task, no receipt); otherwise it schedules.",
    // `parameters` 是**属性表**（属性名 → 值 schema），不是 JSON Schema 外壳 —— 写错会报
    // 「schema must be a schema object」（2026-11-25 第一版就是这么炸的）。
    parameters: {
      session: { type: 'string', required: true, description: '会话 id（session-…）或标题里唯一的一段' },
      text: { type: 'string', required: true, description: '要投递的正文；会在前面加「【信箱·来自X】」' },
      when: { type: 'string', description: '可选 ISO 时间；默认下一分钟' },
    },
    async execute(args) {
      const sessionId = resolveSession(args.session);
      const prompt = `【信箱·来自${from}】` + String(args.text || '').trim();
      let blocked = null;
      if (String(args.when || '').trim().toLowerCase() === 'now') {
        blocked = guardCheck(sessionId, prompt);
        if (blocked) {
          // 2026-11-29：被护栏挡住**不再静默丢弃**，落到下面的 schedule 分支（下 1 分钟）。
          // 原来这里直接 return ok:true，调用方以为送达、实际一条没到（鱼5 的回执就这么丢的）。
          trace('notify blocked(' + blocked + '), fallback to schedule: ' + sessionId);
        } else {
          try {
            await injectNowNotify(ctx, sessionId, prompt);
            guardMark(sessionId, prompt);
            log('notify inject', sessionId);
            return { ok: true, sessionId, taskId: 'inject', scheduledAt: '', prompt, delivered: true };
          } catch (e) {
            trace('notify inject failed, fallback to schedule: ' + String(e?.message ?? e));
          }
        }
      }
      const schedule = ctx.get?.('schedule');
      if (!schedule?.create) throw new Error('宿主没有 ctx.schedule 服务（schedule 插件未启用）');
      // 2026-11-29：`when:'now'` 是**注入指令**，不是时间 —— 降级到排程时必须抹掉，
      // 否则 onceRrule('now') 会 `new Date('now')` → Invalid Date → 抛「when 不是合法时间」，
      // 结果「被护栏挡住 → 改排队」这条路又炸一次，消息照样丢（护栏测试② 当场抓到）。
      let whenForRrule = String(args.when || '').trim();
      if (whenForRrule.toLowerCase() === 'now') whenForRrule = '';
      const created = await schedule.create({
        title: ('通知 ' + sessionId.slice(8, 16)).slice(0, 120),
        prompt,
        timing: { kind: 'rrule', rrule: onceRrule(whenForRrule || undefined) },
        target: { kind: 'session', sessionId },
      });
      log('notify scheduled', sessionId, blocked ? '（被 ' + blocked + ' 挡住，改排队）' : '');
      return {
        ok: true, sessionId,
        taskId: String(created?.id ?? ''),
        scheduledAt: String(created?.scheduledAt ?? ''),
        prompt,
        // delivered=false 表示**这条还没送到**，是排进 schedule 等下一分钟。
        // 调用方看到 false 就别写「已回执」。
        delivered: false,
        note: blocked ? ('被护栏挡住(' + blocked + ')，已改排队') : '已排程',
      };
    },
    // `output.schema` 必填，且按**标准 JSON Schema** 校验：属性级 required 不支持、
    // 可空字段别用 null 联合类型（一律给字符串）。
    output: {
      schema: {
        type: 'object',
        properties: {
          ok: { type: 'boolean' },
          sessionId: { type: 'string' },
          taskId: { type: 'string' },
          scheduledAt: { type: 'string' },
          prompt: { type: 'string' },
          delivered: { type: 'boolean' },
          note: { type: 'string' },
        },
        additionalProperties: false,
      },
      render: (_a, value) => [{ type: 'text', text: JSON.stringify(value, null, 2) }],
    },
  });
  try {
    const dispose = ctx.tools.register(tool);
    log('notify_session registered');
    trace('notify tool registered');
    return () => { try { dispose?.(); } catch { /* ignore */ } };
  } catch (e) {
    trace('notify register failed: ' + String(e?.message ?? e));
    return null;
  }
}


/* ---------------- 5) memory_recall tool（2026-12-02 加；闸 57 守着，只读） ---------------- */
async function registerMemoryRecall(ctx, config, log) {
  const defineTool = await loadDefineTool();
  const tool = defineTool({
    name: 'memory_recall',
    description: 'Anchor 的「压后先答后查」：跑 `python memory.py recall`，打出 3 个自查问题 + 按日期抽 3 条旧账（答案默认藏着，reveal=true 才给）。Optional: 需要 python3 + memory.py + MEMORY-*.md。' ,
    parameters: {
      root: { type: 'string', description: '建议显式传：工作区根目录。本宿主里插件拿不到会话 cwd（header.cwd 实测为 null），不传会先试解析、失败则明确报错' },
      reveal: { type: 'boolean', description: 'true = 同时给出这 3 条旧账的答案（默认 false）' },
    },
    async execute(args) {
      const root = args?.root ? String(args.root) : sessionCwd(ctx);
      // 2026-12-02：**解析不到工作区就别跑 python** —— 原来会拿 process.cwd()（应用目录）去跑，
      // 报出来是「can't open file anchor.py」，把「取不到 cwd」伪装成「文件不存在」。
      if (!fs.existsSync(path.join(root, "anchor.json")) && !fs.existsSync(path.join(root, "anchor.py"))) {
        const _msg = "解析不到工作区（" + String(root) + " 下没有 anchor.json/anchor.py）—— "
          + "本宿主里插件拿不到会话 cwd，请显式传 root=<工作区绝对路径>";
        return { ok: false, exit: Number(2), root: String(root), stdout: String(""), stderr: String(_msg) };
      }
      try { if (fs.existsSync(path.join(root, 'anchor.json'))) fs.writeFileSync(WS_CACHE, root); } catch { /* ignore */ }
      const argv = ['memory.py', 'recall'];
      if (args?.reveal === true) argv.push('--reveal');
      return await new Promise((resolve) => {
        execFile('python', argv, { cwd: root, timeout: 20_000, maxBuffer: 2 * 1024 * 1024 },
          (err, stdout, stderr) => {
            resolve({
              ok: !err,
              // 2026-12-02 修：`err.code` 在 **spawn 失败**时是**字符串**（如 'ENOENT'），
              // 直接塞进 exit 会让宿主报「value.exit must be a number」，**把真因盖掉**
              // （实测：root 指向不存在的目录 → cwd 不存在 → ENOENT → 校验失败，看不到真错）。
              exit: (typeof err?.code === 'number') ? err.code : (err ? 1 : 0),
              root,
              stdout: String(stdout || '').slice(-6000) + selfCheckLine(),
              stderr: String(stderr || '').slice(-1500),
            });
          });
      });
    },
    output: {
      schema: {
        type: 'object',
        properties: {
          ok: { type: 'boolean' }, exit: { type: 'number' }, root: { type: 'string' },
          stdout: { type: 'string' }, stderr: { type: 'string' },
        },
        additionalProperties: false,
      },
      render: (_a, v) => [{ type: 'text', text: `memory_recall exit=${v.exit}\n${v.stdout}${v.stderr ? '\n[stderr]\n' + v.stderr : ''}` }],
    },
  });
  try {
    const dispose = ctx.tools.register(tool);
    log('memory_recall registered');
    return () => { try { dispose?.(); } catch { /* ignore */ } };
  } catch (e) {
    trace('memory_recall register failed: ' + String(e?.message ?? e));
    return null;
  }
}

/* ---------------- 6) anchor_brief tool（2026-12-02 加；只读，六段各有 fallback） ---------------- */
/** 压缩后端自检行：把「提醒为什么没响」变成一条常态可见的读数。 */
function selfCheckLine() {
  const seen = CMP_SEEN.at ? Math.round((Date.now() - CMP_SEEN.at) / 60000) : null;
  const cnt = CMP_COUNT.manual + CMP_COUNT.auto;
  const head = seen === null
    ? '压缩后端：**本进程还没收到过压缩事件**'
    : `压缩后端：本进程收到 ${cnt} 次（最近一次 ${seen} 分钟前，${CMP_SEEN.last}）`;
  const warn = (cnt === 0)
    ? ' —— 若压力已经很高却从不提醒，多半是**会话组合里没有 `compaction-basic`**'
      + '（只装 pruner / image-offload 时它不发这个事件）。核法：`plugin_manager list_plugins`，或压一次看会不会收到通知。'
    : '';
  return '\n\n—— 锚自检 ——\n' + head + warn;
}


async function registerBrief(ctx, config, log) {
  const defineTool = await loadDefineTool();
  const tool = defineTool({
    name: 'anchor_brief',
    description: 'Anchor 的「开工一条命令」：跑 `python anchor.py brief` —— 值班 / 热文件 / 口径漂移 / 摘要欠账 / 工具索引 / SKIP 名单，六段各指向一个已有工具。Optional: 需要 python3 + anchor.py。' ,
    parameters: {
      root: { type: 'string', description: '建议显式传：工作区根目录。本宿主里插件拿不到会话 cwd（header.cwd 实测为 null），不传会先试解析、失败则明确报错' },
    },
    async execute(args) {
      const root = args?.root ? String(args.root) : sessionCwd(ctx);
      // 2026-12-02：**解析不到工作区就别跑 python** —— 原来会拿 process.cwd()（应用目录）去跑，
      // 报出来是「can't open file anchor.py」，把「取不到 cwd」伪装成「文件不存在」。
      if (!fs.existsSync(path.join(root, "anchor.json")) && !fs.existsSync(path.join(root, "anchor.py"))) {
        const _msg = "解析不到工作区（" + String(root) + " 下没有 anchor.json/anchor.py）—— "
          + "本宿主里插件拿不到会话 cwd，请显式传 root=<工作区绝对路径>";
        return { ok: false, exit: Number(2), root: String(root), stdout: String(""), stderr: String(_msg) };
      }
      try { if (fs.existsSync(path.join(root, 'anchor.json'))) fs.writeFileSync(WS_CACHE, root); } catch { /* ignore */ }
      const argv = ['anchor.py', 'brief'];
      return await new Promise((resolve) => {
        execFile('python', argv, { cwd: root, timeout: 25_000, maxBuffer: 2 * 1024 * 1024 },
          (err, stdout, stderr) => {
            resolve({
              ok: !err,
              // 2026-12-02 修：`err.code` 在 **spawn 失败**时是**字符串**（如 'ENOENT'），
              // 直接塞进 exit 会让宿主报「value.exit must be a number」，**把真因盖掉**
              // （实测：root 指向不存在的目录 → cwd 不存在 → ENOENT → 校验失败，看不到真错）。
              exit: (typeof err?.code === 'number') ? err.code : (err ? 1 : 0),
              root,
              stdout: String(stdout || '').slice(-6000),
              stderr: String(stderr || '').slice(-1500),
            });
          });
      });
    },
    output: {
      schema: {
        type: 'object',
        properties: {
          ok: { type: 'boolean' }, exit: { type: 'number' }, root: { type: 'string' },
          stdout: { type: 'string' }, stderr: { type: 'string' },
        },
        additionalProperties: false,
      },
      render: (_a, v) => [{ type: 'text', text: `anchor_brief exit=${v.exit}\n${v.stdout}${v.stderr ? '\n[stderr]\n' + v.stderr : ''}` }],
    },
  });
  try {
    const dispose = ctx.tools.register(tool);
    log('anchor_brief registered');
    return () => { try { dispose?.(); } catch { /* ignore */ } };
  } catch (e) {
    trace('anchor_brief register failed: ' + String(e?.message ?? e));
    return null;
  }
}

/* ---------------- 共用：在工作区里跑 python 脚本（root guard 统一一处） ----------------
   2026-12-02：前面四个工具各自抄了一遍「解析不到工作区就报错」的守卫。新工具不再抄第四遍 ——
   同一判据一处实现（锚自己的规矩）。**旧四个不动**（改动面越小越好）。 */
async function runPy(ctx, args, argv, timeoutMs) {
  const root = args?.root ? String(args.root) : sessionCwd(ctx);
  // 2026-12-03（P0-1）：**三态预检**，每种都给下一步。原来只有一句「解析不到工作区」，用户不知道要初始化。
  const _hasCfg = fs.existsSync(path.join(root, 'anchor.json'));
  const _hasPy = fs.existsSync(path.join(root, 'anchor.py'));
  if (!_hasCfg) {
    const _state = _hasPy ? '半成品' : '空目录';
    const msg = [
      '**这个目录还不是「锚工作区」**（' + _state + '：' + String(root) + '）',
      _hasPy ? '· 有 anchor.py，但缺 `anchor.json` —— 说明初始化没跑完。'
             : '· 这个目录里没有锚的文件（**目录本身不空也无所谓** —— 锚要的是 `anchor.json` 加一份摘要骨架）。',
      '',
      '**下一步（一条命令，不会覆盖已有文件）：**',
      '```',
      'python <插件目录>/bin/anchor_init.py --dir "' + String(root) + '" --code <代号>',
      '```',
      '它会：拷脚本 → 长出摘要 / 交接 / 地图 / 变更骨架 → 写 `anchor.json` → 跑一次体检。**人只填内容。**',
      '',
      '**不需要工作区的三个工具**：`anchor_deps`（查环境依赖）· `anchor_settings`（设置页地址）'
        + '· `notify_session`（投递一句话）。',
      '**需要先有工作区的六个**：`anchor_check` · `anchor_brief` · `anchor_sync_bins` · '
        + '`memory_recall` · `memory_propose` · `memory_audit`。',
      '',
      '（本宿主里插件拿不到会话 cwd；若工作区在别处，显式传 `root=<工作区绝对路径>`。）',
    ].join('\n');
    return { ok: false, exit: Number(2), root: String(root), stdout: String(''), stderr: String(msg) };
  }
  try { if (fs.existsSync(path.join(root, 'anchor.json'))) fs.writeFileSync(WS_CACHE, root); } catch { /* ignore */ }
  return await new Promise((resolve) => {
    // 2026-12-02：允许调用方补 env —— 宿主进程里**没有 `DSH_SESSION_ID`**，
    // 而 `check.py --pressure` 靠它读 projcache；不补就输出「读不到」。
    execFile('python', argv, {
      cwd: root,
      timeout: timeoutMs || 20_000,
      maxBuffer: 2 * 1024 * 1024,
      env: { ...process.env, ...(args?.env || {}) },
    },
      (err, stdout, stderr) => {
        resolve({
          ok: !err,
          exit: (typeof err?.code === 'number') ? err.code : (err ? 1 : 0),  // 字符串 code（ENOENT）会盖掉真因
          root,
          stdout: String(stdout || '').slice(-6000),
          stderr: String(stderr || '').slice(-1500),
        });
      });
  });
}

/* ---------------- 7) memory_propose tool（2026-12-02 加；只追加到 .tmp，不碰 MEMORY） ----------------
   **为什么没有 approve / reject 工具**：它们的动作是**决策**。给模型一个「自己批自己」的按钮，
   正好抹掉 `memory_propose` 存在的理由 —— 工具负责提案与审计，人负责批。 */
async function registerMemoryPropose(ctx, config, log) {
  const defineTool = await loadDefineTool();
  const tool = defineTool({
    name: 'memory_propose',
    description: '把一条「候选记忆」提进待审队列（**只写 `.tmp/`，不碰 MEMORY**）。'
      + '四条铁律由 `memory_propose.py` 把关：太短 / 缺 why / 缺证据 / 证据在盘上不成立 → 一律拒收。'
      + '**批准权在人**：本插件故意不提供 approve/reject 工具。',
    parameters: {
      root: { type: 'string', description: '建议显式传：工作区根目录（本宿主里插件拿不到会话 cwd）' },
      text: { type: 'string', description: '候选记忆正文：一条能穿压缩的结论（太短会被拒）' },
      why: { type: 'string', description: '压后不看它我会做错什么（必填，缺了被拒）' },
      evidence: { type: 'string', description: '证据：盘上真存在的路径，或 `cmd:<可重跑的命令>`（必填）' },
    },
    async execute(args) {
      const text = String(args?.text || '').trim();
      const why = String(args?.why || '').trim();
      const evidence = String(args?.evidence || '').trim();
      const miss = [];
      if (!text) miss.push('text');
      if (!why) miss.push('why');
      if (!evidence) miss.push('evidence');
      if (miss.length) {
        return { ok: false, exit: Number(2), root: String(args?.root || ''), stdout: String(''),
                 stderr: String('缺参数：' + miss.join(' / ') + ' —— 没有证据和理由的提案不进队列') };
      }
      return await runPy(ctx, args, ['memory_propose.py', 'add', text, '--why', why,
                                     '--evidence', evidence]);
    },
    output: {
      schema: {
        type: 'object',
        properties: {
          ok: { type: 'boolean' }, exit: { type: 'number' }, root: { type: 'string' },
          stdout: { type: 'string' }, stderr: { type: 'string' },
        },
        additionalProperties: false,
      },
      render: (_a, v) => [{ type: 'text', text: `memory_propose exit=${v.exit}\n${v.stdout}${v.stderr ? '\n[stderr]\n' + v.stderr : ''}` }],
    },
  });
  try {
    const dispose = ctx.tools.register(tool);
    log('memory_propose registered');
    return () => { try { dispose?.(); } catch { /* ignore */ } };
  } catch (e) {
    trace('memory_propose register failed: ' + String(e?.message ?? e));
    return null;
  }
}

/* ---------------- 8) memory_audit tool（2026-12-02 加；只读 + 跑检查，不改任何文件） ---------------- */
async function registerMemoryAudit(ctx, config, log) {
  const defineTool = await loadDefineTool();
  const tool = defineTool({
    name: 'memory_audit',
    description: '一次审计记忆链：待审队列 → **证据复核**（提案时的路径现在还在吗）→ MEMORY 体检'
      + '（`memory.py check` 指纹/只追加 + `memory.py index --check` 索引=正文）→ 结论 + 退出码。'
      + '批准前跑它；红就说清是哪一环，别往已腐的链上再写一笔。',
    parameters: {
      root: { type: 'string', description: '建议显式传：工作区根目录（本宿主里插件拿不到会话 cwd）' },
    },
    async execute(args) {
      return await runPy(ctx, args, ['memory_propose.py', 'audit'], 30_000);
    },
    output: {
      schema: {
        type: 'object',
        properties: {
          ok: { type: 'boolean' }, exit: { type: 'number' }, root: { type: 'string' },
          stdout: { type: 'string' }, stderr: { type: 'string' },
        },
        additionalProperties: false,
      },
      render: (_a, v) => [{ type: 'text', text: `memory_audit exit=${v.exit}\n${v.stdout}${v.stderr ? '\n[stderr]\n' + v.stderr : ''}` }],
    },
  });
  try {
    const dispose = ctx.tools.register(tool);
    log('memory_audit registered');
    return () => { try { dispose?.(); } catch { /* ignore */ } };
  } catch (e) {
    trace('memory_audit register failed: ' + String(e?.message ?? e));
    return null;
  }
}

export function apply(ctx, config = {}) {
  const log = (...a) => { try { ctx?.logger?.info?.(`[anchor-kit] ${a.join(' ')}`); } catch { /* ignore */ } };
  trace('apply: ' + JSON.stringify({ nudge: config.nudge !== false, editlog: config.editlog !== false, check: config.check !== false, notify: config.notify !== false }));
  /**
 * anchor-kit 第七个工具：把新版判定（bin/）推到项目（2026-12-03）。
 *
 * 为什么要有：双形态里「插件随 DSH 升级、判定随项目走」——
 * 项目那份会落后，而落后了**跑的还是旧闸**。原来只能靠人记得手工跑 genbin。
 * **为什么必须人按**：自动升级闸是禁区 —— 闸一变，昨天的绿就失去意义。
 * 所以描述里写明「只在人明确要求时调用」，且返回里打印 before/after 版本。
 */
async function registerSyncBins(ctx, config, log) {
  const defineTool = await loadDefineTool();
  const tool = defineTool({
    name: 'anchor_sync_bins',
    description: '把插件里的判定副本（bin/）同步到项目：跑 `python plugins/anchor-kit/genbin.py`。'
      + '**只在人明确要求升级/同步时调用** —— 自动升级闸是禁区（闸一变，昨天的绿就失去意义）。'
      + '返回同步前后的 kit_version 与差异摘要。',
    parameters: {
      root: { type: 'string', description: '工作区根目录（本宿主拿不到会话 cwd，建议显式传）' },
    },
    async execute(args) {
      const root = args?.root ? String(args.root) : sessionCwd(ctx);
      const man = path.join(root, 'anchor.json');
      if (!fs.existsSync(man)) {
        return { ok: false, exit: 2, before: '', after: '',
          stdout: '', stderr: '解析不到工作区（' + String(root) + ' 下没有 anchor.json）—— 请显式传 root=' };
      }
      const readVer = () => {
        try { return String(JSON.parse(fs.readFileSync(man, 'utf8')).kit_version || ''); }
        catch { return ''; }
      };
      const before = readVer();
      return await new Promise((resolve) => {
        execFile('python', ['plugins/anchor-kit/genbin.py'],
          { cwd: root, timeout: 120_000, maxBuffer: 8 * 1024 * 1024 },
          (err, stdout, stderr) => {
            const after = readVer();
            resolve({
              ok: !err,
              exit: (typeof err?.code === 'number') ? err.code : (err ? 1 : 0),
              before, after,
              stdout: String(stdout || '').slice(-6000),
              stderr: String(stderr || '').slice(-2000),
            });
          });
      });
    },
    output: {
      schema: {
        type: 'object',
        properties: {
          ok: { type: 'boolean' }, exit: { type: 'number' },
          before: { type: 'string' }, after: { type: 'string' },
          stdout: { type: 'string' }, stderr: { type: 'string' },
        },
        additionalProperties: false,
      },
      render: (_a, v) => [{ type: 'text', text:
        `anchor_sync_bins exit=${v.exit}  kit_version ${v.before || '?'} → ${v.after || '?'}\n${v.stdout}`
        + (v.stderr ? '\n[stderr]\n' + v.stderr : '') }],
    },
  });
  try {
    const dispose = ctx.tools.register(tool);
    log('anchor_sync_bins registered');
    trace('sync_bins tool registered');
    return () => { try { dispose?.(); } catch { /* ignore */ } };
  } catch (e) {
    trace('sync_bins register failed: ' + String(e?.message ?? e));
    return null;
  }
}

/**
 * 设置面板的后端（2026-12-03，照 `dsh-watch-together` 的 `src/settings/server.js` 做）。
 *
 * 机制（查过 wt 源码，不是猜）：
 *   `ctx.get('webServer').register({kind:'prefix', path, handler})` 挂路由；
 *   `ctx.on('webserver/index-inject', table => table.push({kind:'global', name, value}))`
 *   把**带 token 的地址**交给前端 —— 因为设置页和主界面同源，不需要第二套鉴权。
 * 为什么要有它：锚有 39 条判据、14 件体检，**没有一条查依赖**；缺 numpy 时 check 照样全绿。
 */
/** 独立设置页（纯 HTML + fetch，无框架）—— 与 React 面板读同一个 `/state`。 */
const HTML_PAGE = `<!doctype html><meta charset="utf-8">
<title>锚 · 环境依赖</title>
<style>
 body{font:13px/1.7 system-ui,"Microsoft YaHei",sans-serif;margin:0;padding:24px 28px;
      background:#1b1b1f;color:#e6e6e6}
 h1{font-size:16px;margin:0 0 4px} .sub{opacity:.6;margin-bottom:16px}
 .row{display:flex;gap:10px;align-items:baseline;padding:3px 0}
 .ok{color:#3fb950}.no{color:#f85149}.skip{color:#8b949e}
 .name{min-width:150px;font-family:ui-monospace,Consolas,monospace}
 .detail{opacity:.75;word-break:break-all}
 button{margin-left:auto;padding:4px 12px;border-radius:6px;cursor:pointer;
        border:1px solid #555;background:#2a2a30;color:inherit;font-size:12px}
 .foot{margin-top:14px;opacity:.6} .err{color:#f85149;margin-top:10px}
</style>
<div id="app">加载中…</div>
<script>
const URL_STATE = "__STATE_URL__";
function el(tag, cls, text){const e=document.createElement(tag);if(cls)e.className=cls;
  if(text!=null)e.textContent=text;return e;}
async function load(){
  const app=document.getElementById('app');app.textContent='';
  const head=el('div');head.style.display='flex';head.style.alignItems='center';head.style.gap='10px';
  head.appendChild(el('h1',null,'锚 · 环境依赖'));
  const btn=el('button',null,'重新检查');btn.onclick=load;head.appendChild(btn);
  app.appendChild(head);
  const sub=el('div','sub','缺了按每行写的方式补；锚不会替你装（自动装依赖比自动升级闸更危险）');
  app.appendChild(sub);
  try{
    const r=await fetch(URL_STATE,{cache:'no-store'});const j=await r.json();
    if(!r.ok){throw new Error(j.error||('HTTP '+r.status));}
    const s=j.summary||{};
    app.appendChild(el('div','sub',
      (s.pass||0)+' 通过 · '+(s.fail||0)+' 缺失'+(s.optional?(' · '+s.optional+' 可选未装'):'')));
    for(const it of (j.items||[])){
      const row=el('div','row');
      const cls=it.ok?'ok':(it.optional?'skip':'no');
      row.appendChild(el('span',cls,it.ok?'\\u25CF':'\\u25CB'));
      row.appendChild(el('span','name',it.name));
      row.appendChild(el('span','detail',String(it.detail||'')));
      app.appendChild(row);
      if(!it.ok&&!it.optional&&it.fix) app.appendChild(el('div','foot','　补法：'+it.fix));
    }
    if(j.pressure&&j.pressure.pct!=null)
      app.appendChild(el('div','foot','水位 '+Number(j.pressure.pct).toFixed(1)+'%（阈值口径）'));
    if(j.root) app.appendChild(el('div','foot','工作区：'+j.root));
  }catch(e){
    app.appendChild(el('div','err','取不到：'+(e&&e.message?e.message:e)));
  }
}
load();
</script>`;

/** 接口注册后把地址信息存下来 —— `anchor_settings` 工具要在调用时拼带 root/sid 的地址。 */
let SETTINGS_INFO = null;

async function startSettingsApi(ctx, config, log) {
  try {
    const webServer = ctx?.get?.('webServer');
    if (!webServer || typeof webServer.register !== 'function') {
      trace('settings api：没有 webServer 服务（宿主版本不支持？）');
      return null;
    }
    const crypto = await import('node:crypto');
    const token = crypto.randomBytes(8).toString('hex');
    const PREFIX = '/dsh-anchor-kit/api';

    // 2026-12-03 修：原来会返回 `'.'` —— 相对路径经子进程 `cwd` 解析后指错地方（压力读不到）。
    // 现在：绝对化 + **必须含 anchor.json**，找不到就返回空串（由调用方报 409 说清怎么传 root）。
    const _okRoot = (r) => {
      try {
        if (!r) return '';
        const abs = path.resolve(String(r));
        return fs.existsSync(path.join(abs, 'anchor.json')) ? abs : '';
      } catch { return ''; }
    };
    const resolveRoot = (given) => {
      for (const cand of [given, config && config.root, (() => {
        try { return fs.existsSync(WS_CACHE) ? fs.readFileSync(WS_CACHE, 'utf8').trim() : ''; }
        catch { return ''; }
      })(), sessionCwd(ctx), process.cwd()]) {
        const got = _okRoot(cand);
        if (got) return got;
      }
      return '';
    };

    const handler = async (req, res) => {
      const reply = (code, body, ctype) => {
        res.writeHead(code, {
          'content-type': ctype || 'application/json; charset=utf-8',
          'cache-control': 'no-store',
          'content-length': Buffer.byteLength(body),
        });
        res.end(body);
      };
      try {
        const u = new URL(req.url, 'http://127.0.0.1');
        if (u.searchParams.get('token') !== token) { reply(403, '{"error":"forbidden"}'); return; }
        const root = resolveRoot(u.searchParams.get('root'));
        if (!root) {
          reply(409, JSON.stringify({
            error: '解析不到工作区（没有含 anchor.json 的目录）',
            hint: '加 `&root=<工作区绝对路径>` 再打开；`anchor_settings` 工具会自动带上',
          }));
          return;
        }
        const sid = u.searchParams.get('sid') || '';
        if (!fs.existsSync(path.join(root, 'depscheck.py'))) {
          reply(409, JSON.stringify({ error: '工作区里没有 depscheck.py', root }));
          return;
        }
        const sub = u.pathname.replace(PREFIX, '');
        if (sub === '/page' || sub === '/page/') {
          // 独立设置页：不依赖 Client 构建，浏览器直接打开即可
          reply(200, HTML_PAGE.replace('__STATE_URL__', PREFIX + '/state?token=' + token)
                           .replace('__HOME__', ''), 'text/html; charset=utf-8');
          return;
        }
        if (u.pathname.replace(PREFIX, '') === '/state') {
          const _env = { root };
          if (sid) _env.DSH_SESSION_ID = String(sid);
          const r = await runPy(ctx, _env, ['depscheck.py', '--json', '--pressure'], 60000);
          const out = String(r?.stdout || '');
          if (!out.trim()) {
            reply(500, JSON.stringify({ error: 'depscheck 没有输出', exit: r?.exit, stderr: String(r?.stderr || '').slice(0, 400) }));
            return;
          }
          reply(200, out);
          return;
        }
        reply(404, '{"error":"not found"}');
      } catch (e) {
        try { reply(500, JSON.stringify({ error: String(e?.message ?? e) })); } catch { /* ignore */ }
      }
    };

    let dispose = null;
    try {
      dispose = webServer.register({ kind: 'prefix', path: PREFIX, handler });
    } catch (e) {
      trace('settings api 注册失败：' + String(e?.message ?? e));
      return null;
    }
    let offIndex = null;
    try {
      if (typeof ctx.on === 'function') {
        offIndex = ctx.on('webserver/index-inject', (table) => {
          table.push({ kind: 'global', name: '__DSH_ANCHOR_KIT__', value: { apiUrl: PREFIX, token } });
        });
      }
    } catch (e) {
      trace('settings index-inject 失败：' + String(e?.message ?? e));
    }
    // 第 9 个工具：把独立设置页的地址递到手上（带 token，本机可用）
    const origin = (typeof webServer.getOrigin === 'function' && webServer.getOrigin())
      || ('http://127.0.0.1:' + (webServer.port || 4791));
    const pageUrl = origin + PREFIX + '/page?token=' + token;
    let offTool = null;
    try {
      const defineTool = await loadDefineTool();
      offTool = ctx.tools.register(defineTool({
        name: 'anchor_settings',
        description: '返回锚的独立设置页地址（带 token，本机浏览器直接打开）：环境依赖清单 + 重新检查 + 水位。'
          + '**只读，不装依赖、不改配置。** 与 `anchor_deps` 工具、DSH 设置里的「锚」面板读同一份数据。',
        parameters: {
          open: { type: 'boolean', description: 'true = 顺便在用户的侧边栏/浏览器里打开（默认只返回地址）' },
        },
        async execute(args) {
          // 2026-12-03：地址里带上 root 与 sid ——
          //   root：插件进程的 cwd 不是工作区，页面的子进程需要绝对路径；
          //   sid ：`check.py --pressure` 靠它认会话（实测没有 DSH_SESSION_ID 时不打印阈值进度）。
          const info = SETTINGS_INFO || { prefix: '/dsh-anchor-kit/api', token: '' };
          const root = args?.root ? String(args.root) : sessionCwd(ctx);
          let sid = '';
          try { sid = String(ctx?.agent?.session?.header?.id || ''); } catch { /* getter 可能抛 */ }
          const q = [];
          q.push('token=' + encodeURIComponent(info.token));
          if (root) q.push('root=' + encodeURIComponent(root));
          if (sid) q.push('sid=' + encodeURIComponent(sid));
          const u = (info.origin || 'http://127.0.0.1:4791') + info.prefix + '/page?' + q.join('&');
          return { url: u, opened: Boolean(args && args.open) };
        },
        output: {
          schema: {
            type: 'object',
            properties: { url: { type: 'string' }, opened: { type: 'boolean' } },
            additionalProperties: false,
          },
          render: (_a, v) => [{ type: 'text', text:
            '锚 · 设置页（本机打开）：\n' + v.url + '\n\n只读：依赖自检 + 水位。缺依赖时页面会写补法，但锚不会替你装。' }],
        },
      }));
      log('anchor_settings registered');
      trace('settings tool registered');
    } catch (e) {
      trace('settings tool register failed: ' + String(e?.message ?? e));
    }
    SETTINGS_INFO = { origin, prefix: PREFIX, token };
    log('anchor-kit settings api registered');
    trace('settings api ok prefix=' + PREFIX);
    return () => {
      try { offTool?.(); } catch { /* ignore */ }
      try { dispose?.(); } catch { /* ignore */ }
      try { offIndex?.(); } catch { /* ignore */ }
    };
  } catch (e) {
    trace('settings api failed: ' + String(e?.message ?? e));
    return null;
  }
}

/**
 * 第 8 个工具：环境依赖自检（2026-12-03）。
 * 为什么要工具而不是只做面板：面板依赖 Client 加载，**能力不该被 UI 卡住**；
 * 这条走和面板同一个后端（`depscheck.py --json`），两边给同一个答案。
 */
async function registerDeps(ctx, config, log) {
  const defineTool = await loadDefineTool();
  const tool = defineTool({
    name: 'anchor_deps',
    description: '锚的环境依赖自检：Python 版本、numpy、yt_dlp、ffmpeg、ffprobe、git、node，'
      + '逐条给版本与补法。**只报不装**（自动装依赖比自动升级闸更危险）。'
      + '没有 python/numpy 等会让 music / lyrics / 日志检索整块失效，而 check.py 发现不了。',
    parameters: {
      root: { type: 'string', description: '工作区根目录（本宿主拿不到会话 cwd，建议显式传）' },
      json: { type: 'boolean', description: '返回原始 JSON（默认给人读的清单）' },
    },
    async execute(args) {
      const root = args?.root ? String(args.root) : sessionCwd(ctx);
      const argv = ['depscheck.py', '--json'];
      if (args?.json) { /* 默认就带 --json，统一交给 render 处理 */ }
      const r = await runPy(ctx, { root }, argv, 120000);
      const out = String(r?.stdout || '');
      return {
        ok: !r?.exit,
        exit: typeof r?.exit === 'number' ? r.exit : (r?.ok === false ? 1 : 0),
        root,
        raw: out.slice(0, 20000),
        stderr: String(r?.stderr || '').slice(0, 2000),
      };
    },
    output: {
      schema: {
        type: 'object',
        properties: {
          ok: { type: 'boolean' }, exit: { type: 'number' }, root: { type: 'string' },
          raw: { type: 'string' }, stderr: { type: 'string' },
        },
        additionalProperties: false,
      },
      render: (_a, v) => {
        let text = v.raw || '';
        try {
          const j = JSON.parse(text);
          const s = j.summary || {};
          const lines = [`anchor_deps  ${s.pass || 0} 通过 · ${s.fail || 0} 缺失 · ${s.optional || 0} 可选未装`];
          for (const it of (j.items || [])) {
            const flag = it.ok ? 'OK  ' : (it.optional ? 'SKIP' : 'FAIL');
            lines.push(`  ${flag} ${String(it.name).padEnd(18)} ${String(it.detail || '')}`);
          }
          if (s.fail) {
            lines.push('补法（**锚不会替你装**）：');
            for (const it of (j.items || [])) {
              if (!it.ok && !it.optional) lines.push(`  ${it.name}: ${it.fix}`);
            }
          }
          if (j.pressure && j.pressure.pct != null) lines.push(`水位 ${Number(j.pressure.pct).toFixed(1)}%（阈值口径）`);
          text = lines.join('\n');
        } catch { /* 保留原文 */ }
        return [{ type: 'text', text: text.slice(0, 6000) + (v.stderr ? '\n[stderr]\n' + v.stderr : '') }];
      },
    },
  });
  try {
    const dispose = ctx.tools.register(tool);
    log('anchor_deps registered');
    trace('deps tool registered');
    return () => { try { dispose?.(); } catch { /* ignore */ } };
  } catch (e) {
    trace('deps register failed: ' + String(e?.message ?? e));
    return null;
  }
}

const disposers = [];
  // 2026-12-03：第 8 个工具（环境依赖自检）。工具是宿主保证的路径，不靠 Web 面板。
  registerDeps(ctx, config, log).then((d) => { if (typeof d === 'function') disposers.push(d); }).catch((e) => trace('deps start failed: ' + String(e?.message ?? e)));
  // 2026-12-03：设置面板的后端（依赖自检 / 水位）。**只读**，不自动装依赖。
  // 为什么用**动态 inject** 而不是 apply 里直接 ctx.get('webServer')：
  //   webServer 可能晚于插件就绪（wt 源码注释写明：「动态 inject 比 apply 时硬探测更可靠」）；
  //   而把它写进静态 inject 又不行 —— cordis 的 inject 是硬依赖，服务缺失时 apply 根本不会被调用。
  try {
    if (typeof ctx.inject === 'function') {
      const offInject = ctx.inject(['webServer'], (webCtx) => {
        startSettingsApi(webCtx, config, log)
          .then((d) => { if (typeof d === 'function') disposers.push(d); })
          .catch((e) => trace('settings api (inject) failed: ' + String(e?.message ?? e)));
      });
      if (typeof offInject === 'function') disposers.push(offInject);
    } else {
      startSettingsApi(ctx, config, log)
        .then((d) => { if (typeof d === 'function') disposers.push(d); })
        .catch((e) => trace('settings api failed: ' + String(e?.message ?? e)));
    }
  } catch (e) {
    trace('settings api hook error: ' + String(e?.message ?? e));
  }
  if (config.nudge !== false) {
    try { const d = startNudge(ctx, config, log); if (d) disposers.push(d); } catch (e) { trace('nudge start failed: ' + e); }
  }
  if (config.editlog !== false) {
    try { const d = startEditlog(ctx, config, log); if (d) disposers.push(d); } catch (e) { trace('editlog start failed: ' + e); }
  }
  if (config.check !== false) {
    registerCheck(ctx, config, log).then((d) => { if (typeof d === 'function') disposers.push(d); }).catch((e) => trace('check start failed: ' + e));
  }
  // 2026-12-03：第 7 个工具（把新版判定推给项目）。**只在人明确要求时调用** —— 不做自动升级。
  if (config.check !== false) {
    registerSyncBins(ctx, config, log).then((d) => { if (typeof d === 'function') disposers.push(d); }).catch((e) => trace('sync_bins start failed: ' + e));
  }
  if (config.memory !== false) {
    registerMemoryRecall(ctx, config, log).then((d) => { if (typeof d === 'function') disposers.push(d); }).catch((e) => trace('memory start failed: ' + e));
  }
  if (config.brief !== false) {
    registerBrief(ctx, config, log).then((d) => { if (typeof d === 'function') disposers.push(d); }).catch((e) => trace('brief start failed: ' + e));
  }
  if (config.notify !== false) {
    registerNotify(ctx, config, log).then((d) => { if (typeof d === 'function') disposers.push(d); }).catch((e) => trace('notify start failed: ' + e));
  }
  // 2026-12-02：记忆线的两只手（提案 / 审计）。**approve/reject 故意没有工具** —— 决策权在人。
  if (config.memoryPropose !== false) {
    registerMemoryPropose(ctx, config, log).then((d) => { if (typeof d === 'function') disposers.push(d); }).catch((e) => trace('memory_propose start failed: ' + e));
  }
  if (config.memoryAudit !== false) {
    registerMemoryAudit(ctx, config, log).then((d) => { if (typeof d === 'function') disposers.push(d); }).catch((e) => trace('memory_audit start failed: ' + e));
  }
  return () => { for (const d of disposers) { try { d(); } catch { /* ignore */ } } };
}
