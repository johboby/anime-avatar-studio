#!/usr/bin/env python3
"""生成 web/worker_bundle.js：把引擎与资产内联为可被 Blob Worker 加载的源码字符串。

为什么不用 fetch / importScripts：工作台要求 file:// 双击即用，
fetch 在 file:// 下被禁，独立 Worker 脚本常因 null origin 被拒；
Blob URL Worker 在 null origin 下可用，且不需要任何网络请求。
"""
from __future__ import annotations

import json
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"

WORKER_LOGIC = r"""
/* --- worker 消息处理：重计算全部离主线程，DOM 与 UI 留在主线程 --- */
const CACHE = new Map();   // analysisId -> {analysis, index}
let NEXT_ID = 1;
// 流式动画导出会话：逐帧压缩，主线程一次只持有一帧，Worker 只留压缩后的 chunk
let ANIM = null;

self.onmessage = async function (e) {
  const d = e.data;
  try {
    const A = globalThis.AAS;
    const reg = globalThis.AAS_REGISTRY;
    if (d.cmd === 'analyze') {
      const a = A.analyze(reg, d.ch,
        {width: d.w, height: d.h, data: new Uint8ClampedArray(d.pixels)}, d.minArea);
      const idx = A.buildRegionIndex(a);
      a.index = idx;
      const aid = 'a' + (NEXT_ID++);
      CACHE.set(aid, {a, idx});   // 缓存原件供后续 suggest/paint/bench 复用
      // 转移副本：Transferable 会 neuter 原 buffer，故不能直接转移缓存里的 TypedArray
      const lineOut = a.line.slice(), labelsOut = a.labels.slice();
      const offOut = idx.offsets.slice(), indOut = idx.indices.slice();
      self.postMessage({
        id: d.id, ok: true, analysisId: aid, count: a.count, palette: a.palette,
        regions: a.regions, minArea: a.minArea, w: a.w, h: a.h,
        noiseRegions: a.noiseRegions, line: lineOut, labels: labelsOut,
        index: {offsets: offOut, indices: indOut,
                count: idx.count, pixels: idx.pixels},
      }, [lineOut.buffer, labelsOut.buffer, offOut.buffer, indOut.buffer]);
    } else if (d.cmd === 'suggest') {
      const {a} = CACHE.get(d.analysisId) || {};
      if (!a) throw new Error('分析缓存已失效');
      const list = A.suggest(a, d.strokes || [], d.k == null ? 5 : d.k,
        d.provider || 'rule', d.weights);
      const applied = A.applySuggestions(a, d.strokes || [], list);
      self.postMessage({id: d.id, ok: true, suggestions: list,
        strokes: applied.strokes, errors: applied.errors});
    } else if (d.cmd === 'paint') {
      const {a, idx} = CACHE.get(d.analysisId) || {};
      if (!a) throw new Error('分析缓存已失效');
      const data = A.initPaintData(a, idx);
      for (const [rid, c] of Object.entries(d.regionColors || {}))
        A.paintRegion(data, idx, +rid, A.hexRgb(c));
      self.postMessage({id: d.id, ok: true, paintData: data}, [data.buffer]);
    } else if (d.cmd === 'pose') {
      const out = A.blendPresets(d.from || {}, d.preset, d.t, d.interp);
      self.postMessage({id: d.id, ok: true, expression: out});
    } else if (d.cmd === 'apng') {
      // 帧数据已由主线程渲染好，这里只做压缩与 chunk 组装（最重的 CPU 部分）
      const bytes = await A.encodeAPNG(d.frames, {fps: d.fps, loop: d.loop});
      self.postMessage({id: d.id, ok: true, bytes: bytes}, [bytes.buffer]);
    } else if (d.cmd === 'gif') {
      // GIF89a：3-3-2 量化 + LZW，全部在 Worker 内完成
      const bytes = A.encodeGIF(d.frames, {fps: d.fps, loop: d.loop});
      self.postMessage({id: d.id, ok: true, bytes: bytes,
        validation: A.validateGIF(bytes), summary: A.gifSummary(bytes)}, [bytes.buffer]);
    } else if (d.cmd === 'animBegin') {
      // 内存上限从 O(帧数×画布) 降为 O(单帧 + 压缩结果)，据此解锁 1024px 导出
      const fmt = ['gif', 'gifdelta', 'gifmedian', 'gifoctree', 'gifdither',
        'apng', 'apngdelta'].includes(d.format) ? d.format : 'apng';
      const head = [], fps = Math.max(1, Math.round(d.fps || 24)), n = d.frameCount;
      let deltaS = null, globalS = null, apngS = null;
      if (fmt === 'apngdelta') {
        apngS = A.createAPNGDeltaSession({w: d.w, h: d.h, fps,
          frameCount: n, loop: d.loop || 0});
        // chunk 容器在 apngS.chunks 内，head 留空，finish 时统一组装
      } else if (fmt === 'gifdelta') {
        deltaS = A.createGIFDeltaSession({w: d.w, h: d.h, fps,
          loop: d.loop || 0, dither: !!d.dither});
        head.push(...deltaS.chunks);
      } else if (['gifmedian', 'gifoctree', 'gifdither'].includes(fmt)) {
        globalS = A.createGIFGlobalSession({
          mode: fmt === 'gifoctree' ? 'octree' : (fmt === 'gifdither' ? '332' : 'median'),
          dither: !!d.dither || fmt === 'gifdither',
          w: d.w, h: d.h, fps, loop: d.loop || 0,
        });
        // 头与全局色表在 finish 时才能确定，head 留空
      } else if (fmt === 'apng') {
        const ihdr = new Uint8Array(13);
        A.writeU32(ihdr, 0, d.w); A.writeU32(ihdr, 4, d.h);
        ihdr[8] = 8; ihdr[9] = 6;
        const actl = new Uint8Array(8);
        A.writeU32(actl, 0, n); A.writeU32(actl, 4, d.loop || 0);
        head.push(new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]),
          A.pngChunk('IHDR', ihdr), A.pngChunk('acTL', actl));
      } else {
        head.push(new Uint8Array([71, 73, 70, 56, 57, 97]),
          A.u16le(d.w), A.u16le(d.h), new Uint8Array([0xF7, 0, 0]), A.GIF_PALETTE,
          new Uint8Array([0x21, 0xFF, 0x0B]),
          new Uint8Array([78, 69, 84, 83, 67, 65, 80, 69, 50, 46, 48]),
          new Uint8Array([0x03, 0x01]), A.u16le(d.loop || 0), new Uint8Array([0x00]));
      }
      ANIM = {fmt, fps, n, w: d.w, h: d.h, loop: d.loop || 0,
        seq: 0, chunks: head, got: 0, deltaS, globalS, apngS};
      self.postMessage({id: d.id, ok: true, format: fmt, frameCount: n});
    } else if (d.cmd === 'animFrame') {
      if (!ANIM) throw new Error('动画会话未开始');
      const S = ANIM, rgba = new Uint8ClampedArray(d.pixels);
      let compressedBytes = 0;
      if (S.apngS) {
        const r = await A.apngDeltaFrame(S.apngS, rgba);
        compressedBytes = r.compressedBytes;
      } else if (S.fmt === 'apng') {
        const comp = await A.deflateZlib(A.pngRaw(rgba, d.w, d.h));
        compressedBytes = comp.length;
        S.chunks.push(A.fcTL(S.seq++, d.w, d.h, 1, S.fps));
        if (d.index === 0) S.chunks.push(A.pngChunk('IDAT', comp));
        else {
          const fd = new Uint8Array(4 + comp.length);
          A.writeU32(fd, 0, S.seq++);
          fd.set(comp, 4);
          S.chunks.push(A.pngChunk('fdAT', fd));
        }
      } else if (S.fmt === 'gifdelta') {
        const r = A.gifDeltaFrame(S.deltaS, rgba, d.index);
        compressedBytes = r.compressedBytes;
        S.chunks.push(...r.chunks);   // 画布状态留在 Worker 的 session 内
      } else if (S.globalS) {
        // 只缓存无损压缩帧 + 增量颜色统计，不保留 RGBA
        compressedBytes = await A.gifGlobalFrame(S.globalS, rgba);
      } else {
        const delay = Math.max(2, Math.round(100 / S.fps));
        S.chunks.push(new Uint8Array([0x21, 0xF9, 0x04, 0x04]), A.u16le(delay), new Uint8Array([0x00, 0x00]));
        S.chunks.push(new Uint8Array([0x2C]), A.u16le(0), A.u16le(0), A.u16le(d.w), A.u16le(d.h), new Uint8Array([0x00]));
        const lzw = A.lzwEncode(A.gifQuantize(rgba, d.w, d.h), 8);
        compressedBytes = lzw.length;
        S.chunks.push(new Uint8Array([8]), ...A.gifSubBlocks(lzw));
      }
      S.got++;
      self.postMessage({id: d.id, ok: true, index: d.index, compressedBytes,
        done: S.got, total: S.n});
    } else if (d.cmd === 'animFinish') {
      if (!ANIM) throw new Error('动画会话未开始');
      const S = ANIM;
      if (S.got !== S.n) throw new Error(`帧数不完整: ${S.got}/${S.n}`);
      let bytes;
      if (S.apngS) {
        const g = A.finishAPNGDelta(S.apngS);
        bytes = g.bytes;
        ANIM = null;
        self.postMessage({id: d.id, ok: true, bytes,
          validation: A.validateAPNG(bytes), summary: A.apngSummary(bytes),
          rects: g.rects, compressedBytes: g.compressedBytes}, [bytes.buffer]);
        return;
      }
      if (S.globalS) {
        const g = await A.finishGIFGlobal(S.globalS);   // 两遍解压，产出完整 GIF
        bytes = g.bytes;
        ANIM = null;
        self.postMessage({id: d.id, ok: true, bytes,
          validation: A.validateGIF(bytes), summary: A.gifSummary(bytes),
          boxes: g.boxes, cacheBytes: g.cacheBytes}, [bytes.buffer]);
        return;
      }
      S.chunks.push(S.fmt === 'apng' ? A.pngChunk('IEND', new Uint8Array(0))
        : new Uint8Array([0x3B]));
      bytes = A.concatChunks(S.chunks);
      const result = {id: d.id, ok: true, bytes,
        validation: S.fmt === 'apng' ? A.validateAPNG(bytes) : A.validateGIF(bytes),
        summary: S.fmt === 'apng' ? A.apngSummary(bytes) : A.gifSummary(bytes),
        diffRects: S.deltaS ? S.deltaS.diffRects : null,
        lctColors: S.deltaS ? S.deltaS.lctColors : null};
      ANIM = null;
      self.postMessage(result, [bytes.buffer]);
    } else if (d.cmd === 'bench') {
      // 微基准：在 Worker 内测量各阶段耗时，避免主线程 UI 抖动干扰
      const {a, idx} = CACHE.get(d.analysisId) || {};
      if (!a) throw new Error('分析缓存已失效');
      const t0 = performance.now();
      const s = A.suggest(a, d.strokes || [], 5, 'rule');
      const t1 = performance.now();
      const data = A.initPaintData(a, idx);
      for (const t of s) A.paintRegion(data, idx, t.regionId, A.hexRgb(t.color));
      const t2 = performance.now();
      self.postMessage({id: d.id, ok: true, suggestMs: +(t1 - t0).toFixed(3),
        paintMs: +(t2 - t1).toFixed(3), indexPixels: idx.pixels, regionCount: a.count});
    } else if (d.cmd === 'ping') {
      self.postMessage({id: d.id, ok: true, pong: true, engine: !!A, registry: !!reg});
    } else {
      self.postMessage({id: d.id, ok: false, error: '未知命令 ' + d.cmd});
    }
  } catch (err) {
    self.postMessage({id: d.id, ok: false, error: String(err && err.stack || err)});
  }
};
"""


def main():
    parts = [
        (WEB / "registry.js").read_text(encoding="utf-8"),
        (WEB / "engine.js").read_text(encoding="utf-8"),
        WORKER_LOGIC,
    ]
    code = "\n".join(parts)
    out = WEB / "worker_bundle.js"
    out.write_text("/* 自动生成，勿手改。由 tools/build_worker.py 生成 */\n"
                   + "window.AAS_WORKER_BUNDLE = " + json.dumps(code, ensure_ascii=False) + ";\n",
                   encoding="utf-8")
    print(f"已生成 {out}（{out.stat().st_size} 字节，引擎 + 资产 + worker 逻辑）")


if __name__ == "__main__":
    main()
