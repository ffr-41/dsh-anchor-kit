// ！！发布副本，别在这里改功能。来源：根目录 postcompact.js（sha256:b4b3b3ec）。
//    改法：改根目录那份 → `python plugins/anchor-kit/genbin.py`（本文件由它生成，不进 git）。
// postcompact.js —— 锚·压后记账：压缩之后，有没有人读摘要？
//
// 为什么要它（2026-11-26）：想上「压后自动注入 ★ 段」的插件，先被问了三句
//   「可靠吗 / 通用吗 / 别人怎么改」。答不上来是因为**没账**——这个漏发生过几次，
//   我数不出来。所以先记账，再谈闸。
//
// 用法：
//   node postcompact.js                 # 扫本工作区所有会话日志，重写 锚-压后记账.md
//   node postcompact.js --here          # 只扫当前工作区目录
//   node postcompact.js --debug         # 额外打 3 条 compaction 事件原样，核字段用
//
// 判据（口径写死在这里，改口径要改这行注释）：
//   压缩边界 = `compaction/end` 事件；从它之后的第一条 `tool/call` 开始数，最多看 12 条。
//   读到 = ① `read` 且参数里出现 `摘要-*.md`，或
//          ② `pwsh` 且命令行是「Get-Content / type 一个 摘要-*.md」
//          （2026-11-27 加 ②：原来只认 `read`，用 pwsh 读摘要一律记成「没读」——
//            这是口径错，不是行为错；改口径会改写历史档位，改之前先跟用户说过）。
//   首步就读 / 前3步内读 / 前6步内读 / 前12步内读 / 前12步没读 / 压后没动作 —— 六档，不许合并。
//   （11-27 拆档：原来 i=3 落在「前12步才读」，读出「拖到第 12 步」的假象，改成前6/前12两档）
//   另记「用哪个工具读到」（read / pwsh），不合并档位。
//   2026-11-30 加「宽松」列：前 12 步里**任何**调用碰到摘要文件就算「碰过」（不看有没有取到内容）。
//     由来：复核本会话 23 次边界，严格口径把 6 次**真读过**记成「没读」（write 追加、路径带扩展名的引用），
//     于是对外说的「50%」被夸大。两个口径都报：严格 = 真取到内容，宽松 = 碰过。
//     **闸仍只走严格口径**（`--since`）—— 闸宁严、账宁全，不拿宽口径给自己减红。
//   **只读日志，不改任何文件，不调 watch_together。**

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const zlib = require('node:zlib');

const HOME = process.env.USERPROFILE || os.homedir();
const SESS = path.join(HOME, '.dsh', 'sessions');
// ---- 2026-11-29 参数化（为了能跟 anchor-kit 一起带走）----
// 原来 `摘要-` 前缀、输出文件名、`default-workspace` 都写死在本文件里，
// 于是它只能留在陪看工作区。现在：前缀取自 anchor.json 的 files.summary，
// 输出名可用 --out 或环境变量覆盖，--here 的工作区名用当前目录名。
function argOf(flag) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && i + 1 < process.argv.length ? process.argv[i + 1] : null;
}

const OUT = argOf('--out') || process.env.POSTCOMPACT_OUT || '锚-压后记账.md';
const HERE = process.argv.includes('--here');
const DEBUG = process.argv.includes('--debug');
const WS = path.basename(process.cwd());          // --here 用它筛会话目录，不再写死

// 摘要前缀：读 anchor.json 的 files.summary（`摘要-鱼5.md` → `摘要-`），读不到用 `摘要-`
let SUMPREFIX = '摘要-';
try {
  const cfg = JSON.parse(fs.readFileSync(path.join(process.cwd(), 'anchor.json'), 'utf8'));
  const s = (cfg.files || {}).summary || '';
  const base = path.basename(String(s));
  if (base.endsWith('.md') && base.lastIndexOf('-') > 0) SUMPREFIX = base.slice(0, base.lastIndexOf('-') + 1);
} catch { /* 没有 anchor.json 就用默认 */ }

function readFrames(file) {
  const buf = fs.readFileSync(file);
  const offs = [];
  for (let i = 0; i + 4 <= buf.length; i++) {
    if (buf[i] === 0x28 && buf[i + 1] === 0xb5 && buf[i + 2] === 0x2f && buf[i + 3] === 0xfd) offs.push(i);
  }
  let text = '';
  for (let k = 0; k < offs.length; k++) {
    const a = offs[k];
    const b = k + 1 < offs.length ? offs[k + 1] : buf.length;
    try { text += zlib.zstdDecompressSync(buf.subarray(a, b)).toString('utf8'); } catch { /* 坏帧跳过 */ }
  }
  if (!text) { try { text = zlib.zstdDecompressSync(buf).toString('utf8'); } catch { /* 无 */ } }
  return text;
}

function walk(dir, depth, acc) {
  if (depth > 3) return acc;
  let ents = [];
  try { ents = fs.readdirSync(dir, { withFileTypes: true }); } catch { return acc; }
  for (const e of ents) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, depth + 1, acc);
    else if (e.name.endsWith('.jsonl.zstd')) acc.push(p);
  }
  return acc;
}

function localTime(ms) {
  if (!ms) return '';
  const d = new Date(ms + 8 * 3600 * 1000);
  return d.toISOString().slice(5, 16).replace('T', ' ');
}

// 读到 = read 参数含摘要；或 pwsh 用 Get-Content/type 读摘要（口径②）
// 2026-11-27 收紧：**「量了字数」不算读**。原先只要 pwsh 命令里出现摘要文件名就记「读到」，
// 于是压后第一轮为了测体量跑 `[IO.File]::ReadAllText(摘要-*.md)` 也被记成读过（20:09 那条就是）。
// 现在要求命令里真有取内容的手段（Get-Content/type），且不是纯度量（ReadAllText/Length/Measure）。
const SUMMARY_RE = new RegExp(SUMPREFIX.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  + '[^"\\\\\\s]*\\.md');
function readKind(tc) {
  const d = tc.data || {};
  const a = d.arguments ? String(d.arguments) : '';
  if (!SUMMARY_RE.test(a)) return '-';
  if (d.name === 'read') return 'read';
  // 2026-11-29 修假阴性：原口径只认 Get-Content/type，于是
  // `python -c "io.open('摘要-…').read(); print(...)"` 这种**真读了内容**的命令被记成「没读」。
  // 新口径：有取内容的手段 + 有输出手段（print/echo/Out-String）= 读到；
  //         只做度量（len/ Length/ Measure-Object 且不输出内容）= 仍算没读。
  const fetches = /Get-Content|(^|[\s;|])type\s|io\.open|ReadAllText|Get-Content/i.test(a);
  const prints = /print\(|Write-Output|Out-String|Write-Host|echo\s/i.test(a);
  const measuresOnly = /(len\(|\.Length\b|Measure-Object)/i.test(a) && !prints;
  if ((d.name === 'pwsh' || d.name === 'bash') && fetches && !measuresOnly) return d.name;
  return '-';
}

// 宽松口径（2026-11-30）：参数里出现摘要文件就算「碰过」，不要求真取到内容。
// 只进账本，不进闸 —— 见文件头那句「闸宁严、账宁全」。
function touchKind(tc) {
  const d = tc.data || {};
  const a = d.arguments ? String(d.arguments) : '';
  return SUMMARY_RE.test(a) ? (d.name || '?') : '-';
}

// ---- --since 模式（2026-11-29）：只看「上一次压缩之后有没有读过摘要」，不限步数 ----
// 输出一行：`since=<本地时间> read=yes|no calls=<之后的工具调用数> sid=<8位>`
// 退出码：0=读过，3=没读，2=没有压缩记录（都不该被当成「通过」）
if (process.argv.includes('--since')) {
  const wantSid = argOf('--session') || '';
  const cands = [];
  const sfiles = walk(SESS, 0, []).filter((f) => {
    // 2026-11-29 修（鱼2 在 .tmp/projC 实测发现）：**`--since` 原来无视 `--here`** ——
    // 新项目里跑会读到主工作区某个会话的压缩，anchor 45 类因此假 PASS。
    if (HERE && !f.includes(WS)) return false;
    if (!wantSid) return true;
    return path.basename(path.dirname(f)).includes(wantSid.replace(/^session-/, ''));
  });
  for (const f of sfiles) {
    const text = readFrames(f);
    if (!text) continue;
    const evs = [];
    for (const ln of text.split('\n')) {
      if (!ln) continue;
      let e; try { e = JSON.parse(ln); } catch { continue; }
      if (e && typeof e.seq === 'number') evs.push(e);
    }
    if (!evs.length) continue;
    evs.sort((a, b) => a.seq - b.seq);
    const ends = evs.filter((e) => e.type === 'compaction/end');
    if (!ends.length) continue;
    const last = ends[ends.length - 1];
    const after = evs.filter((e) => e.seq > last.seq && e.type === 'tool/call');
    const idx = after.findIndex((c) => readKind(c) !== '-');
    cands.push({
      sid: (path.basename(path.dirname(f)) || '').replace(/^session-/, '').slice(0, 8),
      time: last.time, read: idx >= 0, at: idx + 1, calls: after.length,
    });
  }
  if (!cands.length) {
    console.log('since=- read=unknown calls=0 sid=');
    process.exit(2);
  }
  cands.sort((a, b) => (a.time < b.time ? 1 : -1));   // 最新在前
  const c = cands[0];
  const hh = new Date(c.time).toLocaleString('sv-SE');
  console.log('since=%s read=%s calls=%d at=%s sid=%s',
    hh, c.read ? 'yes' : 'no', c.calls, c.at > 0 ? c.at : '-', c.sid);
  process.exit(c.read ? 0 : 3);
}

const rows = [];
const files = walk(SESS, 0, []).filter((f) => (HERE ? f.includes(WS) : true));
for (const f of files) {
  const text = readFrames(f);
  if (!text) continue;
  const evs = [];
  for (const ln of text.split('\n')) {
    if (!ln) continue;
    let e;
    try { e = JSON.parse(ln); } catch { continue; }
    if (e && typeof e.seq === 'number') evs.push(e);
  }
  if (!evs.length) continue;
  evs.sort((a, b) => a.seq - b.seq);
  const sid = (path.basename(path.dirname(f)) || '').replace(/^session-/, '').slice(0, 8);
  const ends = evs.filter((e) => e.type === 'compaction/end');
  if (DEBUG && ends.length) {
    console.log('== debug: %s 的 compaction 事件 ==', sid);
    evs.filter((e) => String(e.type).startsWith('compaction/')).slice(0, 6)
      .forEach((e) => console.log(JSON.stringify(e).slice(0, 320)));
  }
  const calls = evs.filter((e) => e.type === 'tool/call');
  for (const ce of ends) {
    const after = calls.filter((c) => c.seq > ce.seq).slice(0, 12);
    let verdict;
    let first = '-';
    let at = '';
    let how = '-';
    let touch = '';
    if (!after.length) {
      verdict = '压后没动作';
    } else {
      first = after[0].data && after[0].data.name ? after[0].data.name : '?';
      const i = after.findIndex((c) => readKind(c) !== '-');
      if (i >= 0) how = readKind(after[i]);
      at = i < 0 ? '-' : String(i + 1);
      const ti = after.findIndex((c) => touchKind(c) !== '-');
      touch = ti < 0 ? '' : String(ti + 1);
      verdict = i < 0 ? '前12步没读'
        : i === 0 ? '首步就读'
          : (i <= 2) ? '前3步内读'
            : (i <= 5) ? '前6步内读'
              : '前12步内读';
    }
    rows.push({
      sid,
      time: localTime(ce.time),
      seq: ce.seq,
      first,
      at,
      how,
      touch,
      verdict,
    });
  }
}

rows.sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0));

const tally = {};
for (const r of rows) tally[r.verdict] = (tally[r.verdict] || 0) + 1;
const readCount = rows.filter((r) => r.verdict !== '前12步没读' && r.verdict !== '压后没动作').length;
const judged = rows.length - (tally['压后没动作'] || 0);

const pct = (x, n) => (n ? Math.round(100 * x / n) : 0);
// 分段：纪律是 11-24 之后才立起来的，把前后分开看，否则早期数据会把现在的问题冲淡
const cut = '11-24';
const early = rows.filter((r) => r.time < cut && r.verdict !== '压后没动作');
const late = rows.filter((r) => r.time >= cut && r.verdict !== '压后没动作');
const readOf = (a) => a.filter((r) => r.verdict !== '前12步没读').length;
const touchOf = (a) => a.filter((r) => !!r.touch).length;
const touched = touchOf(rows.filter((r) => r.verdict !== '压后没动作'));
const never = rows.filter((r) => !r.touch && r.verdict !== '压后没动作');

console.log('== 锚 · 压后记账（' + files.length + ' 个会话日志，' + rows.length + ' 次压缩）==');
for (const r of rows) {
  console.log('  ' + r.time + '  ' + r.sid + '  seq=' + String(r.seq).padEnd(6)
    + ' 首步=' + r.first.padEnd(8) + ' 读到=' + r.at.padEnd(3) + ' 用=' + r.how.padEnd(4) + ' ' + r.verdict);
}
console.log('\n分档：' + JSON.stringify(tally));
console.log('合计：可判定 ' + judged + ' 次');
console.log('  · 严格（真取到内容）：' + readCount + ' 次 = ' + pct(readCount, judged) + '%');
console.log('  · 宽松（碰过摘要）  ：' + touched + ' 次 = ' + pct(touched, judged) + '%');
console.log('  · 一次没碰          ：' + never.length + ' 次');
console.log('  · ' + cut + ' 之前：' + readOf(early) + '/' + early.length + ' = ' + pct(readOf(early), early.length) + '%');
console.log('  · ' + cut + ' 起  ：' + readOf(late) + '/' + late.length + ' = ' + pct(readOf(late), late.length) + '%');

const lines = [];
lines.push('# 锚 · 压后记账（压缩之后有没有读摘要）');
lines.push('');
lines.push('> 由 `node postcompact.js` 生成，**别手改**。口径：压缩边界 = `compaction/end`；');
lines.push('> 从其后第一条 `tool/call` 起数，最多 12 条；「读到」= `read` 参数含 `摘要-*.md`，');
lines.push('> 或 `pwsh` 用 `Get-Content`/`type` 读 `摘要-*.md`（11-27 加：只认 `read` 会把「用 pwsh 读」记成没读）。');
lines.push('> 分档不合并：首步就读 / 前3步内读 / 前6步内读 / 前12步内读 / 前12步没读 / 压后没动作；另记「用哪个工具读到」。');
lines.push('> **两列口径**：严格 = 真取到内容（`read` / `Get-Content` / `io.open`+输出）；宽松 = 参数里**碰到**摘要文件就算。');
lines.push('> 闸 `anchor 45` 只用严格口径 —— **闸宁严、账宁全**（拿宽口径给自己减红就是假绿）。');
lines.push('> **只看日志，不改文件，不调 `watch_together`。**');
lines.push('');
lines.push('**合计**：' + rows.length + ' 次压缩 · 可判定 ' + judged + ' 次');
lines.push('');
lines.push('- **严格**（真取到内容）：**' + readCount + '** / ' + judged + ' = **' + pct(readCount, judged) + '%**');
lines.push('- **宽松**（碰过摘要）　：**' + touched + '** / ' + judged + ' = **' + pct(touched, judged) + '%**');
lines.push('- **一次没碰**　　　　　：**' + never.length + '** 次');
lines.push('');
lines.push('- **严格口径 · ' + cut + ' 之前**：' + readOf(early) + '/' + early.length + ' = ' + pct(readOf(early), early.length) + '%');
lines.push('- **严格口径 · ' + cut + ' 起**：' + readOf(late) + '/' + late.length + ' = ' + pct(readOf(late), late.length) + '%');
lines.push('');
lines.push('> 分档：' + JSON.stringify(tally));
lines.push('');
lines.push('| 时间 | 会话 | 压缩 seq | 首步工具 | 第几步读到 | 用哪个工具 | 碰过=第几步 | 判定 |');
lines.push('|---|---|---|---|---|---|---|---|');
for (const r of rows) {
  lines.push('| ' + r.time + ' | ' + r.sid + ' | ' + r.seq + ' | ' + r.first + ' | ' + r.at + ' | ' + r.how
    + ' | ' + (r.touch || '-') + ' | ' + r.verdict + ' |');
}
lines.push('');
lines.push('> 分档：' + JSON.stringify(tally));
fs.writeFileSync(OUT, lines.join('\n') + '\n', 'utf8');
console.log('\n已写入 %s', OUT);
