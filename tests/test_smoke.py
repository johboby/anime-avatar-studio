"""冒烟测试：覆盖生成确定性、兼容规则、导出、上色、撤销栈与参数快照。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from core import animation, character, colorize as cz, exporter, packs, pose
from core import registry as regmod, render_png, render_svg, shapes, suggest
from core import regions, registry as regmod, render_png, render_svg

REG = regmod.load_registry()


class TestGenerate(unittest.TestCase):
    def test_seed_deterministic(self):
        a = character.generate(REG, 7)
        b = character.generate(REG, 7)
        self.assertEqual(a, b)
        self.assertNotEqual(a["parameterSnapshot"], character.generate(REG, 8)["parameterSnapshot"])

    def test_validate_pass(self):
        ch = character.generate(REG, 42)
        self.assertEqual(character.validate(REG, ch), [])

    def test_snapshot_tamper_detected(self):
        ch = character.generate(REG, 42)
        ch["colors"]["hair"] = "#000000"
        self.assertIn("参数快照不一致（角色被外部改写）", character.validate(REG, ch))

    def test_compatibility_rule_enforced(self):
        reg = json.loads(json.dumps(REG))
        # 人为构造冲突组合，验证规则判定
        self.assertIn("R1", regmod.violated_rules(reg, {"front_hair": "fh_ahoge", "accessory": "ac_hairpin"}))
        self.assertNotIn("R1", regmod.violated_rules(reg, {"front_hair": "fh_bangs", "accessory": "ac_hairpin"}))

    def test_all_generated_combos_legal(self):
        for seed in range(100):
            ch = character.generate(REG, seed)
            self.assertEqual(regmod.violated_rules(REG, ch["parts"]), [], f"seed={seed}")

    def test_expression_changes_snapshot(self):
        ch = character.generate(REG, 42)
        ch2 = character.with_expression(ch, blink=1.0, smile=0.9)
        self.assertNotEqual(ch["parameterSnapshot"], ch2["parameterSnapshot"])
        self.assertEqual(character.validate(REG, ch2), [])


class TestRender(unittest.TestCase):
    def test_svg_parseable_and_layered(self):
        ch = character.generate(REG, 42)
        root = ET.fromstring(render_svg.render_svg(REG, ch))
        groups = [e for e in root.iter() if e.tag.endswith("}g") or e.tag == "g"]
        self.assertGreater(len(groups), 5)
        self.assertTrue(all("data-part" in g.attrib for g in groups))

    def test_png_size(self):
        ch = character.generate(REG, 42)
        img = render_png.composite(render_png.render_layers(REG, ch))
        self.assertEqual(img.size, (512, 512))
        self.assertEqual(img.mode, "RGB")

    def test_blink_geometry_changes(self):
        from core.shapes import apply_morph, shape_bounds
        ch = character.generate(REG, 42)
        part = regmod.part_by_id(REG, ch["parts"]["eyes"])
        s = part["layers"][0]["shapes"][0]
        b0 = shape_bounds(apply_morph(s, ch["expression"]))
        b1 = shape_bounds(apply_morph(s, {**ch["expression"], "blink": 1.0}))
        self.assertLess(b1[3] - b1[1], b0[3] - b0[1])


class TestColorize(unittest.TestCase):
    def test_flood_fill_palette_and_stats(self):
        ch = character.generate(REG, 42)
        comp = render_png.composite(render_png.render_layers(REG, ch))
        la = cz.extract_lineart(comp)
        labels, n = cz.flood_regions(la)
        self.assertGreater(n, 3)
        palette = sorted(set(v.lower() for v in ch["colors"].values()))
        strokes = [{"x": 256, "y": 210, "color": palette[0]},
                   {"x": 256, "y": 210, "color": "#123456"}]
        img, stats = cz.colorize(la, strokes, palette, labels=labels)
        self.assertEqual(img.size, (512, 512))
        self.assertEqual(stats["out_of_bounds_pixels"], 0)
        self.assertTrue(any("色板" in r["reason"] for r in stats["rejected_strokes"]))


class TestExport(unittest.TestCase):
    def test_export_all_formats(self):
        ch = character.generate(REG, 3)
        with tempfile.TemporaryDirectory() as d:
            out = exporter.export_all(REG, ch, d)
            for key in ("png", "svg", "json", "layers", "lineart", "descriptors"):
                self.assertIn(key, out)
            self.assertTrue(Path(out["png"]).exists())
            manifest = json.loads((Path(out["layers"]) / "layers_manifest.json").read_text(encoding="utf-8"))
            orders = [m["slotOrder"] for m in manifest]
            self.assertEqual(orders, sorted(orders))
            self.assertTrue(all("license" in m for m in manifest))


class TestHistory(unittest.TestCase):
    def test_100_undo_redo(self):
        base = character.generate(REG, 1)
        hist = character.History(base)
        snap = json.dumps(hist.state, sort_keys=True)
        for i in range(100):
            hist.apply(character.with_expression(base, smile=i / 100))
        for _ in range(100):
            self.assertTrue(hist.undo())
        self.assertEqual(json.dumps(hist.state, sort_keys=True), snap)
        for _ in range(100):
            self.assertTrue(hist.redo())


class TestRegions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ch = character.generate(REG, 42)
        comp = render_png.composite(render_png.render_layers(REG, ch))
        cls.a = regions.analyze(REG, ch, comp)

    def test_snap_always_hits_fillable_region(self):
        for x, y in [(0, 0), (256, 210), (100, 100), (511, 511), (256, 470)]:
            r = regions.snap(self.a, x, y)
            self.assertIsNotNone(r)
            self.assertTrue(r["fillable"])
            self.assertIn(r["id"], [t["id"] for t in self.a["regions"]])

    def test_snap_improves_fill_rate(self):
        naive = [{"x": x, "y": y, "color": self.a["palette"][0]}
                 for x, y in [(256, 210), (256, 150), (216, 274), (256, 470), (256, 430)]]
        _, bad = cz.colorize(self.a["lineart"], naive, self.a["palette"], labels=self.a["labels"])
        _, good = cz.colorize(self.a["lineart"], regions.auto_strokes(self.a, 5),
                              self.a["palette"], labels=self.a["labels"])
        self.assertLess(good["unfilled_ratio"], bad["unfilled_ratio"] * 0.4)

    def test_auto_strokes_all_palette_legal(self):
        strokes = regions.auto_strokes(self.a)
        self.assertTrue(all(s["color"] in self.a["palette"] for s in strokes))
        _, s = cz.colorize(self.a["lineart"], strokes, self.a["palette"], labels=self.a["labels"])
        self.assertEqual(s["out_of_bounds_pixels"], 0)
        self.assertEqual(s["rejected_strokes"], [])

    def test_highlight_is_rgb(self):
        img = regions.highlight(self.a, {r["id"] for r in self.a["regions"][:3]})
        self.assertEqual(img.size, (512, 512))
        self.assertEqual(img.mode, "RGB")


class TestBOM(unittest.TestCase):
    def test_bom_has_registry_and_used_parts(self):
        import csv
        ch = character.generate(REG, 9)
        with tempfile.TemporaryDirectory() as d:
            out = exporter.export_all(REG, ch, d, ["bom"])
            with open(out["bom"], encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(rows[0]["条目ID"], "REG")
            self.assertEqual(len(rows) - 1, len(set(ch["parts"].values())))
            self.assertTrue(all(r["代码许可SPDX"] == "CC0-1.0" for r in rows))
            self.assertTrue(all(r["权重许可"].startswith("不适用") for r in rows))


class TestCrossRuntime(unittest.TestCase):
    """结构指纹是双运行时契约的基准；跨语言比对由 `node web/verify.js` 单独执行。"""

    def test_structure_fingerprint_valid(self):
        root = Path(__file__).resolve().parent.parent
        fp = json.loads((root / "eval" / "structure_py.json").read_text(encoding="utf-8"))
        self.assertEqual(fp["assetVersion"], REG["version"])
        self.assertEqual(len(fp["cases"]), 5)
        for case in fp["cases"]:
            self.assertGreater(case["layerCount"], 5)
            self.assertEqual(case["layerCount"], len(case["layers"]))
            self.assertTrue(all(l["gid"] and l["shapes"] for l in case["layers"]))
        pc = fp["paintCase"]
        self.assertEqual(pc["regionCount"], 55)
        self.assertTrue(pc["adjacency"])
        self.assertTrue(any(v for v in pc["adjacency"].values()))

    def test_engine_registry_are_in_sync(self):
        root = Path(__file__).resolve().parent.parent
        js = (root / "web" / "registry.js").read_text(encoding="utf-8")
        inline = json.loads(js[js.index("= ") + 2: js.rindex("; })")])
        self.assertEqual(inline["version"], REG["version"])
        self.assertEqual(inline["parts"], REG["parts"])
        self.assertEqual(inline["compatibility"], REG["compatibility"])


class TestAnimation(unittest.TestCase):
    def test_clip_valid(self):
        clip = animation.default_clip()
        self.assertEqual(animation.validate_clip(clip, REG), [])
        self.assertEqual(animation.frame_count(clip), 48)

    def test_ease_bounds_and_monotonic(self):
        for k in animation.EASINGS:
            vals = [animation.ease(k, i / 20) for i in range(21)]
            self.assertTrue(all(-1e-9 <= v <= 1 + 1e-9 for v in vals), k)
            if k != "step":
                self.assertEqual(vals[0], 0.0)
                self.assertAlmostEqual(vals[-1], 1.0)

    def test_sample_loop_and_tracks(self):
        clip = animation.default_clip()
        a = animation.sample(clip, 0.9)
        b = animation.sample(clip, 0.9 + clip["duration"])
        for k in a:
            self.assertAlmostEqual(a[k], b[k], places=9)
        self.assertGreater(a["blink"], 0.5)
        self.assertEqual(set(a), set(regmod.DEFAULT_EXPRESSION))

    def test_render_frames_and_gif(self):
        ch = character.generate(REG, 42)
        clip = {"schema": animation.CLIP_SCHEMA, "id": "clip_short", "fps": 24,
                "duration": 0.25, "loop": True,
                "tracks": {"blink": [{"t": 0, "v": 0, "easing": "linear"},
                                     {"t": 0.125, "v": 1, "easing": "smooth"},
                                     {"t": 0.25, "v": 0, "easing": "linear"}]}}
        with tempfile.TemporaryDirectory() as d:
            out = animation.export_animation(REG, ch, clip, d, frames=True)
            self.assertEqual(out["frames"], 6)
            self.assertTrue(Path(out["gif"]).exists())
            self.assertEqual(len(list((Path(out["framesDir"]) / ".").glob("frame_*.png"))), 6)

    def test_invalid_clip_rejected(self):
        clip = animation.default_clip()
        clip["tracks"]["blink"] = [{"t": 1.0, "v": 0}, {"t": 0.0, "v": 1}]
        self.assertTrue(animation.validate_clip(clip, REG))


class TestPacks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packs = [packs.load_pack(p) for p in sorted(
            (Path(__file__).resolve().parent.parent / "assets" / "packs").glob("*.json"))]

    def test_packs_valid(self):
        self.assertEqual(len(self.packs), 3)
        for pk in self.packs:
            self.assertEqual(packs.validate_pack(pk, REG), [], pk["id"])

    def test_merge_and_usage(self):
        ext = packs.merge(REG, self.packs)
        total = sum(len(v) for v in ext["parts"].values())
        self.assertEqual(total, 59)
        self.assertEqual(len(ext["packs"]), 3)
        s = packs.usage_summary(ext)
        self.assertEqual(s["blockers"], ["pack_outfit_atelier: 未授权商用"])
        self.assertEqual(s["commercialPacks"], ["pack_eye_studio", "pack_hair_lab"])
        # 基础库可剥离，且剥离后包内部件不再冲突
        base = packs.base_registry(ext)
        self.assertEqual(base["version"], REG["version"])
        for pk in self.packs:
            self.assertEqual(packs.validate_pack(pk, base), [])

    def test_extended_registry_generates_legal_characters(self):
        ext = packs.merge(REG, self.packs)
        for seed in range(30):
            ch = character.generate(ext, seed)
            self.assertEqual(character.validate(ext, ch), [], f"seed={seed}")
            self.assertEqual(regmod.violated_rules(ext, ch["parts"]), [])

    def test_pack_bom(self):
        ext = packs.merge(REG, self.packs)
        with tempfile.TemporaryDirectory() as d:
            p = packs.export_pack_bom(ext, d)
            text = Path(p).read_text(encoding="utf-8-sig")
            self.assertIn("PACK_OUTFIT_ATELIER", text.upper())
            self.assertIn("需取得创作者书面授权", text)


class TestExtendedContract(unittest.TestCase):
    def test_extended_inline_registry_in_sync(self):
        root = Path(__file__).resolve().parent.parent
        ext = json.loads((root / "assets" / "registry_extended.json").read_text(encoding="utf-8"))
        js = (root / "web" / "registry_extended.js").read_text(encoding="utf-8")
        inline = json.loads(js[js.index("= ") + 2: js.rindex("; })")])
        self.assertEqual(inline["version"], ext["version"])
        self.assertEqual(inline["parts"], ext["parts"])
        self.assertEqual(inline["packs"], ext["packs"])

    def test_worker_bundle_contains_engine_and_worker(self):
        root = Path(__file__).resolve().parent.parent
        js = (root / "web" / "worker_bundle.js").read_text(encoding="utf-8")
        bundle = json.loads(js[js.index("= ") + 2:].strip().rstrip(";"))
        self.assertIn("self.onmessage", bundle)
        self.assertIn("AAS_REGISTRY", bundle)
        self.assertIn("defaultClip", bundle)


class TestSuggestion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ch = character.generate(REG, 42)
        comp = render_png.composite(render_png.render_layers(REG, ch))
        cls.a = regions.analyze(REG, ch, comp)

    def test_off_provider_keeps_pipeline(self):
        self.assertEqual(suggest.suggest(self.a, [], 5, "off"), [])
        img, stats = cz.colorize(self.a["lineart"], regions.auto_strokes(self.a, 5),
                                 self.a["palette"], labels=self.a["labels"])
        self.assertEqual(stats["out_of_bounds_pixels"], 0)

    def test_rule_beats_random(self):
        for n in (0, 5, 12):
            e = suggest.evaluate(self.a, regions.auto_strokes(self.a, n), 5)
            self.assertGreater(e["improvement"], 0, f"n={n}")
            self.assertGreater(e["gainOverRandom"], 0, f"n={n}")
            self.assertEqual(e["suggestionErrors"], [])

    def test_suggestions_are_palette_legal_and_fillable(self):
        s = suggest.suggest(self.a, regions.auto_strokes(self.a, 5), 50)
        self.assertEqual(suggest.validate_suggestions(self.a, s), [])
        ids = {r["id"] for r in self.a["regions"] if r["fillable"]}
        self.assertTrue(all(t["regionId"] in ids for t in s))
        self.assertTrue(all(t["confidence"] >= 0 for t in s))

    def test_illegal_suggestion_rejected_without_changing_strokes(self):
        st = regions.auto_strokes(self.a, 5)
        bad = suggest.suggest(self.a, st, 1)
        bad[0]["color"] = "#000000"
        out, errs = suggest.apply_suggestions(self.a, st, bad)
        self.assertEqual(out, st)
        self.assertTrue(errs)

    def test_apply_is_idempotent_on_same_region(self):
        st = regions.auto_strokes(self.a, 5)
        cand = suggest.suggest(self.a, st, 3)
        out, _ = suggest.apply_suggestions(self.a, st, cand)
        self.assertEqual(len(out), len(st) + len(cand))
        out2, _ = suggest.apply_suggestions(self.a, out, cand)
        self.assertEqual(len(out2), len(out))
        _, stats = cz.colorize(self.a["lineart"], out2, self.a["palette"], labels=self.a["labels"])
        self.assertEqual(stats["rejected_strokes"], [])


class TestIncremental(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ch = character.generate(REG, 42)
        comp = render_png.composite(render_png.render_layers(REG, ch))
        cls.a = regions.analyze(REG, ch, comp)
        cls.idx = regions.pixel_index(cls.a["labels"], cls.a["count"])
        cls.strokes = regions.auto_strokes(cls.a, 12)
        cls.rc = {int(cls.a["labels"][s["y"], s["x"]]): s["color"] for s in cls.strokes}
        cls.full, _ = cz.colorize(cls.a["lineart"], cls.strokes, cls.a["palette"],
                                  labels=cls.a["labels"])

    def test_index_covers_all_fillable_pixels(self):
        self.assertEqual(self.idx["pixels"], int((self.a["labels"] >= 0).sum()))
        self.assertEqual(len(self.idx["offsets"]), self.a["count"] + 1)
        self.assertEqual(self.idx["offsets"][-1], self.idx["pixels"])
        import numpy as np
        for rid in range(self.a["count"]):
            seg = self.idx["indices"][self.idx["offsets"][rid]:self.idx["offsets"][rid + 1]]
            self.assertEqual(len(seg), int((self.a["labels"] == rid).sum()))
            self.assertTrue(all(int(self.a["labels"].ravel()[p]) == rid for p in seg))

    def test_incremental_pixel_identical(self):
        import numpy as np
        inc = regions.paint_incremental(self.idx, self.a["w"], self.a["h"], self.rc)
        self.assertTrue(np.array_equal(np.asarray(self.full.convert("RGB")), inc))

    def test_partial_coloring_matches_full(self):
        """只染部分区域也应与全量 colorize 的对应笔触结果一致。"""
        import numpy as np
        sub = self.strokes[:4]
        rc = {int(self.a["labels"][s["y"], s["x"]]): s["color"] for s in sub}
        full, _ = cz.colorize(self.a["lineart"], sub, self.a["palette"], labels=self.a["labels"])
        inc = regions.paint_incremental(self.idx, self.a["w"], self.a["h"], rc)
        self.assertTrue(np.array_equal(np.asarray(full.convert("RGB")), inc))


class TestV04Contract(unittest.TestCase):
    def test_inline_packs_in_sync(self):
        root = Path(__file__).resolve().parent.parent
        raw = [json.loads(p.read_text(encoding="utf-8"))
               for p in sorted((root / "assets" / "packs").glob("*.json"))]
        js = (root / "web" / "packs.js").read_text(encoding="utf-8")
        inline = json.loads(js[js.index("= ") + 2: js.rindex("; })")])
        self.assertEqual(inline, raw)

    def test_fingerprint_has_all_cases(self):
        root = Path(__file__).resolve().parent.parent
        fp = json.loads((root / "eval" / "structure_py.json").read_text(encoding="utf-8"))
        for k in ("cases", "paintCase", "animationCase", "pixelCase",
                  "suggestionCase", "incrementalCase", "packCase"):
            self.assertIn(k, fp)
        self.assertTrue(fp["incrementalCase"]["pixelIdentical"])
        self.assertTrue(fp["packCase"]["usageSummary"]["blockers"])

    def test_worker_bundle_carries_index(self):
        root = Path(__file__).resolve().parent.parent
        js = (root / "web" / "worker_bundle.js").read_text(encoding="utf-8")
        bundle = json.loads(js[js.index("= ") + 2:].strip().rstrip(";"))
        self.assertIn("buildRegionIndex", bundle)
        self.assertIn("offsets", bundle)

    def test_reports_carry_new_sections(self):
        root = Path(__file__).resolve().parent.parent
        for f in ("eval/report.json", "eval/report_extended.json"):
            d = json.loads((root / f).read_text(encoding="utf-8"))
            self.assertTrue(d["suggestion"]["offProviderKeepsPipeline"])
            self.assertTrue(d["incremental"]["pixelIdenticalToFullColorize"])


class TestPose(unittest.TestCase):
    def test_curve_bounds_and_stops(self):
        stops = [[0, 0], [0.3, 0.8], [0.7, 0.2], [1, 1]]
        for interp in pose.CURVE_INTERPS:
            vals = [pose.pose_curve_value(stops, i / 20, interp) for i in range(21)]
            self.assertEqual(vals[0], 0.0)
            self.assertAlmostEqual(vals[-1], 1.0)
            self.assertTrue(all(-1e-9 <= v <= 1 + 1e-9 for v in vals), interp)

    def test_blend_presets_endpoints(self):
        frm = dict(regmod.DEFAULT_EXPRESSION)
        for name in pose.POSE_PRESETS:
            self.assertEqual(pose.blend_presets(frm, name, 0.0)["blink"], frm["blink"])
            out = pose.blend_presets(frm, name, 1.0)
            self.assertAlmostEqual(out["smile"], pose.POSE_PRESETS[name]["values"]["smile"])
        self.assertEqual(set(pose.blend_presets(frm, "happy", 0.5)), set(regmod.DEFAULT_EXPRESSION))

    def test_validate_pose(self):
        self.assertEqual(pose.validate_pose("happy"), [])
        self.assertTrue(pose.validate_pose("nope"))
        self.assertTrue(pose.validate_pose(curve={"stops": [[0.8, 1], [0.1, 0]]}))
        self.assertTrue(pose.validate_pose(curve={"stops": [[0, 0], [1, 1]], "interp": "bogus"}))

    def test_pose_snapshot(self):
        ch = character.generate(REG, 42)
        s = pose.pose_snapshot(REG, ch, "happy", 0.6)
        self.assertEqual(s["schema"], "aas.pose/0.1")
        self.assertEqual(s["parameterCount"], 7)
        self.assertAlmostEqual(s["to"]["smile"] - s["from"]["smile"], s["delta"]["smile"])


class TestAPNG(unittest.TestCase):
    def test_apng_file_is_readable(self):
        from PIL import Image, ImageSequence
        p = Path(__file__).resolve().parent.parent / "eval" / "apng_verify.png"
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js 生成 APNG 校验文件")
        im = Image.open(p)
        self.assertEqual(im.format, "PNG")
        self.assertEqual(im.size, (64, 64))
        frames = [f.convert("RGBA") for f in ImageSequence.Iterator(im)]
        self.assertEqual(len(frames), 6)
        self.assertEqual(frames[0].getpixel((10, 10))[0], 0)
        self.assertEqual(frames[3].getpixel((10, 10))[0], 120)


class TestV05Contract(unittest.TestCase):
    def test_fingerprint_has_pose_case(self):
        root = Path(__file__).resolve().parent.parent
        fp = json.loads((root / "eval" / "structure_py.json").read_text(encoding="utf-8"))
        pc = fp["poseCase"]
        self.assertEqual(set(pc["presets"]), set(pose.POSE_PRESETS))
        self.assertEqual(len(pc["blends"]), len(pose.POSE_PRESETS) * 4)

    def test_performance_report_sane(self):
        root = Path(__file__).resolve().parent.parent
        p = root / "eval" / "performance.json"
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js 生成性能报告")
        d = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(d["indexPixels"], 246886)
        self.assertEqual(d["runs"], 5)
        self.assertLess(d["suggestMsP50"], 60)   # 边界种子优化后应远低于早期 183ms
        self.assertLess(d["paintMsP50"], 60)

    def test_worker_bundle_has_new_commands(self):
        root = Path(__file__).resolve().parent.parent
        js = (root / "web" / "worker_bundle.js").read_text(encoding="utf-8")
        bundle = json.loads(js[js.index("= ") + 2:].strip().rstrip(";"))
        for cmd in ("'suggest'", "'paint'", "'pose'", "'apng'", "'bench'"):
            self.assertIn(cmd, bundle)
        self.assertIn("boundarySeeds", bundle)
        self.assertIn("validateAPNG", bundle)


class TestMorphCurve(unittest.TestCase):
    def test_curve_value_monotonic_and_bounded(self):
        stops = [[0, 0], [0.3, 0.8], [0.7, 0.2], [1, 1]]
        for interp in shapes.CURVE_INTERPS:
            vals = [shapes.curve_value(stops, i / 20, interp) for i in range(21)]
            self.assertEqual(vals[0], 0.0)
            self.assertAlmostEqual(vals[-1], 1.0)
            self.assertTrue(all(-1e-9 <= v <= 1 + 1e-9 for v in vals), interp)

    def test_no_curve_keeps_legacy_behavior(self):
        sh = {"type": "ellipse", "bbox": [0, 0, 10, 10],
              "morph": {"param": "blink", "kind": "scale", "sy": [1, 0.1], "anchor": [5, 5]}}
        for v in (0, 0.5, 1):
            self.assertEqual(shapes.morph_t(sh, {"blink": v}), v)
            self.assertEqual(shapes.apply_morph(sh, {"blink": v})["bbox"],
                             [0.0, 0.0 + 4.5 * v, 10.0, 10.0 - 4.5 * v])

    def test_curve_drives_shape_nonlinear(self):
        sh = {"type": "ellipse", "bbox": [0, 0, 10, 10],
              "morph": {"param": "blink", "kind": "scale", "sy": [1, 0.1], "anchor": [5, 5],
                        "curve": {"stops": [[0, 0], [0.5, 0], [1, 1]], "interp": "smooth"}}}
        self.assertEqual(shapes.morph_t(sh, {"blink": 0.5}), 0.0)
        self.assertEqual(shapes.morph_t(sh, {"blink": 1.0}), 1.0)
        self.assertEqual(shapes.validate_morph_curve(sh), [])

    def test_signed_param_curve_normalized(self):
        sh = {"morph": {"param": "gazeX", "kind": "translate", "dx": 10,
                        "curve": {"stops": [[0, 0], [1, 1]], "interp": "linear"}}}
        self.assertEqual(shapes.morph_t(sh, {"gazeX": -1}), 0.0)
        self.assertAlmostEqual(shapes.morph_t(sh, {"gazeX": 0}), 0.5)
        self.assertEqual(shapes.morph_t(sh, {"gazeX": 1}), 1.0)

    def test_validate_morph_curve(self):
        def mk(c):
            return {"morph": {"curve": c}}
        self.assertEqual(shapes.validate_morph_curve({}), [])
        self.assertTrue(shapes.validate_morph_curve(mk({"stops": [[0, 0]]})))
        self.assertTrue(shapes.validate_morph_curve(mk({"stops": [[0.8, 0], [0.1, 1]]})))
        self.assertTrue(shapes.validate_morph_curve(mk({"stops": [[0, 0], [1, 1.5]]})))
        self.assertTrue(shapes.validate_morph_curve(mk({"stops": [[0, 0], [1, 1]], "interp": "bogus"})))

    def test_pack_gate_rejects_bad_curve(self):
        pk = {"schema": packs.PACK_SCHEMA, "id": "p", "name": "n", "version": "1",
              "creator": "c", "licenseSpdx": "CC0-1.0",
              "usage": packs.usage(True, True, True, True),
              "parts": {"eyes": [{"id": "x", "label": "X", "licenseSpdx": "CC0-1.0",
                                 "layers": [{"name": "e", "shapes": [
                                     {"type": "ellipse", "morph": {"param": "blink",
                                      "curve": {"stops": [[0, 0], [1, 2]]}}}]}]}]},
              "compatibility": []}
        errs = packs.validate_pack(pk, REG)
        self.assertTrue(any("morph.curve" in e for e in errs))


class TestGIFAndStreaming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PIL import Image, ImageSequence
        cls.PIL = Image
        cls.Seq = ImageSequence

    def _read(self, rel):
        p = Path(__file__).resolve().parent.parent / rel
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js 生成校验样本")
        im = self.PIL.open(p)
        return im, [f.convert("RGB") for f in self.Seq.Iterator(im)]

    def test_gif_verify(self):
        im, fr = self._read("eval/gif_verify.gif")
        self.assertEqual(im.format, "GIF")
        self.assertEqual(len(fr), 6)
        self.assertEqual(im.info.get("loop"), 0)

    def test_stream_gif(self):
        im, fr = self._read("eval/stream_verify.gif")
        self.assertEqual(im.format, "GIF")
        self.assertEqual(len(fr), 6)

    def test_stream_apng(self):
        im, fr = self._read("eval/stream_verify.png")
        self.assertEqual(im.size, (48, 48))
        self.assertEqual(len(fr), 6)
        self.assertNotEqual(fr[0].getpixel((10, 10)), fr[3].getpixel((10, 10)))

    def test_curve_pack_samples(self):
        root = Path(__file__).resolve().parent.parent
        p = root / "eval" / "curve_pack_samples.json"
        if not p.exists():
            self.skipTest("请先运行 python tools/gen_curve_pack.py")
        d = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(len(d["samples"]), 4)
        self.assertEqual(len(d["curves"]), 4)
        for v in d["samples"].values():
            self.assertEqual(len(v), 11)
            self.assertTrue(all(0 <= x <= 1 for x in v))


class TestStability(unittest.TestCase):
    def test_report(self):
        root = Path(__file__).resolve().parent.parent
        p = root / "eval" / "stability.json"
        if not p.exists():
            self.skipTest("请先运行 python cli.py stability")
        d = json.loads(p.read_text(encoding="utf-8"))
        self.assertTrue(d["pass"], d.get("exceptions"))
        m = d["metrics"]
        self.assertEqual(m["异常轮数"], 0)
        self.assertEqual(m["契约校验错误数"], 0)
        self.assertEqual(m["上色越界像素"], 0)
        self.assertLess(m["预热后RSS增长(MB)"], 8)   # 预热后不应出现明显泄漏


class TestV06Contract(unittest.TestCase):
    def test_worker_bundle_has_stream_commands(self):
        root = Path(__file__).resolve().parent.parent
        js = (root / "web" / "worker_bundle.js").read_text(encoding="utf-8")
        bundle = json.loads(js[js.index("= ") + 2:].strip().rstrip(";"))
        for cmd in ("'animBegin'", "'animFrame'", "'animFinish'", "'gif'"):
            self.assertIn(cmd, bundle)
        self.assertIn("validateMorphCurve", bundle)

    def test_engine_exports_gif_and_curve(self):
        root = Path(__file__).resolve().parent.parent
        js = (root / "web" / "engine.js").read_text(encoding="utf-8")
        for k in ("encodeGIF", "validateGIF", "gifSummary",
                  "morphT", "curveValue", "lzwEncode"):
            self.assertIn(k, js)


class TestMesh(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parent.parent
        cls.pk = json.loads((root / "examples" / "packs" / "pack_mesh_studio.json").read_text(encoding="utf-8"))
        cls.meshes = {p["id"]: p["layers"][0]["mesh"] for p in cls.pk["parts"]["mouth"]}

    def test_validate_and_gate(self):
        from core import mesh as meshmod
        for pid, m in self.meshes.items():
            self.assertEqual(meshmod.validate_mesh(m, ["skin", "skinShade"]), [], pid)
        errs = packs.validate_pack(self.pk, REG)
        self.assertEqual(errs, [])

    def test_gate_rejects_bad_mesh(self):
        import copy
        for mutate in (
            lambda m: m.update(triangles=[[0, 1, 999, "$skin"]]),
            lambda m: m.update(weights=[[]]),
            lambda m: m.update(triangles=[[0, 1, 2, "$nope"]]),
            lambda m: m.update(weights=[[{"param": "bogus", "dx": 1}]]),
        ):
            pk = copy.deepcopy(self.pk)
            mutate(pk["parts"]["mouth"][0]["layers"][0]["mesh"])
            self.assertTrue(packs.validate_pack(pk, REG), "闸门应拒绝非法网格")

    def test_deform_changes_vertices(self):
        from core import mesh as meshmod
        m = self.meshes["mo_mesh_wide"]
        a = meshmod.deform_vertices(m, {"smile": 0, "browRaise": 0, "headTilt": 0})
        b = meshmod.deform_vertices(m, {"smile": 1, "browRaise": 1, "headTilt": 1})
        self.assertNotEqual(a, b)
        self.assertEqual(len(a), len(b), 12)

    def test_compile_into_polygons(self):
        from core import mesh as meshmod
        m = self.meshes["mo_mesh_soft"]
        sh = meshmod.compile_mesh(m, {})
        self.assertEqual(len(sh), 12)
        self.assertTrue(all(s["type"] == "polygon" and s["_mesh"] for s in sh))
        self.assertTrue(all(len(s["points"]) == 3 for s in sh))

    def test_flat_layers_compiles_mesh(self):
        ext = packs.merge(REG, [self.pk])
        ch = character.generate(ext, 42)
        ch["parts"]["mouth"] = "mo_mesh_wide"
        flat = regmod.flat_layers(ext, ch["parts"], ch["expression"])
        ml = [m for m in flat if any(s.get("_mesh") for s in m["shapes"])]
        self.assertEqual(len(ml), 1)
        self.assertEqual(len(ml[0]["shapes"]), 12)
        img = render_png.composite(render_png.render_layers(ext, ch))
        self.assertEqual(img.size, (512, 512))
        self.assertIn("<polygon", render_svg.render_svg(ext, ch))


class TestV07Artifacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def _json(self, rel):
        p = self.root / rel
        if not p.exists():
            self.skipTest("请先运行对应生成/校验命令")
        return json.loads(p.read_text(encoding="utf-8"))

    def test_identity_report(self):
        d = self._json("eval/identity.json")
        self.assertTrue(d["pass"])
        m = d["metrics"]
        self.assertTrue(m["参数快照可复现"])
        self.assertEqual(m["SVG跨角色唯一数"], d["roles"])
        self.assertLessEqual(m["感知哈希自相似最大汉明距离"], 2)
        self.assertLess(m["动画帧身份最大偏移"], m["跨角色汉明距离均值"])
        self.assertEqual(m["结构指纹唯一数"], d["roles"])

    def test_palette_error(self):
        d = self._json("eval/palette_error.json")
        self.assertLess(d["errMedian"], d["err332"])
        self.assertGreater(d["bytesMedian"], d["bytes332"])
        self.assertEqual(d["boxes"], 256)

    def test_mesh_samples(self):
        d = self._json("eval/mesh_pack_samples.json")
        self.assertEqual(len(d["cases"]), 2)
        for c in d["cases"].values():
            self.assertEqual(c["neutral"]["vertexCount"], 12)
            self.assertEqual(c["neutral"]["compiledShapes"], 12)

    def test_gif_median_readable(self):
        from PIL import Image, ImageSequence
        p = self.root / "eval" / "gif_median_verify.gif"
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js")
        im = Image.open(p)
        fr = [f.convert("RGB") for f in ImageSequence.Iterator(im)]
        self.assertEqual(im.format, "GIF")
        self.assertEqual(len(fr), 6)

    def test_worker_bundle_has_mesh(self):
        js = (self.root / "web" / "worker_bundle.js").read_text(encoding="utf-8")
        bundle = json.loads(js[js.index("= ") + 2:].strip().rstrip(";"))
        for k in ("compileMesh", "validateMesh", "medianCutPalette", "animBegin"):
            self.assertIn(k, bundle)

    def test_cli_commands(self):
        txt = (self.root / "cli.py").read_text(encoding="utf-8")
        for c in ('"identity"', '"stability"', '"pose"', '"suggest"'):
            self.assertIn(c, txt)


class TestViseme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from core import viseme
        cls.v = viseme

    def test_demo_timeline_valid(self):
        tl = self.v.demo_timeline()
        self.assertEqual(self.v.validate_viseme(tl), [])
        p = Path(__file__).resolve().parent.parent / "examples" / "viseme_demo.json"
        self.assertEqual(json.loads(p.read_text(encoding="utf-8")), tl)

    def test_to_clip_and_validate(self):
        from core import animation, registry
        tl = self.v.demo_timeline()
        c = self.v.to_clip(tl)
        self.assertEqual(c["schema"], animation.CLIP_SCHEMA)
        self.assertEqual(animation.validate_clip(c, registry.load_registry()), [])
        self.assertEqual(animation.frame_count(c), 48)
        self.assertEqual(set(c["tracks"]), {"smile", "browRaise", "mouthOpen"})
        self.assertAlmostEqual(animation.sample(c, 0.32)["mouthOpen"], 1.0)
        self.assertEqual(c["visemeSource"]["eventCount"], len(tl["events"]))
        # 口型事件处应反映目标值，末帧回到 sil
        self.assertAlmostEqual(animation.sample(c, 0.32)["smile"], 0.85)
        self.assertAlmostEqual(animation.sample(c, 2.0)["smile"], 0.0)

    def test_gate(self):
        bad = [
            {"schema": self.v.SCHEMA, "fps": 24, "duration": 1,
             "events": [{"t": .8, "shape": "A"}, {"t": .2, "shape": "I"}]},
            {"schema": self.v.SCHEMA, "fps": 24, "duration": 1,
             "events": [{"t": .2, "shape": "bogus"}]},
            {"schema": self.v.SCHEMA, "fps": 24, "duration": 1,
             "events": [{"t": .2, "shape": "A", "level": 1.5}]},
        ]
        for b in bad:
            self.assertTrue(self.v.validate_viseme(b))
        with self.assertRaises(ValueError):
            self.v.to_clip(bad[0])

    def test_level_interpolation(self):
        tl = {"schema": self.v.SCHEMA, "fps": 24, "duration": 1,
              "events": [{"t": .5, "shape": "A", "level": 0}]}
        c = self.v.to_clip(tl, base={"smile": 0.6}, clip_id="c")
        k = [x for x in c["tracks"]["smile"] if x["t"] == .5][0]
        self.assertAlmostEqual(k["v"], 0.6)   # level=0 保持角色基线


class TestGIFDelta(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def test_modes_report(self):
        p = self.root / "eval" / "gif_modes.json"
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js")
        d = json.loads(p.read_text(encoding="utf-8"))
        self.assertLess(d["bytesDelta"], d["bytes332"])
        self.assertLess(d["bytesDelta"], d["bytesMedian"])
        self.assertEqual(d["frames"], 12)
        self.assertEqual(len(d["diffRects"]), 12)
        r = d["diffRects"]
        self.assertEqual(r[0][2:], [128, 128])
        self.assertTrue(all(x[2] * x[3] < 128 * 128 / 2 for x in r[1:]))

    def test_delta_gif_readable(self):
        from PIL import Image, ImageSequence
        p = self.root / "eval" / "gif_delta_verify.gif"
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js")
        im = Image.open(p)
        fr = [f.convert("RGB") for f in ImageSequence.Iterator(im)]
        self.assertEqual(im.format, "GIF")
        self.assertEqual(im.size, (128, 128))
        self.assertEqual(len(fr), 12)
        # 首帧背景与末帧方块位置应不同（确实发生了局部变化）
        # 末帧方块中心 x=63，首帧该处仍是背景
        self.assertNotEqual(fr[0].getpixel((63, 64)), fr[-1].getpixel((63, 64)))


class TestV08Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def test_stability_extrapolation(self):
        p = self.root / "eval" / "stability.json"
        if not p.exists():
            self.skipTest("请先运行 python cli.py stability")
        d = json.loads(p.read_text(encoding="utf-8"))
        m = d["metrics"]
        self.assertIn("RSS斜率(MB/轮)", m)
        self.assertIn("8小时外推RSS增长(MB)", m)
        self.assertGreater(len(m["RSS采样点"]), 3)
        self.assertIn("外推", d["note"])

    def test_worker_bundle_carries_new_apis(self):
        js = (self.root / "web" / "worker_bundle.js").read_text(encoding="utf-8")
        bundle = json.loads(js[js.index("= ") + 2:].strip().rstrip(";"))
        for k in ("visemeToClip", "validateViseme", "encodeGIFDelta", "medianCutPalette"):
            self.assertIn(k, bundle)

    def test_ui_exposes_new_controls(self):
        html = (self.root / "web" / "index.html").read_text(encoding="utf-8")
        for k in ("btnViseme", "btnVisemeImport", 'value="delta"'):
            self.assertIn(k, html)

    def test_cli_viseme(self):
        txt = (self.root / "cli.py").read_text(encoding="utf-8")
        self.assertIn('"viseme"', txt)

    def test_fingerprint_has_viseme_case(self):
        fp = json.loads((self.root / "eval" / "structure_py.json").read_text(encoding="utf-8"))
        self.assertIn("visemeCase", fp)
        self.assertEqual(len(fp["visemeCase"]["invalid"]), 3)


class TestOctreeAndStreamDelta(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def _json(self, rel):
        p = self.root / rel
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js")
        return json.loads(p.read_text(encoding="utf-8"))

    def test_palette_modes(self):
        d = self._json("eval/palette_modes.json")
        m = d["modes"]
        self.assertLess(m["octree"]["error"], m["median"]["error"])
        self.assertLess(m["median"]["error"], m["332"]["error"])
        self.assertLessEqual(m["octree"]["boxes"], 256)
        self.assertLess(m["octree"]["bytes"], m["median"]["bytes"])

    def test_stream_delta_readable(self):
        from PIL import Image, ImageSequence
        p = self.root / "eval" / "stream_delta_verify.gif"
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js")
        im = Image.open(p)
        fr = [f.convert("RGB") for f in ImageSequence.Iterator(im)]
        self.assertEqual(im.format, "GIF")
        self.assertEqual(im.size, (64, 64))
        self.assertEqual(len(fr), 6)
        self.assertNotEqual(fr[0].getpixel((30, 30)), fr[-1].getpixel((30, 30)))

    def test_worker_bundle_has_gifdelta(self):
        js = (self.root / "web" / "worker_bundle.js").read_text(encoding="utf-8")
        bundle = json.loads(js[js.index("= ") + 2:].strip().rstrip(";"))
        for k in ("gifdelta", "createGIFDeltaSession", "gifDeltaFrame", "octreePalette"):
            self.assertIn(k, bundle)

    def test_engine_exports_v09(self):
        js = (self.root / "web" / "engine.js").read_text(encoding="utf-8")
        for k in ("createGIFDeltaSession", "gifDeltaFrame", "finishGIFDelta",
                  "octreePalette", "mouthOpen"):
            self.assertIn(k, js)


class TestMouthOpen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def test_default_expression(self):
        from core import registry
        self.assertIn("mouthOpen", registry.DEFAULT_EXPRESSION)
        self.assertEqual(registry.DEFAULT_EXPRESSION["mouthOpen"], 0.0)

    def test_morph_range(self):
        from core import shapes
        self.assertIn("mouthOpen", shapes.RANGE_01)
        sh = {"type": "ellipse", "bbox": [0, 0, 10, 10],
              "morph": {"param": "mouthOpen", "kind": "scale",
                        "sy": [0.1, 1], "anchor": [5, 5]}}
        self.assertAlmostEqual(shapes.morph_t(sh, {"mouthOpen": 1}), 1.0)
        self.assertGreater(shapes.apply_morph(sh, {"mouthOpen": 1})["bbox"][3], 9)

    def test_pack_and_samples(self):
        from core import packs
        pk = json.loads((self.root / "examples" / "packs" / "pack_mouth_studio.json")
                        .read_text(encoding="utf-8"))
        self.assertEqual(packs.validate_pack(pk, REG), [])
        d = json.loads((self.root / "eval" / "mouth_pack_samples.json").read_text(encoding="utf-8"))
        self.assertEqual(len(d["cases"]), 2)
        for c in d["cases"].values():
            closed = c["0.0"][0]["bbox"]
            opened = c["1.0"][0]["bbox"]
            self.assertGreater(opened[3] - opened[1], closed[3] - closed[1])

    def test_viseme_three_tracks(self):
        from core import viseme
        c = viseme.to_clip(viseme.demo_timeline())
        self.assertEqual(set(c["tracks"]), set(viseme.PARAM_KEYS))
        self.assertEqual(len(viseme.PARAM_KEYS), 3)

    def test_fingerprint_viseme_case(self):
        fp = json.loads((self.root / "eval" / "structure_py.json").read_text(encoding="utf-8"))
        c = fp["visemeCase"]["clip"]
        self.assertIn("mouthOpen", c["tracks"])
        self.assertEqual(len(c["tracks"]), 3)


class TestV09UI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def test_controls(self):
        html = (self.root / "web" / "index.html").read_text(encoding="utf-8")
        for k in ('value="octree"', 'value="delta"', 'btnViseme', 'gifdelta'):
            if k == 'gifdelta':
                continue
            self.assertIn(k, html)

    def test_app_stream_gifdelta(self):
        js = (self.root / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("'gifdelta'", js)
        self.assertIn("exportAnimationStream(streamFmt", js)


class TestV10Artifacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def _json(self, rel):
        p = self.root / rel
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js")
        return json.loads(p.read_text(encoding="utf-8"))

    def test_global_stream_modes(self):
        d = self._json("eval/global_stream_modes.json")
        self.assertEqual(len(d["rows"]), 2)
        for r in d["rows"]:
            self.assertTrue(r["identical"])
            self.assertLess(r["cacheBytes"], r["rawBytes"])
            self.assertLessEqual(r["boxes"], 256)

    def test_large_delta_bench(self):
        d = self._json("eval/large_delta_bench.json")
        self.assertEqual(d["canvas"], 1024)
        self.assertEqual(d["frames"], 48)
        self.assertEqual(d["rectCount"], 48)
        self.assertEqual(d["validation"], [])
        self.assertLess(d["maxRectRatio"], 0.1)
        self.assertGreater(d["outputBytes"], 0)

    def test_large_delta_readable(self):
        from PIL import Image, ImageSequence
        p = self.root / "eval" / "large_delta_1024.gif"
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js")
        im = Image.open(p)
        fr = [f.convert("RGB") for f in ImageSequence.Iterator(im)]
        self.assertEqual(im.format, "GIF")
        self.assertEqual(im.size, (1024, 1024))
        self.assertEqual(len(fr), 48)

    def test_engine_exports_v10(self):
        js = (self.root / "web" / "engine.js").read_text(encoding="utf-8")
        for k in ("createPaletteBuilder", "paletteFromFrames", "inflateZlib",
                  "createGIFGlobalSession", "gifGlobalFrame", "finishGIFGlobal"):
            self.assertIn(k, js)

    def test_worker_bundle_has_global_formats(self):
        js = (self.root / "web" / "worker_bundle.js").read_text(encoding="utf-8")
        bundle = json.loads(js[js.index("= ") + 2:].strip().rstrip(";"))
        for k in ("gifmedian", "gifoctree", "createGIFGlobalSession", "finishGIFGlobal"):
            self.assertIn(k, bundle)

    def test_ui_all_stream(self):
        html = (self.root / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn("四模式", html)
        app = (self.root / "web" / "app.js").read_text(encoding="utf-8")
        for k in ("gifmedian", "gifoctree", "gifdelta"):
            self.assertIn(k, app)
        self.assertNotIn("oneShot", app)


class TestSvgAnim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from core import animation, character, registry, svg_anim
        cls.svg_anim, cls.animation, cls.character, cls.registry = (
            svg_anim, animation, character, registry)
        cls.reg = registry.load_registry()
        cls.ch = character.generate(cls.reg, 42)
        cls.clip = animation.default_clip()

    def test_export_and_gate(self):
        d = self.svg_anim.export(self.reg, self.ch, self.clip,
                                 "examples/out/anim_test.svg", 6)
        self.assertEqual(d["schema"], self.svg_anim.SCHEMA)
        self.assertEqual(d["frames"], 8)
        self.assertEqual(d["validation"], [])
        self.assertGreater(d["bytes"], 1000)
        svg = (Path(__file__).resolve().parent.parent / "examples/out/anim_test.svg")\
            .read_text(encoding="utf-8")
        self.assertIn("<animate", svg)
        self.assertIn('calcMode="discrete"', svg)
        self.assertIn("data-license=", svg)
        self.assertIn("aas.svganim/0.1", svg)
        self.assertEqual(self.svg_anim.validate_svg_animation(svg, self.clip, 6), [])

    def test_stride(self):
        f1 = self.svg_anim.frame_expressions(self.clip, self.ch, 1)
        f4 = self.svg_anim.frame_expressions(self.clip, self.ch, 4)
        f8 = self.svg_anim.frame_expressions(self.clip, self.ch, 8)
        self.assertEqual((len(f1), len(f4), len(f8)), (48, 12, 6))
        self.assertEqual(f4[1][1], 4 / 24)
        self.assertIn("mouthOpen", f4[0][2])

    def test_gate_rejects_bad_clip(self):
        bad = dict(self.clip)
        bad["tracks"] = {"bogus": [{"t": 0, "v": 0, "easing": "linear"}]}
        with self.assertRaises(ValueError):
            self.svg_anim.render_svg_animation(self.reg, self.ch, bad, 4)

    def test_gate_detects_broken_svg(self):
        svg = self.svg_anim.render_svg_animation(self.reg, self.ch, self.clip, 6)
        self.assertIn("XML 解析失败", self.svg_anim.validate_svg_animation(
            svg.replace("</svg>", ""), self.clip, 6)[0])

    def test_frame_expression_matches_clip(self):
        for fid, t, expr in self.svg_anim.frame_expressions(self.clip, self.ch, 6):
            self.assertEqual(expr["mouthOpen"],
                             self.animation.sample(self.clip, t, self.ch["expression"])["mouthOpen"])


class TestV11Artifacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def _json(self, rel):
        p = self.root / rel
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js")
        return json.loads(p.read_text(encoding="utf-8"))

    def test_dither_eval(self):
        d = self._json("eval/dither_eval.json")
        self.assertEqual(d["blockSize"], 4)
        self.assertEqual(len(d["rows"]), 3)
        for r in d["rows"]:
            self.assertLess(r["ditherBlockError"], r["blockError"] * 0.5)
            self.assertGreater(r["ditherPixelError"], r["pixelError"])
            self.assertGreater(r["ditherBytes"], r["bytes"])
            self.assertEqual(r["validation"], [])

    def test_dither_gif_readable(self):
        from PIL import Image, ImageSequence
        p = self.root / "eval" / "dither_verify.gif"
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js")
        im = Image.open(p)
        fr = [f.convert("RGB") for f in ImageSequence.Iterator(im)]
        self.assertEqual(im.format, "GIF")
        self.assertEqual(im.size, (64, 64))
        self.assertEqual(len(fr), 6)

    def test_stability_trace(self):
        p = self.root / "eval" / "stability_traced.json"
        if not p.exists():
            self.skipTest("长时归因压测尚未完成")
        m = json.loads(p.read_text(encoding="utf-8"))["metrics"]
        self.assertTrue(m["tracemalloc归因"])
        self.assertIn("Python堆斜率(MB/轮)", m)
        self.assertIn("RSS斜率R2", m)
        self.assertIn("外推置信度", m)
        # Python 对象堆斜率不应与 RSS 波动斜率同量级
        self.assertLess(abs(m["Python堆斜率(MB/轮)"]), 0.01)

    def test_engine_exports_v11(self):
        js = (self.root / "web" / "engine.js").read_text(encoding="utf-8")
        for k in ("quantizeDither", "blockMeanError", "nearestPaletteIndex", "GIF332_INFO"):
            self.assertIn(k, js)

    def test_worker_bundle_has_dither(self):
        js = (self.root / "web" / "worker_bundle.js").read_text(encoding="utf-8")
        bundle = json.loads(js[js.index("= ") + 2:].strip().rstrip(";"))
        for k in ("gifdither", "quantizeDither", "createGIFGlobalSession"):
            self.assertIn(k, bundle)

    def test_ui_dither_control(self):
        html = (self.root / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="animDither"', html)
        self.assertIn("误差扩散", html)
        app = (self.root / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("gifdither", app)
        # v0.13 起帧差分模式也支持抖动：不再禁用复选框，改为 title 说明两种口径
        self.assertNotIn("cb.disabled = mode === 'delta'", app)
        self.assertIn("cb.title = mode === 'delta'", app)
        self.assertIn("dither: $('animDither').checked", app)

    def test_cli_svganim(self):
        txt = (self.root / "cli.py").read_text(encoding="utf-8")
        self.assertIn('"svganim"', txt)
        self.assertIn("cmd_svganim", txt)


class TestV12Research(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def _json(self, rel):
        p = self.root / rel
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js / tools/eval_providers.py")
        return json.loads(p.read_text(encoding="utf-8"))

    def test_provider_eval(self):
        d = self._json("eval/provider_eval.json")
        self.assertEqual(len(d["rows"]), 27)
        self.assertEqual(d["graphNodes"], 22)
        self.assertIn("diffusion", d["providers"])
        self.assertIn("hybrid", d["providers"])
        by = {(r["startStrokes"], r["k"], r["provider"]): r for r in d["rows"]}
        for n in (0, 5, 10):
            for k in (3, 5, 8):
                for p in ("rule", "diffusion", "hybrid"):
                    self.assertEqual(by[(n, k, p)]["suggestionErrors"], [])
        self.assertGreater(by[(5, 5, "diffusion")]["inheritedColor"], 0)
        self.assertEqual(by[(5, 5, "rule")]["inheritedColor"], 0)
        # 负面发现须如实保留：像素未填率口径下扩散劣于面积优先
        self.assertGreater(by[(5, 5, "diffusion")]["afterUnfilled"],
                           by[(5, 5, "rule")]["afterUnfilled"])
        # v0.13：Borda 融合呈折中特性，且保留继承邻色
        self.assertTrue(d["borda"]["scoreAndColorConsistent"])
        self.assertEqual(d["borda"]["weights"], {"rule": 0.5, "diffusion": 0.5})
        self.assertLess(by[(5, 5, "rule")]["afterUnfilled"],
                        by[(5, 5, "hybrid")]["afterUnfilled"])
        self.assertLess(by[(5, 5, "hybrid")]["afterUnfilled"],
                        by[(5, 5, "diffusion")]["afterUnfilled"])
        self.assertGreater(by[(5, 5, "hybrid")]["inheritedColor"], 0)

    def test_open_format_matrix(self):
        d = self._json("eval/open_format_matrix.json")
        self.assertGreaterEqual(len(d["rows"]), 6)
        self.assertGreaterEqual(len(d["sources"]), 6)
        self.assertIn("零神经网络", d["constraints"])
        svg = next(r for r in d["rows"] if r["format"] == "分层 SVG 动画（SMIL）")
        self.assertTrue(all(svg[k] for k in ("zeroDependency", "browserNative",
                                              "layerEditable", "licenseMetadata", "animation")))
        lottie = next(r for r in d["rows"] if r["format"] == "Lottie JSON")
        moc = next(r for r in d["rows"] if ".moc3" in r["format"])
        self.assertFalse(lottie["zeroDependency"])
        self.assertIn("未实现", moc["projectStatus"])

    def test_apng_delta_eval(self):
        d = self._json("eval/apng_delta_eval.json")
        self.assertEqual(d["frames"], 6)
        self.assertTrue(d["streamIdentical"])
        self.assertEqual(d["validation"], [])
        self.assertGreater(d["reduction"], 0)
        self.assertGreater(d["fullBytes"], d["deltaBytes"])
        self.assertEqual(len(d["rects"]), 6)
        self.assertEqual(d["rects"][0], [0, 0, d["canvas"], d["canvas"]])

    def test_apng_delta_pil_equivalent(self):
        from PIL import Image, ImageSequence
        a = self.root / "eval" / "apng_delta_verify.png"
        b = self.root / "eval" / "apng_delta_stream_verify.png"
        if not (a.exists() and b.exists()):
            self.skipTest("请先运行 node web/verify.js")
        fa = [f.convert("RGBA").tobytes() for f in ImageSequence.Iterator(Image.open(a))]
        fb = [f.convert("RGBA").tobytes() for f in ImageSequence.Iterator(Image.open(b))]
        self.assertEqual(len(fa), 6)
        self.assertEqual(fa, fb)

    def test_diffusion_fingerprint(self):
        fp = self._json("eval/structure_py.json")
        sc = fp["suggestionCase"]
        for k in ("diffusionZero", "diffusionFive", "diffusionTen"):
            self.assertEqual(len(sc[k]), 5)
            self.assertTrue(all(s["source"] == "diffusion/v1" for s in sc[k]))
        self.assertEqual(len(sc["regionGraph"]), 22)
        self.assertEqual(sc["evaluateDiffusion"]["provider"], "diffusion")

    def test_engine_and_worker_v12(self):
        js = (self.root / "web" / "engine.js").read_text(encoding="utf-8")
        for k in ("encodeAPNGDelta", "createAPNGDeltaSession", "apngDeltaFrame",
                  "finishAPNGDelta", "diffusionSuggestions", "regionGraph"):
            self.assertIn(k, js)
        bundle = (self.root / "web" / "worker_bundle.js").read_text(encoding="utf-8")
        self.assertIn("apngdelta", bundle)
        self.assertIn("apngDeltaFrame", bundle)

    def test_ui_v12(self):
        html = (self.root / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('value="apngdelta"', html)
        self.assertIn('id="suggestProvider"', html)
        app = (self.root / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("$('suggestProvider').value", app)

    def test_cli_providers(self):
        txt = (self.root / "cli.py").read_text(encoding="utf-8")
        self.assertIn('"providers"', txt)
        self.assertIn("cmd_providers", txt)


class TestV13Development(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def _json(self, rel):
        p = self.root / rel
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js 与评测脚本")
        return json.loads(p.read_text(encoding="utf-8"))

    def test_delta_dither_contract(self):
        d = self._json("eval/gif_delta_dither_contract.json")
        self.assertEqual(d["canvas"], 128)
        self.assertEqual(d["frames"], 12)
        self.assertEqual(d["rects"], 12)
        self.assertEqual(d["validation"], [])
        self.assertTrue(d["rectsIdentical"])
        self.assertTrue(d["streamIdentical"])
        self.assertNotEqual(d["baseBytes"], d["ditherBytes"])
        self.assertGreater(d["lctColors"], 0)

    def test_delta_dither_eval_negative_finding(self):
        d = self._json("eval/gif_delta_dither_eval.json")
        self.assertLess(d["formulaGateFirstFrameError"], 20)
        self.assertGreater(d["changedPixels"], 0)
        # 关键负面发现：局部色表已足够精确，抖动收益趋近于零
        self.assertLess(abs(d["blockErrorChange"]), 0.01)
        self.assertLess(abs(d["pixelErrorChange"]), 0.01)
        self.assertLess(abs(d["bytesChange"]), 2000)
        self.assertIn("不得", d["conclusion"])

    def test_delta_dither_gifs_readable(self):
        from PIL import Image, ImageSequence
        for name in ("gif_delta_base_verify.gif", "gif_delta_dither_verify.gif"):
            p = self.root / "eval" / name
            if not p.exists():
                self.skipTest("请先运行 node web/verify.js")
            im = Image.open(p)
            self.assertEqual(im.format, "GIF")
            self.assertEqual(im.size, (128, 128))
            self.assertEqual(sum(1 for _ in ImageSequence.Iterator(im)), 12)

    def test_apng_large_bench(self):
        d = self._json("eval/apng_delta_large_bench.json")
        self.assertEqual(d["canvas"], 1024)
        self.assertEqual(d["frames"], 48)
        self.assertEqual(d["rectCount"], 48)
        self.assertEqual(d["validation"], [])
        self.assertLess(d["maxRectRatio"], 0.1)
        self.assertGreater(d["outputBytes"], 0)

    def test_apng_large_readable(self):
        from PIL import Image
        p = self.root / "eval" / "apng_delta_large_1024.png"
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js")
        im = Image.open(p)
        self.assertEqual(im.size, (1024, 1024))
        self.assertEqual(getattr(im, "n_frames", 1), 48)

    def test_format_comparison(self):
        d = self._json("eval/format_bench_comparison.json")
        self.assertEqual(d["canvas"], 1024)
        self.assertEqual(d["frames"], 48)
        self.assertGreater(d["bytesRatioAPNGoverGIF"], 0.9)
        self.assertLess(d["bytesRatioAPNGoverGIF"], 1.1)
        self.assertIn("真彩", d["samples"]["apngDelta"]["color"])
        self.assertIn("索引色", d["samples"]["gifDelta"]["color"])
        self.assertGreaterEqual(len(d["caveats"]), 3)

    def test_engine_worker_v13(self):
        js = (self.root / "web" / "engine.js").read_text(encoding="utf-8")
        self.assertIn("quantizeDitherMasked", js)
        self.assertIn("dither: !!opts.dither", js)
        bundle = (self.root / "web" / "worker_bundle.js").read_text(encoding="utf-8")
        self.assertIn("dither: !!d.dither", bundle)
        app = (self.root / "web" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("cb.disabled = mode === 'delta'", app)
        self.assertIn("dither: $('animDither').checked", app)

    def test_ui_v13(self):
        html = (self.root / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn("两种语义", html)

    def test_eval_tools_exist(self):
        for name in ("tools/eval_delta_dither.py", "tools/compare_large_benches.py"):
            self.assertTrue((self.root / name).exists(), name)


class TestV13Borda(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from core import character, registry as regmod, render_png, regions, suggest
        cls.reg = regmod.load_registry()
        cls.ch = character.generate(cls.reg, 42)
        cls.a = regions.analyze(cls.reg, cls.ch,
                                render_png.composite(render_png.render_layers(cls.reg, cls.ch)))
        cls.suggest = suggest

    def test_provider_registry(self):
        self.assertIn("hybrid", self.suggest.PROVIDERS)
        self.assertEqual(self.suggest.BORDA_WEIGHTS, {"rule": 0.5, "diffusion": 0.5})
        self.assertIn("hybrid", self.suggest.PROVIDER_FNS)

    def test_full_ranking_deterministic(self):
        st = regions.auto_strokes(self.a, 5)
        a1 = self.suggest.hybrid_suggestions(self.a, st, None)
        a2 = self.suggest.hybrid_suggestions(self.a, st, None)
        self.assertEqual(a1, a2)
        self.assertEqual(len({s["regionId"] for s in a1}), len(a1))
        self.assertTrue(all(s["source"] == "hybrid-borda/v1" for s in a1))
        self.assertEqual(self.suggest.validate_suggestions(self.a, a1[:5]), [])

    def test_borda_score_and_color(self):
        st = regions.auto_strokes(self.a, 5)
        rule = self.suggest.rule_suggestions(self.a, st, None)
        diff = self.suggest.diffusion_suggestions(self.a, st, None)
        hyb = self.suggest.hybrid_suggestions(self.a, st, None)
        rr = {s["regionId"]: i for i, s in enumerate(rule)}
        dr = {s["regionId"]: i for i, s in enumerate(diff)}
        dc = {s["regionId"]: s["color"] for s in diff}
        m = max(len(rule), len(diff), 1)
        for s in hyb:
            rid = s["regionId"]
            want = .5 * (m - rr.get(rid, m)) + .5 * (m - dr.get(rid, m))
            self.assertAlmostEqual(s["confidence"], min(1, want / (2 * m * .5)), places=4)
            self.assertEqual(s["color"], dc.get(rid))
            self.assertIn("Borda", s["reason"])

    def test_off_and_unknown_provider(self):
        st = regions.auto_strokes(self.a, 5)
        self.assertEqual(self.suggest.suggest(self.a, st, 5, "off"), [])
        with self.assertRaises(KeyError):
            self.suggest.suggest(self.a, st, 5, "unknown")

    def test_fingerprint_has_hybrid(self):
        sc = json.loads((Path(__file__).resolve().parent.parent
                         / "eval" / "structure_py.json").read_text(encoding="utf-8"))["suggestionCase"]
        for key in ("hybridZero", "hybridFive", "hybridTen"):
            self.assertEqual(len(sc[key]), 5)
            self.assertTrue(all(s["source"] == "hybrid-borda/v1" for s in sc[key]))
        self.assertEqual(sc["bordaWeights"], {"rule": 0.5, "diffusion": 0.5})
        self.assertEqual(sc["evaluateHybrid"]["provider"], "hybrid")

    def test_engine_exports_v13(self):
        js = (Path(__file__).resolve().parent.parent / "web" / "engine.js").read_text(encoding="utf-8")
        for k in ("hybridSuggestions", "HYBRID_SOURCE", "BORDA_WEIGHTS"):
            self.assertIn(k, js)

    def test_ui_hybrid_option(self):
        html = (Path(__file__).resolve().parent.parent / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('value="hybrid"', html)

    def test_worker_bundle_has_hybrid(self):
        js = (Path(__file__).resolve().parent.parent / "web" / "worker_bundle.js").read_text(encoding="utf-8")
        bundle = json.loads(js[js.index("= ") + 2:].strip().rstrip(";"))
        self.assertIn("hybridSuggestions", bundle)
        self.assertIn("hybrid-borda/v1", bundle)


class TestV14Weights(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from core import character, registry as regmod, render_png, regions, suggest
        cls.reg = regmod.load_registry()
        cls.ch = character.generate(cls.reg, 42)
        cls.a = regions.analyze(cls.reg, cls.ch,
                                render_png.composite(render_png.render_layers(cls.reg, cls.ch)))
        cls.suggest = suggest
        cls.regions = regions
        cls.root = Path(__file__).resolve().parent.parent

    def _json(self, rel):
        p = self.root / rel
        if not p.exists():
            self.skipTest("请先运行 node web/verify.js / tools/eval_borda_sweep.py")
        return json.loads(p.read_text(encoding="utf-8"))

    def test_normalize_weights(self):
        f = self.suggest.normalize_weights
        self.assertEqual(f(None), {"rule": .5, "diffusion": .5})
        self.assertEqual(f(.2), {"rule": .2, "diffusion": .8})
        self.assertEqual(f({"rule": 2, "diffusion": 8}), {"rule": .2, "diffusion": .8})
        for bad in (1.5, -.1, float("nan"), {"rule": -1, "diffusion": -1}, "x"):
            with self.assertRaises((ValueError, TypeError)):
                f(bad)

    def test_weight_endpoints(self):
        st = self.regions.auto_strokes(self.a, 5)
        r = self.suggest.rule_suggestions(self.a, st, 5)
        d = self.suggest.diffusion_suggestions(self.a, st, 5)
        d_full = self.suggest.diffusion_suggestions(self.a, st, None)
        h1 = self.suggest.hybrid_suggestions(self.a, st, 5, 1.0)
        h0 = self.suggest.hybrid_suggestions(self.a, st, 5, 0.0)
        # 名次积分端点与单榜一致，但颜色始终继承 diffusion 完整榜
        self.assertEqual([s["regionId"] for s in h1], [s["regionId"] for s in r])
        self.assertEqual([s["regionId"] for s in h0], [s["regionId"] for s in d])
        dc = {s["regionId"]: s["color"] for s in d_full}
        self.assertEqual([s["color"] for s in h1], [dc[s["regionId"]] for s in h1])

    def test_weight_changes_ranking(self):
        st = self.regions.auto_strokes(self.a, 5)
        ranks = {w: [s["regionId"] for s in self.suggest.hybrid_suggestions(self.a, st, 5, w)]
                 for w in (0.0, .2, .5, .8, 1.0)}
        self.assertNotEqual(ranks[0.0], ranks[1.0])
        self.assertEqual(ranks[.5], [s["regionId"] for s in
                                     self.suggest.hybrid_suggestions(self.a, st, 5)])
        self.assertEqual(self.suggest.validate_suggestions(
            self.a, self.suggest.hybrid_suggestions(self.a, st, 5, .8)), [])

    def test_reason_has_weight(self):
        st = self.regions.auto_strokes(self.a, 5)
        for s in self.suggest.hybrid_suggestions(self.a, st, 5, .8):
            self.assertIn("权重 0.80", s["reason"])
            self.assertEqual(s["source"], "hybrid-borda/v1")

    def test_borda_sweep(self):
        d = self._json("eval/borda_sweep.json")
        self.assertEqual(len(d["rows"]), 33)
        self.assertTrue(all(d["monotoneUnfilled"].values()))
        self.assertEqual(d["presets"], {"coverage": .8, "balanced": .5, "neighbor": .2})
        self.assertGreaterEqual(sum(len(v) for v in d["paretoFront"].values()), 3)
        rows = {(r["startStrokes"], r["ruleWeight"]): r for r in d["rows"]}
        self.assertLess(rows[(5, 1.0)]["afterUnfilled"], rows[(5, .5)]["afterUnfilled"])
        self.assertLess(rows[(5, .5)]["afterUnfilled"], rows[(5, 0.0)]["afterUnfilled"])
        self.assertGreater(rows[(5, .5)]["inheritedColor"], rows[(5, 1.0)]["inheritedColor"])
        self.assertTrue(all(not r["suggestionErrors"] for r in d["rows"]))

    def test_format_bench_three_way(self):
        d = self._json("eval/format_bench_comparison.json")
        self.assertEqual(len(d["samples"]), 3)
        self.assertIn("gifGlobalStream", d["samples"])
        g = d["samples"]["gifGlobalStream"]
        self.assertEqual((d["canvas"], d["frames"]), (1024, 48))
        self.assertGreater(g["bytes"], d["samples"]["gifDelta"]["bytes"])
        self.assertGreater(g["ms"], d["samples"]["apngDelta"]["ms"])
        self.assertGreater(g["cacheBytes"], 0)
        self.assertLess(g["cacheRatioOfRaw"], 1)
        self.assertGreater(d["globalStreamOverheadVsDelta"]["bytes"], 0)

    def test_global_stream_large_bench(self):
        d = self._json("eval/global_stream_large_bench.json")
        self.assertEqual((d["canvas"], d["frames"]), (1024, 48))
        self.assertEqual(d["validation"], [])
        self.assertLess(d["cacheBytes"], d["rawBytes"])

    def test_fingerprint_weighted(self):
        sc = self._json("eval/structure_py.json")["suggestionCase"]
        self.assertEqual(set(sc["hybridWeighted"]), {"0.0", "0.2", "0.5", "0.8", "1.0"})
        self.assertEqual(sc["bordaPresets"], {"coverage": .8, "balanced": .5, "neighbor": .2})
        self.assertEqual(len(sc["hybridWeighted"]["0.5"]), 5)

    def test_engine_worker_ui_cli_v14(self):
        js = (self.root / "web" / "engine.js").read_text(encoding="utf-8")
        for k in ("normalizeWeights", "HYBRID_PRESETS", "function hybridSuggestions(a, strokes, k, weights)"):
            self.assertIn(k, js)
        bundle = (self.root / "web" / "worker_bundle.js").read_text(encoding="utf-8")
        self.assertIn("normalizeWeights", bundle)
        html = (self.root / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="suggestWeight"', html)
        app = (self.root / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("weights: +$('suggestWeight').value", app)
        cli = (self.root / "cli.py").read_text(encoding="utf-8")
        self.assertIn('"borda"', cli)
        self.assertIn("cmd_borda", cli)


class TestV15Browser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def _json(self, rel):
        p = self.root / rel
        if not p.exists():
            self.skipTest("请先运行 node tools/browser_bench.js / tools/eval_borda_voters.py")
        return json.loads(p.read_text(encoding="utf-8"))

    def test_browser_bench(self):
        d = self._json("eval/browser_bench.json")
        self.assertEqual(len(d["scenarios"]), 7)
        self.assertTrue(d["zeroExternalRequests"])
        self.assertEqual(d["externalNetworkRequests"], [])
        self.assertTrue(d["workerEnabled"])
        self.assertEqual(d["pageErrors"], [])
        self.assertEqual(d["summary"]["succeeded"], 7)
        self.assertTrue(d["summary"]["allFullSize"])
        self.assertEqual(d["summary"]["downgradedScenarios"], [])
        self.assertLessEqual(d["summary"]["maxRafGapMs"], 50)
        for s in d["scenarios"]:
            self.assertTrue(s["ok"])
            self.assertEqual(s["outputDims"][0], s["size"])
            self.assertGreater(s["downloadBytes"], 0)
            self.assertGreater(s["rafSamples"], 0)
            self.assertFalse(s["downgraded"])
        # 与 Node sandbox 程序化样本对照：真实角色画面体积大一个量级以上
        cmp = self._json("eval/format_bench_comparison.json")
        gd = next(s for s in d["scenarios"] if s["name"] == "gifdelta1024")
        self.assertGreater(gd["downloadBytes"], cmp["samples"]["gifDelta"]["bytes"] * 10)

    def test_browser_scenario_ranking(self):
        d = self._json("eval/browser_bench.json")
        by = {s["name"]: s for s in d["scenarios"]}
        # 512 对照应快于同格式 1024；固定色板快于两遍解压的全局色表
        self.assertLess(by["apngdelta512"]["wallMs"], by["apngdelta1024"]["wallMs"])
        self.assertLess(by["gif3321024"]["wallMs"], by["gifmedian1024"]["wallMs"])
        self.assertIn("真实绘制", d["note"])

    def test_borda_voters_research(self):
        d = self._json("eval/borda_voters_eval.json")
        self.assertEqual(d["cases"], 18)
        self.assertEqual(d["bestUnfilledWins"], {"two": 6, "three": 0, "three_coverage": 0})
        self.assertEqual(d["strictlyBetterThanTwoCount"], {"three": 0, "three_coverage": 0})
        self.assertFalse(d["consistentNoWorseThanTwo"]["three"])
        self.assertTrue(d["consistentNoWorseThanTwo"]["three_coverage"])
        self.assertIn("不加入生产", d["conclusion"])
        self.assertTrue(all(not r["suggestionErrors"] for r in d["rows"]))

    def test_status_snapshot_fix(self):
        app = (self.root / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("if (workerOK !== was) updateStatus();", app)
        self.assertIn("if (was) updateStatus();", app)
        self.assertIn("actualSize: size", app)
        self.assertIn("const outSize = r.actualSize || size;", app)
        self.assertIn("降级回退", app)
        # 过时注释已修正
        self.assertIn("只在变化矩形内、变化像素上做", app)

    def test_browser_bench_tool(self):
        js = (self.root / "tools" / "browser_bench.js").read_text(encoding="utf-8")
        self.assertIn("Network.requestWillBeSent", js)
        self.assertIn("Performance.getMetrics", js)
        self.assertIn("requestAnimationFrame(tick)", js)
        self.assertIn("readUInt32BE(16)", js)
        self.assertIn("readUInt16LE(6)", js)
        vt = (self.root / "tools" / "eval_borda_voters.py").read_text(encoding="utf-8")
        self.assertIn("borda_multi", vt)
        self.assertIn("adjacency_ranking", vt)
        self.assertIn("strictlyBetterThanTwoCount", vt)


class TestV16Analysis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def _json(self, rel):
        p = self.root / rel
        if not p.exists():
            self.skipTest("请先运行 tools/eval_autopilot.py / browser_bench.js --cycles 3")
        return json.loads(p.read_text(encoding="utf-8"))

    def test_autopilot_scale(self):
        d = self._json("eval/autopilot_eval.json")
        self.assertEqual(d["seeds"], [42, 7, 99])
        self.assertEqual(len(d["runs"]), 21)
        self.assertEqual(d["k"], 5)
        self.assertEqual(len([r for r in d["runs"] if r["schedule"] == "fixed"]), 15)
        self.assertEqual(len([r for r in d["runs"] if r["schedule"] == "autopilot"]), 3)
        self.assertEqual(len([r for r in d["runs"] if r["schedule"] == "autopilot_adj"]), 3)
        self.assertTrue(all(r["steps"] for r in d["runs"]))
        self.assertTrue(all(r["finalUnfilled"] < 0.02 for r in d["runs"]))

    def test_autopilot_decision(self):
        d = self._json("eval/autopilot_eval.json")
        self.assertEqual(d["adaptiveWinsOverBestFixed"], 0)
        self.assertFalse(d["productDecision"]["addAutopilotToProduction"])
        self.assertIn("默认档", d["productDecision"]["change"])
        self.assertIn("不加入生产", d["conclusion"])
        vs = d["vsProductionDefault"]
        self.assertEqual(vs["autopilot"]["strictlyBetterCount"], 3)
        self.assertEqual(vs["autopilot_adj"]["strictlyBetterCount"], 3)
        self.assertTrue(vs["autopilot"]["notWorse"])

    def test_coverage_finding(self):
        d = self._json("eval/autopilot_eval.json")
        c = d["coverageVsDefault"]
        self.assertTrue(c["inheritanceNotWorseInAllSeeds"])
        self.assertEqual(len(c["perSeed"]), 3)
        self.assertTrue(all(x["aucGain"] > 0 for x in c["perSeed"]))
        self.assertLess(c["meanAucCoverage"], c["meanAucDefault"] / 2)
        self.assertIn("颜色始终继承 diffusion", c["finding"])

    def test_product_default_changed_but_engine_default_not(self):
        html = (self.root / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<option value="0.8" selected>', html)
        self.assertIn('<option value="0.5">均衡</option>', html)
        self.assertIn('<option value="0.2">偏向邻色</option>', html)
        js = (self.root / "web" / "engine.js").read_text(encoding="utf-8")
        self.assertIn("const BORDA_WEIGHTS = {rule: .5, diffusion: .5};", js)
        py = (self.root / "core" / "suggest.py").read_text(encoding="utf-8")
        self.assertIn('BORDA_WEIGHTS = {"rule": 0.5, "diffusion": 0.5}', py)

    def test_browser_stability(self):
        d = self._json("eval/browser_bench.json")
        self.assertEqual(d["cyclesRun"], 3)
        self.assertEqual(len(d["stability"]["cycles"]), 3)
        self.assertEqual(d["stability"]["totalExports"], 21)
        self.assertTrue(d["stability"]["allSucceeded"])
        self.assertTrue(d["stability"]["noConfidentMemoryGrowth"])
        self.assertLessEqual(d["stability"]["maxRafGapMs"], 50)
        self.assertFalse(d["stability"]["heapTrend"]["confident"])
        self.assertFalse(d["stability"]["rssTrend"]["confident"])
        self.assertEqual(d["stability"]["heapTrend"]["n"], 3)
        self.assertIn("不等价于 8 小时", d["stability"]["note"])

    def test_process_rss_scope(self):
        d = self._json("eval/browser_bench.json")
        self.assertGreater(d["peakBrowserRssBytes"], d["rssBaseline"]["bytes"])
        self.assertGreater(d["peakBrowserRssProcesses"], 1)
        self.assertGreater(d["peakRssGrowthBytes"], 0)
        max_heap = max(s["heapGrowthBytes"] for s in d["scenarios"])
        self.assertGreater(d["peakBrowserRssBytes"] - d["rssBaseline"]["bytes"], max_heap * 10)
        self.assertIn("采样峰值而非逐时刻真峰值", d["note"])
        self.assertIn("浏览器进程树真实 RSS", d["note"])
        for s in d["scenarios"]:
            self.assertGreater(s["browserRssBytes"], 0)

    def test_tooling_v16(self):
        ap = (self.root / "tools" / "eval_autopilot.py").read_text(encoding="utf-8")
        for k in ("state_features", "autopilot", "simulate", "productDecision",
                  "coverageVsDefault"):
            self.assertIn(k, ap)
        bb = (self.root / "tools" / "browser_bench.js").read_text(encoding="utf-8")
        for k in ("--cycles", "chromiumTreeRss", "function trend", "peakBrowserRssBytes",
                  "noConfidentMemoryGrowth"):
            self.assertIn(k, bb)


class TestV17Landing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def _json(self, rel):
        p = self.root / rel
        if not p.exists():
            self.skipTest("请先运行 tools/deploy_check.js / release_check.py")
        return json.loads(p.read_text(encoding="utf-8"))

    def test_deploy_check_go(self):
        d = self._json("eval/deploy_check.json")
        self.assertEqual(d["decision"], "GO")
        self.assertTrue(d["workerEnabled"])
        self.assertTrue(d["zeroExternalRequests"])
        self.assertEqual(d["externalNetworkRequests"], [])
        self.assertEqual(d["pageErrors"], [])
        self.assertGreater(d["sameOriginRequestCount"], 0)
        self.assertTrue(d["exports"]["allSucceeded"])
        self.assertTrue(d["exports"]["allFullSize"])
        self.assertEqual(d["exports"]["count"], 4)
        self.assertFalse(d["deployment"]["serverSideLogic"])
        self.assertFalse(d["deployment"]["buildStep"])
        self.assertIn("任意静态文件托管", d["deployment"]["requirement"])

    def test_cross_environment(self):
        d = self._json("eval/deploy_check.json")
        self.assertEqual(len(d["crossEnvironment"]), 4)
        for x in d["crossEnvironment"]:
            self.assertTrue(x["sameVolume"])
            self.assertIsNotNone(x["ratio"])

    def test_favicon_zero_request(self):
        html = (self.root / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('rel="icon" href="data:,"', html)
        import re as _re
        self.assertEqual(_re.findall(r'<script[^>]+src\s*=\s*["\']https?://', html), [])

    def test_release_check_go(self):
        d = self._json("eval/release_check.json")
        self.assertEqual(d["decision"], "GO")
        self.assertEqual(d["passed"], d["total"])
        self.assertEqual(d["failed"], [])
        self.assertGreaterEqual(d["total"], 14 if d["mode"] == "quick" else 19)
        names = [c["name"] for c in d["checks"]]
        for key in ("必需文件清单", "前端零网络调用静态扫描", "零神经网络 / 零云端推理",
                    "静态站点部署实测（dist/ 发布目录）", "默认档分离（UI 0.8 / 引擎 0.5）",
                    "许可 BOM 发布阻断项可识别", "静态交付物完整且轻量"):
            self.assertIn(key, names)
        self.assertTrue(all(c["ok"] for c in d["checks"]))

    def test_release_gates(self):
        d = self._json("eval/release_check.json")
        self.assertEqual(len(d["releaseGates"]), 5)
        self.assertIn("不联网", d["note"])

    def test_cli_release(self):
        cli = (self.root / "cli.py").read_text(encoding="utf-8")
        self.assertIn('"release"', cli)
        self.assertIn("cmd_release", cli)
        self.assertIn('"--quick"', cli)
        tool = (self.root / "tools" / "release_check.py").read_text(encoding="utf-8")
        for k in ("static_checks", "artifact_checks", "REQUIRED_FILES",
                  "NET_PATTERNS", "release_check.json"):
            self.assertIn(k, tool)
        js = (self.root / "tools" / "deploy_check.js").read_text(encoding="utf-8")
        for k in ("http.server", "sameOriginRequestCount", "crossEnvironment", "deployment"):
            self.assertIn(k, js)


class TestV18MobileAndDist(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def _json(self, rel):
        p = self.root / rel
        if not p.exists():
            self.skipTest("请先运行 tools/mobile_check.js / build_dist.py / release")
        return json.loads(p.read_text(encoding="utf-8"))

    def test_mobile_check_go(self):
        d = self._json("eval/mobile_check.json")
        self.assertEqual(d["decision"], "GO")
        self.assertEqual(d["viewport"]["width"], 390)
        self.assertTrue(d["viewport"]["isMobile"])
        self.assertTrue(d["zeroExternalRequests"])
        self.assertTrue(d["workerEnabled"])
        self.assertEqual(d["pageErrors"], [])
        self.assertTrue(d["layout"]["noHorizontalOverflow"])
        self.assertTrue(d["layout"]["canvasFitsStage"])
        self.assertTrue(d["layout"]["canvasSquare"])
        self.assertEqual(d["layout"]["columns"], "flex")
        self.assertLess(d["layout"]["canvasCssWidth"], d["layout"]["canvasAttrWidth"])

    def test_mobile_flows(self):
        d = self._json("eval/mobile_check.json")
        self.assertTrue(d["draft"]["saveOk"])
        self.assertTrue(d["draft"]["storedOk"])
        self.assertTrue(d["draft"]["restoreOk"])
        self.assertTrue(d["draft"]["clearOk"])
        self.assertTrue(d["paint"]["stroke"])
        self.assertTrue(d["export"]["ok"])
        self.assertEqual(d["export"]["outputDims"][0], 1024)

    def test_dist_manifest(self):
        import hashlib
        d = self._json("dist/manifest.json")
        self.assertEqual(d["fileCount"], 7)
        self.assertLess(d["totalBytes"], 1024 * 1024)
        names = [e["name"] for e in d["files"]]
        for k in ("index.html", "registry.js", "registry_extended.js", "packs.js",
                  "engine.js", "worker_bundle.js", "app.js"):
            self.assertIn(k, names)
        for e in d["files"]:
            b = (self.root / "dist" / e["name"]).read_bytes()
            self.assertEqual(len(b), e["bytes"])
            self.assertEqual(hashlib.sha256(b).hexdigest(), e["sha256"])
            self.assertEqual(b, (self.root / "web" / e["name"]).read_bytes())
        self.assertFalse(d["deployment"]["serverSideLogic"])
        self.assertFalse(d["deployment"]["buildStep"])
        self.assertIn("dist/", (self.root / "dist" / "DEPLOY.md").read_text(encoding="utf-8"))

    def test_dist_check_cli(self):
        import subprocess
        r = subprocess.run([sys.executable, "tools/build_dist.py", "--check"],
                           cwd=self.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0)
        self.assertIn("PASS", r.stdout)

    def test_mobile_css_and_draft_impl(self):
        html = (self.root / "web" / "index.html").read_text(encoding="utf-8")
        for k in ("@media(max-width:760px)", "aspect-ratio:1/1",
                  'id="btnSaveDraft"', 'id="btnLoadDraft"', 'id="btnClearDraft"'):
            self.assertIn(k, html)
        app = (self.root / "web" / "app.js").read_text(encoding="utf-8")
        for k in ("const DRAFT_KEY = 'aas-draft-v1';", "A.validate(reg, d.ch)",
                  "localStorage.setItem", "localStorage.removeItem"):
            self.assertIn(k, app)

    def test_release_gates_v18(self):
        d = self._json("eval/release_check.json")
        self.assertEqual(d["decision"], "GO")
        self.assertEqual(d["passed"], d["total"])
        self.assertGreaterEqual(d["total"], 18 if d["mode"] == "quick" else 23)
        names = [c["name"] for c in d["checks"]]
        for k in ("手机竖屏实测 GO", "发布目录与源码逐字节一致", "静态交付物完整且轻量"):
            self.assertIn(k, names)

    def test_new_tools_exist(self):
        for f in ("tools/mobile_check.js", "tools/build_dist.py",
                  "dist/DEPLOY.md", "eval/mobile_check.json"):
            self.assertTrue((self.root / f).exists(), f)
        js = (self.root / "tools" / "mobile_check.js").read_text(encoding="utf-8")
        self.assertIn("isMobile: true", js)
        self.assertIn("aas-draft-v1", js)


class TestV19Closure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def _json(self, rel):
        p = self.root / rel
        if not p.exists():
            self.skipTest("请先运行 tools/deploy_check.js / fallback_check.js / release")
        return json.loads(p.read_text(encoding="utf-8"))

    def test_deploy_targets_dist(self):
        d = self._json("eval/deploy_check.json")
        self.assertTrue(d["url"].endswith("/dist/index.html"))
        self.assertIn("唯一发布目录", d["note"])
        self.assertEqual(d["decision"], "GO")
        self.assertTrue(d["webVsDist"]["identical"])
        self.assertTrue(d["deployment"]["releaseDirectory"].startswith("dist/"))
        self.assertTrue(any("上传 dist/" in x for x in d["deployment"]["checklist"]))
        self.assertGreater(d["sameOriginRequestCount"], 0)

    def test_fallback_go(self):
        d = self._json("eval/fallback_check.json")
        self.assertEqual(d["decision"], "GO")
        self.assertTrue(d["workerDisabled"])
        self.assertTrue(d["workerCtorUndefined"])
        self.assertTrue(d["zeroExternalRequests"])
        self.assertEqual(d["pageErrors"], [])
        self.assertEqual(len(d["exports"]), 3)
        for e in d["exports"]:
            self.assertTrue(e["ok"])
            self.assertTrue(e["downgradedTo512"])
            self.assertTrue(e["messageHasDowngradeTag"])
            self.assertTrue(e["noStreamClaim"])
            self.assertEqual(e["outputDims"][0], 512)
        self.assertTrue(d["paint"]["stroke"])
        self.assertTrue(d["paint"]["localSuggestion"])

    def test_fallback_message_fix(self):
        app = (self.root / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("const useFallback = !(workerOK && worker);", app)
        self.assertIn("'主线程降级：一次性编码（自动回退 512px）…'", app)
        self.assertIn("'APNG 全帧 · 主线程编码'", app)
        self.assertIn("'帧差分（一次性）'", app)
        self.assertIn("useFallback\n        ? await exportAnimationFallback", app)

    def test_browser_env_and_ci(self):
        be = (self.root / "tools" / "browser_env.js").read_text(encoding="utf-8")
        for k in ("function playwrightModule", "function executablePath", "return undefined"):
            self.assertIn(k, be)
        for f in ("tools/browser_bench.js", "tools/deploy_check.js",
                  "tools/mobile_check.js", "tools/fallback_check.js"):
            t = (self.root / f).read_text(encoding="utf-8")
            self.assertIn("require('./browser_env')", t)
            self.assertIn("BE.executablePath()", t)
        ci = (self.root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        for k in ("npx playwright install chromium", "tools/ci.sh", "release-gates"):
            self.assertIn(k, ci)
        sh = (self.root / "tools" / "ci.sh").read_text(encoding="utf-8")
        for k in ("python cli.py release", "tools/fallback_check.js",
                  "tools/build_dist.py --check", "node web/verify.js",
                  "SKIP_BROWSER_TESTS"):
            self.assertIn(k, sh)

    def test_release_gates_v19(self):
        d = self._json("eval/release_check.json")
        self.assertEqual(d["decision"], "GO")
        self.assertEqual(d["passed"], d["total"])
        self.assertGreaterEqual(d["total"], 18 if d["mode"] == "quick" else 23)
        names = [c["name"] for c in d["checks"]]
        for k in ("静态站点部署实测（dist/ 发布目录）", "Worker 降级路径实测 GO",
                  "CI 配置存在且调用发布闸门"):
            self.assertIn(k, names)


class TestV20ShareClosure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def _json(self, rel):
        p = self.root / rel
        if not p.exists():
            self.skipTest("请先运行 tools/share_check.js / release")
        return json.loads(p.read_text(encoding="utf-8"))

    def test_share_check_go(self):
        d = self._json("eval/share_check.json")
        self.assertEqual(d["decision"], "GO")
        self.assertTrue(d["workerEnabled"])
        self.assertTrue(d["zeroExternalRequests"])
        self.assertEqual(d["externalNetworkRequests"], [])
        self.assertEqual(d["pageErrors"], [])
        self.assertIn("/dist/index.html", d["mainUrl"])

    def test_import_and_share_flows(self):
        d = self._json("eval/share_check.json")
        i, s = d["importFlow"], d["shareFlow"]
        self.assertTrue(i["exported"])
        self.assertTrue(i["seedChanged"])
        self.assertTrue(i["restored"])
        self.assertEqual(i["seed0"], "4242")
        self.assertTrue(s["generated"])
        self.assertTrue(s["restored"])
        self.assertTrue(s["statusHasSeed"])
        self.assertTrue(s["hashPrefix"].startswith("c="))
        self.assertGreater(s["hashBytes"], 100)
        self.assertTrue(d["fileFlow"]["restored"])

    def test_rejection_gates(self):
        d = self._json("eval/share_check.json")
        self.assertTrue(d["badHash"]["rejected"])
        self.assertTrue(d["badHash"]["stillUsable"])
        self.assertTrue(d["rejectFlow"]["rejected"])
        self.assertTrue(d["rejectFlow"]["statusUsable"])
        self.assertIn("未知部件", d["rejectFlow"]["message"])
        self.assertNotIn("4242", str(d["rejectFlow"]["idAfter"]))

    def test_frontend_impl(self):
        app = (self.root / "web" / "app.js").read_text(encoding="utf-8")
        for k in ("function encodeShare", "function decodeShare", "function applyCharacter",
                  "A.validate(reg, obj)", "'从分享链接还原'",
                  "function syncAll() { $('seed').value = ch.seed;",
                  "new TextEncoder()", "new TextDecoder()", "history.replaceState"):
            self.assertIn(k, app)
        html = (self.root / "web" / "index.html").read_text(encoding="utf-8")
        for k in ('id="btnCharImport"', 'id="btnShareLink"', 'id="btnShareClear"',
                  'id="shareUrl"', 'id="charFile"'):
            self.assertIn(k, html)
        self.assertIn("零网络、零后端", html)

    def test_ci_and_gates(self):
        sh = (self.root / "tools" / "ci.sh").read_text(encoding="utf-8")
        self.assertIn("node tools/share_check.js", sh)
        d = self._json("eval/release_check.json")
        self.assertEqual(d["decision"], "GO")
        self.assertEqual(d["passed"], d["total"])
        self.assertIn("角色复用闭环实测 GO", [c["name"] for c in d["checks"]])
        tool = (self.root / "tools" / "share_check.js").read_text(encoding="utf-8")
        for k in ("setInputFiles", "newPage", "file://", "#c=bm90LWpzb24"):
            self.assertIn(k, tool)


class TestV21Variants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent.parent

    def _json(self, rel):
        p = self.root / rel
        if not p.exists():
            self.skipTest("请先运行 cli.py variants / tools/variants_check.js / release")
        return json.loads(p.read_text(encoding="utf-8"))

    def test_python_variant_seeds(self):
        import sys
        sys.path.insert(0, str(self.root))
        from core import variants as v
        seeds = v.variant_seeds(4242, 8)
        self.assertEqual(seeds, self._json("eval/variants_eval.json")["seeds"])
        self.assertEqual(len(set(seeds)), 8)
        self.assertTrue(all(0 <= s <= 0xFFFFFFFF for s in seeds))
        self.assertEqual(v.variant_seeds(4242, 4), seeds[:4])
        meta = v.contact_sheet_meta(4242, 8)
        self.assertEqual((meta["width"], meta["height"]), (512, 256))
        self.assertEqual(len(meta["cells"]), 8)
        self.assertEqual(meta["cells"][2]["seed"], seeds[2])
        self.assertEqual(meta, self._json("eval/variants_sheet.json"))

    def test_variants_eval(self):
        d = self._json("eval/variants_eval.json")
        self.assertEqual(d["n"], 8)
        self.assertEqual(d["base"], 4242)
        self.assertEqual(d["uniqueSeeds"], 8)
        self.assertEqual(d["uniqueCombos"], 8)
        self.assertEqual(d["validationErrors"], 0)
        self.assertAlmostEqual(d["comboDiversity"], 1.0)
        self.assertEqual(len(d["characters"]), 8)
        self.assertEqual(d["nonCommercialBlockers"], [])

    def test_variants_distance(self):
        d = self._json("eval/variants_distance.json")
        self.assertEqual(d["pairCount"], 28)
        self.assertIsNotNone(d["variantMean"])
        self.assertEqual(d["crossRoleMeanBaseline"], 12.23)
        self.assertLessEqual(d["variantMin"], d["variantMean"])
        self.assertGreaterEqual(d["variantMax"], d["variantMean"])
        self.assertEqual(d["sheet"]["width"], 512)
        self.assertEqual(d["sheet"]["height"], 256)
        self.assertTrue((self.root / "eval" / "variants_sheet.png").exists())

    def test_variants_check_go(self):
        d = self._json("eval/variants_check.json")
        self.assertEqual(d["decision"], "GO")
        self.assertTrue(d["zeroExternalRequests"])
        self.assertTrue(d["workerEnabled"])
        self.assertEqual(d["pageErrors"], [])
        self.assertTrue(d["crossRuntime"]["seedsMatch"])
        self.assertTrue(d["crossRuntime"]["metaMatch"])
        self.assertEqual(d["board"]["width"], 512)
        self.assertEqual(d["board"]["height"], 256)
        self.assertGreater(d["board"]["nonWhitePixels"], 1000)
        self.assertIn("部件组合唯一 8/8", d["board"]["message"])

    def test_variants_flows(self):
        d = self._json("eval/variants_check.json")
        self.assertTrue(d["adopt"]["correct"])
        self.assertTrue(d["adopt"]["staleTagged"])
        self.assertTrue(d["rebuild"]["matchesAdopted"])
        self.assertEqual((d["n12"]["width"], d["n12"]["height"]), (512, 384))
        self.assertTrue(d["sheet"]["ok"])
        self.assertEqual(d["sheet"]["dims"], [512, 384])
        self.assertTrue(d["mobile"]["noOverflow"])
        self.assertLess(d["mobile"]["cssW"], d["mobile"]["attrW"])
        self.assertTrue(d["mobile"]["correct"])

    def test_frontend_impl(self):
        app = (self.root / "web" / "app.js").read_text(encoding="utf-8")
        for k in ("function buildVariants()", "function markVariantsStale()",
                  "A.contactSheetMeta(base, n)", "paintCharacter(cc, cand, meta.cell)",
                  "applyCharacter(A.generate(reg, m.cells[idx].seed), '采纳变体')"):
            self.assertIn(k, app)
        eng = (self.root / "web" / "engine.js").read_text(encoding="utf-8")
        for k in ("function variantSeeds", "function contactSheetMeta",
                  "Math.imul(1664525, x)", "variantSeeds, contactSheetMeta,"):
            self.assertIn(k, eng)
        html = (self.root / "web" / "index.html").read_text(encoding="utf-8")
        for k in ('id="variantCanvas"', 'id="btnVariants"', 'id="btnVariantsSheet"',
                  'id="variantCount"'):
            self.assertIn(k, html)

    def test_cli_and_ci(self):
        cli = (self.root / "cli.py").read_text(encoding="utf-8")
        self.assertIn('"variants"', cli)
        self.assertIn("cmd_variants", cli)
        sh = (self.root / "tools" / "ci.sh").read_text(encoding="utf-8")
        self.assertIn("python cli.py variants --seed 4242 --n 8", sh)
        self.assertIn("node tools/variants_check.js", sh)
        d = self._json("eval/release_check.json")
        self.assertEqual(d["decision"], "GO")
        self.assertIn("变体探索实测 GO", [c["name"] for c in d["checks"]])


if __name__ == "__main__":
    unittest.main()
