/* browser_env.js — 真实浏览器实测脚本的共享环境解析（仅 tools 使用，不进前端运行时）
 *
 * 解决 CI 与本地沙盒的浏览器路径差异：
 *   1. CHROME_PATH 显式指定优先；
 *   2. 常见系统 Chromium 路径若存在则使用（本沙盒 /usr/local/bin/chromium）；
 *   3. 否则返回 undefined，交给 Playwright 自带浏览器（CI 里已 npx playwright install chromium）。
 * 这样同一个脚本在任意环境都不需要改代码。
 */
const fs = require('fs');

function playwrightModule() {
  try { return require('playwright'); }
  catch (e) { return require('/opt/yb/runtimes/node/24/lib/node_modules/playwright'); }
}

function executablePath() {
  if (process.env.CHROME_PATH) return process.env.CHROME_PATH;
  for (const c of ['/usr/local/bin/chromium', '/usr/bin/google-chrome',
                   '/usr/bin/chromium', '/usr/bin/chromium-browser']) {
    if (fs.existsSync(c)) return c;
  }
  return undefined;   // Playwright 自带浏览器（CI 已安装）
}

module.exports = {playwright: playwrightModule(), executablePath};
