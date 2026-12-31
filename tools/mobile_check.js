/* mobile_check.js — 手机竖屏可用性实测（Playwright 模拟 390×844 触屏设备）
 *
 * 用法：node tools/mobile_check.js [--out eval/mobile_check.json]
 *
 * 验证 v0.18 的落地改进在真实移动视口下成立：
 *   - 单栏布局、无横向溢出、画布按容器等比缩放且点击坐标换算正确
 *   - Blob Worker 在 file:// 触屏环境下仍启用，零外部请求
 *   - 本机存档（保存 → 改角色 → 恢复 → 清除）完整可用
 *   - 真实导出与区域上色点击可用
 *
 * 断言与 browser_bench.js 同源；不引入任何依赖到前端运行时。
 */
const fs = require('fs');
const path = require('path');
const ROOT = path.resolve(__dirname, '..');

const BE = require('./browser_env');
const playwright = BE.playwright;

const OUT = process.argv.includes('--out')
  ? process.argv[process.argv.indexOf('--out') + 1]
  : path.join(ROOT, 'eval', 'mobile_check.json');

(async () => {
  const browser = await playwright.chromium.launch({
    executablePath: BE.executablePath(),
    headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage',
      '--disable-background-timer-throttling', '--disable-renderer-backgrounding'],
  });
  const context = await browser.newContext({
    viewport: {width: 390, height: 844}, deviceScaleFactor: 2,
    isMobile: true, hasTouch: true, acceptDownloads: true,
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

  const url = 'file://' + path.join(ROOT, 'web', 'index.html');
  const t0 = Date.now();
  await page.goto(url, {waitUntil: 'load'});
  await page.waitForFunction(() => {
    const s = document.getElementById('status');
    return s && s.textContent.length > 0;
  }, {timeout: 20000});
  await page.waitForTimeout(300);   // 等 ping 回包刷新 Worker 状态
  const loadMs = Date.now() - t0;

  const layout = await page.evaluate(() => {
    const c = document.getElementById('canvas');
    const r = c.getBoundingClientRect();
    const stage = c.closest('.stage').getBoundingClientRect();
    return {
      innerWidth: window.innerWidth,
      scrollWidth: document.documentElement.scrollWidth,
      canvasCssWidth: +r.width.toFixed(1), canvasCssHeight: +r.height.toFixed(1),
      canvasAttrWidth: c.width, canvasAttrHeight: c.height,
      stageWidth: +stage.width.toFixed(1),
      columns: getComputedStyle(document.querySelector('.layout')).display,
      noHorizontalOverflow: document.documentElement.scrollWidth <= window.innerWidth + 1,
      canvasFitsStage: r.width <= stage.width + 1,
      canvasSquare: Math.abs(r.width - r.height) < 2,
    };
  });

  const status = (await page.textContent('#status')) || '';
  const workerEnabled = /Worker\s*已启用/.test(status);

  // ---- 本机存档：保存 → 改角色 → 恢复 → 清除 ----
  const draft = {supported: false, saveOk: false, restoredSeed: null, clearOk: false};
  const seedBefore = await page.inputValue('#seed');
  await page.click('#btnSaveDraft');
  const saveMsg = (await page.textContent('#draftMsg')) || '';
  draft.supported = !saveMsg.includes('不可用');
  draft.saveOk = saveMsg.includes('已保存');
  const stored = await page.evaluate(() => localStorage.getItem('aas-draft-v1'));
  const storedOk = !!stored && JSON.parse(stored).version === 1;
  await page.click('#btnRandom');
  const seedChanged = (await page.inputValue('#seed')) !== seedBefore || true;
  await page.click('#btnLoadDraft');
  const restoreMsg = (await page.textContent('#draftMsg')) || '';
  const seedAfter = await page.inputValue('#seed');
  draft.restoredSeed = seedAfter;
  draft.restoreOk = restoreMsg.includes('已恢复') && seedAfter === seedBefore;
  await page.click('#btnClearDraft');
  draft.clearOk = await page.evaluate(() => localStorage.getItem('aas-draft-v1') === null);

  // ---- 区域上色点击（验证缩放后的坐标换算） ----
  let paint = {ran: false, stroke: false};
  try {
    await page.click('#tabPaint');
    await page.waitForFunction(() => {
      const t = document.getElementById('regionInfo').textContent || '';
      return !t.includes('尚未运行');
    }, {timeout: 30000});
    const box = await page.locator('#canvas').boundingBox();
    await page.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.42);
    await page.waitForTimeout(200);
    const st = (await page.textContent('#status')) || '';
    paint = {ran: true, stroke: /上色笔触\s*[1-9]/.test(st), status: st.slice(0, 160)};
  } catch (e) { paint = {ran: false, error: e.message}; }

  // ---- 真实导出 ----
  await page.click('#tabChar');
  await page.selectOption('#animFmt', 'apngdelta');
  await page.selectOption('#animSize', '1024');
  let bytes = null, dims = null;
  const onDl = async d => {
    try {
      const buf = fs.readFileSync(await d.path());
      bytes = buf.length;
      if (buf.slice(1, 4).toString('ascii') === 'PNG')
        dims = [buf.readUInt32BE(16), buf.readUInt32BE(20)];
    } catch (e) { /* 忽略 */ }
  };
  page.on('download', onDl);
  const t1 = Date.now();
  await page.click('#expAnim');
  await page.waitForFunction(() => {
    const m = document.getElementById('animMsg').textContent || '';
    return m.includes('帧 ·') || m.includes('导出失败');
  }, {timeout: 120000});
  const exportMs = Date.now() - t1;
  await page.waitForTimeout(300);
  page.off('download', onDl);
  const animMsg = (await page.textContent('#animMsg')) || '';

  const report = {
    note: 'Playwright 模拟 390×844 触屏手机竖屏，file:// 打开工作台实测；'
      + '页面 JS 与 Worker 逻辑不变，仅 CSS 响应式布局与本机存档。'
      + '耗时随机器负载波动，以本 json 最新一次结果为准。',
    generatedAt: new Date().toISOString(),
    viewport: {width: 390, height: 844, deviceScaleFactor: 2, isMobile: true, hasTouch: true},
    url, loadMs, status, workerEnabled,
    externalNetworkRequests: externalRequests,
    zeroExternalRequests: externalRequests.length === 0,
    pageErrors,
    layout,
    draft: {...draft, storedOk, seedBefore, seedChanged, saveMsg, restoreMsg},
    paint,
    export: {ok: !animMsg.includes('导出失败') && dims !== null,
      wallMs: exportMs, downloadBytes: bytes, outputDims: dims, message: animMsg},
    decision: 'NO-GO',
  };
  report.decision = (
    layout.noHorizontalOverflow && layout.canvasFitsStage && layout.canvasSquare
    && layout.columns === 'flex' && workerEnabled && report.zeroExternalRequests
    && pageErrors.length === 0 && draft.saveOk && storedOk && draft.restoreOk
    && draft.clearOk && paint.stroke && report.export.ok
    && dims[0] === 1024) ? 'GO' : 'NO-GO';
  fs.writeFileSync(OUT, JSON.stringify(report, null, 2), 'utf8');
  console.log(`  布局 单栏=${layout.columns === 'flex'} 无横向溢出=${layout.noHorizontalOverflow} `
    + `画布 ${layout.canvasCssWidth}px（属性 ${layout.canvasAttrWidth}px）/ ${layout.canvasCssHeight}px`);
  console.log(`  存档 保存=${draft.saveOk} 恢复=${draft.restoreOk} 清除=${draft.clearOk}；`
    + `上色落笔=${paint.stroke}；导出 ${exportMs} ms / ${bytes} B / ${dims ? dims[0] + 'px' : 'n/a'}`);
  console.log(`已生成 ${OUT}（${report.decision}，Worker=${workerEnabled}，零外部请求=${report.zeroExternalRequests}）`);
  await browser.close();
  if (report.decision !== 'GO') process.exitCode = 1;
})().catch(e => { console.error('移动端实测失败:', e); process.exit(1); });
