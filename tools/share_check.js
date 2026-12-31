/* share_check.js — 角色复用闭环实测：导出→导入、hash 链接分享、校验闸门
 *
 * 用法：node tools/share_check.js [--out eval/share_check.json]
 *
 * 此前工作台能导出角色 JSON，却无法把成品再用回来，也没有分享形态。
 * 本脚本在真实浏览器里跑通 v0.20 新增的两条闭环，并验证负例不会弄坏当前状态：
 *   1. 导出角色 JSON → 随机换角色 → 导入导出文件 → seed/结构还原
 *   2. 生成分享链接（URL hash）→ 新标签打开 → 还原同一角色
 *   3. 非法 hash（篡改/乱码）→ 明确拒绝，默认角色仍在
 *   4. 资产库不兼容角色（扩展库部件导入基础库）→ 被 validate 拒绝
 *   5. http 静态托管下分享链接同样可用（同源，零外部请求）
 *
 * 断言：零外部网络请求、页面无错误、Worker 已启用。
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
  : path.join(ROOT, 'eval', 'share_check.json');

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
async function waitServer(url, ms = 10000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { if ((await fetch(url)).ok) return true; } catch (e) { /* 尚未就绪 */ }
    await new Promise(r => setTimeout(r, 100));
  }
  return false;
}
const seedOf = page => page.inputValue('#seed');
const statusText = page => page.textContent('#status');
const charIdOf = async page => ((await statusText(page)).match(/char-(\d+)/) || [])[1] || null;

(async () => {
  const port = await freePort();
  const base = `http://127.0.0.1:${port}`;
  const srv = spawn('python3', ['-m', 'http.server', String(port), '--bind', '127.0.0.1'],
    {cwd: ROOT, stdio: 'ignore'});
  let browser;
  try {
    if (!await waitServer(base + '/dist/index.html'))
      throw new Error('本地静态服务未就绪');
    browser = await playwright.chromium.launch({
      executablePath: BE.executablePath(), headless: true,
      args: ['--no-sandbox', '--disable-dev-shm-usage',
        '--disable-background-timer-throttling', '--disable-renderer-backgrounding'],
    });
    const context = await browser.newContext({acceptDownloads: true, viewport: {width: 1400, height: 1000}});
    const page = await context.newPage();
    const cdp = await context.newCDPSession(page);
    await cdp.send('Network.enable');
    const externalRequests = [];
    cdp.on('Network.requestWillBeSent', e => {
      const u = e.request.url || '';
      if (/^(https?|wss?):\/\//i.test(u) && !u.startsWith(base + '/'))
        externalRequests.push(u);
    });
    const pageErrors = [];
    page.on('pageerror', e => pageErrors.push(String(e)));
    page.on('console', m => { if (m.type() === 'error') pageErrors.push('console: ' + m.text()); });

    const mainUrl = base + '/dist/index.html';
    await page.goto(mainUrl, {waitUntil: 'load'});
    await page.waitForFunction(() => {
      const s = document.getElementById('status');
      return s && s.textContent.length > 0;
    }, {timeout: 20000});
    await page.waitForTimeout(300);
    const status = (await page.textContent('#status')) || '';
    const workerEnabled = /Worker\s*已启用/.test(status);

    // 固定一个可复现的角色，避免随机值让断言含糊
    await page.fill('#seed', '4242');
    await page.click('#btnSeed');
    const seed0 = await seedOf(page);
    const id0 = await charIdOf(page);

    // ---- 1. 导出角色 JSON → 改角色 → 导入还原 ----
    let importFlow = {exported: false, restored: false};
    let charJson = null;
    const onDl = async d => {
      try {
        const buf = fs.readFileSync(await d.path());
        charJson = JSON.parse(buf.toString('utf8'));
      } catch (e) { /* 忽略 */ }
    };
    page.on('download', onDl);
    await page.click('#expJson');
    await page.waitForTimeout(400);
    page.off('download', onDl);
    importFlow.exported = !!charJson && charJson.schema === 'aas.character/0.1';
    await page.click('#btnRandom');
    const seedChanged = (await charIdOf(page)) !== id0;
    // 用 Playwright 的 setInputFiles 直接喂回导出的 JSON
    await page.setInputFiles('#charFile', {
      name: 'char.json', mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(charJson), 'utf8'),
    });
    await page.waitForFunction(() => {
      const m = document.getElementById('shareMsg').textContent || '';
      return m.includes('已导入') || m.includes('导入被拒绝');
    }, {timeout: 15000});
    const importMsg = (await page.textContent('#shareMsg')) || '';
    importFlow.restored = importMsg.includes('已导入') && (await seedOf(page)) === seed0;
    importFlow = {...importFlow, seed0, seedChanged, message: importMsg};
    console.log(`  JSON 闭环：导出=${importFlow.exported} 换角色=${seedChanged} 还原=${importFlow.restored}`);

    // ---- 2. 分享链接：生成 → 新标签打开 → 还原 ----
    await page.click('#btnShareLink');
    const shareUrl = await page.inputValue('#shareUrl');
    const hash = shareUrl.split('#')[1] || '';
    const shareMsg = (await page.textContent('#shareMsg')) || '';
    const page2 = await context.newPage();
    page2.on('pageerror', e => pageErrors.push('page2: ' + String(e)));
    await page2.goto(shareUrl, {waitUntil: 'load'});
    await page2.waitForFunction(() => {
      const s = document.getElementById('status');
      return s && s.textContent.length > 0;
    }, {timeout: 20000});
    await page2.waitForTimeout(300);
    const msg2 = (await page2.textContent('#shareMsg')) || '';
    const seed2 = await seedOf(page2);
    const status2 = await statusText(page2);
    const shareFlow = {
      hashPrefix: hash.slice(0, 12), hashBytes: hash.length,
      generated: shareMsg.includes('链接已生成') && hash.startsWith('c='),
      restored: msg2.includes('从分享链接还原') && seed2 === seed0,
      sameHashOnNewPage: await page2.evaluate(() => location.hash),
      statusHasSeed: status2.includes('char-4242'),
    };
    await page2.close();
    console.log(`  分享闭环：hash ${shareFlow.hashBytes} B · 生成=${shareFlow.generated} 还原=${shareFlow.restored}`);

    // ---- 3. 非法 hash 不弄坏当前状态 ----
    const page3 = await context.newPage();
    page3.on('pageerror', e => pageErrors.push('page3: ' + String(e)));
    await page3.goto(mainUrl + '#c=bm90LWpzb24', {waitUntil: 'load'});
    await page3.waitForFunction(() => {
      const s = document.getElementById('status');
      return s && s.textContent.length > 0;
    }, {timeout: 20000});
    await page3.waitForTimeout(300);
    const msg3 = (await page3.textContent('#shareMsg')) || '';
    const badHash = {rejected: msg3.includes('分享链接无效'),
      stillUsable: (await statusText(page3)).includes('校验 PASS'),
      message: msg3.slice(0, 120)};
    await page3.close();

    // ---- 4. 资产库不兼容角色被拒 ----
    const page4 = await context.newPage();
    await page4.goto(mainUrl, {waitUntil: 'load'});
    await page4.waitForFunction(() => {
      const s = document.getElementById('status');
      return s && s.textContent.length > 0;
    }, {timeout: 20000});
    const incompatible = charJson ? JSON.parse(JSON.stringify(charJson)) : {};
    incompatible.parts = {...(incompatible.parts || {}), hair: 'part_does_not_exist'};
    await page4.setInputFiles('#charFile', {
      name: 'bad.json', mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(incompatible), 'utf8'),
    });
    await page4.waitForFunction(() => {
      const m = document.getElementById('shareMsg').textContent || '';
      return m.includes('导入被拒绝');
    }, {timeout: 15000});
    const msg4 = (await page4.textContent('#shareMsg')) || '';
    const rejectFlow = {rejected: msg4.includes('未知部件'),
      seedAfter: await seedOf(page4), idAfter: await charIdOf(page4),
      statusUsable: (await statusText(page4)).includes('校验 PASS'),
      message: msg4.slice(0, 140)};
    await page4.close();

    // ---- 5. file:// 下分享链接同样可用 ----
    const fileUrl = 'file://' + path.join(ROOT, 'dist', 'index.html') + '#' + hash;
    const page5 = await context.newPage();
    await page5.goto(fileUrl, {waitUntil: 'load'});
    await page5.waitForFunction(() => {
      const s = document.getElementById('status');
      return s && s.textContent.length > 0;
    }, {timeout: 20000});
    await page5.waitForTimeout(300);
    const msg5 = (await page5.textContent('#shareMsg')) || '';
    const fileFlow = {restored: msg5.includes('从分享链接还原') && (await seedOf(page5)) === seed0,
      message: msg5.slice(0, 120)};
    await page5.close();

    const report = {
      note: '真实 Chromium 下 http 静态托管 + file:// 双环境的角色复用闭环实测；'
        + '分享链接仅使用 URL hash（base64url 编码的角色 JSON），不产生任何网络请求、不需要服务端。'
        + '导入与还原共用 A.validate 闸门。耗时/状态码以本 json 最新一次结果为准。',
      generatedAt: new Date().toISOString(),
      origin: base, mainUrl, workerEnabled,
      externalNetworkRequests: externalRequests,
      zeroExternalRequests: externalRequests.length === 0,
      pageErrors,
      importFlow, shareFlow, badHash, rejectFlow, fileFlow,
      decision: 'NO-GO',
    };
    report.decision = (
      workerEnabled && report.zeroExternalRequests && pageErrors.length === 0
      && importFlow.exported && importFlow.seedChanged && importFlow.restored
      && shareFlow.generated && shareFlow.restored && shareFlow.statusHasSeed
      && badHash.rejected && badHash.stillUsable
      && rejectFlow.rejected && rejectFlow.statusUsable
      && fileFlow.restored) ? 'GO' : 'NO-GO';
    fs.writeFileSync(OUT, JSON.stringify(report, null, 2), 'utf8');
    console.log(`  负例：非法 hash 拒绝=${badHash.rejected} 不兼容部件拒绝=${rejectFlow.rejected} · `
      + `file:// 还原=${fileFlow.restored}`);
    console.log(`已生成 ${OUT}（${report.decision}，零外部请求=${report.zeroExternalRequests}）`);
    if (report.decision !== 'GO') process.exitCode = 1;
  } finally {
    if (browser) await browser.close();
    srv.kill('SIGTERM');
  }
})().catch(e => { console.error('角色复用实测失败:', e); process.exit(1); });
