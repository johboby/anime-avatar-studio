/* fallback_check.js — Worker 不可用时的降级路径真实浏览器实测
 *
 * 用法：node tools/fallback_check.js [--out eval/fallback_check.json]
 *
 * 此前所有真实端实测都是「Worker 已启用」，降级路径（主线程一次性编码 +
 * 512px 回退 + 建议位主线程降级）从未在真实浏览器里跑过。本脚本在页面
 * 加载前屏蔽 window.Worker，模拟老浏览器 / CSP 限制 / 隐私模式下的真实用户环境。
 *
 * 断言：
 *   - 状态栏诚实显示「Worker 未启用（主线程降级）」
 *   - 选 1024px 导出时实际输出 512px，提示含「降级回退」
 *   - 导出产物文件头有效（PNG/GIF），页面无错误、零外部请求
 *   - 区域上色与建议位主线程降级仍可用（主流程不被降级打断）
 */
const fs = require('fs');
const path = require('path');
const ROOT = path.resolve(__dirname, '..');

const BE = require('./browser_env');
const playwright = BE.playwright;

const OUT = process.argv.includes('--out')
  ? process.argv[process.argv.indexOf('--out') + 1]
  : path.join(ROOT, 'eval', 'fallback_check.json');

const EXPORTS = [
  {name: 'apng_1024', fmt: 'apng', size: '1024', palette: '332', ext: 'apng'},
  {name: 'gif_delta_1024', fmt: 'gif', size: '1024', palette: 'delta', ext: 'gif'},
  {name: 'gif_median_1024', fmt: 'gif', size: '1024', palette: 'median', ext: 'gif'},
];

function parseDims(buf) {
  if (buf.length > 24 && buf.slice(1, 4).toString('ascii') === 'PNG')
    return [buf.readUInt32BE(16), buf.readUInt32BE(20), 'apng'];
  if (buf.length > 10 && buf.slice(0, 3).toString('ascii') === 'GIF')
    return [buf.readUInt16LE(6), buf.readUInt16LE(8), 'gif'];
  return null;
}

(async () => {
  const browser = await playwright.chromium.launch({
    executablePath: BE.executablePath(),
    headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage',
      '--disable-background-timer-throttling', '--disable-renderer-backgrounding'],
  });
  const context = await browser.newContext({acceptDownloads: true, viewport: {width: 1400, height: 1000}});
  // 关键：在任何页面脚本执行前屏蔽 Worker 构造器
  await context.addInitScript(() => {
    Object.defineProperty(window, 'Worker', {value: undefined, configurable: true});
  });
  const page = await context.newPage();
  const cdp = await context.newCDPSession(page);
  await cdp.send('Network.enable');
  const externalRequests = [];
  cdp.on('Network.requestWillBeSent', e => {
    const u = e.request.url || '';
    if (/^(https?|wss?):\/\//i.test(u)) externalRequests.push(u);
  });
  const pageErrors = [];
  page.on('pageerror', e => pageErrors.push(String(e)));
  page.on('console', m => { if (m.type() === 'error') pageErrors.push('console: ' + m.text()); });

  const url = 'file://' + path.join(ROOT, 'dist', 'index.html');
  const t0 = Date.now();
  await page.goto(url, {waitUntil: 'load'});
  await page.waitForFunction(() => {
    const s = document.getElementById('status');
    return s && s.textContent.length > 0;
  }, {timeout: 20000});
  await page.waitForTimeout(300);
  const loadMs = Date.now() - t0;
  const status = (await page.textContent('#status')) || '';
  const workerDisabled = /Worker\s*未启用（主线程降级）/.test(status);
  const workerCtorUndefined = await page.evaluate(() => typeof Worker === 'undefined');

  const exports = [];
  for (const sc of EXPORTS) {
    await page.selectOption('#animFmt', sc.fmt);
    await page.selectOption('#animSize', sc.size);
    await page.selectOption('#animPalette', sc.palette);
    await page.evaluate(() => {
      const cb = document.getElementById('animDither');
      if (cb.checked) cb.checked = false;
      document.getElementById('animMsg').textContent = '';
    });
    let bytes = null, dims = null, ext = null;
    const onDl = async d => {
      try {
        const buf = fs.readFileSync(await d.path());
        bytes = buf.length;
        dims = parseDims(buf);
        ext = dims ? dims[2] : null;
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
    exports.push({
      name: sc.name, ok: !msg.includes('导出失败') && dims !== null && ext === sc.ext,
      wallMs, downloadBytes: bytes,
      outputDims: dims ? dims.slice(0, 2) : null, format: ext,
      downgradedTo512: dims !== null && dims[0] === 512,
      messageHasDowngradeTag: msg.includes('降级回退'),
      noStreamClaim: !/流式|Worker|局部帧/.test(msg),
      message: msg,
    });
    console.log(`  ${sc.name.padEnd(18)} ${String(wallMs).padStart(6)} ms · ${bytes} B · `
      + `输出 ${dims ? dims[0] + 'px' : 'n/a'} · 降级标记=${msg.includes('降级回退')}`);
  }

  // 主流程在降级下仍可用：区域上色 + 建议位主线程降级
  let paint = {ran: false, stroke: false, localSuggestion: false};
  try {
    await page.click('#tabPaint');
    await page.waitForFunction(() => {
      const t = document.getElementById('regionInfo').textContent || '';
      return !t.includes('尚未运行');
    }, {timeout: 30000});
    const box = await page.locator('#canvas').boundingBox();
    await page.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.42);
    await page.waitForTimeout(200);
    await page.click('#btnSuggest');
    await page.waitForTimeout(300);
    const st = (await page.textContent('#status')) || '';
    const si = (await page.textContent('#suggestInfo')) || '';
    paint = {ran: true, stroke: /上色笔触\s*[1-9]/.test(st),
      localSuggestion: /建议来源\s*主线程/.test(st), suggestInfo: si.slice(0, 120),
      status: st.slice(0, 220)};
  } catch (e) { paint = {ran: false, error: e.message}; }

  const report = {
    note: 'Playwright 在页面脚本执行前屏蔽 window.Worker，模拟 Worker 不可用的真实用户环境；'
      + '页面为唯一发布目录 dist/index.html（file://）。'
      + '降级路径 = 主线程一次性编码 + 自动回退 512px + 建议位主线程降级。'
      + '耗时随机器负载波动，以本 json 最新一次结果为准。',
    generatedAt: new Date().toISOString(),
    url, loadMs, status, workerDisabled, workerCtorUndefined,
    externalNetworkRequests: externalRequests,
    zeroExternalRequests: externalRequests.length === 0,
    pageErrors,
    exports,
    paint,
    decision: 'NO-GO',
  };
  report.decision = (workerDisabled && workerCtorUndefined && report.zeroExternalRequests
    && pageErrors.length === 0
    && exports.every(e => e.ok && e.downgradedTo512 && e.messageHasDowngradeTag
      && e.noStreamClaim)
    && paint.stroke && paint.localSuggestion) ? 'GO' : 'NO-GO';
  fs.writeFileSync(OUT, JSON.stringify(report, null, 2), 'utf8');
  console.log(`  降级状态=${workerDisabled} · 上色落笔=${paint.stroke} · 主线程建议=${paint.localSuggestion}`);
  console.log(`已生成 ${OUT}（${report.decision}，零外部请求=${report.zeroExternalRequests}）`);
  await browser.close();
  if (report.decision !== 'GO') process.exitCode = 1;
})().catch(e => { console.error('降级实测失败:', e); process.exit(1); });
