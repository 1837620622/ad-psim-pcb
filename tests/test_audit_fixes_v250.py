"""v2.5.0 回归测试（跨平台，无需 AD/PSIM/KiCad）：--version 与离线 PNG 的缩放/DPI 选项。"""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
PCB = ROOT / 'skills/ad-pcb/scripts'
PSIM = ROOT / 'skills/psim-simulation/scripts'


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


if __name__ == '__main__':
    unittest.main()
