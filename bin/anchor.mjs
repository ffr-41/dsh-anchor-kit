#!/usr/bin/env node
/**
 * dsh-anchor —— 锚的命令行入口（2026-11-28）。
 *
 * 为什么需要它：装完锚之后原来要做 5 件事（看 trace 日志确认加载 / 核三开关 /
 * 记住 bin 路径 / 确认 python / 选工作区）。其中 4 件都能被这一个命令吸收：
 *
 *   dsh-anchor selftest      # 「装好了没」一条命令答；不用去看日志
 *   dsh-anchor init ...      # 开项目（省掉记 bin 全路径）
 *   dsh-anchor check|fix|brief|guard|list
 *
 * 它只做两件事：找 python、把参数原样转交给 bin/ 里的同名 .py。
 * **不含任何业务逻辑** —— 逻辑都在 python 里，坏了只修一处。
 */
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));

/** 子命令 → 脚本 + 参数适配。`list` 是 check.py 的 --list 别名。 */
const ROUTES = {
  init: { script: 'anchor_init.py', passthrough: true },
  check: { script: 'check.py', passthrough: true },
  list: { script: 'check.py', extra: ['--list'] },
  fix: { script: 'anchor.py', extra: ['fix'], passthrough: true },
  brief: { script: 'anchor.py', extra: ['brief'], passthrough: true },
  guard: { script: 'anchor.py', extra: ['guard'], passthrough: true },
  // 主锚链的度量与轮转（2026-11-28 加）：都只依赖抽象概念，跟具体业务无关
  debts: { script: 'debts.py', passthrough: true },
  owner: { script: 'owner.py', passthrough: true },
  syncwatch: { script: 'syncwatch.py', passthrough: true },
  editlog: { script: 'editlog.py', passthrough: true },
  finder: { script: 'finder.py', passthrough: true },
  cardstat: { script: 'cardstat.py', passthrough: true },
  rollmail: { script: 'rollmail.py', passthrough: true },
  rollchangelog: { script: 'rollchangelog.py', passthrough: true },
  // 压后记账：压缩之后到底有没有人读摘要（主锚链唯一能自证「记忆被用过」的度量）
  postcompact: { script: 'postcompact.py', passthrough: true },
  latency: { script: 'latency.py' },
};

const CANDIDATES = () => {
  const out = [];
  if (process.env.DSH_PYTHON) out.push([process.env.DSH_PYTHON, []]);
  if (process.env.DSH_WORKSPACE_PYTHON) out.push([process.env.DSH_WORKSPACE_PYTHON, []]);
  out.push(['python', []]);
  out.push(['python3', []]);
  if (process.platform === 'win32') out.push(['py', ['-3']]);
  return out;
};

function tryPython([cmd, pre]) {
  // **stdio 必须是 ignore**：受限沙箱里给子进程开管道会 EPERM（实测本机 pitfall），
  // 而 'ignore' / 'inherit' 的 spawn 在同样环境里正常。这里只需要「能不能跑起来」，
  // 不抓版本号 —— 抓版本要管道，反而把可移植性搞坏。
  const r = spawnSync(cmd, [...pre, '--version'], { stdio: 'ignore', windowsHide: true });
  if (r.error || r.status !== 0) return null;
  return { cmd, pre, ver: '' };
}

function findPython() {
  for (const c of CANDIDATES()) {
    const hit = tryPython(c);
    if (hit) return hit;
  }
  return null;
}

function selftest() {
  const lines = [];
  let bad = 0;

  // 1) 插件本体：bin 下的脚本齐不齐（缺一个就说明装坏了）
  const need = ['anchor.py', 'shape.py', 'chg.py', 'chgindex.py', 'logchange.py',
    'rollchangelog.py', 'archidx.py', 'check.py', 'anchor_init.py',
    'acfg.py', 'debts.py', 'owner.py', 'syncwatch.py', 'editlog.py', 'finder.py',
    'cardstat.py', 'rollmail.py', 'postcompact.py', 'postcompact.cjs'];
  const missing = need.filter((f) => !fs.existsSync(path.join(HERE, f)));
  lines.push(`${missing.length ? '✗' : '✓'} bin 脚本 ${need.length - missing.length}/${need.length}` +
    (missing.length ? ` —— 缺 ${missing.join(', ')}` : ''));
  if (missing.length) bad += 1;

  // 2) python
  const py = findPython();
  if (py) {
    lines.push(`✓ python：${py.cmd}${py.pre.length ? ' ' + py.pre.join(' ') : ''}（可执行）`);
  } else {
    lines.push('✗ python：没找到（`anchor_check` 工具会返回 127）；装 python3 或设 DSH_PYTHON');
    bad += 1;
  }

  // 3) 宿主侧：插件有没有加载过（有 trace 说明 apply 跑过）
  const home = process.env.USERPROFILE || process.env.HOME || '';
  const trace = path.join(home, '.dsh', 'anchor-kit.log');
  if (fs.existsSync(trace)) {
    const tail = fs.readFileSync(trace, 'utf8').trim().split('\n').slice(-3).join('\n   ');
    lines.push(`✓ 插件 trace：${trace}\n   ${tail}`);
    if (/register failed|start failed/.test(tail)) {
      lines.push('  ! 最近几行里有失败 —— 看 docs/DETAIL.md 的失败清单');
      bad += 1;
    }
  } else {
    lines.push(`? 还没有 ${trace} —— 插件可能没加载过（装完要重启 DSH）`);
  }

  // 4) 当前目录是不是一个锚工作区
  const here = process.cwd();
  if (fs.existsSync(path.join(here, 'anchor.json'))) {
    lines.push(`✓ 当前目录是锚工作区（有 anchor.json）：${here}`);
  } else {
    lines.push(`- 当前目录不是锚工作区（没有 anchor.json）；开一个：dsh-anchor init --dir <目录> --code <代号>`);
  }

  console.log('== dsh-anchor selftest ==');
  for (const l of lines) console.log('  ' + l);
  console.log(bad ? `\n  结论：${bad} 项要修（上面打 ✗ 的）` : '\n  结论：装好了，可以直接 dsh-anchor init');
  return bad ? 1 : 0;
}

/** 治理层报告：名字 → [一句话, 脚本名]。2026-11-29 P1：把散落的度量脚本收成一个入口。 */
const REPORTS = {
  debts: ['账上还欠什么（未定/到期）', 'debts.py'],
  owner: ['谁改过哪个文件 / 别名歧义', 'owner.py'],
  syncwatch: ['别人的摘要有没有腐（欠账；需先跑 owner）', 'syncwatch.py'],
  editlog: ['今天的编辑流水：改了却没点名', 'editlog.py'],
  heat: ['热文件与毕业热量（该不该毕业）', 'heat.py'],
  finder: ['按关键词找旧结论', 'finder.py'],
  cardstat: ['信箱卡片账：几张、有没有出处', 'cardstat.py'],
};

function report(argv) {
  const [name, ...rest] = argv;
  if (!name) {
    console.log('dsh-anchor report <名字> [参数…] —— 治理层的度量与轮转\n');
    for (const [k, [desc, script]] of Object.entries(REPORTS)) {
      const where = fs.existsSync(path.join(HERE, script)) ? 'bin' : '当前工作区';
      console.log(`  ${k.padEnd(10)} ${desc}`);
      console.log(`  ${''.padEnd(10)} → ${script}（${where}）`);
    }
    console.log('\n  参数原样转交：dsh-anchor report owner --days 7');
    return 0;
  }
  const ent = REPORTS[name];
  if (!ent) {
    console.error(`未知报告：${name}\n可用：${Object.keys(REPORTS).join(' / ')}`);
    return 2;
  }
  // bin 里没有就退到「当前工作区」——项目件（heat.py）只在项目里，不该进 bin
  let script = path.join(HERE, ent[1]);
  if (!fs.existsSync(script)) {
    script = path.join(process.cwd(), ent[1]);
    if (!fs.existsSync(script)) {
      console.error(`找不到 ${ent[1]} —— bin 里没有，当前目录也没有（${process.cwd()}）`);
      return 2;
    }
  }
  const py = findPython();
  if (!py) {
    console.error('没找到 python —— 装 python3，或设 DSH_PYTHON 指向解释器');
    return 127;
  }
  const r = spawnSync(py.cmd, [...py.pre, script, ...rest], {
    stdio: 'inherit',
    windowsHide: true,
    env: { ...process.env, ANCHOR_WS: process.cwd() },
  });
  if (r.error) {
    console.error(`调用失败：${r.error.message}`);
    return 2;
  }
  return r.status ?? 0;
}

/** 派生件：名字 → { script, out, src[] }。2026-11-29 P2：一条命令重建，别靠记性。 */
const BUILDS = {
  chgindex: {
    script: 'chgindex.py',
    outs: ['锚-变更索引.db', '锚-变更索引.md'],
    srcs: ['会话-变更.md', 'archive/会话-变更-归档.md', '锚-标题索引.jsonl'],
    desc: '变更索引（sqlite + 人读 md）',
  },
  archidx: {
    script: 'archidx.py',
    outs: ['archive/摘要/结论-关键词索引.md'],
    srcs: ['archive/摘要/结论-归档.md'],
    desc: '归档关键词索引',
  },
  owner: {
    script: 'owner.py',
    outs: ['锚-归属账.md'],
    srcs: ['锚-变更索引.db'],
    desc: '文件归属账',
  },
  taboostat: {
    script: 'taboostat.py',
    outs: ['锚-禁忌账.md'],
    srcs: ['摘要-初号机.md', '禁忌-判据.json'],
    desc: '禁忌覆盖率账',
  },
  genbin: {
    script: '../genbin.py',
    outs: ['plugins/anchor-kit/bin/anchor.py'],
    srcs: ['anchor.py', 'check.py', 'chgdb.py'],
    desc: '插件发布副本（19 个）',
  },
};

function mtime(p) {
  try { return fs.statSync(p).mtimeMs; } catch { return 0; }
}

/** `--check`：只比 mtime，不写盘。哪个派生件比它的源还旧 = 该重建（返回 1）。 */
function buildCheck() {
  console.log('== dsh-anchor build --check（只看新鲜度，不动盘）==');
  let stale = 0;
  for (const [name, b] of Object.entries(BUILDS)) {
    const outT = Math.min(...b.outs.map((o) => mtime(o)));
    const srcT = Math.max(...b.srcs.map((s) => mtime(s)));
    if (!outT) {
      console.log(`  ✗ ${name.padEnd(10)} 派生件不存在（${b.outs[0]}）→ 跑 dsh-anchor build`);
      stale += 1;
    } else if (srcT > outT + 500) {
      const behind = Math.round((srcT - outT) / 60000);
      console.log(`  ✗ ${name.padEnd(10)} 比源旧 ${behind} 分钟（${b.desc}）→ 跑 dsh-anchor build`);
      stale += 1;
    } else {
      console.log(`  ✓ ${name.padEnd(10)} 新鲜（${b.desc}）`);
    }
  }
  console.log(stale ? `\n  结论：${stale} 个该重建` : '\n  结论：派生件都是新的');
  return stale ? 1 : 0;
}

function build(argv) {
  if (argv.includes('--check')) return buildCheck();
  const only = argv.includes('--only') ? argv[argv.indexOf('--only') + 1] : null;
  if (argv.includes('--list')) {
    for (const [k, b] of Object.entries(BUILDS)) console.log(`  ${k.padEnd(10)} ${b.desc}`);
    return 0;
  }
  const py = findPython();
  if (!py) {
    console.error('没找到 python —— 装 python3，或设 DSH_PYTHON 指向解释器');
    return 127;
  }
  console.log('== dsh-anchor build ==');
  let bad = 0;
  for (const [name, b] of Object.entries(BUILDS)) {
    if (only && only !== name) continue;
    let script = path.join(HERE, b.script);
    if (!fs.existsSync(script)) script = path.join(process.cwd(), b.script);
    if (!fs.existsSync(script)) {
      console.log(`  ✗ ${name.padEnd(10)} 找不到 ${b.script}`);
      bad += 1;
      continue;
    }
    console.log(`-- ${name}（${b.desc}）--`);
    // **stdio 必须 inherit**：沙箱里 pipe 会 EPERM（r.status=null）。代价是抓不到输出，
    // 所以这里只判退出码，各脚本自己把话打给用户。
    const r = spawnSync(py.cmd, [...py.pre, script], {
      cwd: process.cwd(),
      stdio: 'inherit',
      windowsHide: true,
      env: { ...process.env, ANCHOR_WS: process.cwd() },
    });
    if (r.error || r.status !== 0) {
      console.log(`  ✗ ${name} 失败（exit=${r.status}${r.error ? ' ' + r.error.message : ''}）`);
      bad += 1;
    } else {
      console.log(`  ✓ ${name} 完成`);
    }
  }
  console.log(bad ? `\n  结论：${bad} 个失败` : '\n  结论：派生件都重建好了');
  return bad ? 1 : 0;
}

function main() {
  const [, , sub, ...rest] = process.argv;

  if (!sub || sub === 'help' || sub === '--help' || sub === '-h') {
    console.log(`dsh-anchor —— 锚的命令行入口

  dsh-anchor selftest            装好了没（一条命令答；不用看日志）
  dsh-anchor init --dir D --code C [--session S] [--force]
                                 开项目（长骨架 + 拷脚本 + 首检）
  dsh-anchor check               跑体检清单（checks.json）
  dsh-anchor list                只列清单（件名 + 命令 + 来源）
  dsh-anchor fix [--root D] [--apply]
                                 声明文件名对不上时先看建议，--apply 写回
  dsh-anchor brief               开工四行（值班 / 热文件 / 漂移 / 摘要欠账）
  dsh-anchor guard <文件…> | --all
                                 文件突变守卫
  dsh-anchor latency [--session X|--all|--turn N|--recent N]
                                 会话延迟统计（实测每步耗时 / 按模型档分组 / 最慢几步）
  dsh-anchor build [--check|--list|--only <名字>]
                                 重建全部派生件（chgindex/archidx/owner/taboostat/genbin）；
                                 --check 只看新鲜度（比 mtime），不写盘
  dsh-anchor report [名字] [参数…]
                                 治理层报告：debts / owner / syncwatch / editlog / heat /
                                 finder / cardstat（不带名字就列清单）
  dsh-anchor debts|owner|syncwatch|editlog|finder|cardstat|rollmail|rollchangelog|postcompact
                                 老入口，仍然可用（等价于 report <名字>）

环境变量：DSH_PYTHON（指定解释器）、DSH_WORKSPACE_PYTHON`);
    return 0;
  }

  if (sub === 'selftest') return selftest();
  if (sub === 'report') return report(rest);
  if (sub === 'build') return build(rest);
  // latency 走通用路由表，这里只加一个别名说明（表里已有条目即可）


  const route = ROUTES[sub];
  if (!route) {
    console.error(`未知子命令：${sub}（dsh-anchor help 看用法）`);
    return 2;
  }
  const script = path.join(HERE, route.script);
  if (!fs.existsSync(script)) {
    console.error(`找不到 ${script} —— 插件装坏了，重装或看 docs/DETAIL.md`);
    return 2;
  }
  const py = findPython();
  if (!py) {
    console.error('没找到 python —— 装 python3，或设 DSH_PYTHON 指向解释器');
    return 127;
  }
  const args = [...py.pre, script, ...(route.extra || []), ...rest];
  // 把「用户当前目录」交给脚本：bin 里的副本若按自身目录找 checks.json，会跑错地方。
  const env = { ...process.env, ANCHOR_WS: process.cwd() };
  const r = spawnSync(py.cmd, args, { stdio: 'inherit', windowsHide: true, env });
  if (r.error) {
    console.error(`调用失败：${r.error.message}`);
    return 2;
  }
  return r.status ?? 0;
}

process.exit(main());
