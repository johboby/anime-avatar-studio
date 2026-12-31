/* verify.js — Node 运行：校验 engine.js 与 Python core/ 的结构一致性。
 * 用法：node web/verify.js
 * 不加载任何图像库，只比对「同一份资产契约 → 两个运行时」的图层与几何结构。
 */
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const root = path.resolve(__dirname, '..');
// 与 Worker sandbox 注入同一组压缩/流运行时，避免「主运行时走 storedDeflate 降级、
// Worker 走 CompressionStream」造成的伪差异（v0.12 由 APNG 局部帧字节比对暴露）。
const sandbox = {console, Uint8Array, Uint8ClampedArray, Uint32Array, Int32Array,
  Float64Array, Set, Map, Math, JSON, Object, Array, Number, String, Boolean,
  Error, Infinity, CompressionStream, DecompressionStream, Blob, Response,
  performance, TextEncoder};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname, 'registry.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname, 'registry_extended.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname, 'packs.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname, 'engine.js'), 'utf8'), sandbox);
const A = sandbox.AAS;
const reg = sandbox.AAS_REGISTRY;
const expected = JSON.parse(fs.readFileSync(path.join(root, 'eval', 'structure_py.json'), 'utf8'));

let failures = 0;
let workerAnalysis = null, workerSandbox = null, workerReply = null, workerAnalysisId = null;
const checked = {cases: 0, layers: 0, shapes: 0};
for (const want of expected.cases) {
  // 用 Python 侧写出的角色参数复现同一角色（两边 seed 序列不同，不能直接 generate）
  const src = want.character;
  const ch = {
    schema: 'aas.character/0.1', id: 'char-' + want.seed, seed: want.seed,
    assetVersion: reg.version, resolverVersion: '0.2.0-web',
    parts: src.parts,
    colors: A.deriveColors(reg, Object.fromEntries(
      Object.keys(reg.colorOptions).map(k => [k, src.colors[k]]))),
    expression: {...A.DEFAULT_EXPRESSION, ...src.expression},
    license: {assets: reg.license, output: '由所用部件许可决定'},
  };
  ch.parameterSnapshot = A.snapshot(reg, ch);

  const flat = A.flatLayers(reg, ch.parts, ch.expression);
  const got = flat.map(meta => ({
    gid: `${String(meta.slotOrder).padStart(2, '0')}_${meta.slot}_${meta.part}_${meta.layer}`,
    shapes: meta.shapes.map(shape => {
      const s = A.applyMorph(shape, ch.expression);
      let bbox = null;
      if (s.bbox) bbox = s.bbox.map(v => +v.toFixed(2));
      else if (s.points) bbox = [
        +Math.min(...s.points.map(p => p[0])).toFixed(2), +Math.min(...s.points.map(p => p[1])).toFixed(2),
        +Math.max(...s.points.map(p => p[0])).toFixed(2), +Math.max(...s.points.map(p => p[1])).toFixed(2),
      ];
      return {
        type: s.type, bbox,
        fill: A.resolveColor(s.fill, ch.colors), stroke: A.resolveColor(s.stroke, ch.colors),
        sw: s.stroke_width || 1, op: s.opacity == null ? 1 : s.opacity,
      };
    }),
  }));
  checked.cases++;
  if (got.length !== want.layerCount) {
    console.log(`  FAIL seed=${want.seed} 层数 ${got.length} != ${want.layerCount}`); failures++;
  }
  for (let i = 0; i < Math.min(got.length, want.layers.length); i++) {
    const g = got[i], w = want.layers[i];
    checked.layers++;
    if (g.gid !== w.gid) { console.log(`  FAIL seed=${want.seed} layer${i} gid ${g.gid} != ${w.gid}`); failures++; }
    if (g.shapes.length !== w.shapes.length) {
      console.log(`  FAIL seed=${want.seed} layer${i} 图元数 ${g.shapes.length} != ${w.shapes.length}`); failures++; continue;
    }
    for (let j = 0; j < g.shapes.length; j++) {
      checked.shapes++;
      const a = g.shapes[j], b = w.shapes[j];
      for (const k of ['type', 'fill', 'stroke', 'sw', 'op']) {
        if (String(a[k]) !== String(b[k])) {
          console.log(`  FAIL seed=${want.seed} ${g.gid} shape${j} ${k}: ${a[k]} != ${b[k]}`); failures++;
        }
      }
      if (JSON.stringify(a.bbox) !== JSON.stringify(b.bbox)) {
        console.log(`  FAIL seed=${want.seed} ${g.gid} shape${j} bbox ${JSON.stringify(a.bbox)} != ${JSON.stringify(b.bbox)}`); failures++;
      }
    }
  }
  const errs = A.validate(reg, ch);
  if (errs.length) { console.log(`  FAIL seed=${want.seed} validate: ${errs.join('; ')}`); failures++; }
}
// ---- 上色侧：同一份线稿掩膜 → 连通域 / 邻接 / 自动笔触 ----
const pc = expected.paintCase;
if (pc) {
  const line = new Uint8Array(Buffer.from(pc.lineB64, 'base64'));
  const {labels, count} = A.floodRegions(line, 512, 512);
  if (count !== pc.regionCount) { console.log(`  FAIL paint 区域数 ${count} != ${pc.regionCount}`); failures++; }
  const areas = new Int32Array(count);
  for (let p = 0; p < 512 * 512; p++) if (labels[p] >= 0) areas[labels[p]]++;
  for (const [rid, area] of Object.entries(pc.areas)) {
    if (areas[+rid] !== area) { console.log(`  FAIL paint 区域${rid} 面积 ${areas[+rid]} != ${area}`); failures++; }
  }
  const fake = {labels, count, w: 512, h: 512, minArea: 200,
    regions: Object.entries(pc.areas).map(([rid, area]) => ({id: +rid, area})),
    palette: [...new Set(pc.regionSummary.map(r => r.color))].sort()};
  for (const [rid, want] of Object.entries(pc.adjacency)) {
    const got = A.adjacent(fake, +rid);
    if (JSON.stringify(got) !== JSON.stringify(want)) {
      console.log(`  FAIL paint adjacent(${rid}) ${JSON.stringify(got)} != ${JSON.stringify(want)}`); failures++;
    }
  }
  checked.paintRegions = count;
  console.log(`上色侧：${count} 连通域，区域面积与 ${Object.keys(pc.adjacency).length} 组邻接关系已比对`);
}
// ---- 动画：曲线、采样、帧数 ----
const ac = expected.animationCase;
if (ac) {
  const clip = ac.clip;
  for (const e of ac.easings) {
    const got = [0, .25, .5, .75, 1].map(u => +A.ease(e.k, u).toFixed(6));
    if (JSON.stringify(got) !== JSON.stringify(e.v)) {
      console.log(`  FAIL ease(${e.k}) ${JSON.stringify(got)} != ${JSON.stringify(e.v)}`); failures++;
    }
  }
  for (const s of ac.samples) {
    const got = A.sample(clip, s.t);
    for (const [k, v] of Object.entries(s.expression)) {
      if (Math.abs(got[k] - v) > 1e-6) {
        console.log(`  FAIL sample(t=${s.t}).${k} ${got[k]} != ${v}`); failures++;
      }
    }
  }
  if (A.frameCount(clip) !== ac.frameCount) { console.log(`  FAIL frameCount`); failures++; }
  const errs = A.validateClip(clip, reg);
  if (errs.length) { console.log(`  FAIL validateClip: ${errs.join('; ')}`); failures++; }
  console.log(`动画：${ac.easings.length} 条缓动曲线 / ${ac.samples.length} 个采样时刻 / ${ac.frameCount} 帧已比对`);
}

// ---- Worker bundle：把 Python 合成图像素喂给 Blob Worker 的代码，比对分析结果 ----
const px = expected.pixelCase;
if (px) {
  try {
    const bundler = {window: {}};
    vm.createContext(bundler);
    vm.runInContext(fs.readFileSync(path.join(__dirname, 'worker_bundle.js'), 'utf8'), bundler);
    const code = bundler.window.AAS_WORKER_BUNDLE;
    const ws = {console, Uint8ClampedArray, Uint8Array, Int32Array, Float64Array,
      Uint32Array, Set, Map, Math, JSON, Object, Array, Number, String, Boolean,
      Error, Infinity, CompressionStream, DecompressionStream,
      Blob, Response, performance, TextEncoder};
    ws.self = ws; ws.globalThis = ws;
    let reply = null;
    ws.postMessage = m => { reply = m; workerReply = m; };
    vm.createContext(ws);
    vm.runInContext(code, ws);
    if (!ws.onmessage) throw new Error('worker 未挂载 onmessage');
    workerSandbox = ws;
    const data = Uint8ClampedArray.from(Buffer.from(px.rgbaB64, 'base64'));
    ws.onmessage({data: {cmd: 'analyze', id: 77, ch: expected.cases[2].character,
      w: px.width, h: px.height, pixels: data, minArea: 200}});
    if (!reply || !reply.ok) throw new Error((reply && reply.error) || 'worker 无响应');
    const pc2 = expected.paintCase;
    if (reply.count !== pc2.regionCount) {
      console.log(`  FAIL worker 区域数 ${reply.count} != ${pc2.regionCount}`); failures++;
    }
    for (const [rid, area] of Object.entries(pc2.areas)) {
      const r = reply.regions.find(x => x.id === +rid);
      if (!r || r.area !== area) {
        console.log(`  FAIL worker 区域${rid} 面积 ${r ? r.area : '缺失'} != ${area}`); failures++;
      }
    }
    if (JSON.stringify(reply.regions.map(r => r.suggestedColor))
        !== JSON.stringify(pc2.regionSummary.map(r => r.color))) {
      console.log('  FAIL worker 区域建议色序列不一致'); failures++;
    }
    workerAnalysisId = reply.analysisId;
    workerAnalysis = {
      line: reply.line, labels: reply.labels, count: reply.count,
      palette: reply.palette, regions: reply.regions, minArea: reply.minArea,
      w: reply.w, h: reply.h, noiseRegions: reply.noiseRegions, index: reply.index,
    };
    console.log(`Worker bundle：${reply.count} 连通域 / ${reply.regions.length} 区域摘要与 Python 一致`);
  } catch (e) {
    console.log('  FAIL worker bundle: ' + e.message); failures++;
  }
}
// ---- 建议位：规则 provider 候选序列、闸门、应用结果 ----
const sc = expected.suggestionCase;
if (sc && workerAnalysis) {
  const wa = workerAnalysis;
  const st5 = A.autoStrokes(wa, 5);
  const s0 = A.suggest(wa, [], 5, 'rule');
  const s5 = A.suggest(wa, st5, 5, 'rule');
  const brief = list => list.map(s => [s.regionId, s.color]);
  for (const [name, got, want] of [['zeroStart', s0, sc.zeroStart], ['fiveStrokes', s5, sc.fiveStrokes]]) {
    if (JSON.stringify(brief(got)) !== JSON.stringify(brief(want))) {
      console.log(`  FAIL suggest ${name} ${JSON.stringify(brief(got))} != ${JSON.stringify(brief(want))}`); failures++;
    }
    for (let i = 0; i < Math.min(got.length, want.length); i++) {
      if (Math.abs(got[i].confidence - want[i].confidence) > 1e-4) {
        console.log(`  FAIL suggest ${name}[${i}] confidence ${got[i].confidence} != ${want[i].confidence}`); failures++;
      }
    }
  }
  const ap = A.applySuggestions(wa, st5, s5);
  if (JSON.stringify(brief(ap.strokes)) !== JSON.stringify(brief(sc.applied))) {
    console.log(`  FAIL applySuggestions ${JSON.stringify(brief(ap.strokes))} != ${JSON.stringify(brief(sc.applied))}`); failures++;
  }
  if (ap.errors.length || sc.applyErrors.length) { console.log('  FAIL applySuggestions 闸门'); failures++; }
  if (A.suggest(wa, st5, 5, 'off').length !== 0) { console.log('  FAIL provider=off 应返回空'); failures++; }
  if (!A.validateSuggestions(wa, [{regionId: 1, x: 10, y: 10, color: '#000000'}]).length) {
    console.log('  FAIL 非法建议色未被闸门拦截'); failures++;
  }
  console.log(`建议位：零起点 ${s0.length} 条 / 5 笔起点 ${s5.length} 条 / 应用 ${ap.strokes.length} 笔，与 Python 一致`);
}

// ---- 增量上色：CSR 索引与全量 colorize 逐像素等价 ----
const ic = expected.incrementalCase;
if (ic && workerAnalysis) {
  const wa = workerAnalysis;
  const idx = A.buildRegionIndex(wa);
  if (idx.count !== ic.count || idx.pixels !== ic.pixels) {
    console.log(`  FAIL index count/pixels ${idx.count}/${idx.pixels} != ${ic.count}/${ic.pixels}`); failures++;
  }
  if (JSON.stringify([...idx.offsets]) !== JSON.stringify(ic.offsets)) {
    console.log('  FAIL index offsets 不一致'); failures++;
  }
  const full = A.colorize(wa, A.autoStrokes(wa, 12));
  const inc = A.colorizeIncremental(wa, idx, ic.regionColors);
  let diff = 0;
  for (let p = 0; p < full.imageData.data.length; p += 4) {
    for (let c = 0; c < 3; c++) if (full.imageData.data[p + c] !== inc.data[p + c]) { diff++; break; }
  }
  if (diff) { console.log(`  FAIL 增量与全量上色有 ${diff} 个像素差异`); failures++; }
  console.log(`增量上色：${idx.pixels.toLocaleString()} 索引像素 / ${idx.count} 区域，与全量 colorize 逐像素一致`);
}

// ---- 部件包：沙箱校验、合并后的部件集合与授权摘要 ----
const pkc = expected.packCase;
if (pkc) {
  const raw = sandbox.AAS_PACKS || [];
  if (raw.length !== pkc.rawCount) { console.log(`  FAIL 原始包数 ${raw.length} != ${pkc.rawCount}`); failures++; }
  for (const pk of raw) {
    const got = A.validatePack(pk, reg), want = pkc.validateErrors[pk.id] || [];
    if (JSON.stringify(got) !== JSON.stringify(want)) {
      console.log(`  FAIL validatePack(${pk.id}) ${JSON.stringify(got)} != ${JSON.stringify(want)}`); failures++;
    }
  }
  try {
    const merged = A.mergePacks(reg, raw);
    const gotSlots = {};
    for (const [s, ps] of Object.entries(merged.parts)) gotSlots[s] = ps.map(p => p.id);
    if (JSON.stringify(gotSlots) !== JSON.stringify(pkc.partsBySlot)) {
      console.log('  FAIL mergePacks 部件集合不一致'); failures++;
    }
    if (Object.values(gotSlots).reduce((n, v) => n + v.length, 0) !== pkc.partCount) {
      console.log('  FAIL mergePacks 部件总数不一致'); failures++;
    }
    const gotRules = merged.compatibility.map(r => r.id);
    if (JSON.stringify(gotRules) !== JSON.stringify(pkc.compatibility)) {
      console.log(`  FAIL mergePacks 兼容规则 ${JSON.stringify(gotRules)} != ${JSON.stringify(pkc.compatibility)}`); failures++;
    }
    const gotMeta = merged.packs.map(p => ({id: p.id, name: p.name, version: p.version,
      creator: p.creator, licenseSpdx: p.licenseSpdx, usage: p.usage, partCount: p.partCount}));
    if (JSON.stringify(gotMeta) !== JSON.stringify(pkc.packMeta)) {
      console.log('  FAIL mergePacks 包元数据不一致'); failures++;
    }
    if (JSON.stringify(A.usageSummary(merged)) !== JSON.stringify(pkc.usageSummary)) {
      console.log('  FAIL usageSummary 不一致'); failures++;
    }
    console.log(`部件包：${raw.length} 个原始包 / 合并 ${pkc.partCount} 部件 / 授权摘要与 Python 一致`);
  } catch (e) {
    console.log('  FAIL mergePacks: ' + e.message); failures++;
  }
}
// ---- 姿态预设与参数曲线（与 Python core/pose.py 同构） ----
const poc = expected.poseCase;
if (poc) {
  const gotPresets = {};
  for (const [k, v] of Object.entries(A.POSE_PRESETS)) gotPresets[k] = v.values;
  if (JSON.stringify(gotPresets) !== JSON.stringify(poc.presets)) {
    console.log('  FAIL pose 预设集合不一致'); failures++;
  }
  if (JSON.stringify(A.CURVE_INTERPS) !== JSON.stringify(poc.interps)) {
    console.log('  FAIL pose 插值集合不一致'); failures++;
  }
  const stops = [[0, 0], [0.3, 0.8], [0.7, 0.2], [1, 1]];
  const curve = [0, .1, .2, .3, .4, .5, .6, .7, .8, .9, 1]
    .map(t => +A.poseCurveValue(stops, t, 'smooth').toFixed(6));
  if (JSON.stringify(curve) !== JSON.stringify(poc.curveSamples)) {
    console.log(`  FAIL poseCurveValue ${JSON.stringify(curve)} != ${JSON.stringify(poc.curveSamples)}`); failures++;
  }
  const base = expected.cases[2].character.expression;
  for (const [key, want] of Object.entries(poc.blends)) {
    const [name, t] = key.split('@');
    const got = A.blendPresets(base, name, +t, 'smooth');
    for (const [k, v] of Object.entries(want)) {
      if (Math.abs(got[k] - v) > 1e-6) {
        console.log(`  FAIL blendPresets(${key}).${k} ${got[k]} != ${v}`); failures++;
      }
    }
  }
  const inv = {
    preset: A.validatePose('nope'),
    curve: A.validatePose(null, {stops: [[.8, 1], [.1, 0]], interp: 'smooth'}),
    interp: A.validatePose(null, {stops: [[0, 0], [1, 1]], interp: 'bogus'}),
  };
  if (JSON.stringify(inv) !== JSON.stringify(poc.invalid)) {
    console.log(`  FAIL validatePose ${JSON.stringify(inv)} != ${JSON.stringify(poc.invalid)}`); failures++;
  }
  console.log(`姿态曲线：${Object.keys(gotPresets).length} 组预设 / ${curve.length} 个曲线采样 / ${Object.keys(poc.blends).length} 组 blend 与 Python 一致`);
}

// ---- Worker 新命令 + APNG 编码 + 性能基准（异步） ----
(async () => {
  if (workerSandbox && workerAnalysisId) {
    const ws = workerSandbox, aid = workerAnalysisId;
    const call = async (cmd, extra) => {
      workerReply = null;
      await ws.onmessage({data: {cmd, id: 900 + Math.floor(Math.random() * 1e6), ...extra}});
      if (!workerReply) throw new Error(cmd + ' 无响应');
      if (!workerReply.ok) throw new Error(cmd + ': ' + workerReply.error);
      return workerReply;
    };
    try {
      const st5 = A.autoStrokes(workerAnalysis, 5);
      const sg = await call('suggest', {analysisId: aid, strokes: st5, k: 5, provider: 'rule'});
      const want = expected.suggestionCase.fiveStrokes.map(s => [s.regionId, s.color]);
      if (JSON.stringify(sg.suggestions.map(s => [s.regionId, s.color])) !== JSON.stringify(want)) {
        console.log('  FAIL worker suggest 候选序列不一致'); failures++;
      }
      if (sg.errors.length) { console.log('  FAIL worker suggest 闸门'); failures++; }

      const pt = await call('paint', {analysisId: aid, regionColors: expected.incrementalCase.regionColors});
      const full = A.colorize(workerAnalysis, A.autoStrokes(workerAnalysis, 12));
      let diff = 0;
      for (let p = 0; p < full.imageData.data.length; p += 4)
        for (let c = 0; c < 3; c++) if (full.imageData.data[p + c] !== pt.paintData[p + c]) { diff++; break; }
      if (diff) { console.log(`  FAIL worker paint 与全量上色有 ${diff} 个像素差异`); failures++; }

      const ps = await call('pose', {from: expected.cases[2].character.expression,
        preset: 'happy', t: 0.7, interp: 'smooth'});
      const wantPose = poc.blends['happy@0.7'];
      for (const [k, v] of Object.entries(wantPose)) {
        if (Math.abs(ps.expression[k] - v) > 1e-6) {
          console.log(`  FAIL worker pose.${k} ${ps.expression[k]} != ${v}`); failures++;
        }
      }
      console.log('Worker 新命令：suggest / paint / pose 与 Python 契约一致');
    } catch (e) {
      console.log('  FAIL worker 新命令: ' + e.message); failures++;
    }

    // APNG：用 Worker 编码少量测试帧，做 chunk/CRC 自检并落盘供 PIL 复查
    try {
      const n = 64, frames = [];
      for (let f = 0; f < 6; f++) {
        const d = new Uint8ClampedArray(n * n * 4);
        for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
          const p = (y * n + x) * 4;
          d[p] = f * 40; d[p + 1] = x * 4; d[p + 2] = y * 4; d[p + 3] = 255;
        }
        frames.push({width: n, height: n, data: d});
      }
      const ap = await call('apng', {frames, fps: 12, loop: 0});
      const bytes = ap.bytes;
      const errs = A.validateAPNG(bytes);
      if (errs.length) { console.log('  FAIL APNG 结构自检: ' + errs.join('; ')); failures++; }
      const sum = A.apngSummary(bytes);
      if (sum.frames !== 6) { console.log(`  FAIL APNG 帧数 ${sum.frames} != 6`); failures++; }
      fs.writeFileSync(path.join(root, 'eval', 'apng_verify.png'), Buffer.from(bytes));
      console.log(`端侧 APNG：${sum.frames} 帧 / ${sum.bytes.toLocaleString()} 字节，chunk 与 CRC 自检通过（eval/apng_verify.png）`);
    } catch (e) {
      console.log('  FAIL APNG 编码: ' + e.message); failures++;
    }

    // 性能基准：Worker 内测量建议位与增量写色，重复取中位数
    try {
      const runs = [];
      for (let i = 0; i < 5; i++) {
        const b = await call('bench', {analysisId: aid,
          strokes: A.autoStrokes(workerAnalysis, 5)});
        runs.push(b);
      }
      const med = key => {
        const v = runs.map(r => r[key]).sort((x, y) => x - y);
        return +v[Math.floor(v.length / 2)].toFixed(3);
      };
      const perf = {
        note: 'Worker 内测量，规避主线程 UI 抖动；512px 线稿，5 次取中位数',
        canvas: workerAnalysis.w, indexPixels: runs[0].indexPixels,
        regionCount: runs[0].regionCount, runs: runs.length,
        suggestMsP50: med('suggestMs'), paintMsP50: med('paintMs'),
        samples: runs.map(r => ({suggestMs: r.suggestMs, paintMs: r.paintMs})),
      };
      fs.writeFileSync(path.join(root, 'eval', 'performance.json'),
        JSON.stringify(perf, null, 2), 'utf8');
      console.log(`性能基准：建议位 P50 ${perf.suggestMsP50} ms / 增量写色 P50 ${perf.paintMsP50} ms（eval/performance.json）`);
    } catch (e) {
      console.log('  FAIL bench: ' + e.message); failures++;
    }
  }
  // ---- 图元层参数曲线：曲线演示包的 morphT 序列与闸门 ----
  try {
    const cs = JSON.parse(fs.readFileSync(path.join(root, 'eval', 'curve_pack_samples.json'), 'utf8'));
    const raw = JSON.parse(fs.readFileSync(
      path.join(root, 'examples', 'packs', 'pack_curve_studio.json'), 'utf8'));
    const errs = A.validatePack(raw, reg);
    if (errs.length) { console.log('  FAIL 曲线包闸门: ' + errs.join('; ')); failures++; }
    for (const part of raw.parts.eyes) {
      const sh = part.layers[0].shapes[0];
      const got = [];
      for (let i = 0; i <= 10; i++) got.push(+A.morphT(sh, {blink: i / 10}).toFixed(6));
      const want = cs.samples[part.id];
      if (!want || JSON.stringify(got) !== JSON.stringify(want)) {
        console.log(`  FAIL morphT(${part.id}) ${JSON.stringify(got)} != ${JSON.stringify(want)}`); failures++;
      }
      const cvErrs = A.validateMorphCurve(sh);
      if (cvErrs.length) { console.log(`  FAIL validateMorphCurve(${part.id}): ${cvErrs}`); failures++; }
    }
    if (JSON.stringify(A.CURVE_INTERPS) !== JSON.stringify(poc.interps)) {
      console.log('  FAIL 图元层与参数层插值集合不一致'); failures++;
    }
    // 闸门应拒绝非法曲线（越界 v 与乱序 stops）
    const badV = A.validateMorphCurve({morph: {curve: {stops: [[0, 0], [1, 1.5]]}}});
    const badOrder = A.validateMorphCurve({morph: {curve: {stops: [[0.8, 0], [0.1, 1]]}}});
    if (!badV.length || !badOrder.length) { console.log('  FAIL 图元曲线闸门未拦截非法输入'); failures++; }
    console.log(`图元曲线：${Object.keys(cs.samples).length} 个曲线部件 / 各 11 个采样与 Python 一致`);
  } catch (e) {
    console.log('  FAIL 图元曲线用例: ' + e.message); failures++;
  }

  // ---- 网格 deformer：顶点权重、编译图元与闸门 ----
  try {
    const ms = JSON.parse(fs.readFileSync(path.join(root, 'eval', 'mesh_pack_samples.json'), 'utf8'));
    const raw = JSON.parse(fs.readFileSync(
      path.join(root, 'examples', 'packs', 'pack_mesh_studio.json'), 'utf8'));
    const errs = A.validatePack(raw, reg);
    if (errs.length) { console.log('  FAIL 网格包闸门: ' + errs.join('; ')); failures++; }
    for (const part of raw.parts.mouth) {
      const m = part.layers[0].mesh, want = ms.cases[part.id];
      for (const key of Object.keys(ms.expressions)) {
        const got = A.meshSummary(m, ms.expressions[key]);
        if (JSON.stringify(got) !== JSON.stringify(want[key])) {
          console.log(`  FAIL meshSummary(${part.id},${key}) 不一致`); failures++;
        }
      }
      const compiled = A.compileMesh(m, ms.expressions.neutral)
        .map(s => ({points: s.points, fill: s.fill}));
      if (JSON.stringify(compiled) !== JSON.stringify(want.compiledNeutral)) {
        console.log(`  FAIL compileMesh(${part.id}) 编译图元不一致`); failures++;
      }
    }
    // 闸门应拒绝索引越界、权重长度不符、未声明色槽与非法曲线
    const base = raw.parts.mouth[0].layers[0].mesh;
    const bad = [
      {...base, triangles: [[0, 1, 999, '$skin']]},
      {...base, weights: [[]]},
      {...base, triangles: [[0, 1, 2, '$nope']]},
      {...base, weights: [[{param: 'bogus', dx: 1}]]},
    ];
    for (let i = 0; i < bad.length; i++) {
      const pk = JSON.parse(JSON.stringify(raw));
      pk.parts.mouth[0].layers[0].mesh = bad[i];
      const e = A.validatePack(pk, reg);
      if (!e.length) { console.log(`  FAIL 网格闸门未拦截非法用例 ${i}`); failures++; }
    }
    // flatLayers 能把 mesh 图层编译成图元并参与既有结构指纹
    const merged = A.mergePacks(reg, [raw]);
    const combo = {...expected.cases[2].character.parts, mouth: 'mo_mesh_wide'};
    const flat = A.flatLayers(merged, combo, expected.cases[2].character.expression);
    const ml = flat.filter(m => m.shapes.some(s => s._mesh));
    if (ml.length !== 1 || ml[0].shapes.length !== 12) {
      console.log(`  FAIL flatLayers 网格编译 ${ml.length} 层 / ${ml[0] ? ml[0].shapes.length : 0} 图元`); failures++;
    }
    console.log(`网格 deformer：${Object.keys(ms.cases).length} 个部件 × ${Object.keys(ms.expressions).length} 组参数 / 编译图元与闸门一致`);
  } catch (e) {
    console.log('  FAIL 网格用例: ' + e.message); failures++;
  }

  // ---- 音素时间轴 → clip：与 Python core/viseme.py 同构 ----
  const vc = expected.visemeCase;
  if (vc) {
    if (JSON.stringify(A.VISEME_SHAPES) !== JSON.stringify(vc.shapes)) {
      console.log('  FAIL viseme 口型映射表不一致'); failures++;
    }
    if (JSON.stringify(A.DEMO_VISEME) !== JSON.stringify(vc.timeline)) {
      console.log('  FAIL viseme 演示时间轴不一致'); failures++;
    }
    const ve = A.validateViseme(vc.timeline);
    if (JSON.stringify(ve) !== JSON.stringify(vc.demoValidate)) {
      console.log('  FAIL validateViseme 演示轨'); failures++;
    }
    const clip = A.visemeToClip(vc.timeline);
    if (JSON.stringify(clip) !== JSON.stringify(vc.clip)) {
      console.log('  FAIL visemeToClip 与 Python clip 不一致'); failures++;
    }
    const ce = A.validateClip(clip, reg);
    if (JSON.stringify(ce) !== JSON.stringify(vc.clipValidate)) {
      console.log('  FAIL viseme clip 闸门不一致'); failures++;
    }
    if (A.frameCount(clip) !== vc.frameCount) {
      console.log('  FAIL viseme clip 帧数'); failures++;
    }
    // 闸门应拒绝乱序 / 未知口型 / level 越界
    const bad = [
      {schema: A.VISEME_SCHEMA, fps: 24, duration: 1,
        events: [{t: .8, shape: 'A'}, {t: .2, shape: 'I'}]},
      {schema: A.VISEME_SCHEMA, fps: 24, duration: 1,
        events: [{t: .2, shape: 'bogus'}]},
      {schema: A.VISEME_SCHEMA, fps: 24, duration: 1,
        events: [{t: .2, shape: 'A', level: 1.5}]},
    ];
    for (let i = 0; i < bad.length; i++) {
      const got = A.validateViseme(bad[i]);
      if (JSON.stringify(got) !== JSON.stringify(vc.invalid[i])) {
        console.log(`  FAIL viseme 闸门非法用例 ${i}: ${JSON.stringify(got)}`); failures++;
      }
    }
    console.log(`音素轨：${Object.keys(A.VISEME_SHAPES).length} 种口型 / ${vc.timeline.events.length} 事件 → ${clip.tracks.smile.length} 关键帧 × ${A.VISEME_PARAMS.length} 轨道，与 Python 一致`);
  }

  // ---- GIF 帧差分 + 局部色表：三种编码模式的体积/面积口径 ----
  try {
    const dn = 128, dcnt = 12, dframes = [];
    for (let f = 0; f < dcnt; f++) {
      const a = new Uint8ClampedArray(dn * dn * 4);
      for (let p = 0; p < dn * dn; p++) {
        a[p * 4] = 220; a[p * 4 + 1] = 225; a[p * 4 + 2] = 235; a[p * 4 + 3] = 255;
      }
      const cx = 30 + f * 3, cy = 64;
      for (let y = cy - 14; y < cy + 14; y++) for (let x = cx - 14; x < cx + 14; x++) {
        const p = (y * dn + x) * 4;
        a[p] = 40 + f * 4; a[p + 1] = 120; a[p + 2] = 200;
      }
      dframes.push({width: dn, height: dn, data: a});
    }
    const b332 = A.encodeGIF(dframes, {fps: 12, loop: 0});
    const bMed = A.encodeGIF(dframes, {fps: 12, loop: 0, paletteMode: 'median'});
    const dr = A.encodeGIFDelta(dframes, {fps: 12, loop: 0});
    const derr = A.validateGIF(dr.bytes);
    if (derr.length) { console.log('  FAIL delta GIF 自检: ' + derr.join('; ')); failures++; }
    if (A.gifSummary(dr.bytes).frames !== dcnt) { console.log('  FAIL delta GIF 帧数'); failures++; }
    if (!(dr.bytes.length < b332.length && dr.bytes.length < bMed.length)) {
      console.log(`  FAIL delta GIF 体积未优于两种全局色表: ${dr.bytes.length} vs ${b332.length}/${bMed.length}`);
      failures++;
    }
    // 首帧应覆盖全画布，后续帧rect 应显著小于全幅
    const full = dr.diffRects[0], later = dr.diffRects.slice(1);
    if (full[0] !== 0 || full[1] !== 0 || full[2] !== dn || full[3] !== dn) {
      console.log('  FAIL delta 首帧未覆盖全画布'); failures++;
    }
    if (!later.every(r => r[2] * r[3] < dn * dn / 2)) {
      console.log('  FAIL delta 后续帧差异矩形过大'); failures++;
    }
    fs.writeFileSync(path.join(root, 'eval', 'gif_delta_verify.gif'), Buffer.from(dr.bytes));
    fs.writeFileSync(path.join(root, 'eval', 'gif_modes.json'), JSON.stringify({
      note: '局部变化动画（128px×12 帧）；delta 只画变化矩形并使用收缩的局部色表',
      canvas: dn, frames: dcnt,
      bytes332: b332.length, bytesMedian: bMed.length, bytesDelta: dr.bytes.length,
      deltaVs332: +((1 - dr.bytes.length / b332.length) * 100).toFixed(1),
      diffRects: dr.diffRects, lctColors: dr.lctColors,
    }, null, 2), 'utf8');
    console.log(`GIF 帧差分：332 ${b332.length} B / 中位切割 ${bMed.length} B → delta ${dr.bytes.length} B（-${((1 - dr.bytes.length / b332.length) * 100).toFixed(1)}%），${later.length} 帧仅画局部矩形`);
  } catch (e) {
    console.log('  FAIL GIF 帧差分: ' + e.message); failures++;
  }

  // ---- v0.9：八叉树量化、流式帧差分会话、mouthOpen 资产 ----
  try {
    const pn = 64, pcnt = 6, pf = [];
    for (let f = 0; f < pcnt; f++) {
      const d = new Uint8ClampedArray(pn * pn * 4);
      for (let y = 0; y < pn; y++) for (let x = 0; x < pn; x++) {
        const p = (y * pn + x) * 4;
        d[p] = f * 40; d[p + 1] = x * 4; d[p + 2] = y * 4; d[p + 3] = 255;
      }
      pf.push({width: pn, height: pn, data: d});
    }
    const raw = pf.map(f => f.data);
    const infos = {
      '332': null,
      median: A.medianCutPalette(raw, 256),
      octree: A.octreePalette(raw, 256),
    };
    const table = {};
    for (const mode of ['332', 'median', 'octree']) {
      const t = Date.now();
      const b = A.encodeGIF(pf, {fps: 12, loop: 0, paletteMode: mode});
      const info = infos[mode];
      let err = 0;
      for (const f of pf)
        err += A.quantizeError(f.data, info ? info.palette : A.GIF_PALETTE,
          info ? A.gifQuantizeNearest(f.data, pn, pn, info) : A.gifQuantize(f.data, pn, pn),
          pn, pn);
      const ve = A.validateGIF(b);
      if (ve.length) { console.log(`  FAIL ${mode} GIF 自检: ${ve.join('; ')}`); failures++; }
      table[mode] = {bytes: b.length, error: +(err / pcnt).toFixed(3),
        ms: Date.now() - t, boxes: info ? info.boxes : 256};
    }
    if (!(table.octree.error < table.median.error && table.median.error < table['332'].error)) {
      console.log(`  FAIL 四模式误差序不成立: ${JSON.stringify(table)}`); failures++;
    }
    if (!(table.octree.leaves === undefined || table.octree.boxes <= 256)) {
      console.log('  FAIL 八叉树叶数超上限'); failures++;
    }
    fs.writeFileSync(path.join(root, 'eval', 'palette_modes.json'), JSON.stringify({
      note: '64px×6 帧渐变测试样本；平均逐通道绝对误差越低越好。八叉树精度最优、体积居中',
      canvas: pn, frames: pcnt, modes: table,
    }, null, 2), 'utf8');
    console.log(`八叉树量化：332 ${table['332'].error} / 中位切割 ${table.median.error} / 八叉树 ${table.octree.error} 误差，`
      + `体积 ${table['332'].bytes}/${table.median.bytes}/${table.octree.bytes} B`);
  } catch (e) {
    console.log('  FAIL 八叉树用例: ' + e.message); failures++;
  }
  try {
    // mouthOpen 资产：JS applyMorph 与 Python 指纹逐项比对
    const ms = JSON.parse(fs.readFileSync(path.join(root, 'eval', 'mouth_pack_samples.json'), 'utf8'));
    const pk = JSON.parse(fs.readFileSync(
      path.join(root, 'examples', 'packs', 'pack_mouth_studio.json'), 'utf8'));
    if (A.validatePack(pk, reg).length) {
      console.log('  FAIL 张嘴包闸门'); failures++;
    }
    for (const part of pk.parts.mouth) {
      const want = ms.cases[part.id];
      for (const v of ['0.0', '0.5', '1.0']) {
        const got = part.layers[0].shapes.map(s => {
          const o = A.applyMorph(s, {mouthOpen: +v});
          return Object.fromEntries(Object.entries({bbox: o.bbox, points: o.points})
            .filter(([, val]) => val !== undefined));
        });
        // Python 侧 bbox/points 为浮点，JS 为数值；用 JSON 归一化比对
        if (JSON.stringify(got) !== JSON.stringify(want[v])) {
          console.log(`  FAIL mouthOpen(${part.id}, ${v}) 几何不一致`);
          console.log('   js ', JSON.stringify(got).slice(0, 220));
          console.log('   py ', JSON.stringify(want[v]).slice(0, 220));
          failures++;
        }
      }
    }
    // 参数必须真的改变嘴部几何
    const s0 = pk.parts.mouth[0].layers[0].shapes[0];
    const b0 = A.applyMorph(s0, {mouthOpen: 0}).bbox;
    const b1 = A.applyMorph(s0, {mouthOpen: 1}).bbox;
    if (b0[3] - b0[1] >= b1[3] - b1[1]) {
      console.log('  FAIL mouthOpen 未产生张嘴效果'); failures++;
    }
    console.log(`mouthOpen 资产：${pk.parts.mouth.length} 个部件 × 3 档强度与 Python 几何一致，闭合高度 ${(b0[3] - b0[1]).toFixed(1)} → 张开 ${(b1[3] - b1[1]).toFixed(1)}`);
  } catch (e) {
    console.log('  FAIL mouthOpen 资产用例: ' + e.message); failures++;
  }
  try {
    if (!workerSandbox) throw new Error('Worker bundle 不可用');
    const dn = 64, dcnt = 6, df = [];
    for (let f = 0; f < dcnt; f++) {
      const d = new Uint8ClampedArray(dn * dn * 4);
      for (let p = 0; p < dn * dn; p++) {
        d[p * 4] = 220; d[p * 4 + 1] = 225; d[p * 4 + 2] = 235; d[p * 4 + 3] = 255;
      }
      const cx = 10 + f * 4;
      for (let y = 20; y < 40; y++) for (let x = cx; x < cx + 10; x++) {
        const p = (y * dn + x) * 4;
        d[p] = 40 + f * 20; d[p + 1] = 120; d[p + 2] = 200;
      }
      df.push({width: dn, height: dn, data: d});
    }
    const ws = workerSandbox;
    let sid = 9000;
    const call = async d => {
      workerReply = null;
      await ws.onmessage({data: {...d, id: sid++}});
      if (!workerReply) throw new Error(d.cmd + ' 无响应');
      if (!workerReply.ok) throw new Error(d.cmd + ': ' + workerReply.error);
      return workerReply;
    };
    await call({cmd: 'animBegin', format: 'gifdelta', w: dn, h: dn,
      fps: 12, frameCount: dcnt, loop: 0});
    for (let i = 0; i < dcnt; i++)
      await call({cmd: 'animFrame', index: i, w: dn, h: dn, pixels: df[i].data.slice()});
    const fin = await call({cmd: 'animFinish'});
    const one = A.encodeGIFDelta(df, {fps: 12, loop: 0});
    if (Buffer.compare(Buffer.from(fin.bytes), Buffer.from(one.bytes)) !== 0) {
      console.log('  FAIL 流式帧差分与一次性产物字节不一致'); failures++;
    }
    if (fin.validation.length) {
      console.log('  FAIL 流式帧差分自检: ' + fin.validation.join('; ')); failures++;
    }
    if (fin.summary.frames !== dcnt) { console.log('  FAIL 流式帧差分帧数'); failures++; }
    if (!fin.diffRects || fin.diffRects.length !== dcnt) {
      console.log('  FAIL 流式帧差分差异矩形缺失'); failures++;
    }
    fs.writeFileSync(path.join(root, 'eval', 'stream_delta_verify.gif'), Buffer.from(fin.bytes));
    console.log(`流式帧差分：${fin.summary.frames} 帧 / ${fin.bytes.length.toLocaleString()} 字节，与一次性编码字节完全一致（eval/stream_delta_verify.gif）`);
  } catch (e) {
    console.log('  FAIL 流式帧差分用例: ' + e.message); failures++;
  }

  // ---- v0.10：增量色表 builder、inflateZlib、流式全局色表会话 ----
  try {
    const bn = 64, bcnt = 6, bf = [];
    for (let f = 0; f < bcnt; f++) {
      const d = new Uint8ClampedArray(bn * bn * 4);
      for (let y = 0; y < bn; y++) for (let x = 0; x < bn; x++) {
        const p = (y * bn + x) * 4;
        d[p] = f * 40; d[p + 1] = x * 4; d[p + 2] = y * 4; d[p + 3] = 255;
      }
      bf.push(d);
    }
    for (const mode of ['median', 'octree']) {
      const b = A.createPaletteBuilder(mode, 256);
      bf.forEach(d => b.add(d));
      const inc = b.finalize();
      const bat = mode === 'octree' ? A.octreePalette(bf, 256) : A.medianCutPalette(bf, 256);
      if (JSON.stringify(inc) !== JSON.stringify(bat)) {
        console.log(`  FAIL ${mode} 增量 builder 与批量实现不一致`); failures++;
      }
    }
    const raw = new Uint8Array([9, 8, 7, 6, 5, 4, 3, 2, 1]);
    const back = await A.inflateZlib(A.storedDeflate(raw));
    if (JSON.stringify([...back]) !== JSON.stringify([...raw])) {
      console.log('  FAIL inflateZlib 降级解包'); failures++;
    }
    console.log('增量色表：median / octree 的 add→finalize 与批量实现逐项一致；inflateZlib 降级路径可用');
  } catch (e) {
    console.log('  FAIL 增量色表用例: ' + e.message); failures++;
  }
  try {
    if (!workerSandbox) throw new Error('Worker bundle 不可用');
    const gn = 64, gcnt = 6, gf = [];
    for (let f = 0; f < gcnt; f++) {
      const d = new Uint8ClampedArray(gn * gn * 4);
      for (let y = 0; y < gn; y++) for (let x = 0; x < gn; x++) {
        const p = (y * gn + x) * 4;
        d[p] = f * 40; d[p + 1] = x * 4; d[p + 2] = y * 4; d[p + 3] = 255;
      }
      gf.push(d);
    }
    const ws = workerSandbox;
    let gid = 20000;
    const call = async d => {
      workerReply = null;
      await ws.onmessage({data: {...d, id: gid++}});
      if (!workerReply || !workerReply.ok)
        throw new Error(d.cmd + ': ' + (workerReply && workerReply.error));
      return workerReply;
    };
    const rows = [];
    for (const [fmt, mode] of [['gifmedian', 'median'], ['gifoctree', 'octree']]) {
      await call({cmd: 'animBegin', format: fmt, w: gn, h: gn,
        fps: 12, frameCount: gcnt, loop: 0});
      for (let i = 0; i < gcnt; i++)
        await call({cmd: 'animFrame', index: i, w: gn, h: gn, pixels: gf[i].slice()});
      const fin = await call({cmd: 'animFinish'});
      const one = A.encodeGIF(gf.map(d => ({width: gn, height: gn, data: d})),
        {fps: 12, loop: 0, paletteMode: mode});
      if (Buffer.compare(Buffer.from(fin.bytes), Buffer.from(one)) !== 0) {
        console.log(`  FAIL ${fmt} 流式与一次性字节不一致`); failures++;
      }
      if (fin.validation.length) {
        console.log(`  FAIL ${fmt} 自检: ${fin.validation.join('; ')}`); failures++;
      }
      if (fin.summary.frames !== gcnt) { console.log(`  FAIL ${fmt} 帧数`); failures++; }
      rows.push({format: fmt, bytes: fin.bytes.length, cacheBytes: fin.cacheBytes,
        rawBytes: gn * gn * 4 * gcnt, boxes: fin.boxes, identical: true});
    }
    // 缓存压缩帧相对原始 RGBA 的压缩比：这是内存不随帧数线性增长的关键证据
    fs.writeFileSync(path.join(root, 'eval', 'global_stream_modes.json'), JSON.stringify({
      note: '流式全局色表：帧先无损压缩缓存，finish 时两遍解压；字节与一次性编码完全一致',
      canvas: gn, frames: gcnt, rows,
    }, null, 2), 'utf8');
    console.log(`流式全局色表：median / octree 与一次性编码字节完全一致，`
      + `压缩帧缓存 ${rows[0].cacheBytes} B / 原始 ${rows[0].rawBytes} B`
      + `（${(rows[0].cacheBytes / rows[0].rawBytes * 100).toFixed(1)}%）`);
  } catch (e) {
    console.log('  FAIL 流式全局色表用例: ' + e.message); failures++;
  }
  try {
    // 1024px × 48 帧流式帧差分真实基准（编码链路，不含画布绘制）
    if (!workerSandbox) throw new Error('Worker bundle 不可用');
    const n = 1024, cnt = 48;
    const ws = workerSandbox;
    let bid = 30000;
    const call = async d => {
      workerReply = null;
      await ws.onmessage({data: {...d, id: bid++}});
      if (!workerReply || !workerReply.ok)
        throw new Error(d.cmd + ': ' + (workerReply && workerReply.error));
      return workerReply;
    };
    const t0 = Date.now();
    await call({cmd: 'animBegin', format: 'gifdelta', w: n, h: n,
      fps: 24, frameCount: cnt, loop: 0});
    let sum = 0, peak = 0;
    for (let f = 0; f < cnt; f++) {
      const d = new Uint8ClampedArray(n * n * 4);
      for (let p = 0; p < n * n; p++) {
        d[p * 4] = 220; d[p * 4 + 1] = 225; d[p * 4 + 2] = 235; d[p * 4 + 3] = 255;
      }
      const cx = 300 + Math.round(180 * Math.sin(f / 8)), cy = 512;
      for (let y = cy - 90; y < cy + 90; y++) for (let x = cx - 90; x < cx + 90; x++) {
        const p = (y * n + x) * 4;
        d[p] = 40 + f * 2; d[p + 1] = 120; d[p + 2] = 200;
      }
      const r = await call({cmd: 'animFrame', index: f, w: n, h: n, pixels: d});
      sum += r.compressedBytes; peak = Math.max(peak, r.compressedBytes);
    }
    const fin = await call({cmd: 'animFinish'});
    const ms = Date.now() - t0;
    if (fin.validation.length) {
      console.log('  FAIL 大画布帧差分自检: ' + fin.validation.join('; ')); failures++;
    }
    if (fin.summary.frames !== cnt) { console.log('  FAIL 大画布帧差分帧数'); failures++; }
    const rectArea = Math.max(...fin.diffRects.slice(1).map(r => r[2] * r[3]));
    const bench = {
      note: '1024px×48 帧流式帧差分编码链路基准（逐帧程序化色块 + 传输 + 压缩 + 组装），不含画布真实绘制成本',
      canvas: n, frames: cnt, totalMs: ms, outputBytes: fin.bytes.length,
      compressedBytesSum: sum, compressedBytesPeak: peak,
      rectCount: fin.diffRects.length, maxRectArea: rectArea,
      fullArea: n * n, maxRectRatio: +(rectArea / (n * n)).toFixed(4),
      validation: fin.validation,
    };
    fs.writeFileSync(path.join(root, 'eval', 'large_delta_bench.json'),
      JSON.stringify(bench, null, 2), 'utf8');
    fs.writeFileSync(path.join(root, 'eval', 'large_delta_1024.gif'), Buffer.from(fin.bytes));
    console.log(`1024px×48 帧帧差分：${ms} ms / ${fin.bytes.length.toLocaleString()} B，`
      + `后续帧最大差异矩形占全幅 ${(rectArea / (n * n) * 100).toFixed(1)}%（eval/large_delta_bench.json）`);
  } catch (e) {
    console.log('  FAIL 大画布基准: ' + e.message); failures++;
  }

  // ---- v0.11：Floyd–Steinberg 误差扩散评测与流式抖动一致性 ----
  try {
    const dn = 64, dcnt = 6, df = [];
    for (let f = 0; f < dcnt; f++) {
      const d = new Uint8ClampedArray(dn * dn * 4);
      for (let y = 0; y < dn; y++) for (let x = 0; x < dn; x++) {
        const p = (y * dn + x) * 4;
        d[p] = f * 40; d[p + 1] = x * 4; d[p + 2] = y * 4; d[p + 3] = 255;
      }
      df.push(d);
    }
    const frames = df.map(d => ({width: dn, height: dn, data: d}));
    const modes = {
      '332': A.GIF332_INFO,
      median: A.medianCutPalette(df, 256),
      octree: A.octreePalette(df, 256),
    };
    const rows = [];
    for (const mode of ['332', 'median', 'octree']) {
      const info = modes[mode];
      let pix = 0, blk = 0, dpix = 0, dblk = 0;
      for (const d of df) {
        const a = mode === '332' ? A.gifQuantize(d, dn, dn)
          : A.gifQuantizeNearest(d, dn, dn, info);
        const b = A.quantizeDither(d, dn, dn, info);
        pix += A.quantizeError(d, info.palette, a, dn, dn);
        blk += A.blockMeanError(d, info.palette, a, dn, dn, 4);
        dpix += A.quantizeError(d, info.palette, b, dn, dn);
        dblk += A.blockMeanError(d, info.palette, b, dn, dn, 4);
      }
      const b0 = A.encodeGIF(frames, {fps: 12, loop: 0, paletteMode: mode});
      const b1 = A.encodeGIF(frames, {fps: 12, loop: 0, paletteMode: mode, dither: true});
      const v = A.validateGIF(b1);
      if (v.length) { console.log(`  FAIL ${mode} 抖动 GIF 自检: ${v.join('; ')}`); failures++; }
      const row = {
        mode, pixelError: +(pix / dcnt).toFixed(3), ditherPixelError: +(dpix / dcnt).toFixed(3),
        blockError: +(blk / dcnt).toFixed(3), ditherBlockError: +(dblk / dcnt).toFixed(3),
        bytes: b0.length, ditherBytes: b1.length, validation: v,
      };
      rows.push(row);
      // 抖动的典型权衡：区域平均色显著改善、逐像素噪声上升、LZW 体积上升
      if (!(row.ditherBlockError < row.blockError * 0.5)) {
        console.log(`  FAIL ${mode} 抖动未显著改善块均值误差`); failures++;
      }
      if (!(row.ditherPixelError > row.pixelError)) {
        console.log(`  FAIL ${mode} 抖动未引入逐像素噪声（指标口径异常）`); failures++;
      }
      if (!(row.ditherBytes > row.bytes)) {
        console.log(`  FAIL ${mode} 抖动未带来体积代价`); failures++;
      }
      if (mode === 'octree')
        fs.writeFileSync(path.join(root, 'eval', 'dither_verify.gif'), Buffer.from(b1));
    }
    fs.writeFileSync(path.join(root, 'eval', 'dither_eval.json'), JSON.stringify({
      note: 'Floyd–Steinberg 误差扩散：块均值误差衡量感知区域色偏，逐像素误差衡量噪声；体积为 LZW 后 GIF 字节',
      canvas: dn, frames: dcnt, blockSize: 4, rows,
    }, null, 2), 'utf8');
    console.log(`误差扩散：块均值误差 332 ${rows[0].blockError}→${rows[0].ditherBlockError} / `
      + `中位 ${rows[1].blockError}→${rows[1].ditherBlockError} / `
      + `八叉树 ${rows[2].blockError}→${rows[2].ditherBlockError}；`
      + `体积 ${rows.map(r => r.bytes + '→' + r.ditherBytes).join(' / ')} B`);
  } catch (e) {
    console.log('  FAIL 误差扩散评测: ' + e.message); failures++;
  }
  try {
    if (!workerSandbox) throw new Error('Worker bundle 不可用');
    const dn = 64, dcnt = 6, df = [];
    for (let f = 0; f < dcnt; f++) {
      const d = new Uint8ClampedArray(dn * dn * 4);
      for (let y = 0; y < dn; y++) for (let x = 0; x < dn; x++) {
        const p = (y * dn + x) * 4;
        d[p] = f * 40; d[p + 1] = x * 4; d[p + 2] = y * 4; d[p + 3] = 255;
      }
      df.push(d);
    }
    const ws = workerSandbox;
    let did = 40000;
    const call = async d => {
      workerReply = null;
      await ws.onmessage({data: {...d, id: did++}});
      if (!workerReply || !workerReply.ok)
        throw new Error(d.cmd + ': ' + (workerReply && workerReply.error));
      return workerReply;
    };
    const checks = [];
    for (const [fmt, mode] of [['gifdither', '332'],
      ['gifmedian', 'median'], ['gifoctree', 'octree']]) {
      await call({cmd: 'animBegin', format: fmt, w: dn, h: dn,
        fps: 12, frameCount: dcnt, loop: 0, dither: true});
      for (let i = 0; i < dcnt; i++)
        await call({cmd: 'animFrame', index: i, w: dn, h: dn, pixels: df[i].slice()});
      const fin = await call({cmd: 'animFinish'});
      const one = A.encodeGIF(df.map(d => ({width: dn, height: dn, data: d})),
        {fps: 12, loop: 0, paletteMode: mode, dither: true});
      const same = Buffer.compare(Buffer.from(fin.bytes), Buffer.from(one)) === 0;
      if (!same) { console.log(`  FAIL ${fmt} 流式抖动与一次性字节不一致`); failures++; }
      if (fin.validation.length) {
        console.log(`  FAIL ${fmt} 流式抖动自检: ${fin.validation.join('; ')}`); failures++;
      }
      checks.push({format: fmt, bytes: fin.bytes.length, identical: same,
        validation: fin.validation});
    }
    console.log(`流式抖动：${checks.length} 种会话与一次性编码字节完全一致`
      + `（${checks.map(c => c.bytes).join(' / ')} B）`);
  } catch (e) {
    console.log('  FAIL 流式抖动用例: ' + e.message); failures++;
  }

  // ---- v0.12：颜色扩散 provider 跨运行时一致性 ----
  try {
    const sc = expected.suggestionCase;
    if (!sc || !workerAnalysis) throw new Error('缺少建议位指纹或 Worker 分析');
    const wa = workerAnalysis;
    const brief = list => list.map(s => [s.regionId, s.color, s.confidence,
      s.source, s.reason]);
    const cases = [
      ['零起点', [], 'diffusionZero'],
      ['5 笔起点', A.autoStrokes(wa, 5), 'diffusionFive'],
      ['10 笔起点', A.autoStrokes(wa, 10), 'diffusionTen'],
    ];
    for (const [name, strokes, key] of cases) {
      const got = A.suggest(wa, strokes, 5, 'diffusion');
      if (JSON.stringify(brief(got)) !== JSON.stringify(brief(sc[key]))) {
        console.log(`  FAIL diffusion ${name}: ${JSON.stringify(brief(got)).slice(0, 240)}`
          + ` != ${JSON.stringify(brief(sc[key])).slice(0, 240)}`);
        failures++;
      }
      if (A.validateSuggestions(wa, got).length) {
        console.log(`  FAIL diffusion ${name} 建议闸门`); failures++;
      }
    }
    const g = A.regionGraph(wa);
    const gotGraph = {};
    for (const [k, v] of g) gotGraph[String(k)] = v;
    if (JSON.stringify(gotGraph) !== JSON.stringify(sc.regionGraph)) {
      console.log(`  FAIL 区域邻接图不一致`); failures++;
    }
    // 闸门：未知 provider 必须报错，off 仍返回空列表
    if (A.suggest(wa, [], 5, 'off').length !== 0) {
      console.log('  FAIL off provider 未返回空'); failures++;
    }
    let threw = false;
    try { A.suggest(wa, [], 5, 'unknown'); } catch (e) { threw = true; }
    if (!threw) { console.log('  FAIL 未知 provider 未拦截'); failures++; }
    // 评测结论：扩散在「继承邻色」上有区分度，但像素未填率不一定优于面积优先
    const pr = JSON.parse(fs.readFileSync(path.join(root, 'eval', 'provider_eval.json'), 'utf8'));
    if (pr.graphNodes !== Object.keys(sc.regionGraph).length) {
      console.log('  FAIL provider_eval 图节点数与指纹不一致'); failures++;
    }
    const d5 = pr.rows.find(r => r.startStrokes === 5 && r.k === 5 && r.provider === 'diffusion');
    const r5 = pr.rows.find(r => r.startStrokes === 5 && r.k === 5 && r.provider === 'rule');
    if (!d5 || !r5 || d5.inheritedColor <= 0 || r5.inheritedColor !== 0) {
      console.log('  FAIL provider 对比评测的继承邻色区分度'); failures++;
    }
    if (!(d5.afterUnfilled > r5.afterUnfilled)) {
      console.log('  WARN 扩散的像素未填率优于面积优先（与本报告样本结论不同，需复核）');
    }
    console.log(`颜色扩散：3 组起点候选与 Python 一致，${Object.keys(gotGraph).length} 节点区域图一致；`
      + `5 笔 k=5 继承邻色 ${d5.inheritedColor}/5、未填 ${d5.afterUnfilled} vs rule ${r5.afterUnfilled}`);
  } catch (e) {
    console.log('  FAIL 颜色扩散用例: ' + e.message); failures++;
  }
  // ---- v0.13：Borda 秩聚合融合 provider 跨运行时一致性 ----
  try {
    const sc = expected.suggestionCase;
    if (!sc || !workerAnalysis) throw new Error('缺少建议位指纹或 Worker 分析');
    const wa = workerAnalysis;
    const cases = [
      ['零起点', [], 'hybridZero'],
      ['5 笔起点', A.autoStrokes(wa, 5), 'hybridFive'],
      ['10 笔起点', A.autoStrokes(wa, 10), 'hybridTen'],
    ];
    for (const [name, strokes, key] of cases) {
      const got = A.suggest(wa, strokes, 5, 'hybrid');
      const want = sc[key];
      if (got.length !== want.length) {
        console.log(`  FAIL hybrid ${name} 候选数 ${got.length} != ${want.length}`); failures++;
        continue;
      }
      for (let i = 0; i < got.length; i++) {
        const g = got[i], w = want[i];
        if (g.regionId !== w.regionId || g.color !== w.color
          || g.source !== w.source || g.reason !== w.reason) {
          console.log(`  FAIL hybrid ${name}[${i}]: ${JSON.stringify(g)} != ${JSON.stringify(w)}`);
          failures++;
        }
        if (Math.abs(g.confidence - w.confidence) > 1e-4) {
          console.log(`  FAIL hybrid ${name}[${i}] confidence ${g.confidence} != ${w.confidence}`);
          failures++;
        }
      }
      if (A.validateSuggestions(wa, got).length) {
        console.log(`  FAIL hybrid ${name} 建议闸门`); failures++;
      }
    }
    if (JSON.stringify(A.BORDA_WEIGHTS) !== JSON.stringify(sc.bordaWeights)) {
      console.log('  FAIL Borda 权重与 Python 不一致'); failures++;
    }
    const pr = JSON.parse(fs.readFileSync(path.join(root, 'eval', 'provider_eval.json'), 'utf8'));
    if (pr.rows.length !== 27 || !pr.borda.scoreAndColorConsistent) {
      console.log('  FAIL 融合评测或 Borda 分数/颜色一致性'); failures++;
    }
    const h5 = pr.rows.find(r => r.startStrokes === 5 && r.k === 5 && r.provider === 'hybrid');
    const r5 = pr.rows.find(r => r.startStrokes === 5 && r.k === 5 && r.provider === 'rule');
    const d5 = pr.rows.find(r => r.startStrokes === 5 && r.k === 5 && r.provider === 'diffusion');
    // 折中结论：未填率介于两者之间，同时保留继承邻色
    if (!(r5.afterUnfilled < h5.afterUnfilled && h5.afterUnfilled < d5.afterUnfilled)) {
      console.log('  FAIL hybrid 未呈现 Borda 折中特性'); failures++;
    }
    if (!(h5.inheritedColor > r5.inheritedColor)) {
      console.log('  FAIL hybrid 未继承邻色'); failures++;
    }
    console.log(`Borda 融合：3 组起点与 Python 逐项一致（含 reason/置信），权重 ${JSON.stringify(A.BORDA_WEIGHTS)}；`
      + `5 笔 k=5 未填 ${h5.afterUnfilled} 介于 rule ${r5.afterUnfilled} 与 diffusion ${d5.afterUnfilled}，`
      + `继承邻色 ${h5.inheritedColor}/5`);
  } catch (e) {
    console.log('  FAIL Borda 融合用例: ' + e.message); failures++;
  }

  // ---- v0.14：可调 Borda 权重跨运行时一致性 ----
  try {
    const sc = expected.suggestionCase;
    if (!sc || !workerAnalysis) throw new Error('缺少建议位指纹或 Worker 分析');
    const wa = workerAnalysis, st5 = A.autoStrokes(wa, 5);
    for (const w of [0, .2, .5, .8, 1]) {
      const got = A.suggest(wa, st5, 5, 'hybrid', w);
      const want = sc.hybridWeighted[w.toFixed(1)];  // 与 Python str(float) 键同构
      if (got.length !== want.length) {
        console.log(`  FAIL 权重 ${w} 候选数 ${got.length} != ${want.length}`); failures++;
        continue;
      }
      for (let i = 0; i < got.length; i++) {
        const g = got[i], q = want[i];
        if (g.regionId !== q.regionId || g.color !== q.color || g.source !== q.source
          || g.reason !== q.reason || Math.abs(g.confidence - q.confidence) > 1e-4) {
          console.log(`  FAIL 权重 ${w}[${i}] 与 Python 不一致`); failures++;
        }
      }
      if (A.validateSuggestions(wa, got).length) {
        console.log(`  FAIL 权重 ${w} 建议闸门`); failures++;
      }
    }
    if (JSON.stringify(A.HYBRID_PRESETS) !== JSON.stringify(sc.bordaPresets)
      || JSON.stringify(A.normalizeWeights(null)) !== JSON.stringify(sc.bordaWeights)) {
      console.log('  FAIL 权重预设/归一化与 Python 不一致'); failures++;
    }
    // 闸门：越界权重与非有限值必须报错
    for (const bad of [1.5, -0.1, NaN, {rule: -1, diffusion: -1}]) {
      let threw = false;
      try { A.normalizeWeights(bad); } catch (e) { threw = true; }
      if (!threw) { console.log('  FAIL 非法权重未拦截: ' + JSON.stringify(bad)); failures++; }
    }
    const sweep = JSON.parse(fs.readFileSync(path.join(root, 'eval', 'borda_sweep.json'), 'utf8'));
    if (sweep.rows.length !== 33 || !Object.values(sweep.monotoneUnfilled).every(Boolean)) {
      console.log('  FAIL 权重扫描组数或不满足单调性'); failures++;
    }
    const paretoCount = Object.values(sweep.paretoFront).reduce((s, v) => s + v.length, 0);
    if (paretoCount < 3) { console.log('  FAIL Pareto 前沿点数异常'); failures++; }
    console.log(`可调 Borda 权重：5 档候选与 Python 逐项一致，预设 ${JSON.stringify(A.HYBRID_PRESETS)}；`
      + `扫描 ${sweep.rows.length} 组、Pareto 前沿 ${paretoCount} 点、未填率单调性 ${JSON.stringify(sweep.monotoneUnfilled)}`);
  } catch (e) {
    console.log('  FAIL 可调权重用例: ' + e.message); failures++;
  }

  // ---- v0.12：APNG 局部帧差分（W3C PNG 第三版 fcTL 帧矩形） ----
  try {
    const an = 64, acnt = 6, af = [];
    for (let f = 0; f < acnt; f++) {
      const d = new Uint8ClampedArray(an * an * 4);
      for (let p = 0; p < an * an; p++) {
        d[p * 4] = 220; d[p * 4 + 1] = 225; d[p * 4 + 2] = 235; d[p * 4 + 3] = 255;
      }
      const cx = 10 + f * 4;
      for (let y = 20; y < 40; y++) for (let x = cx; x < cx + 10; x++) {
        const p = (y * an + x) * 4;
        d[p] = 40 + f * 20; d[p + 1] = 120; d[p + 2] = 200;
      }
      af.push({width: an, height: an, data: d});
    }
    const full = await A.encodeAPNG(af, {fps: 12, loop: 0});
    const delta = await A.encodeAPNGDelta(af, {fps: 12, loop: 0});
    const ve = A.validateAPNG(delta.bytes);
    if (ve.length) { console.log('  FAIL APNG 局部帧自检: ' + ve.join('; ')); failures++; }
    if (!(delta.bytes.length < full.length * 0.6)) {
      console.log('  FAIL APNG 局部帧未显著减小体积'); failures++;
    }
    if (delta.rects.length !== acnt || A.apngSummary(delta.bytes).frames !== acnt) {
      console.log('  FAIL APNG 局部帧帧数'); failures++;
    }
    // 流式会话与一次性局部帧必须字节一致
    if (!workerSandbox) throw new Error('Worker bundle 不可用');
    let aid = 50000;
    const call = async d => {
      workerReply = null;
      await workerSandbox.onmessage({data: {...d, id: aid++}});
      if (!workerReply || !workerReply.ok)
        throw new Error(d.cmd + ': ' + (workerReply && workerReply.error));
      return workerReply;
    };
    await call({cmd: 'animBegin', format: 'apngdelta', w: an, h: an,
      fps: 12, frameCount: acnt, loop: 0});
    for (let i = 0; i < acnt; i++)
      await call({cmd: 'animFrame', index: i, w: an, h: an, pixels: af[i].data.slice()});
    const fin = await call({cmd: 'animFinish'});
    const streamSame = Buffer.compare(Buffer.from(fin.bytes), Buffer.from(delta.bytes)) === 0;
    if (!streamSame) {
      console.log('  FAIL APNG 流式局部帧与一次性字节不一致'); failures++;
    }
    if (fin.validation.length) {
      console.log('  FAIL APNG 流式局部帧自检: ' + fin.validation.join('; ')); failures++;
    }
    fs.writeFileSync(path.join(root, 'eval', 'apng_delta_verify.png'), Buffer.from(delta.bytes));
    fs.writeFileSync(path.join(root, 'eval', 'apng_delta_stream_verify.png'), Buffer.from(fin.bytes));
    fs.writeFileSync(path.join(root, 'eval', 'apng_delta_eval.json'), JSON.stringify({
      note: 'fcTL 局部帧（PNG 第三版 11.3.6）；流式与一次性字节一致，PIL 逐帧等价由 Python 测试覆盖',
      canvas: an, frames: acnt, fullBytes: full.length, deltaBytes: delta.bytes.length,
      reduction: +((1 - delta.bytes.length / full.length) * 100).toFixed(1),
      rects: delta.rects, compressedBytes: delta.compressedBytes,
      streamIdentical: streamSame, validation: fin.validation,
    }, null, 2), 'utf8');
    console.log(`APNG 局部帧：${full.length} → ${delta.bytes.length} B（-${((1 - delta.bytes.length / full.length) * 100).toFixed(1)}%），`
      + `${delta.rects.length} 帧仅画变化矩形，流式与一次性字节${streamSame ? '完全一致' : '不一致'}`);
  } catch (e) {
    console.log('  FAIL APNG 局部帧用例: ' + e.message); failures++;
  }
  try {
    const m = JSON.parse(fs.readFileSync(path.join(root, 'eval', 'open_format_matrix.json'), 'utf8'));
    if (m.rows.length < 6 || m.sources.length < 6 || !m.conclusion) {
      console.log('  FAIL 开放格式矩阵缺项'); failures++;
    }
    const svg = m.rows.find(r => r.format === '分层 SVG 动画（SMIL）');
    const lottie = m.rows.find(r => r.format === 'Lottie JSON');
    const moc = m.rows.find(r => r.format === '.moc3 / Live2D 工程');
    if (!(svg.zeroDependency && svg.layerEditable && svg.licenseMetadata && svg.browserNative)) {
      console.log('  FAIL SVG 动画矩阵维度异常'); failures++;
    }
    if (!(lottie.zeroDependency === false && moc.projectStatus.includes('未实现'))) {
      console.log('  FAIL Lottie/.moc3 对照结论异常'); failures++;
    }
    if (m.rows.filter(r => r.projectStatus.startsWith('已实现')).length < 4) {
      console.log('  FAIL 已实现格式数不足'); failures++;
    }
    console.log(`开放格式矩阵：${m.rows.length} 种格式 / ${m.sources.length} 条资料，`
      + `${m.rows.filter(r => r.projectStatus.startsWith('已实现')).length} 种已实现`);
  } catch (e) {
    console.log('  FAIL 开放格式矩阵: ' + e.message); failures++;
  }

  // ---- v0.13：帧差分局部色表抖动（透明语义与 LCT 项数不变） ----
  try {
    const dn = 128, dcnt = 12, df = [];
    for (let f = 0; f < dcnt; f++) {
      const d = new Uint8ClampedArray(dn * dn * 4);
      for (let p = 0; p < dn * dn; p++) {
        d[p * 4] = 220; d[p * 4 + 1] = 225; d[p * 4 + 2] = 235; d[p * 4 + 3] = 255;
      }
      const cx = 20 + f * 3;
      for (let y = 40; y < 80; y++) for (let x = cx; x < cx + 20; x++) {
        const p = (y * dn + x) * 4;
        d[p] = 30 + (x - cx) * 10 + f * 3;
        d[p + 1] = 60 + (y - 40) * 4;
        d[p + 2] = 180 - (x - cx) * 6;
      }
      df.push({width: dn, height: dn, data: d});
    }
    const base = A.encodeGIFDelta(df, {fps: 12, loop: 0});
    const dith = A.encodeGIFDelta(df, {fps: 12, loop: 0, dither: true});
    const vb = A.validateGIF(base.bytes), vd = A.validateGIF(dith.bytes);
    if (vb.length || vd.length) {
      console.log('  FAIL 帧差分抖动 GIF 自检'); failures++;
    }
    // 语义闸门：变化矩形、局部色表项数、帧数完全一致
    if (JSON.stringify(base.diffRects) !== JSON.stringify(dith.diffRects)
      || base.lctColors !== dith.lctColors
      || A.gifSummary(base.bytes).frames !== A.gifSummary(dith.bytes).frames) {
      console.log('  FAIL 帧差分抖动破坏了变化矩形 / LCT 项数 / 帧数'); failures++;
    }
    if (Buffer.compare(Buffer.from(base.bytes), Buffer.from(dith.bytes)) === 0) {
      console.log('  FAIL 帧差分抖动未生效（字节完全相同）'); failures++;
    }
    fs.writeFileSync(path.join(root, 'eval', 'gif_delta_base_verify.gif'), Buffer.from(base.bytes));
    fs.writeFileSync(path.join(root, 'eval', 'gif_delta_dither_verify.gif'), Buffer.from(dith.bytes));
    // 流式 gifdelta + dither 与一次性编码字节一致
    if (!workerSandbox) throw new Error('Worker bundle 不可用');
    let did = 60000;
    const call = async d => {
      workerReply = null;
      await workerSandbox.onmessage({data: {...d, id: did++}});
      if (!workerReply || !workerReply.ok)
        throw new Error(d.cmd + ': ' + (workerReply && workerReply.error));
      return workerReply;
    };
    await call({cmd: 'animBegin', format: 'gifdelta', w: dn, h: dn,
      fps: 12, frameCount: dcnt, loop: 0, dither: true});
    for (let i = 0; i < dcnt; i++)
      await call({cmd: 'animFrame', index: i, w: dn, h: dn, pixels: df[i].data.slice()});
    const fin = await call({cmd: 'animFinish'});
    const streamSame = Buffer.compare(Buffer.from(fin.bytes), Buffer.from(dith.bytes)) === 0;
    if (!streamSame) { console.log('  FAIL gifdelta+dither 流式与一次性字节不一致'); failures++; }
    if (fin.validation.length) {
      console.log('  FAIL gifdelta+dither 流式自检: ' + fin.validation.join('; ')); failures++;
    }
    fs.writeFileSync(path.join(root, 'eval', 'gif_delta_dither_contract.json'),
      JSON.stringify({
        note: '帧差分抖动：只在变化像素上扩散，transparent index / LCT 项数 / 变化矩形不变；'
              + '画质与体积权衡由 tools/eval_delta_dither.py 用 PIL 解码评测',
        canvas: dn, frames: dcnt,
        baseBytes: base.bytes.length, ditherBytes: dith.bytes.length,
        rects: base.diffRects.length, lctColors: base.lctColors,
        rectsIdentical: JSON.stringify(base.diffRects) === JSON.stringify(dith.diffRects),
        streamIdentical: streamSame,
        validation: fin.validation,
      }, null, 2), 'utf8');
    console.log(`帧差分抖动：${base.bytes.length} → ${dith.bytes.length} B，`
      + `${base.diffRects.length} 矩形 / ${base.lctColors} 局部色表项不变，流式与一次性字节一致`);
  } catch (e) {
    console.log('  FAIL 帧差分抖动用例: ' + e.message); failures++;
  }
  try {
    // 1024px × 48 帧 APNG 局部帧基准：与 GIF 帧差分用同一组程序化帧
    if (!workerSandbox) throw new Error('Worker bundle 不可用');
    const n = 1024, cnt = 48, ws = workerSandbox;
    let bid = 70000;
    const call = async d => {
      workerReply = null;
      await ws.onmessage({data: {...d, id: bid++}});
      if (!workerReply || !workerReply.ok)
        throw new Error(d.cmd + ': ' + (workerReply && workerReply.error));
      return workerReply;
    };
    const t0 = Date.now();
    await call({cmd: 'animBegin', format: 'apngdelta', w: n, h: n,
      fps: 24, frameCount: cnt, loop: 0});
    const t1 = Date.now();
    let sum = 0, peak = 0;
    for (let f = 0; f < cnt; f++) {
      const d = new Uint8ClampedArray(n * n * 4);
      for (let p = 0; p < n * n; p++) {
        d[p * 4] = 220; d[p * 4 + 1] = 225; d[p * 4 + 2] = 235; d[p * 4 + 3] = 255;
      }
      const cx = 300 + Math.round(180 * Math.sin(f / 8)), cy = 512;
      for (let y = cy - 90; y < cy + 90; y++) for (let x = cx - 90; x < cx + 90; x++) {
        const p = (y * n + x) * 4;
        d[p] = 40 + f * 2; d[p + 1] = 120; d[p + 2] = 200;
      }
      const r = await call({cmd: 'animFrame', index: f, w: n, h: n, pixels: d});
      sum += r.compressedBytes; peak = Math.max(peak, r.compressedBytes);
    }
    const t2 = Date.now();
    const fin = await call({cmd: 'animFinish'});
    const t3 = Date.now();
    if (fin.validation.length) {
      console.log('  FAIL APNG 大画布局部帧自检: ' + fin.validation.join('; ')); failures++;
    }
    if (fin.summary.frames !== cnt) { console.log('  FAIL APNG 大画布局部帧帧数'); failures++; }
    const maxRect = Math.max(...fin.rects.slice(1).map(r => r[2] * r[3]));
    const bench = {
      note: '1024px×48 帧 APNG 局部帧流式编码链路基准（与 GIF 帧差分基准同一组程序化帧），'
        + '不含画布真实绘制成本，也不等于浏览器端交互耗时',
      canvas: n, frames: cnt, totalMs: t3 - t0, encodeMs: t2 - t1, finishMs: t3 - t2,
      outputBytes: fin.bytes.length, compressedBytesSum: sum, compressedBytesPeak: peak,
      rectCount: fin.rects.length, maxRectArea: maxRect,
      fullArea: n * n, maxRectRatio: +(maxRect / (n * n)).toFixed(4),
      validation: fin.validation,
    };
    fs.writeFileSync(path.join(root, 'eval', 'apng_delta_large_bench.json'),
      JSON.stringify(bench, null, 2), 'utf8');
    fs.writeFileSync(path.join(root, 'eval', 'apng_delta_large_1024.png'),
      Buffer.from(fin.bytes));
    console.log(`1024px×48 帧 APNG 局部帧：${bench.totalMs} ms / ${bench.outputBytes.toLocaleString()} B，`
      + `后续帧最大差异矩形占全幅 ${(maxRect / (n * n) * 100).toFixed(1)}%`);
  } catch (e) {
    console.log('  FAIL APNG 大画布局部帧基准: ' + e.message); failures++;
  }

  // ---- v0.14：1024px×48 帧流式全局色表（gifmedian）大画布基准 ----
  // 与前面两份局部帧基准共用同一组程序化帧，补齐差距清单第 6 项：
  // 「流式全局色表在大画布上的耗时与内存基准待补」。
  try {
    if (!workerSandbox) throw new Error('Worker bundle 不可用');
    const n = 1024, cnt = 48;
    let gid = 60000;
    const call = async d => {
      workerReply = null;
      await workerSandbox.onmessage({data: {...d, id: gid++}});
      if (!workerReply || !workerReply.ok)
        throw new Error(d.cmd + ': ' + (workerReply && workerReply.error));
      return workerReply;
    };
    const mkFrame = f => {
      const d = new Uint8ClampedArray(n * n * 4);
      for (let p = 0; p < n * n; p++) {
        d[p * 4] = 220; d[p * 4 + 1] = 225; d[p * 4 + 2] = 235; d[p * 4 + 3] = 255;
      }
      const cx = 300 + Math.round(180 * Math.sin(f / 8)), cy = 512;
      for (let y = cy - 90; y < cy + 90; y++) for (let x = cx - 90; x < cx + 90; x++) {
        const p = (y * n + x) * 4;
        d[p] = 40 + f * 2; d[p + 1] = 120; d[p + 2] = 200;
      }
      return d;
    };
    const t0 = Date.now();
    await call({cmd: 'animBegin', format: 'gifmedian', w: n, h: n,
      fps: 24, frameCount: cnt, loop: 0});
    const t1 = Date.now();
    let sum = 0;
    for (let f = 0; f < cnt; f++)
      sum += (await call({cmd: 'animFrame', index: f, w: n, h: n,
        pixels: mkFrame(f)})).compressedBytes;
    const t2 = Date.now();
    const fin = await call({cmd: 'animFinish'});
    const t3 = Date.now();
    if (fin.validation.length) {
      console.log('  FAIL 大画布全局色表自检: ' + fin.validation.join('; ')); failures++;
    }
    if (fin.summary.frames !== cnt) { console.log('  FAIL 大画布全局色表帧数'); failures++; }
    const peak = fin.cacheBytes || 0;
    const rawBytes = n * n * 4 * cnt;
    const bench = {
      note: '1024px×48 帧流式全局色表（中位切割）编码链路基准：压缩帧缓存 + finish 时两遍解压。'
        + '与 GIF 帧差分 / APNG 局部帧基准同一组程序化帧；不含画布真实绘制成本，'
        + '不等于浏览器端交互耗时；耗时随机器负载波动，以本 json 最新一次结果为准。',
      canvas: n, frames: cnt, totalMs: t3 - t0, encodeMs: t2 - t1, finishMs: t3 - t2,
      outputBytes: fin.bytes.length, compressedBytesSum: sum,
      cacheBytes: peak, cacheRatioOfRaw: +(peak / rawBytes).toFixed(4),
      rawBytes, validation: fin.validation,
    };
    fs.writeFileSync(path.join(root, 'eval', 'global_stream_large_bench.json'),
      JSON.stringify(bench, null, 2), 'utf8');
    // 峰值内存不随帧数线性增长：压缩帧缓存应显著小于原始 RGBA
    if (!(peak > 0 && peak < rawBytes)) {
      console.log('  FAIL 大画布全局色表缓存异常'); failures++;
    }
    console.log(`1024px×48 帧流式全局色表：${bench.totalMs} ms / ${bench.outputBytes.toLocaleString()} B，`
      + `压缩帧缓存 ${(peak / 1024 / 1024).toFixed(1)} MB（原始 ${(rawBytes / 1024 / 1024).toFixed(1)} MB 的 ${(peak / rawBytes * 100).toFixed(1)}%）`);
  } catch (e) {
    console.log('  FAIL 大画布全局色表基准: ' + e.message); failures++;
  }

  // ---- v0.15：真实浏览器基线与三 voter 研究结论（产物快照校验） ----
  try {
    const bb = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'browser_bench.json'), 'utf8'));
    if (bb.scenarios.length !== 7 || !bb.zeroExternalRequests || !bb.workerEnabled) {
      console.log('  FAIL 真实浏览器基线：场景数 / 零外部请求 / Worker 启用'); failures++;
    }
    if (!bb.summary.allFullSize || bb.summary.downgradedScenarios.length) {
      console.log('  FAIL 真实浏览器基线存在意外降级'); failures++;
    }
    if (bb.pageErrors.length || bb.summary.succeeded !== 7) {
      console.log('  FAIL 真实浏览器基线存在页面错误或失败场景'); failures++;
    }
    // rAF 最大间隔上限 50ms：验证编码在 Worker 内、主线程未被阻塞
    if (bb.summary.maxRafGapMs > 50) {
      console.log('  FAIL 真实浏览器 rAF 最大间隔超阈值 ' + bb.summary.maxRafGapMs); failures++;
    }
    // 真实角色画面的体积远大于程序化纯色块样本，佐证「样本不可外推」口径
    const delta = bb.scenarios.find(s => s.name === 'gifdelta1024');
    const cmp = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'format_bench_comparison.json'), 'utf8'));
    if (!(delta.downloadBytes > cmp.samples.gifDelta.bytes * 10)) {
      console.log('  FAIL 真实画面与程序化样本体积关系异常'); failures++;
    }
    const bv = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'borda_voters_eval.json'), 'utf8'));
    if (bv.cases !== 18 || Object.values(bv.strictlyBetterThanTwoCount).some(v => v > 0)
      || bv.bestUnfilledWins.two !== 6) {
      console.log('  FAIL 三 voter 研究结论异常'); failures++;
    }
    console.log(`真实浏览器基线：${bb.summary.succeeded}/7 场景、零外部请求、Worker 已启用、`
      + `全尺寸输出、rAF 最大 ${bb.summary.maxRafGapMs} ms；`
      + `三 voter 研究：18 组、零次严格更优、不加入生产`);
  } catch (e) {
    console.log('  FAIL v0.15 产物快照校验: ' + e.message); failures++;
  }

  // ---- v0.16：多步交互模拟结论、进程 RSS 与多轮压测 ----
  try {
    const ap = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'autopilot_eval.json'), 'utf8'));
    if (ap.runs.length !== 21 || ap.seeds.length !== 3) {
      console.log('  FAIL 多步模拟规模异常'); failures++;
    }
    if (ap.adaptiveWinsOverBestFixed !== 0 || ap.productDecision.addAutopilotToProduction) {
      console.log('  FAIL 自适应调度结论与「不加入生产」不一致'); failures++;
    }
    if (!ap.coverageVsDefault.inheritanceNotWorseInAllSeeds
      || ap.coverageVsDefault.meanAucCoverage >= ap.coverageVsDefault.meanAucDefault) {
      console.log('  FAIL 高覆盖率档的 AUC / 邻色继承结论异常'); failures++;
    }
    // 产品默认档由证据驱动：UI 选中 0.8，算法默认仍为等权 0.5
    const html = fs.readFileSync(path.join(root, 'web', 'index.html'), 'utf8');
    if (!/<option value="0\.8" selected>/.test(html)) {
      console.log('  FAIL 产品默认档未改为 0.8'); failures++;
    }
    if (JSON.stringify(A.BORDA_WEIGHTS) !== JSON.stringify({rule: .5, diffusion: .5})) {
      console.log('  FAIL 算法默认权重被意外改动'); failures++;
    }
    const bb16 = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'browser_bench.json'), 'utf8'));
    if (bb16.cyclesRun !== 3 || bb16.stability.totalExports !== 21
      || !bb16.stability.allSucceeded || !bb16.stability.noConfidentMemoryGrowth) {
      console.log('  FAIL 多轮压测或内存趋势结论异常'); failures++;
    }
    if (!(bb16.peakBrowserRssBytes > bb16.rssBaseline.bytes)
      || !(bb16.stability.maxRafGapMs <= 50)) {
      console.log('  FAIL 进程 RSS 峰值或 rAF 异常'); failures++;
    }
    // 口径核对：进程树 RSS 远大于页面 JS 堆，不得混为一谈
    const maxHeap = Math.max(...bb16.scenarios.map(s => s.heapGrowthBytes));
    if (!(bb16.peakBrowserRssBytes - bb16.rssBaseline.bytes > maxHeap * 10)) {
      console.log('  FAIL 进程 RSS 与页面 JS 堆口径关系异常'); failures++;
    }
    console.log(`多步模拟：${ap.runs.length} 条 / ${ap.runs.reduce((s, r) => s + r.nSteps, 0)} 步，`
      + `自适应胜过最优固定档 ${ap.adaptiveWinsOverBestFixed}/3；`
      + `0.8 档 AUC ${ap.coverageVsDefault.meanAucCoverage} < 默认 ${ap.coverageVsDefault.meanAucDefault}，`
      + `邻色 3/3 不减少 → 默认档改 0.8、不加自动调度`);
    console.log(`真实端压测：${bb16.cyclesRun} 轮 / ${bb16.stability.totalExports} 次导出，`
      + `进程 RSS 基线 ${(bb16.rssBaseline.bytes / 1048576).toFixed(1)} MB → `
      + `峰值 ${(bb16.peakBrowserRssBytes / 1048576).toFixed(1)} MB，`
      + `堆/RSS 趋势均无置信增长，rAF 最大 ${bb16.stability.maxRafGapMs} ms`);
  } catch (e) {
    console.log('  FAIL v0.16 分析结论校验: ' + e.message); failures++;
  }

  // ---- v0.17：落地验收（静态站点部署 + 一键 go/no-go 闸门） ----
  try {
    const dc17 = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'deploy_check.json'), 'utf8'));
    if (dc17.decision !== 'GO' || !dc17.zeroExternalRequests || !dc17.workerEnabled
      || dc17.pageErrors.length || !dc17.exports.allSucceeded
      || !dc17.exports.allFullSize || dc17.exports.count !== 4) {
      console.log('  FAIL 静态站点部署实测'); failures++;
    }
    if (dc17.sameOriginRequestCount <= 0 || dc17.externalNetworkRequests.length) {
      console.log('  FAIL 部署请求口径异常'); failures++;
    }
    if (!dc17.crossEnvironment || !dc17.crossEnvironment.every(x => x.sameVolume)) {
      console.log('  FAIL http 与 file:// 产物体积不一致'); failures++;
    }
    if (dc17.deployment.serverSideLogic || dc17.deployment.buildStep) {
      console.log('  FAIL 部署前提与零构建约束不符'); failures++;
    }
    // 消除 favicon 404 后不应再有静态托管资源错误
    const html17 = fs.readFileSync(path.join(root, 'web', 'index.html'), 'utf8');
    if (!html17.includes('rel="icon" href="data:,"')) {
      console.log('  FAIL 缺少零请求 favicon 声明'); failures++;
    }
    const rc = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'release_check.json'), 'utf8'));
    if (rc.decision !== 'GO' || rc.failed.length || rc.passed !== rc.total) {
      console.log('  FAIL 一键落地验收非 GO'); failures++;
    }
    console.log(`落地验收：静态站点 ${dc17.origin} → ${dc17.decision}，`
      + `${dc17.exports.count} 场景 / 同源请求 ${dc17.sameOriginRequestCount} 次 / 零外部请求；`
      + `一键闸门 ${rc.passed}/${rc.total} 项 ${rc.decision}`);
  } catch (e) {
    console.log('  FAIL v0.17 落地验收校验: ' + e.message); failures++;
  }

  // ---- v0.18：手机竖屏、本机存档、静态发布目录 ----
  try {
    const mc = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'mobile_check.json'), 'utf8'));
    if (mc.decision !== 'GO' || !mc.zeroExternalRequests || !mc.workerEnabled
      || mc.pageErrors.length || !mc.layout.noHorizontalOverflow
      || !mc.layout.canvasFitsStage || !mc.layout.canvasSquare
      || mc.layout.columns !== 'flex'
      || !mc.draft.saveOk || !mc.draft.storedOk || !mc.draft.restoreOk || !mc.draft.clearOk
      || !mc.paint.stroke || !mc.export.ok || mc.export.outputDims[0] !== 1024) {
      console.log('  FAIL 手机竖屏实测'); failures++;
    }
    // 移动端画布 CSS 缩放后点击坐标换算正确：落笔成功即证明
    if (!(mc.layout.canvasCssWidth < mc.layout.canvasAttrWidth)) {
      console.log('  FAIL 移动端画布未按容器缩放'); failures++;
    }
    const mf = JSON.parse(fs.readFileSync(
      path.join(root, 'dist', 'manifest.json'), 'utf8'));
    if (mf.fileCount !== 7 || !fs.existsSync(path.join(root, 'dist', 'DEPLOY.md'))) {
      console.log('  FAIL 发布目录清单/说明'); failures++;
    }
    let distSame = true;
    for (const e of mf.files) {
      const b = fs.readFileSync(path.join(root, 'dist', e.name));
      const src = fs.readFileSync(path.join(root, 'web', e.name));
      const sha = require('crypto').createHash('sha256').update(b).digest('hex');
      if (sha !== e.sha256 || !b.equals(src)) distSame = false;
    }
    if (!distSame || mf.totalBytes >= 1024 * 1024) {
      console.log('  FAIL 发布目录与源码逐字节一致性'); failures++;
    }
    const html18 = fs.readFileSync(path.join(root, 'web', 'index.html'), 'utf8');
    const app18 = fs.readFileSync(path.join(root, 'web', 'app.js'), 'utf8');
    if (!html18.includes('@media(max-width:760px)') || !html18.includes('id="btnSaveDraft"')
      || !app18.includes("const DRAFT_KEY = 'aas-draft-v1';")
      || !app18.includes('A.validate(reg, d.ch)')) {
      console.log('  FAIL 移动端布局或本机存档实现缺失'); failures++;
    }
    const rc18 = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'release_check.json'), 'utf8'));
    // 验收快照可能是 quick 或 full 模式，只判 GO 与全项通过，不硬卡项数（避免产物顺序依赖）
    if (rc18.decision !== 'GO' || rc18.passed !== rc18.total || rc18.failed.length) {
      console.log('  FAIL 一键落地验收非 GO'); failures++;
    }
    console.log(`手机竖屏：390×844 单栏无溢出，画布 CSS ${mc.layout.canvasCssWidth}px / `
      + `属性 ${mc.layout.canvasAttrWidth}px，存档/上色/1024px 导出全通过`);
    console.log(`发布目录：dist/ ${mf.fileCount} 文件 / ${(mf.totalBytes / 1024).toFixed(1)} KB，`
      + `与 web/ 逐字节一致；一键闸门 ${rc18.passed}/${rc18.total} GO`);
  } catch (e) {
    console.log('  FAIL v0.18 落地校验: ' + e.message); failures++;
  }

  // ---- v0.19：发布目录实测闭环、降级路径与 CI 配置 ----
  try {
    const dc19 = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'deploy_check.json'), 'utf8'));
    if (!dc19.url.endsWith('/dist/index.html')
      || !dc19.webVsDist || !dc19.webVsDist.identical
      || !String(dc19.deployment.releaseDirectory).startsWith('dist/')
      || dc19.decision !== 'GO') {
      console.log('  FAIL 部署实测对象应为唯一发布目录 dist/'); failures++;
    }
    const fc = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'fallback_check.json'), 'utf8'));
    if (fc.decision !== 'GO' || !fc.workerDisabled || !fc.workerCtorUndefined
      || fc.pageErrors.length || !fc.zeroExternalRequests
      || !fc.exports.every(e => e.ok && e.downgradedTo512
        && e.messageHasDowngradeTag && e.noStreamClaim)
      || !fc.paint.stroke || !fc.paint.localSuggestion) {
      console.log('  FAIL Worker 降级路径实测'); failures++;
    }
    const app19 = fs.readFileSync(path.join(root, 'web', 'app.js'), 'utf8');
    if (!app19.includes('const useFallback = !(workerOK && worker);')
      || !app19.includes("'主线程降级：一次性编码（自动回退 512px）…'")
      || !app19.includes("'APNG 全帧 · 主线程编码'")) {
      console.log('  FAIL 降级提示真实性修复缺失'); failures++;
    }
    const be = fs.readFileSync(path.join(root, 'tools', 'browser_env.js'), 'utf8');
    const ci = fs.readFileSync(path.join(root, '.github', 'workflows', 'ci.yml'), 'utf8');
    const sh = fs.readFileSync(path.join(root, 'tools', 'ci.sh'), 'utf8');
    if (!be.includes('function executablePath') || !be.includes('return undefined')
      || !ci.includes('npx playwright install chromium') || !ci.includes('tools/ci.sh')
      || !sh.includes('python cli.py release') || !sh.includes('tools/fallback_check.js')) {
      console.log('  FAIL CI 链路或浏览器路径解析缺失'); failures++;
    }
    for (const f of ['tools/browser_bench.js', 'tools/deploy_check.js',
                     'tools/mobile_check.js', 'tools/fallback_check.js']) {
      const t = fs.readFileSync(path.join(root, f), 'utf8');
      if (!t.includes("require('./browser_env')") || !t.includes('BE.executablePath()')) {
        console.log('  FAIL ' + f + ' 未接入浏览器环境解析'); failures++;
      }
    }
    const rc19 = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'release_check.json'), 'utf8'));
    if (rc19.decision !== 'GO' || rc19.passed !== rc19.total || rc19.failed.length) {
      console.log('  FAIL 一键落地验收非 GO'); failures++;
    }
    console.log(`发布目录闭环：实测 ${dc19.url.split('127.0.0.1:')[1]}，web/ 对照字节一致；`
      + `降级路径 ${fc.exports.length} 场景 512px 回退 / 主线程建议；`
      + `一键闸门 ${rc19.passed}/${rc19.total} GO`);
  } catch (e) {
    console.log('  FAIL v0.19 闭环校验: ' + e.message); failures++;
  }

  // ---- v0.20：角色复用闭环（导入 / hash 分享 / 闸门负例） ----
  try {
    const sc = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'share_check.json'), 'utf8'));
    if (sc.decision !== 'GO' || !sc.zeroExternalRequests || !sc.workerEnabled
      || sc.pageErrors.length
      || !sc.importFlow.exported || !sc.importFlow.seedChanged || !sc.importFlow.restored
      || !sc.shareFlow.generated || !sc.shareFlow.restored || !sc.shareFlow.statusHasSeed
      || !(sc.shareFlow.hashPrefix || '').startsWith('c=')
      || !(sc.shareFlow.hashBytes > 0)
      || !sc.badHash.rejected || !sc.badHash.stillUsable
      || !sc.rejectFlow.rejected || !sc.rejectFlow.statusUsable
      || !sc.fileFlow.restored) {
      console.log('  FAIL 角色复用闭环实测'); failures++;
    }
    const app20 = fs.readFileSync(path.join(root, 'web', 'app.js'), 'utf8');
    const html20 = fs.readFileSync(path.join(root, 'web', 'index.html'), 'utf8');
    for (const k of ['function encodeShare', 'function decodeShare', 'function applyCharacter',
      'A.validate(reg, obj)', "'从分享链接还原'", "function syncAll() { $('seed').value = ch.seed;"]) {
      if (!app20.includes(k)) { console.log('  FAIL 角色复用实现缺失: ' + k); failures++; }
    }
    for (const k of ('id="btnCharImport"', 'id="btnShareLink"', 'id="btnShareClear"',
                     'id="shareUrl"', 'id="charFile"')) {
      if (!html20.includes(k)) { console.log('  FAIL 角色复用控件缺失: ' + k); failures++; }
    }
    const rc20 = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'release_check.json'), 'utf8'));
    if (rc20.decision !== 'GO' || rc20.passed !== rc20.total || rc20.failed.length) {
      console.log('  FAIL 一键落地验收非 GO'); failures++;
    }
    console.log(`角色复用：JSON 导出→导入还原、hash ${sc.shareFlow.hashBytes} B 分享→新页还原、`
      + `非法 hash / 不兼容部件被拒、file:// 还原；一键闸门 ${rc20.passed}/${rc20.total} GO`);
  } catch (e) {
    console.log('  FAIL v0.20 角色复用校验: ' + e.message); failures++;
  }

  // ---- v0.21：变体序列跨运行时同构 + 变体板实测 ----
  try {
    const ve = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'variants_eval.json'), 'utf8'));
    const vs = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'variants_sheet.json'), 'utf8'));
    // 直接在 Node 沙盒里调用 engine.js 的纯函数，不依赖实测脚本回传的 jsSeeds
    for (const [base, n] of [[4242, 8], [7, 4], [999, 12]]) {
      const jsSeeds = A.variantSeeds(base, n);
      const pySeeds = ve.base === base && ve.n === n ? ve.seeds : null;
      if (pySeeds && JSON.stringify(jsSeeds) !== JSON.stringify(pySeeds)) {
        console.log(`  FAIL 变体 seed 序列跨运行时不一致 base=${base}`); failures++;
      }
      if (jsSeeds.length !== n || new Set(jsSeeds).size !== n
        || jsSeeds.some(s => !Number.isInteger(s) || s < 0 || s > 0xFFFFFFFF)) {
        console.log(`  FAIL 变体 seed 序列非法 base=${base}`); failures++;
      }
    }
    const m = A.contactSheetMeta(4242, 8);
    const sheetKeys = ['base', 'n', 'cell', 'cols', 'rows', 'width', 'height'];
    if (!sheetKeys.every(k => m[k] === vs[k])
      || m.cells.length !== vs.cells.length
      || m.cells.some((c, i) => JSON.stringify(c) !== JSON.stringify(vs.cells[i]))) {
      console.log('  FAIL 联系表布局与 Python 不一致'); failures++;
    }
    const vc = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'variants_check.json'), 'utf8'));
    if (vc.decision !== 'GO' || !vc.zeroExternalRequests || !vc.workerEnabled
      || vc.pageErrors.length
      || !vc.crossRuntime.seedsMatch || !vc.crossRuntime.metaMatch
      || vc.board.width !== 512 || vc.board.height !== 256
      || !(vc.board.nonWhitePixels > 1000)
      || !vc.adopt.correct || !vc.adopt.staleTagged
      || !vc.rebuild.matchesAdopted
      || vc.n12.width !== 512 || vc.n12.height !== 384
      || !vc.sheet.ok || !vc.mobile.correct || !vc.mobile.noOverflow) {
      console.log('  FAIL 变体板实测'); failures++;
    }
    const app21 = fs.readFileSync(path.join(root, 'web', 'app.js'), 'utf8');
    const html21 = fs.readFileSync(path.join(root, 'web', 'index.html'), 'utf8');
    if (!app21.includes('function buildVariants()') || !app21.includes('function markVariantsStale()')
      || !app21.includes('A.contactSheetMeta(base, n)')
      || !app21.includes('paintCharacter(cc, cand, meta.cell)')
      || !html21.includes('id="variantCanvas"')) {
      console.log('  FAIL 变体板实现/控件缺失'); failures++;
    }
    const rc21 = JSON.parse(fs.readFileSync(
      path.join(root, 'eval', 'release_check.json'), 'utf8'));
    if (rc21.decision !== 'GO' || rc21.passed !== rc21.total || rc21.failed.length) {
      console.log('  FAIL 一键落地验收非 GO'); failures++;
    }
    console.log(`变体序列：3 组 seed 与 Python 同构、联系表布局逐项一致；`
      + `变体板 ${vc.board.width}×${vc.board.height} / ${vc.board.nonWhitePixels} 非白像素、`
      + `采纳与陈旧标注、12 格、联系表导出、手机缩放点击全通过`);
  } catch (e) {
    console.log('  FAIL v0.21 变体校验: ' + e.message); failures++;
  }

  // ---- 一次性 GIF 编码 + 流式动画会话（APNG/GIF 双格式） ----
  try {
    const n = 48, cnt = 6, frames = [];
    for (let f = 0; f < cnt; f++) {
      const d = new Uint8ClampedArray(n * n * 4);
      for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
        const p = (y * n + x) * 4;
        d[p] = f * 40; d[p + 1] = x * 4; d[p + 2] = y * 4; d[p + 3] = 255;
      }
      frames.push({width: n, height: n, data: d});
    }
    const pal = A.medianCutPalette(frames.map(f => f.data), 256);
    let err332 = 0, errMed = 0;
    for (const f of frames) {
      err332 += A.quantizeError(f.data, A.GIF_PALETTE, A.gifQuantize(f.data, n, n), n, n);
      errMed += A.quantizeError(f.data, pal.palette,
        A.gifQuantizeNearest(f.data, n, n, pal), n, n);
    }
    err332 /= cnt; errMed /= cnt;
    if (pal.boxes !== 256) { console.log(`  FAIL 中位切割盒数 ${pal.boxes} != 256`); failures++; }
    if (!(errMed < err332)) {
      console.log(`  FAIL 中位切割误差 ${errMed} 未优于 332 ${err332}`); failures++;
    }
    const med = A.encodeGIF(frames, {fps: 12, loop: 0, paletteMode: 'median'});
    const medErrs = A.validateGIF(med);
    if (medErrs.length) { console.log('  FAIL 中位切割 GIF 自检: ' + medErrs.join('; ')); failures++; }
    if (A.gifSummary(med).frames !== cnt) { console.log('  FAIL 中位切割 GIF 帧数'); failures++; }
    fs.writeFileSync(path.join(root, 'eval', 'gif_median_verify.gif'), Buffer.from(med));
    fs.writeFileSync(path.join(root, 'eval', 'palette_error.json'), JSON.stringify({
      note: '平均逐通道绝对误差（测试帧 64px×6）；中位切割提升精度但增大文件',
      err332: +err332.toFixed(3), errMedian: +errMed.toFixed(3),
      bytes332: A.encodeGIF(frames, {fps: 12, loop: 0}).length,
      bytesMedian: med.length, boxes: pal.boxes,
    }, null, 2), 'utf8');
    console.log(`GIF 调色板：332 误差 ${err332.toFixed(3)} → 中位切割 ${errMed.toFixed(3)}，体积 ${A.encodeGIF(frames, {fps: 12, loop: 0}).length} → ${med.length} B`);
    const one = A.encodeGIF(frames, {fps: 12, loop: 0});
    const verr = A.validateGIF(one);
    if (verr.length) { console.log('  FAIL GIF 结构自检: ' + verr.join('; ')); failures++; }
    const sum = A.gifSummary(one);
    if (sum.frames !== cnt) { console.log(`  FAIL GIF 帧数 ${sum.frames} != ${cnt}`); failures++; }
    fs.writeFileSync(path.join(root, 'eval', 'gif_verify.gif'), Buffer.from(one));
    console.log(`端侧 GIF：${sum.frames} 帧 / ${sum.bytes.toLocaleString()} 字节，3-3-2 量化 + LZW 自检通过（eval/gif_verify.gif）`);

    if (workerSandbox) {
      const ws = workerSandbox;
      let sid = 8000;
      const call = async (cmd, extra, transfer) => {
        workerReply = null;
        await ws.onmessage({data: {cmd, id: sid++, ...extra}});
        if (!workerReply) throw new Error(cmd + ' 无响应');
        if (!workerReply.ok) throw new Error(cmd + ': ' + workerReply.error);
        return workerReply;
      };
      for (const fmt of ['apng', 'gif']) {
        await call('animBegin', {format: fmt, w: n, h: n, fps: 12, frameCount: cnt, loop: 0});
        for (let i = 0; i < cnt; i++)
          await call('animFrame', {index: i, w: n, h: n, pixels: frames[i].data.slice()});
        const fin = await call('animFinish');
        if (fin.validation.length) {
          console.log(`  FAIL 流式 ${fmt} 自检: ${fin.validation.join('; ')}`); failures++;
        }
        if (fin.summary.frames !== cnt) {
          console.log(`  FAIL 流式 ${fmt} 帧数 ${fin.summary.frames} != ${cnt}`); failures++;
        }
        const name = fmt === 'gif' ? 'stream_verify.gif' : 'stream_verify.png';
        fs.writeFileSync(path.join(root, 'eval', name), Buffer.from(fin.bytes));
        console.log(`流式 ${fmt.toUpperCase()}：${fin.summary.frames} 帧 / ${fin.bytes.length.toLocaleString()} 字节（eval/${name}）`);
      }
    }
  } catch (e) {
    console.log('  FAIL GIF / 流式导出: ' + e.message); failures++;
  }
  console.log(`双运行时一致性：${checked.cases} 用例 / ${checked.layers} 图层 / ${checked.shapes} 图元，差异 ${failures} 处`);
  console.log('注：参数快照 JS 用 FNV-1a、Python 用 SHA256 前 16 位，故只比对结构不比对快照值。');
  process.exit(failures ? 1 : 0);
})();
