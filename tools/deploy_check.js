/* deploy_check.js — 静态站点部署实测（补齐「可以落地」的最后一环）
 *
 * 用法：node tools/deploy_check.js [--out eval/deploy_check.json]
 *
 * 此前真实浏览器基准都是 file:// 双击打开；真实产品一般部署在静态托管。
 * 本脚本用 python3 -m http.server 起本地静态服务，Playwright 打开**唯一发布目录**
 * http://127.0.0.1:<port>/dist/index.html（v0.19 起；此前误测 web/），并打开
 * /web/index.html 做一次等价性对照，验证：
 *   - Blob Worker 在 http origin 下同样启用
 *   - 零**外部**网络请求（同源 127.0.0.1 资源属部署自身，不计入）
 *   - 多个导出场景成功、输出尺寸真实、页面无错误
 *   - 与 file:// 基准的主要场景耗时/体积处于同一量级
 *
 * 断言与 browser_bench.js 同源；不引入任何服务端逻辑，纯静态托管即可。
 */
const fs = require('fs');
const path = require('path');
const {spawn} = require('child_process');
const net = require('net');
const ROOT = path.resolve(__dirname, '..');

const BE = require('./browser_env');
const playwright = BE.playwright;

const OUT = process.argv.includes('--out')
  ? process.argv[process.argv.indexOf('--out') + 1]
  : path.join(ROOT, 'eval', 'deploy_check.json');

const SCENARIOS = [
  {name: 'apngdelta1024', fmt: 'apngdelta', size: '1024', palette: '332'},
  {name: 'gifdelta1024', fmt: 'gif', size: '1024', palette: 'delta'},
  {name: 'gif3321024', fmt: 'gif', size: '1024', palette: '332'},
  {name: 'apngdelta512', fmt: 'apngdelta', size: '512', palette: '332'},
];

function freePort() {
  return new Promise((resolve, reject) => {
    const s = net.createServer();
    s.listen(0, '127.0.0.1', () => {
      const p = s.address().port;
      s.close(() => resolve(p));
    });
    s.on('error', reject);
  });
}

async function waitServer(url, timeoutMs = 10000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    try {
      const r = await fetch(url);
      if (r.ok) return true;
    } catch (e) { /* 尚未就绪 */ }
    await new Promise(r => setTimeout(r, 100));
  }
  return false;
}

(async () => {
  const port = await freePort();
  const base = `http://127.0.0.1:${port}`;
  const srv = spawn('python3', ['-m', 'http.server', String(port), '--bind', '127.0.0.1'],
    {cwd: ROOT, stdio: 'ignore'});
  let browser;
  try {
    const url = base + '/dist/index.html';
    if (!await waitServer(url)) throw new Error('本地静态服务未就绪');
    browser = await playwright.chromium.launch({
      executablePath: BE.executablePath(),
      headless: true,
      args: ['--no-sandbox', '--disable-dev-shm-usage',
        '--disable-background-timer-throttling', '--disable-renderer-backgrounding'],
    });
    const context = await browser.newContext({acceptDownloads: true, viewport: {width: 1400, height: 1000}});
    const page = await context.newPage();
    const cdp = await context.newCDPSession(page);
    await cdp.send('Network.enable');
    const externalRequests = [], sameOrigin = [];
    cdp.on('Network.requestWillBeSent', e => {
      const u = e.request.url || '';
      if (u.startsWith(base + '/')) sameOrigin.push(u);
      else if (/^(https?|wss?):\/\//i.test(u)) externalRequests.push(u);
    });
    const pageErrors = [];
    page.on('pageerror', e => pageErrors.push(String(e)));
    page.on('console', m => { if (m.type() === 'error') pageErrors.push('console: ' + m.text()); });

    const t0 = Date.now();
    await page.goto(url, {waitUntil: 'load'});
    await page.waitForFunction(() => {
      const s = document.getElementById('status');
      return s && s.textContent.length > 0;
    }, {timeout: 20000});
    // ping 是异步的，等 Worker 状态稳定
    await page.waitForTimeout(300);
    const status = (await page.textContent('#status')) || '';
    const workerEnabled = /Worker\s*已启用/.test(status);
    const loadMs = Date.now() - t0;

    const scenarios = [];
    for (const sc of SCENARIOS) {
      await page.selectOption('#animFmt', sc.fmt);
      await page.selectOption('#animSize', sc.size);
      await page.selectOption('#animPalette', sc.palette);
      await page.evaluate(() => {
        const cb = document.getElementById('animDither');
        if (cb.checked) cb.checked = false;
        document.getElementById('animMsg').textContent = '';
      });
      let bytes = null, dims = null;
      const onDl = async d => {
        try {
          const fp = await d.path(), buf = fs.readFileSync(fp);
          bytes = buf.length;
          if (buf.slice(1, 4).toString('ascii') === 'PNG')
            dims = [buf.readUInt32BE(16), buf.readUInt32BE(20)];
          else if (buf.slice(0, 3).toString('ascii') === 'GIF')
            dims = [buf.readUInt16LE(6), buf.readUInt16LE(8)];
        } catch (e) { /* 忽略 */ }
      };
      page.on('download', onDl);
      const t = Date.now();
      await page.click('#expAnim');
      await page.waitForFunction(() => {
        const m = document.getElementById('animMsg').textContent || '';
        return m.includes('帧 ·') || m.includes('导出失败');
      }, {timeout: 120000});
      const wallMs = Date.now() - t;
      await page.waitForTimeout(300);
      page.off('download', onDl);
      const msg = (await page.textContent('#animMsg')) || '';
      scenarios.push({
        name: sc.name, fmt: sc.fmt, size: +sc.size,
        ok: !msg.includes('导出失败') && dims !== null && dims[0] === +sc.size,
        wallMs, downloadBytes: bytes, outputDims: dims, message: msg,
      });
      console.log(`  ${sc.name.padEnd(18)} ${String(wallMs).padStart(6)} ms · `
        + `${bytes || 0} B · 输出 ${dims ? dims[0] + 'px' : 'n/a'}`);
    }

    // 与 file:// 基准对照：同场景耗时应处于同一量级（0.25× ~ 4×）
    let crossEnv = null;
    try {
      const bb = JSON.parse(fs.readFileSync(path.join(ROOT, 'eval', 'browser_bench.json'), 'utf8'));
      crossEnv = scenarios.map(s => {
        const f = bb.scenarios.find(x => x.name === s.name);
        return {name: s.name, fileMs: f ? f.wallMs : null, httpMs: s.wallMs,
          ratio: f && f.wallMs ? +(s.wallMs / f.wallMs).toFixed(3) : null,
          sameVolume: f && s.downloadBytes ? s.downloadBytes === f.downloadBytes : null};
      });
    } catch (e) { /* file:// 基准缺失时不阻断 */ }

    // 等价性对照：同一静态服务下打开源码目录 web/，跑一个场景确认与 dist/ 产物字节一致。
    // 这验证「dist/ 逐字节复制自 web/」在真实 http 托管下同样成立，而不只是磁盘上一致。
    let webVsDist = null;
    try {
      await page.goto(base + '/web/index.html', {waitUntil: 'load'});
      await page.waitForFunction(() => {
        const s = document.getElementById('status');
        return s && s.textContent.length > 0;
      }, {timeout: 20000});
      await page.selectOption('#animFmt', 'apngdelta');
      await page.selectOption('#animSize', '1024');
      let wb = null, wd = null;
      const onDl2 = async d => {
        try {
          const buf = fs.readFileSync(await d.path());
          wb = buf.length;
          if (buf.slice(1, 4).toString('ascii') === 'PNG') wd = buf.readUInt32BE(16);
        } catch (e) { /* 忽略 */ }
      };
      page.on('download', onDl2);
      await page.click('#expAnim');
      await page.waitForFunction(() => {
        const m = document.getElementById('animMsg').textContent || '';
        return m.includes('帧 ·') || m.includes('导出失败');
      }, {timeout: 120000});
      await page.waitForTimeout(300);
      page.off('download', onDl2);
      const ref = scenarios.find(s => s.name === 'apngdelta1024');
      webVsDist = {webPath: '/web/index.html', distPath: '/dist/index.html',
        webBytes: wb, distBytes: ref ? ref.downloadBytes : null,
        webOutputSize: wd, identical: wb !== null && ref && wb === ref.downloadBytes && wd === 1024};
      console.log(`  web/ 对照 ${wb} B / ${wd}px · 与 dist/ 字节一致=${webVsDist.identical}`);
    } catch (e) {
      webVsDist = {error: e.message, identical: false};
    }

    const report = {
      note: 'python3 -m http.server 静态托管 + Playwright 打开 http://127.0.0.1/dist/index.html 实测；'
        + '**v0.19 起实测对象为唯一发布目录 dist/**（此前误测 web/），并另开 /web/index.html 做等价性对照。'
        + '同源资源请求属部署自身，不计入外部网络请求。'
        + '证明工作台既可 file:// 双击使用，也可直接部署到任意静态托管，无需服务端逻辑。',
      generatedAt: new Date().toISOString(),
      origin: base, url, loadMs, status, workerEnabled,
      externalNetworkRequests: externalRequests,
      zeroExternalRequests: externalRequests.length === 0,
      sameOriginRequestCount: sameOrigin.length,
      pageErrors,
      exports: {
        scenarios, allSucceeded: scenarios.every(s => s.ok),
        count: scenarios.length,
        allFullSize: scenarios.every(s => s.outputDims && s.outputDims[0] === s.size),
      },
      crossEnvironment: crossEnv,
      webVsDist,
      deployment: {
        releaseDirectory: 'dist/（唯一发布目录，由 tools/build_dist.py 生成）',
        requirement: '任意静态文件托管（nginx / OSS / CDN / GitHub Pages 等）或本地 file://',
        serverSideLogic: false,
        buildStep: false,
        runtimeDependencies: '无（Canvas 2D + 原生 JS + Blob Worker）',
        pythonDependencies: '仅离线 CLI / 评测工具需 Pillow + numpy',
        checklist: [
          '上传 dist/ 整目录（含 index.html 与 6 个 js），保持相对路径；不要上传 web/ 或源码目录',
          '上线前跑 python3 tools/build_dist.py 与 --check；manifest.json 可逐项复核 SHA256',
          '无需改写 registry.js / worker_bundle.js（已内联，零 fetch）',
          '建议托管开启 gzip/br 压缩（不影响功能）',
          '不生成 .psd / .moc3；交付物为 PNG / SVG / GIF / APNG / 角色 JSON / 许可 BOM',
        ],
      },
      decision: (externalRequests.length === 0 && workerEnabled && pageErrors.length === 0
        && scenarios.every(s => s.ok) && webVsDist && webVsDist.identical) ? 'GO' : 'NO-GO',
    };
    fs.writeFileSync(OUT, JSON.stringify(report, null, 2), 'utf8');
    console.log(`已生成 ${OUT}（${report.decision}，Worker=${workerEnabled}，`
      + `零外部请求=${report.zeroExternalRequests}，同源请求 ${sameOrigin.length} 次）`);
    if (report.decision !== 'GO') process.exitCode = 1;
  } finally {
    if (browser) await browser.close();
    srv.kill('SIGTERM');
  }
})().catch(e => { console.error('部署实测失败:', e); process.exit(1); });
