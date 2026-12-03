/**
 * anchor-kit 的 Web 设置面板（2026-12-03）。
 *
 * 机制照 `dsh-watch-together` 的 `lib/client.js`（查过源码，不是猜）：
 *   往 `settings.section` 槽位注册一栏，自己渲染组件；`order` 决定排序
 *   （wt=42 / see-now=43 / 视频分镜=44 → 锚排 45，跟在三个「看」后面）。
 * 数据不写死在前端：Host 侧通过 `webserver/index-inject` 把 `{apiUrl, token}` 注成
 * `window.__DSH_ANCHOR_KIT__`，面板拿到它再去取 `/state`（依赖自检 + 水位）。
 *
 * 这里**只读**：不装依赖、不改配置。缺什么就写清楚补法 —— 自动装依赖比自动升级闸更危险。
 */
/** 2026-12-03：**同一个文件按两个 id 各注册一次**。
 *  文档要求 lazy factory 的 `id` 等于「包名」，但本项目被装成 `@local/dsh-anchor-kit`（依赖别名），
 *  而 package.json 的 `name` 是 `dsh-anchor-kit` —— 两种都可能被用来解析。
 *  两个 id 都注册，**用 window 旗标保证只挂一栏**（否则可能出现两个「锚」）。
 *  一旦确认哪个生效，把另一个删掉（这条注释就是留给那天的）。
 */
(function () {
  const IDS = ['dsh-anchor-kit', '@local/dsh-anchor-kit'];

  function makeModule(require) {
    const React = require('react');
    const h = React.createElement;

    const S = {
      wrap: { padding: '4px 0 12px', fontSize: 13, lineHeight: 1.7 },
      head: { display: 'flex', alignItems: 'center', gap: 10, marginBottom: 8 },
      btn: {
        marginLeft: 'auto', padding: '3px 10px', borderRadius: 6, cursor: 'pointer',
        border: '1px solid rgba(128,128,128,.45)', background: 'transparent',
        color: 'inherit', fontSize: 12,
      },
      row: { display: 'flex', gap: 8, alignItems: 'baseline', padding: '2px 0' },
      dotOK: { color: '#3fb950', width: 12, display: 'inline-block' },
      dotNO: { color: '#f85149', width: 12, display: 'inline-block' },
      dotSKIP: { color: '#8b949e', width: 12, display: 'inline-block' },
      name: { minWidth: 130, fontFamily: 'ui-monospace, Consolas, monospace', fontSize: 12 },
      detail: { opacity: 0.72, fontSize: 12, wordBreak: 'break-all' },
      foot: { marginTop: 10, opacity: 0.7, fontSize: 12 },
      err: { color: '#f85149', fontSize: 12, marginTop: 8 },
    };

    function stateUrl() {
      const g = (typeof window !== 'undefined') ? window.__DSH_ANCHOR_KIT__ : null;
      if (!g || !g.apiUrl) return null;
      return g.apiUrl + '/state?token=' + encodeURIComponent(g.token);
    }

    function Panel() {
      const [data, setData] = React.useState(null);
      const [err, setErr] = React.useState('');
      const [busy, setBusy] = React.useState(false);

      const load = React.useCallback(async () => {
        const url = stateUrl();
        if (!url) { setErr('宿主没注入 __DSH_ANCHOR_KIT__（插件可能未启用 webServer 服务）'); return; }
        setBusy(true); setErr('');
        try {
          const r = await fetch(url, { cache: 'no-store' });
          const txt = await r.text();
          let j = null;
          try { j = JSON.parse(txt); } catch { /* 下面按原文报 */ }
          if (!r.ok) { setErr('接口 %d：%s'.replace('%d', String(r.status)) + (j?.error || txt.slice(0, 200))); }
          else if (j) { setData(j); }
          else { setErr('返回不是 JSON：' + txt.slice(0, 200)); }
        } catch (e) {
          setErr('取不到：' + String(e && e.message ? e.message : e));
        } finally { setBusy(false); }
      }, []);

      React.useEffect(() => { load(); }, [load]);

      const items = (data && data.items) || [];
      const sum = (data && data.summary) || {};
      const pct = data && data.pressure && data.pressure.pct;

      return h('div', { style: S.wrap },
        h('div', { style: S.head },
          h('strong', null, '环境依赖'),
          h('span', { style: S.detail }, data ? `${sum.pass || 0} 通过 · ${sum.fail || 0} 缺失${sum.optional ? ' · ' + sum.optional + ' 可选' : ''}` : (busy ? '检查中…' : '')),
          h('button', { style: S.btn, onClick: load, disabled: busy }, busy ? '检查中…' : '重新检查'),
        ),
        items.map((it, i) => h('div', { key: it.name + i, style: S.row },
          h('span', { style: it.ok ? S.dotOK : (it.optional ? S.dotSKIP : S.dotNO) }, it.ok ? '\u25CF' : '\u25CB'),
          h('span', { style: S.name }, it.name),
          h('span', { style: S.detail }, String(it.detail || '')),
        )),
        err ? h('div', { style: S.err }, err) : null,
        pct !== null && pct !== undefined
          ? h('div', { style: S.foot }, '水位 ' + Number(pct).toFixed(1) + '%（阈值口径）')
          : null,
        sum.fail ? h('div', { style: S.foot },
          '缺的按上面每行写的方式补；锚**不会替你装**（自动装依赖比自动升级闸更危险）。') : null,
      );
    }

    return {
      inject: ['slots'],
      apply(ctx) {
        // 2026-12-03：注册失败必须**看得见** —— 静默失败就是「面板不见了但没人知道为什么」。
        // 浏览器控制台里搜 `[anchor-kit]` 找原因。
        try {
          // 两个 id 可能是同一模块的两份实例 —— 只挂一栏
          if (window.__ANCHOR_KIT_PANEL__) return;
          window.__ANCHOR_KIT_PANEL__ = true;
          ctx.slots.inject('settings.section', () => ctx.slots.register({
            name: 'settings.section',
            id: 'anchor-kit',
            order: 45,
            label: () => '锚',
          }, Panel));
        } catch (e) {
          try { console.error('[anchor-kit] settings.section 注册失败:', e); } catch { /* ignore */ }
          throw e;
        }
      },
    };
  }

  for (const id of IDS) {
    window.__ModuleLoader__.load({ id, factory: makeModule });
  }
})();
