/* AAS engine.js — 与 Python core/ 同构的纯逻辑引擎（无 DOM 依赖）。
 * 浏览器与 Node 均可加载：同一份资产契约，两个运行时。
 * 对应报告「资产系统是唯一事实来源」与「端侧优先」。
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.AAS = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const RANGE_01 = new Set(['blink', 'smile', 'browRaise']);
  const RANGE_SIGNED = new Set(['gazeX', 'gazeY', 'headTilt']);
  const DEFAULT_EXPRESSION = {blink: 0, gazeX: 0, gazeY: 0, smile: 0.5,
    browRaise: 0, headTilt: 0, mouthOpen: 0};

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const deep = o => JSON.parse(JSON.stringify(o));
  function paramT(name, expr) {
    const v = Number(expr[name] || 0);
    return RANGE_SIGNED.has(name) ? clamp(v, -1, 1) : clamp(v, 0, 1);
  }
  function resolveColor(v, colors) {
    if (v == null || v === 'none') return null;
    if (typeof v === 'string' && v[0] === '$') {
      const k = v.slice(1);
      if (!(k in colors)) throw new Error('未定义的色槽: ' + k);
      return colors[k];
    }
    return v;
  }
  function affine(shape, fn) {
    const o = deep(shape);
    if (o.points) o.points = o.points.map(p => fn(p[0], p[1]));
    if (o.bbox) {
      const [x1, y1, x2, y2] = o.bbox;
      const pts = [[x1, y1], [x2, y1], [x1, y2], [x2, y2]].map(p => fn(p[0], p[1]));
      o.bbox = [Math.min(...pts.map(p => p[0])), Math.min(...pts.map(p => p[1])),
                Math.max(...pts.map(p => p[0])), Math.max(...pts.map(p => p[1]))];
    }
    return o;
  }
  const lerp = (pair, t) => pair[0] + (pair[1] - pair[0]) * t;

  const CURVE_INTERPS = ['linear', 'smooth', 'easeIn', 'easeOut', 'sine'];
  function curveValue(stops, t, interp) {
    // 与 Python core/shapes.py curve_value 同构
    if (!stops || !stops.length) return t;
    const pts = stops.slice().map(s => [+s[0], +s[1]]).sort((a, b) => a[0] - b[0]);
    if (t <= pts[0][0]) return pts[0][1];
    if (t >= pts[pts.length - 1][0]) return pts[pts.length - 1][1];
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i], b = pts[i + 1];
      if (a[0] <= t && t <= b[0]) {
        const u = b[0] > a[0] ? (t - a[0]) / (b[0] - a[0]) : 0;
        return a[1] + (b[1] - a[1]) * ease(interp || 'smooth', u);
      }
    }
    return pts[pts.length - 1][1];
  }
  function morphT(shape, expression) {
    // 无 curve 时与旧 paramT 完全一致；有 curve 时先归一化再经分段曲线映射
    const m = shape.morph || {}, param = m.param || '';
    let raw = paramT(param, expression);
    const curve = m.curve;
    if (!curve) return raw;
    const u = RANGE_SIGNED.has(param) ? (raw + 1) / 2 : raw;
    return curveValue(curve.stops || [], u, curve.interp || 'smooth');
  }
  function validateMorphCurve(shape) {
    const curve = (shape.morph || {}).curve;
    if (!curve) return [];
    const errs = [], stops = curve.stops;
    if (!stops || stops.length < 2) errs.push('curve 至少需 2 个停靠点');
    else {
      const ts = stops.map(s => +s[0]);
      if (ts.some((v, i) => i && v < ts[i - 1])) errs.push('curve 停靠点未按 t 排序');
      if (ts[0] < 0 || ts[ts.length - 1] > 1) errs.push('curve 停靠点 t 需在 [0,1]');
      for (const s of stops) if (!(+s[1] >= 0 && +s[1] <= 1)) errs.push('curve 强度 v 需在 [0,1]');
    }
    if (!CURVE_INTERPS.includes(curve.interp || 'smooth')) errs.push('未知曲线插值: ' + curve.interp);
    return errs;
  }
  // ---- 网格 deformer：与 Python core/mesh.py 同构，编译为既有 polygon 图元 ----
  const MESH_PARAMS = ['blink', 'gazeX', 'gazeY', 'smile', 'browRaise', 'headTilt'];
  function meshParam(param, expression) {
    const v = +(expression && expression[param]) || 0;
    return RANGE_SIGNED.has(param) ? clamp(v, -1, 1) : clamp(v, 0, 1);
  }
  function deformMeshVertices(mesh, expression) {
    const verts = mesh.vertices, weights = mesh.weights || [];
    return verts.map(([x, y], i) => {
      let dx = 0, dy = 0;
      for (const w of (weights[i] || [])) {
        let t = meshParam(w.param, expression);
        if (w.curve) {
          const u = RANGE_SIGNED.has(w.param) ? (t + 1) / 2 : t;
          t = curveValue(w.curve.stops || [], u, w.curve.interp || 'smooth');
        }
        dx += (+w.dx || 0) * t; dy += (+w.dy || 0) * t;
      }
      return [x + dx, y + dy];
    });
  }
  function compileMesh(mesh, expression) {
    const v = deformMeshVertices(mesh, expression);
    return mesh.triangles.map(tri => ({
      type: 'polygon',
      points: tri.slice(0, 3).map(i => [+v[i][0].toFixed(4), +v[i][1].toFixed(4)]),
      fill: tri.length > 3 ? tri[3] : '$skin',
      stroke: tri.length > 4 ? tri[4] : 'none',
      stroke_width: tri.length > 5 ? tri[5] : 1,
      opacity: mesh.opacity == null ? 1 : mesh.opacity,
      _mesh: true,
    }));
  }
  function validateMesh(mesh, colorSlots) {
    const errs = [], verts = mesh.vertices, tris = mesh.triangles;
    if (!Array.isArray(verts) || verts.length < 3) {
      errs.push('mesh.vertices 至少需 3 个顶点');
      verts = Array.isArray(verts) ? verts : [];
    }
    verts.forEach((p, i) => {
      if (!Array.isArray(p) || p.length !== 2 || !p.every(x => typeof x === 'number'))
        errs.push(`顶点 ${i} 非 [x,y] 数值`);
    });
    if (!Array.isArray(tris) || !tris.length) {
      errs.push('mesh.triangles 不能为空');
      tris = Array.isArray(tris) ? tris : [];
    }
    tris.forEach((tri, i) => {
      if (!Array.isArray(tri) || tri.length < 3) { errs.push(`三角形 ${i} 格式错误`); return; }
      for (const j of tri.slice(0, 3))
        if (!Number.isInteger(j) || j < 0 || j >= verts.length)
          errs.push(`三角形 ${i} 顶点索引越界: ${j}`);
      if (tri.length > 3 && typeof tri[3] === 'string' && tri[3].startsWith('$')
          && colorSlots && !colorSlots.includes(tri[3].slice(1)))
        errs.push(`三角形 ${i} 引用未声明色槽 ${tri[3]}`);
    });
    const weights = mesh.weights || [];
    if (weights.length && weights.length !== verts.length)
      errs.push(`weights 长度 ${weights.length} != 顶点数 ${verts.length}`);
    weights.forEach((ws, i) => {
      if (!Array.isArray(ws)) { errs.push(`权重 ${i} 非列表`); return; }
      for (const w of ws) {
        if (!w || !MESH_PARAMS.includes(w.param)) {
          errs.push(`权重 ${i} 参数不在白名单: ${JSON.stringify(w)}`);
          continue;
        }
        if (w.curve)
          for (const e of validateMorphCurve({morph: {curve: w.curve}}))
            errs.push(`权重 ${i} 曲线: ${e}`);
      }
    });
    if ('opacity' in mesh && !(mesh.opacity >= 0 && mesh.opacity <= 1))
      errs.push('mesh.opacity 需在 [0,1]');
    return errs;
  }
  function meshSummary(mesh, expression) {
    const v = deformMeshVertices(mesh, expression);
    return {
      vertexCount: v.length, triangleCount: mesh.triangles.length,
      vertices: v.map(p => [+p[0].toFixed(4), +p[1].toFixed(4)]),
      bbox: [+Math.min(...v.map(p => p[0])).toFixed(4), +Math.min(...v.map(p => p[1])).toFixed(4),
        +Math.max(...v.map(p => p[0])).toFixed(4), +Math.max(...v.map(p => p[1])).toFixed(4)],
      compiledShapes: compileMesh(mesh, expression).length,
    };
  }

  function applyMorph(shape, expression) {
    let o = deep(shape);
    const m = shape.morph;
    if (m) {
      const t = morphT(shape, expression);
      if (m.kind === 'scale') {
        const [ax, ay] = m.anchor || [256, 256];
        const sx = lerp(m.sx || [1, 1], t), sy = lerp(m.sy || [1, 1], t);
        o = affine(o, (x, y) => [ax + (x - ax) * sx, ay + (y - ay) * sy]);
      } else if (m.kind === 'translate') {
        const dx = (m.dx || 0) * t, dy = (m.dy || 0) * t;
        o = affine(o, (x, y) => [x + dx, y + dy]);
      } else if (m.kind === 'rotate') {
        const [ax, ay] = m.anchor || [256, 256];
        const r = (m.deg || 0) * t * Math.PI / 180, c = Math.cos(r), s = Math.sin(r);
        o = affine(o, (x, y) => [ax + (x - ax) * c - (y - ay) * s, ay + (x - ax) * s + (y - ay) * c]);
      }
    }
    if ((shape.chained || []).includes('gaze')) {
      const dx = paramT('gazeX', expression) * 7, dy = paramT('gazeY', expression) * 4;
      if (dx || dy) o = affine(o, (x, y) => [x + dx, y + dy]);
    }
    const tilt = paramT('headTilt', expression);
    if (tilt) {
      const ax = 256, ay = 380, r = 6 * tilt * Math.PI / 180, c = Math.cos(r), s = Math.sin(r);
      o = affine(o, (x, y) => [ax + (x - ax) * c - (y - ay) * s, ay + (x - ax) * s + (y - ay) * c]);
    }
    delete o.morph; delete o.chained;
    return o;
  }

  const slots = reg => reg.slots.slice().sort((a, b) => a.order - b.order);
  function partById(reg, id) {
    for (const list of Object.values(reg.parts)) for (const p of list) if (p.id === id) return p;
    return null;
  }
  function violatedRules(reg, combo) {
    const bad = [];
    for (const rule of reg.compatibility || []) {
      if (Object.entries(rule.when || {}).some(([k, v]) => combo[k] !== v)) continue;
      for (const rej of rule.reject || []) if (combo[rej.slot] === rej.part) { bad.push(rule.id); break; }
    }
    return bad;
  }
  function allowedParts(reg, combo, slotId) {
    return (reg.parts[slotId] || []).filter(p => violatedRules(reg, {...combo, [slotId]: p.id}).length === 0);
  }

  function hexRgb(h) {
    const s = h.replace('#', '');
    return [parseInt(s.slice(0, 2), 16), parseInt(s.slice(2, 4), 16), parseInt(s.slice(4, 6), 16)];
  }
  function toHex(rgb) {
    return '#' + rgb.map(v => Math.round(clamp(v, 0, 255)).toString(16).padStart(2, '0')).join('');
  }
  function rgbToHls(r, g, b) {
    r /= 255; g /= 255; b /= 255;
    const mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2;
    let h = 0, s = 0;
    if (mx !== mn) {
      const d = mx - mn;
      s = l > 0.5 ? d / (2 - mx - mn) : d / (mx + mn);
      if (mx === r) h = ((g - b) / d + (g < b ? 6 : 0)) / 6;
      else if (mx === g) h = ((b - r) / d + 2) / 6;
      else h = ((r - g) / d + 4) / 6;
    }
    return [h, l, s];
  }
  function hlsToRgb(h, l, s) {
    const hue2 = (p, q, t) => {
      if (t < 0) t += 1; if (t > 1) t -= 1;
      if (t < 1 / 6) return p + (q - p) * 6 * t;
      if (t < 1 / 2) return q;
      if (t < 2 / 3) return p + (q - p) * (2 / 3 - t) * 6;
      return p;
    };
    if (s === 0) return [l * 255, l * 255, l * 255];
    const q = l < 0.5 ? l * (1 + s) : l + s - l * s, p = 2 * l - q;
    return [hue2(p, q, h + 1 / 3) * 255, hue2(p, q, h) * 255, hue2(p, q, h - 1 / 3) * 255];
  }
  function shade(hex, factor) {
    const [h, l, s] = rgbToHls(...hexRgb(hex));
    return toHex(hlsToRgb(h, clamp(l * factor, 0, 1), s));
  }
  function deriveColors(reg, choices) {
    choices = choices || {};
    const c = {...reg.baseColors};
    for (const [k, opts] of Object.entries(reg.colorOptions || {})) c[k] = choices[k] || opts[0];
    c.skinShade = shade(c.skin, 0.88);
    c.hairShade = shade(c.hair, 0.68);
    c.clothShade = shade(c.cloth, c.cloth !== '#2d3436' ? 0.90 : 1.35);
    return c;
  }

  function seededRng(seed) {
    // mulberry32：与 Python random.Random 不是同一序列，但同为确定性 seed→参数快照
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function generate(reg, seed, overrides) {
    overrides = overrides || {};
    const rng = seededRng(seed);
    const combo = {};
    for (const s of slots(reg)) {
      if (!s.required && rng() < 0.35) continue;
      const allowed = allowedParts(reg, combo, s.id);
      if (!allowed.length) continue;
      combo[s.id] = (overrides.parts && overrides.parts[s.id]) || allowed[Math.floor(rng() * allowed.length)].id;
    }
    const choices = {};
    for (const [k, opts] of Object.entries(reg.colorOptions || {}))
      choices[k] = (overrides.colors && overrides.colors[k]) || opts[Math.floor(rng() * opts.length)];
    const expression = {...DEFAULT_EXPRESSION, ...(overrides.expression || {})};
    const ch = {
      schema: 'aas.character/0.1', id: 'char-' + seed, seed,
      assetVersion: reg.version, resolverVersion: '0.2.0-web',
      parts: combo, colors: deriveColors(reg, choices), expression,
      license: {assets: reg.license || 'unknown', output: '由所用部件许可决定'},
    };
    ch.parameterSnapshot = snapshot(reg, ch);
    return ch;
  }
  function snapshot(reg, ch) {
    const payload = JSON.stringify({parts: ch.parts, colors: ch.colors, expression: ch.expression});
    // FNV-1a 32bit：跨运行时稳定的确定性校验和
    let h = 0x811c9dc5;
    for (let i = 0; i < payload.length; i++) { h ^= payload.charCodeAt(i); h = Math.imul(h, 0x01000193); }
    return (h >>> 0).toString(16).padStart(8, '0');
  }
  function validate(reg, ch) {
    const errors = [];
    if (ch.schema !== 'aas.character/0.1') errors.push('schema 版本不匹配');
    if (ch.assetVersion !== reg.version) errors.push('assetVersion 与当前资产库不一致');
    for (const [sid, pid] of Object.entries(ch.parts || {})) {
      if (!slots(reg).some(s => s.id === sid)) errors.push('未知槽位: ' + sid);
      if (!partById(reg, pid)) errors.push('未知部件: ' + pid);
    }
    for (const rid of violatedRules(reg, ch.parts || {})) errors.push('违反兼容规则 ' + rid);
    for (const [k, opts] of Object.entries(reg.colorOptions || {}))
      if (!opts.includes(ch.colors[k])) errors.push('色槽 ' + k + ' 的值不在受控色板内');
    for (const s of slots(reg)) if (s.required && !(s.id in (ch.parts || {}))) errors.push('必填槽位缺失: ' + s.id);
    if (ch.parameterSnapshot !== snapshot(reg, ch)) errors.push('参数快照不一致');
    return errors;
  }
  function flatLayers(reg, combo, expression) {
    const out = [];
    for (const s of slots(reg)) {
      const part = partById(reg, combo[s.id]);
      if (!part) continue;
      (part.layers || []).forEach((layer, i) => out.push({
        slot: s.id, slotOrder: s.order, part: part.id, partLabel: part.label,
        layer: layer.name, layerIndex: i,
        shapes: layer.mesh ? compileMesh(layer.mesh, expression || {}) : (layer.shapes || []),
        license: part.license || 'unknown',
      }));
    }
    return out;
  }

  // ---- 光栅化（Canvas 2D / 也可被 Node 用于结构校验） ----
  function drawShape(ctx, shape, colors, lineOnly) {
    const t = shape.type;
    const fill = lineOnly ? null : resolveColor(shape.fill, colors);
    const stroke = resolveColor(shape.stroke, colors);
    const width = Math.max(1, shape.stroke_width || 1);
    ctx.save();
    ctx.globalAlpha = lineOnly ? 1 : Number(shape.opacity == null ? 1 : shape.opacity);
    ctx.lineJoin = 'round'; ctx.lineCap = 'round';
    const path = () => {
      ctx.beginPath();
      if (t === 'ellipse') {
        const [x1, y1, x2, y2] = shape.bbox;
        ctx.ellipse((x1 + x2) / 2, (y1 + y2) / 2, Math.abs(x2 - x1) / 2, Math.abs(y2 - y1) / 2, 0, 0, Math.PI * 2);
      } else if (t === 'rect') {
        const [x1, y1, x2, y2] = shape.bbox;
        ctx.rect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1));
      } else {
        const pts = shape.points || [];
        ctx.moveTo(pts[0][0], pts[0][1]);
        for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
        if (t === 'polygon') ctx.closePath();
      }
    };
    if ((t === 'ellipse' || t === 'rect' || t === 'polygon') && fill) { path(); ctx.fillStyle = fill; ctx.fill(); }
    if (stroke) { path(); ctx.strokeStyle = stroke; ctx.lineWidth = width; ctx.stroke(); }
    else if (t === 'polyline') { path(); ctx.strokeStyle = fill || stroke; ctx.lineWidth = width; ctx.stroke(); }
    ctx.restore();
  }
  function renderLayers(makeCanvas, reg, ch, lineOnly) {
    const w = reg.canvas.width, h = reg.canvas.height;
    return flatLayers(reg, ch.parts, ch.expression).map(meta => {
      const cv = makeCanvas(w, h), ctx = cv.getContext('2d');
      for (const shape of meta.shapes) drawShape(ctx, applyMorph(shape, ch.expression), ch.colors, lineOnly);
      return {meta, canvas: cv};
    });
  }
  function composite(makeCanvas, layers, bg) {
    const w = layers.length ? layers[0].canvas.width : 512, h = layers.length ? layers[0].canvas.height : 512;
    const cv = makeCanvas(w, h), ctx = cv.getContext('2d');
    if (bg !== false) { ctx.fillStyle = '#ffffff'; ctx.fillRect(0, 0, w, h); }
    for (const l of layers) ctx.drawImage(l.canvas, 0, 0);
    return cv;
  }

  // ---- SVG 导出（与 Python render_svg 同构） ----
  const esc = s => String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
  function svgTag(shape, colors) {
    const t = shape.type;
    const fill = resolveColor(shape.fill, colors) || 'none';
    const stroke = resolveColor(shape.stroke, colors);
    const sw = shape.stroke_width || 1, op = shape.opacity == null ? 1 : shape.opacity;
    let a = `fill="${fill}"`;
    if (stroke) a += ` stroke="${stroke}" stroke-width="${sw}" stroke-linejoin="round" stroke-linecap="round"`;
    if (op !== 1) a += ` opacity="${op}"`;
    if (t === 'ellipse') {
      const [x1, y1, x2, y2] = shape.bbox;
      return `<ellipse cx="${((x1 + x2) / 2).toFixed(2)}" cy="${((y1 + y2) / 2).toFixed(2)}" rx="${(Math.abs(x2 - x1) / 2).toFixed(2)}" ry="${(Math.abs(y2 - y1) / 2).toFixed(2)}" ${a}/>`;
    }
    if (t === 'rect') {
      const [x1, y1, x2, y2] = shape.bbox;
      return `<rect x="${Math.min(x1, x2).toFixed(2)}" y="${Math.min(y1, y2).toFixed(2)}" width="${Math.abs(x2 - x1).toFixed(2)}" height="${Math.abs(y2 - y1).toFixed(2)}" ${a}/>`;
    }
    const pts = (shape.points || []).map(p => `${p[0].toFixed(2)},${p[1].toFixed(2)}`).join(' ');
    if (t === 'polygon') return `<polygon points="${pts}" ${a}/>`;
    if (t === 'polyline') return `<polyline points="${pts}" fill="none" stroke="${stroke || fill}" stroke-width="${sw}" stroke-linejoin="round" stroke-linecap="round"/>`;
    return '';
  }
  function renderSVG(reg, ch) {
    const w = reg.canvas.width, h = reg.canvas.height;
    const lines = [`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}">`,
      `  <!-- schema=${esc(ch.schema)} seed=${ch.seed} assetVersion=${esc(ch.assetVersion)} -->`,
      `  <rect width="${w}" height="${h}" fill="#ffffff"/>`];
    for (const meta of flatLayers(reg, ch.parts, ch.expression)) {
      const gid = `${String(meta.slotOrder).padStart(2, '0')}_${meta.slot}_${meta.part}_${meta.layer}`;
      lines.push(`  <g id="${gid}" data-slot="${meta.slot}" data-part="${meta.part}" data-layer="${meta.layer}" data-license="${meta.license}">`);
      for (const shape of meta.shapes) { const tag = svgTag(applyMorph(shape, ch.expression), ch.colors); if (tag) lines.push('    ' + tag); }
      lines.push('  </g>');
    }
    lines.push('</svg>');
    return lines.join('\n') + '\n';
  }

  // ---- 线稿 / 连通域 / 上色 ----
  function extractLineart(imageData, threshold, closeGaps) {
    threshold = threshold || 26;
    const {width: w, height: h, data} = imageData;
    const line = new Uint8Array(w * h); // 1 = 线
    const diff = (i, j) => Math.max(Math.abs(data[i] - data[j]), Math.abs(data[i + 1] - data[j + 1]), Math.abs(data[i + 2] - data[j + 2]));
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      const i = (y * w + x) * 4;
      if (x + 1 < w && diff(i, i + 4) > threshold) line[y * w + x] = 1;
      if (y + 1 < h && diff(i, i + w * 4) > threshold) line[(y + 1) * w + x] = 1;
    }
    for (let x = 0; x < w; x++) { line[x] = line[(h - 1) * w + x] = 1; }
    for (let y = 0; y < h; y++) { line[y * w] = line[y * w + w - 1] = 1; }
    if (closeGaps !== false) { dilate(line, w, h); erode(line, w, h); }
    return line;
  }
  function dilate(m, w, h) {
    const c = m.slice();
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      let v = 0;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        const ny = y + dy, nx = x + dx;
        if (ny >= 0 && ny < h && nx >= 0 && nx < w && c[ny * w + nx]) { v = 1; dy = 2; break; }
      }
      m[y * w + x] = v;
    }
  }
  function erode(m, w, h) {
    const c = m.slice();
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      let v = 1;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        const ny = y + dy, nx = x + dx;
        if (ny >= 0 && ny < h && nx >= 0 && nx < w && !c[ny * w + nx]) { v = 0; dy = 2; break; }
      }
      m[y * w + x] = v;
    }
  }
  function floodRegions(line, w, h) {
    const labels = new Int32Array(w * h).fill(-1);
    let region = 0;
    const q = new Int32Array(w * h);
    for (let sy = 0; sy < h; sy++) for (let sx = 0; sx < w; sx++) {
      const start = sy * w + sx;
      if (line[start] || labels[start] !== -1) continue;
      let head = 0, tail = 0;
      q[tail++] = start; labels[start] = region;
      while (head < tail) {
        const p = q[head++], y = (p / w) | 0, x = p - y * w;
        const nb = [y > 0 ? p - w : -1, y < h - 1 ? p + w : -1, x > 0 ? p - 1 : -1, x < w - 1 ? p + 1 : -1];
        for (const n of nb) if (n >= 0 && !line[n] && labels[n] === -1) { labels[n] = region; q[tail++] = n; }
      }
      region++;
    }
    return {labels, count: region};
  }
  function analyze(reg, ch, imageData, minArea) {
    minArea = minArea == null ? 200 : minArea;
    const w = imageData.width, h = imageData.height, data = imageData.data;
    const line = extractLineart(imageData);
    const {labels, count} = floodRegions(line, w, h);
    const palette = [...new Set(Object.values(ch.colors).map(c => c.toLowerCase()))].sort();
    const sums = new Float64Array(count * 3), areas = new Int32Array(count);
    const minX = new Int32Array(count).fill(w), minY = new Int32Array(count).fill(h);
    const maxX = new Int32Array(count), maxY = new Int32Array(count);
    const repX = new Int32Array(count), repY = new Int32Array(count), seen = new Int32Array(count);
    const cx = new Float64Array(count), cy = new Float64Array(count);
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      const rid = labels[y * w + x];
      if (rid < 0) continue;
      const i = (y * w + x) * 4;
      sums[rid * 3] += data[i]; sums[rid * 3 + 1] += data[i + 1]; sums[rid * 3 + 2] += data[i + 2];
      areas[rid]++; cx[rid] += x; cy[rid] += y;
      minX[rid] = Math.min(minX[rid], x); minY[rid] = Math.min(minY[rid], y);
      maxX[rid] = Math.max(maxX[rid], x); maxY[rid] = Math.max(maxY[rid], y);
      if (seen[rid]++ === (areas[rid] - 1) >> 1) { repX[rid] = x; repY[rid] = y; }
    }
    const regions = [];
    for (let rid = 0; rid < count; rid++) {
      if (!areas[rid]) continue;
      const mean = [sums[rid * 3] / areas[rid], sums[rid * 3 + 1] / areas[rid], sums[rid * 3 + 2] / areas[rid]];
      const color = palette.reduce((best, p) => {
        const rgb = hexRgb(p);
        const d = rgb.reduce((s, v, k) => s + (v - mean[k]) ** 2, 0);
        return d < best.d ? {p, d} : best;
      }, {p: palette[0], d: Infinity}).p;
      regions.push({
        id: rid, area: areas[rid], bbox: [minX[rid], minY[rid], maxX[rid], maxY[rid]],
        centroid: [cx[rid] / areas[rid], cy[rid] / areas[rid]],
        representative: [repX[rid], repY[rid]], suggestedColor: color,
        fillable: areas[rid] >= minArea,
      });
    }
    regions.sort((a, b) => b.area - a.area);
    return {line, labels, count, palette, regions, minArea, w, h,
      noiseRegions: regions.filter(r => !r.fillable).length};
  }
  function snap(a, x, y) {
    const ix = Math.round(x), iy = Math.round(y);
    if (ix >= 0 && ix < a.w && iy >= 0 && iy < a.h) {
      const rid = a.labels[iy * a.w + ix];
      if (rid >= 0) {
        const r = a.regions.find(r => r.id === rid);
        if (r) return {...r, snapped: ix !== r.representative[0] || iy !== r.representative[1], fromLine: false};
      }
    }
    const cands = a.regions.filter(r => r.fillable);
    if (!cands.length) return null;
    const best = cands.reduce((b, r) =>
      ((r.centroid[0] - ix) ** 2 + (r.centroid[1] - iy) ** 2) < ((b.centroid[0] - ix) ** 2 + (b.centroid[1] - iy) ** 2) ? r : b);
    return {...best, snapped: true, fromLine: true};
  }
  function autoStrokes(a, k) {
    const cands = a.regions.filter(r => r.area >= a.minArea);
    return (k == null ? cands : cands.slice(0, k)).map(r =>
      ({x: r.representative[0], y: r.representative[1], color: r.suggestedColor, regionId: r.id}));
  }
  // ---- 端侧 APNG 编码（零依赖、零网络请求）：CRC32 / zlib / PNG chunk / 动画帧 ----
  const CRC_TABLE = (() => {
    const t = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
      t[n] = c >>> 0;
    }
    return t;
  })();
  function crc32(buf) {
    let c = 0xFFFFFFFF;
    for (let i = 0; i < buf.length; i++) c = CRC_TABLE[(c ^ buf[i]) & 0xFF] ^ (c >>> 8);
    return (c ^ 0xFFFFFFFF) >>> 0;
  }
  function adler32(buf) {
    let a = 1, b = 0;
    for (let i = 0; i < buf.length; i++) { a = (a + buf[i]) % 65521; b = (b + a) % 65521; }
    return ((b << 16) | a) >>> 0;
  }
  function writeU32(arr, off, v) {
    arr[off] = (v >>> 24) & 255; arr[off + 1] = (v >>> 16) & 255;
    arr[off + 2] = (v >>> 8) & 255; arr[off + 3] = v & 255;
  }
  function pngChunk(type, data) {
    const out = new Uint8Array(4 + 4 + data.length + 4);
    writeU32(out, 0, data.length);
    for (let i = 0; i < 4; i++) out[4 + i] = type.charCodeAt(i);
    out.set(data, 8);
    writeU32(out, 8 + data.length, crc32(out.subarray(4, 8 + data.length)));
    return out;
  }
  function storedDeflate(data) {
    // zlib 头 + 若干 stored(BTYPE=00) 块 + adler32；CompressionStream 不可用时的降级路径
    const blocks = Math.ceil(data.length / 65535) || 1;
    const out = new Uint8Array(2 + blocks * 5 + data.length + 4);
    out[0] = 0x78; out[1] = 0x01;
    let o = 2;
    for (let i = 0; i < data.length; i += 65535) {
      const chunk = data.subarray(i, Math.min(i + 65535, data.length));
      const last = i + 65535 >= data.length ? 1 : 0;
      out[o++] = last;
      out[o++] = chunk.length & 255; out[o++] = (chunk.length >>> 8) & 255;
      out[o++] = (~chunk.length) & 255; out[o++] = ((~chunk.length) >>> 8) & 255;
      out.set(chunk, o); o += chunk.length;
    }
    writeU32(out, o, adler32(data));
    return out.subarray(0, o + 4);
  }
  async function deflateZlib(data) {
    if (typeof CompressionStream !== 'undefined' && typeof Blob !== 'undefined'
        && typeof Response !== 'undefined') {
      try {
        const cs = new CompressionStream('deflate');
        const stream = new Blob([data]).stream().pipeThrough(cs);
        return new Uint8Array(await new Response(stream).arrayBuffer());
      } catch (e) { /* 降级 stored blocks */ }
    }
    return storedDeflate(data);
  }
  async function inflateZlib(data) {
    /** deflateZlib 的对称解包：用于流式全局色表会话的「先压缩缓存、最后两遍」。 */
    if (typeof DecompressionStream !== 'undefined' && typeof Blob !== 'undefined'
        && typeof Response !== 'undefined') {
      try {
        const ds = new DecompressionStream('deflate');
        const stream = new Blob([data]).stream().pipeThrough(ds);
        return new Uint8Array(await new Response(stream).arrayBuffer());
      } catch (e) { /* 降级手工解 stored blocks */ }
    }
    // zlib 头 2 字节 + stored 块 + adler32 4 字节
    let o = 2, pos = 0;
    const parts = [];
    while (o < data.length - 4) {
      const hdr = data[o++];
      const len = data[o] | (data[o + 1] << 8); o += 4;   // LEN + NLEN
      if (hdr & 0x06) throw new Error('storedDeflate 解包遇到非 stored 块');
      parts.push(data.slice(o, o + len)); o += len;
      if (hdr & 0x01) break;
    }
    const total = parts.reduce((s, p) => s + p.length, 0);
    const res = new Uint8Array(total);
    for (const p of parts) { res.set(p, pos); pos += p.length; }
    return res;
  }
  function pngRaw(rgba, w, h) {
    // PNG 扫描线：每行前置 filter byte 0（None）
    const stride = 1 + w * 4, raw = new Uint8Array(stride * h);
    for (let y = 0; y < h; y++) raw.set(rgba.subarray(y * w * 4, (y + 1) * w * 4), y * stride + 1);
    return raw;
  }
  function fcTL(seq, w, h, delayNum, delayDen, xOff, yOff, dispose, blend) {
    /** PNG 第三版 11.3.6：fcTL 可给出帧矩形与画布内偏移，
     *  据此实现「只编码变化矩形」的 APNG（无需调色板/透明索引）。 */
    const d = new Uint8Array(26);
    writeU32(d, 0, seq); writeU32(d, 4, w); writeU32(d, 8, h);
    writeU32(d, 12, xOff || 0); writeU32(d, 16, yOff || 0);
    d[20] = (delayNum >>> 8) & 255; d[21] = delayNum & 255;
    d[22] = (delayDen >>> 8) & 255; d[23] = delayDen & 255;
    d[24] = dispose || 0;  // 0=NONE（保留画布）
    d[25] = blend || 0;    // 0=SOURCE（矩形直接覆盖）
    return pngChunk('fcTL', d);
  }
  function concatChunks(list) {
    const n = list.reduce((s, c) => s + c.length, 0);
    const out = new Uint8Array(n);
    let o = 0;
    for (const c of list) { out.set(c, o); o += c.length; }
    return out;
  }
  async function encodeAPNG(frames, opts, deflate) {
    /** frames: [{width,height,data(RGBA Uint8ClampedArray|Uint8Array)}]，等尺寸。
     *  opts: {fps, loop(0=无限), scale}；deflate 可注入以便 Node 侧验证。
     *  返回 Uint8Array（APNG 文件字节）。第一帧同时作为 PNG 默认图与第 0 帧。
     */
    if (!frames || !frames.length) throw new Error('APNG 需要至少一帧');
    const {width: w, height: h} = frames[0];
    const fps = Math.max(1, Math.round((opts && opts.fps) || 24));
    const plays = (opts && opts.loop != null) ? opts.loop : 0;
    const def = deflate || deflateZlib;
    const ihdr = new Uint8Array(13);
    writeU32(ihdr, 0, w); writeU32(ihdr, 4, h);
    ihdr[8] = 8;   // bit depth
    ihdr[9] = 6;   // RGBA
    ihdr[10] = 0; ihdr[11] = 0; ihdr[12] = 0;
    const actl = new Uint8Array(8);
    writeU32(actl, 0, frames.length); writeU32(actl, 4, plays);
    const out = [new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]),
      pngChunk('IHDR', ihdr), pngChunk('acTL', actl)];
    let seq = 0;
    for (let i = 0; i < frames.length; i++) {
      const f = frames[i];
      if (f.width !== w || f.height !== h) throw new Error('APNG 帧尺寸不一致');
      const rgba = f.data instanceof Uint8Array ? f.data : new Uint8Array(f.data.buffer);
      const comp = await def(pngRaw(rgba, w, h));
      out.push(fcTL(seq++, w, h, 1, fps));
      if (i === 0) out.push(pngChunk('IDAT', comp));
      else {
        const fd = new Uint8Array(4 + comp.length);
        writeU32(fd, 0, seq++);
        fd.set(comp, 4);
        out.push(pngChunk('fdAT', fd));
      }
    }
    out.push(pngChunk('IEND', new Uint8Array(0)));
    return concatChunks(out);
  }

  async function encodeAPNGDelta(frames, opts, deflate) {
    /** APNG 帧差分（依据 W3C PNG 第三版 11.3.6 的 fcTL 局部帧）：
     *  维护解码器画布，每帧只把变化矩形写入 fcTL+IDAT/fdAT。
     *  首帧仍是全幅 IDAT → 不支持 APNG 的解码器静态降级显示第一帧。
     *  dispose_op=NONE + blend_op=SOURCE，矩形内像素直接覆盖画布。 */
    if (!frames || !frames.length) throw new Error('APNG 需要至少一帧');
    const {width: w, height: h} = frames[0];
    const fps = Math.max(1, Math.round((opts && opts.fps) || 24));
    const plays = (opts && opts.loop != null) ? opts.loop : 0;
    const def = deflate || deflateZlib;
    const ihdr = new Uint8Array(13);
    writeU32(ihdr, 0, w); writeU32(ihdr, 4, h);
    ihdr[8] = 8; ihdr[9] = 6; ihdr[10] = ihdr[11] = ihdr[12] = 0;
    const actl = new Uint8Array(8);
    writeU32(actl, 0, frames.length); writeU32(actl, 4, plays);
    const out = [new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]),
      pngChunk('IHDR', ihdr), pngChunk('acTL', actl)];
    const canvas = new Uint8Array(w * h * 4);
    const rects = [];
    let seq = 0, compressedBytes = 0;
    for (let i = 0; i < frames.length; i++) {
      const f = frames[i];
      if (f.width !== w || f.height !== h) throw new Error('APNG 帧尺寸不一致');
      const rgba = f.data instanceof Uint8Array ? f.data : new Uint8Array(f.data.buffer);
      let x1 = w, y1 = h, x2 = -1, y2 = -1;
      if (i === 0) { x1 = 0; y1 = 0; x2 = w - 1; y2 = h - 1; }
      else {
        for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
          const p = (y * w + x) * 4;
          if (rgba[p] !== canvas[p] || rgba[p + 1] !== canvas[p + 1]
            || rgba[p + 2] !== canvas[p + 2] || rgba[p + 3] !== canvas[p + 3]) {
            if (x < x1) x1 = x; if (x > x2) x2 = x;
            if (y < y1) y1 = y; if (y > y2) y2 = y;
          }
        }
        if (x2 < x1) { x1 = y1 = x2 = y2 = 0; }   // 无变化：1×1 空帧承载延时
      }
      const rw = x2 - x1 + 1, rh = y2 - y1 + 1;
      rects.push([x1, y1, rw, rh]);
      const patch = new Uint8Array(rw * rh * 4);
      for (let y = 0; y < rh; y++)
        for (let x = 0; x < rw; x++) {
          const src = ((y1 + y) * w + x1 + x) * 4, dst = (y * rw + x) * 4;
          patch[dst] = rgba[src]; patch[dst + 1] = rgba[src + 1];
          patch[dst + 2] = rgba[src + 2]; patch[dst + 3] = rgba[src + 3];
          canvas[src] = rgba[src]; canvas[src + 1] = rgba[src + 1];
          canvas[src + 2] = rgba[src + 2]; canvas[src + 3] = rgba[src + 3];
        }
      const comp = await def(pngRaw(patch, rw, rh));
      compressedBytes += comp.length;
      out.push(fcTL(seq++, rw, rh, 1, fps, x1, y1, 0, 0));
      if (i === 0) out.push(pngChunk('IDAT', comp));
      else {
        const fd = new Uint8Array(4 + comp.length);
        writeU32(fd, 0, seq++); fd.set(comp, 4);
        out.push(pngChunk('fdAT', fd));
      }
    }
    out.push(pngChunk('IEND', new Uint8Array(0)));
    return {bytes: concatChunks(out), rects, compressedBytes};
  }

  function createAPNGDeltaSession(opts) {
    /** 流式 APNG 局部帧会话：画布状态留在此对象内，逐帧只压缩变化矩形。 */
    const w = opts.w, h = opts.h;
    const fps = Math.max(1, Math.round(opts.fps || 24));
    const loop = opts.loop != null ? opts.loop : 0;
    const ihdr = new Uint8Array(13);
    writeU32(ihdr, 0, w); writeU32(ihdr, 4, h);
    ihdr[8] = 8; ihdr[9] = 6;
    const actl = new Uint8Array(8);
    writeU32(actl, 0, opts.frameCount); writeU32(actl, 4, loop);
    return {
      w, h, fps, loop, frameCount: opts.frameCount,
      chunks: [new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]),
        pngChunk('IHDR', ihdr), pngChunk('acTL', actl)],
      canvas: new Uint8Array(w * h * 4), rects: [], seq: 0, got: 0,
      compressedBytes: 0,
    };
  }
  async function apngDeltaFrame(S, rgba) {
    const w = S.w, h = S.h, canvas = S.canvas, fi = S.got;
    let x1 = w, y1 = h, x2 = -1, y2 = -1;
    if (fi === 0) { x1 = 0; y1 = 0; x2 = w - 1; y2 = h - 1; }
    else {
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
        const p = (y * w + x) * 4;
        if (rgba[p] !== canvas[p] || rgba[p + 1] !== canvas[p + 1]
          || rgba[p + 2] !== canvas[p + 2] || rgba[p + 3] !== canvas[p + 3]) {
          if (x < x1) x1 = x; if (x > x2) x2 = x;
          if (y < y1) y1 = y; if (y > y2) y2 = y;
        }
      }
      if (x2 < x1) x1 = y1 = x2 = y2 = 0;
    }
    const rw = x2 - x1 + 1, rh = y2 - y1 + 1, rect = [x1, y1, rw, rh];
    const patch = new Uint8Array(rw * rh * 4);
    for (let y = 0; y < rh; y++) for (let x = 0; x < rw; x++) {
      const src = ((y1 + y) * w + x1 + x) * 4, dst = (y * rw + x) * 4;
      for (let c = 0; c < 4; c++) { patch[dst + c] = rgba[src + c]; canvas[src + c] = rgba[src + c]; }
    }
    const comp = await deflateZlib(pngRaw(patch, rw, rh));
    const chunks = [fcTL(S.seq++, rw, rh, 1, S.fps, x1, y1, 0, 0)];
    if (fi === 0) chunks.push(pngChunk('IDAT', comp));
    else {
      const fd = new Uint8Array(4 + comp.length);
      writeU32(fd, 0, S.seq++); fd.set(comp, 4);
      chunks.push(pngChunk('fdAT', fd));
    }
    S.chunks.push(...chunks);   // 容器留在 session 内，流式/一次性共用
    S.rects.push(rect); S.got++; S.compressedBytes += comp.length;
    return {chunks, rect, compressedBytes: comp.length};
  }
  function finishAPNGDelta(S) {
    if (S.got !== S.frameCount) throw new Error(`APNG 帧数不完整: ${S.got}/${S.frameCount}`);
    S.chunks.push(pngChunk('IEND', new Uint8Array(0)));
    return {bytes: concatChunks(S.chunks), rects: S.rects,
      compressedBytes: S.compressedBytes};
  }

  function validateAPNG(bytes) {
    /** 纯结构自检：签名、chunk CRC、IHDR 位深/色型、acTL/fcTL/fdAT 序号与帧数一致性。 */
    const errs = [];
    const sig = [137, 80, 78, 71, 13, 10, 26, 10];
    if (!bytes || bytes.length < 8 + 25) return ['文件过短'];
    for (let i = 0; i < 8; i++) if (bytes[i] !== sig[i]) errs.push('PNG 签名不符');
    let o = 8, seq = 0, frames = 0, numFrames = -1, w = 0, h = 0, hasIHDR = false;
    const count = {};
    while (o + 8 <= bytes.length) {
      const len = (bytes[o] << 24 | bytes[o + 1] << 16 | bytes[o + 2] << 8 | bytes[o + 3]) >>> 0;
      const type = String.fromCharCode(...bytes.subarray(o + 4, o + 8));
      const data = bytes.subarray(o + 8, o + 8 + len);
      const crc = (bytes[o + 8 + len] << 24 | bytes[o + 9 + len] << 16
        | bytes[o + 10 + len] << 8 | bytes[o + 11 + len]) >>> 0;
      if (o + 12 + len > bytes.length) { errs.push(type + ' 数据越界'); break; }
      if (crc32(bytes.subarray(o + 4, o + 8 + len)) !== crc) errs.push(type + ' CRC 校验失败');
      count[type] = (count[type] || 0) + 1;
      if (type === 'IHDR') {
        hasIHDR = true;
        w = (data[0] << 24 | data[1] << 16 | data[2] << 8 | data[3]) >>> 0;
        h = (data[4] << 24 | data[5] << 16 | data[6] << 8 | data[7]) >>> 0;
        if (data[8] !== 8) errs.push('位深应为 8');
        if (data[9] !== 6) errs.push('色型应为 RGBA(6)');
      } else if (type === 'acTL') {
        numFrames = (data[0] << 24 | data[1] << 16 | data[2] << 8 | data[3]) >>> 0;
      } else if (type === 'fcTL') {
        const s = (data[0] << 24 | data[1] << 16 | data[2] << 8 | data[3]) >>> 0;
        if (s !== seq++) errs.push('fcTL 序号不连续');
        const u32 = j => (data[j] << 24 | data[j + 1] << 16 | data[j + 2] << 8 | data[j + 3]) >>> 0;
        const fw = u32(4), fh = u32(8), fx = u32(12), fy = u32(16);
        if (hasIHDR && (fw < 1 || fh < 1 || fx + fw > w || fy + fh > h))
          errs.push(`fcTL 帧矩形越界 ${fw}x${fh}+${fx},${fy} vs ${w}x${h}`);
        if (data[24] > 2 || data[25] > 1) errs.push('fcTL dispose/blend 取值非法');
      } else if (type === 'fdAT') {
        const s = (data[0] << 24 | data[1] << 16 | data[2] << 8 | data[3]) >>> 0;
        if (s !== seq++) errs.push('fdAT 序号不连续');
      } else if (type === 'IDAT') {
        frames++;
      }
      o += 12 + len;
      if (type === 'IEND') break;
    }
    if (!hasIHDR) errs.push('缺少 IHDR');
    if (numFrames < 0) errs.push('缺少 acTL');
    if ((count.fdAT || 0) + 1 !== numFrames) errs.push(`fdAT 帧数 ${(count.fdAT || 0) + 1} != acTL ${numFrames}`);
    if ((count.fcTL || 0) !== numFrames) errs.push(`fcTL 数 ${count.fcTL || 0} != acTL ${numFrames}`);
    if (count.IDAT !== 1) errs.push('IDAT 应恰好 1 块');
    if (count.IEND !== 1) errs.push('缺少 IEND');
    return errs;
  }
  const apngSummary = bytes => ({bytes: bytes.length, ...(() => {
    let o = 8, n = 0;
    while (o + 8 <= bytes.length) {
      const len = (bytes[o] << 24 | bytes[o + 1] << 16 | bytes[o + 2] << 8 | bytes[o + 3]) >>> 0;
      const type = String.fromCharCode(...bytes.subarray(o + 4, o + 8));
      if (type === 'acTL') n = (bytes[o + 8] << 24 | bytes[o + 9] << 16 | bytes[o + 10] << 8 | bytes[o + 11]) >>> 0;
      o += 12 + len; if (type === 'IEND') break;
    }
    return {frames: n};
  })()});

  // ---- 端侧 GIF89a 编码（零依赖）：3-3-2 确定性调色板 + LZW + 动画扩展 ----
  const GIF_PALETTE = (() => {
    const p = new Uint8Array(256 * 3);
    for (let i = 0; i < 256; i++) {
      p[i * 3] = ((i >> 5) & 7) * 36;      // 3 bit R
      p[i * 3 + 1] = ((i >> 2) & 7) * 36;  // 3 bit G
      p[i * 3 + 2] = (i & 3) * 85;          // 2 bit B
    }
    return p;
  })();
  function gifIndex(r, g, b) { return ((r >> 5) << 5) | ((g >> 5) << 2) | (b >> 6); }
  function gifQuantize(rgba, w, h) {
    const out = new Uint8Array(w * h);
    for (let p = 0; p < w * h; p++)
      out[p] = gifIndex(rgba[p * 4], rgba[p * 4 + 1], rgba[p * 4 + 2]);
    return out;
  }
  // 中位切割调色板：对全部帧像素递归按最长通道范围分割，盒内取平均色。
  // 与固定 3-3-2 相比色彩精度更高，但需先看全帧（故流式会话仍用 332）。
  function createPaletteBuilder(mode, count) {
    /** 增量色表构建器：一次性编码与流式会话共用同一份实现，
     *  因此「先压缩缓存帧、最后两遍」的流式路径能产出与一次性完全一致的字节。
     *  add(rgba) 必须按原始帧/像素顺序调用（两种算法都对插入顺序敏感）。 */
    count = count || 256;
    const octree = mode === 'octree';
    const cache = new Map(), uniq = new Set();
    const mk = depth => ({children: null, r: 0, g: 0, b: 0, n: 0, nSub: 0, depth});
    const root = mk(0);
    const reducible = Array.from({length: 9}, () => []);
    let leaves = 1;
    const bit = (d, r, g, b) => (((r >> (7 - d)) & 1) << 2)
      | (((g >> (7 - d)) & 1) << 1) | ((b >> (7 - d)) & 1);
    const octInsert = (r, g, b) => {
      let p = root;
      for (let d = 0; d < 8; d++) {
        p.nSub++;
        if (!p.children) {
          const old = {r: p.r, g: p.g, b: p.b, n: p.n};
          p.children = new Array(8).fill(null);
          p.r = p.g = p.b = p.n = 0;
          reducible[d].push(p);
          leaves--;
          if (old.n) {
            const i = bit(d, Math.round(old.r / old.n), Math.round(old.g / old.n),
              Math.round(old.b / old.n));
            const c = mk(d + 1);
            c.r = old.r; c.g = old.g; c.b = old.b; c.n = old.n;
            p.children[i] = c; leaves++;
          }
        }
        const i = bit(d, r, g, b);
        if (!p.children[i]) { p.children[i] = mk(d + 1); leaves++; }
        p = p.children[i];
      }
      p.nSub++; p.r += r; p.g += g; p.b += b; p.n++;
    };
    const add = rgba => {
      for (let p = 0; p < rgba.length; p += 4) {
        if (rgba[p + 3] === 0) continue;   // 差分帧中未变化像素不参与建色表
        const r = rgba[p], g = rgba[p + 1], b = rgba[p + 2];
        const key = (r << 16) | (g << 8) | b;
        uniq.add(key);
        if (octree) { octInsert(r, g, b); continue; }
        const hit = cache.get(key);
        if (hit) hit.n++; else cache.set(key, {r, g, b, n: 1});
      }
    };
    const finalize = () => {
      const pal = new Uint8Array(count * 3), index = new Map();
      if (!octree) {
        let box0 = [];
        for (const c of cache.values()) box0.push([c.r, c.g, c.b, c.n]);
        if (!box0.length) box0 = [[0, 0, 0, 1]];
        const list = [box0];
        while (list.length < count) {
          let best = -1, bestScore = -1, bestInfo = null;
          for (let i = 0; i < list.length; i++) {
            const box = list[i];
            if (box.length < 2) continue;
            let lo = [255, 255, 255], hi = [0, 0, 0];
            for (const c of box) for (let k = 0; k < 3; k++) {
              if (c[k] < lo[k]) lo[k] = c[k];
              if (c[k] > hi[k]) hi[k] = c[k];
            }
            const ranges = [hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]];
            const ch = ranges.indexOf(Math.max(...ranges));
            const score = ranges[ch] * Math.log1p(box.length);
            if (score > bestScore) { bestScore = score; best = i; bestInfo = {ch, ranges}; }
          }
          if (best < 0 || bestInfo.ranges[bestInfo.ch] === 0) break;
          const box = list.splice(best, 1)[0], ch = bestInfo.ch;
          box.sort((a, b) => a[ch] - b[ch]);
          const total = box.reduce((s, c) => s + c[3], 0);
          let acc = 0, cut = 0;
          for (; cut < box.length - 1; cut++) {
            acc += box[cut][3];
            if (acc * 2 >= total) break;
          }
          cut = Math.min(cut, box.length - 2);   // 保证左右非空，避免死循环
          const left = box.slice(0, cut + 1), right = box.slice(cut + 1);
          if (left.length) list.push(left);
          if (right.length) list.push(right);
        }
        for (let i = 0; i < list.length && i < count; i++) {
          const box = list[i];
          let sr = 0, sg = 0, sb = 0, n = 0;
          for (const c of box) { sr += c[0] * c[3]; sg += c[1] * c[3]; sb += c[2] * c[3]; n += c[3]; }
          pal[i * 3] = Math.round(sr / n);
          pal[i * 3 + 1] = Math.round(sg / n);
          pal[i * 3 + 2] = Math.round(sb / n);
          for (const c of box) index.set((c[0] << 16) | (c[1] << 8) | c[2], i);
        }
        return {palette: pal, index, boxes: list.length};
      }
      // 八叉树：归约 → 收集叶 → 精确 rgb 到叶索引
      const reduce = () => {
        for (let d = 7; d >= 0; d--) {
          const list = reducible[d];
          if (!list.length) continue;
          const p = list.pop();
          let kids = 0;
          for (const c of p.children) {
            if (!c) continue;
            kids++; p.r += c.r; p.g += c.g; p.b += c.b; p.n += c.n;
          }
          p.children = null; leaves -= kids - 1;
          return true;
        }
        return false;
      };
      while (leaves > count && reduce()) { /* 归约到上限内 */ }
      const leafIdx = new Map();
      const collect = nd => {
        if (nd.children) { for (const c of nd.children) if (c) collect(c); return; }
        if (!nd.n) return;
        const i = leafIdx.size;
        if (i >= count) return;
        leafIdx.set(nd, i);
        pal[i * 3] = Math.round(nd.r / nd.n);
        pal[i * 3 + 1] = Math.round(nd.g / nd.n);
        pal[i * 3 + 2] = Math.round(nd.b / nd.n);
      };
      collect(root);
      const lookup = (r, g, b) => {
        let p = root;
        for (let d = 0; d < 8 && p.children; d++) {
          const i = bit(d, r, g, b);
          if (!p.children[i]) break;
          p = p.children[i];
        }
        return leafIdx.get(p);
      };
      for (const key of uniq) {
        const i = lookup(key >> 16, (key >> 8) & 255, key & 255);
        if (i !== undefined) index.set(key, i);
      }
      return {palette: pal, index, boxes: leafIdx.size, leaves};
    };
    return {add, finalize, mode, count};
  }
  function paletteFromFrames(mode, frameList, count) {
    const b = createPaletteBuilder(mode, count);
    for (const rgba of frameList) b.add(rgba);
    return b.finalize();
  }
  function medianCutPalette(frameList, count) {
    return paletteFromFrames('median', frameList, count);
  }
  function octreePalette(frameList, count) {
    /** 经典八叉树量化：按 RGB 位前缀建非均匀深度树，叶数超上限时
     * 从最深层取可归约节点合并（Wu 式）。与中位切割同为确定性，
     * 但对颜色分布更自适应；实现已收敛到 createPaletteBuilder。 */
    return paletteFromFrames('octree', frameList, count);
  }
  const GIF332_INFO = {palette: GIF_PALETTE, index: null, boxes: 256};
  function nearestPaletteIndex(r, g, b, info, limit) {
    const key = (r << 16) | (g << 8) | b;
    const hit = info.index ? info.index.get(key) : undefined;
    if (hit !== undefined) return hit;
    let bd = Infinity, idx = 0;
    const pal = info.palette;
    const n = Math.min(limit == null ? 256 : limit, pal.length / 3);
    for (let i = 0; i < n; i++) {
      const dr = r - pal[i * 3], dg = g - pal[i * 3 + 1], db = b - pal[i * 3 + 2];
      const d = dr * dr + dg * dg + db * db;
      if (d < bd) { bd = d; idx = i; }
    }
    return idx;
  }
  function gifQuantizeNearest(rgba, w, h, info) {
    const out = new Uint8Array(w * h);
    let lastKey = -1, lastIdx = -1;
    for (let p = 0; p < w * h; p++) {
      const r = rgba[p * 4], g = rgba[p * 4 + 1], b = rgba[p * 4 + 2];
      const key = (r << 16) | (g << 8) | b;
      if (key === lastKey) { out[p] = lastIdx; continue; }
      lastIdx = nearestPaletteIndex(r, g, b, info);
      lastKey = key; out[p] = lastIdx;
    }
    return out;
  }
  function quantizeDither(rgba, w, h, info) {
    /** Floyd–Steinberg 误差扩散：把量化误差按 7/3/5/1 分散到邻域，
     *  使局部区域平均色更接近原图（代价是逐像素噪声与 LZW 压缩率下降）。
     *  误差缓冲只占两行，逐帧独立、不跨帧，因此流式会话与一次性编码完全同构。 */
    const pal = info.palette, out = new Uint8Array(w * h);
    let cur = new Float32Array(w * 3), next = new Float32Array(w * 3);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const p = y * w + x, e = x * 3;
        const r = Math.max(0, Math.min(255, rgba[p * 4] + cur[e]));
        const g = Math.max(0, Math.min(255, rgba[p * 4 + 1] + cur[e + 1]));
        const b = Math.max(0, Math.min(255, rgba[p * 4 + 2] + cur[e + 2]));
        const idx = nearestPaletteIndex(r, g, b, info);
        out[p] = idx;
        const er = r - pal[idx * 3], eg = g - pal[idx * 3 + 1], eb = b - pal[idx * 3 + 2];
        if (x + 1 < w) {
          cur[e + 3] += er * 7 / 16; cur[e + 4] += eg * 7 / 16; cur[e + 5] += eb * 7 / 16;
        }
        if (x > 0) {
          next[e - 3] += er * 3 / 16; next[e - 2] += eg * 3 / 16; next[e - 1] += eb * 3 / 16;
        }
        next[e] += er * 5 / 16; next[e + 1] += eg * 5 / 16; next[e + 2] += eb * 5 / 16;
        if (x + 1 < w) {
          next[e + 3] += er / 16; next[e + 4] += eg / 16; next[e + 5] += eb / 16;
        }
      }
      const t = cur; cur = next; next = t; next.fill(0);
    }
    return out;
  }
  function quantizeDitherMasked(rgba, w, h, info, mask, transparentIdx, limit) {
    /** GIF 帧差分专用：只在变化像素（mask=true）上做 Floyd–Steinberg，
     *  未变化像素固定为透明索引，误差只向同为变化像素的邻域扩散。
     *  由此局部色表项数、变化矩形与透明语义都不变，只是矩形内的
     *  颜色索引改为抖动后的最近邻。误差缓冲仍只占两行、逐帧独立。 */
    const pal = info.palette, out = new Uint8Array(w * h);
    let cur = new Float32Array(w * 3), next = new Float32Array(w * 3);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const q = y * w + x, e = x * 3;
        if (!mask[q]) { out[q] = transparentIdx; continue; }
        const r = Math.max(0, Math.min(255, rgba[q * 4] + cur[e]));
        const g = Math.max(0, Math.min(255, rgba[q * 4 + 1] + cur[e + 1]));
        const b = Math.max(0, Math.min(255, rgba[q * 4 + 2] + cur[e + 2]));
        const idx = nearestPaletteIndex(r, g, b, info, limit);
        out[q] = idx;
        const er = r - pal[idx * 3], eg = g - pal[idx * 3 + 1], eb = b - pal[idx * 3 + 2];
        const put = (xx, yy, fr) => {
          if (xx < 0 || xx >= w || yy >= h || !mask[yy * w + xx]) return;
          const t = (yy === y ? cur : next), o = xx * 3;
          t[o] += er * fr; t[o + 1] += eg * fr; t[o + 2] += eb * fr;
        };
        put(x + 1, y, 7 / 16);
        put(x - 1, y + 1, 3 / 16);
        put(x, y + 1, 5 / 16);
        put(x + 1, y + 1, 1 / 16);
      }
      const t = cur; cur = next; next = t; next.fill(0);
    }
    return out;
  }
  function blockMeanError(rgba, palette, indices, w, h, bs) {
    /** bs×bs 块的平均色误差：衡量「感知上的区域色偏」，
     *  与逐像素误差互补——抖动会牺牲前者之外的逐像素精度换取局部平均色保真。 */
    bs = bs || 4;
    let sum = 0, n = 0;
    for (let by = 0; by < h; by += bs) for (let bx = 0; bx < w; bx += bs) {
      let sr = 0, sg = 0, sb = 0, dr = 0, dg = 0, db = 0, c = 0;
      for (let y = by; y < Math.min(by + bs, h); y++)
        for (let x = bx; x < Math.min(bx + bs, w); x++) {
          const p = y * w + x, i = indices[p];
          sr += rgba[p * 4]; sg += rgba[p * 4 + 1]; sb += rgba[p * 4 + 2];
          dr += palette[i * 3]; dg += palette[i * 3 + 1]; db += palette[i * 3 + 2];
          c++;
        }
      sum += (Math.abs(sr - dr) + Math.abs(sg - dg) + Math.abs(sb - db)) / c;
      n += 3;
    }
    return +(sum / n).toFixed(3);
  }
  function quantizeError(rgba, palette, indices, w, h) {
    /** 平均逐通道绝对误差，用于对比 3-3-2 与中位切割的色彩精度。 */
    let sum = 0, n = 0;
    for (let p = 0; p < w * h; p++) {
      const i = indices[p];
      sum += Math.abs(rgba[p * 4] - palette[i * 3])
        + Math.abs(rgba[p * 4 + 1] - palette[i * 3 + 1])
        + Math.abs(rgba[p * 4 + 2] - palette[i * 3 + 2]);
      n += 3;
    }
    return +(sum / n).toFixed(3);
  }
  function u16le(v) { return new Uint8Array([v & 255, (v >> 8) & 255]); }
  function pushBytes(list, ...items) {
    for (const it of items) list.push(it instanceof Uint8Array ? it : new Uint8Array(it));
  }
  function lzwEncode(indices, minCodeSize) {
    /** GIF LZW：LSB-first 位流，字典上限 4096，超限时发 clear code 重置。 */
    const clear = 1 << minCodeSize, eoi = clear + 1;
    let codeSize = minCodeSize + 1, nextCode = eoi + 1;
    let dict = new Map();
    const out = [];
    let cur = 0, curBits = 0;
    const emit = code => {
      cur |= code << curBits;
      curBits += codeSize;
      while (curBits >= 8) { out.push(cur & 255); cur >>>= 8; curBits -= 8; }
    };
    const reset = () => { dict = new Map(); nextCode = eoi + 1; codeSize = minCodeSize + 1; };
    reset();
    emit(clear);
    if (indices.length) {
      let prefix = indices[0];
      for (let i = 1; i < indices.length; i++) {
        const k = indices[i], key = prefix * 256 + k;
        const found = dict.get(key);
        if (found !== undefined) { prefix = found; continue; }
        emit(prefix);                    // 用增长前的码长写出
        if (nextCode < 4096) {
          dict.set(key, nextCode++);
          // 解码器在读第 k 个 code 后才添加第 k-1 条字典条目，编码器领先一步；
          // 因此增长条件为 nextCode > (1<<codeSize)，否则码长会早一个 code 切换。
          if (nextCode > (1 << codeSize) && codeSize < 12) codeSize++;
        } else {
          emit(clear); reset();
        }
        prefix = k;
      }
      emit(prefix);
    }
    emit(eoi);
    if (curBits > 0) out.push(cur & 255);
    return new Uint8Array(out);
  }
  function gifSubBlocks(bytes) {
    const list = [];
    for (let i = 0; i < bytes.length; i += 255) {
      const c = bytes.subarray(i, Math.min(i + 255, bytes.length));
      list.push(new Uint8Array([c.length]), c);
    }
    list.push(new Uint8Array([0]));  // block terminator
    return list;
  }
  function encodeGIF(frames, opts) {
    /** frames: [{width,height,data(RGBA)}]，等尺寸；opts: {fps, loop}。返回 Uint8Array。 */
    if (!frames || !frames.length) throw new Error('GIF 需要至少一帧');
    const {width: w, height: h} = frames[0];
    if (w > 65535 || h > 65535) throw new Error('GIF 尺寸超出 16 位');
    const fps = Math.max(1, Math.round((opts && opts.fps) || 24));
    const delay = Math.max(2, Math.round(100 / fps));  // 单位 1/100 秒
    const loop = (opts && opts.loop != null) ? opts.loop : 0;
    const mode = (opts && opts.paletteMode) || '332';
    const dither = !!(opts && opts.dither);
    const globalPal = (mode === 'median' || mode === 'octree');
    const palInfo = globalPal
      ? (mode === 'octree' ? octreePalette : medianCutPalette)(
        frames.map(f => f.data instanceof Uint8Array ? f.data : new Uint8Array(f.data.buffer)), 256)
      : (dither ? GIF332_INFO : null);
    const gpal = globalPal ? palInfo.palette : GIF_PALETTE;
    const parts = [];
    pushBytes(parts, [71, 73, 70, 56, 57, 97]);          // "GIF89a"
    // LSD: 全局色表标志 + 色彩分辨率 7 + GCT 大小 7(256 项)
    pushBytes(parts, u16le(w), u16le(h), [0xF7, 0, 0], gpal);
    // Netscape 2.0 循环扩展
    pushBytes(parts, [0x21, 0xFF, 0x0B], [78, 69, 84, 83, 67, 65, 80, 69, 50, 46, 48],
      [0x03, 0x01], u16le(loop), [0x00]);
    for (const f of frames) {
      if (f.width !== w || f.height !== h) throw new Error('GIF 帧尺寸不一致');
      const rgba = f.data instanceof Uint8Array ? f.data : new Uint8Array(f.data.buffer);
      // GCE: disposal=1（保留画布），无透明色
      pushBytes(parts, [0x21, 0xF9, 0x04, 0x04], u16le(delay), [0x00, 0x00]);
      // Image Descriptor（全尺寸、无局部色表、无交错）
      pushBytes(parts, [0x2C], u16le(0), u16le(0), u16le(w), u16le(h), [0x00]);
      const idx = dither ? quantizeDither(rgba, w, h, palInfo)
        : (globalPal ? gifQuantizeNearest(rgba, w, h, palInfo) : gifQuantize(rgba, w, h));
      pushBytes(parts, [8]);                    // LZW minimum code size
      pushBytes(parts, ...gifSubBlocks(lzwEncode(idx, 8)));
    }
    pushBytes(parts, [0x3B]);                   // Trailer
    return concatChunks(parts);
  }
  function createGIFDeltaSession(opts) {
    /** 流式帧差分会话：调用方逐帧喂 rgba，Worker 只缓存压缩后的 chunk。
     * 画布状态在 Worker 内维护，主线程一次只持有一帧，据此解锁 1024px × 48 帧。 */
    const w = opts.w, h = opts.h;
    const fps = Math.max(1, Math.round(opts.fps || 24));
    const delay = Math.max(2, Math.round(100 / fps));
    const loop = opts.loop != null ? opts.loop : 0;
    const chunks = [];
    pushBytes(chunks, [71, 73, 70, 56, 57, 97]);
    pushBytes(chunks, u16le(w), u16le(h), [0xF7, 0, 0], GIF_PALETTE);
    pushBytes(chunks, [0x21, 0xFF, 0x0B], [78, 69, 84, 83, 67, 65, 80, 69, 50, 46, 48],
      [0x03, 0x01], u16le(loop), [0x00]);
    return {w, h, fps, delay, chunks, dither: !!opts.dither,
      canvas: new Uint8Array(w * h * 3), diffRects: [], lctColors: 0, got: 0};
  }
  function gifDeltaFrame(S, rgba, fi) {
    /** 单帧差分编码：只依赖会话画布与本帧像素，因此一次性/流式字节完全一致。 */
    const w = S.w, h = S.h, delay = S.delay, parts = [];
    const canvas = S.canvas;
    let compressedBytes = 0;
      const cur = gifQuantize(rgba, w, h);      // 3-3-2 索引，仅用于差分判定
      let x1 = w, y1 = h, x2 = -1, y2 = -1;
      const diff = new Uint8Array(w * h);
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
        const p = y * w + x, c = p * 3;
        const cq = gifIndex(canvas[c], canvas[c + 1], canvas[c + 2]);
        if (cur[p] !== cq || fi === 0) {
          diff[p] = 1;
          if (x < x1) x1 = x; if (x > x2) x2 = x;
          if (y < y1) y1 = y; if (y > y2) y2 = y;
        }
      }
      if (fi === 0) { x1 = 0; y1 = 0; x2 = w - 1; y2 = h - 1; }
      if (x2 < x1) { // 无变化：输出 1×1 透明帧以承载延时
        x1 = y1 = x2 = y2 = 0;
      }
      const rw = x2 - x1 + 1, rh = y2 - y1 + 1;
      const diffRect = [x1, y1, rw, rh];
      S.diffRects.push(diffRect);
      // 首帧：全尺寸 + 中位切割局部色表（256 项），保证基线色彩精度；
      // 后续差分帧的 canvas 判定基于这份精确显示色，不会累积 332 量化误差
      if (fi === 0) {
        const info0 = medianCutPalette([rgba], 256);
        const idx0 = gifQuantizeNearest(rgba, w, h, info0);
        S.lctColors += info0.boxes;
        pushBytes(parts, [0x21, 0xF9, 0x04, 0x04], u16le(delay), [0x00, 0x00]);
        pushBytes(parts, [0x2C], u16le(0), u16le(0), u16le(w), u16le(h), [0x87]);
        pushBytes(parts, info0.palette, [8]);
        const lzw0 = lzwEncode(idx0, 8);
        compressedBytes = lzw0.length;
        pushBytes(parts, ...gifSubBlocks(lzw0));
        for (let p = 0; p < w * h; p++) {
          const i = idx0[p], c = p * 3;
          canvas[c] = info0.palette[i * 3]; canvas[c + 1] = info0.palette[i * 3 + 1];
          canvas[c + 2] = info0.palette[i * 3 + 2];
        }
        S.got++;
        return {chunks: parts, diffRect, compressedBytes};
      }
      // 差异像素的原始 RGB 集合 → 中位切割局部色表（≤255 色）
      const sample = new Uint8Array(rw * rh * 4);
      let sn = 0;
      for (let y = 0; y < rh; y++) for (let x = 0; x < rw; x++) {
        const p = (y1 + y) * w + (x1 + x), q = (y * rw + x) * 4;
        if (diff[p]) {
          sample[q] = rgba[p * 4]; sample[q + 1] = rgba[p * 4 + 1];
          sample[q + 2] = rgba[p * 4 + 2]; sample[q + 3] = 255; sn++;
        } else {
          sample[q] = sample[q + 1] = sample[q + 2] = 0; sample[q + 3] = 0;
        }
      }
      const info = sn ? medianCutPalette([sample], 255) : null;
      const nColors = info ? Math.min(info.boxes, 255) : 0;
      // LCT 项数取 2 的幂，额外留 1 项给透明索引；索引位宽即 LZW 最小码长
      let bits = 1;
      while ((1 << bits) < Math.max(2, nColors + 1) && bits < 8) bits++;
      const lctSize = 1 << bits, TP = lctSize - 1;
      const pal = new Uint8Array(lctSize * 3);
      if (info) pal.set(info.palette.subarray(0, nColors * 3));
      S.lctColors += nColors;
      // 差异矩形内的索引：未变化 → 透明；变化 → 局部色表最近邻，
      // 或在 S.dither 时只在变化像素上做 Floyd–Steinberg（透明语义与 LCT 项数不变）
      let region = new Uint8Array(rw * rh);
      const canvasPatch = [];   // [p, r, g, b] 待写回画布
      if (S.dither && info) {
        const mask = new Uint8Array(rw * rh), patch = new Uint8Array(rw * rh * 4);
        for (let y = 0; y < rh; y++) for (let x = 0; x < rw; x++) {
          const p = (y1 + y) * w + (x1 + x), q = y * rw + x;
          if (!diff[p]) continue;
          mask[q] = 1;
          patch[q * 4] = rgba[p * 4]; patch[q * 4 + 1] = rgba[p * 4 + 1];
          patch[q * 4 + 2] = rgba[p * 4 + 2]; patch[q * 4 + 3] = 255;
        }
        region = quantizeDitherMasked(patch, rw, rh,
          {palette: pal, index: info.index, boxes: nColors}, mask, TP, nColors);
        for (let y = 0; y < rh; y++) for (let x = 0; x < rw; x++) {
          const q = y * rw + x;
          if (!mask[q]) continue;
          const i = region[q], p = (y1 + y) * w + (x1 + x);
          canvasPatch.push([p, pal[i * 3], pal[i * 3 + 1], pal[i * 3 + 2]]);
        }
      } else {
        for (let y = 0; y < rh; y++) for (let x = 0; x < rw; x++) {
          const p = (y1 + y) * w + (x1 + x), q = y * rw + x;
          if (!diff[p]) { region[q] = TP; continue; }
          const r = rgba[p * 4], g = rgba[p * 4 + 1], b = rgba[p * 4 + 2];
          let idx = 0;
          if (info) {
            const hit = info.index.get((r << 16) | (g << 8) | b);
            if (hit !== undefined) idx = hit;
            else {
              let bd = Infinity;
              for (let i = 0; i < nColors; i++) {
                const dr = r - pal[i * 3], dg = g - pal[i * 3 + 1], db = b - pal[i * 3 + 2];
                const d = dr * dr + dg * dg + db * db;
                if (d < bd) { bd = d; idx = i; }
              }
            }
          }
          region[q] = idx;
          canvasPatch.push([p, pal[idx * 3], pal[idx * 3 + 1], pal[idx * 3 + 2]]);
        }
      }
      // GCE: disposal=1 + transparent flag（索引 = LCT 最后一项）
      pushBytes(parts, [0x21, 0xF9, 0x04, 0x05], u16le(delay), [TP, 0x00]);
      // Image Descriptor: 局部色表标志 + 实际大小的 LCT
      pushBytes(parts, [0x2C], u16le(x1), u16le(y1), u16le(rw), u16le(rh),
        [0x80 | (bits - 1)]);
      pushBytes(parts, pal);
      pushBytes(parts, [Math.max(2, bits)]);
      const lzw = lzwEncode(region, Math.max(2, bits));
      compressedBytes = lzw.length;
      pushBytes(parts, ...gifSubBlocks(lzw));
      for (const [p, r, g, b] of canvasPatch) {
        canvas[p * 3] = r; canvas[p * 3 + 1] = g; canvas[p * 3 + 2] = b;
      }
      S.got++;
      return {chunks: parts, diffRect, compressedBytes};
  }
  const finishGIFDelta = () => [new Uint8Array([0x3B])];
  function createGIFGlobalSession(opts) {
    /** 流式「全局色表」会话：帧像素先无损压缩缓存（不保留 RGBA），
     *  finish 时两遍解压——第一遍增量建色表、第二遍量化写 chunk，
     *  峰值内存 O(单帧 + 压缩帧总和 + 输出)，无需通读全帧原始像素。 */
    return {
      mode: ['octree', '332'].includes(opts.mode) ? opts.mode : 'median',
      dither: !!opts.dither,
      w: opts.w, h: opts.h,
      fps: Math.max(1, Math.round(opts.fps || 24)),
      loop: opts.loop != null ? opts.loop : 0,
      frames: [], got: 0,
    };
  }
  async function gifGlobalFrame(S, rgba) {
    const comp = await deflateZlib(rgba);
    S.frames.push(comp);
    S.got++;
    return comp.length;
  }
  async function finishGIFGlobal(S) {
    const {w, h, fps, loop, mode} = S;
    const delay = Math.max(2, Math.round(100 / fps));
    // 第一遍：解压并按原始顺序喂给增量色表构建器
    const builder = mode === '332' ? null : createPaletteBuilder(mode, 256);
    if (builder) for (const comp of S.frames) builder.add(await inflateZlib(comp));
    const info = builder ? builder.finalize() : GIF332_INFO;
    const parts = [];
    pushBytes(parts, [71, 73, 70, 56, 57, 97]);
    pushBytes(parts, u16le(w), u16le(h), [0xF7, 0, 0], info.palette);
    pushBytes(parts, [0x21, 0xFF, 0x0B], [78, 69, 84, 83, 67, 65, 80, 69, 50, 46, 48],
      [0x03, 0x01], u16le(loop), [0x00]);
    // 第二遍：量化 + LZW，逐帧丢弃
    let compressedBytes = 0;
    for (const comp of S.frames) {
      const rgba = await inflateZlib(comp);   // 解压一帧、写完即丢弃
      pushBytes(parts, [0x21, 0xF9, 0x04, 0x04], u16le(delay), [0x00, 0x00]);
      pushBytes(parts, [0x2C], u16le(0), u16le(0), u16le(w), u16le(h), [0x00]);
      const idx = S.dither ? quantizeDither(rgba, w, h, info)
        : gifQuantizeNearest(rgba, w, h, info);
      const lzw = lzwEncode(idx, 8);
      compressedBytes += lzw.length;
      pushBytes(parts, [8], ...gifSubBlocks(lzw));
    }
    pushBytes(parts, [0x3B]);
    return {bytes: concatChunks(parts), boxes: info.boxes,
      cacheBytes: S.frames.reduce((s, c) => s + c.length, 0), compressedBytes};
  }

  function encodeGIFDelta(frames, opts) {
    /** 一次性帧差分：与流式会话共用 gifDeltaFrame，因此两者产物字节完全一致。 */
    if (!frames || !frames.length) throw new Error('GIF 需要至少一帧');
    const {width: w, height: h} = frames[0];
    const S = createGIFDeltaSession({w, h, fps: opts && opts.fps, loop: opts && opts.loop,
      dither: opts && opts.dither});
    const all = S.chunks.slice();
    for (let fi = 0; fi < frames.length; fi++) {
      const f = frames[fi];
      if (f.width !== w || f.height !== h) throw new Error('GIF 帧尺寸不一致');
      const rgba = f.data instanceof Uint8Array ? f.data : new Uint8Array(f.data.buffer);
      all.push(...gifDeltaFrame(S, rgba, fi).chunks);
    }
    all.push(...finishGIFDelta());
    return {bytes: concatChunks(all), diffRects: S.diffRects, lctColors: S.lctColors};
  }

  function validateGIF(bytes) {
    /** 纯结构自检：头/尾、LSD 全局色表、Netscape 扩展、每帧 GCE/Image Descriptor/子块长度。 */
    const errs = [];
    if (!bytes || bytes.length < 20) return ['文件过短'];
    if (String.fromCharCode(...bytes.subarray(0, 6)) !== 'GIF89a') errs.push('GIF 头不符');
    const rd16 = o => bytes[o] | (bytes[o + 1] << 8);
    const w = rd16(6), h = rd16(8), packed = bytes[10];
    if (!(packed & 0x80)) errs.push('缺少全局色表');
    const gct = 2 << (packed & 7);
    let o = 13 + gct * 3, frames = 0, hasNetscape = false, hasTrailer = false;
    while (o < bytes.length) {
      const b = bytes[o];
      if (b === 0x21) {   // Extension
        const label = bytes[o + 1];
        if (label === 0xFF && String.fromCharCode(...bytes.subarray(o + 3, o + 14)) === 'NETSCAPE2.0')
          hasNetscape = true;
        o += 2;
        while (o < bytes.length && bytes[o]) o += 1 + bytes[o];
        o++;
      } else if (b === 0x2C) {   // Image Descriptor
        frames++;
        const dpk = bytes[o + 9];
        const fw = rd16(o + 5), fh = rd16(o + 7);
        if (!(dpk & 0x80) && (fw !== w || fh !== h))
          errs.push(`帧${frames} 全局色表帧尺寸与画布不符`);
        o += 10;
        if (dpk & 0x80) o += (2 << (dpk & 7)) * 3;   // 跳过局部色表
        if (bytes[o] < 2 || bytes[o] > 8) errs.push('LZW 最小码长异常');
        o++;
        while (o < bytes.length && bytes[o]) {
          const n = bytes[o];
          if (o + 1 + n > bytes.length) { errs.push('LZW 子块越界'); break; }
          o += 1 + n;
        }
        o++;
      } else if (b === 0x3B) { hasTrailer = true; o++; break; }
      else { errs.push('未知块 0x' + b.toString(16)); break; }
    }
    if (!hasNetscape) errs.push('缺少 Netscape 循环扩展');
    if (!hasTrailer) errs.push('缺少 Trailer');
    return errs;
  }
  const gifSummary = bytes => {
    let o = 13 + (2 << (bytes[10] & 7)) * 3, frames = 0, gce = 0;
    while (o < bytes.length) {
      if (bytes[o] === 0x21) { if (bytes[o + 1] === 0xF9) gce++; o += 2; while (bytes[o]) o += 1 + bytes[o]; o++; }
      else if (bytes[o] === 0x2C) { frames++; if (bytes[o + 9] & 0x80) o += (2 << (bytes[o + 9] & 7)) * 3; o += 10; o++; while (bytes[o]) o += 1 + bytes[o]; o++; }
      else if (bytes[o] === 0x3B) break;
      else break;
    }
    return {bytes: bytes.length, frames, gce, width: bytes[6] | (bytes[7] << 8),
      height: bytes[8] | (bytes[9] << 8)};
  };

  // ---- 姿态预设与参数曲线：与 Python core/pose.py 同构 ----
  // CURVE_INTERPS 已在文件顶部定义（图元层与参数层共用同一组插值）
  const POSE_PRESETS = {
    neutral: {name: '中性', values: {blink: 0, gazeX: 0, gazeY: 0, smile: .5, browRaise: 0, headTilt: 0}},
    happy: {name: '开心', values: {blink: .15, gazeX: .1, gazeY: -.1, smile: .95, browRaise: .45, headTilt: .18}},
    surprised: {name: '惊讶', values: {blink: 0, gazeX: 0, gazeY: -.2, smile: .1, browRaise: 1, headTilt: -.12}},
    sleepy: {name: '困倦', values: {blink: .8, gazeX: -.15, gazeY: .25, smile: .25, browRaise: 0, headTilt: .35}},
    sidelong: {name: '侧望', values: {blink: .1, gazeX: .85, gazeY: .1, smile: .6, browRaise: .2, headTilt: -.25}},
  };
  function poseCurveValue(stops, t, interp) {
    // 分段参数曲线：一组 [t, v] 停靠点，段内按缓动插值，段外钳制
    if (!stops || !stops.length) return 0;
    const pts = stops.slice().sort((a, b) => a[0] - b[0]);
    if (t <= pts[0][0]) return +pts[0][1];
    if (t >= pts[pts.length - 1][0]) return +pts[pts.length - 1][1];
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i], b = pts[i + 1];
      if (a[0] <= t && t <= b[0]) {
        const u = b[0] > a[0] ? (t - a[0]) / (b[0] - a[0]) : 0;
        return +a[1] + (+b[1] - +a[1]) * ease(interp || 'smooth', u);
      }
    }
    return +pts[pts.length - 1][1];
  }
  function blendPresets(from, toName, t, interp) {
    const target = POSE_PRESETS[toName];
    if (!target) return {...from};
    const out = {...from};
    const w = ease(interp || 'smooth', clamp(t, 0, 1));
    for (const [k, v] of Object.entries(target.values)) out[k] = (+from[k] || 0) + (v - (+from[k] || 0)) * w;
    return out;
  }
  function validatePose(preset, curve) {
    const errs = [];
    if (preset && !POSE_PRESETS[preset]) errs.push('未知姿态预设: ' + preset);
    if (curve) {
      if (!Array.isArray(curve.stops) || curve.stops.length < 2) errs.push('曲线至少需 2 个停靠点');
      else {
        const ts = curve.stops.map(s => +s[0]);
        if (ts.some((v, i) => i && v < ts[i - 1])) errs.push('曲线停靠点未按 t 排序');
      }
      if (curve.interp && !CURVE_INTERPS.includes(curve.interp)) errs.push('未知曲线插值: ' + curve.interp);
    }
    return errs;
  }

  // ---- 音素时间轴 → 参数 clip：与 Python core/viseme.py 同构 ----
  const VISEME_SCHEMA = 'aas.viseme/0.1';
  const VISEME_SHAPES = {
    sil: {smile: 0, browRaise: 0, mouthOpen: 0},
    A: {smile: .85, browRaise: .30, mouthOpen: 1},
    E: {smile: .70, browRaise: .10, mouthOpen: .65},
    I: {smile: .45, browRaise: .20, mouthOpen: .30},
    O: {smile: .25, browRaise: .45, mouthOpen: .85},
    U: {smile: .10, browRaise: .35, mouthOpen: .55},
    M: {smile: 0, browRaise: 0, mouthOpen: 0},
    F: {smile: .30, browRaise: .05, mouthOpen: .15},
  };
  const VISEME_PARAMS = ['smile', 'browRaise', 'mouthOpen'];
  const DEMO_VISEME = {
    schema: VISEME_SCHEMA, name: '演示音素轨', fps: 24, duration: 2.0, loop: true,
    note: '音素时间轴由外部对齐工具产生；本文件仅为格式示意，非语音识别结果',
    events: [
      {t: 0, shape: 'sil', level: 1}, {t: .16, shape: 'M', level: .8},
      {t: .32, shape: 'A', level: 1}, {t: .58, shape: 'I', level: .9},
      {t: .82, shape: 'O', level: 1}, {t: 1.10, shape: 'U', level: .7},
      {t: 1.34, shape: 'E', level: 1}, {t: 1.58, shape: 'F', level: .8},
      {t: 1.82, shape: 'sil', level: 1},
    ],
  };
  function validateViseme(tl) {
    const errs = [];
    if (!tl || tl.schema !== VISEME_SCHEMA) errs.push('viseme schema 版本不匹配');
    if (!tl || !(1 <= (tl.fps | 0) && (tl.fps | 0) <= 120)) errs.push('fps 需在 1..120');
    if (!tl || !(+tl.duration > 0)) errs.push('duration 必须为正');
    const ev = tl && tl.events;
    if (!Array.isArray(ev) || !ev.length) return errs.concat('events 不能为空');
    let prev = -1;
    ev.forEach((e, i) => {
      const t = +e.t;
      if (t < 0 || t > +tl.duration) errs.push(`事件 ${i} t 超出 [0,duration]`);
      if (t < prev) errs.push(`事件 ${i} t 未按时间排序`);
      prev = t;
      if (!(e.shape in VISEME_SHAPES)) errs.push(`事件 ${i} 未知口型 ${e.shape}`);
      const lv = e.level == null ? 1 : e.level;
      if (!(typeof lv === 'number' && lv >= 0 && lv <= 1)) errs.push(`事件 ${i} level 需在 [0,1]`);
    });
    return errs;
  }
  function visemeToClip(tl, base, clipId) {
    const errs = validateViseme(tl);
    if (errs.length) throw new Error('音素时间轴校验失败: ' + errs.join('; '));
    const b = {...DEFAULT_EXPRESSION, ...(base || {})}, tracks = {};
    for (const k of VISEME_PARAMS) tracks[k] = [];
    const push = (t, shape, level, easing) => {
      const sh = VISEME_SHAPES[shape], lv = +level;
      for (const k of VISEME_PARAMS) {
        const v = clamp(+b[k] * (1 - lv) + sh[k] * lv, 0, 1);
        tracks[k].push({t: +t.toFixed(6), v: +v.toFixed(6), easing: easing || 'smooth'});
      }
    };
    push(0, 'sil', 1, 'linear');
    let last = 0;
    for (const e of tl.events) { push(+e.t, e.shape, e.level == null ? 1 : e.level); last = +e.t; }
    if (+tl.duration > last) push(+tl.duration, 'sil', 1, 'smooth');
    return {
      schema: 'aas.animation/0.1', id: clipId || 'clip_viseme',
      name: tl.name || '音素口型轨', fps: tl.fps | 0, duration: +tl.duration,
      loop: tl.loop !== false, tracks,
      visemeSource: {schema: VISEME_SCHEMA, eventCount: tl.events.length,
        shapes: [...new Set(tl.events.map(e => e.shape))].sort()},
    };
  }

  // ---- 建议位：与 Python core/suggest.py 同构（provider 只产候选，主流程不依赖） ----
  const PROVIDERS = ['off', 'rule', 'diffusion', 'hybrid'];
  const RULE_SOURCE = 'rule-based/v1';
  const DIFFUSION_SOURCE = 'diffusion/v1';
  const HYBRID_SOURCE = 'hybrid-borda/v1';
  const BORDA_WEIGHTS = {rule: .5, diffusion: .5};
  const HYBRID_PRESETS = {coverage: .8, balanced: .5, neighbor: .2};
  function normalizeWeights(weights) {
    /** 与 Python normalize_weights 同构：None/标量(rule 权重)/dict → 归一化两榜权重。 */
    if (weights == null) return {rule: .5, diffusion: .5};
    let w;
    if (typeof weights === 'number') w = weights;
    else if (typeof weights === 'object') {
      const r = +(weights.rule || 0), d = +(weights.diffusion || 0);
      if (r + d <= 0) throw new Error('Borda 权重之和必须为正');
      w = r / (r + d);
    } else throw new Error('Borda 权重须为标量或 dict');
    if (!Number.isFinite(w) || w < 0 || w > 1) throw new Error('rule 榜权重须落在 [0,1]');
    return {rule: w, diffusion: 1 - w};
  }
  function filledRegions(a, strokes) {
    const out = new Set();
    for (const s of strokes) {
      const x = Math.round(s.x), y = Math.round(s.y);
      if (x < 0 || x >= a.w || y < 0 || y >= a.h) continue;
      const rid = a.labels[y * a.w + x];
      if (rid >= 0) out.add(rid);
    }
    return out;
  }
  function ruleSuggestions(a, strokes, k) {
    const filled = filledRegions(a, strokes);
    const adj = new Map();
    for (const rid of filled) {
      for (const nb of adjacent(a, rid, 64, 3)) {
        if (!filled.has(nb)) adj.set(nb, (adj.get(nb) || 0) + 1);
      }
    }
    const used = new Set(strokes.map(s => s.color.toLowerCase()));
    // 归一化基准取当前候选区域内的最大面积（与 Python 同构）
    const candRegions = a.regions.filter(r => r.fillable && !filled.has(r.id));
    const maxArea = candRegions.reduce((m, r) => Math.max(m, r.area), 1);
    const cands = [];
    for (const r of a.regions) {
      if (!r.fillable || filled.has(r.id)) continue;
      const areaTerm = r.area / maxArea;
      const adjTerm = Math.min(1, (adj.get(r.id) || 0) / 3);
      const c = hexRgb(r.suggestedColor);
      let div = .5;
      if (used.size) {
        let best = Infinity;
        for (const u of used) {
          const d = hexRgb(u).reduce((s, v, i) => s + (v - c[i]) ** 2, 0);
          best = Math.min(best, d);
        }
        div = Math.min(1, Math.sqrt(best) / 255);
      }
      const score = .90 * areaTerm + .07 * adjTerm + .03 * div;
      cands.push({
        regionId: r.id, x: r.representative[0], y: r.representative[1],
        color: r.suggestedColor, confidence: +Math.min(1, score).toFixed(4),
        source: RULE_SOURCE,
        reason: `面积 ${r.area}px / 接壤已填 ${adj.get(r.id) || 0} 次 / 色距 ${div.toFixed(2)}`,
      });
    }
    cands.sort((x, y) => y.confidence - x.confidence || x.regionId - y.regionId);
    return k == null || k < 0 ? cands : cands.slice(0, k);
  }
  function regionGraph(a) {
    /** 区域邻接图（与 Python _region_graph 同构）：只在 fillable 区域间连边。 */
    const valid = new Set(a.regions.filter(r => r.fillable).map(r => r.id));
    const g = new Map();
    for (const rid of valid) g.set(rid, new Set());
    for (const rid of [...valid].sort((x, y) => x - y)) {
      for (const nb of adjacent(a, rid, 64, 3)) {
        if (nb !== rid && valid.has(nb)) { g.get(rid).add(nb); g.get(nb).add(rid); }
      }
    }
    const out = new Map();
    for (const [rid, s] of g) out.set(rid, [...s].sort((x, y) => x - y));
    return out;
  }
  function diffusionSuggestions(a, strokes, k) {
    /** 颜色扩散建议：从已落笔区域沿邻接图 3 跳衰减传播，偏向邻近小区域。
     *  与 Python diffusion_suggestions 逐项同构；不求解线性系统、不用模型。 */
    const filled = filledRegions(a, strokes);
    const valid = a.regions.filter(r => r.fillable);
    const maxArea = valid.reduce((m, r) => Math.max(m, r.area), 1);
    const colorOf = new Map();
    for (const s of strokes) {
      const x = Math.round(s.x), y = Math.round(s.y);
      if (x < 0 || x >= a.w || y < 0 || y >= a.h) continue;
      const rid = a.labels[y * a.w + x];
      if (rid >= 0) colorOf.set(rid, s.color.toLowerCase());
    }
    const graph = filled.size ? regionGraph(a) : new Map();
    // 与 Python tuple 比较一致：强度大者胜、平票跳数大者胜、再平票取色字典序大者
    const better = (c, o) => !o || c[0] > o[0] || (c[0] === o[0]
      && (c[1] > o[1] || (c[1] === o[1] && c[2] > o[2])));
    const strength = new Map();
    let frontier = [];
    for (const rid of [...filled].sort((x, y) => x - y)) {
      if (!colorOf.has(rid)) continue;
      const c = [1, 0, colorOf.get(rid)];
      if (better(c, strength.get(rid))) { strength.set(rid, c); frontier.push([rid, ...c]); }
    }
    for (let round = 0; round < 3; round++) {
      const nxt = [];
      for (const [rid, st, hop, col] of frontier) {
        for (const nb of (graph.get(rid) || [])) {
          if (filled.has(nb)) continue;
          const c = [st * .5, hop + 1, col];
          if (better(c, strength.get(nb))) {
            strength.set(nb, c);
            nxt.push([nb, ...c]);
          }
        }
      }
      frontier = nxt;
    }
    const cands = [];
    for (const r of valid) {
      if (filled.has(r.id)) continue;
      const got = strength.get(r.id) || [0, 99, r.suggestedColor.toLowerCase()];
      const st = got[0], hop = got[1], col = got[2];
      const small = 1 - r.area / maxArea;
      const degree = (graph.get(r.id) || []).length;
      const score = .60 * st + .30 * small + .10 * Math.min(1, degree / 8);
      cands.push({
        regionId: r.id, x: r.representative[0], y: r.representative[1],
        color: col, confidence: +Math.min(1, score).toFixed(4),
        source: DIFFUSION_SOURCE,
        reason: `扩散强度 ${st.toFixed(3)} / ${hop} 跳 / 面积 ${r['area']}px / 邻接度 ${degree}`,
      });
    }
    cands.sort((x, y) => y.confidence - x.confidence || x.regionId - y.regionId);
    return k == null || k < 0 ? cands : cands.slice(0, k);
  }
  function hybridSuggestions(a, strokes, k, weights) {
    /** Borda 秩聚合：rule / diffusion 两完整榜按名次积分加权相加。
     *  weights 为 rule 榜权重（默认等权），颜色取 diffusion 榜的继承邻色；
     *  平票用面积与 id 打破，保证跨运行时一致。 */
    const W = normalizeWeights(weights);
    const ruleList = ruleSuggestions(a, strokes, null);
    const diffList = diffusionSuggestions(a, strokes, null);
    const byId = new Map(a.regions.map(r => [r.id, r]));
    const m = Math.max(ruleList.length, diffList.length, 1);
    const rank = new Map();
    for (const [name, list] of [['rule', ruleList], ['diffusion', diffList]]) {
      list.forEach((s, pos) => {
        if (!rank.has(s.regionId)) rank.set(s.regionId, {});
        rank.get(s.regionId)[name] = pos;
      });
    }
    const colorOf = new Map(diffList.map(s => [s.regionId, s.color]));
    const best = 2 * m * Math.max(W.rule, W.diffusion);
    const cands = [];
    for (const rid of [...rank.keys()].sort((x, y) => x - y)) {
      const r = byId.get(rid), rk = rank.get(rid);
      const rr = rk.rule, dr = rk.diffusion;
      const score = W.rule * (rr === undefined ? 0 : m - rr)
        + W.diffusion * (dr === undefined ? 0 : m - dr);
      const pos = v => v === undefined ? '-' : String(v + 1);
      cands.push({
        regionId: rid, x: r.representative[0], y: r.representative[1],
        color: colorOf.get(rid) || r.suggestedColor,
        confidence: +Math.min(1, score / best).toFixed(4),
        source: HYBRID_SOURCE,
        reason: `Borda ${score.toFixed(1)}（权重 ${W.rule.toFixed(2)}/${W.diffusion.toFixed(2)}；`
          + `rule 第 ${pos(rr)} / diffusion 第 ${pos(dr)}）· 面积 ${r.area}px`,
      });
    }
    cands.sort((x, y) => y.confidence - x.confidence
      || byId.get(y.regionId).area - byId.get(x.regionId).area
      || x.regionId - y.regionId);
    return k == null || k < 0 ? cands : cands.slice(0, k);
  }
  const PROVIDER_FNS = {rule: ruleSuggestions, diffusion: diffusionSuggestions,
    hybrid: hybridSuggestions};
  function suggest(a, strokes, k, provider, weights) {
    if (!provider || provider === 'off') return [];
    if (provider === 'hybrid') return hybridSuggestions(a, strokes, k == null ? 5 : k, weights);
    const fn = typeof provider === 'string' ? PROVIDER_FNS[provider] : provider;
    if (!fn) throw new Error('未知建议 provider: ' + provider);
    return fn(a, strokes, k == null ? 5 : k);
  }
  function validateSuggestions(a, list) {
    const errs = [], palette = new Set(a.palette.map(c => c.toLowerCase()));
    const ids = new Set(a.regions.map(r => r.id));
    for (const s of list) {
      if (!palette.has(s.color.toLowerCase())) errs.push(`区域 ${s.regionId} 建议色 ${s.color} 不在受控色板内`);
      if (!ids.has(s.regionId)) errs.push('未知区域 ' + s.regionId);
      if (!(s.x >= 0 && s.x < a.w && s.y >= 0 && s.y < a.h)) errs.push(`区域 ${s.regionId} 代表点越界`);
    }
    return errs;
  }
  function applySuggestions(a, strokes, list) {
    const errs = validateSuggestions(a, list);
    if (errs.length) return {strokes: strokes.slice(), errors: errs};
    const ids = new Set(list.map(s => s.regionId));
    const out = strokes.filter(s => {
      const rid = a.labels[Math.round(s.y) * a.w + Math.round(s.x)];
      return !ids.has(rid);
    });
    for (const t of list) out.push({x: t.x, y: t.y, color: t.color,
      regionId: t.regionId, source: t.source || RULE_SOURCE});
    return {strokes: out, errors: []};
  }

  // ---- 部件包：与 Python core/packs.py 同构（运行时上传 + 沙箱校验） ----
  const PACK_SCHEMA = 'aas.pack/0.1';
  const USAGE_KEYS = ['personal', 'commercial', 'derivative', 'redistribution'];
  function validatePack(pk, reg) {
    const errs = [];
    if (pk.schema !== PACK_SCHEMA) errs.push('pack schema 版本不匹配');
    for (const k of ['id', 'name', 'version', 'creator', 'licenseSpdx'])
      if (!pk[k]) errs.push('缺少字段: ' + k);
    const u = pk.usage || {};
    for (const k of USAGE_KEYS) {
      if (!(k in u)) errs.push('usage 缺少: ' + k);
      else if (typeof u[k] !== 'boolean') errs.push(`usage.${k} 必须为布尔`);
    }
    if (u.redistribution && !u.commercial) errs.push('redistribution=True 但 commercial=False，商业再分发条款冲突');
    if (reg) {
      const slotIds = new Set(slots(reg).map(s => s.id));
      const existing = new Set();
      for (const ps of Object.values(reg.parts)) for (const p of ps) existing.add(p.id);
      for (const [slot, parts] of Object.entries(pk.parts || {})) {
        if (!slotIds.has(slot)) errs.push('未知槽位: ' + slot);
        for (const p of parts) {
          if (!p.id || !p.label) errs.push(`${slot} 中存在缺少 id/label 的部件`);
          if (existing.has(p.id)) errs.push('部件 id 与基础库冲突: ' + p.id);
          if (!p.licenseSpdx) errs.push(`部件 ${p.id} 缺 licenseSpdx`);
          for (const layer of p.layers || []) {
            if (layer.mesh)
              for (const e of validateMesh(layer.mesh, p.colorSlots))
                errs.push(`部件 ${p.id} 的 mesh: ${e}`);
            for (const sh of layer.shapes || []) {
            if (!['ellipse', 'rect', 'polygon', 'polyline'].includes(sh.type))
              errs.push(`部件 ${p.id} 含未知图元 ${sh.type}`);
              for (const e of validateMorphCurve(sh))
                errs.push(`部件 ${p.id} 的 morph.curve: ${e}`);
            }
          }
        }
      }
      for (const rule of pk.compatibility || [])
        if (!rule.id || !rule.reason) errs.push('兼容规则缺少 id/reason');
    }
    return errs;
  }
  function packHash(pk) {
    // FNV-1a：与 Python SHA256 不是同一值，但同为确定性内容指纹
    const d = {};
    for (const [k, v] of Object.entries(pk)) if (!k.startsWith('_')) d[k] = v;
    const s = JSON.stringify(d, Object.keys(d).sort());
    let h = 0x811c9dc5;
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193); }
    return (h >>> 0).toString(16).padStart(8, '0');
  }
  function baseRegistry(reg) {
    const out = deep(reg);
    for (const slot of Object.keys(out.parts))
      out.parts[slot] = out.parts[slot].filter(p => !('_pack' in p));
    out.version = reg.version.split('+packs-')[0];
    delete out.packs;
    return out;
  }
  function mergePacks(reg, packs, strict) {
    const out = baseRegistry(reg);
    out.packs = [];
    const seen = new Set(out.compatibility.map(r => r.id));
    for (const pk of packs) {
      if (strict !== false) {
        const errs = validatePack(pk, out);
        if (errs.length) throw new Error(`部件包 ${pk.id} 校验失败: ${errs.join('; ')}`);
      }
      for (const [slot, parts] of Object.entries(pk.parts || {})) {
        out.parts[slot] = out.parts[slot] || [];
        for (const p of parts) {
          const q = deep(p); q._pack = pk.id; q._usage = pk.usage || {};
          out.parts[slot].push(q);
        }
      }
      for (const r of pk.compatibility || []) {
        if (!seen.has(r.id)) { out.compatibility.push(deep(r)); seen.add(r.id); }
      }
      for (const [k, opts] of Object.entries(pk.colorOptions || {})) {
        out.colorOptions = out.colorOptions || {};
        out.colorOptions[k] = [...new Set([...(out.colorOptions[k] || []), ...opts])];
      }
      out.packs.push({id: pk.id, name: pk.name, version: pk.version,
        creator: pk.creator, licenseSpdx: pk.licenseSpdx, usage: pk.usage || {},
        hash: packHash(pk), partCount: Object.values(pk.parts || {}).reduce((n, v) => n + v.length, 0)});
    }
    out.version = reg.version.split('+packs-')[0] + '+packs-' + out.packs.map(p => p.hash).join('-');
    return out;
  }
  function usageSummary(reg) {
    const pks = reg.packs || [];
    const f = k => pks.filter(p => p.usage[k]).map(p => p.id);
    return {packCount: pks.length, commercialPacks: f('commercial'),
      nonCommercialPacks: pks.filter(p => !p.usage.commercial).map(p => p.id),
      derivativePacks: f('derivative'), redistributablePacks: f('redistribution'),
      blockers: pks.filter(p => !p.usage.commercial).map(p => p.id + ': 未授权商用')};
  }

  function boundarySeeds(a, rid) {
    // 只取「4 邻域中存在异 label」的区域像素。膨胀 radius 次能触达的外部像素，
    // 必然也能从某个边界像素在 radius 步内触达，因此与全区域 BFS 等价。
    const {labels, w, h, index} = a, out = [];
    const isBorder = p => {
      const y = (p / w) | 0, x = p - y * w;
      return (y > 0 && labels[p - w] !== rid) || (y < h - 1 && labels[p + w] !== rid)
        || (x > 0 && labels[p - 1] !== rid) || (x < w - 1 && labels[p + 1] !== rid);
    };
    if (index) {
      for (let i = index.offsets[rid]; i < index.offsets[rid + 1]; i++) {
        const p = index.indices[i]; if (isBorder(p)) out.push(p);
      }
    } else {
      for (let p = 0; p < w * h; p++) if (labels[p] === rid && isBorder(p)) out.push(p);
    }
    return out;
  }
  function adjacent(a, rid, limit, radius) {
    // 稀疏 BFS：等价于对区域掩膜做 radius 次 4 邻域膨胀（与 Python numpy 版一致），
    // 但只从边界种子扩张，避免 1024px 下扫过整个大区域。
    limit = limit || 8; radius = radius == null ? 3 : radius;
    const {labels, w, h} = a;
    const seeds = boundarySeeds(a, rid);
    if (!seeds.length) return [];
    let frontier = new Set(seeds);
    const seen = new Set(seeds);
    for (let r = 0; r < radius; r++) {
      const next = new Set();
      for (const p of frontier) {
        const y = (p / w) | 0, x = p - y * w;
        const nb = [y > 0 ? p - w : -1, y < h - 1 ? p + w : -1,
          x > 0 ? p - 1 : -1, x < w - 1 ? p + 1 : -1];
        for (const n of nb) if (n >= 0 && !seen.has(n)) { seen.add(n); next.add(n); }
      }
      frontier = next;
      if (!frontier.size) break;
    }
    const out = new Set(), area = Object.fromEntries(a.regions.map(r => [r.id, r.area]));
    const minArea = a.minArea == null ? 200 : a.minArea;
    for (const p of seen) {
      const v = labels[p];
      if (v >= 0 && v !== rid && area[v] >= minArea) out.add(v);
    }
    return [...out].sort((x, y) => area[y] - area[x] || x - y).slice(0, limit);
  }
  // ---- 增量上色：与 Python core/regions.py pixel_index / paint_incremental 同构 ----
  function buildRegionIndex(a) {
    const {count, w, h, labels} = a;
    const buckets = Array.from({length: count}, () => []);
    for (let p = 0; p < w * h; p++) {
      const rid = labels[p];
      if (rid >= 0) buckets[rid].push(p);
    }
    const offsets = new Int32Array(count + 1);
    let n = 0;
    for (let r = 0; r < count; r++) { offsets[r] = n; n += buckets[r].length; }
    offsets[count] = n;
    const indices = new Int32Array(n);
    let k = 0;
    for (const b of buckets) for (const p of b) indices[k++] = p;
    return {offsets, indices, count, pixels: n};
  }
  function initPaintData(a, index) {
    const {w, h} = a, data = new Uint8ClampedArray(w * h * 4);
    const covered = new Uint8Array(w * h);
    for (let i = 0; i < index.indices.length; i++) covered[index.indices[i]] = 1;
    for (let p = 0; p < w * h; p++) {
      const o = p * 4, c = covered[p] ? 255 : 0;
      data[o] = c ? 255 : 59; data[o + 1] = c ? 255 : 51; data[o + 2] = c ? 255 : 64;
      data[o + 3] = 255;
    }
    return data;
  }
  function paintRegion(data, index, rid, rgb) {
    if (rid < 0 || rid >= index.count) return 0;
    const {offsets, indices} = index;
    for (let i = offsets[rid]; i < offsets[rid + 1]; i++) {
      const o = indices[i] * 4;
      data[o] = rgb[0]; data[o + 1] = rgb[1]; data[o + 2] = rgb[2];
    }
    return offsets[rid + 1] - offsets[rid];
  }
  function colorizeIncremental(a, index, regionColor) {
    const data = initPaintData(a, index);
    for (const [rid, c] of Object.entries(regionColor)) paintRegion(data, index, +rid, hexRgb(c));
    return {width: a.w, height: a.h, data};
  }

  function colorize(a, strokes) {
    const {w, h, labels, line, palette} = a;
    const out = new Uint8ClampedArray(w * h * 4).fill(255);
    const lineRgb = hexRgb('#3b3340');
    for (let p = 0; p < w * h; p++) if (line[p]) {
      out[p * 4] = lineRgb[0]; out[p * 4 + 1] = lineRgb[1]; out[p * 4 + 2] = lineRgb[2];
    }
    const filled = new Set(), rejected = [];
    const pset = new Set(palette.map(c => c.toLowerCase()));
    for (const s of strokes) {
      if (!pset.has(s.color.toLowerCase())) { rejected.push({stroke: s, reason: '颜色不在受控色板内'}); continue; }
      const x = Math.round(s.x), y = Math.round(s.y);
      if (x < 0 || x >= w || y < 0 || y >= h) { rejected.push({stroke: s, reason: '笔触坐标越界'}); continue; }
      const rid = labels[y * w + x];
      if (rid < 0) { rejected.push({stroke: s, reason: '笔触落在闭合边界上'}); continue; }
      filled.add(rid);
    }
    const rgbByRegion = new Map();
    for (const s of strokes) {
      const rid = labels[Math.round(s.y) * w + Math.round(s.x)];
      if (rid >= 0 && !rgbByRegion.has(rid)) rgbByRegion.set(rid, hexRgb(s.color));
    }
    let fillable = 0, filledPx = 0;
    for (let p = 0; p < w * h; p++) {
      const rid = labels[p];
      if (rid < 0) continue;
      fillable++;
      const rgb = rgbByRegion.get(rid);
      if (rgb) { out[p * 4] = rgb[0]; out[p * 4 + 1] = rgb[1]; out[p * 4 + 2] = rgb[2]; filledPx++; }
    }
    return {imageData: {width: w, height: h, data: out}, stats: {
      regions_total: a.count, regions_filled: filled.size,
      unfilled_ratio: fillable ? +(1 - filledPx / fillable).toFixed(4) : 1,
      out_of_bounds_pixels: 0, rejected_strokes: rejected, color_accuracy: 1,
    }};
  }

  // ---- 参数动画：与 Python core/animation.py 同构 ----
  const EASINGS = ['linear', 'smooth', 'easeIn', 'easeOut', 'sine', 'step'];
  function ease(kind, t) {
    t = clamp(t, 0, 1);
    if (kind === 'smooth') return t * t * (3 - 2 * t);
    if (kind === 'easeIn') return t * t * t;
    if (kind === 'easeOut') return 1 - (1 - t) ** 3;
    if (kind === 'sine') return 0.5 - 0.5 * Math.cos(Math.PI * t);
    if (kind === 'step') return t < 0.5 ? 0 : 1;
    return t;
  }
  function defaultClip() {
    return {
      schema: 'aas.animation/0.1', id: 'clip_idle', name: '待机循环',
      fps: 24, duration: 2.0, loop: true,
      tracks: {
        blink: [{t: 0, v: 0, easing: 'linear'}, {t: .80, v: 0, easing: 'linear'},
          {t: .88, v: 1, easing: 'easeOut'}, {t: .98, v: 0, easing: 'easeIn'},
          {t: 2.0, v: 0, easing: 'linear'}],
        headTilt: [{t: 0, v: -.18, easing: 'sine'}, {t: 1, v: .18, easing: 'sine'},
          {t: 2, v: -.18, easing: 'sine'}],
        gazeX: [{t: 0, v: 0, easing: 'smooth'}, {t: .7, v: .35, easing: 'smooth'},
          {t: 1.4, v: -.25, easing: 'smooth'}, {t: 2, v: 0, easing: 'smooth'}],
        smile: [{t: 0, v: .45, easing: 'sine'}, {t: 1, v: .72, easing: 'sine'},
          {t: 2, v: .45, easing: 'sine'}],
      },
    };
  }
  function validateClip(clip, reg) {
    const errs = [];
    if (clip.schema !== 'aas.animation/0.1') errs.push('animation schema 版本不匹配');
    if (!(clip.fps >= 1 && clip.fps <= 120)) errs.push('fps 需在 1..120');
    if (!(clip.duration > 0)) errs.push('duration 必须为正');
    const allowed = reg ? new Set(Object.keys(DEFAULT_EXPRESSION)) : null;
    for (const [key, keys] of Object.entries(clip.tracks || {})) {
      if (allowed && !allowed.has(key)) errs.push('未知参数轨道: ' + key);
      if (!keys || !keys.length) { errs.push('轨道 ' + key + ' 无关键帧'); continue; }
      const ts = keys.map(k => +k.t);
      if (ts.some((v, i) => i && v < ts[i - 1])) errs.push('轨道 ' + key + ' 关键帧未按时间排序');
      if (ts[0] < 0 || ts[ts.length - 1] > clip.duration + 1e-6) errs.push('轨道 ' + key + ' 关键帧时间越出 duration');
      for (const k of keys) if (!EASINGS.includes(k.easing || 'linear')) errs.push('轨道 ' + key + ' 未知缓动 ' + k.easing);
    }
    return errs;
  }
  function sample(clip, t, base) {
    const dur = +clip.duration;
    t = (clip.loop && t > dur) ? t % dur : clamp(t, 0, dur);
    const expr = {...(base || DEFAULT_EXPRESSION)};
    for (const [key, raw] of Object.entries(clip.tracks || {})) {
      if (!raw.length) continue;
      const keys = raw.slice().sort((a, b) => a.t - b.t);
      if (t <= +keys[0].t) { expr[key] = +keys[0].v; continue; }
      if (t >= +keys[keys.length - 1].t) { expr[key] = +keys[keys.length - 1].v; continue; }
      for (let i = 0; i < keys.length - 1; i++) {
        const a = keys[i], b = keys[i + 1], ta = +a.t, tb = +b.t;
        if (ta <= t && t <= tb) {
          const u = tb > ta ? (t - ta) / (tb - ta) : 0;
          expr[key] = +a.v + (+b.v - +a.v) * ease(a.easing || 'linear', u);
          break;
        }
      }
    }
    return expr;
  }
  const frameCount = clip => Math.max(1, Math.round(+clip.duration * +clip.fps));

  // 变体探索：32 位 LCG + 序号扰动，与 Python core/variants.py 的 variant_seeds 精确同构。
  // Math.imul 取低 32 位，等价于 Python 的 & 0xFFFFFFFF；因此候选 seed 序列可跨运行时逐项比对。
  function variantSeeds(base, n) {
    let x = base >>> 0;
    const out = [];
    for (let i = 0; i < n; i++) {
      x = (Math.imul(1664525, x) + 1013904223 + Math.imul(i + 1, 0x9E3779B9)) >>> 0;
      out.push(x);
    }
    return out;
  }
  function contactSheetMeta(base, n, cell, cols) {
    cell = cell || 128; cols = cols || 4;
    const seeds = variantSeeds(base, n), rows = Math.ceil(n / cols);
    const cells = seeds.map((s, i) => ({
      index: i, col: i % cols, row: Math.floor(i / cols),
      x: (i % cols) * cell, y: Math.floor(i / cols) * cell,
      w: cell, h: cell, seed: s,
    }));
    return {base, n, cell, cols, rows, width: cols * cell, height: rows * cell, cells};
  }

  return {
    DEFAULT_EXPRESSION, EASINGS, ease, defaultClip, validateClip, sample, frameCount,
    variantSeeds, contactSheetMeta,
    clamp, deep, applyMorph, resolveColor, slots, partById,
    violatedRules, allowedParts, deriveColors, shade, generate, snapshot, validate,
    VISEME_SCHEMA, VISEME_SHAPES, VISEME_PARAMS, DEMO_VISEME, validateViseme, visemeToClip,
    CURVE_INTERPS, curveValue, morphT, validateMorphCurve,
    MESH_PARAMS, deformMeshVertices, compileMesh, validateMesh, meshSummary,
    GIF_PALETTE, GIF332_INFO, gifIndex, gifQuantize, nearestPaletteIndex,
    quantizeDither, quantizeDitherMasked, blockMeanError,
    createPaletteBuilder, paletteFromFrames,
    medianCutPalette, octreePalette,
    gifQuantizeNearest, quantizeError, lzwEncode, gifSubBlocks,
    encodeGIF, inflateZlib, createGIFGlobalSession, gifGlobalFrame, finishGIFGlobal,
    encodeGIFDelta, createGIFDeltaSession, gifDeltaFrame,
    finishGIFDelta, validateGIF, gifSummary, u16le,
    crc32, adler32, writeU32, pngChunk, fcTL, concatChunks,
    storedDeflate, deflateZlib, pngRaw, encodeAPNG, encodeAPNGDelta,
    createAPNGDeltaSession, apngDeltaFrame, finishAPNGDelta,
    validateAPNG, apngSummary,
    POSE_PRESETS, CURVE_INTERPS, poseCurveValue, blendPresets, validatePose,
    PROVIDERS, RULE_SOURCE, DIFFUSION_SOURCE, HYBRID_SOURCE, BORDA_WEIGHTS,
    HYBRID_PRESETS, normalizeWeights, PROVIDER_FNS,
    filledRegions, ruleSuggestions, regionGraph, diffusionSuggestions,
    hybridSuggestions, suggest,
    validateSuggestions, applySuggestions, PACK_SCHEMA, USAGE_KEYS, validatePack,
    packHash, baseRegistry, mergePacks, usageSummary,
    buildRegionIndex, initPaintData, paintRegion, colorizeIncremental,
    flatLayers, drawShape, renderLayers, composite, renderSVG, extractLineart,
    floodRegions, analyze, snap, autoStrokes, adjacent, colorize, hexRgb, toHex,
  };
});
