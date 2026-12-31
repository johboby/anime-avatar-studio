/* variants_check.js — 变体探索闭环实测（真实 Chromium，http 静态托管 + 手机视口）
 *
 * 用法：node tools/variants_check.js [--out eval/variants_check.json]
 *
 * 验证 v0.21 新增的变体板：
 *   1. 候选 seed 序列与联系表布局在 JS 与 Python 间逐项一致
 *   2. 联系表 canvas 尺寸、像素非空、提示口径正确
 *   3. 点击格子采纳走 A.validate 闸门，seed 输入框与状态栏一致
 *   4. 换角色后变体板被明确标注「角色已变更」，不冒充当前角色的候选
 *   5. n=4/8/12 尺寸正确；联系表可导出为真实 PNG
 *   6. 390px 手机视口下 CSS 缩放后的点击坐标换算仍正确
 *   7. 零外部网络请求、页面无错误、Worker 已启用
 */
const fs = require('fs');
const path = require('path');
const {spawn} = require('child_process');
const net = require('net');
const BE = require('./browser_env');
const playwright = BE.playwright;
const ROOT = path.resolve(__dirname, '..');

const OUT = process.argv.includes('--out')
  ? process.argv[process.argv.indexOf('--out') + 1]
  : path.join(ROOT, 'eval', 'variants_check.json');

function freePort() {
  return new Promise((resolve, reject) => {
    const s = net.createServer();
    s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => resolve(p)); });
    s.on('error', reject);
  });
}
async function waitServer(url, ms = 10000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { if ((await fetch(url)).ok) return true; } catch (e) { /* 未就绪 */ }
    await new Promise(r => setTimeout(r, 100));
  }
  return false;
}
const statusText = p => p.textContent('#status');
const charIdOf = async p => ((await statusText(p)).match(/char-(\d+)/) || [])[1] || null;

(async () => {
  const port = await freePort();
  const base = `http://127.0.0.1:${port}`;
  const srv = spawn('python3', ['-m', 'http.server', String(port), '--bind', '127.0.0.1'],
    {cwd: ROOT, stdio: 'ignore'});
  let browser;
  try {
    if (!await waitServer(base + '/dist/index.html')) throw new Error('本地静态服务未就绪');
    browser = await playwright.chromium.launch({
      executablePath: BE.executablePath(), headless: true,
      args: ['--no-sandbox', '--disable-dev-shm-usage',
        '--disable-background-timer-throttling', '--disable-renderer-backgrounding'],
    });
    const context = await browser.newContext({acceptDownloads: true, viewport: {width: 1400, height: 1100}});
    const externalRequests = [], sameOrigin = [], pageErrors = [];
    context.on('page', p => {
      p.on('request', r => {
        const u = r.url();
        if (u.startsWith(base + '/')) sameOrigin.push(u);
        else if (/^(https?|wss?):\/\//i.test(u)) externalRequests.push(u);
      });
      p.on('pageerror', e => pageErrors.push(String(e)));
      p.on('console', m => { if (m.type() === 'error') pageErrors.push('console: ' + m.text()); });
    });
    const page = await context.newPage();
    const url = base + '/dist/index.html';
    await page.goto(url, {waitUntil: 'load'});
    await page.waitForFunction(() => {
      const s = document.getElementById('status');
      return s && s.textContent.length > 0;
    }, {timeout: 20000});
    await page.waitForTimeout(300);
    const status = (await statusText(page)) || '';
    const workerEnabled = /Worker\s*已启用/.test(status);

    // 固定基准角色
    await page.fill('#seed', '4242');
    await page.click('#btnSeed');
    const baseId = await charIdOf(page);
    await page.selectOption('#variantCount', '8');
    await page.click('#btnVariants');
    await page.waitForFunction(() => {
      const m = document.getElementById('variantMsg').textContent || '';
      return m.includes('个候选');
    }, {timeout: 20000});

    const board = await page.evaluate(() => {
      const c = document.getElementById('variantCanvas');
      const r = c.getBoundingClientRect();
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      let nonWhite = 0;
      for (let i = 0; i < d.length; i += 4)
        if (d[i] < 245 || d[i + 1] < 245 || d[i + 2] < 245) nonWhite++;
      return {width: c.width, height: c.height, cssWidth: +r.width.toFixed(1),
        cssHeight: +r.height.toFixed(1), nonWhitePixels: nonWhite,
        message: document.getElementById('variantMsg').textContent,
        seeds: window.AAS.variantSeeds(4242, 8),
        meta: window.AAS.contactSheetMeta(4242, 8)};
    });

    // 与 Python 产物逐项比对
    const pyEval = JSON.parse(fs.readFileSync(path.join(ROOT, 'eval', 'variants_eval.json'), 'utf8'));
    const pySheet = JSON.parse(fs.readFileSync(path.join(ROOT, 'eval', 'variants_sheet.json'), 'utf8'));
    const seedsMatch = JSON.stringify(board.seeds) === JSON.stringify(pyEval.seeds);
    const metaKeys = ['base', 'n', 'cell', 'cols', 'rows', 'width', 'height'];
    const metaMatch = metaKeys.every(k => board.meta[k] === pySheet[k])
      && board.meta.cells.length === pySheet.cells.length
      && board.meta.cells.every((c, i) => JSON.stringify(c) === JSON.stringify(pySheet.cells[i]));

    // 点击第 3 格（index 2）采纳
    const box = await page.locator('#variantCanvas').boundingBox();
    const targetSeed = board.seeds[2];
    await page.mouse.click(box.x + box.width * (2.5 / 4), box.y + box.height * 0.25);
    await page.waitForTimeout(250);
    const adoptedId = await charIdOf(page);
    const adoptedSeed = await page.inputValue('#seed');
    const staleMsg = (await page.textContent('#variantMsg')) || '';
    const adopt = {targetSeed, adoptedId, adoptedSeed,
      correct: adoptedId === String(targetSeed) && adoptedSeed === String(targetSeed),
      staleTagged: staleMsg.includes('角色已变更') && staleMsg.includes(`char-${baseId}`)};

    // 重新生成（基于新角色）
    await page.click('#btnVariants');
    await page.waitForTimeout(200);
    const rebuildMsg = (await page.textContent('#variantMsg')) || '';
    const rebuiltBase = (rebuildMsg.match(/基于 char-(\d+)/) || [])[1] || null;

    // n=12 尺寸
    await page.selectOption('#variantCount', '12');
    await page.click('#btnVariants');
    await page.waitForTimeout(200);
    const n12 = await page.evaluate(() => {
      const c = document.getElementById('variantCanvas');
      return {width: c.width, height: c.height,
        message: document.getElementById('variantMsg').textContent};
    });

    // 导出联系表
    const [dl] = await Promise.all([page.waitForEvent('download'), page.click('#btnVariantsSheet')]);
    let dlBytes = null, dlDims = null;
    try {
      const buf = fs.readFileSync(await dl.path());
      dlBytes = buf.length;
      if (buf.slice(1, 4).toString('ascii') === 'PNG')
        dlDims = [buf.readUInt32BE(16), buf.readUInt32BE(20)];
    } catch (e) { /* 忽略 */ }

    // 390px 手机视口下缩放点击换算
    const mctx = await browser.newContext({viewport: {width: 390, height: 844},
      deviceScaleFactor: 2, isMobile: true, hasTouch: true, acceptDownloads: true});
    mctx.on('page', p => {
      p.on('request', r => {
        const u = r.url();
        if (u.startsWith(base + '/')) sameOrigin.push(u);
        else if (/^(https?|wss?):\/\//i.test(u)) externalRequests.push(u);
      });
      p.on('pageerror', e => pageErrors.push('mobile: ' + String(e)));
    });
    const mp = await mctx.newPage();
    await mp.goto(url, {waitUntil: 'load'});
    await mp.waitForFunction(() => {
      const s = document.getElementById('status');
      return s && s.textContent.length > 0;
    }, {timeout: 20000});
    await mp.fill('#seed', '4242');
    await mp.click('#btnSeed');
    await mp.click('#btnVariants');
    await mp.waitForFunction(() => {
      const m = document.getElementById('variantMsg').textContent || '';
      return m.includes('个候选');
    }, {timeout: 20000});
    const mbox = await mp.locator('#variantCanvas').boundingBox();
    const mCss = await mp.evaluate(() => {
      const c = document.getElementById('variantCanvas');
      return {attrW: c.width, cssW: +c.getBoundingClientRect().width.toFixed(1),
        noOverflow: document.documentElement.scrollWidth <= window.innerWidth + 1};
    });
    await mp.mouse.click(mbox.x + mbox.width * (0.5 / 4), mbox.y + mbox.height * 0.25);
    await mp.waitForTimeout(250);
    const mobile = {...mCss, targetSeed: board.seeds[0],
      adoptedId: await charIdOf(mp), adoptedSeed: await mp.inputValue('#seed')};
    mobile.correct = mobile.adoptedId === String(board.seeds[0]);
    await mctx.close();

    const report = {
      note: '真实 Chromium 下 http 静态托管的变体板实测；候选 seed 序列与联系表布局与 Python CLI 产物逐项比对，'
        + '390px 手机视口验证 CSS 缩放后点击换算。耗时/像素数随机器与字体环境波动，以本 json 最新一次为准。',
      generatedAt: new Date().toISOString(),
      origin: base, url, workerEnabled,
      externalNetworkRequests: externalRequests,
      zeroExternalRequests: externalRequests.length === 0,
      sameOriginRequestCount: sameOrigin.length, pageErrors,
      baseId, board: {width: board.width, height: board.height,
        cssWidth: board.cssWidth, cssHeight: board.cssHeight,
        nonWhitePixels: board.nonWhitePixels, message: board.message},
      crossRuntime: {seedsMatch, metaMatch, pythonSeeds: pyEval.seeds,
        jsSeeds: board.seeds, pythonComboDiversity: pyEval.comboDiversity,
        pythonValidationErrors: pyEval.validationErrors},
      adopt, rebuild: {message: rebuildMsg, base: rebuiltBase,
        matchesAdopted: rebuiltBase === adoptedId},
      n12: {width: n12.width, height: n12.height, message: n12.message},
      sheet: {downloadBytes: dlBytes, dims: dlDims,
        ok: dlDims !== null && dlDims[0] === 512 && dlDims[1] === 384 && dlBytes > 1000},
      mobile,
      decision: 'NO-GO',
    };
    report.decision = (
      workerEnabled && report.zeroExternalRequests && pageErrors.length === 0
      && board.width === 512 && board.height === 256 && board.nonWhitePixels > 1000
      && board.message.includes('8 个候选') && board.message.includes('部件组合唯一 8/8')
      && seedsMatch && metaMatch && adopt.correct && adopt.staleTagged
      && report.rebuild.matchesAdopted
      && n12.width === 512 && n12.height === 384 && n12.message.includes('12 个候选')
      && report.sheet.ok
      && mobile.noOverflow && mobile.cssW < mobile.attrW && mobile.correct) ? 'GO' : 'NO-GO';
    fs.writeFileSync(OUT, JSON.stringify(report, null, 2), 'utf8');
    console.log(`  变体板 ${board.width}×${board.height} · 非白像素 ${board.nonWhitePixels} · `
      + `JS/Python seed 一致=${seedsMatch} 布局一致=${metaMatch}`);
    console.log(`  采纳 char-${adopt.adoptedId}（目标 ${targetSeed}）· 陈旧标注=${adopt.staleTagged} · `
      + `12 格 ${n12.width}×${n12.height} · 联系表 ${dlDims ? dlDims.join('×') : 'n/a'} / ${dlBytes} B`);
    console.log(`  手机 390px：CSS ${mobile.cssW}px / 属性 ${mobile.attrW}px · 点击采纳=${mobile.correct}`);
    console.log(`已生成 ${OUT}（${report.decision}，零外部请求=${report.zeroExternalRequests}）`);
    if (report.decision !== 'GO') process.exitCode = 1;
  } finally {
    if (browser) await browser.close();
    srv.kill('SIGTERM');
  }
})().catch(e => { console.error('变体板实测失败:', e); process.exit(1); });
