# Web 交互式工作台

**零构建、零依赖、零网络请求**：直接双击 `index.html` 即可打开（`file://` 可用），
只用 Canvas 2D + 原生 JS + Blob Worker，不加载任何模型、不调用云端 API。

```
index.html              布局与样式
registry.js             基础资产内联（23 部件）
registry_extended.js    扩展资产内联（59 部件 + 3 个部件包）
packs.js                内联原始部件包（供运行时上传/合并参照）
engine.js               与 Python core/ 同构的纯逻辑引擎（浏览器 / Node / Worker 三运行时）
worker_bundle.js        引擎 + 资产 + worker 消息逻辑，打包成字符串供 Blob Worker 使用
app.js                  UI 与交互
build_registry.py       从 JSON 生成三份内联资产
verify.js               Node 运行，与 Python 核心做多维度一致性校验
```

## 构建与校验

```bash
python3 web/build_registry.py                 # 改了 registry*.json 后必须重跑
python3 tools/build_worker.py                 # 改了 engine.js 或资产后必须重跑
python3 -c "import sys;sys.path.insert(0,'.');from eval.structure_fingerprint import main;main()"
node web/verify.js                            # 多运行时一致性
```

`verify.js` 校验三十八类一致性：5 个结构用例（43 图层 / 144 图元）、1 个上色用例
（55 连通域、区域面积、12 组邻接）、动画（6 条缓动曲线 / 12 个采样时刻 / 48 帧）、
**Worker bundle 直接吃 Python 合成图像素后的分析结果**、建议位、增量上色、部件包、
姿态曲线、Worker 新命令、端侧 APNG、**图元曲线 / 网格 deformer / 音素轨 / 中位切割调色板 / 帧差分 GIF / 端侧 GIF / 流式双格式导出**；
另生成 `eval/apng_verify.png`、`eval/gif_verify.gif`、`eval/gif_median_verify.gif`、`eval/gif_delta_verify.gif`、`eval/stream_verify.*`、`eval/gif_modes.json`、`eval/variants_check.json`（变体板实测）、`eval/share_check.json`（角色导入 / hash 分享闭环实测）、`eval/fallback_check.json`（Worker 降级路径实测）、`eval/mobile_check.json`（390×844 手机竖屏实测）、`eval/browser_bench.json`（真实 Chromium 端 7 场景 × 3 轮压测）、`eval/deploy_check.json`（静态 http 托管实测）、`eval/release_check.json`（一键落地验收）、`eval/borda_voters_eval.json`、`eval/provider_eval.json`、`eval/borda_sweep.json`、`eval/global_stream_large_bench.json`、`eval/format_bench_comparison.json`、`eval/apng_delta_eval.json`、`eval/open_format_matrix.json`、`eval/dither_eval.json`、`eval/dither_verify.gif`、`eval/global_stream_modes.json`、`eval/large_delta_bench.json`、`eval/large_delta_1024.gif`、`eval/palette_error.json` 与 `eval/performance.json`。

## 功能

- **部件槽位**：8 槽按绘制层序排列，兼容规则命中的部件自动置灰；标题显示部件所属包与 SPDX
- **部件包切换与运行时上传**：基础库 ↔ 3 个示例包；可载入本地 `pack.json`（含 `examples/packs/` 的曲线包与网格包），经沙箱校验后合并，也支持逐个移除；显示包级授权与商用阻断项
- **网格 deformer**：载入网格包后，滑杆按顶点权重驱动三角网格，编译成 polygon 后复用既有渲染与 SVG 导出
- **分辨率切换**：512 ↔ 1024，**矢量重绘**（ctx.scale 后 drawShape 用逻辑坐标），非位图放大
- **Web Worker**：`worker_bundle.js` 内联成 Blob URL Worker，连通域/线稿/CSR 索引分析移出主线程；构造失败或超时自动降级主线程
- **参数动画**：2s / 24fps 待机循环，关键帧曲线插值；播放/暂停/拖动时间轴、**编辑关键帧 JSON / 导入 clip / 导出 clip JSON / 端侧 APNG 与 GIF 双格式动画导出（4 种 GIF 编码模式全部流式，支持 1024px；全局色表模式可勾选误差扩散；APNG 可选帧差分）**
- **姿态预设**：5 组命名预设 + 强度滑杆，按分段参数曲线平滑过渡（Worker 计算，失败降级）
- **音素口型轨**：一键应用演示音素轨、或导入 `aas.viseme/0.1` JSON 转成 clip；不做语音识别、不解码音频，三轨驱动 smile / browRaise / mouthOpen（载入张嘴口型包才有张嘴视觉）
- **变体探索**：确定性候选 seed 序列（JS/Python 同构）生成缩略图联系表，点击格子经 `A.validate` 采纳；缩略图按矢量重绘，换角色后板子明确标注"待重新生成"
- **角色复用**：导入角色 JSON 与「生成分享链接」都过 `A.validate` 闸门；链接仅用 URL hash（base64url 编码角色 JSON），零网络、零后端，新页 / `file://` 可还原；非法 hash 与不兼容部件明确拒绝且不覆盖当前状态
- **降级路径**：Worker 不可用时主线程一次性编码、自动回退 512px、建议位主线程降级；提示标明实际实现路径
- **本机存档**：保存 / 恢复 / 清除（localStorage，角色状态经校验闸门，不联网）；手机竖屏单栏布局，画布等比缩放且点击坐标换算正确
- **建议位**：开/关、一键采纳 top 5 候选，可切换「面积优先 / 颜色扩散 / Borda 融合」三种纯规则 provider；融合模式另有三档权重（偏向覆盖率〔默认，由多步模拟评测确定〕 / 均衡 / 偏向邻色）；**计算在 Worker 内**，异步响应带序号防过期；只产候选，经色板闸门与确认才落笔
- **增量上色**：按 CSR 区域像素索引每笔只写所属区域，未填率按面积增量统计，不重算全图
- **色板约束 / 6 条表情滑杆 / 撤销重做 / seed 复现**
- **区域上色模式**：区域高亮编号、笔触吸附、一键智能填充、填充相邻区域、重置
- **导出**：PNG / 分层 SVG / 角色 JSON / 按实际部件与包生成的许可 BOM
- 状态栏实时显示：资产版本、参数快照、图层与图元数、校验结果、兼容冲突、组合空间、
  画布分辨率、渲染时延、上色未填率、Worker 与动画状态

## 为什么用 Blob Worker

`file://` 下 `fetch` 被禁，独立 Worker 脚本常因 null origin 被拒；
Blob URL 与原点的 null origin 匹配，且不需要任何网络请求。
`worker_bundle.js` 把 `registry.js + engine.js + 消息处理` 拼成一个字符串常量，
主线程用 `URL.createObjectURL(new Blob([...]))` 构造 Worker。
代价是 bundle 体积约 70 KB，换来 1024px 下主线程不卡顿。

`worker_bundle.js` 提供 10 个命令：`analyze`（线稿/连通域/CSR 索引）、`suggest`（建议位）、
`paint`（增量写色基底）、`pose`（姿态曲线）、`apng` / `gif`（一次性动画编码）、
`animBegin` / `animFrame` / `animFinish`（流式动画导出）、`bench`（微基准）、`ping`。
Worker 用 `analysisId` 缓存分析结果；**转移的是副本而非缓存原件**，否则 Transferable 会
neuter 缓存里的 TypedArray 导致后续命令失效。`adjacent` 使用边界种子做稀疏 BFS，
建议位计算 P50 从 183.5 ms 降到约 12–15 ms，且与 Python numpy 膨胀实现的邻接结果逐项一致。
`animBegin/animFrame/animFinish` 把动画导出变成流式会话：逐帧压缩并缓存 chunk，
内存上限从 O(帧数×画布) 降为 O(单帧+压缩结果)，据此支持 1024px × 48 帧的双格式导出。
`format: 'gifdelta'` 进一步把帧差分的画布状态留在会话内，使局部色表也能流式导出；
`gifmedian` / `gifoctree` 则把帧像素无损压缩缓存、finish 时两遍解压（`createPaletteBuilder` 与一次性编码共用实现），使全局色表模式也不再限 512px；
`createGIFDeltaSession / gifDeltaFrame / finishGIFDelta` 与一次性 `encodeGIFDelta` 共用同一份实现，
因此流式与一次性产物字节完全一致。GIF 另可选八叉树量化（精度优于中位切割、耗时更低）。

## 与 Python CLI 的关系

| | Python CLI | Web / Worker |
|---|---|---|
| 资产契约 | `assets/registry*.json` | 内联为 `registry*.js` |
| 几何/图层/上色/动画 | `core/*.py` | `engine.js`（同构实现） |
| 光栅渲染 | Pillow | Canvas 2D（矢量重绘） |
| 重计算 | 同步 | Blob Worker，失败降级主线程 |
| 动画导出 | GIF / 帧序列 / clip JSON | 实时预览 + clip JSON |
| 用途 | 批量生成、评测、CI、导出全格式 | 交互创作、验证 UI 假设 |

两端不共享代码，共享**数据契约**；`verify.js` 是防止契约漂移的守卫。
参数快照算法不同（Python SHA256 前 16 位 / JS FNV-1a），因此只比对结构不比对快照值。
