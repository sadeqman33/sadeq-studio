"""Comprehensive binary glTF 2.0 & library verification tests for glb_foundry."""
from __future__ import annotations

import io
import json
import math
import struct
import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw

import glb_foundry as gf

COMPONENT_SIZES = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
TYPE_COUNTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}

EXPECTED_ASSETS = {
    "chess_knight_amber.glb": "metaphor",
    "chess_pawn_marble.glb": "metaphor",
    "hourglass_emerald.glb": "time",
    "mech_keycap_obsidian.glb": "tech",
    "neural_core_star.glb": "ai",
    "cursor_mercury.glb": "ui",
    "arabic_question_gold.glb": "typography",
    "chrome_zero_ring.glb": "typography",
    "cinema_camera_rig.glb": "studio",
    "luxury_perfume_flacon.glb": "ecommerce",
}


class GlbFoundryTests(unittest.TestCase):
    def _parse_and_validate_glb(self, path: Path) -> tuple[dict, bytes, dict]:
        raw = path.read_bytes()
        self.assertGreaterEqual(len(raw), 28, f"{path.name}: too small")
        self.assertEqual(len(raw) % 4, 0, f"{path.name}: file length not 4-byte aligned")

        magic, version, total_len = struct.unpack_from("<III", raw, 0)
        self.assertEqual(magic, 0x46546C67, f"{path.name}: invalid GLB magic")
        self.assertEqual(version, 2, f"{path.name}: unsupported glTF version")
        self.assertEqual(total_len, len(raw), f"{path.name}: header total_len mismatch")

        json_len, json_type = struct.unpack_from("<II", raw, 12)
        self.assertEqual(json_type, 0x4E4F534A, f"{path.name}: chunk 0 must be JSON")
        self.assertEqual(json_len % 4, 0, f"{path.name}: JSON chunk not 4-byte aligned")
        json_chunk = raw[20 : 20 + json_len]
        trimmed = json_chunk.rstrip(b" ")
        self.assertTrue(all(b == 0x20 for b in json_chunk[len(trimmed) :]), f"{path.name}: non-space JSON padding")
        gltf = json.loads(trimmed.decode("utf-8"))

        bin_hdr_off = 20 + json_len
        bin_len, bin_type = struct.unpack_from("<II", raw, bin_hdr_off)
        self.assertEqual(bin_type, 0x004E4942, f"{path.name}: chunk 1 must be BIN")
        self.assertEqual(bin_len % 4, 0, f"{path.name}: BIN chunk not 4-byte aligned")
        self.assertEqual(bin_hdr_off + 8 + bin_len, total_len, f"{path.name}: BIN chunk length mismatch")
        bin_data = raw[bin_hdr_off + 8 : bin_hdr_off + 8 + bin_len]

        self.assertEqual(gltf["asset"]["version"], "2.0")
        self.assertEqual(len(gltf["buffers"]), 1)
        buf_len = gltf["buffers"][0]["byteLength"]
        self.assertLessEqual(buf_len, bin_len)
        self.assertNotIn("uri", gltf["buffers"][0])

        bvs = gltf["bufferViews"]
        for i, bv in enumerate(bvs):
            self.assertEqual(bv["buffer"], 0)
            self.assertEqual(bv["byteOffset"] % 4, 0, f"{path.name}: bufferView[{i}] not 4-byte aligned")
            self.assertGreater(bv["byteLength"], 0)
            self.assertLessEqual(bv["byteOffset"] + bv["byteLength"], buf_len)

        accessors = gltf["accessors"]
        for i, acc in enumerate(accessors):
            bv = bvs[acc["bufferView"]]
            elem_bytes = COMPONENT_SIZES[acc["componentType"]] * TYPE_COUNTS[acc["type"]]
            acc_off = acc.get("byteOffset", 0)
            self.assertGreater(acc["count"], 0)
            self.assertLessEqual(acc_off + acc["count"] * elem_bytes, bv["byteLength"], f"{path.name}: accessor[{i}] OOB")

        total_tris = 0
        total_verts = 0
        global_min = [math.inf, math.inf, math.inf]
        global_max = [-math.inf, -math.inf, -math.inf]

        self.assertGreaterEqual(len(gltf["meshes"]), 1)
        for prim in gltf["meshes"][0]["primitives"]:
            attrs = prim["attributes"]
            self.assertIn("POSITION", attrs)
            self.assertIn("NORMAL", attrs)
            self.assertIn("TEXCOORD_0", attrs)
            self.assertIn("indices", prim)
            self.assertIn("material", prim)
            self.assertEqual(prim.get("mode", 4), 4)

            pos_acc = accessors[attrs["POSITION"]]
            nrm_acc = accessors[attrs["NORMAL"]]
            uv_acc = accessors[attrs["TEXCOORD_0"]]
            idx_acc = accessors[prim["indices"]]

            self.assertEqual((pos_acc["componentType"], pos_acc["type"]), (5126, "VEC3"))
            self.assertEqual((nrm_acc["componentType"], nrm_acc["type"]), (5126, "VEC3"))
            self.assertEqual((uv_acc["componentType"], uv_acc["type"]), (5126, "VEC2"))
            self.assertEqual((idx_acc["componentType"], idx_acc["type"]), (5125, "SCALAR"))
            self.assertEqual(nrm_acc["count"], pos_acc["count"])
            self.assertEqual(uv_acc["count"], pos_acc["count"])
            self.assertEqual(idx_acc["count"] % 3, 0)
            self.assertGreater(idx_acc["count"], 0)

            # Unpack positions & validate exact min/max bounds
            pbv = bvs[pos_acc["bufferView"]]
            self.assertEqual(pbv.get("target"), 34962)
            p_vals = struct.unpack_from(f"<{pos_acc['count'] * 3}f", bin_data, pbv["byteOffset"])
            self.assertTrue(all(math.isfinite(v) for v in p_vals))
            xs, ys, zs = p_vals[0::3], p_vals[1::3], p_vals[2::3]
            actual_min = [min(xs), min(ys), min(zs)]
            actual_max = [max(xs), max(ys), max(zs)]
            for k in range(3):
                self.assertAlmostEqual(pos_acc["min"][k], actual_min[k], places=5)
                self.assertAlmostEqual(pos_acc["max"][k], actual_max[k], places=5)
                global_min[k] = min(global_min[k], actual_min[k])
                global_max[k] = max(global_max[k], actual_max[k])

            # Unpack normals & verify every normal is smooth unit-length
            nbv = bvs[nrm_acc["bufferView"]]
            n_vals = struct.unpack_from(f"<{nrm_acc['count'] * 3}f", bin_data, nbv["byteOffset"])
            for i in range(0, len(n_vals), 3):
                mag = math.hypot(n_vals[i], n_vals[i + 1], n_vals[i + 2])
                self.assertAlmostEqual(mag, 1.0, places=3, msg=f"{path.name}: non-unit normal at {i // 3}")

            # Unpack UVs & verify finite
            ubv = bvs[uv_acc["bufferView"]]
            u_vals = struct.unpack_from(f"<{uv_acc['count'] * 2}f", bin_data, ubv["byteOffset"])
            self.assertTrue(all(math.isfinite(v) for v in u_vals))

            # Unpack UNSIGNED_INT triangle indices & verify bounds
            ibv = bvs[idx_acc["bufferView"]]
            self.assertEqual(ibv.get("target"), 34963)
            i_vals = struct.unpack_from(f"<{idx_acc['count']}I", bin_data, ibv["byteOffset"])
            self.assertLess(max(i_vals), pos_acc["count"])

            mat = gltf["materials"][prim["material"]]
            self.assertIn("pbrMetallicRoughness", mat)
            total_tris += idx_acc["count"] // 3
            total_verts += pos_acc["count"]

        for img in gltf.get("images", []):
            bv = bvs[img["bufferView"]]
            self.assertNotIn("target", bv, "glTF 2.0 image bufferView must omit target")
            self.assertEqual(img["mimeType"], "image/png")
            img_bytes = bin_data[bv["byteOffset"] : bv["byteOffset"] + bv["byteLength"]]
            self.assertTrue(img_bytes.startswith(b"\x89PNG\r\n\x1a\n"))
            decoded = Image.open(io.BytesIO(img_bytes))
            self.assertGreater(decoded.width, 0)
            self.assertGreater(decoded.height, 0)

        self.assertGreater(total_tris, 0)
        stats = {"triangles": total_tris, "vertices": total_verts, "min": global_min, "max": global_max}
        return gltf, bin_data, stats

    def test_parametric_primitives_and_write_glb(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "primitives_combo.glb"
            lathe = gf.make_lathe([(0.3, -0.5), (0.2, 0.0), (0.35, 0.5)], segments=24)
            tube = gf.make_swept_tube([(0, 0, 0), (0.4, 0.4, 0.1), (0.8, 0.0, 0)], radius=0.08, tubular_segments=16)
            extr = gf.make_extruded_poly([(-0.4, -0.3), (0.4, -0.3), (0.1, 0.1), (0.4, 0.4), (-0.4, 0.4)], depth=0.16, bevel=0.025)
            box_flat = gf.make_box(0.5, 0.5, 0.5, bevel=0.0)
            box_bev = gf.make_box(0.5, 0.5, 0.5, bevel=0.06, bevel_segments=3)
            sph = gf.make_sphere(0.35, 20, 14)

            prims = [
                {**lathe, "material": {"name": "M1", "baseColorFactor": [0.9, 0.7, 0.3, 1.0], "metallicFactor": 0.9, "roughnessFactor": 0.2}},
                {**tube, "material": {"name": "M2", "baseColorFactor": [0.2, 0.8, 0.5, 0.65], "alphaMode": "BLEND", "doubleSided": True}},
                {**extr, "material": {"name": "M3", "emissiveFactor": [0.4, 0.2, 0.0]}},
                {**box_flat, "material": {"name": "M4"}},
                {**box_bev, "material": {"name": "M5"}},
                {**sph, "material": {"name": "M6"}},
            ]
            meta = gf.write_glb(prims, out, asset_name="PrimitivesCombo")
            gltf, _, stats = self._parse_and_validate_glb(out)
            self.assertEqual(meta["materials"], 6)
            self.assertEqual(meta["triangles"], stats["triangles"])
            self.assertEqual(len(gltf["meshes"][0]["primitives"]), 6)
            self.assertEqual(gltf["materials"][1]["alphaMode"], "BLEND")
            self.assertTrue(gltf["materials"][1]["doubleSided"])

    def test_ensure_default_glb_library_all_10_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib_dir = Path(tmp) / "3d-library"
            catalog = gf.ensure_default_glb_library(lib_dir)
            self.assertEqual(catalog["count"], 10)
            self.assertTrue((lib_dir / "catalog.json").is_file())

            seen = {}
            for item in catalog["assets"]:
                fname = item["filename"]
                seen[fname] = item["category"]
                self.assertEqual(item["url"], f"/3d-library/{fname}")
                self.assertTrue(item["title_ar"])
                self.assertGreater(item["bytes"], 256)
                self.assertGreater(item["triangles"], 40)
                self.assertGreaterEqual(item["materials"], 1)

                glb_path = lib_dir / fname
                self.assertTrue(glb_path.is_file())
                gltf, _, stats = self._parse_and_validate_glb(glb_path)
                self.assertEqual(item["triangles"], stats["triangles"])
                self.assertEqual(item["materials"], len(gltf["materials"]))
                # Verify real 3D extent across all 3 axes (true 360° volume)
                for axis in range(3):
                    self.assertGreater(stats["max"][axis] - stats["min"][axis], 0.08, f"{fname} flat on axis {axis}")

                if fname in ("chess_knight_amber.glb", "hourglass_emerald.glb", "luxury_perfume_flacon.glb"):
                    self.assertTrue(any(m.get("alphaMode") == "BLEND" for m in gltf["materials"]), f"{fname} missing BLEND glass")

            self.assertEqual(seen, EXPECTED_ASSETS)

            # Fast catalog reader returns identical catalog without rewriting files
            mtimes = {f: (lib_dir / f).stat().st_mtime_ns for f in EXPECTED_ASSETS}
            cached = gf.list_glb_library(lib_dir)
            self.assertEqual(cached["count"], 10)
            for f, mt in mtimes.items():
                self.assertEqual((lib_dir / f).stat().st_mtime_ns, mt)

    def test_image_to_3d_relief_glb_synthetic_rgba(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            png_path = tmp_p / "logo_badge.png"
            out_glb = tmp_p / "logo_badge.glb"

            # Synthesize an RGBA emblem with transparent margin
            im = Image.new("RGBA", (128, 96), (0, 0, 0, 0))
            draw = ImageDraw.Draw(im)
            draw.rounded_rectangle((18, 14, 110, 82), radius=18, fill=(240, 180, 55, 255))
            draw.ellipse((42, 26, 86, 70), fill=(25, 190, 130, 255))
            im.save(png_path, format="PNG")

            meta = gf.image_to_3d_relief_glb(png_path, out_glb, grid=48, thickness=0.30, metallic=0.32, roughness=0.24)
            gltf, bin_data, stats = self._parse_and_validate_glb(out_glb)

            self.assertEqual(meta["textures"], 1)
            self.assertGreater(stats["triangles"], 400)
            # Both front (+Z) and back (-Z) inflated smoothly
            self.assertGreater(stats["max"][2], 0.08)
            self.assertLess(stats["min"][2], -0.08)

            # Verify embedded PNG baseColorTexture matches synthetic RGBA dimensions
            self.assertEqual(len(gltf["images"]), 1)
            self.assertEqual(len(gltf["textures"]), 1)
            self.assertEqual(len(gltf["samplers"]), 1)
            mat = gltf["materials"][0]
            self.assertEqual(mat["pbrMetallicRoughness"]["baseColorTexture"]["index"], 0)
            img_bv = gltf["bufferViews"][gltf["images"][0]["bufferView"]]
            raw_png = bin_data[img_bv["byteOffset"] : img_bv["byteOffset"] + img_bv["byteLength"]]
            decoded = Image.open(io.BytesIO(raw_png))
            self.assertEqual(decoded.size, (128, 96))
            self.assertEqual(decoded.mode, "RGBA")

    def test_image_to_3d_relief_glb_fully_opaque_rgba(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            png_path = tmp_p / "opaque_card.png"
            out_glb = tmp_p / "opaque_card.glb"
            Image.new("RGBA", (64, 64), (200, 90, 40, 255)).save(png_path, format="PNG")

            meta = gf.image_to_3d_relief_glb(png_path, out_glb, grid=24, thickness=0.24)
            gltf, _, stats = self._parse_and_validate_glb(out_glb)
            self.assertEqual(meta["textures"], 1)
            self.assertGreater(stats["triangles"], 200)
            self.assertGreater(stats["max"][2], 0.05)
            self.assertLess(stats["min"][2], -0.05)
            self.assertEqual(gltf["materials"][0]["alphaMode"], "OPAQUE")


if __name__ == "__main__":
    unittest.main()
