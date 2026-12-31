# 静态站点部署说明

`dist/` 是**可直接上传**的发布目录，由 `python3 tools/build_dist.py` 从 `web/` 逐字节复制生成。

## 三步上线

1. 上传 `dist/` 内全部文件到静态托管（nginx / 对象存储 / CDN / Pages），保持相对路径；入口 `index.html`。
2. 浏览器访问对应 URL；或本地 `python3 -m http.server` 后访问 `index.html`。
3. 发布前在源码目录跑 `python cli.py release`，`GO` 才发版。

## 前提与边界

- 无构建步骤、无服务端逻辑、无运行时依赖；`worker_bundle.js` 已内联 Worker 代码，无需 fetch。
- 前端不依赖 Python；Pillow + numpy 只用于离线 CLI 与评测工具。
- 产物字节与 `web/` 源文件一致，可用 `manifest.json` 的 SHA256 逐项复核。
- 零网络请求、零神经网络、零云端推理；不生成 `.psd` / `.moc3`。

## 验收

- `node tools/deploy_check.js`（静态 http 托管实测）
- `node tools/mobile_check.js`（手机竖屏实测）
- `node web/verify.js`（双运行时一致性）
- `python cli.py release`（一键发布闸门）
