"""End-to-end tests for native macOS Apple Vision alpha-matte cutout engine."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import vision_cutout as vc


def _ffprobe_stream(path: Path) -> dict:
    proc = subprocess.run(
        ['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)
    vstream = next(s for s in data['streams'] if s.get('codec_type') == 'video')
    vstream['_format_duration'] = float(data.get('format', {}).get('duration') or vstream.get('duration') or 0.0)
    return vstream


def _parse_rate(rate_str: str) -> float:
    num, den = rate_str.split('/', 1)
    return float(num) / float(den)


class VisionCutoutFilterAndValidationTests(unittest.TestCase):
    def test_build_depth_composite_filter_syntax_and_scoping(self):
        f1 = vc.build_depth_composite_filter('0:v', '1:v', '2:v', out_label='depth_out')
        f2 = vc.build_depth_composite_filter('[v_cam]', '[v_title]', '[v_matte]', out_label='[depth_2]')
        self.assertIn('[0:v]format=yuv420p,split=2[', f1)
        self.assertIn('alphamerge[', f1)
        self.assertIn('overlay=eof_action=pass', f1)
        self.assertIn('format=yuva420p', f1)
        self.assertTrue(f1.endswith('format=yuv420p[depth_out]'))
        self.assertIn('[v_cam]format=yuv420p,split=2[', f2)
        self.assertTrue(f2.endswith('format=yuv420p[depth_2]'))
        # Scoped internal pads differ so multiple depth stages in one graph never collide.
        self.assertIn('_vc_depth_out_mid', f1)
        self.assertIn('_vc_depth_2_mid', f2)

    def test_build_depth_composite_filter_rejects_bad_labels(self):
        for bad in ['', '   ', 'a;b', 'a[0]', 'a,b']:
            with self.assertRaises(ValueError):
                vc.build_depth_composite_filter(bad, '1:v', '2:v')

    def test_generate_alpha_matte_validation_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / 'data'
            missing = root / 'does_not_exist.mp4'
            with self.assertRaises(FileNotFoundError):
                vc.generate_alpha_matte(missing, 0, 1, data_dir)

            dummy = root / 'dummy.mp4'
            dummy.write_bytes(b'not a video')
            with self.assertRaises(ValueError):
                vc.generate_alpha_matte(dummy, 0, 1, data_dir, quality='ultra')
            with self.assertRaises(ValueError):
                vc.generate_alpha_matte(dummy, 0, 1, data_dir, ema_alpha=0.0)
            with self.assertRaises(ValueError):
                vc.generate_alpha_matte(dummy, 0, 1, data_dir, ema_alpha=1.5)
            with self.assertRaises(ValueError):
                vc.generate_alpha_matte(dummy, 0, 1, data_dir, feather=-1.0)
            with self.assertRaises(ValueError):
                vc.generate_alpha_matte(dummy, 0, 1, data_dir, fps=0)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg/ffprobe required')
    def test_build_depth_composite_filter_executes_in_ffmpeg_and_layers_behind_subject(self):
        """Verify behind-subject 3-plane compositing produces a playable MP4 with exact pixel layering."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bg_mp4 = root / 'bg_red.mp4'
            matte_mp4 = root / 'matte_right_white.mp4'
            out_mp4 = root / 'composited.mp4'
            w, h = 320, 480

            # Background/subject video: solid red (255, 0, 0).
            subprocess.run(
                [
                    'ffmpeg', '-v', 'error', '-f', 'lavfi',
                    '-i', f'color=red:s={w}x{h}:d=0.5:r=30',
                    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-y', str(bg_mp4),
                ],
                check=True,
            )

            # Grayscale BT.709 alpha matte: left half black (background), right half white (subject).
            subprocess.run(
                [
                    'ffmpeg', '-v', 'error',
                    '-f', 'lavfi', '-i', f'color=black:s={w // 2}x{h}:d=0.5:r=30',
                    '-f', 'lavfi', '-i', f'color=white:s={w // 2}x{h}:d=0.5:r=30',
                    '-filter_complex', '[0:v][1:v]hstack,format=yuv420p',
                    '-c:v', 'libx264', '-crf', '10',
                    '-color_range', 'tv', '-colorspace', 'bt709',
                    '-color_primaries', 'bt709', '-color_trc', 'bt709',
                    '-y', str(matte_mp4),
                ],
                check=True,
            )

            # Build an intermediate transparent RGBA overlay containing a solid blue band
            # in the middle third (y in [160..320]) to simulate a behind-subject wall title.
            depth_filter = vc.build_depth_composite_filter('vbg', 'vov', 'vmt', out_label='depth_out')
            full_graph = (
                f'[0:v]setsar=1[vbg];'
                f'color=color=black@0.0:s={w}x{h}:d=0.5:r=30,format=rgba,'
                f'drawbox=x=0:y={h // 3}:w={w}:h={h // 3}:color=blue@1.0:t=fill:replace=1[vov];'
                f'[1:v]setsar=1[vmt];'
                f'{depth_filter}'
            )
            subprocess.run(
                [
                    'ffmpeg', '-v', 'error',
                    '-i', str(bg_mp4),
                    '-i', str(matte_mp4),
                    '-filter_complex', full_graph,
                    '-map', '[depth_out]',
                    '-c:v', 'libx264', '-crf', '12', '-pix_fmt', 'yuv420p',
                    '-movflags', '+faststart', '-y', str(out_mp4),
                ],
                check=True,
            )

            self.assertTrue(out_mp4.is_file())
            self.assertGreater(out_mp4.stat().st_size, 1000)

            stream = _ffprobe_stream(out_mp4)
            self.assertEqual(stream['width'], w)
            self.assertEqual(stream['height'], h)
            self.assertEqual(stream['pix_fmt'], 'yuv420p')
            self.assertAlmostEqual(stream['_format_duration'], 0.5, delta=0.05)

            # Decode first frame and inspect exact pixel zones:
            raw = subprocess.run(
                [
                    'ffmpeg', '-v', 'error', '-i', str(out_mp4),
                    '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1',
                ],
                capture_output=True,
                check=True,
            ).stdout

            def rgb_at(x: int, y: int) -> tuple[int, int, int]:
                idx = (y * w + x) * 3
                return raw[idx], raw[idx + 1], raw[idx + 2]

            # Top-left (outside blue band, background): stays RED.
            r, g, b = rgb_at(w // 4, h // 6)
            self.assertGreater(r, 220)
            self.assertLess(b, 25)

            # Middle-left (inside blue band, matte=BLACK background): BLUE title is visible!
            r, g, b = rgb_at(w // 4, h // 2)
            self.assertLess(r, 25)
            self.assertGreater(b, 220)

            # Middle-right (inside blue band, matte=WHITE subject): RED speaker covers the blue title!
            r, g, b = rgb_at(3 * w // 4, h // 2)
            self.assertGreater(r, 220)
            self.assertLess(b, 25)


@unittest.skipUnless(
    vc.is_available() and shutil.which('ffmpeg') and shutil.which('ffprobe'),
    'macOS Apple Vision + swiftc + ffmpeg/ffprobe required',
)
class VisionCutoutEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data_dir = self.root / 'data'
        self.src_dir = self.root / 'source'
        self.src_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_compile_and_cache_binary_in_data_dir_only(self):
        self.assertTrue(vc.is_available())
        bin1 = vc.ensure_binary(self.data_dir)
        self.assertTrue(bin1.is_file())
        self.assertTrue(os.access(bin1, os.X_OK))
        self.assertGreater(bin1.stat().st_size, 10_000)
        # Must live strictly inside <data_dir>/.render-cache/bin/vision_cutout-<sha256_prefix>
        self.assertEqual(bin1.parent, self.data_dir / '.render-cache' / 'bin')
        self.assertTrue(bin1.name.startswith('vision_cutout-'))
        # Never pollute repo root with compiled binary
        self.assertFalse((vc.ROOT / 'vision_cutout').exists())

        mtime1 = bin1.stat().st_mtime_ns
        t0 = time.monotonic()
        bin2 = vc.ensure_binary(self.data_dir)
        elapsed = time.monotonic() - t0
        self.assertEqual(bin1, bin2)
        self.assertEqual(bin2.stat().st_mtime_ns, mtime1)
        self.assertLess(elapsed, 0.25)

    def test_generate_alpha_matte_720x1280_caching_and_depth_composite(self):
        src = self.src_dir / 'clip_720x1280.mp4'
        subprocess.run(
            [
                'ffmpeg', '-v', 'error', '-f', 'lavfi',
                '-i', 'testsrc2=size=720x1280:rate=30:duration=1',
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-y', str(src),
            ],
            check=True,
        )
        src_sha_before = hashlib.sha256(src.read_bytes()).hexdigest()
        src_entries_before = sorted(p.name for p in self.src_dir.iterdir())

        res1 = vc.generate_alpha_matte(
            src,
            start=0.0,
            end=1.0,
            data_dir=self.data_dir,
            width=720,
            height=1280,
            fps=30,
            ema_alpha=0.65,
            feather=1.5,
            quality='accurate',
        )
        self.assertFalse(res1['cached'])
        self.assertEqual(res1['width'], 720)
        self.assertEqual(res1['height'], 1280)
        self.assertAlmostEqual(res1['fps'], 30.0, delta=0.05)
        self.assertAlmostEqual(res1['duration_sec'], 1.0, delta=0.05)

        matte_path = Path(res1['matte_path'])
        self.assertTrue(matte_path.is_file())
        self.assertGreater(matte_path.stat().st_size, 1000)
        self.assertEqual(matte_path.parent, self.data_dir / '.render-cache' / 'vision-mattes')

        # Verify source media remained strictly read-only and directory untouched.
        self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(), src_sha_before)
        self.assertEqual(sorted(p.name for p in self.src_dir.iterdir()), src_entries_before)

        # Verify matte stream metadata via ffprobe.
        stream = _ffprobe_stream(matte_path)
        self.assertEqual(stream['width'], 720)
        self.assertEqual(stream['height'], 1280)
        self.assertAlmostEqual(_parse_rate(stream['r_frame_rate']), 30.0, delta=0.05)
        self.assertEqual(int(stream['nb_frames']), 30)
        self.assertEqual(stream.get('color_space'), 'bt709')
        self.assertEqual(stream.get('color_primaries'), 'bt709')
        self.assertEqual(stream.get('color_transfer'), 'bt709')

        # Second call with identical args hits cache cleanly and fast.
        t0 = time.monotonic()
        res2 = vc.generate_alpha_matte(
            src,
            start=0.0,
            end=1.0,
            data_dir=self.data_dir,
            width=720,
            height=1280,
            fps=30,
            ema_alpha=0.65,
            feather=1.5,
            quality='accurate',
        )
        cache_elapsed = time.monotonic() - t0
        self.assertTrue(res2['cached'])
        self.assertEqual(res2['matte_path'], res1['matte_path'])
        self.assertEqual(res2['width'], 720)
        self.assertEqual(res2['height'], 1280)
        self.assertLess(cache_elapsed, 0.5)

        # Changing parameters produces a distinct cache entry.
        res3 = vc.generate_alpha_matte(
            src,
            start=0.0,
            end=1.0,
            data_dir=self.data_dir,
            width=720,
            height=1280,
            fps=30,
            ema_alpha=0.65,
            feather=2.0,
            quality='balanced',
        )
        self.assertFalse(res3['cached'])
        self.assertNotEqual(res3['matte_path'], res1['matte_path'])

        # Force=True rebuilds cleanly.
        res4 = vc.generate_alpha_matte(
            src,
            start=0.0,
            end=1.0,
            data_dir=self.data_dir,
            width=720,
            height=1280,
            fps=30,
            ema_alpha=0.65,
            feather=2.0,
            quality='balanced',
            force=True,
        )
        self.assertFalse(res4['cached'])
        self.assertEqual(res4['matte_path'], res3['matte_path'])

        # Composite the actual Vision-generated matte through build_depth_composite_filter in FFmpeg 8.1.
        final_out = self.root / 'vision_depth_composite.mp4'
        depth_graph = vc.build_depth_composite_filter('0:v', '1:v', '2:v', out_label='depth_out')
        subprocess.run(
            [
                'ffmpeg', '-v', 'error',
                '-i', str(src),
                '-f', 'lavfi', '-i', 'color=color=gold@0.85:s=720x1280:d=1:r=30',
                '-i', str(matte_path),
                '-filter_complex', depth_graph,
                '-map', '[depth_out]',
                '-c:v', 'h264_videotoolbox', '-b:v', '6M', '-pix_fmt', 'yuv420p',
                '-movflags', '+faststart', '-y', str(final_out),
            ],
            check=True,
        )
        out_stream = _ffprobe_stream(final_out)
        self.assertEqual(out_stream['width'], 720)
        self.assertEqual(out_stream['height'], 1280)
        self.assertAlmostEqual(out_stream['_format_duration'], 1.0, delta=0.06)

    def test_rotated_iphone_portrait_metadata_produces_upright_matte(self):
        """Verify AVAssetTrack preferredTransform handles 90-degree portrait clips cleanly."""
        raw_land = self.root / 'raw_landscape.mp4'
        rot_portrait = self.src_dir / 'iphone_portrait_rot90.mp4'
        subprocess.run(
            [
                'ffmpeg', '-v', 'error', '-f', 'lavfi',
                '-i', 'testsrc2=size=1280x720:rate=30:duration=1.2',
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-y', str(raw_land),
            ],
            check=True,
        )
        subprocess.run(
            [
                'ffmpeg', '-v', 'error',
                '-display_rotation:v:0', '90',
                '-i', str(raw_land),
                '-c', 'copy', '-y', str(rot_portrait),
            ],
            check=True,
        )

        # Omit width/height so upright dimensions are derived from preferredTransform + probe.
        res = vc.generate_alpha_matte(
            rot_portrait,
            start=0.2,
            end=0.8,
            data_dir=self.data_dir,
            width=None,
            height=None,
            fps=30,
            quality='balanced',
        )
        self.assertFalse(res['cached'])
        self.assertEqual(res['width'], 720)
        self.assertEqual(res['height'], 1280)
        self.assertAlmostEqual(res['duration_sec'], 0.6, delta=0.05)

        stream = _ffprobe_stream(Path(res['matte_path']))
        self.assertEqual(stream['width'], 720)
        self.assertEqual(stream['height'], 1280)
        self.assertAlmostEqual(_parse_rate(stream['r_frame_rate']), 30.0, delta=0.05)
        self.assertEqual(int(stream['nb_frames']), 18)


if __name__ == '__main__':
    unittest.main()
