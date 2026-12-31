/* browser_bench.js — 真实 Chromium 端交互基准（Playwright 驱动 file:// 工作台）
 *
 * 用法：
 *   node tools/browser_bench.js [--out eval/browser_bench.json] [--cycles 3]
 *
 * 目的：补齐差距清单第 6 项「真实浏览器端交互耗时与峰值内存实测」，
 *       v0.16 再加「浏览器进程峰值 RSS」与「多轮长时压测」。
 * 与 Node Worker sandbox 基准的区别：这里包含 Canvas 逐帧真实绘制成本、
 * Blob Worker 构造与线程通信、页面主线程 rAF 卡顿、页面 JS 堆，
 * 以及**浏览器进程树的真实 RSS 峰值**（/proc via ps）。
 *
 * 断言：零 http(s)/ws(s) 网络请求（file://、blob:、data: 属本地资源，不计入）。
 */
const fs = require('fs');
const path = require('path');
const {execFileSync} = require('child_process');
const ROOT = path.resolve(__dirname, '..');

const BE = require('./browser_env');
const playwright = BE.playwright;

function arg(name, def) {
  return process.argv.includes(name) ? process.argv[process.argv.indexOf(name) + 1] : def;
}
const OUT = arg('--out', path.join(ROOT, 'eval', 'browser_bench.json'));
const CYCLES = Math.max(1, parseInt(arg('--cycles', '1'), 10) || 1);

const SCENARIOS = [
  {name: 'apngdelta1024', label: 'APNG 局部帧', fmt: 'apngdelta', size: '1024', palette: '332'},
  {name: 'apng1024', label: 'APNG 全帧', fmt: 'apng', size: '1024', palette: '332'},
  {name: 'gifdelta1024', label: 'GIF 帧差分', fmt: 'gif', size: '1024', palette: 'delta'},
  {name: 'gifmedian1024', label: 'GIF 流式全局色表', fmt: 'gif', size: '1024', palette: 'median'},
  {name: 'gifoctree1024', label: 'GIF 八叉树', fmt: 'gif', size: '1024', palette: 'octree'},
  {name: 'gif3321024', label: 'GIF 固定色板', fmt: 'gif', size: '1024', palette: '332'},
  {name: 'apngdelta512', label: 'APNG 局部帧 512 对照', fmt: 'apngdelta', size: '512', palette: '332'},
];

async function heapUsed(cdp) {
  const {metrics} = await cdp.send('Performance.getMetrics');
  const m = metrics.find(x => x.name === 'JSHeapUsedSize');
  return m ? m.value : 0;
}

/** 浏览器进程树 RSS 合计（KB→bytes）。根进程 = 本 Node 进程的 chromium 子进程。 */
function chromiumTreeRss() {
  let out;
  try { out = execFileSync('ps', ['-eo', 'pid=,ppid=,rss='], {encoding: 'utf8'}); }
  catch (e) { return null; }
  const rss = new Map(), children = new Map();
  for (const line of out.trim().split('\n')) {
    const f = line.trim().split(/\s+/).map(Number);
    if (f.length < 3 || !f[0]) continue;
    rss.set(f[0], f[2] || 0);
    if (!children.has(f[1])) children.set(f[1], []);
    children.get(f[1]).push(f[0]);
  }
  const roots = (children.get(process.pid) || []).filter(p => rss.has(p));
  const seen = new Set(), q = [...roots];
  while (q.length) {
    const p = q.pop();
    if (seen.has(p)) continue;
    seen.add(p);
    for (const c of (children.get(p) || [])) q.push(c);
  }
  let kb = 0;
  for (const p of seen) kb += rss.get(p) || 0;
  return {bytes: kb * 1024, processes: seen.size, roots: roots.length};
}

/** 最小二乘斜率与 R²，用于判断多轮后内存是否呈持续增长。 */
function trend(ys) {
  const n = ys.length;
  if (n < 2) return {slope: 0, r2: 0, confident: false};
  const xs = ys.map((_, i) => i);
  const mx = xs.reduce((a, b) => a + b, 0) / n, my = ys.reduce((a, b) => a + b, 0) / n;
  let num = 0, den = 0, sst = 0;
  for (let i = 0; i < n; i++) {
    num += (xs[i] - mx) * (ys[i] - my);
    den += (xs[i] - mx) ** 2;
    sst += (ys[i] - my) ** 2;
  }
  const slope = den ? num / den : 0;
  const ssr = ys.reduce((s, y, i) => s + (y - (my + slope * (i - mx))) ** 2, 0);
  const r2 = sst ? 1 - ssr / sst : 0;
  // 与项目既有外推口径一致：R² ≥ 0.5 且斜率显著为正才认为「持续增长」
  return {slope: +slope.toFixed(4), r2: +r2.toFixed(4),
    confident: r2 >= 0.5 && slope > 0, n};
}

(async () => {
  const browser = await playwright.chromium.launch({
    executablePath: BE.executablePath(),
    headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage',
      '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
      '--disable-backgrounding-occluded-windows'],
  });
  const context = await browser.newContext({acceptDownloads: true, viewport: {width: 1400, height: 1000}});
  const page = await context.newPage();
  const cdp = await context.newCDPSession(page);
  await cdp.send('Performance.enable');
  await cdp.send('Network.enable');

  const externalRequests = [];
  cdp.on('Network.requestWillBeSent', e => {
    const u = e.request.url || '';
    if (/^(https?|wss?):\/\//i.test(u)) externalRequests.push(u);
  });
  const pageErrors = [];
  page.on('pageerror', e => pageErrors.push(String(e)));
  page.on('console', m => { if (m.type() === 'error') pageErrors.push('console: ' + m.text()); });

  const tLoad = Date.now();
  await page.goto('file://' + path.join(ROOT, 'web', 'index.html'), {waitUntil: 'load'});
  await page.waitForFunction(() => {
    const s = document.getElementById('status');
    return s && s.textContent.length > 0;
  }, {timeout: 20000});
  const loadMs = Date.now() - tLoad;
  const status = await page.textContent('#status');
  const workerEnabled = /Worker\s*已启用/.test(status || '');
  const heapBaseline = await heapUsed(cdp);
  const rssBaseline = chromiumTreeRss();

  // rAF 探针：记录导出期间主线程帧间隔，用于验证「编码在 Worker 内、主线程不卡」
  await page.evaluate(() => {
    window.__bench = {running: true, last: performance.now(), maxGap: 0, gaps: []};
    const tick = t => {
      const b = window.__bench;
      if (!b.running) return;
      if (b.last) {
        const gap = t - b.last;
        b.gaps.push(gap);
        if (gap > b.maxGap) b.maxGap = gap;
      }
      b.last = t;
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });

  let peakRss = rssBaseline ? rssBaseline.bytes : 0, peakRssProcesses = 0;
  let sampling = true;
  const sampler = (async () => {
    while (sampling) {
      const r = chromiumTreeRss();
      if (r && r.bytes > peakRss) { peakRss = r.bytes; peakRssProcesses = r.processes; }
      await new Promise(res => setTimeout(res, 120));
    }
  })();

  async function runCycle(ci) {
    const rows = [];
    for (const sc of SCENARIOS) {
      await page.selectOption('#animFmt', sc.fmt);
      await page.selectOption('#animSize', sc.size);
      await page.selectOption('#animPalette', sc.palette);
      await page.evaluate(() => {
        const cb = document.getElementById('animDither');
        if (cb.checked) cb.checked = false;
        document.getElementById('animMsg').textContent = '';
        window.__bench.last = performance.now();
        window.__bench.maxGap = 0;
        window.__bench.gaps = [];
      });
      let downloadBytes = null, outputDims = null, downgraded = null;
      const onDl = async d => {
        try {
          const fp = await d.path();
          downloadBytes = fs.statSync(fp).size;
          const buf = fs.readFileSync(fp);
          if (buf.length > 24 && buf.slice(1, 4).toString('ascii') === 'PNG')
            outputDims = [buf.readUInt32BE(16), buf.readUInt32BE(20)];
          else if (buf.length > 10 && buf.slice(0, 3).toString('ascii') === 'GIF')
            outputDims = [buf.readUInt16LE(6), buf.readUInt16LE(8)];
          if (outputDims) downgraded = outputDims[0] !== +sc.size;
        } catch (e) { /* 忽略 */ }
      };
      page.on('download', onDl);
      const peak = {v: heapBaseline};
      let heapSampling = true;
      (async () => {
        while (heapSampling) {
          try { peak.v = Math.max(peak.v, await heapUsed(cdp)); } catch (e) { /* 忽略 */ }
          await new Promise(r => setTimeout(r, 60));
        }
      })();
      const t0 = Date.now();
      await page.click('#expAnim');
      await page.waitForFunction(() => {
        const t = document.getElementById('animMsg').textContent || '';
        return t.includes('帧 ·') || t.includes('导出失败');
      }, {timeout: 120000});
      const elapsedMs = Date.now() - t0;
      heapSampling = false;
      const msg = (await page.textContent('#animMsg')) || '';
      const probe = await page.evaluate(() => ({
        maxGap: window.__bench.maxGap,
        frames: window.__bench.gaps.length,
        meanGap: window.__bench.gaps.length
          ? window.__bench.gaps.reduce((a, b) => a + b, 0) / window.__bench.gaps.length : 0,
      }));
      await page.waitForTimeout(300);   // 让 download 事件落地
      page.off('download', onDl);
      const heapAfter = await heapUsed(cdp);
      const rssNow = chromiumTreeRss();
      rows.push({
        name: sc.name, label: sc.label, fmt: sc.fmt, size: +sc.size, palette: sc.palette,
        ok: !msg.includes('导出失败'), message: msg,
        wallMs: elapsedMs, downloadBytes, outputDims, downgraded,
        heapBaselineBytes: heapBaseline,
        heapPeakBytes: Math.max(peak.v, heapAfter),
        heapGrowthBytes: Math.max(0, Math.max(peak.v, heapAfter) - heapBaseline),
        browserRssBytes: rssNow ? rssNow.bytes : null,
        rafMaxGapMs: +probe.maxGap.toFixed(2),
        rafMeanGapMs: +probe.meanGap.toFixed(2),
        rafSamples: probe.frames,
      });
      console.log(`  [轮 ${ci + 1}] ${sc.name.padEnd(18)} ${String(elapsedMs).padStart(6)} ms · `
        + `下载 ${downloadBytes == null ? 'n/a' : downloadBytes + ' B'} · `
        + `输出 ${outputDims ? outputDims[0] + 'px' : 'n/a'}${downgraded ? ' (降级)' : ''} · `
        + `堆增长 ${(Math.max(0, Math.max(peak.v, heapAfter) - heapBaseline) / 1048576).toFixed(2)} MB · `
        + `进程 RSS ${rssNow ? (rssNow.bytes / 1048576).toFixed(1) + ' MB' : 'n/a'} · `
        + `rAF 最大 ${probe.maxGap.toFixed(1)} ms`);
    }
    return rows;
  }

  const cycles = [];
  for (let ci = 0; ci < CYCLES; ci++) {
    const t = Date.now(), rows = await runCycle(ci);
    cycles.push({
      cycle: ci + 1, wallMs: Date.now() - t,
      succeeded: rows.filter(r => r.ok).length,
      heapAfterBytes: await heapUsed(cdp),
      browserRssAfterBytes: (chromiumTreeRss() || {}).bytes || null,
      maxRafGapMs: Math.max(...rows.map(r => r.rafMaxGapMs)),
      scenarios: rows,
    });
  }
  sampling = false;
  await sampler;
  const rows = cycles[cycles.length - 1].scenarios;
  const okRows = rows.filter(r => r.ok);
  const allRows = cycles.flatMap(c => c.scenarios);
  const heapTrend = trend(cycles.map(c => c.heapAfterBytes));
  const rssTrend = trend(cycles.map(c => c.browserRssAfterBytes || 0));

  const report = {
    note: '真实 Chromium（headless）file:// 打开 web/index.html，通过 DOM 点击「导出动画」测得；'
      + '含 Canvas 逐帧真实绘制、Blob Worker 构造与线程通信，区别于 Node Worker sandbox 的纯编码链路基准。'
      + '耗时随机器负载波动，以本 json 最新一次结果为准；JSHeapUsedSize 为页面 JS 堆，'
      + 'browserRssBytes / peakBrowserRssBytes 为浏览器进程树真实 RSS 合计（ps 采样，120 ms 间隔），'
      + '后者是采样峰值而非逐时刻真峰值。',
    generatedAt: new Date().toISOString(),
    browser: {name: 'chromium', headless: true,
      executablePath: process.env.CHROME_PATH || '/usr/local/bin/chromium'},
    loadMs, status, workerEnabled, cyclesRun: CYCLES,
    externalNetworkRequests: externalRequests,
    zeroExternalRequests: externalRequests.length === 0,
    pageErrors,
    heapBaselineBytes: heapBaseline,
    rssBaseline: rssBaseline,
    peakBrowserRssBytes: peakRss,
    peakBrowserRssProcesses: peakRssProcesses,
    peakRssGrowthBytes: Math.max(0, peakRss - (rssBaseline ? rssBaseline.bytes : peakRss)),
    scenarios: rows,
    stability: {
      cycles, totalExports: allRows.length,
      allSucceeded: allRows.every(r => r.ok),
      maxRafGapMs: Math.max(...allRows.map(r => r.rafMaxGapMs)),
      heapTrend, rssTrend,
      noConfidentMemoryGrowth: !heapTrend.confident && !rssTrend.confident,
      note: '多轮压测为连续在同一页面重复全套导出；趋势判定沿用项目既有口径（R² ≥ 0.5 且斜率显著为正）。'
        + '这是分钟级连续压测，不等价于 8 小时长时实测。',
    },
    summary: {
      scenarios: rows.length, succeeded: okRows.length,
      fastest: okRows.length ? okRows.reduce((a, b) => a.wallMs < b.wallMs ? a : b).name : null,
      slowest: okRows.length ? okRows.reduce((a, b) => a.wallMs > b.wallMs ? a : b).name : null,
      maxRafGapMs: okRows.length ? Math.max(...okRows.map(r => r.rafMaxGapMs)) : null,
      maxHeapGrowthBytes: okRows.length ? Math.max(...okRows.map(r => r.heapGrowthBytes)) : null,
      downgradedScenarios: rows.filter(r => r.downgraded).map(r => r.name),
      allFullSize: rows.every(r => r.downgraded === false),
    },
    conclusions: [
      'file:// 双击可用与零网络请求在此真实浏览器环境下得到验证（若 Worker 未启用则为降级路径）',
      'rAF 最大间隔反映导出期间主线程是否被编码阻塞；流式会话把编码放在 Worker 内',
      '1024px 各场景与 512px 对照给出分辨率对真实端耗时的实际影响',
      '浏览器进程树真实 RSS 峰值与多轮趋势补齐「峰值 RSS / 更长时压测」挂账',
    ],
  };
  fs.writeFileSync(OUT, JSON.stringify(report, null, 2), 'utf8');
  console.log(`已生成 ${OUT}（${CYCLES} 轮 / ${allRows.length} 次导出，${okRows.length}/${rows.length} 场景成功，`
    + `零外部请求=${report.zeroExternalRequests}，Worker=${workerEnabled}）`);
  console.log(`  进程 RSS 基线 ${(rssBaseline ? rssBaseline.bytes / 1048576 : 0).toFixed(1)} MB → `
    + `峰值 ${(peakRss / 1048576).toFixed(1)} MB（${peakRssProcesses} 进程）；`
    + `堆趋势 ${JSON.stringify(heapTrend)} / RSS 趋势 ${JSON.stringify(rssTrend)}`);
  await browser.close();
  if (!report.zeroExternalRequests || pageErrors.length
    || !report.stability.allSucceeded || !report.summary.allFullSize) process.exitCode = 1;
})().catch(e => { console.error('浏览器基准失败:', e); process.exit(1); });
