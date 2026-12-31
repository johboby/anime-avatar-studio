# anime-avatar-studio

**在线阅读**：[GitHub](https://github.com/johboby/anime-avatar-studio) ｜ [Gitee](https://gitee.com/deepcy/anime-avatar-studio) ｜ [GitCode](https://gitcode.com/a313136031/anime-avatar-studio)
**在线体验**：[Web 原型（GitHub Pages）](https://johboby.github.io/anime-avatar-studio/)
**详细文档**：[docs/index.md](docs/index.md)

![GitHub](https://img.shields.io/badge/GitHub-johboby-181717?logo=github) ![Gitee](https://img.shields.io/badge/Gitee-deepcy-C71D23?logo=gitee) ![GitCode](https://img.shields.io/badge/GitCode-a313136031-0096FF) ![License](https://img.shields.io/badge/License-MIT-green)


**不使用大模型的动漫角色生成原型**：分层部件拼装 + 参数化表情/姿态 + 规则上色 + 多格式导出。
对应《动漫人物生成非大模型技术调研（产品化改进版）》报告里的「路线一：资产优先的 2D 角色工作室」可运行实现。

- 无神经网络、无云端推理、无大模型 API；Python 侧只用 Pillow / numpy / 标准库，Web 侧零依赖
- 一份矢量图元 DSL（JSON）同时驱动 Python 光栅渲染、SVG 导出与 Web Canvas 渲染
- 生成结果可复现（`seed + assetVersion + resolverVersion + parameterSnapshot`）
- 输出可继续编辑的对象（分层 PNG / 分层 SVG / 角色 JSON / 许可 BOM），不是一次性位图

## 快速开始

```bash
pip install -r requirements.txt
python cli.py demo --seed 42 --outdir examples/out     # 生成 + 全格式导出 + 区域上色演示
python -m unittest discover -s tests -v               # 30 条测试
python cli.py eval --n 200 --out eval/report.json      # 质量指标评测
python cli.py regions --outdir examples/regions        # 区域分析与笔触吸附诊断
python cli.py animate --outdir examples/animation      # 参数动画：GIF / 帧序列 / clip JSON
python cli.py suggest --k 5 --apply examples/out/char-42_suggested.png  # 建议位评估与落笔
python cli.py pose --preset happy --strength 0.7     # 姿态预设与分段曲线
python cli.py pack --registry assets/registry_extended.json   # 部件包与授权摘要
python cli.py stability --n 100                       # 连续稳定性压测（短时回归基线）
python cli.py identity --roles 24                     # 身份一致性基线（结构/感知哈希）
python cli.py viseme --timeline examples/viseme_demo.json  # 音素轨 → 参数 clip
python cli.py svganim --stride 4                         # 开放格式分层 SVG 动画
python cli.py stability --n 100 --trace --out eval/stability_traced.json  # 内存归因压测
python cli.py providers --reuse                          # 建议位 provider 对比评测
python cli.py borda --reuse                              # Borda 权重扫描 / Pareto 前沿
python cli.py suggest --provider hybrid --weights 0.8    # 指定权重跑建议位
python3 tools/eval_borda_voters.py                        # 三 voter 是否值得（离线研究）
python3 tools/eval_autopilot.py                       # 多步交互模拟与自适应调度研究
node tools/browser_bench.js --cycles 3                # 真实 Chromium 端基准 + 多轮压测（需 Playwright）
node tools/deploy_check.js                            # 静态站点 http 托管实测（需 Playwright）
python3 tools/build_dist.py                            # 生成可上传的 dist/ 静态发布目录
python cli.py release --quick --json                   # 一键落地验收 go/no-go
node tools/fallback_check.js                          # Worker 降级路径实测（需 Playwright）
node tools/share_check.js                             # 角色导入 / hash 分享闭环实测（需 Playwright）
python cli.py variants --seed 4242 --n 8               # 变体候选集 / 联系表 / 多样性评测
node tools/variants_check.js                          # 变体板真实浏览器实测（需 Playwright）
bash tools/ci.sh                                      # 通用 CI 入口（与 GitHub Actions 同命令）
node tools/mobile_check.js                            # 手机竖屏实测（需 Playwright）
python3 tools/open_format_matrix.py                      # 开放格式对照矩阵
python3 tools/gen_curve_pack.py                       # 生成图元层曲线演示部件包
python3 tools/gen_mesh_pack.py                        # 生成网格 deformer 演示部件包
python3 tools/gen_mouth_pack.py                       # 生成 mouthOpen 张嘴演示部件包
node web/verify.js                                    # 一致性校验 + GIF/APNG/流式/性能基准
```

**交互式工作台**：直接双击 `web/index.html`（无需服务器、无需构建），详见 `web/README.md`。
改过资产或引擎后需依次跑 `python3 web/build_registry.py` 与 `python3 tools/build_worker.py`。

其他命令：

```bash
python cli.py generate --seed 42 --out examples/char_42.json \
  --overrides '{"parts":{"eyes":"ey_sharp"},"expression":{"blink":0.8}}'
python cli.py validate --char examples/char_42.json
python cli.py export --char examples/char_42.json --formats png,svg,layers,json,bom
python cli.py colorize --lineart examples/out/char-42_lineart.png --strokes strokes.json
```

`demo` 会打印实测统计，例如：

```
上色统计: {"regions_total": 55, "regions_filled": 12, "unfilled_ratio": 0.036,
          "out_of_bounds_pixels": 0, "rejected_strokes": [], "color_accuracy": 1.0}
笔触吸附: {"任意点击(100,100)吸附到": 0, "碎区数量": 33,
          "第二大区域(面部/发)的相邻区域": [54]}
```

## 本轮实测数字

> 时延与内存随机器负载波动，以 `eval/report.json` 为准。

| 项 | 结果 |
|---|---|
| 200 样本质量评测 | 兼容冲突率 0、锚点错位率 0、层序完整性与撤销成功率 100%、SVG 可解析率 100% |
| 生成时延 P50/P95 | 0.08 / 0.24 ms |
| 导出时延 P50/P95 | 313 / 424 ms；内存峰值 33.4 MB |
| 双运行时一致性 | 5 用例 / 43 图层 / 144 图元 + 55 连通域 / 12 组邻接，**差异 0 处** |
| 笔触吸附收益 | 无吸附未填率 **98.52%** → 5 笔吸附 **12.39%** → 全区域建议 **0.64%**；越界像素始终 0 |
| 单元测试 | **190 项，约 5–8 s** |
| 资产规模 | 基础 23 部件 / 组合 3,888 → 扩展 59 部件 / 3 包 / **组合 4,133,430**（约 1063×），冲突率仍 0 |
| 动画导出 | 48 帧 @ 24fps、2s 待机循环，GIF + 帧序列共 1.6 s |
| 建议位收益 | 零起点 5 条建议：未填率 1.0 → 0.1239，随机基线 0.8928，**相对随机增益 0.7689**；5 笔起点增益 0.0388；`off` 关闭后主流程仍可用 |
| 增量上色 | CSR 索引 246,886 像素 / 55 区域，与全量 `colorize` **逐像素一致**；每笔只写所属区域 |
| 一致性校验 | 结构 43 图层/144 图元 + 上色 55 连通域 + 动画 6 曲线/12 采样 + Worker 像素 + **建议位/增量/包合并/姿态曲线/Worker 新命令**，差异 0 处 |
| 端侧 APNG | 纯 JS 编码（CRC32 + zlib + acTL/fcTL/fdAT），6 帧 / 54,570 B，chunk 与 CRC 自检通过且 PIL 可读 |
| Worker 性能 | 边界种子优化后建议位 P50 **183.5 → 约 12–15 ms（约 13–15×）**、增量写色 P50 约 3–5 ms（`eval/performance.json`） |
| 姿态曲线 | 5 组预设 / 11 个曲线采样 / 20 组 blend 与 Python 一致 |
| 端侧 GIF | 3-3-2 量化 + LZW，6 帧 / 3,861 B，自检通过且 PIL 可读 |
| 流式导出 | `animBegin/animFrame/animFinish` 双格式，内存 O(单帧+压缩结果)，解锁 1024px×48 帧 |
| 图元曲线 | 4 个曲线部件 × 11 个采样与 Python 一致；闸门可拒绝越界/乱序曲线 |
| 连续稳定性 | 100 轮典型工作流，异常/校验错误/越界均为 0；**预热后 RSS 增长 0.3 MB**（冷启动 19.0→34.7 MB） |
| 网格 deformer | 2 个网格部件 / 12 顶点 / 12 三角，编译成标准 polygon；3 组参数下顶点与 bbox 跨运行时一致 |
| 身份一致性 | 24 角色：参数快照可复现、SVG 唯一数 24、自相似汉明距离 0、跨角色均值 12.23、动画帧偏移 2 |
| GIF 中位切割 | 平均逐通道误差 **13.889 → 9.296（约 -33%）**，体积 3,861 → 6,709 B（精度换体积） |
| GIF 帧差分 | 局部色表只画变化矩形：128px×12 帧 **4,330 → 2,995 B（-30.8%）**，解码误差 0.12（332 为 17.4） |
| 音素口型轨 | 8 种口型 / 9 事件 → 11 关键帧 × **3 轨道** = 48 帧 clip，双运行时一致 |
| 稳定性外推 | 分段 RSS 斜率 7.1e-05 MB/轮，按 P50 折算 8 小时约 10.6 万轮、外推增长 7.52 MB（**推断非实测**） |
| 八叉树量化 | 误差 **15.042 → 10.667 → 8.361**（332 / 中位切割 / 八叉树），体积 6,291 / 8,829 / **6,509 B**，耗时 147 ms |
| 流式帧差分 | 画布状态迁入 Worker 会话，`gifdelta` 支持 1024px×48 帧；流式产物与一次性编码**字节完全一致** |
| mouthOpen 资产 | 参数集 6 → 7 项且**存量 43 图层 / 144 图元指纹不变**；2 个演示部件闭合高度 4.1 → 张开 28.9 |
| 流式全局色表 | 中位切割 / 八叉树改为「压缩帧缓存 + 最后两遍解压」，**四模式全支持 1024px**；与一次性编码字节完全一致 |
| 1024px 帧差分基准 | **1024×48 帧 / 945 ms / 33,791 B**，后续帧最大差异矩形仅占全幅 **3.5%**（`eval/large_delta_bench.json`） |
| 误差扩散 | 块均值误差 **14.792→1.754 / 9.500→2.765 / 8.361→2.240**，代价是逐像素噪声与体积约 2×；流式与一次性字节一致 |
| 分层 SVG 动画 | 开放格式 SMIL 离散帧，48 帧 / 346,734 B、抽稀 12 帧 / 82,190 B，逐层可编辑、带授权标记 |
| 内存归因 | 100 轮 tracemalloc：RSS 斜率 R² **0.1669 → 低置信、外推置空**；Python 堆斜率 0.000272 MB/轮（R² 0.9769）、8 小时外推 4.91 MB |
| APNG 局部帧 | 依据 W3C PNG 第三版 fcTL 帧矩形，**1,294 → 703 B（-45.7%）**，流式与一次性字节一致、PIL 逐帧等价 |
| 颜色扩散 provider | 22 节点 / 7 边区域邻接图，5 笔 k=5 继承邻色 **5/5**；负面发现：像素未填率 0.0887 劣于面积优先 0.0464 |
| 开放格式矩阵 | 6 种格式 / 8 条权威资料复核，4 种已实现；Lottie 需播放器、`.moc3` 专有，均不采用 |
| Borda 融合 provider | 等权融合两榜名次积分，**27 组评测**；5 笔 k=5 未填 **0.0630** 介于 rule 0.0464 与 diffusion 0.0887，且继承邻色 5/5 |
| 可调 Borda 权重 | **33 组扫描**（11 档权重 × 3 起点），未填率随 rule 权重单调改善、Pareto 前沿 20 点；三档预设，5 档跨运行时逐项一致 |
| 三格式大画布基准 | 1024×48 帧同源帧：APNG 局部帧 33,402 B / 约 0.5 s，GIF 帧差分 33,791 B / 约 0.7 s，流式全局色表 117,057 B / 约 4 s（代价 +83,266 B） |
| 真实浏览器基准 | Chromium `file://` 7/7 场景成功、**零外部请求**、Worker 已启用、1024px 全尺寸输出；APNG 局部帧 1.20 s / 2,853,080 B，rAF 最大间隔 **16.8 ms**，页面 JS 堆增长 1.5–2.2 MB |
| 三 voter 研究 | 18 组评测：三榜方案**零次严格更优**（最多打平），故不加入生产，保持两榜 |
| 多步交互模拟 | 3 角色 × 7 调度 × 21 条 / 84 步；**0.8 档均值 AUC 0.618 vs 默认 1.481**，且累计邻色 3/3 不减少 → 产品默认档改 0.8，动态调度**不加入生产** |
| 手机竖屏实测 | 390×844 触屏单栏无横向溢出，画布 CSS 352px / 属性 512px；本机存档、区域上色点击、1024px 导出全部通过（GO） |
| 静态发布目录 | `dist/` 由 `index.html` 自动解析 script src 收集 **7 个运行时文件 / 389.8 KB**，逐字节复制 + SHA256 manifest，可直接上传；`deploy_check` 已改为实测 `dist/`，并与 `web/` 做 http 等价性对照 |
| Worker 降级实测 | 屏蔽 `window.Worker` 后 3 场景均 512px 回退、主线程建议与上色可用、提示不再谎报「流式」；修复降级提示真实性问题 |
| 角色复用闭环 | 导出角色 JSON → 导入还原；生成 **URL hash 分享链接**（1,073 B）→ 新页/手机/file:// 还原；非法 hash 与不兼容部件被闸门拒绝 |
| 变体探索 | 确定性候选 seed 序列（JS/Python 同构）→ 联系表缩略图网格 → 点击经闸门采纳；8 候选部件组合 **8/8 唯一**、配色 8/8 唯一、校验错误 0；手机 390px 缩放点击正确 |
| 真实端进程 RSS | 3 轮 / 21 次导出：基线 268.1 MB → 采样峰值 **479.9 MB**（10 进程），页面 JS 堆仅增长约 0.7–2.2 MB；堆/RSS 趋势均无置信增长（以 `eval/browser_bench.json` 最新一次为准） |

`eval/report.json`、`eval/report_extended.json`、`eval/structure_py.json`、
`examples/regions/regions_report.json` 为可复查的原始结果。

## 目录结构

```
assets/registry.json          部件注册表（唯一事实来源，含 licenseSpdx）
core/registry.py              槽位/层序/兼容规则/色板派生/图层展平
core/shapes.py                图元变换、滑杆→多目标变换映射、色槽解析
core/character.py             角色生成、校验、参数快照、撤销栈
core/render_png.py            Pillow 分层 RGBA 渲染与合成
core/render_svg.py            分层 SVG 导出（<g> 带 data-part / data-license）
core/colorize.py              线稿提取 → 断点闭合 → 连通域 → 色板约束漆桶填充
core/regions.py               ★ 区域高亮、笔触吸附、智能填充建议、相邻区域扩展
core/exporter.py              PNG/SVG/JSON/分层PNG/线稿/兼容层序描述/许可 BOM
core/animation.py            ★ 关键帧时间轴、6 种缓动曲线、帧采样、GIF/帧序列导出
core/packs.py                ★ 部件包 schema、授权范围、合并/剥离/校验、包级 BOM
core/suggest.py              ★ 可插拔建议位接口 + 纯规则基线（含色板闸门与随机基线评测）
core/pose.py                 ★ 姿态预设与分段参数曲线（对应捏脸的多骨骼曲线驱动）
core/shapes.py               ★ 图元层 morph 曲线（curve_value / morph_t / 闸门）
core/mesh.py                 ★ 最小网格 deformer：顶点权重、编译为 polygon、入库闸门
core/viseme.py               ★ 音素时间轴 → 参数 clip（外部对齐，不做语音识别）
eval/performance.json        ★ Worker 内微基准（建议位/增量写色 P50）
eval/stability.py            ★ 连续稳定性压测（预热 + RSS 增长 + 错误率）
eval/stability.json          ★ 短时连续压测基线
eval/apng_verify.png         ★ 端侧 APNG 编码器的可解析性校验样本
eval/gif_verify.gif          ★ 端侧 GIF 编码器的可解析性校验样本
eval/stream_verify.*         ★ 流式动画导出双格式样本
eval/curve_pack_samples.json  ★ 图元曲线跨运行时指纹
eval/mesh_pack_samples.json   ★ 网格变形跨运行时指纹
eval/identity.json           ★ 身份一致性基线
eval/palette_error.json      ★ 332 与中位切割调色板误差/体积对比
eval/gif_modes.json          ★ 三种 GIF 编码模式体积与差异矩形口径
eval/gif_delta_verify.gif    ★ 帧差分 GIF 可解析性校验样本
examples/viseme_demo.json    ★ 演示音素时间轴（外部对齐结果格式示意）
examples/packs/pack_mouth_studio.json ★ mouthOpen 张嘴演示部件包
eval/palette_modes.json      ★ 332 / 中位切割 / 八叉树三模式误差、体积与耗时
eval/mouth_pack_samples.json  ★ mouthOpen 三档强度的跨运行时几何指纹
eval/stream_delta_verify.gif  ★ 流式帧差分可解析性校验样本
tools/gen_mouth_pack.py      ★ 生成带 mouthOpen morph 的演示部件
eval/global_stream_modes.json ★ 流式全局色表与一次性编码一致性、压缩缓存比
eval/large_delta_bench.json   ★ 1024px×48 帧流式帧差分真实基准
eval/large_delta_1024.gif     ★ 大画布帧差分可解析性样本
core/svg_anim.py              ★ 开放格式分层 SVG 动画（SMIL 离散帧、授权标记、结构闸门）
eval/dither_eval.json         ★ 误差扩散的块均值/逐像素误差与体积权衡
eval/dither_verify.gif        ★ 抖动 GIF 可解析性样本
eval/stability_traced.json    ★ tracemalloc 内存归因压测产物
examples/out/anim.svg         ★ 默认分层 SVG 动画示例（12 帧）
eval/provider_eval.json       ★ rule / diffusion / hybrid 三 provider、27 组量化对比 + Borda 一致性
eval/apng_delta_eval.json     ★ APNG 局部帧体积收益与流式一致性
eval/apng_delta_verify.png    ★ APNG 局部帧可解析性样本
eval/open_format_matrix.json  ★ 6 种开放/专有格式对照与 8 条资料来源
tools/eval_providers.py       ★ 建议位 provider 对比研究
tools/open_format_matrix.py   ★ 开放格式对照矩阵生成器
eval/borda_sweep.json         ★ 11 档权重 × 3 起点扫描、Pareto 前沿与单调性
eval/global_stream_large_bench.json ★ 1024px×48 帧流式全局色表大画布基准
eval/format_bench_comparison.json   ★ 三格式同源帧大画布对照
tools/eval_borda_sweep.py     ★ Borda 权重扫描评测
eval/browser_bench.json       ★ 真实 Chromium 7 场景耗时 / 堆 / rAF / 零外部请求
eval/borda_voters_eval.json   ★ 三 voter 研究：18 组、零次严格更优
tools/browser_bench.js        ★ Playwright 驱动 file:// 工作台的真实端基准
tools/eval_borda_voters.py    ★ 多 voter Borda 离线研究评测
eval/autopilot_eval.json      ★ 21 条多步模拟 / 84 步、收敛曲线与产品默认档决策
tools/eval_autopilot.py       ★ 多步交互模拟与自适应调度研究
eval/deploy_check.json        ★ 静态 http 托管部署实测（GO / 零外部请求）
eval/release_check.json       ★ 一键落地验收 25 项 go/no-go 总表
eval/variants_eval.json        ★ 变体组合多样性 / 校验 / 合规评测
eval/variants_sheet.json       ★ 联系表布局元数据（跨运行时同构）
eval/variants_sheet.png        ★ Python 生成的 512×256 联系表
eval/variants_distance.json    ★ 变体间 dHash 距离 vs 跨角色基线
eval/variants_check.json       ★ 变体板真实浏览器实测
tools/deploy_check.js         ★ 本地静态服务 + Playwright 部署实测
tools/release_check.py        ★ 发布闸门：文件/依赖/静态扫描/产物/执行链
dist/                         ★ 可直接上传的静态发布目录（7 文件 + manifest + DEPLOY.md）
eval/mobile_check.json        ★ 390×844 手机竖屏布局/存档/上色/导出实测
tools/build_dist.py           ★ 从 index.html 自动收集依赖，生成 dist/ 与 SHA256 清单
tools/mobile_check.js         ★ Playwright 触屏设备实测
tools/fallback_check.js       ★ Worker 不可用时的降级路径实测
tools/share_check.js          ★ 角色 JSON 导入 / URL hash 分享 / 闸门负例实测
core/variants.py              ★ 候选 seed 派生 / 多样性 / 合规 / 联系表元数据
tools/variants_check.js       ★ 变体板实测：同构比对 / 采纳 / 陈旧标注 / 手机缩放
tools/browser_env.js          ★ CI / 本地沙盒统一的浏览器路径解析
tools/ci.sh                   ★ 通用 CI 入口（8 步，末步为发布闸门）
.github/workflows/ci.yml      ★ GitHub Actions：release-gates
tools/gen_curve_pack.py      ★ 生成带 morph.curve 的演示部件包
tools/gen_mesh_pack.py       ★ 生成带顶点权重的网格演示部件包
examples/packs/              ★ 可运行时载入的曲线包与网格包
web/                         ★ 交互式工作台（Blob Worker / 1024px / 动画 / 运行时包 / 建议位 / 增量上色）
web/packs.js                 ★ 内联原始部件包，供浏览器运行时沙箱校验与合并
tools/gen_packs.py           ★ 程序化生成 3 个部件包（36 个新部件，无手绘素材）
tools/build_worker.py        ★ 打包引擎+资产为 Blob Worker 源码
assets/packs/*.json          ★ 3 个创作者部件包（CC0 / CC-BY / CC-BY-NC 三种授权）
assets/registry_extended.json ★ 合并后的扩展注册表
tests/test_smoke.py           30 条测试（含动画、包、Worker bundle、契约同步）
eval/metrics.py               12 项指标中可在本原型测的子集 + 资产规模/动画指标
eval/structure_fingerprint.py ★ Python 侧结构/上色/动画/像素指纹
compliance/                   license BOM 模板 + 素材入库与部件包追加闸门
examples/animation/           ★ 待机循环 GIF、帧序列、clip JSON
examples/out/                 示例输出（角色图、线稿、高亮图、上色图、分层资产、BOM）
```

## 数据契约

**四级结构**（借鉴 Picrew 的「部件—图层—颜色—条目」）：
槽位 slot（带 order）→ 部件 part（带 anchors / license / colorSlots）→ 图层 layer → 图元 shape。
图层序与部件序解耦：`flat_layers()` 按 `(slotOrder, layerIndex)` 展平，前发/后发可分别位于脸的前后。

**图元类型**：`ellipse` / `rect` / `polygon` / `polyline`，字段含 `fill` / `stroke` /
`stroke_width` / `opacity`。颜色写成 `$slot` 引用，运行时由角色色板解析；色板由少量用户可选色
`deriveColors()` 派生（阴影色自动变暗），保证所有输出落在受控色槽内。

**兼容规则**：`compatibility` 中的 `{when: {slot: part}, reject: [{slot, part}]}`，
`allowed_parts()` 在逐槽采样时做确定性过滤，把「穿模/遮挡错序」从模型精度问题降级为资产规范问题。

**滑杆映射**：shape 可带 `morph`（scale / translate / rotate），例如
`{"param":"blink","kind":"scale","sy":[1,0.1],"anchor":[216,274]}`；
`chained: ["gaze"]` 叠加视线位移；`headTilt` 为跨部件全局变换。
即「一条滑杆 = 一组变换的命名映射表」，6 个表情参数：`blink / gazeX / gazeY / smile / browRaise / headTilt`。

**角色文件**：`{schema, id, seed, assetVersion, resolverVersion, parts, colors, expression, license, parameterSnapshot}`。
`parameterSnapshot` 是 parts+colors+expression 规范化 JSON 的哈希（Python SHA256 前 16 位 / JS FNV-1a），
用于检测外部改写、保证跨版本可复现。

## 区域上色：本轮最重要的产品结论

上一轮发现「漏色率主要取决于笔触是否命中正确的连通域」，本轮把它做成了功能：

- `snap(x, y)`：命中闭合域则吸附到该域代表点；落在线上/画布外则吸附最近的可填区域。
- `auto_strokes(k)`：按面积取前 k 个区域，颜色吸附到受控色板，模拟「一键智能填充」。
- `adjacent(rid, radius)`：先把区域 mask 膨胀 `radius` 次跨越线宽，再取接壤的可填区域
  （直接 4 邻域扫描会因线宽 2–3px 恒为空，这是实现时的真实坑）。
- `highlight()`：区域高亮编号预览，命中区域描边。

量化结果：固定坐标 5 笔无吸附 → 未填率 98.52%；吸附到大区域的 5 笔 → 12.39%；
全部 22 个可填区域自动建议 → 0.64%；越界像素始终 0、指定色准确率 100%。
**结论：该把区域高亮预览 + 笔触吸附 + 一键填充做进 UI，而不是急着换成生成模型。**

## 本轮开发：动画、部件包与 Worker

### 1. 参数动画（补齐姿态层）

`core/animation.py` 把「一条滑杆 = 一组变换的命名映射表」升级为**带时间维度**：关键帧轨道 + 6 种确定性缓动（linear / smooth / easeIn / easeOut / sine / step），按时刻采样出完整 expression，再交给既有分层渲染器——不重绘、不调模型。内置 2s / 24fps 待机循环（眨眼、呼吸式歪头、视线漂移、笑意起伏），`animate` 命令导出 48 帧 GIF、帧序列、首帧 PNG 与 clip JSON，全程 1.47 s。

Web 侧 `engine.js` 实现了同构的 `ease / sample / frameCount / validateClip`，工作台可播放/暂停/拖动时间轴；`verify.js` 比对 6 条曲线、12 个采样时刻与 48 帧，差异 0。

### 2. 部件包（回应"资产供给"这个最大瓶颈）

上一轮结论是「问题不是算法不足，而是资产供给不足」。本轮用两条手段缓解：

- **`tools/gen_packs.py`**：参数化模板**程序化生成** 36 个新部件（眼部变体、刘海分缝/发束/呆毛、领型/条纹/袖色），不依赖手绘素材与任何模型；
- **`core/packs.py`**：借鉴 Picrew 的「按创作者声明授权范围」，定义 pack schema（`usage`: personal / commercial / derivative / redistribution），支持 `validate / merge / base_registry` 剥离与包级许可 BOM。

三个示例包覆盖三种真实授权情形：CC0 可商用可改作可再分发、CC-BY-4.0 需署名、CC-BY-NC-4.0 仅个人使用。合并后 **23 → 59 个部件、组合空间 3,888 → 4,133,430**，200 样本评测兼容冲突率仍为 0、锚点错位率 0。`usage_summary()` 明确把 `pack_outfit_atelier` 列为**发布阻断项**，工作台的包信息卡片会直接显示。

> 组合空间变大不等于视觉质量变高——这些仍属同一套低精度几何画风。它证明的是「规则 + 参数化变体能扩大可控空间」，而非替代美术产能。

### 3. Web Worker 与 1024px 矢量重绘

- `tools/build_worker.py` 把 `registry.js + engine.js + 消息处理` 打包成 `worker_bundle.js` 字符串，主线程用 **Blob URL Worker** 加载。`file://` 下 fetch 被禁、独立 Worker 常因 null origin 被拒，Blob URL 与 null origin 匹配且零网络请求；构造失败或超时自动降级主线程，状态栏显示当前模式。
- 分辨率切换为**矢量重绘**（ctx.scale 后 `drawShape` 用 512 逻辑坐标），不是位图放大；1024px 下连通域计算移出主线程。
- `verify.js` 新增 **Worker bundle 直吃 Python 合成图像素**的一致性用例：55 连通域、55 个区域摘要与建议色序列全部一致。

三者加起来把工作台从"能演示"推到"能当交互原型用"，且全部保持零网络请求、零神经网络。

## 本轮完善：建议位、运行时生态、增量上色与 clip 编辑

上版差距清单里的第 2、5（接口部分）、7 条，以及动画「可编辑性」本轮清掉。

### 1. 建议位：阶段二硬要求的接口落地

`core/suggest.py` 把「B 类模型只做建议位、模型关闭时主流程必须仍可用」做成数据契约：
`provider` 只产出候选 → `validate_suggestions` 过色板/坐标闸门 → 用户确认后 `apply_suggestions` 才落笔。
`colorize` 主流程完全不依赖它，`provider="off"` 返回空列表且上色照常工作。

当前实现是**纯规则基线**（无神经网络），评分 = 面积项（对齐按像素计的未填率口径）+ 与已填区域的接壤次数 + 色板多样性微调。
`evaluate()` 用「等数量随机可填区域」作对照，量化结果：

| 起始笔触 | 起始未填率 | 5 条规则建议后 | 随机基线 | 相对随机增益 |
|---:|---:|---:|---:|---:|
| 0 | 1.0000 | **0.1239** | 0.8928 | **0.7689** |
| 5 | 0.1239 | **0.0464** | 0.0852 | 0.0388 |
| 12 | 0.0360 | **0.0173** | 0.0204 | 0.0031 |

工作台里可以开/关建议位、一键采纳 top 5；关闭后主流程不受影响。
将来接 ONNX 小模型只需实现同签名 provider 并把 `source` 标为模型名，评测口径不变。

> 实现里踩过一个真实的坑：面积归一化若用「全部区域最大面积」（超大背景区），
> 面积项会被压平，规则建议反而输给随机基线；改用「当前候选区域内的最大面积」后，
> 三项起点全部优于随机。这类口径细节比换模型更影响结果。

### 2. 运行时部件包与沙箱校验（清差距 2）

`web/packs.js` 内联原始包对象，工作台可**直接载入本地 `pack.json`**：
读文件 → `A.validatePack` 沙箱校验（只解析 JSON、核对图元类型 / id 冲突 / 授权四标志 / 条款一致性，不执行包内代码）→ `A.mergePacks` 合并 → 重建槽位；也支持逐个移除与清空。
`engine.js` 实现了与 `core/packs.py` 同构的 `validatePack / mergePacks / baseRegistry / usageSummary`，`verify.js` 逐项比对 3 个原始包的校验结果、合并后每槽部件 id 集合、兼容规则 id、包元数据与授权摘要。

### 3. 增量上色（清差距 7）

`pixel_index()` 一次性构建 CSR 区域像素索引（512px 下 246,886 个可填像素 / 55 区域）；
`paint_incremental()` 只按索引写指定区域，不再每笔全图扫描 `colorize`。
工作台维护持久 `paintData`，每笔只调 `paintRegion` 写该区域像素；未填率也按区域面积增量计算。
`verify.js` 用 Python 合成图的像素与索引逐像素比对：**增量结果与全量 `colorize` 完全一致（0 像素差异）**。

配套把 JS `adjacent` 改成稀疏 BFS（等价于 4 邻域膨胀 radius 次，但只扩张边界），
避免 1024px 下对每个已填区域反复全图扫描——否则建议位计算本身会拖垮主线程。

### 4. clip 可编辑 / 可导入

工作台新增关键帧 JSON 编辑器与 clip 文件导入，`validateClip` 不过不替换当前动画；
支持播放/暂停/拖动时间轴、导出 clip JSON。校验失败时保留原 clip，不会让界面进入坏状态。

## 本轮：端侧动画导出、Worker 全覆盖与性能收敛

### 1. 端侧 APNG 编码（清差距 6 的一半）

Web 工作台此前只能实时预览动画、导出 clip JSON；现在可直接下载**动画文件**。`engine.js` 实现了零依赖的 APNG 编码器：CRC32 表、zlib 流（优先 `CompressionStream('deflate')`，不可用时降级 stored blocks）、PNG chunk 组装，以及 `acTL` / `fcTL` / `IDAT` / `fdAT` 序号管理。第一帧同时作为 PNG 默认图与第 0 帧。

`validateAPNG()` 做纯结构自检（签名、每块 CRC、IHDR 位深/色型、序号连续性、帧数一致），`verify.js` 生成 `eval/apng_verify.png`（6 帧 / 54,570 B）并由 PIL 复查 `n_frames=6`、逐帧像素正确。编码在 Worker 里跑，主线程不卡。**这不改变「不生成 .psd / .moc3 二进制」的边界**：APNG 是标准开放格式，不是专有工程文件。

### 2. Worker 全覆盖 + 建议位移入 Worker（清差距 7 最后一截）

Worker 从"只做 analyze"扩到 7 个命令：`analyze / suggest / paint / pose / apng / bench / ping`，并用 `analysisId` 缓存分析结果（含 CSR 索引），后续命令不再重复传 1MB labels。

**踩过的坑**：`analyze` 最初直接 `Transferable` 转移缓存里的 `line/labels/offsets/indices`，导致 Worker 侧缓存被 neuter，`suggest` 与 `paint` 立即失效。修正为**转移副本、缓存留原件**。

建议位计算与增量写色基底重建都移入 Worker；主线程用 `suggestSeq` 丢弃过期异步响应，Worker 不可用时降级本地同步计算。`verify.js` 逐项比对 Worker `suggest/paint/pose` 的输出与 Python 契约一致。

### 3. 边界种子优化：约 15× 性能收益

`adjacent` 原本从区域的**全部像素**开始 BFS（大区域约 10 万像素），每个已填区域都要跑一遍，建议位 P50 达 **183.5 ms**。改用**边界种子**（4 邻域中存在异 label 的区域像素，通常几百个）后 P50 **约 12–15 ms**，约 13–15× 提升（数值随负载波动，以 `eval/performance.json` 为准）。

等价性有保证：膨胀 radius 次能触达的外部像素，必然也能从某个边界像素在 radius 步内触达（取最短路径上最后一个区域内像素即边界像素）。`verify.js` 的 12 组邻接关系与 Python numpy 膨胀实现继续逐项通过，双运行时差异 0。

| 指标（Worker 内，512px，5 次取中位数） | 优化前 | 优化后 |
|---|---:|---:|
| 建议位计算 P50 | 183.5 ms | **约 12–15 ms** |
| 增量写色 P50 | — | **约 3–5 ms** |

### 4. 姿态预设与分段参数曲线（清扩展点 2 的接口部分）

`core/pose.py` 与 `engine.js` 同构实现 5 组命名预设（中性 / 开心 / 惊讶 / 困倦 / 侧望）、分段停靠点曲线插值（linear / smooth / easeIn / easeOut / sine）、`blend_presets` 平滑过渡与 `validate_pose` 闸门。曲线作用于**参数层**（参数 → 参数的分段映射），不改 `core/shapes.py` 的图元变换语义，因此既有几何指纹不受影响。

工作台有预设按钮 + 强度滑杆，CLI `pose` 可输出可复现的姿态快照（`aas.pose/0.1`）。`verify.js` 比对 5 组预设、11 个曲线采样、20 组 blend 与 3 类非法输入，全部一致。

> 这仍是「参数曲线」而非真正的多骨骼绑定：没有网格、没有 deformer 权重、没有 `blendshape`。对应报告路线三的能力，需 Live2D/VRM 网格适配器才能补齐。

## 本轮：双动画格式、流式导出与稳定性基线

### 1. 端侧 GIF89a 编码（清扩展点 4）

`engine.js` 新增零依赖 GIF 编码器：3-3-2 确定性调色板（256 色）、LZW 压缩、GCE 帧延时、Netscape 循环扩展；`validateGIF` 做头/尾、全局色表、扩展、描述符与子块长度自检。6 帧 / 3,861 B 样本通过自检且 PIL 可读，量化误差在 3-3-2 预期内（如 R=120 → 108）。

**实现坑**：LZW 码长增长的编解码时序。解码器在读第 k 个 code 后才添加第 k-1 条字典条目，编码器领先一步；用 `nextCode === (1<<codeSize)` 判断会让码长早一个 code 切换，PIL 直接报 `broken data stream`。改成 `nextCode > (1<<codeSize)` 后与解码器同步，逐帧像素正确。

### 2. 流式动画导出（清扩展点 5）

一次性把 48 帧 RGBA 全放在内存里，1024px 需要约 201 MB。本轮改为 Worker 会话式三命令：

```
animBegin(format,w,h,fps,frameCount,loop) → animFrame(index,pixels) × N → animFinish
```

逐帧渲染、逐帧送 Worker 压缩并缓存 chunk，主线程一次只持有一帧；内存上限从 **O(帧数×画布) 降为 O(单帧 + 压缩结果)**，因此解锁 **1024px × 48 帧**。APNG 与 GIF 共用同一会话接口，`animFinish` 返回结构自检结果，失败不会下载坏文件。Worker 不可用时降级主线程一次性编码并自动回退到 512px。

工作台导出卡可选格式（APNG/GIF）与尺寸（512/1024），带逐帧进度提示。`verify.js` 对双格式流式产物与一次性编码产物都做了自检与 PIL 可读性覆盖。

### 3. 图元层参数曲线（清扩展点 2）

`core/shapes.py` 新增 `curve_value / morph_t / validate_morph_curve`，`morph` 可声明 `curve: {stops, interp}`：**同一条滑杆在不同图元上产生不同的非线性响应**，无需任何模型或额外运行时逻辑。

- 无 `curve` 时 `morph_t` 与旧版 `_param_t` 完全一致，既有 43 图层 / 144 图元几何指纹不变；
- 有 `curve` 时先把参数归一化到 [0,1]（signed 参数用 (v+1)/2），再经分段曲线得到变换强度；
- `validate_morph_curve` 检查停靠点数量、排序、t/v 越界与插值类型，并接入部件包入库闸门（Python / JS 同构）。

`tools/gen_curve_pack.py` 生成 4 个曲线演示部件（lazy / snap / pulse / linear），放在 `examples/packs/`，可在工作台运行时载入；`eval/curve_pack_samples.json` 记录各部件 11 个滑杆强度的 `morph_t`，`verify.js` 逐项比对，差异 0。

> 这仍不是多骨骼绑定：曲线作用在**单图元的变换强度**上，没有网格、deformer 权重或 blendshape。

### 4. 连续稳定性压测（清差距 4 的可测部分）

`eval/stability.py` 把「8 小时稳定性 N/A」降级为**可进 CI 的短时回归基线**：预热后循环执行 `生成→校验→光栅渲染→SVG 导出→区域分析→规则上色→快照`，统计异常轮数、契约错误、上色越界、单轮时延 P50/P95 与 RSS 增长。

100 轮实测：异常 0、校验错误 0、越界像素 0、被拒笔触 0，单轮 P50 约 309 ms；**冷启动 19.0 MB → 预热后 34.7 MB → 结束 35.0 MB，预热后仅增长 0.3 MB**，说明没有持续泄漏。预热是关键：不预热会把 numpy/PIL 的惰性加载与分配器缓存误判成泄漏。

**如实说明**：这**不是 8 小时长时压测**，只是可复现的回归基线；长时稳定性仍需真实产品环境。

## 本轮：网格 deformer、身份基线与调色板进阶

### 1. 最小网格 deformer（清差距 2 的"无网格无权重"部分）

`core/mesh.py` 与 `engine.js` 同构实现**参数 → 顶点偏移的加权求和**：

```
v' = v + Σ_param w_param(param) · (dx,dy)
```

这是 Live2D 参数化变形 / 线性 blendshape 的最小内核：顶点带 per-parameter 权重，权重可再挂分段曲线（`curve`），三角形可引用色槽。**关键是编译策略**：`compile_mesh()` 把网格编译成标准 `polygon` 图元序列，于是光栅渲染、SVG 导出、几何指纹、上色链路全部原样复用——`flat_layers` 只需在遇到 `mesh` 图层时多传一次 `expression`。

`tools/gen_mesh_pack.py` 生成 2 个演示部件（12 顶点 / 12 三角），载进工作台后调 smile / browRaise / headTilt 能看到嘴角与顶点按各自权重变形。`validate_mesh` 检查顶点、三角形索引、权重长度、参数白名单、色槽与曲线，并接入部件包入库闸门；`eval/mesh_pack_samples.json` 记录 3 组参数下的顶点/包围盒/编译图元，`verify.js` 逐项比对差异 0。

**诚实边界**：这是**单图元的编译式网格**，不是 `.moc3` 二进制，没有纹理 UV、蒙皮、绘制顺序或艺术网格拓扑。它把"参数驱动顶点"这层语义做实了，但离 Live2D/VRM 工程文件仍差一整套资产管线。

### 2. 身份一致性基线（清差距 3 的 ID-Cos 可测部分）

`eval/identity.py` 把「ID-Cos = N/A」降级为**可进 CI 的结构/感知哈希指标**（不是人脸嵌入余弦相似度，那需要模型）：参数快照可复现性、SVG 结构哈希唯一数、dHash 自相似（PNG round-trip + 三档缩放）、跨角色区分度、48 帧动画的身份保持度。

24 角色实测：参数快照与 SVG 重复导出完全一致，SVG 唯一数 24，自相似汉明距离 **0**，跨角色均值 **12.23**，动画帧最大偏移 **2**（表情变化远小于换角色）。

**一个有价值的负面发现**：跨角色最小距离为 0、有 12 对近重复角色，但它们的**结构指纹全部不同**——说明 dHash 对"仅配色/小部件差异"的角色天然不敏感。因此判定不设 `min(cross)` 阈值，而是在报告里显式披露 `近重复角色对数` 与 `近重复对数中结构指纹相同`，把指标局限量化出来，避免把感知哈希误当身份嵌入用。

### 3. GIF 中位切割调色板（清扩展点 3）

`medianCutPalette()` 通读全部帧像素，按加权最长通道范围递归分割成 256 个颜色盒、盒内取频次加权平均色；`gifQuantizeNearest` 用 rgb→index 缓存做最近邻量化（高频色命中时是 O(1)）。

| 指标（64px×6 帧测试样本） | 3-3-2 固定 | 中位切割 |
|---|---:|---:|
| 平均逐通道绝对误差 | 13.889 | **9.296** |
| 文件体积 | 3,861 B | 6,709 B |

即**精度约提升 33%，代价是体积约 1.7×**（不规则调色板让 LZW 压缩率下降）。工作台可选；因中位切割需通读全帧、与流式会话冲突，选它时自动走一次性路径并限 512px。`eval/palette_error.json` 为可复查原始结果。

### 4. 顺手修掉一个 CLI 回归

`cli.py stability` 在 `--registry` 省略时把 `None` 传给 `Path()` 导致 TypeError；现按 `metrics.py` 的口径兼容默认值，并验证了基础库与扩展库两条路径。

## 本轮：帧差分 GIF、音素轨与长时外推

### 1. GIF 帧差分 + 局部色表（结清"局部帧调色板"）

`encodeGIFDelta()` 让 GIF 不再每帧重画整幅画布：首帧用中位切割局部色表（256 项）建立精确基线，后续帧只画与上一帧不同的矩形，用 `disposal=1` + 透明索引保留未变化区域，局部色表按该帧差异像素中位切割并按实际色数收缩到 2 的幂（额外留 1 项给透明），LZW 最小码长同步下调。

局部变化动画（128px × 12 帧）实测：

| 模式 | 体积 | 解码平均误差 |
|---|---:|---:|
| 3-3-2 固定色表 | 4,330 B | 17.415 |
| 中位切割全局色表 | 4,330 B | 0.000 |
| **帧差分 + 局部色表** | **2,995 B（-30.8%）** | **0.120** |

即**体积比两种全局色表都小三成，色彩精度仍接近无损**（误差 0.12 来自首帧色表量化）。11 个后续帧的差异矩形都小于半幅画布。`eval/gif_modes.json` 记录体积、差异矩形与 LCT 色数。

**踩过的两个坑，都属标准细节**：
- 中位切割按累计频次切分时，若高频色集中在末尾，`cut` 会停在 `len-1` 导致右盒为空、下一轮重复切同一盒 → **死循环**。强制 `cut ≤ len-2` 保证左右非空。
- `validateGIF` / `gifSummary` 原先没跳过局部色表字节，把色表当 LZW 数据解析导致自检误报；现按 Image Descriptor 的 packed 字段跳过 `2 << (packed & 7)` 项。

工作台导出卡新增第三档；因需通读全帧或维护画布状态，与流式会话冲突，选它时自动走一次性路径并限 512px。

### 2. 音素口型轨（差距"音频驱动口型"的**接口部分**）

`core/viseme.py` 与 `engine.js` 同构实现 `aas.viseme/0.1`：8 种口型（sil/A/E/I/O/U/M/F）映射到参数目标，`level` 为口型强度（0 = 保持角色基线，1 = 完全采用口型目标），按事件时间展开成既有 `aas.animation/0.1` clip 的关键帧。工作台可一键应用演示轨、也可导入音素轨 JSON；CLI `viseme` 输出 clip JSON，之后播放与 GIF/APNG 导出全部复用。

**明确边界**：不做语音识别、不解码音频、不调用模型，输入是**外部已对齐**的音素时间轴；且受现有 6 参数集所限，口型表现为 smile / browRaise 的组合（嘴角与眉部），**没有 mouthOpen / 张嘴参数**——真正的张嘴需要资产侧新增 mouthOpen 图元 morph。9 事件 → 11 关键帧 × 2 轨道 → 48 帧，`verify.js` 比对完整 clip、闸门与 3 类非法输入，差异 0。

### 3. 8 小时外推（差距 3 的"可测性"再进一步）

`stability.py` 增加分段 RSS 采样（每轮次 1/10 采一次）、最小二乘斜率与按单轮 P50 折算的 8 小时外推。100 轮实测：斜率 **7.1e-05 MB/轮**，折算 8 小时约 **10.6 万轮**、外推增长 **7.52 MB**，预热后实测增长仍为 0.3 MB。

**如实说明**：这是**短时斜率的线性外推，不是 8 小时实测**；RSS 受 Python 分配器影响，仅作回归参考，长时稳定性仍需真实产品环境。

### 4. 验证规模

单元测试 74 → **85 条**（新增音素轨、帧差分、外推与 v0.8 契约）；`verify.js` 校验面扩到**十七类**，差异 0 处；CLI 命令 13 → **14**。

## 本轮：八叉树量化、流式帧差分与真实张嘴

### 1. 八叉树量化（结清"八叉树量化"）

`octreePalette()` 实现经典八叉树：按 RGB 位前缀建**非均匀深度**树，叶数超上限时从最深层取可归约节点合并（Wu 式），`nSub` 记录子树像素数；`encodeGIF` 新增 `paletteMode: 'octree'`。

| 模式（64px×6 帧渐变样本） | 平均误差 | 体积 | 耗时 |
|---|---:|---:|---:|
| 3-3-2 固定色表 | 15.042 | 6,291 B | 14 ms |
| 中位切割 | 10.667 | 8,829 B | 250 ms |
| **八叉树** | **8.361** | **6,509 B** | **147 ms** |

即**精度最优、体积接近固定色板、耗时还低于中位切割**。工作台新增第四档；因需通读全帧建全局色表，仍限 512px。

**实现坑**：首版把中间节点的 `n` 留作 0，归约时按 `n` 最小值选节点，结果总是合并"空"节点，误差飙到 62.667；且叶拆成内部节点时旧累积量未下放、合并时又被 `p.r += c.r` 双计。修正为：叶拆分时把旧叶累积按平均色下放到对应孩子、内部节点只维护 `nSub`，并改用 O(1) 取表头归约、按**唯一色集合**建索引（不是逐像素重扫），耗时从 3,300 ms 降到 147 ms 且精度反而最好。

### 2. 流式帧差分（结清"流式帧差分"）

把 `encodeGIFDelta` 的循环体抽成 `createGIFDeltaSession` / `gifDeltaFrame` / `finishGIFDelta` 三件套：画布状态（`canvasRGB`）留在会话内，Worker 新增 `format: 'gifdelta'`，`animFrame` 逐帧返回压缩 chunk。因此帧差分从"必须通读全帧、限 512px"变成**可流式、支持 1024px × 48 帧**。

最强的验证是：`verify.js` 直接比对 Worker 流式会话产物与一次性 `encodeGIFDelta` 产物，**字节完全一致**（6 帧 / 2,104 B），且 PIL 可读、差异矩形逐帧正确。共用一个 `gifDeltaFrame` 是这里的关键设计——不是"两份实现碰巧一样"，而是根本只有一份。

### 3. mouthOpen 参数与张嘴资产（结清"无张嘴参数"）

参数集从 6 项扩到 7 项（`DEFAULT_EXPRESSION` + `RANGE_01`），音素轨从 2 轨扩到 3 轨（smile / browRaise / **mouthOpen**），8 种口型各自带张开量（A=1.0、O=0.85、E=0.65、U=0.55、I=0.30、F=0.15、sil/M=0）。

**参数只是驱动信号**：必须由带 `morph.param = "mouthOpen"` 的资产图元承接。`tools/gen_mouth_pack.py` 生成 2 个演示部件（椭圆嘴按 sy 0.12→1 纵向缩放 + 上唇线位移），载入工作台后应用音素轨即可看到 A/O/U 张嘴。实测闭合高度 4.1 → 张开 28.9，`eval/mouth_pack_samples.json` 记录三档强度几何，`verify.js` 与 Python 逐项一致。

**向后兼容结论**：加入新参数后，**存量 43 图层 / 144 图元的几何指纹完全不变**——因为 `_param_t` 对未声明该 morph 的图元不产生任何变换。这是"参数层可扩展而不动资产层"的直接证据。

### 4. 验证规模

单元测试 85 → **96 条**（新增八叉树、流式差分、mouthOpen 与 v0.9 契约）；`verify.js` 校验面扩到**二十类**，差异 0 处；CLI 命令仍为 14。

## 本轮：四种 GIF 全部流式化，与大画布真实基准

### 1. 流式全局色表（清掉"限 512px"这条长期限制）

之前中位切割 / 八叉树必须通读全帧原始像素才能建全局色表，因此与流式会话冲突、被限在 512px。本轮的做法是**不在内存里留 RGBA，而是留无损压缩帧**：

- `createPaletteBuilder(mode, count)` 把色表构建拆成 `add(rgba)` + `finalize()`；`medianCutPalette` / `octreePalette` 都改为它的薄封装，**一次性编码与流式会话共用同一份实现**；
- `gifGlobalFrame` 把每帧 `deflateZlib` 压缩后缓存进会话，`finishGIFGlobal` 做**两遍解压**：第一遍按原始顺序喂 builder 建色表，第二遍逐帧解压→量化→LZW→丢弃；
- 峰值内存 O(单帧 + 压缩帧总和 + 输出 chunk)，不随帧数×画布线性增长。

验证：Worker 的 `gifmedian` / `gifoctree` 流式产物与一次性 `encodeGIF` **字节完全一致**（8,829 / 6,509 B），`validateGIF` 通过；64px×6 帧渐变样本下压缩帧缓存 53,814 B / 原始 98,304 B（**54.7%**），动漫式纯色块场景压缩比会更好。`inflateZlib` 同时支持 `DecompressionStream` 与 stored-block 降级解包。

至此 **GIF 四种模式（332 / 中位切割 / 帧差分 / 八叉树）全部走流式会话，全部支持 1024px**；只有 Worker 不可用时才降级一次性编码并回退 512px。

### 2. 1024px × 48 帧真实基准（清差距"尚缺大画布耗时基准"）

`verify.js` 现在每次都会跑一遍大画布基准并落盘 `eval/large_delta_bench.json`：

| 指标 | 值 |
|---|---|
| 画布 / 帧数 | 1024px / 48 帧 |
| 编码链路总耗时 | **945 ms** |
| 输出体积 | **33,791 B**（约 33 KB） |
| 单帧压缩峰值 | 2,392 B |
| 后续帧最大差异矩形 | 36,540 px = 全幅 **3.5%** |

**口径说明**：这是逐帧程序化色块 + 传输 + 压缩 + 组装的**编码链路**基准，**不含画布真实绘制成本**，也不等于浏览器端交互耗时；机器负载波动时以 `eval/large_delta_bench.json` 的最新一次结果为准。`eval/large_delta_1024.gif` 经 PIL 确认 48 帧可解析。

### 3. 一处环境差异引发的真实 bug

Worker sandbox 的全局变量原先只注入了 `CompressionStream` 而漏了 `DecompressionStream`，于是 `deflateZlib` 走了压缩流、`inflateZlib` 却降级到手工解 stored blocks，直接报"遇到非 stored 块"。补上后流式全局色表才通过。这类**压缩/解压路径不对称**的问题只在降级组合下暴露，已作为固定用例写进 `verify.js`。

### 4. 验证规模

单元测试 96 → **102 条**；`verify.js` 校验面扩到**二十三类**，差异 0 处。

## 本轮：误差扩散、开放格式分层动画与外推置信度

### 1. Floyd–Steinberg 误差扩散（清差距 6）

`quantizeDither()` 把量化误差按 7/3/5/1 分散到邻域，误差缓冲只占**两行**且逐帧独立，因此流式会话与一次性编码共用同一份实现（`finishGIFGlobal` 的第二遍解压后调用），**不做跨帧状态**。工作台导出卡新增复选框；帧差分模式因局部色表语义禁用该选项。

评测刻意用了**两个互补指标**，而不是只报一个"更好"的数字：

| 模式 | 4×4 块均值误差 | 逐像素误差 | 体积 |
|---|---:|---:|---:|
| 332 | 14.792 → **1.754** | 15.042 → 16.699 | 6,291 → 16,360 B |
| 中位切割 | 9.500 → **2.765** | 10.667 → 12.952 | 8,829 → 17,100 B |
| 八叉树 | 8.361 → **2.240** | 8.361 → 9.883 | 6,509 → 13,523 B |

即**感知上的区域色偏大幅改善，但逐像素噪声略升、LZW 体积约 2×**。这是抖动的固有权衡，不是"全面变好"；纯色块动漫画面通常不需要它，渐变/影调画面才值得开。`eval/dither_eval.json` 为可复查原始数据。

**踩过的坑**：`nearestPaletteIndex` 用 `info.index && info.index.get(key)`，当 332 模式 `index` 为 null 时 `hit` 得到 `null`，`hit !== undefined` 判定为真 → 返回 `null` 作索引 → 整帧近乎全黑、误差 117。改成三元表达式取 `undefined` 后正常。这类"假值当命中"的 bug 只在固定色板 + 抖动的组合下出现，现已由 332 抖动用例覆盖。

### 2. 开放格式分层 SVG 动画（差距 2 的开放替代）

`core/svg_anim.py` 把参数 clip 展开成**单文件、可逐层编辑**的矢量动画：每帧一个 `<g>`，内部沿用 `render_svg` 的层 id、绘制顺序与 `data-license` 授权标记，挂一条 SMIL `<animate attributeName="opacity">` 按 keyTimes 离散切换；静态打开显示第 0 帧，不支持 SMIL 的编辑器也能手动切帧组可见性。

- CLI `svganim --stride 4`（默认 48 帧 → 12 帧抽稀）；
- 结构闸门校验 XML、帧组数、SMIL 数与 values/keyTimes 一致性、授权标记与图元非空；
- 48 帧 / 346,734 B，抽稀 12 帧 / 82,190 B。

**明确定位**：这是 `.psd` / `.moc3` 专有二进制之外的**开放格式交付**，不是 Live2D 工程文件；没有纹理 UV、蒙皮或绘制顺序编辑器，但绘制顺序与部件授权信息完整保留。

### 3. 外推置信度：一个必须写下来的负面发现

给 `stability.py` 加 `--trace`（tracemalloc 区分 Python 对象堆与分配器/原生库 RSS）后，30 轮样本暴露了问题：RSS 在 37–38 MB 间波动，线性斜率被放大到 **8 小时外推 1,939 MB**，而同期 Python 堆斜率仅 0.000368 MB/轮、外推增长 7.04 MB。也就是说**之前那种"给个外推数字"的做法会把采样噪声线性放大成 GB 级伪结论**。

本轮改为：计算回归 **R² 与斜率标准误**，仅当 `R² ≥ 0.5` 且 `|斜率| > 2×标准误` 时输出外推值并标注"可参考"，否则判为**低置信**并把外推值置空。报告中仍保留斜率、R²、标准误与 tracemalloc 归因明细，但不再把不可信推断包装成确定结论。

### 4. 验证规模

单元测试 102 → **114 条**；`verify.js` 校验面扩到**二十五类**，差异 0 处；CLI 命令 14 → **15**。

## 本轮：资料复核 → 三个可验证改进

用户要求「继续研究和改进」，所以这轮先补资料，再把资料直接变成代码与量化结论。

### 0. 资料复核（研究侧）

| 资料 | 结论 | 对本项目的意义 |
|---|---|---|
| W3C PNG 第三版（2025-06-24 Recommendation） | APNG 正式纳入规范；11.3.6 定义 `acTL/fcTL/fdAT`，fcTL 可给出帧矩形与画布内偏移、`dispose_op`/`blend_op`；首帧 IDAT 提供静态降级 | 直接支撑本轮 **APNG 局部帧差分**，也说明"逐帧抽取必须按画布更新规则合成" |
| MDN：使用 SMIL 的 SVG 动画 | Chrome 45 弃用 SMIL 的计划**已中止** | v0.11 选 SMIL 作分层动画播放机制的风险项消除 |
| Lottie JSON 规范 5.12.0 | `v/fr/ip/op/w/h/layers` 必填，需播放器运行时 | 开放、可编辑，但与"零依赖 + `file://` 双击即用"冲突，列为对照不采用 |
| Levin 等（SIGGRAPH 2004）Colorization using Optimization | 涂鸦提示 + 邻域加权平均 + 二次代价最小二乘，非深度学习 | "建议位/笔触命中率"路线的理论出处 |
| Delaunay Painting（Parakkat 等） | 区域邻接图 + `Color_Strength`/`Edge_Flow`，把颜色扩散到**小内部区域**以减少用户点击 | 直接启发本轮 **diffusion provider** |
| Bunraku（arXiv:2607.27348） | 单插画 → 有序 RGBA 图层 + 逐层三角网格 + 参数驱动顶点偏移；资深画师全身 Live2D 需 4–8 周 | **数据结构高度同构**（图层顺序、网格、参数偏移），但依赖 Qwen-Image-Layered 与 Transformer，与硬约束冲突；只借鉴结构，强化"资产供给是瓶颈" |
| LayerAvatar（arXiv:2501.04631） | 分层 UV 特征平面 + 组件解耦，扩散模型路线 | 同上：UV 分层与深度排序的评估协议可借鉴，模型不可用 |

`eval/open_format_matrix.json` 把 6 种格式按"零依赖 / 浏览器原生 / 逐层可编辑 / 授权元数据 / 色彩 / 动画 / 本项目状态"逐项对照，结论是：**在既定约束下，分层 SVG 动画是唯一同时满足「零依赖 + 浏览器原生 + 逐层可编辑 + 授权可追溯」的动画交付格式**；APNG/GIF 面向成片分发，Lottie 需播放器，`.moc3` 属专有工程文件。

### 1. 颜色扩散 provider（研究 → 代码）

`core/suggest.py` 新增 `diffusion`：从已落笔区域沿**区域邻接图**（22 节点 / 7 边）做 3 跳衰减传播，偏向已填区域附近的小区域，颜色按多数投票继承来源色；`web/engine.js` 同构，工作台可切换"面积优先 / 颜色扩散"，Worker `suggest` 命令原样支持。零模型、零网络、确定性。

**18 组对比评测**（起点 0/5/10 笔 × k=3/5/8 × 2 provider，`tools/eval_providers.py` / CLI `providers`）给出一个必须如实写的**负面发现**：

| 5 笔起点 · k=5 | 未填率 | 中位建议面积 | 继承邻色 |
|---|---:|---:|---:|
| rule（面积优先） | **0.0464** | 3,152 | 0/5 |
| diffusion | 0.0887 | 1,259 | **5/5** |
| 随机基线 | 0.0852 | — | — |

即扩散**在像素未填率口径下劣于面积优先**（甚至略差于随机基线），但它确实在做另一件事：把邻近色传给小区域。这不是实现 bug，而是**目标函数不同**——Levin/Delaunay Painting 类方法优化的是"减少用户逐个小区域点击/传播提示"，我们既有指标优化的是"最快降低未填像素"。产品结论：默认仍是 `rule`；当已有 ≥5 笔、用户想补全细碎区域时再切 `diffusion`。合规清单已要求不得只按未填率断言两者优劣。

### 2. APNG 局部帧差分（标准 → 编码器）

把 W3C PNG 第三版允许的 fcTL 帧矩形用起来：`encodeAPNGDelta` / `createAPNGDeltaSession` 维护解码器画布，每帧只把变化矩形写进 `fcTL(x_offset,y_offset,width,height)` + `IDAT/fdAT`，`dispose_op=NONE`、`blend_op=SOURCE`，首帧仍是全幅 IDAT（不支持 APNG 的解码器静态显示第一帧）。

64px×6 帧样本：**1,294 → 703 B（-45.7%）**，6 帧中后续 5 帧只画 14×20 的局部矩形；`validateAPNG` 增加帧矩形越界与 dispose/blend 取值检查；**流式会话 `apngdelta` 与一次性编码字节完全一致**，PIL 逐帧像素与全帧 APNG 等价。工作台导出卡新增「APNG 帧差分」。

**踩过的坑**：Worker 侧曾把 session 的 chunk 容器与 `ANIM.chunks` 各维护一份，`animFinish` 只拿到头 3 个 chunk（65 字节）；把容器收敛到 session 内后修复。另外 `verify.js` 主沙箱原先没注入 `CompressionStream`，导致一次性编码走 storedDeflate 降级、Worker 走真 deflate，**字节比对暴露了这个环境不对称**——已统一注入同一组运行时，顺带让流式 APNG 与一次性 APNG 也具备可比性。这类"只在两个运行时环境不同时暴露"的问题，正是坚持双运行时逐字节比对的价值。

### 3. 验证规模

单元测试 114 → **122 条**；`verify.js` 校验面扩到**二十八类**，差异 0 处；CLI 命令 15 → **16**（`providers`）；新增可复查产物 `eval/provider_eval.json`、`eval/apng_delta_eval.json`、`eval/apng_delta_verify.png`、`eval/open_format_matrix.json`。

## 本轮：Borda 多策略融合（v0.13）

上一轮留下一个明确结论：`rule`（面积优先）与 `diffusion`（邻近小区域颜色扩散）**目标函数不同**，不能只按未填率断言优劣。自然的研究问题是：能不能把两张榜合起来，而不引入任何模型？

### 依据

Borda count 秩聚合的经典用法正是「多个各有所长的排序方法取长补短」（Singh & Sharan, PMC4685438：每个 voter 的名次积分相加，未上榜者按规则处理）。落到建议位：把 `rule` 与 `diffusion` 的**完整候选榜**各当作一个 voter，榜首得 m 分、末位 1 分、等权 0.5/0.5，相加得到第三榜。与文献的差异如实写明：只用两榜、未上榜候选得 0 分（非「剩余点均分」变体），平票用面积与区域 id 打破以保证跨运行时可复现。

**关键设计**：名次来自融合榜，但**颜色取 diffusion 榜的继承邻色**。因此 `hybrid` 同时拿到「大区域排序收益」与「邻近色传给小区域」两件事，而不是简单把两张榜截半拼接。

### 量化结论（27 组评测）

`tools/eval_providers.py` 扩到 起点 0/5/10 笔 × k=3/5/8 × 3 provider：

| 5 笔起点 · k=5 | 未填率 | 中位建议面积 | 继承邻色 |
|---|---:|---:|---:|
| rule | **0.0464** | 3,152 | 0/5 |
| **hybrid** | **0.0630** | 1,290 | **5/5** |
| diffusion | 0.0887 | 1,259 | 5/5 |
| 随机基线 | 0.0852 | — | — |

融合榜呈现**预期的折中**：未填率介于两者之间、优于随机基线，同时完整保留邻色继承。这不是"更好"，而是**第三种可用取向**——当用户已落了几笔、既想继续推进覆盖率又不想整幅只有主色块时，它是更合适的默认候选。产品上仍保持 `rule` 为默认，工作台下拉可切「面积优先 / 颜色扩散 / Borda 融合」。

`eval/provider_eval.json` 的 `borda` 字段给出**分数与颜色一致性证明**：逐候选核验 Borda 积分来自两榜名次、颜色等于 diffusion 榜对应项；`verify.js` 另做 3 组起点 × Python/JS 逐项比对（含 `reason` 字符串与置信度），差异 0 处。

### 顺带修掉的两处回归

- 上一轮把帧差分模式的抖动复选框从「禁用」改为「可用」，但 `test_ui_dither_control` 仍断言禁用文本；改为断言新的 title 口径与 dither 传参。
- provider 评测从 18 组扩到 27 组后，旧断言 `len(rows)==18` 失败；同步更新并补上折中特性的断言。

这类断言与实现不同步的问题，正是每次扩展都跑全套回归的价值。

### 验证规模

单元测试 131 → **139 条**；`verify.js` 校验面扩到**二十九类**，差异 0 处；CLI 仍为 16 个命令，`providers` 输出自动含 hybrid 三档对比；`eval/provider_eval.json` 与结构指纹同步重建。

## 本轮：把「固定等权」变成可复查的一维权衡曲线（v0.14）

v0.13 差距清单里还剩两项纯工程可收敛的挂账：**Borda 权重固定等权、非等权未评估**；**流式全局色表在大画布上的耗时与内存基准待补**。这轮两条都清掉。

### 1. 可调 Borda 权重

`core/suggest.py` 新增 `normalize_weights()`：把 `None` / 标量（rule 榜权重）/ dict 统一成归一化两榜权重，越界与非有限值直接抛错。`hybrid_suggestions` 与 `suggest` 增加可选 `weights` 参数（**不改 provider 签名契约**），`evaluate` 输出记录权重；`web/engine.js` 同构，Worker `suggest` 命令透传 `d.weights`，工作台新增「偏向覆盖率 0.8 / 均衡 0.5 / 偏向邻色 0.2」三档，仅在融合模式下启用。

**关键不变**：颜色始终继承 diffusion 完整榜。因此 w=1 时名次积分退化为 rule 榜，但颜色仍带邻色继承（5 笔起点下 w=1 仍有 2/5 继承邻色）——这不是 bug，是刻意保留的融合特性。

### 2. 33 组扫描与 Pareto 前沿

`tools/eval_borda_sweep.py`（CLI `borda`）扫 11 档权重 × 起点 0/5/10 笔 × k=5，同时量化两个目标：

| 5 笔起点 | w=0（邻色） | w=0.5（均衡） | w=1（覆盖率） |
|---|---:|---:|---:|
| 未填率 | 0.0887 | **0.0630** | **0.0464** |
| 继承邻色 | 5/5 | 5/5 | 2/5 |
| 中位建议面积 | 1,259 | 1,290 | 3,152 |

三个起点的**未填率都随 rule 权重单调非增**；Pareto 前沿共 20 个非支配解（0 笔 5 点 / 5 笔 7 点 / 10 笔 8 点）。结论写得很直白：**不存在同时最优的单一权重**，所以产品给三档预设而不是偷偷换个"最优值"；默认仍是 balanced 0.5，追求覆盖率用 0.8，已落多笔想补全细碎区域用 0.2。`eval/borda_sweep.json` 保留全部 33 行原始数据、单调性判定与前沿点。

`verify.js` 新增 5 档权重 × Python/JS **逐项比对**（含 reason 字符串里的权重标注、置信度、source）差异 0 处，并验证越界/NaN/负权重的闸门；结构指纹同步记录 5 档候选与预设。

### 3. 三格式大画布基准（补齐差距清单第 6 项）

此前只有 GIF 帧差分与 APNG 局部帧的 1024px×48 帧基准，这轮补上**流式全局色表（gifmedian）**用同一组程序化帧跑出的 `eval/global_stream_large_bench.json`，并把 `tools/compare_large_benches.py` 扩成三格式对照：

| 格式 | 体积 | 链路耗时 |
|---|---:|---:|
| APNG 局部帧 | 33,402 B | 约 0.5 s |
| GIF 帧差分 + 局部色表 | 33,791 B | 约 0.7 s |
| GIF 流式全局色表（中位切割） | **117,057 B** | **约 4 s** |

全局色表相对帧差分多 **+83,266 B / 约 +3.7 s**，代价来自「缓存全部压缩帧 + finish 时两遍解压」；压缩帧缓存仅约 0.2 MB（原始 RGBA 192 MB 的 0.1%）——**这个极高压缩率是程序化纯色块样本的特性，不代表真实美术资产**，报告口径已写明。产品结论：默认成片仍用 APNG 局部帧，目标平台不支持 APNG 时回退 GIF 帧差分；全局色表留给帧数少、色数敏感的场景。耗时随机器负载波动，以各 json 最新一次结果为准。

### 4. 顺带修掉的一处跨语言细节

权重扫描指纹的键用 Python `str(0.0)` 得 `"0.0"`，JS `String(0)` 得 `"0"`，首轮比对直接报 `reading 'length' of undefined`。改成 JS 侧 `w.toFixed(1)` 后 5 档全过。这类"看起来只是键名"的差异，正是双运行时逐项比对存在的理由。

### 5. 验证规模

单元测试 139 → **148 条**；`verify.js` 校验面扩到**三十一类**，差异 0 处；CLI 命令 16 → **17**（`borda`），且 `suggest --provider` 现支持全部 4 个 provider 与 `--weights`。

## 本轮：真实浏览器实测 → 暴露并修掉两个「真实性」问题（v0.15）

前十四轮的量化结论全部来自 Python 与 Node Worker sandbox。差距清单第 6 项一直挂着「真实浏览器端交互耗时与峰值 RSS 实测」。本轮用 Playwright 驱动真实 Chromium 以 `file://` 打开工作台，把这项清掉，并顺带暴露了两处**界面与实际路径不一致**的问题。

### 1. 真实端基准（`tools/browser_bench.js`）

通过 DOM 真实点击「导出动画」，覆盖 7 个场景（6 个 1024px + 1 个 512px 对照），同时用 CDP 采集 `Performance.getMetrics` 的 JS 堆、`Network.requestWillBeSent` 的外部请求、以及页面内 rAF 探针的最大帧间隔：

| 场景 | 耗时 | 下载体积 | rAF 最大间隔 |
|---|---:|---:|---:|
| GIF 固定色板 1024 | **1,086 ms** | 949,776 B | 16.8 ms |
| APNG 局部帧 1024 | 1,198 ms | 2,853,080 B | 16.8 ms |
| APNG 全帧 1024 | 1,373 ms | 3,449,205 B | 16.8 ms |
| GIF 帧差分 1024 | 1,755 ms | 901,890 B | 16.8 ms |
| GIF 流式全局色表 1024 | 3,972 ms | 1,242,823 B | 16.8 ms |
| GIF 八叉树 1024 | **5,674 ms** | 1,223,364 B | 16.8 ms |
| APNG 局部帧 512 对照 | 509 ms | 1,286,412 B | 16.8 ms |

**结论**：零 `http(s)/ws(s)` 外部请求（file://、blob:、data: 属本地资源）、7/7 场景成功、1024px 全部真实输出 1024px（无降级）、页面 JS 堆增长仅 1.5–2.2 MB、**rAF 最大间隔 16.8 ms**（60fps 正常）——这第一次在真实浏览器里证明「编码放在 Worker、主线程不卡、内存不随帧数线性增长」。

同时得到一个重要的**口径实证**：真实角色画面的 GIF 帧差分是 901,890 B，而 Node sandbox 里同规格程序化纯色块样本只有 33,791 B（约 27×）。此前报告反复声明「程序化样本不可外推到真实美术资产」，现在有了直接数字。

### 2. 修掉的两处真实性问题

- **状态栏过期快照**：`initWorker()` 异步发 ping，但状态栏在 ping 返回前就渲染了，于是真实浏览器里显示「Worker 未启用（主线程降级）」，而导出实际走的是 Worker 流式路径。修法：`pingResolve` 与 `worker.onerror` 在状态变化时调用 `updateStatus()`。复测后状态栏与导出路径一致（**Worker 已启用**）。这是 UI 谎报，不是能力缺失，但会直接误导用户判断降级行为。
- **降级尺寸提示错误**：`exportAnimationFallback` 会回退到 512px，但成功提示仍显示用户选的 1024px。修法：fallback 返回 `actualSize`，提示用实际尺寸并追加「降级回退」标记。本轮 7 场景均未触发降级，因此这条属于**预防性修复**，已写入合规闸门。

顺带清掉一处过时注释（帧差分抖动仍写「禁用复选框」，与 v0.13 实现不符）。

### 3. 三 voter Borda：研究后决定**不加入生产**

差距清单第 4 项剩余方向是「>2 榜 voter 或非等权动态调度」。`tools/eval_borda_voters.py` 构造第三个纯规则 voter（`adjacency`：接壤已填次数优先 + 小区域优先），把 Borda 泛化成任意榜单聚合，**只做离线研究、不改生产契约**，在 18 组评测里对比两榜等权 / 三榜等权 / 三榜偏重覆盖率：

| 最优未填率次数 | 两榜 | 三榜等权 | 三榜偏重 |
|---:|---:|---:|---:|
| 6 组 | **6** | 0 | 0 |

三榜偏重方案在 6 组里**一致不劣**，但**零次严格更优**（全部打平）；三榜等权在部分组明显更差（5 笔 k=5：0.0887 vs 0.0630）。结论写进 `eval/borda_voters_eval.json`：增加 voter 未带来收益，**不加入生产**，保持 rule+diffusion 两榜以控制契约与双运行时维护面。这与「每次扩展都编译回既有事实来源、不过度复杂化」的架构原则一致，也把这条剩余方向收敛成明确结论而非悬而未决的 TODO。

### 4. 验证规模

单元测试 148 → **153 条**；`verify.js` 校验面扩到**三十二类**，差异 0 处（新增真实浏览器基线与三 voter 结论的产物快照校验）；CLI 仍 17 个命令，浏览器基准作为独立 tools 脚本运行（需 Playwright）。

## 本轮：用「分析」推翻一个直觉，并把最后两项真实端挂账清掉（v0.16）

这轮没有加新功能，重点是**把此前所有评测的单步假设换成真实使用方式**，得到一条会改产品默认值的结论；同时补齐差距清单第 6 项剩下的两项。

### 1. 第一次做多步交互模拟

此前 33 组权重扫描、27 组 provider 对比、18 组 voter 研究，都是**单步**：从固定 n 笔起点采纳 k=5 条就结束。但真实使用是连续多轮：采纳一批 → 状态变化 → 再采纳 → …… 直到填完。`tools/eval_autopilot.py` 第一次模拟这条收敛曲线，3 个角色 seed × 7 种调度 × 最多 14 步 = **21 条模拟 / 84 步**，用未填率曲线下面积（AUC，越小越快收敛）与累计邻色继承数双指标。

| seed 42（22 可填区域） | AUC | 累计邻色 |
|---|---:|---:|
| fixed 0.0 / 0.2（纯扩散取向） | **4.0008** | 6 |
| fixed 0.5（生产默认） | 3.0475 | 3 |
| fixed 0.8 | 0.7078 | **7** |
| fixed 1.0 | **0.7056** | **7** |
| autopilot（按状态特征动态给权重） | 0.7995 | 7 |

三个角色一致：**w=0.8/1.0 始终最快收敛**（均值 AUC **0.618** vs 默认 0.5 的 **1.481**），而纯扩散取向在多步里几乎是台阶型不收敛（AUC 最高 4.0）。

### 2. 关键分析发现：单步的「权衡」在连续使用中不成立

单步评测曾给出「覆盖率与邻色继承是权衡」的直觉（v0.13 的 Pareto 前沿、v0.14 的扫描）。多步数据推翻了它：**0.8 档在 3/3 个角色上累计邻色继承都不减少**（seed 42 甚至是 7 vs 默认 3）。

原因很干净——`hybrid` 的颜色**始终继承 diffusion 完整榜**，权重只改变名次顺序、不改变颜色来源。所以在完整创作流程里，偏向覆盖率只影响"先填哪块"，不损失"颜色从哪来"。这是本轮最有价值的一条分析结论，已写入 `eval/autopilot_eval.json` 的 `coverageVsDefault.finding`。

### 3. 自适应调度：研究后仍不加入生产，但改了产品默认档

构造了两种纯规则 autopilot（按已填面积占比、剩余大区域占比、接壤潜力确定性给权重，不训练不调模型）。结果：**0/3 胜过最优固定档**；相对默认 0.5 的 3/3 次严格更优，收益**全部来自"把权重从 0.5 挪到 0.8"而非动态性本身**。三 voter 研究之后，这是第二次"主动放弃增加复杂度"。

因此产品动作是**把工作台默认档由「均衡 0.5」改为「偏向覆盖率 0.8」**（仅 UI 选中项）；算法默认 `BORDA_WEIGHTS` 仍是等权 0.5（CLI、`evaluate`、结构指纹依赖它），三档手动预设与 `off` 行为不变。`verify.js` 已同时断言"UI 默认 0.8"与"引擎默认 0.5"，防止有人误以为可以顺手改引擎默认值。

### 4. 真实浏览器进程 RSS 与 3 轮压测

`tools/browser_bench.js` 加 `--cycles N` 与 `/proc`（经 `ps`）进程树 RSS 采样，跑 **3 轮 / 21 次导出**：

- 进程树 RSS 基线 **268.1 MB** → 采样峰值 **479.9 MB**（10 进程，v0.17 复测后数值）；
- 页面 JS 堆每场景仅增长 **0.6–2.2 MB**；
- 堆趋势与 RSS 趋势均为负斜率 / 低置信（R² 0.99 与 0.12）→ `noConfidentMemoryGrowth=true`；耗时随负载波动，以 `eval/browser_bench.json` 为准；
- 21 次导出全部成功、零外部请求、rAF 最大间隔始终 **16.8 ms**。

**口径必须说清**：492 MB 是 Chromium 进程树（渲染 / GPU / zygote / crashpad 等 10 进程）的合计 RSS，大头是浏览器自身；页面 JS 堆只有约 2 MB。它是 **120 ms 间隔的采样峰值**，不是逐时刻真峰值，也不是本应用的内存占用。`tools/compare_large_benches.py` 与 `verify.js` 都加了"进程 RSS 远大于页面堆"的口径核对，防止把两者混为一谈。这是分钟级连续压测，**不等价于 8 小时长时实测**。

### 5. 验证规模

单元测试 153 → **160 条**；`verify.js` 校验面扩到**三十三类**，差异 0 处；CLI 仍 17 个命令。

## 本轮：把「能跑通」变成「拿到就能上线」（v0.17）

前面十六轮把功能、评测、真实端数据都做齐了，但落地还差两件事：**除了双击 HTML，能不能按正常产品方式部署**；以及**发布前那一堆散落在文档里的条件，能不能一键判定**。这轮补上。

### 1. 静态站点部署实测（`tools/deploy_check.js`）

用 `python3 -m http.server` 起本地静态服务，Playwright 打开 `http://127.0.0.1:<port>/web/index.html`，结果 **GO**：

| 场景 | 耗时 | 下载体积 | 与 `file://` 产物 |
|---|---:|---:|---|
| APNG 局部帧 1024 | 1,913 ms | 2,853,080 B | 字节一致 |
| GIF 帧差分 1024 | 2,455 ms | 901,890 B | 字节一致 |
| GIF 固定色板 1024 | 1,445 ms | 949,776 B | 字节一致 |
| APNG 局部帧 512 | 642 ms | 1,286,412 B | 字节一致 |

**Worker 在 http origin 下同样启用**、零**外部**网络请求（同源 7 次请求属部署自身）、4 场景全部真实输出所选尺寸、页面无错误。http 耗时约为 `file://` 的 1.2–1.5×，属同源资源加载开销；产物字节完全一致，证明两种环境走的是同一套编码链路。

过程中发现并修掉一个真实部署才会暴露的小问题：浏览器自动请求 `/favicon.ico` 导致 404 控制台错误。加一行 `<link rel="icon" href="data:,">` 即可，零请求、零新增文件。

**部署前提**：任意静态托管（nginx / 对象存储 / CDN / Pages）上传 `web/` 整目录（保持相对路径）即可；**无构建步骤、无服务端逻辑、无运行时依赖**，`registry.js` 与 `worker_bundle.js` 已内联，无需改写。Python 侧只有离线 CLI / 评测工具需要 Pillow + numpy。

### 2. 一键落地验收（`python cli.py release`）

`tools/release_check.py` 把 README 与合规清单里的发布条件变成 **19 项可执行 go/no-go**（`--quick` 14 项），输出 `eval/release_check.json`（完整模式 19 项）：

- **静态与依赖**（4 项）：必需文件清单、Pillow/numpy 可导入、**前端零网络调用静态扫描**（禁 `fetch`/XHR/WebSocket/外部 script/CDN 导入，SVG 命名空间字面量白名单）、零神经网络/云端推理关键字；
- **产物与决策**（10 项）：结构指纹、27 组 provider、33 组权重扫描、三 voter 结论、21 条多步模拟、3 轮 / 21 次真实端压测、部署实测、默认档双向断言、许可 BOM 发布阻断项、静态交付物体积（当时按 5 个主文件统计 292.6 KB，**v0.18 已修正为 7 文件 / 379.8 KB**）；
- **执行链**（5 项）：资产/Worker 构建链（2 步）、单元测试、双运行时一致性校验、CLI 冒烟。

许可闸门这次改成用生产口径 `usage_summary()`：基础库无阻断，扩展库能正确识别 `pack_outfit_atelier` 非商用并生成 blocker——不是"没有阻断项"就算通过，而是**门禁确实能拦下**不该发布的内容。

`--quick` 跳过执行链（14 项，约 1 s），完整模式跑全链（19 项，约 30 s），任一 FAIL 即 `NO-GO` 并返回非零退出码，可直接接 CI。

### 3. 落地使用路径（三步）

1. **本地体验**：双击 `web/index.html`；或 `python3 -m http.server` 后访问 `web/index.html`。
2. **部署上线**：上传 `web/` 整目录到静态托管；无需 npm、无需构建、无需后端。
3. **发布前**：`python cli.py release` → `GO` 才发版；改过资产/引擎先跑 `python3 web/build_registry.py`、`python3 tools/build_worker.py`、结构指纹、`node web/verify.js`。

产物边界不变：PNG / 分层 SVG / GIF / APNG / 角色 JSON / 许可 BOM；不生成 `.psd` / `.moc3`。

### 4. 验证规模

单元测试 160 → **166 条**；`verify.js` 校验面扩到**三十四类**，差异 0 处；CLI 命令 17 → **18**（`release`）。一键验收 **19/19 GO**。

## 本轮：手机能用、刷新不丢、上传即上线（v0.18）

v0.17 解决了"能不能部署"，这轮解决"部署完普通人能不能用"，三处都是真实使用缺口。

### 1. 手机竖屏适配 + 触屏实测

此前布局只到 `@media(max-width:1150px)` 的两栏，手机 390px 下会挤成两个约 180px 的窄栏。新增 `@media(max-width:760px)` 单栏规则：画布按容器等比缩放（`width:100%` + `aspect-ratio:1/1`）、按钮与滑杆收紧、卡片留白调整。**只作用于窄屏**，桌面布局与渲染分辨率不变。

`tools/mobile_check.js` 用 Playwright 模拟 390×844 / DPR 2 触屏设备，以 `file://` 打开实测 → **GO**：

- 单栏、无横向溢出、画布 CSS **352px**（属性仍 512px）、正方形且未超出容器；
- Worker 已启用、零外部请求、页面无错误；
- **区域上色落笔成功**——证明 CSS 缩放后 `getBoundingClientRect` 坐标换算仍正确；
- APNG 帧差分 1024px 导出成功（约 1.8 s / 2,853,080 B），与桌面产物字节一致。

### 2. 本机存档：刷新不再丢角色

`localStorage` 存 `{version, ch, provider, weight, suggestOn}`，三个按钮：保存本机 / 恢复本机 / 清除存档。恢复时先过 `A.validate(reg, d.ch)` 闸门，非法存档不会弄坏当前状态；`file://` 下若浏览器禁用存储会明确提示而不是静默失败。存档**纯前端、不联网、不上传**，只存角色状态与建议位档位（动画 clip 与部件包不入库，避免存档与资产库版本耦合）。实测"保存 → 随机换角色 → 恢复 → 清除"四步全通过，seed 正确回到存档值。

### 3. `dist/`：可直接上传的发布目录

`tools/build_dist.py` 从 `index.html` **解析 `<script src>` 自动收集依赖**，逐字节复制到 `dist/`，并生成 `manifest.json`（每个文件的字节数 + SHA256、版本哈希、部署前提）与 `DEPLOY.md`。`--check` 只校验不写盘，供 CI 与发布闸门调用。

这里顺带修正了一个口径错误：v0.17 说"5 个运行时文件 292.6 KB"，是手写清单漏了 `registry_extended.js` 与 `packs.js`。**真实是 7 个文件 / 388,939 B（379.8 KB）**。改为解析式收集后，以后加脚本不会再漏。

`dist/` 只含运行时文件与两份说明，不含测试、评测工具或 Python 代码；无构建/转译/压缩改写，产物与 `web/` 源文件逐字节一致，可用 manifest 的 SHA256 逐项复核。

### 4. 发布闸门扩到 21 项

`release_check` 新增三项断言：手机竖屏实测 GO、发布目录与源码逐字节一致、静态交付物完整且轻量（改读 dist manifest）。完整模式 **21/21 GO**，`--quick` 16 项约 1 s。合规清单同步写明：`dist/` 是唯一发布目录，改过 `web/` 必须重跑 `build_dist.py`。

### 5. 验证规模

单元测试 166 → **173 条**；`verify.js` 校验面扩到**三十五类**，差异 0 处；CLI 仍 18 个命令（新增能力是 tools 脚本与前端功能，未扩大 CLI 面）。

## 本轮：实测对象对齐发布对象、降级路径与 CI 闭环（v0.19）

这轮先修一个"文档说一套、实测测另一套"的矛盾，再补一个从未在真实浏览器跑过的场景，最后把闸门接进 CI。

### 1. 部署实测改为测 `dist/`

合规清单从 v0.18 起写「`dist/` 是唯一发布目录」，但 `deploy_check.js` 一直打开 `/web/index.html`——**实测对象与发布对象不一致**。本轮把主 URL 改为 `/dist/index.html`，并新增一次 `/web/index.html` 等价性对照：同一静态服务下跑 `apngdelta1024`，两边产物 **2,853,080 B 完全一致**，证明"逐字节复制"在真实 http 托管下也成立，不只是磁盘上一致。

实测 GO：Worker 已启用、零外部请求、页面无错误、4 场景全尺寸输出；同源请求 14 次（含对照页）。部署清单同步改成"上传 `dist/` 整目录，不要上传 `web/` 或源码目录"。

### 2. 降级路径终于跑过真实浏览器

此前所有真实端实测都是 **Worker 已启用**；降级路径（主线程一次性编码 + 512px 回退 + 建议位主线程降级）只在合规文档里写过。`tools/fallback_check.js` 在页面脚本执行前屏蔽 `window.Worker`，模拟老浏览器 / CSP 限制 / 隐私模式：

| 场景 | 耗时 | 体积 | 输出 |
|---|---:|---:|---|
| APNG 全帧（选 1024） | 1,166 ms | 1,500,344 B | 512px |
| GIF 帧差分（选 1024） | 1,000 ms | 364,469 B | 512px |
| GIF 中位切割（选 1024） | 1,040 ms | 538,840 B | 512px |

三项都正确回退 512px、状态栏诚实显示"Worker 未启用（主线程降级）"、**区域上色落笔成功**、建议位走主线程降级、零外部请求、页面无错误 → GO。

**抓到并修掉一处真实性问题**：降级时成功提示仍带"流式帧差分 / 流式全局色表"，但实际走的是主线程一次性编码——和 v0.15 修过的状态栏过期快照是同一类"界面谎报实现路径"。现在按实际路径分支：进度提示改"主线程降级：一次性编码（自动回退 512px）…"，成功标签改"帧差分（一次性）· 主线程编码"等，并加 `noStreamClaim` 断言禁止再出现"流式/Worker/局部帧"字样。

### 3. CI 真正接上闸门

`tools/ci.sh`（8 步，任何 bash+Python+Node 流水线可用）与 `.github/workflows/ci.yml` 调用同一套命令，判据唯一为 `python cli.py release`。同时新增 `tools/browser_env.js` 统一浏览器路径解析：`CHROME_PATH` → 系统 Chromium → Playwright 自带浏览器，解决"GitHub Actions 装的是自带 Chromium、脚本却写死 `/usr/local/bin/chromium`"的落地坑；四个实测脚本都改为引用它。`SKIP_BROWSER_TESTS=1` 可跳过浏览器实测沿用仓库产物。首跑 `ci.sh` 还暴露两处**产物顺序依赖**：`verify.js` 与单测硬卡验收快照项数，而 CI 中该快照此时还是上一次 `--quick` 的 18 项，导致"全 GO 却判 FAIL"。已改为按 mode 区分项数、只判 GO 与全项通过；复跑 `bash tools/ci.sh` **exit=0**，完整模式 23/23 GO。

### 4. 验证规模

发布闸门 21 → **23 项**（`--quick` 18 项），完整模式 **23/23 GO**；单元测试 173 → **178 条**；`verify.js` 校验面扩到**三十六类**，差异 0 处；CLI 仍 18 个命令。

## 本轮：角色能"再用回来"，还能零网络分享（v0.20）

前面十九轮把功能、评测、部署、降级、CI 都做齐了，但有个明显的产品缺口：**能导出角色 JSON，却没有任何办法把成品再用回来**，也没有分享形态。这轮补成闭环，且严格不引入网络或后端。

### 1. 角色 JSON 导入

新增「导入角色 JSON」按钮。解析后先过 `A.validate(reg, obj)` 闸门：schema、assetVersion、槽位/部件存在性、兼容规则、色板、必填槽位、参数快照逐项校验；任一项不过就**拒绝且不覆盖当前状态**。实测"导出 char-4242 → 随机换角色 → 把导出文件喂回导入"完整还原。

顺带修了一处 UI 真实性问题：随机生成后 `#seed` 输入框不跟随实际角色，导致"显示 4242、实际已是别的角色"。现在 `syncAll()` 统一把输入框同步为 `ch.seed`，撤销/重做/导入也都一致。

### 2. URL hash 分享链接（零请求、零后端）

「生成分享链接」把角色 JSON 用 UTF-8 → base64url 编码进 `#c=<...>`，填入只读输入框供复制；页面加载时读 hash 还原，同样过校验闸门。「清除链接」用 `history.replaceState` 去掉 hash，`file://` 下被拒时降级为 `location.hash=''`，都不产生请求。

实测（`tools/share_check.js`，真实 Chromium + http 静态托管 + `file://` 双环境）：

| 检查 | 结果 |
|---|---|
| hash 体积 | **1,073 B**（无压缩、无服务端存储） |
| 生成 → 新标签打开 | 还原 char-4242，状态栏一致 |
| `file://` 下同一 hash | 同样还原 |
| 非法 hash（`bm90LWpzb24`） | 提示「分享链接无效」，页面仍 `校验 PASS` |
| 不兼容角色（伪造部件 id） | 提示「未知部件」被拒，当前状态不被覆盖 |
| 外部网络请求 / 页面错误 | 0 / 0 |

这里有个刻意的产品取舍：链接只含状态、不含资产。所以**分享双方必须使用同一资产库版本**，否则 `validate` 会明确拒绝而不是静默出错——与本机存档不存部件包是同一条设计原则。

### 3. 闸门与 CI

`release_check` 新增「角色复用闭环实测 GO」断言（`--quick` 19 项 / 完整 **24 项**）；`tools/ci.sh` 加入 `node tools/share_check.js`；`bash tools/ci.sh` 端到端 **exit=0、24/24 GO**。

### 4. 验证规模

单元测试 178 → **183 条**；`verify.js` 校验面扩到**三十七类**、差异 0 处；CLI 仍 18 个命令、dist 仍 7 个运行时文件（384.2 KB）。

## 本轮：从「一次一个」到「一次看多个，选中再编辑」（v0.21）

前面二十轮把角色生成做成了可复现的单次采样，但创作时用户只能靠「🎲 随机生成」一次看一个、不满意再点一次。这轮补上**变体探索**，把"抽卡"变成"看板选片"，仍然零模型、零网络。

### 1. 确定性候选序列，跨运行时同构

`variantSeeds(base, n)` 用 32 位 LCG + 序号扰动派生候选 seed：`Math.imul` 取低 32 位等价于 Python 的 `& 0xFFFFFFFF`，因此 **JS/Python 候选序列可逐项比对**（`verify.js` 用 3 组 base/n 在 Node 沙盒里直接调用纯函数校验，不依赖实测脚本回传值）。联系表布局（格数、每格坐标、尺寸）同样同构。

角色内容仍由各运行时既有的确定性生成器采样，只比对结构量与 seed 序列、不比对参数快照值——延续项目一贯口径（JS 用 FNV-1a、Python 用 SHA256）。

### 2. 变体板与联系表

工作台新增卡片：选 4/8/12 个候选 → 生成缩略图网格（每格按矢量重绘 128px，不做位图放大）→ 点击格子经 `A.validate` 闸门采纳为当前角色 → 可导出联系表 PNG。CLI `python cli.py variants --seed 4242 --n 8` 生成同样的候选集、512×256 联系表与量化评测。

**量化结论**：8 个候选部件组合 **8/8 唯一**、配色 8/8 唯一、校验错误 **0**、近似重复对 0；变体间 dHash 汉明距离均值 **10.0**（最小 2 / 最大 16），跨角色基线 12.23。

这里要诚实说清收益边界：变体间感知距离与"直接换一个角色"是同一量级且略小，说明变体板提升的是**一次看多个、选中再编辑的选择效率**，而不是画风或身份跨度；与"组合空间 413 万但视觉质量不涨"的既有结论一致。它没有、也不会绕开资产供给这个真瓶颈。

### 3. 陈旧变体板口径

变体板只围绕**生成时**的角色。换角色（随机 / 撤销 / 导入 / 分享还原 / 采纳变体）后，`syncAll()` 会把它标为 `stale` 并提示「角色已变更；当前板基于 char-X，请重新生成」，不会冒充当前角色的候选。这是刻意加的口径保护——和 v0.15 状态栏、v0.19 降级提示、v0.20 seed 输入框属于同一类"界面必须反映实际状态"的问题，这次在实现阶段就堵住，并用实测断言 `staleTagged` 固定下来。

### 4. 真实浏览器实测

`tools/variants_check.js`（http 静态托管 + 手机视口）→ GO：

| 检查 | 结果 |
|---|---|
| 联系表 canvas | 512×256、38,015 非白像素、提示「8 个候选 / 部件组合唯一 8/8」 |
| 跨运行时 | seed 序列与联系表布局逐项一致 |
| 采纳 | 点第 3 格 → char-3814612217，seed 输入框与状态栏一致，陈旧标注出现 |
| 重建 / 12 格 | 基于新角色重建正确；512×384 |
| 联系表导出 | 真实 PNG 512×384 / 75,804 B |
| 手机 390px | CSS 344px / 属性 512px，缩放后点击换算正确、无横向溢出 |
| 外部请求 / 页面错误 | 0 / 0 |

### 5. 闸门与 CI

`release_check` 新增「变体探索实测 GO」；`tools/ci.sh` 加入 `python cli.py variants --seed 4242 --n 8` 与 `node tools/variants_check.js`。`bash tools/ci.sh` 端到端 **exit=0、25/25 GO**（quick 20 项）。

验证规模：单测 183 → **190 条**；`verify.js` 校验面扩到**三十八类**、差异 0 处；CLI 命令 18 → **19**（`variants`）；dist 仍 7 个运行时文件（389.8 KB）。

## 导出格式与边界

| 格式 | 内容 | 用途 |
|---|---|---|
| PNG | 合成预览 | 分享/预览 |
| SVG | 分层 `<g>`，路径可编辑 | 矢量再编辑 |
| 分层 PNG + `layers_manifest.json` | 每层独立 RGBA、层序、许可 | 美术工作流 |
| 角色 JSON | 完整参数快照 | 版本化/复现 |
| 线稿 PNG / 区域高亮 PNG | 闭合边界 / 连通域编号 | 上色输入与交互 |
| `_psd_layer_order.json` | 层名/层序/不透明度 | 供导入设计软件 |
| `_live2d_desc.json` | 层序/锚点/参数描述 | 供 Cubism Editor 人工绑定 |
| `_license_bom.csv` | 按角色**实际使用**的部件逐行生成（含包与授权范围） | 导出物携带资产许可证摘要 |
| `packs_license_bom.csv` | 按部件包粒度生成 | 创作者生态与授权闸门 |
| `.gif` / `frames/*.png` / `clip.json` | 参数动画的帧序列与关键帧时间轴 | 表情/姿态动画与再编辑 |
| `.png`（APNG）/ `.gif`（Web 端） | 端侧自行编码的多帧动画，流式导出支持 1024px | 可直接使用的动画文件 |
| `_pose.json` | 姿态预设过渡的参数快照 | 曲线驱动的可复现记录 |

**不生成** `.psd` 二进制与 `.moc3` 模型数据：前者需专有格式实现，后者需 SDK 与商业授权。
原型只交付层序与锚点语义描述，把最后一步留给专业编辑器，符合报告里「完整可编辑 Live2D 工程自动生成不宜作为 MVP 承诺」的判断。

## 规则上色的真实局限

`extract_lineart` 基于合成图颜色跳变，抗锯齿会产生细碎区域（示例中 55 个区域、33 个碎区）；
`colorize` 按连通域填充，结构上不会越界，但小区域（发丝、虹膜高光、褶皱）会被忽略，
需要人工笔触或后续接入轻量上色模型。这正是报告 TC-13（细密线条漏色率）、
TC-15（半透明/渐变区域豁免）描述的场景，不是待修复的 bug，而是 A 类路线的能力边界。

## 评测与合规

- `eval/metrics.py` 对应报告 12 项指标中可测的部分；ID-Cos（需人脸嵌入）与 8 小时稳定性标注 N/A。
- `node web/verify.js` 校验 Python 与 JS 两个运行时对同一份契约的解读一致，防止契约漂移。
- `compliance/license_bom_template.csv`：代码/权重/数据三行分列的 license BOM 模板（含 Tag2Pix 反例行）。
- `compliance/asset_intake_checklist.md`：素材入库六道闸门、内容审核与申诉机制、CI 回归建议。

## 扩展点

1. 用 ONNX 小模型实现同签名 provider 替换规则基线（接口已就位，模型未接入），关闭时主流程仍可用；diffusion 与 hybrid（Borda 融合）已作为第二、第三个纯规则 provider 提供；v0.14 已把权重做成可调并完成 11 档扫描 / Pareto 前沿；v0.15 对 >2 榜 voter 做了 18 组离线研究，结论为零次严格更优、不加入生产。v0.16 已用 21 条多步模拟研究非等权动态调度，结论为零收益、不加入生产，改为把产品默认档由 0.5 调到 0.8。该方向已收敛，无需继续。
2. 网格层的纹理 UV、蒙皮与 `.moc3` / VRM 导出适配器（已有开放格式分层 SVG 动画作替代交付，但无纹理与权重蒙皮）。
3. 局部帧色表（GIF 帧差分模式）的抖动 / 误差扩散、1024px 大画布上四种 GIF 模式与 APNG 局部帧的浏览器端耗时与内存基准（当前为 Node Worker sandbox 样本）。
4. 8 小时长时稳定性实测与真实 ID-Cos 评测（当前为短时基线 + **带置信度判定的外推** + tracemalloc 归因 + 结构/感知哈希）。
5. 更丰富的 `mouthOpen` 美术资产（当前仅 2 个几何演示部件）；跨视角一致性需新资产结构。
6. 三格式大画布基准、真实 Chromium 7 场景基准、浏览器进程树 RSS 峰值与 3 轮 / 21 次导出压测均已补齐；仍待 8 小时级长时实测；Lottie 导出适配器（需引入播放器运行时，与零依赖约束冲突，暂无计划）。
6. 参数层继续扩展时，需为新参数补资产图元 morph 与跨运行时几何闸门（v0.9 已给出可扩展范式）。

> 示例部件库为本项目原创几何图元（CC0-1.0），仅用于原型演示；
> 商用产品的资产供给、创作者生态与授权体系需按报告第十一、十三章另行建设。

## 相关项目

- [code2video](https://github.com/johboby/code2video) — 写清楚想要什么视频，自动安排镜头旁白字幕配乐并出片
- [lac-reference](https://github.com/johboby/lac-reference) — LAC（Layers as Code）图像编辑规格的可运行参考实现
- [shuangxian-web-prototype](https://github.com/johboby/shuangxian-web-prototype) — 面向弱势场景的非视觉辅助双线原型

## 联系与交流

- **公众号**：揽月界（企业介绍与产品动态）
- **邮箱**：samhoclub@163.com
- **微信**：cy321one
- **博客**：https://johboby.github.io/lanyuejie-blog/
- **问题反馈**：提交 [Issues](https://github.com/johboby/anime-avatar-studio/issues)，或通过邮箱/微信联系
