"""v2.5.0 回归测试（跨平台，无需 AD/PSIM/KiCad）：--version 与离线 PNG 的缩放/DPI 选项。"""

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
PCB = ROOT / 'skills/ad-pcb/scripts'
PSIM = ROOT / 'skills/psim-simulation/scripts'
HAS_PIL = importlib.util.find_spec('PIL') is not None
if str(AD) not in sys.path:
    sys.path.insert(0, str(AD))


@unittest.skipIf(shutil.which('node') is None, 'Node 未安装')
class CliVersion(unittest.TestCase):
    def test_cli_version_matches_package_json(self):
        pkg = json.loads((ROOT / 'package.json').read_text(encoding='utf-8'))
        expected = {'name': pkg['name'], 'version': pkg['version']}
        cli = ['node', str(ROOT / 'bin' / 'cli.mjs')]
        for args in (['--version'], ['-V'], ['ad', '--version'], ['pcb', '--version'], ['psim', '--version']):
            with self.subTest(args=args):
                done = subprocess.run(cli + args, capture_output=True, text=True, check=False)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(json.loads(done.stdout), expected)


class NativeVersion(unittest.TestCase):
    def test_all_native_scripts_print_version_json(self):
        pkg = json.loads((ROOT / 'package.json').read_text(encoding='utf-8'))
        expected = {'name': pkg['name'], 'version': pkg['version']}
        for script in ('native_ad.py', 'native_pcb.py', 'native_psim.py'):
            path = next(ROOT.glob(f'skills/*/scripts/{script}'))
            with self.subTest(script=script):
                done = subprocess.run(
                    [sys.executable, str(path), '--version'], capture_output=True, text=True, check=False
                )
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(json.loads(done.stdout), expected)


class PngOptionValidation(unittest.TestCase):
    def test_png_output_options(self):
        from canvas import png_output_options

        self.assertEqual(png_output_options(None, False, 96, 1600), (1.0, 96))
        self.assertEqual(png_output_options(2, False, 96, 1600), (2.0, 96))
        factor, dpi = png_output_options(None, True, 300, 1600)
        self.assertAlmostEqual(factor, 3840 / 1600)
        self.assertEqual(dpi, 300)
        for bad in (71, 601, 0, True, '96'):
            with self.assertRaises(ValueError):
                png_output_options(None, False, bad, 1600)
        for bad in (0, -1, 21):
            with self.assertRaises(ValueError):
                png_output_options(bad, False, 96, 1600)
        with self.assertRaises(ValueError):
            png_output_options(None, True, 96, None)

    def test_scaled_draw_multiplies_coordinates_and_widths(self):
        from canvas import ScaledDraw

        class Recorder:
            def __init__(self):
                self.calls = []

            def __getattr__(self, name):
                def call(*args, **kwargs):
                    self.calls.append((name, args, kwargs))

                return call

        recorder = Recorder()
        draw = ScaledDraw(recorder, 2.5)
        draw.line([(1, 2), (3, 4)], fill='#000', width=2)
        draw.rectangle([1, 1, 3, 3], outline='#111', width=1)
        draw.rounded_rectangle([0, 0, 10, 10], radius=2, fill='#fff', width=1)
        draw.ellipse([2, 2, 4, 4], fill='#222', width=1)
        draw.text((5, 6), 'hi', fill='#000', stroke_width=2)
        self.assertEqual(recorder.calls[0][1][0], [(2.5, 5.0), (7.5, 10.0)])
        self.assertEqual(recorder.calls[0][2]['width'], 5)
        self.assertEqual(recorder.calls[1][1][0], [2.5, 2.5, 7.5, 7.5])
        self.assertEqual(recorder.calls[2][2]['radius'], 5.0)
        self.assertEqual(recorder.calls[3][1][0], [5.0, 5.0, 10.0, 10.0])
        self.assertEqual(recorder.calls[4][1][0], (12.5, 15.0))
        self.assertEqual(recorder.calls[4][2]['stroke_width'], 5)


@unittest.skipUnless(HAS_PIL, '需要 Pillow 生成 PNG')
class OfflinePngOptions(unittest.TestCase):
    def _run(self, script, *args):
        return subprocess.run(
            [sys.executable, str(script), *map(str, args)], capture_output=True, text=True, check=False, cwd=ROOT
        )

    @staticmethod
    def _png(path):
        from PIL import Image

        with Image.open(path) as image:
            dpi = image.info.get('dpi')
            return image.size, dpi

    def assertPng(self, path, size, dpi):
        actual, actual_dpi = self._png(path)
        self.assertEqual(actual, size)
        self.assertIsNotNone(actual_dpi, f'{path} 没有 dpi 元数据')
        self.assertAlmostEqual(actual_dpi[0], dpi, delta=0.05)
        self.assertAlmostEqual(actual_dpi[1], dpi, delta=0.05)

    def test_waveforms_options(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            csv = work / 'wave.csv'
            rows = ['Time,Vout'] + [f'{i * 1e-4:.4f},{i * 0.5:.4f}' for i in range(12)]
            csv.write_text('\n'.join(rows) + '\n', encoding='utf-8')
            script = PSIM / 'native_psim.py'

            done = self._run(script, 'waveforms', csv, work / 'default')
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads(done.stdout)['plot_pixels'], [1600, 338])
            self.assertPng(work / 'default/waveforms.png', (1600, 338), 96)

            done = self._run(script, 'waveforms', csv, work / 'scaled', '--scale', 2, '--dpi', 300)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertPng(work / 'scaled/waveforms.png', (3200, 676), 300)

            done = self._run(script, 'waveforms', csv, work / 'fourk', '--4k')
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertPng(work / 'fourk/waveforms.png', (3840, 811), 96)

            done = self._run(script, 'waveforms', csv, work / 'svg', '--svg', '--scale', 2, '--dpi', 300)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertFalse((work / 'svg/waveforms.png').exists())
            head = (work / 'svg/waveforms.svg').read_text(encoding='utf-8')[:120]
            self.assertIn('width="1600" height="338"', head)

            for args in (('--dpi', 601), ('--scale', 0), ('--scale', 2, '--4k')):
                with self.subTest(args=args):
                    bad = self._run(script, 'waveforms', csv, work / 'bad', *args)
                    self.assertNotEqual(bad.returncode, 0)

    def test_sweep_options(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            script = PSIM / 'native_psim.py'
            done = self._run(script, 'sweep', work / 'default', '--count', 4)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertPng(work / 'default/sweep_efficiency_est.png', (1000, 640), 96)

            done = self._run(script, 'sweep', work / 'scaled', '--count', 4, '--scale', 2, '--dpi', 300)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertPng(work / 'scaled/sweep_efficiency_est.png', (2000, 1280), 300)

            done = self._run(script, 'sweep', work / 'fourk', '--count', 4, '--4k')
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertPng(work / 'fourk/sweep_efficiency_est.png', (3840, 2458), 96)
            for name in ('default', 'scaled', 'fourk'):
                head = (work / name / 'sweep_efficiency_est.svg').read_text(encoding='utf-8')[:120]
                self.assertIn('width="1000" height="640"', head, name)

    def test_pcb_review_and_render_options(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            script = PCB / 'native_pcb.py'
            good = ROOT / 'skills/ad-pcb/assets/charger-7kw/pcb-good.json'

            done = self._run(script, 'review', good, work / 'default', '--fab', 'jlcpcb-4l-2oz')
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertPng(work / 'default/pcb_review_preview.png', (1872, 1281), 96)
            head = (work / 'default/pcb_review_preview.svg').read_text(encoding='utf-8')[:120]
            self.assertIn('width="1560" height="1068"', head)

            done = self._run(
                script, 'review', good, work / 'scaled', '--fab', 'jlcpcb-4l-2oz', '--scale', 2, '--dpi', 300
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertPng(work / 'scaled/pcb_review_preview.png', (3744, 2562), 300)
            head = (work / 'scaled/pcb_review_preview.svg').read_text(encoding='utf-8')[:120]
            self.assertIn('width="1560" height="1068"', head)

            done = self._run(script, 'review', good, work / 'fourk', '--fab', 'jlcpcb-4l-2oz', '--4k', '--dpi', 300)
            self.assertEqual(done.returncode, 0, done.stderr)
            size, dpi = self._png(work / 'fourk/pcb_review_preview.png')
            self.assertEqual(size[0], 3840)
            self.assertAlmostEqual(size[1] / size[0], 1281 / 1872, delta=0.002)
            self.assertAlmostEqual(dpi[0], 300, delta=0.05)

            done = self._run(script, 'render', good, work / 'render.png')
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertPng(work / 'render.png', (1560, 1068), 96)

            done = self._run(script, 'render', good, work / 'render2.png', '--scale', 2, '--dpi', 300)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertPng(work / 'render2.png', (3120, 2136), 300)

            done = self._run(script, 'render', good, work / 'render4k.png', '--4k')
            self.assertEqual(done.returncode, 0, done.stderr)
            size, _ = self._png(work / 'render4k.png')
            self.assertEqual(size[0], 3840)
            self.assertGreater(size[1], 2600)

            done = self._run(script, 'render', good, work / 'render.svg', '--scale', 2, '--dpi', 300)
            self.assertEqual(done.returncode, 0, done.stderr)
            head = (work / 'render.svg').read_text(encoding='utf-8')[:120]
            self.assertIn('width="1560" height="1068"', head)

    def test_preflight_preview_options(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            script = AD / 'native_ad.py'
            plan = ROOT / 'skills/ad-schematic/assets/rc-filter-plan.json'

            done = self._run(script, 'preflight', plan, work / 'default')
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertPng(work / 'default/RC_Filter.preview.png', (908, 518), 96)

            done = self._run(script, 'preflight', plan, work / 'scaled', '--scale', 2, '--dpi', 300)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertPng(work / 'scaled/RC_Filter.preview.png', (1816, 1036), 300)

            done = self._run(script, 'preflight', plan, work / 'fourk', '--4k', '--dpi', 300)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertPng(work / 'fourk/RC_Filter.preview.png', (3840, 2191), 300)

            bad = self._run(script, 'preflight', plan, work / 'bad', '--dpi', 700)
            self.assertNotEqual(bad.returncode, 0)


if __name__ == '__main__':
    unittest.main()
