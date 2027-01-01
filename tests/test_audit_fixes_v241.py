"""v2.4.1 回归测试（跨平台，无需 AD/PSIM/KiCad）：CLI install 自动识别 ~/.zcode 与插件清单。"""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipIf(shutil.which('node') is None, 'Node 未安装')
class CliInstallWithZcode(unittest.TestCase):
    def test_install_detects_zcode_and_check_passes(self):
        cli = ['node', str(ROOT / 'bin' / 'cli.mjs')]
        with tempfile.TemporaryDirectory() as home:
            Path(home, '.zcode').mkdir()
            installed = subprocess.run([*cli, 'install', '--home', home], capture_output=True, check=False)
            self.assertEqual(installed.returncode, 0, installed.stderr.decode('utf-8', 'replace'))
            report = json.loads(installed.stdout.decode('utf-8'))
            self.assertTrue(report['passed'])
            folders = {Path(entry['entry']).parent.relative_to(home).as_posix() for entry in report['entries']}
            self.assertEqual(folders, {'.agents/skills', '.claude/skills', '.zcode/skills'})
            checked = subprocess.run([*cli, 'check', '--home', home], capture_output=True, check=False)
            self.assertEqual(checked.returncode, 0, (checked.stdout + checked.stderr).decode('utf-8', 'replace'))
            self.assertTrue(json.loads(checked.stdout.decode('utf-8'))['passed'])
            removed = subprocess.run([*cli, 'uninstall', '--home', home], capture_output=True, check=False)
            self.assertEqual(removed.returncode, 0, removed.stderr.decode('utf-8', 'replace'))
            self.assertFalse(Path(home, '.zcode/skills/ad-schematic').exists())


class PluginManifest(unittest.TestCase):
    def test_plugin_manifest_is_packaged_and_spdx_licensed(self):
        package = json.loads((ROOT / 'package.json').read_text(encoding='utf-8'))
        plugin = json.loads((ROOT / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))
        self.assertEqual(plugin['version'], package['version'])
        self.assertEqual(plugin['license'], 'LicenseRef-Proprietary')
        self.assertIn('Proprietary', plugin['description'])
        self.assertIn('.claude-plugin/plugin.json', package['files'])


if __name__ == '__main__':
    unittest.main()
