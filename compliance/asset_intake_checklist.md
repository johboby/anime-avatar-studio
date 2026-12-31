# 素材入库六道闸门与内容申诉机制

> 对应调研报告「评测与合规体系」章。每道闸门需留签字记录；任一道未通过即停止入库，不自动修复。

## 六道闸门

| # | 闸门 | 检查项 | 不通过处置 |
|---|---|---|---|
| 1 | 来源 | 仅接受自有创作、明确开源许可、或已签授权合同；网络抓取图片一律拒绝 | 退回并登记来源 |
| 2 | 许可 | license BOM 三行（代码 / 权重 / 数据）全部填写，任一行「待核实」即停 | 转法务补凭证 |
| 3 | 相似度 | 与知名角色库、在先入库素材做图像相似度比对；超阈值转人工 | 人工复核 |
| 4 | 内容 | NSFW、暴力、歧视性元素判定；疑似未成年形象启用最严格档 | 拒绝或打码降质 |
| 5 | 技术 | 分辨率、层序、锚点命名、SVG 路径规范校验（可跑 `python cli.py validate`） | 打回而非自动修复 |
| 6 | 留痕 | 写入素材台账：哈希、来源、许可、审核人、时间戳 | 不得入库 |

## 内容审核与申诉

- **NSFW**：输入侧（上传线稿/参考图）与输出侧（生成结果）双检；处置分「通过 / 打码降质 / 拒绝生成」，拒绝须给出可操作原因。
- **未成年人保护**：疑似未成年形象默认最严格档，禁止性化内容，不允许用户降级该档。
- **近似知名角色**：相似度阈值 + 关键特征（发型轮廓、配色、标志物）组合判定；命中后不硬拒绝，提示「可能与他人作品近似」并给出可替换部件建议。
- **申诉**：统一表单（需判定 ID）；普通申诉 3 个工作日内答复；初判与复核不得同一人，版权争议转法务；可提交权利凭证、授权链、创作过程稿；结果为恢复 / 维持 / 部分恢复并说明条款依据；脱敏案例季度复盘误判率。
- **生成内容标识**：按届时生效的标识规范，在导出物中加入显式与隐式标识（具体条款待核实）。

## CI 建议

- TC-05（部件笛卡尔组合冲突扫描）、TC-11（指定色填充准确率）、TC-12（非闭合线稿越界率）、TC-19（层序保真）接入 CI，每次部件库更新自动回归。
- 部件库 / 包更新后必须依次执行 `python3 web/build_registry.py`、`python3 tools/build_worker.py`、结构指纹生成、`node web/verify.js`；契约漂移直接阻断发布。
- 对模型文件哈希做黑名单校验，防止「代码 MIT + 权重非商用」类依赖被误打包进发布镜像。

## v0.21 变体探索闸门

- **候选序列同构**：`core/variants.py` 的 `variant_seeds` 与 `web/engine.js` 的 `variantSeeds` 必须保持 32 位 LCG（`1664525 / 1013904223 / 0x9E3779B9`）与 `Math.imul` ↔ `& 0xFFFFFFFF` 语义一致；`verify.js` 用多组 base/n 直接调用纯函数校验，不得依赖实测脚本回传的 JS 值。联系表布局元数据同构，逐项比对。
- **变体内容口径**：变体只是「在合法资产空间里换 seed 再采样一次」，**不是新画风、不是身份生成**；对外表述须说明提升的是选择效率而非视觉跨度，不得把 `comboDiversity=1.0` 解读为"多样性已解决"。dHash 距离与跨角色基线须同时披露。
- **陈旧板保护**：`syncAll()` 必须调用 `markVariantsStale()`；任何角色变更（随机 / 撤销重做 / 导入 / 分享还原 / 采纳变体）后，变体板须提示「角色已变更；当前板基于 char-X，请重新生成」，不得冒充当前角色的候选。`eval/variants_check.json` 的 `adopt.staleTagged` 为固定断言。
- **缩略图与点击**：每格按矢量重绘（`paintCharacter(cc, cand, meta.cell)`），不得位图放大；点击换算用 `getBoundingClientRect` 归一化到属性尺寸，390px 手机视口下须通过实测。
- **验收口径**：`python cli.py release` 完整模式 **25 项**（`--quick` 20 项）GO 才可发版，`变体探索实测 GO` 为 v0.21 新增阻断项；`tools/ci.sh` 须包含 `python cli.py variants --seed 4242 --n 8` 与 `node tools/variants_check.js`。

## v0.20 角色复用与分享闸门

- **导入必须过闸门**：`web/app.js` 的 `applyCharacter` 必须先 `A.validate(reg, obj)`，任一项失败即拒绝且**不得覆盖当前状态**；`verify.js` 断言该函数与 `A.validate` 调用存在，不得简化为直接赋值。
- **分享链接边界**：链接只允许使用 URL hash（`#c=<base64url 角色 JSON>`），**不得引入 fetch / 短链服务 / 服务端存储 / 任何外部请求**；`eval/share_check.json` 须保留 `zeroExternalRequests=true`、`decision=GO`、导入与分享两条闭环、非法 hash 与不兼容部件两类拒绝、`file://` 还原通过。改过编码或还原逻辑必须重跑 `node tools/share_check.js`。
- **资产库版本约束（对外表述）**：分享链接受 `assetVersion` 闸门约束，**双方须使用同一资产库版本**，否则明确拒绝；不得宣称"任意环境通用"或静默降级。链接不含美术资产，不得把部件包/权重/用户上传内容编进 hash。
- **状态显示真实性**：`syncAll()` 必须同步 `#seed` 为 `ch.seed`（含随机生成、撤销重做、导入、还原）；不得回退为只在按 seed 生成时更新。
- **验收口径**：`python cli.py release` 完整模式 **24 项**（`--quick` 19 项）GO 才可发版，`角色复用闭环实测 GO` 为 v0.20 新增阻断项；`tools/ci.sh` 须包含 `node tools/share_check.js`。

## v0.19 实测闭环与 CI 闸门

- **实测对象 = 发布对象**：`eval/deploy_check.json` 的 `url` 必须以 `/dist/index.html` 结尾，`deployment.releaseDirectory` 以 `dist/` 开头，`webVsDist.identical=true`（同一静态服务下 `/web/` 对照产物字节一致）。**禁止退回只测 `/web/`**；发布目录清单须写"上传 dist/，不要上传 web/ 或源码目录"。
- **降级路径真实性**：`eval/fallback_check.json` 须保留 `decision=GO`、`workerDisabled=true`、`workerCtorUndefined=true`、3 个导出场景全部 `downgradedTo512` / `messageHasDowngradeTag` / `noStreamClaim`、上色落笔与主线程建议均通过。降级提示**不得出现"流式 / Worker / 局部帧"字样**（实际是主线程一次性编码）；`web/app.js` 的 `useFallback` 分支与 `主线程降级` 措辞由 `verify.js` 断言，不得回退。
- **CI 一致性**：`.github/workflows/ci.yml` 与 `tools/ci.sh` 调用同一套命令，末步必须是 `python cli.py release`；`tools/browser_env.js` 的三级浏览器路径解析（CHROME_PATH → 系统 Chromium → Playwright 自带）不得改为写死路径，四个实测脚本须引用它。`SKIP_BROWSER_TESTS=1` 只允许用于本地预检，不得作为发版依据。
- **验收口径**：`python cli.py release` 完整模式 **23 项**（`--quick` 18 项）GO 才可发版；`静态站点部署实测（dist/ 发布目录）`、`Worker 降级路径实测 GO`、`CI 配置存在且调用发布闸门` 为 v0.19 新增阻断项。
- **产物顺序无关**：`verify.js` 与单测对 `eval/release_check.json` 的断言只判 `decision=GO` / `passed=total` / `failed=[]` 与关键闸门名，**按 mode 区分项数**，不得硬卡 `total` 阈值（CI 中该快照可能是 quick 模式）；`tools/ci.sh` 须按自身步骤顺序端到端通过，不得只在产物齐全后跑。

## v0.18 手机端与发布目录闸门

- **唯一发布目录**：`dist/` 是唯一可上传目录；`tools/build_dist.py` 从 `index.html` 解析 `<script src>` 收集依赖，**禁止手写运行时文件清单**（v0.17 的"5 文件"口径即因此漏了 2 个脚本）。改过 `web/` 任一运行时文件后必须重跑 `python3 tools/build_dist.py`，并用 `manifest.json` 的 SHA256 逐项复核；`--check` 不写盘，接入发布闸门。
- **手机端实测**：`eval/mobile_check.json` 须保留 `decision=GO`、390×844 触屏、单栏无横向溢出、画布等比且 `canvasCssWidth < canvasAttrWidth`、Worker 已启用、零外部请求、存档四步（保存/恢复/清除/有效载荷）、区域上色落笔、1024px 导出全部通过；改过响应式 CSS 或点击坐标换算必须重跑。
- **本机存档边界**：仅存 `{version, ch, provider, weight, suggestOn}`，**不存动画 clip、部件包或任何用户上传内容**；恢复必须过 `A.validate(reg, d.ch)`，非法存档不得覆盖当前状态；`localStorage` 不可用时须明确提示，不得静默失败或降级为网络请求。
- **验收口径**：`python cli.py release` 完整模式 **21 项**（`--quick` 16 项）GO 才可发版；`手机竖屏实测 GO`、`发布目录与源码逐字节一致`、`静态交付物完整且轻量` 三项为 v0.18 新增阻断项。
- **交付体积**：`dist/` 7 个运行时文件 / 379.8 KB，另含 `manifest.json` 与 `DEPLOY.md`；不得把测试、评测工具、Python CLI 或示例资产放进发布目录。

## v0.17 落地与发布闸门

- **一键验收为唯一发布判据**：`python cli.py release`（或 `python3 tools/release_check.py`）必须 **GO** 才可发版；`eval/release_check.json` 记录 19 项明细（quick 14 项）与 `decision`。CI 直接接入其退出码，`--quick` 只用于本地预检，不得作为发版依据。
- **静态部署实测**：`eval/deploy_check.json` 须保留 `decision=GO`、`workerEnabled=true`、`zeroExternalRequests=true`、`pageErrors=[]`、4 场景全部 `allFullSize`、跨环境产物字节一致；`deployment.serverSideLogic=false` 与 `buildStep=false` 不得擅改。改过 `web/index.html` 或导出/Worker 路径后必须重跑 `node tools/deploy_check.js`。
- **零请求图标**：`web/index.html` 须保留 `<link rel="icon" href="data:,">`；静态托管下若出现 `/favicon.ico` 404 视为发布缺陷，不得用"无害"为由放行。
- **静态扫描口径**：`NET_PATTERNS` 覆盖 fetch / XHR / WebSocket / sendBeacon / 外部 script / CSS 导入 / 动态 import；`http://www.w3.org` SVG 命名空间属数据字符串白名单，不得据此放宽为"允许外链"。`零神经网络 / 零云端推理` 检查命中任一关键字即 NO-GO。
- **许可门禁有效性**：`release_check` 须用 `usage_summary()` 断言基础库无阻断**且**扩展库能识别 `pack_outfit_atelier` 非商用 blocker；不得以"当前无阻断项"作为通过依据，门禁必须能拦下不可发布内容。
- **交付物边界**：静态交付仅 `web/` 整目录（5 个运行时文件约 293 KB），无构建、无后端、无运行时依赖；不得把评测工具、示例资产或 Python CLI 打进前端发布目录。产物仍不含 `.psd` / `.moc3`。

## v0.16 新增闸门

- **多步评测口径**：`eval/autopilot_eval.json` 须保留 **21 条模拟 / 84 步**、3 个 seed、7 种调度；`adaptiveWinsOverBestFixed=0`、`productDecision.addAutopilotToProduction=false` 不得擅改。**禁止据此宣称"自适应调度更优"**——相对默认 0.5 的收益全部来自档位偏移，不是动态性。
- **默认档分离**：UI 默认选中项须为 `0.8`（由多步 AUC 与邻色证据确定），而 `core/suggest.py` 与 `web/engine.js` 的 `BORDA_WEIGHTS` **必须保持等权 0.5**（CLI / evaluate / 结构指纹依赖）。`verify.js` 同时断言两者，任一被改动均须重跑全套指纹与双运行时比对。
- **关键结论边界**：`hybrid` 的颜色始终继承 diffusion 完整榜，权重只改名次不改颜色来源；对外表述须说明「单步的覆盖率/邻色权衡在多步连续创作中不成立」，不得把单步 Pareto 前沿结论外推为产品默认建议。
- **进程 RSS 口径**：`eval/browser_bench.json` 的 `peakBrowserRssBytes` 是 **Chromium 进程树合计的 120 ms 采样峰值**（10 进程），不得表述为本应用内存占用、逐时刻真峰值或页面 JS 堆；`verify.js` 已断言其与页面堆相差 10× 以上。3 轮 / 21 次导出属分钟级压测，**不得表述为 8 小时长时实测**。
- **趋势判定**：`stability.noConfidentMemoryGrowth` 沿用 R² ≥ 0.5 且斜率显著为正的既有口径；低置信时只陈述"无置信增长"，不得外推具体增长量。改过导出/Worker 路径后必须重跑 `node tools/browser_bench.js --cycles 3`。
- **架构节制（延续 v0.15）**：三 voter 与非等权动态调度均已研究并收敛为"不加入生产"；不得仅因"策略更多/更智能"扩大 provider 契约或双运行时维护面。

## v0.15 新增闸门

- **真实浏览器基线**：`eval/browser_bench.json` 须保留 **7/7 场景成功、`zeroExternalRequests=true`、`workerEnabled=true`、`allFullSize=true`、`pageErrors=[]`、rAF 最大间隔 ≤ 50 ms**；`tools/browser_bench.js` 须统计 `http(s)/ws(s)` 外部请求并解析下载文件真实尺寸，不得以"选择值"代替"输出值"。耗时随负载波动，以最新一次结果为准。
- **口径边界**：真实角色画面体积与程序化纯色块样本相差一个量级以上（`verify.js` 已断言 >10×）。**禁止把 Node sandbox 的 33KB 级样本结论外推为真实美术资产的内存/体积保证**；`JSHeapUsedSize` 是页面 JS 堆，不得表述为浏览器进程峰值 RSS。
- **状态真实性**：`pingResolve` 与 `worker.onerror` 在 `workerOK` 变化时须刷新状态栏，禁止出现"UI 显示降级、实际走 Worker"的过期快照；`exportAnimationFallback` 必须返回 `actualSize`，降级时提示须标注「降级回退」。
- **架构节制**：`eval/borda_voters_eval.json` 须保留 18 组与「零次严格更优、不加入生产」结论；**不得仅因"策略更多"把第三 voter 加入生产 PROVIDERS**。新增 voter 前须先做离线研究并给出一致占优证据。
- **浏览器基准运行**：`node tools/browser_bench.js` 需 Playwright 与 Chromium；产物为最近一次实测快照，改过 `web/app.js` 的导出/Worker 路径后必须重跑，不得复用旧 json 冒充新版本实测。

## v0.14 新增闸门

- **可调权重**：`eval/borda_sweep.json` 须保留 **33 组**扫描、11 档权重、三个起点的 `monotoneUnfilled=true` 与 Pareto 前沿；`HYBRID_PRESETS` 三档（0.8/0.5/0.2）与默认等权 0.5 不得擅改。**不存在同时最优的单一权重**，对外不得声称某档"最优"，须按场景说明取向。
- **权重闸门**：`normalize_weights`（Python/JS）对越界、非有限、负权重必须抛错；权重只作用于**名次积分**，颜色始终继承 diffusion 完整榜，此语义不得改变。新增权重档位须重跑指纹与 5 档跨运行时逐项比对。
- **三格式大画布基准**：`eval/format_bench_comparison.json` 须含 3 个样本、同画布 1024×48 帧同源帧；`globalStreamOverheadVsDelta` 的字节/耗时代价必须如实给出。压缩帧缓存占比极小的结论**仅适用于程序化纯色块样本**，不得外推为真实美术资产的内存保证；也不得表述为进程峰值 RSS 或浏览器端交互耗时。
- **CLI 覆盖面**：`suggest --provider` 须覆盖全部 provider 并支持 `--weights`；`borda` 命令输出须含单调性、Pareto 前沿与结论。
- **回归断言同步**：权重 reason 字符串、指纹键名（Python `str(float)` ↔ JS `toFixed(1)`）变更后须同步指纹与校验；不得以"只是文案/键名"为由跳过双运行时比对。

## v0.13 新增闸门

- **Borda 融合**：`eval/provider_eval.json` 须保留 **27 组**评测与 `borda.scoreAndColorConsistent=true`；等权 `{rule:0.5, diffusion:0.5}` 与 `hybrid-borda/v1` 来源标记不得擅改。`hybrid` 的未填率**必须介于** rule 与 diffusion 之间（折中特性），且继承邻色数大于 rule；不得把折中表述为「优于两者」。
- **多 provider 口径**：新增 provider 必须实现同签名、过 `validate_suggestions` 色板/坐标闸门、并在 Python/JS 两侧注册；`off` 仍返回空列表、未知 provider 须明确报错。
- **回归断言同步**：UI 控件行为或评测组数变更后，须同步更新对应测试断言；全套 `python -m unittest discover -s tests` 与 `node web/verify.js` 必须同时通过，不得以「旧断言过期」为由忽略失败。
- **资料引用边界**：Borda count 文献只用于支撑「多排序方法取长补短」的方法论，不得据此宣称本项目实现了查询扩展、语义相似度或检索能力。

## v0.12 新增闸门

- **provider 对比口径**：`eval/provider_eval.json` 须保留「diffusion 像素未填率劣于 rule」这一负面发现；**禁止只按未填率断言两 provider 优劣**，须同时披露继承邻色比例与小区域覆盖数。
- **APNG 局部帧**：`eval/apng_delta_eval.json` 中流式与一次性必须字节一致、PIL 逐帧与全帧 APNG 等价；`validateAPNG` 须检查 fcTL 帧矩形越界与 dispose/blend 取值；首帧 IDAT 静态降级语义不得破坏。
- **校验环境对称**：`web/verify.js` 主沙箱与 Worker 沙箱须注入同一组压缩/流运行时，否则一次性与流式编码会走不同 deflate 路径产生伪差异。
- **开放格式对照**：`eval/open_format_matrix.json` 中 Lottie / `.moc3` 必须标注「未实现、需播放器或专有 SDK」；分层 SVG 动画须明确不是 Live2D 工程文件。
- **资料引用边界**：Bunraku、LayerAvatar 依赖大模型/扩散模型，只可引用其数据结构、评测协议与产能证据，不得列入本项目可实现能力清单。

## v0.11 新增闸门

- **误差扩散**：`eval/dither_eval.json` 中三种全局色表模式的 4×4 块均值误差必须降至原本的 50% 以下，逐像素误差与体积必须如实上升；`eval/dither_verify.gif` 须 PIL 可读。对外表述必须同时给出"区域色偏改善"与"噪声/体积代价"，不得只说精度提升。帧差分模式自 v0.13 起也支持抖动（只在变化矩形内、变化像素上做），UI 的 title 须说明两种口径差异。
- **分层 SVG 动画**：`core/svg_anim.py` 导出物须通过 `validate_svg_animation`（帧组数、SMIL 数、values/keyTimes 一致性、`data-license`、图元非空），并明确标注为**开放格式替代交付，不是 `.moc3` / Live2D 工程文件**。
- **外推置信度**：`eval/stability.json` / `eval/stability_traced.json` 的 `外推置信度` 为「低置信」时，`8小时外推RSS增长(MB)` 必须为 null；**禁止**把低置信斜率的线性放大结果当作内存泄漏结论对外陈述。tracemalloc 归因须同时披露 Python 堆与 RSS 两条斜率。

## v0.10 新增闸门

- **流式全局色表**：`eval/global_stream_modes.json` 中 `gifmedian` / `gifoctree` 必须与一次性 `encodeGIF` 字节一致，boxes ≤ 256，压缩帧缓存必须小于原始 RGBA 总量；改动 `createPaletteBuilder` 或 `finishGIFGlobal` 后须重跑 `node web/verify.js`。
- **压缩/解压对称**：`deflateZlib` 与 `inflateZlib` 的 `CompressionStream` ↔ `DecompressionStream`、stored-block 降级两条组合都要覆盖；Worker 沙箱注入的全局对象必须同时含两者，否则只在降级组合下暴露。
- **大画布基准**：`eval/large_delta_bench.json` 为 1024px×48 帧帧差分编码链路基准，**不含画布真实绘制成本**；对外表述须带该口径，不得当作浏览器端交互耗时。
- 四种 GIF 模式现已全部支持 1024px；仅 Worker 不可用时降级一次性编码并回退 512px，UI 与说明不得再写"中位切割/八叉树限 512px"。

## v0.9 新增闸门

- **mouthOpen 资产**：参数集已扩到 7 项；新部件若声明 `morph.param = "mouthOpen"`，须把三档强度（0 / 0.5 / 1）的几何写入 `eval/mouth_pack_samples.json` 并跑 `node web/verify.js`，确保 JS `applyMorph` 与 Python 一致。**参数本身不产生视觉**，不得把"有 mouthOpen 参数"宣传为"支持张嘴"。
- 扩展参数时必须确认**存量 43 图层 / 144 图元的结构指纹不变**（v0.9 实测差异 0）。
- **八叉树量化**：`eval/palette_modes.json` 中八叉树误差必须低于中位切割与 3-3-2，叶数 ≤ 256；改动 `octreePalette` 后须重跑该用例并披露耗时。
- **流式帧差分**：`eval/stream_delta_verify.gif` 与一次性 `encodeGIFDelta` 产物必须字节一致，且 PIL 可读、差异矩形逐帧正确；`gifdelta` 支持 1024px，但需在真实大画布上另做耗时基准。
- 四种 GIF 模式均已流式化并支持 1024px（v0.10 起）；此处旧「512px 限制」口径已作废，以 v0.10 新增闸门为准。

## 音素轨与帧差分闸门

- `aas.viseme/0.1` 必须满足：`fps ∈ 1..120`、`duration > 0`、事件按 t 排序且不越界、口型在 8 项白名单内、`level ∈ [0,1]`；`node web/verify.js` 比对生成的 clip、闸门与 3 类非法输入。
- **不得宣传为语音识别或音频驱动**：本系统不解码音频、不调用模型，只接受外部已对齐的时间轴；v0.9 起三轨含 `mouthOpen`，但需资产图元承接才有张嘴视觉。
- GIF 帧差分对应 `eval/gif_modes.json`：delta 体积必须低于两种全局色表，首帧覆盖全画布、后续差异矩形小于半幅；改动编码器后须重跑 `validateGIF` 与 PIL 可读性测试。
- 选中位切割时导出限 512px（需通读全帧，与流式会话冲突）；**帧差分已改为流式会话，无此限制**，口径以 v0.9 新增闸门为准。
- `eval/stability.json` 的 `8小时外推RSS增长(MB)` 是**线性外推的推断值**，不得表述为 8 小时实测结论。

## 网格部件闸门

- 图层声明 `mesh` 时，`validate_mesh`（Python）与 `validateMesh`（JS）必须都通过：≥3 顶点、三角形索引合法、weights 长度与顶点数一致、param 在 6 项白名单内、色槽已声明、权重曲线合法。
- `flat_layers` 会把 mesh 编译成标准 polygon；**存量无 mesh 部件的结构指纹不得改变**（43 图层 / 144 图元）。
- `tools/gen_mesh_pack.py` 生成的演示包对应 `eval/mesh_pack_samples.json`，改过网格后需重跑 `node web/verify.js` 确认 2 部件 × 3 组参数跨运行时一致。
- 编译式 polygon 网格**不等于** `.moc3` / VRM：无纹理 UV、蒙皮与绘制顺序，不得在宣传中表述为 Live2D 工程文件。

## 身份与评测口径闸门

- `python cli.py identity --roles 24` 输出 `eval/identity.json`；自相似汉明距离 ≤2、跨角色均值 ≥5、动画帧最大偏移 < 跨角色均值、结构指纹唯一数 = 角色数，否则视为回归。
- 报告必须显式披露 `近重复角色对数` 与 `近重复对数中结构指纹相同`：**dHash 对仅配色差异的角色不敏感**，不得把感知哈希一致性宣传为 ID-Cos 人脸嵌入相似度。
- GIF 中位切割对应 `eval/palette_error.json`：误差必须低于 3-3-2，同时须披露体积增长；选中位切割时导出尺寸限 512px（需通读全帧，与流式会话冲突）。

## 图元曲线闸门

- 部件若声明 `morph.curve`，`validate_morph_curve`（Python）与 `validateMorphCurve`（JS）必须都通过：≥2 个停靠点、按 t 排序、t/v 落在 [0,1]、interp 在 5 种白名单内。
- 曲线演示包 `examples/packs/pack_curve_studio.json` 由 `tools/gen_curve_pack.py` 生成；改过曲线后需重跑 `eval/curve_pack_samples.json` 与 `node web/verify.js`，确保 4 个部件 × 11 个采样跨运行时一致。
- **无 `curve` 的存量部件行为不得改变**：`morph_t` 与旧 `_param_t` 完全一致，43 图层 / 144 图元几何指纹必须继续通过。

## 稳定性回归闸门

`python cli.py stability --n 100` 输出 `eval/stability.json`；异常轮数、契约校验错误、上色越界、被拒笔触必须均为 0，预热后 RSS 增长超过 8 MB 视为回归。预热轮数不得设为 0，否则 numpy/PIL 惰性加载会被误判为泄漏。
**该基线不等价于 8 小时长时稳定性测试**，上线前仍需真实环境长时压测。

## 性能与动画导出闸门

- `node web/verify.js` 生成 `eval/performance.json`；建议位与增量写色 P50 超过 60 ms 应视为回归（边界种子优化后基线约 12 / 5 ms）。
- 端侧 APNG 编码须通过 `validateAPNG` 的 chunk/CRC/序号自检，并由 `eval/apng_verify.png` 的 PIL 可读性测试覆盖；APNG 属开放格式，不触犯「不生成 .psd / .moc3 专有二进制」的边界。
- Worker 新增命令时，`verify.js` 必须同时覆盖该命令的输出与 Python 契约的一致性，且 `analysisId` 缓存的 Transferable 只能转移副本。

## 建议位追加闸门

若将来以 ONNX 小模型替换规则基线（`core/suggest.py` 的同签名 provider）：
1. 模型产出的候选必须经 `validate_suggestions` 过色板与坐标闸门，不得直接落笔；
2. `provider="off"` 时主流程仍可完成上色，CI 需断言 `offProviderKeepsPipeline=True`；
3. 用 `evaluate()` 与随机基线对比，`gainOverRandom` 不得为负；口径按像素未填率；
4. 模型权重另按三层许可（代码/权重/训练数据）入 BOM，不得因「只做建议」而豁免。

## 运行时包上传闸门

Web 工作台允许载入本地 `pack.json`，上传路径的校验等价于离线 `pack validate`：
只解析 JSON、核对图元类型 / id 冲突 / usage 四标志 / 条款一致性，不执行包内代码；
校验通过后 `mergePacks` 重建资产库，重新生成 `worker_bundle.js` 后需跑 `node web/verify.js` 确认契约同步。

## 部件包追加闸门

在六道闸门之外，第三方部件包还需：
1. `python cli.py pack validate <pack.json>` 全部 PASS（id 不与基础库冲突、图元合法、usage 完整）。
2. `python cli.py pack merge <pack.json> --out ...` 生成合并注册表，并跑 `python cli.py eval --registry <merged>` 验证冲突率仍为 0。
3. `python cli.py pack bom` 生成包级许可 BOM；`usage_summary` 中 `blockers` 非空时，含该包部件的导出物一律标记「禁止商用」，不得进入发布镜像。
4. 包的 `licenseSpdx` 与 `usage` 必须与创作者签署的授权含义一致；`redistribution=True` 但 `commercial=False` 会被校验直接拒绝。
5. 重新生成 `web/registry_extended.js` 与 `web/worker_bundle.js`，并跑 `node web/verify.js` 确认 Web 端契约同步。
