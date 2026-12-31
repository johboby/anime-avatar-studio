/* app.js — 交互层。生成/渲染/上色/动画的纯逻辑来自 engine.js（与 Python core 同构）。 */
(function () {
  'use strict';
  const A = window.AAS;
  const $ = id => document.getElementById(id);
  const canvas = $('canvas'), ctx = canvas.getContext('2d', {willReadFrequently: true});

  let reg = window.AAS_REGISTRY;
  let ch = A.generate(reg, 42);
  let CANVAS = 512, scale = 1;
  let undo = [], redo = [], mode = 'char', analysis = null;
  let paintStrokes = [], curColor = null, lastRegion = null;
  let paintIndex = null, paintData = null, regionColor = {};
  let suggestOn = true, suggestions = [], suggestedStrokes = null, analysisId = null;
  let suggestSource = '主线程', apngBusy = false;
  let loadedPacks = [], baseReg = window.AAS_REGISTRY;
  let tRender = 0;
  let clip = A.defaultClip(), playing = false, playStart = 0, raf = 0;
  let worker = null, workerOK = false, workerSeq = 0, pending = new Map();
  let lastPaintStats = null;

  // ---------- 高分辨率矢量重绘（不是位图放大） ----------
  function setCanvasSize(n) {
    CANVAS = n; scale = n / 512;
    canvas.width = canvas.height = n;
    render();
  }
  function paintCharacter(target, state, size) {
    const c = target || ctx;
    const n = size || CANVAS, k = n / 512;   // 离屏缩略图按矢量重绘，不做位图放大
    c.save();
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.fillStyle = '#ffffff';
    c.fillRect(0, 0, n, n);
    c.scale(k, k);
    for (const m of A.flatLayers(reg, state.parts, state.expression))
      for (const sh of m.shapes)
        A.drawShape(c, A.applyMorph(sh, state.expression), state.colors, false);
    c.restore();
  }

  function push(newState) { undo.push(JSON.stringify(ch)); redo = []; ch = newState; syncAll(); }
  function syncAll() { $('seed').value = ch.seed; markVariantsStale(); buildSlots(); buildColors(); buildSliders(); render(); }

  // ---------- 部件槽位 ----------
  function buildSlots() {
    const box = $('slots'); box.innerHTML = '';
    $('slotCount').textContent = A.slots(reg).length + ' 槽 / ' +
      Object.values(reg.parts).reduce((n, v) => n + v.length, 0) + ' 部件';
    for (const s of A.slots(reg)) {
      const div = document.createElement('div'); div.className = 'slot';
      const label = document.createElement('div'); label.className = 'slot-label';
      label.innerHTML = `<span>${s.order} · ${s.label}${s.required ? '' : '（可选）'}</span><span>${s.id}</span>`;
      div.appendChild(label);
      const chips = document.createElement('div'); chips.className = 'chips';
      const allowed = new Set(A.allowedParts(reg, ch.parts, s.id).map(p => p.id));
      for (const p of reg.parts[s.id] || []) {
        const b = document.createElement('button');
        b.textContent = p.label;
        b.className = ch.parts[s.id] === p.id ? 'on' : '';
        b.disabled = !allowed.has(p.id) && ch.parts[s.id] !== p.id;
        const pk = p._pack || 'base';
        b.title = `${p.id} · ${p.licenseSpdx || p.license} · 包 ${pk} · 色槽 ${(p.colorSlots || []).join(',') || '无'}`;
        b.onclick = () => {
          const n = {...ch, parts: {...ch.parts, [s.id]: p.id}};
          n.parameterSnapshot = A.snapshot(reg, n); push(n);
        };
        chips.appendChild(b);
      }
      if (!s.required) {
        const b = document.createElement('button'); b.textContent = '∅ 空槽';
        b.className = ch.parts[s.id] ? '' : 'on';
        b.onclick = () => {
          const n = {...ch, parts: {...ch.parts}}; delete n.parts[s.id];
          n.parameterSnapshot = A.snapshot(reg, n); push(n);
        };
        chips.appendChild(b);
      }
      div.appendChild(chips); box.appendChild(div);
    }
    $('rules').innerHTML = (reg.compatibility || []).map(r =>
      `<div><span class="pill">${r.id}</span>${r.reason} <span style="color:#a8641b">${A.violatedRules(reg, ch.parts).includes(r.id) ? '· 当前命中' : ''}</span></div>`).join('');
    buildPackInfo();
  }

  function buildPackInfo() {
    const pks = reg.packs || [];
    const box = $('packInfo');
    if (!pks.length) { box.innerHTML = '<span class="pill">基础库</span>未加载部件包'; return; }
    const blockers = pks.filter(p => !p.usage.commercial);
    box.innerHTML = pks.map(p =>
      `<div><span class="pill">${p.id}</span>${p.name} · ${p.partCount} 部件 · ${p.licenseSpdx}
       ${p.usage.commercial ? '<span style="color:var(--ok)">可商用</span>' : '<span style="color:#a8641b">仅个人</span>'}
       <button data-rm="${p.id}" style="padding:1px 6px;font-size:11px">移除</button></div>`).join('')
      + (blockers.length ? `<div class="warn" style="margin-top:6px">发布阻断：${blockers.map(p => p.id).join(', ')} 未授权商用</div>` : '');
    box.querySelectorAll('[data-rm]').forEach(b => b.onclick = () => {
      loadedPacks = loadedPacks.filter(p => p.id !== b.dataset.rm);
      rebuildRegistry();
      packMsg('已移除 ' + b.dataset.rm, false);
    });
  }
  function packMsg(text, bad) {
    $('packMsg').innerHTML = `<span style="color:${bad ? '#a8641b' : 'var(--ok)'}">${text}</span>`;
  }
  function rebuildRegistry() {
    reg = loadedPacks.length ? A.mergePacks(baseReg, loadedPacks) : baseReg;
    undo = []; redo = [];
    ch = A.generate(reg, ch.seed);
    if (mode === 'paint') enterPaint(); else syncAll();
    $('btnReg').textContent = loadedPacks.length ? `资产库：${loadedPacks.length} 个包` : '资产库：基础';
  }

  // ---------- 色板 ----------
  function pickChoices() {
    const c = {};
    for (const k of Object.keys(reg.colorOptions)) c[k] = ch.colors[k];
    return c;
  }
  function buildColors() {
    const box = $('colorRows'); box.innerHTML = '';
    for (const [k, opts] of Object.entries(reg.colorOptions)) {
      const row = document.createElement('div'); row.className = 'colorrow';
      row.innerHTML = `<span class="k">${k}</span>`;
      const sw = document.createElement('div'); sw.className = 'swatches';
      for (const c of opts) {
        const b = document.createElement('span');
        b.className = 'sw' + (ch.colors[k] === c ? ' on' : '');
        b.style.background = c; b.title = c;
        b.onclick = () => {
          const n = {...ch, colors: A.deriveColors(reg, {...pickChoices(), [k]: c})};
          n.parameterSnapshot = A.snapshot(reg, n); push(n);
          if (mode === 'paint') { curColor = c; $('curColor').style.background = c; }
        };
        sw.appendChild(b);
      }
      row.appendChild(sw); box.appendChild(row);
    }
    if (!curColor || !Object.values(ch.colors).includes(curColor)) curColor = ch.colors.hair;
    $('curColor').style.background = curColor;
  }

  // ---------- 滑杆 ----------
  const SLIDERS = [
    ['blink', '眨眼', 0, 1, .01], ['gazeX', '视线X', -1, 1, .01], ['gazeY', '视线Y', -1, 1, .01],
    ['smile', '笑意', 0, 1, .01], ['browRaise', '扬眉', 0, 1, .01], ['headTilt', '歪头', -1, 1, .01],
  ];
  function buildSliders() {
    const box = $('sliders'); box.innerHTML = '';
    for (const [key, label, lo, hi, step] of SLIDERS) {
      const div = document.createElement('div'); div.className = 'slider';
      div.innerHTML = `<span>${label}</span><input type="range" min="${lo}" max="${hi}" step="${step}" value="${ch.expression[key]}"><span class="v">${(+ch.expression[key]).toFixed(2)}</span>`;
      const inp = div.querySelector('input');
      let dragStart = null;
      inp.onpointerdown = () => { dragStart = JSON.stringify(ch); };
      inp.oninput = () => {
        const n = {...ch, expression: {...ch.expression, [key]: +inp.value}};
        n.parameterSnapshot = A.snapshot(reg, n);
        ch = n;
        div.querySelector('.v').textContent = (+inp.value).toFixed(2);
        render();
      };
      inp.onchange = () => { if (dragStart) { undo.push(dragStart); redo = []; dragStart = null; } };
      box.appendChild(div);
    }
  }

  // ---------- 渲染 ----------
  function render() {
    const t0 = performance.now();
    if (mode === 'paint' && analysis) { renderPaint(); tRender = performance.now() - t0; updateStatus(); return; }
    const state = playing ? {...ch, expression: A.sample(clip, (performance.now() - playStart) / 1000, ch.expression)} : ch;
    paintCharacter(ctx, state);
    tRender = performance.now() - t0;
    updateStatus();
  }
  // 增量上色：基底一次建好，之后每笔只写所属区域的像素
  function ensurePaintData() {
    if (!paintIndex) paintIndex = A.buildRegionIndex(analysis);
    paintData = A.initPaintData(analysis, paintIndex);
    regionColor = {};
    lastPaintStats = null;
  }
  function strokeRegion(s) {
    const rid = analysis.labels[Math.round(s.y) * analysis.w + Math.round(s.x)];
    if (rid < 0) return;
    regionColor[rid] = s.color;
    A.paintRegion(paintData, paintIndex, rid, A.hexRgb(s.color));
  }
  function applyStrokes(list) {
    ensurePaintData();
    for (const s of list) strokeRegion(s);
    paintStrokes = list.slice();
    computePaintStats();
  }
  function computePaintStats() {
    const byId = new Map(analysis.regions.map(r => [r.id, r.area]));
    let filled = 0;
    for (const rid of Object.keys(regionColor)) filled += byId.get(+rid) || 0;
    const total = paintIndex ? paintIndex.pixels : 0;
    lastPaintStats = {
      regions_filled: Object.keys(regionColor).length,
      unfilled_ratio: total ? +(1 - filled / total).toFixed(4) : 1,
      out_of_bounds_pixels: 0, color_accuracy: 1,
    };
  }
  function renderPaint() {
    if (!paintData) ensurePaintData();
    if ($('btnHighlight').dataset.on === '1') putCanvas(highlightCanvas());
    else {
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.putImageData(new ImageData(paintData, CANVAS, CANVAS), 0, 0);
    }
    computePaintStats();
    $('regionInfo').textContent = `${analysis.count} 个连通域 · ${analysis.regions.filter(r => r.fillable).length} 个可填 · ${analysis.noiseRegions} 个碎区 · 索引 ${paintIndex ? paintIndex.pixels.toLocaleString() : 0} px`;
    refreshSuggestions();
  }
  function putCanvas(cv) { ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, CANVAS, CANVAS); ctx.drawImage(cv, 0, 0); }
  function highlightCanvas() {
    const cv = document.createElement('canvas'); cv.width = cv.height = CANVAS;
    const c = cv.getContext('2d'), img = c.createImageData(CANVAS, CANVAS), d = img.data;
    let seed = 7; const rnd = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return seed / 4294967296; };
    const tones = new Array(analysis.count);
    for (const r of analysis.regions) tones[r.id] = r.fillable ? [205 + rnd() * 40, 205 + rnd() * 40, 205 + rnd() * 40] : [226, 226, 229];
    for (let p = 0; p < CANVAS * CANVAS; p++) {
      const rid = analysis.labels[p];
      const t = rid < 0 ? [59, 51, 64] : (tones[rid] || [226, 226, 229]);
      d[p * 4] = t[0]; d[p * 4 + 1] = t[1]; d[p * 4 + 2] = t[2]; d[p * 4 + 3] = 255;
    }
    c.putImageData(img, 0, 0);
    c.strokeStyle = '#ff506e'; c.lineWidth = 2;
    const sel = new Set(Object.keys(regionColor).map(Number));
    for (const r of analysis.regions) if (sel.has(r.id)) {
      const [x1, y1, x2, y2] = r.bbox; c.strokeRect(x1, y1, x2 - x1, y2 - y1);
    }
    c.fillStyle = '#5a5064'; c.font = '11px sans-serif';
    for (const r of analysis.regions) if (r.fillable && r.area > 1500 * scale * scale)
      c.fillText(String(r.id), r.centroid[0] - 6, r.centroid[1] + 4);
    return cv;
  }
  function updateStatus() {
    const errs = A.validate(reg, ch);
    const combos = A.slots(reg).reduce((n, s) => n * (reg.parts[s.id] || []).length, 1);
    const fill = lastPaintStats
      ? ' · 未填率 ' + (lastPaintStats.unfilled_ratio * 100).toFixed(1) + '%' : '';
    $('status').innerHTML = [
      `角色 <b>${ch.id}</b> · seed ${ch.seed}`,
      `资产版本 <b>${ch.assetVersion}</b> · 快照 ${ch.parameterSnapshot}`,
      `部件 ${Object.keys(ch.parts).length}/${A.slots(reg).length} · 图层 ${A.flatLayers(reg, ch.parts, ch.expression).length} · 图元 ${A.flatLayers(reg, ch.parts, ch.expression).reduce((n, m) => n + m.shapes.length, 0)}`,
      `校验 <b>${errs.length ? errs.join('; ') : 'PASS'}</b> · 兼容冲突 <b>${A.violatedRules(reg, ch.parts).length}</b>`,
      `组合空间约 ${combos.toLocaleString()} · 画布 ${CANVAS}px`,
      `渲染 ${tRender.toFixed(1)} ms · 撤销栈 ${undo.length} · 上色笔触 ${paintStrokes.length}${fill}`,
      `Worker <b>${workerOK ? '已启用' : '未启用（主线程降级）'}</b> · 动画 ${playing ? '播放中' : '停止'} · 建议位 <b>${suggestOn ? '开' : '关'}</b>`,
      `建议来源 ${suggestSource} · 姿态预设 ${Object.keys(A.POSE_PRESETS).length} 组`,
      mode === 'paint' ? `增量上色：已染 ${Object.keys(regionColor).length} 区域 · 索引命中 ${paintIndex ? paintIndex.pixels.toLocaleString() : 0} px` : '',
    ].join('<br>');
    $('badge').textContent = `v${reg.version.split('+')[0]} · ${CANVAS}px · 端侧 · 无大模型`;
  }

  // ---------- Worker（Blob URL，file:// 可用） ----------
  function initWorker() {
    try {
      if (!window.AAS_WORKER_BUNDLE || typeof Worker === 'undefined') return;
      const url = URL.createObjectURL(new Blob([window.AAS_WORKER_BUNDLE], {type: 'application/javascript'}));
      worker = new Worker(url);
      worker.onmessage = e => {
        const d = e.data, p = pending.get(d.id);
        if (!p) return;
        pending.delete(d.id);
        if (d.ok) p.resolve(d); else p.reject(new Error(d.error));
      };
      worker.onerror = e => {
        const was = workerOK;
        workerOK = false;
        if (was) updateStatus();
        console.warn('Worker 失败，降级主线程', e.message);
      };
      worker.postMessage({cmd: 'ping', id: ++workerSeq});
      setTimeout(() => { if (workerOK) URL.revokeObjectURL(url); }, 5000);
    } catch (e) { worker = null; workerOK = false; }
  }
  function workerCall(msg, transfer) {
    return new Promise((resolve, reject) => {
      if (!worker) return reject(new Error('no worker'));
      const id = ++workerSeq;
      pending.set(id, {resolve, reject});
      worker.postMessage({...msg, id}, transfer || []);
      setTimeout(() => { if (pending.has(id)) { pending.delete(id); reject(new Error('worker 超时')); } }, 15000);
    });
  }
  // ping 响应直接标记可用
  function pingResolve(d) {
    if (!d.pong) return;
    const was = workerOK;
    workerOK = !!d.engine && !!d.registry;
    // ping 是异步的：初始状态栏在 ping 返回前就已渲染，必须在这里刷新，
    // 否则「Worker 未启用」会成为过期快照，与实际走流式编码的路径不一致。
    if (workerOK !== was) updateStatus();
  }
  const origOnMessage = () => {};
  function analyzeAsync(chState, pixels, minArea) {
    const msg = {cmd: 'analyze', ch: chState, w: CANVAS, h: CANVAS,
      pixels: pixels, minArea: minArea || 200};
    const buf = pixels instanceof Uint8ClampedArray ? pixels.buffer : null;
    return workerCall(msg, buf ? [buf] : []).then(d => {
      workerOK = true;
      return {line: new Uint8Array(d.line), labels: new Int32Array(d.labels),
        count: d.count, palette: d.palette, regions: d.regions,
        minArea: d.minArea, w: d.w, h: d.h, noiseRegions: d.noiseRegions,
        analysisId: d.analysisId || null,
        index: d.index ? {offsets: new Int32Array(d.index.offsets),
          indices: new Int32Array(d.index.indices),
          count: d.index.count, pixels: d.index.pixels} : null};
    });
  }

  // ---------- 上色模式 ----------
  async function enterPaint() {
    mode = 'paint';
    $('paintBar').style.display = '';
    $('tabChar').classList.remove('on'); $('tabPaint').classList.add('on');
    $('hint').textContent = '分析闭合连通域…';
    // 先在离屏画角色再取像素，避免污染当前预览
    const tmp = document.createElement('canvas'); tmp.width = tmp.height = CANVAS;
    paintCharacter(tmp.getContext('2d'), ch);
    const pixels = tmp.getContext('2d').getImageData(0, 0, CANVAS, CANVAS).data;
    let a = null;
    try {
      a = await analyzeAsync(ch, new Uint8ClampedArray(pixels), 200);
      $('hint').textContent = '点击任意位置 → 笔触吸附到闭合连通域（Worker 分析）';
    } catch (e) {
      workerOK = false;
      a = A.analyze(reg, ch, {width: CANVAS, height: CANVAS, data: pixels}, 200);
      $('hint').textContent = '点击任意位置 → 笔触吸附（主线程降级）';
    }
    analysis = a; lastRegion = null; analysisId = a.analysisId || null;
    paintIndex = a.index || A.buildRegionIndex(a);
    analysis.index = paintIndex;
    paintData = null;
    $('btnHighlight').dataset.on = '0';
    applyStrokes([]);
    render();
  }
  function leavePaint() {
    mode = 'char'; $('paintBar').style.display = 'none';
    $('tabPaint').classList.remove('on'); $('tabChar').classList.add('on');
    $('hint').textContent = '画布 ' + CANVAS + 'px · 分层矢量重绘';
    $('btnHighlight').dataset.on = '0'; lastPaintStats = null; render();
  }
  function addStroke(s) {
    paintStrokes = paintStrokes.filter(t => t.regionId !== s.regionId);
    paintStrokes.push(s);
    strokeRegion(s);          // 只写该区域像素，不重算全图
    computePaintStats();
  }
  let suggestKey = '', suggestSeq = 0;
  function showSuggestions() {
    $('suggestInfo').textContent = !suggestOn ? '建议位已关闭（主流程仍可用）'
      : suggestions.length ? `${suggestions.length} 条候选 · 首选 #${suggestions[0].regionId}（置信 ${suggestions[0].confidence}）· ${$('suggestProvider').selectedOptions[0].textContent}${$('suggestProvider').value === 'hybrid' ? ' / ' + $('suggestWeight').selectedOptions[0].textContent : ''} · ${suggestSource}`
        : '暂无候选';
    $('btnSuggest').disabled = !suggestOn || !suggestions.length;
  }
  function localSuggestions() {
    suggestSource = '主线程降级';
    suggestions = suggestOn ? A.suggest(analysis, paintStrokes, 5,
      $('suggestProvider').value, +$('suggestWeight').value) : [];
    suggestedStrokes = suggestions.length
      ? A.applySuggestions(analysis, paintStrokes, suggestions).strokes : null;
    showSuggestions();
  }
  function refreshSuggestions(force) {
    if (!analysis) return;
    const key = [suggestOn, $('suggestProvider').value,
      $('suggestProvider').value === 'hybrid' ? $('suggestWeight').value : '-',
      Object.keys(regionColor).sort().join(','),
      paintStrokes.map(s => s.color).join(',')].join('|');
    if (!force && key === suggestKey) return;
    suggestKey = key;
    const seq = ++suggestSeq;
    if (workerOK && analysisId && worker) {
      workerCall({cmd: 'suggest', analysisId, strokes: paintStrokes, k: 5,
        provider: suggestOn ? $('suggestProvider').value : 'off',
        weights: +$('suggestWeight').value}).then(d => {
        if (seq !== suggestSeq) return;   // 丢弃过期响应
        suggestSource = 'Worker';
        suggestions = d.suggestions || [];
        suggestedStrokes = d.strokes || null;
        showSuggestions();
      }).catch(() => { if (seq === suggestSeq) localSuggestions(); });
    } else {
      localSuggestions();
    }
  }
  canvas.onclick = e => {
    if (mode !== 'paint' || !analysis) return;
    const r = canvas.getBoundingClientRect();
    const x = (e.clientX - r.left) * CANVAS / r.width, y = (e.clientY - r.top) * CANVAS / r.height;
    const s = A.snap(analysis, x, y);
    if (!s) return;
    lastRegion = s.id;
    addStroke({x: s.representative[0], y: s.representative[1], color: curColor, regionId: s.id});
    $('btnHighlight').dataset.on = '0'; render();
  };
  $('btnHighlight').onclick = () => { $('btnHighlight').dataset.on = $('btnHighlight').dataset.on === '1' ? '0' : '1'; render(); };
  $('btnAuto').onclick = () => { applyStrokes(A.autoStrokes(analysis)); $('btnHighlight').dataset.on = '0'; render(); };
  $('btnAdjacent').onclick = () => {
    if (lastRegion == null && !paintStrokes.length) return;
    const rid = lastRegion == null ? paintStrokes[paintStrokes.length - 1].regionId : lastRegion;
    for (const id of A.adjacent(analysis, rid, 12, 5)) {
      const r = analysis.regions.find(t => t.id === id);
      if (r && !(id in regionColor))
        addStroke({x: r.representative[0], y: r.representative[1], color: curColor, regionId: id});
    }
    $('btnHighlight').dataset.on = '0'; render();
  };
  $('btnResetPaint').onclick = () => {
    applyStrokes([]); lastRegion = null; suggestKey = '';
    $('btnHighlight').dataset.on = '0'; render();
  };
  $('btnSuggest').onclick = () => {
    if (!suggestOn || !suggestions.length) return;
    const r = suggestedStrokes ? {strokes: suggestedStrokes, errors: []}
      : A.applySuggestions(analysis, paintStrokes, suggestions);
    if (r.errors.length) { $('suggestInfo').textContent = '建议被闸门拒绝：' + r.errors.join('; '); return; }
    applyStrokes(r.strokes);
    suggestKey = '';
    $('btnHighlight').dataset.on = '0'; render();
  };
  $('btnSuggestToggle').onclick = () => {
    suggestOn = !suggestOn; suggestKey = '';
    $('btnSuggestToggle').textContent = '建议位：' + (suggestOn ? '开' : '关');
    refreshSuggestions(true); render();
  };
  $('suggestProvider').onchange = () => {
    $('suggestWeight').disabled = $('suggestProvider').value !== 'hybrid';
    suggestKey = ''; refreshSuggestions(true); render();
  };
  $('suggestWeight').onchange = () => {
    suggestKey = ''; refreshSuggestions(true); render();
  };
  $('tabChar').onclick = leavePaint;
  $('tabPaint').onclick = enterPaint;

  // ---------- 动画 ----------
  function setPlaying(on) {
    playing = on;
    $('btnPlay').textContent = on ? '⏸ 暂停' : '▶ 播放动画';
    if (on) { playStart = performance.now(); tick(); }
    else if (raf) cancelAnimationFrame(raf);
    render();
  }
  function tick() {
    if (!playing) return;
    const t = (performance.now() - playStart) / 1000;
    $('playT').textContent = (t % clip.duration).toFixed(2) + 's';
    $('playRange').value = String(Math.round((t % clip.duration) / clip.duration * 100));
    if (mode !== 'paint') render();
    raf = requestAnimationFrame(tick);
  }
  $('btnPlay').onclick = () => setPlaying(!playing);
  $('playRange').oninput = e => {
    if (playing) setPlaying(false);
    const t = +e.target.value / 100 * clip.duration;
    $('playT').textContent = t.toFixed(2) + 's';
    if (mode === 'char') paintCharacter(ctx, {...ch, expression: A.sample(clip, t, ch.expression)});
  };
  $('expClip').onclick = () => download(ch.id + '_' + clip.id + '.json', JSON.stringify(clip, null, 2), 'application/json');

  // 姿态预设：参数层分段曲线过渡，走 Worker，失败降级主线程
  function buildPoseChips() {
    const box = $('poseChips'); box.innerHTML = '';
    for (const [key, p] of Object.entries(A.POSE_PRESETS)) {
      const b = document.createElement('button');
      b.textContent = p.name; b.dataset.pose = key;
      b.onclick = () => applyPose(key);
      box.appendChild(b);
    }
  }
  $('poseStrength').oninput = e => { $('poseT').textContent = (+e.target.value / 100).toFixed(2); };
  async function applyPose(name) {
    const t = +$('poseStrength').value / 100;
    let expr;
    if (workerOK && worker) {
      try {
        const d = await workerCall({cmd: 'pose', from: ch.expression, preset: name,
          t, interp: 'smooth'});
        expr = d.expression;
      } catch (e) { expr = A.blendPresets(ch.expression, name, t, 'smooth'); }
    } else {
      expr = A.blendPresets(ch.expression, name, t, 'smooth');
    }
    const n = {...ch, expression: expr};
    n.parameterSnapshot = A.snapshot(reg, n);
    push(n);
  }
  function clipInfo(text) { $('clipInfo').textContent = text; }
  function applyClip(obj) {
    const errs = A.validateClip(obj, reg);
    if (errs.length) { clipInfo('校验失败：' + errs.join('; ')); return false; }
    if (playing) setPlaying(false);
    clip = obj;
    $('clipEditor').value = JSON.stringify(clip, null, 2);
    clipInfo(`${clip.id} · ${clip.fps}fps · ${clip.duration}s · ${A.frameCount(clip)} 帧 · ${Object.keys(clip.tracks).length} 轨道`);
    render();
    return true;
  }
  $('btnClipEdit').onclick = () => {
    const ed = $('clipEditor'), bar = $('clipEditBar'), show = ed.style.display === 'none';
    ed.style.display = bar.style.display = show ? '' : 'none';
    if (show) ed.value = JSON.stringify(clip, null, 2);
  };
  $('btnClipApply').onclick = () => {
    try { if (applyClip(JSON.parse($('clipEditor').value))) clipInfo('已应用 · ' + $('clipInfo').textContent); }
    catch (e) { clipInfo('JSON 解析失败：' + e.message); }
  };
  $('btnClipReset').onclick = () => { applyClip(A.defaultClip()); clipInfo('已恢复默认 · ' + $('clipInfo').textContent); };
  $('btnViseme').onclick = () => {
    try {
      applyClip(A.visemeToClip(A.DEMO_VISEME));
      clipInfo('音素口型轨已应用 · ' + $('clipInfo').textContent);
    } catch (e) { clipInfo('音素轨转换失败：' + e.message); }
  };
  $('btnVisemeImport').onclick = () => $('visemeFile').click();
  $('visemeFile').onchange = e => {
    const f = e.target.files && e.target.files[0];
    if (!f) return;
    const rd = new FileReader();
    rd.onload = () => {
      try {
        const tl = JSON.parse(rd.result);
        const errs = A.validateViseme(tl);
        if (errs.length) { clipInfo('音素轨校验失败：' + errs.join('; ')); return; }
        applyClip(A.visemeToClip(tl));
        clipInfo('音素轨已转换并应用 · ' + $('clipInfo').textContent);
      } catch (err) { clipInfo('音素轨导入失败：' + err.message); }
    };
    rd.readAsText(f);
    e.target.value = '';
  };
  $('btnClipImport').onclick = () => $('clipFile').click();
  $('clipFile').onchange = e => {
    const f = e.target.files[0]; if (!f) return;
    const rd = new FileReader();
    rd.onload = () => { try { applyClip(JSON.parse(rd.result)); } catch (err) { clipInfo('导入失败：' + err.message); } };
    rd.readAsText(f); e.target.value = '';
  };

  // ---------- 本机存档（localStorage，纯前端、零网络） ----------
  const DRAFT_KEY = 'aas-draft-v1';
  function draftMsg(text, bad) {
    $('draftMsg').innerHTML = `<span style="color:${bad ? '#a8641b' : 'var(--ok)'}">${text}</span>`;
  }
  function draftSnapshot() {
    return {version: 1, ch, provider: $('suggestProvider').value,
      weight: $('suggestWeight').value, suggestOn};
  }
  $('btnSaveDraft').onclick = () => {
    try {
      localStorage.setItem(DRAFT_KEY, JSON.stringify(draftSnapshot()));
      draftMsg(`已保存 char-${ch.seed} 到本机`);
    } catch (e) { draftMsg('本机存储不可用：' + e.message, true); }
  };
  $('btnLoadDraft').onclick = () => {
    let d = null;
    try { d = JSON.parse(localStorage.getItem(DRAFT_KEY) || 'null'); }
    catch (e) { draftMsg('存档读取失败：' + e.message, true); return; }
    if (!d || d.version !== 1 || !d.ch) { draftMsg('本机暂无有效存档', true); return; }
    const errs = A.validate(reg, d.ch);
    if (errs.length) { draftMsg('存档校验未通过：' + errs.join('; '), true); return; }
    undo.push(JSON.stringify(ch)); redo = [];
    ch = d.ch;
    $('seed').value = ch.seed;
    $('suggestProvider').value = ['rule', 'diffusion', 'hybrid'].includes(d.provider) ? d.provider : 'rule';
    $('suggestWeight').value = ['0.8', '0.5', '0.2'].includes(String(d.weight)) ? String(d.weight) : '0.8';
    $('suggestWeight').disabled = $('suggestProvider').value !== 'hybrid';
    suggestOn = d.suggestOn !== false;
    $('btnSuggestToggle').textContent = '建议位：' + (suggestOn ? '开' : '关');
    suggestKey = '';
    if (mode === 'paint') enterPaint(); else syncAll();
    draftMsg(`已恢复 char-${ch.seed}`);
  };
  $('btnClearDraft').onclick = () => {
    try { localStorage.removeItem(DRAFT_KEY); draftMsg('本机存档已清除'); }
    catch (e) { draftMsg('清除失败：' + e.message, true); }
  };

  // ---------- 角色复用：JSON 导入 + 零网络分享链接 ----------
  // 闭环：导出角色 JSON → 导入还原；生成 hash 链接 → 新页面打开还原。
  // 两者共用同一个校验闸门，不合法/资产库不兼容一律不覆盖当前状态。
  function shareMsg(text, bad) {
    $('shareMsg').innerHTML = `<span style="color:${bad ? '#a8641b' : 'var(--ok)'}">${text}</span>`;
  }
  function applyCharacter(obj, label) {
    const errs = A.validate(reg, obj);
    if (errs.length) throw new Error(errs.join('; '));
    undo.push(JSON.stringify(ch)); redo = [];
    ch = obj;
    $('seed').value = ch.seed;
    suggestKey = '';
    if (mode === 'paint') enterPaint(); else syncAll();
    shareMsg(`已${label} char-${ch.seed}`, false);
  }
  function encodeShare(obj) {
    const bytes = new TextEncoder().encode(JSON.stringify(obj));
    let bin = '';
    for (const b of bytes) bin += String.fromCharCode(b);
    return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }
  function decodeShare(s) {
    const bin = atob(s.replace(/-/g, '+').replace(/_/g, '/'));
    return JSON.parse(new TextDecoder().decode(Uint8Array.from(bin, c => c.charCodeAt(0))));
  }
  function shareHash() {
    const m = /(?:^#|&)c=([A-Za-z0-9\-_]+)/.exec(location.hash || '');
    return m ? m[1] : null;
  }
  function currentShareUrl() {
    return location.href.split('#')[0] + '#c=' + encodeShare(ch);
  }
  $('btnCharImport').onclick = () => $('charFile').click();
  $('charFile').onchange = e => {
    const f = e.target.files[0];
    if (!f) return;
    const rd = new FileReader();
    rd.onload = () => {
      try { applyCharacter(JSON.parse(rd.result), '导入'); }
      catch (err) { shareMsg('导入被拒绝：' + err.message, true); }
    };
    rd.onerror = () => shareMsg('读取失败', true);
    rd.readAsText(f);
    e.target.value = '';
  };
  $('btnShareLink').onclick = () => {
    try {
      const u = currentShareUrl();
      location.hash = 'c=' + encodeShare(ch);
      $('shareUrl').value = u;
      $('shareUrl').select();
      shareMsg('链接已生成（仅改 URL hash，零请求）；可直接复制或新标签打开', false);
    } catch (err) { shareMsg('生成失败：' + err.message, true); }
  };
  $('btnShareClear').onclick = () => {
    try {
      history.replaceState(null, '', location.pathname + location.search);
    } catch (err) { location.hash = ''; }   // file:// 下 replaceState 可能被拒，降级不产生请求
    $('shareUrl').value = '';
    shareMsg('分享链接已清除', false);
  };

  // ---------- 变体探索：确定性候选板（与 Python CLI variants 同构） ----------
  const vCanvas = $('variantCanvas'), vctx = vCanvas.getContext('2d');
  let variantState = null;   // {base, n, meta, stale}
  function variantMsg(text, bad) {
    $('variantMsg').innerHTML = `<span style="color:${bad ? '#a8641b' : 'var(--ok)'}">${text}</span>`;
  }
  function markVariantsStale() {
    if (variantState && !variantState.stale) {
      variantState.stale = true;
      variantMsg(`角色已变更；当前板基于 char-${variantState.base}，请重新生成`, true);
    }
  }
  function buildVariants() {
    const n = +$('variantCount').value, base = ch.seed;
    const meta = A.contactSheetMeta(base, n);
    vCanvas.width = meta.width; vCanvas.height = meta.height;
    const cellCanvas = document.createElement('canvas');
    cellCanvas.width = cellCanvas.height = meta.cell;
    const cc = cellCanvas.getContext('2d');
    const combos = new Set();
    for (const c of meta.cells) {
      const cand = A.generate(reg, c.seed);
      combos.add(JSON.stringify(cand.parts));
      paintCharacter(cc, cand, meta.cell);          // 矢量重绘缩略图，不做位图放大
      vctx.drawImage(cellCanvas, c.x, c.y);
      vctx.strokeStyle = '#e6e8f0'; vctx.lineWidth = 1;
      vctx.strokeRect(c.x + 0.5, c.y + 0.5, c.w - 1, c.h - 1);
    }
    variantState = {base, n, meta, stale: false};
    variantMsg(`${n} 个候选 · 基于 char-${base} · 部件组合唯一 ${combos.size}/${n} · 点击格子采纳`, false);
  }
  $('btnVariants').onclick = buildVariants;
  $('btnVariantsSheet').onclick = () => {
    if (!variantState) { variantMsg('请先生成变体板', true); return; }
    vCanvas.toBlob(b => download(`variants_${variantState.base}_${variantState.n}.png`, b));
  };
  vCanvas.onclick = e => {
    if (!variantState) return;
    const r = vCanvas.getBoundingClientRect();
    const x = (e.clientX - r.left) * vCanvas.width / r.width;
    const y = (e.clientY - r.top) * vCanvas.height / r.height;
    const m = variantState.meta;
    const col = Math.floor(x / m.cell), row = Math.floor(y / m.cell);
    if (col < 0 || col >= m.cols || row < 0 || row >= m.rows) return;
    const idx = row * m.cols + col;
    if (idx >= m.n) return;
    try { applyCharacter(A.generate(reg, m.cells[idx].seed), '采纳变体'); }
    catch (err) { variantMsg('采纳被拒绝：' + err.message, true); }
  };

  // ---------- 操作 ----------
  $('btnRandom').onclick = () => push(A.generate(reg, Math.floor(Math.random() * 100000)));
  $('btnSeed').onclick = () => push(A.generate(reg, +$('seed').value || 0));
  $('btnUndo').onclick = () => { if (!undo.length) return; redo.push(JSON.stringify(ch)); ch = JSON.parse(undo.pop()); syncAll(); };
  $('btnRedo').onclick = () => { if (!redo.length) return; undo.push(JSON.stringify(ch)); ch = JSON.parse(redo.pop()); syncAll(); };
  $('btnRes').onclick = () => setCanvasSize(CANVAS === 512 ? 1024 : 512);
  $('btnReg').onclick = () => {
    const packs = window.AAS_PACKS || [];
    loadedPacks = loadedPacks.length ? [] : packs.slice();
    rebuildRegistry();
  };
  $('btnPackUpload').onclick = () => $('packFile').click();
  $('btnPackClear').onclick = () => { loadedPacks = []; rebuildRegistry(); packMsg('已清空自定义包', false); };
  $('packFile').onchange = e => {
    const files = [...e.target.files];
    if (!files.length) return;
    let ok = 0, bad = [];
    const tasks = files.map(f => new Promise(res => {
      const rd = new FileReader();
      rd.onload = () => {
        try {
          const pk = JSON.parse(rd.result);
          const errs = A.validatePack(pk, A.baseRegistry(reg));
          if (errs.length) { bad.push(`${f.name}: ${errs.join('; ')}`); return res(); }
          if (loadedPacks.some(p => p.id === pk.id)) { bad.push(`${f.name}: 包 ${pk.id} 已载入`); return res(); }
          loadedPacks.push(pk); ok++;
        } catch (err) { bad.push(`${f.name}: ${err.message}`); }
        res();
      };
      rd.onerror = () => { bad.push(`${f.name}: 读取失败`); res(); };
      rd.readAsText(f);
    }));
    Promise.all(tasks).then(() => {
      if (ok) rebuildRegistry();
      packMsg(`载入 ${ok} 个包${bad.length ? '；拒绝 ' + bad.length + ' 个：' + bad.join(' | ') : ''}`, !!bad.length);
    });
    e.target.value = '';
  };

  // ---------- 导出 ----------
  function download(name, content, mime) {
    const blob = content instanceof Blob ? content : new Blob([content], {type: mime || 'text/plain;charset=utf-8'});
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }
  $('expPng').onclick = () => canvas.toBlob(b => download(ch.id + '.png', b));
  $('expSvg').onclick = () => download(ch.id + '.svg', A.renderSVG(reg, ch), 'image/svg+xml');
  $('expJson').onclick = () => download(ch.id + '.json', JSON.stringify(ch, null, 2), 'application/json');
  $('expBom').onclick = () => {
    const rows = [['条目ID', '名称', '版本', '来源URL', '代码许可SPDX', '权重许可', '数据许可', '商用是否允许', '审查人', '审查日期']];
    rows.push(['REG', reg.name, reg.version, 'assets/registry.json', reg.licenseSpdx,
      '不适用（无神经网络权重）', '原创图元，无训练数据', '是', '自动生成',
      new Date().toISOString().slice(0, 10)]);
    A.flatLayers(reg, ch.parts, ch.expression).forEach((m, i) => {
      if (rows.some(r => r[1] === m.part)) return;
      const p = A.partById(reg, m.part), u = p && p._usage || {};
      rows.push([`PART-${i}`, m.partLabel, reg.version,
        `assets/registry.json#${m.slot}/${m.part}`, p && p.licenseSpdx || m.license,
        '不适用', `图元原创；包 ${p && p._pack || 'base'}`,
        u.commercial === false ? '否（发布阻断）' : '是', '自动生成',
        new Date().toISOString().slice(0, 10)]);
    });
    download(ch.id + '_license_bom.csv', '\ufeff' + rows.map(r => r.join(',')).join('\n'), 'text/csv;charset=utf-8');
  };

  // 端侧 APNG：逐帧矢量重绘 → Worker 压缩/chunk 组装 → 下载（无网络请求）
  function paintCharacterSized(c, state, n) {
    const s = n / 512;
    c.save(); c.setTransform(1, 0, 0, 1, 0, 0);
    c.fillStyle = '#ffffff'; c.fillRect(0, 0, n, n);
    c.scale(s, s);
    for (const m of A.flatLayers(reg, state.parts, state.expression))
      for (const sh of m.shapes)
        A.drawShape(c, A.applyMorph(sh, state.expression), state.colors, false);
    c.restore();
  }
  function animMsg(text) { $('animMsg').textContent = text; }
  async function exportAnimationStream(fmt, n) {
    // 流式：逐帧渲染 → 逐帧送入 Worker 压缩 → finish 组装
    const fps = Math.max(1, +clip.fps || 24), count = A.frameCount(clip);
    const tmp = document.createElement('canvas'); tmp.width = tmp.height = n;
    const c = tmp.getContext('2d', {willReadFrequently: true});
    await workerCall({cmd: 'animBegin', format: fmt, w: n, h: n,
      fps, frameCount: count, loop: 0, dither: $('animDither').checked});
    for (let i = 0; i < count; i++) {
      paintCharacterSized(c, {...ch, expression: A.sample(clip, i / fps, ch.expression)}, n);
      const pixels = c.getImageData(0, 0, n, n).data;
      const d = await workerCall({cmd: 'animFrame', index: i, w: n, h: n, pixels},
        [pixels.buffer]);
      if ((i + 1) % 8 === 0 || i === count - 1)
        animMsg(`压缩中 ${d.done}/${d.total} 帧`);
    }
    return workerCall({cmd: 'animFinish'});
  }
  async function exportAnimationFallback(fmt, n) {
    // Worker 不可用时主线程一次性编码（自动回退到 512px 以控制内存）
    const size = Math.min(n, 512), fps = Math.max(1, +clip.fps || 24);
    const frames = [], tmp = document.createElement('canvas');
    tmp.width = tmp.height = size;
    const c = tmp.getContext('2d', {willReadFrequently: true});
    for (let i = 0; i < A.frameCount(clip); i++) {
      paintCharacterSized(c, {...ch, expression: A.sample(clip, i / fps, ch.expression)}, size);
      frames.push({width: size, height: size,
        data: new Uint8ClampedArray(c.getImageData(0, 0, size, size).data)});
    }
    const mode = $('animPalette').value;
    let bytes;
    if (fmt === 'gif' && mode === 'delta')
      bytes = A.encodeGIFDelta(frames, {fps, loop: 0,
        dither: $('animDither').checked}).bytes;
    else if (fmt === 'gif') bytes = A.encodeGIF(frames, {fps, loop: 0, paletteMode: mode,
      dither: $('animDither').checked && mode !== 'delta'});
    else bytes = await A.encodeAPNG(frames, {fps, loop: 0});
    return {bytes, actualSize: size,
      validation: fmt === 'gif' ? A.validateGIF(bytes) : A.validateAPNG(bytes),
      summary: fmt === 'gif' ? A.gifSummary(bytes) : A.apngSummary(bytes)};
  }
  $('expAnim').onclick = async () => {
    if (apngBusy) return;
    apngBusy = true;
    const btn = $('expAnim'), fmt = $('animFmt').value, n = +$('animSize').value;
    const mode = $('animPalette').value, dither = $('animDither').checked;
    // 四种 GIF 模式全部有流式会话：332/gif，帧差分 gifdelta，
    // 中位切割/八叉树 gifmedian/gifoctree（压缩帧缓存 + 最后两遍解压）。
    // 误差扩散作用于全局色表模式：332 走 gifdither，median/octree 由 animBegin 带 dither 开关；
    // 帧差分模式的抖动只在变化矩形内、变化像素上做，透明语义与局部色表项数不变。
    const streamFmt = fmt === 'gif'
      ? (dither && mode === '332' ? 'gifdither'
        : ({delta: 'gifdelta', median: 'gifmedian', octree: 'gifoctree'}[mode] || 'gif'))
      : fmt;
    const size = n;
    btn.disabled = true;
    const cb = $('animDither');
    cb.title = mode === 'delta'
      ? '帧差分模式：只在变化矩形内、变化像素上做误差扩散，透明语义与局部色表项数不变'
      : '全局色表模式：Floyd–Steinberg 误差扩散，区域色偏改善但体积与噪声上升';
    // 降级路径走主线程一次性编码，进度与成功提示都不能沿用「流式 / Worker」措辞
    const useFallback = !(workerOK && worker);
    animMsg(useFallback ? '主线程降级：一次性编码（自动回退 512px）…'
      : (streamFmt === 'apngdelta' ? 'APNG 局部帧：只压缩变化矩形…'
        : (streamFmt === 'gifdelta' ? '流式帧差分：画布状态在 Worker 内…'
          : (streamFmt === 'gifmedian' || streamFmt === 'gifoctree' || streamFmt === 'gifdither'
            ? '流式全局色表：压缩帧缓存 + 两遍解压…' : '准备中…'))));
    try {
      // Worker 不可用时降级主线程一次性编码（自动回退 512px）
      const r = useFallback
        ? await exportAnimationFallback(fmt, size)
        : await exportAnimationStream(streamFmt, size);
      if (r.validation && r.validation.length)
        throw new Error('结构自检失败: ' + r.validation.join('; '));
      download(ch.id + '_' + clip.id + (fmt === 'gif' ? '.gif' : '.png'),
        new Blob([r.bytes], {type: fmt === 'gif' ? 'image/gif' : 'image/apng+png'}));
      const tag = useFallback
        ? (fmt === 'gif'
          ? ({delta: '帧差分（一次性）', median: '中位切割（一次性）',
              octree: '八叉树（一次性）', '332': '固定色板'}[mode] || '一次性编码')
            + ' · 主线程编码'
          : 'APNG 全帧 · 主线程编码')
        : ({gifdelta: '流式帧差分', gifmedian: '流式全局色表', gifoctree: '流式八叉树',
            gifdither: '流式抖动', gif: '固定色板', apng: '', apngdelta: '局部帧'}[streamFmt] || '');
      const label = {apng: 'APNG', apngdelta: 'APNG', gif: 'GIF'}[fmt] || fmt.toUpperCase();
      const dt = dither && fmt === 'gif' ? ' · 误差扩散' : '';
      // 降级路径会回退 512px；提示必须用实际导出尺寸，不能沿用选择值
      const outSize = r.actualSize || size;
      const downgrade = outSize !== size ? ' · 降级回退' : '';
      animMsg(`${label} ${r.summary.frames} 帧 · ${(r.bytes.length / 1024).toFixed(0)}KB · ${outSize}px${tag ? ' · ' + tag : ''}${dt}${downgrade}${r.cacheBytes ? ' · 缓存 ' + (r.cacheBytes / 1024).toFixed(0) + 'KB' : ''}`);
    } catch (e) {
      animMsg('导出失败：' + e.message);
      console.error('动画导出失败', e);
    } finally {
      apngBusy = false; btn.disabled = false; render();
    }
  };

  // ping 响应：标记 worker 可用
  if (window.AAS_WORKER_BUNDLE) {
    const _pending = pending;
    // 覆写 onmessage 以处理 ping
    initWorker();
    const prev = worker && worker.onmessage;
    if (worker) worker.onmessage = e => { pingResolve(e.data); if (prev) prev(e); };
  }

  $('seed').value = ch.seed;
  buildPoseChips();
  applyClip(A.defaultClip());
  syncAll();
  // 分享链接还原（hash 不触发资源加载，仍为零网络请求）
  try {
    const h = shareHash();
    if (h) applyCharacter(decodeShare(h), '从分享链接还原');
  } catch (err) { shareMsg('分享链接无效：' + err.message, true); }
})();
