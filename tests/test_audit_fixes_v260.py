"""v2.6.0 回归测试：内置中文字体、逐字符缺字报警与打包分发（跨平台，无需 AD/PSIM/KiCad）。"""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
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
FONT_DIR = ROOT / 'skills/ad-schematic/assets/fonts'
FONT_FILE = FONT_DIR / 'SourceHanSansSC-Regular.otf'
LICENSE_FILE = FONT_DIR / 'LICENSE.txt'
BUNDLED_SHA256 = 'f1d8611151880c6c336aabeac4640ef434fa13cbfbf1ffe82d0a71b2a5637256'
RELEASE_ASSET_SHA256 = 'ef7364f7ac2564be1ae9c1d74276de2653fe38b73449070398c4fc0b7e032ff1'
RARE_CHAR = '\U00020000'  # CJK 扩展 B「𠀀」：内置思源黑体没有这个字形
HAS_PIL = importlib.util.find_spec('PIL') is not None
for _path in (str(AD), str(PCB), str(PSIM)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import canvas  # noqa: E402
import font_support  # noqa: E402


class NoCjkEnvironment:
    """模拟没有安装任何 CJK 系统字体的机器：清空候选项，内置字体查找保持原样。"""

    def __enter__(self):
        self.files = dict(canvas.FONT_FILES)
        self.faces = dict(canvas.FACES)
        canvas.FONT_FILES['cjk'] = ()
        canvas.FACES['cjk'] = ()
        canvas._FACES_CACHE.clear()
        self.waveforms = sys.modules.get('waveforms')
        self.cjk_fonts = getattr(self.waveforms, 'CJK_FONTS', None)
        if self.waveforms is not None and hasattr(self.waveforms, 'CJK_FONTS'):
            self.waveforms.CJK_FONTS = ()
        font_support.reset_warning_cache()
        return self

    def __exit__(self, *exc):
        canvas.FONT_FILES.clear()
        canvas.FONT_FILES.update(self.files)
        canvas.FACES.clear()
        canvas.FACES.update(self.faces)
        canvas._FACES_CACHE.clear()
        if self.waveforms is not None and hasattr(self.waveforms, 'CJK_FONTS'):
            self.waveforms.CJK_FONTS = self.cjk_fonts
        font_support.reset_warning_cache()
        return False


class BundledFontAsset(unittest.TestCase):
    def test_bundled_font_license_are_pinned_and_stored_once(self):
        copies = [
            path
            for path in ROOT.rglob('SourceHanSansSC-Regular.otf')
            if '.git' not in path.parts and 'tests' not in path.parts
        ]
        self.assertEqual(copies, [FONT_FILE])
        self.assertEqual(FONT_FILE.stat().st_size, 16_529_832)
        self.assertEqual(hashlib.sha256(FONT_FILE.read_bytes()).hexdigest(), BUNDLED_SHA256)
        self.assertEqual(
            hashlib.sha256(LICENSE_FILE.read_bytes()).hexdigest(),
            'fcac737e761ec63dbfbdce11030a1780161920d80315edba9c8beff1c2bac5a2',
        )
        self.assertIn('SIL OPEN FONT LICENSE Version 1.1', LICENSE_FILE.read_text(encoding='utf-8'))
        manifest = (FONT_DIR / 'README.md').read_text(encoding='utf-8')
        self.assertIn(RELEASE_ASSET_SHA256, manifest)
        self.assertIn(BUNDLED_SHA256, manifest)
        self.assertIn('09_SourceHanSansSC.zip', manifest)
        self.assertIn('2.005R', manifest)

    def test_font_support_copies_are_byte_identical(self):
        digests = {hashlib.sha256((folder / 'font_support.py').read_bytes()).hexdigest() for folder in (AD, PCB, PSIM)}
        self.assertEqual(len(digests), 1)


@unittest.skipUnless(HAS_PIL, 'Pillow 未安装（Python 3.10 无法安装 Pillow 13）')
class BundledFontCoverage(unittest.TestCase):
    def test_bundled_font_covers_gb2312_symbols_and_skill_text(self):
        from PIL import ImageFont

        font = ImageFont.truetype(str(font_support.bundled_font_path()), 16)
        hanzi = [
            bytes([hi, lo]).decode('gb2312')
            for hi in range(0xB0, 0xF8)
            for lo in range(0xA1, 0xFF)
            if bytes([hi, lo]).decode('gb2312', errors='ignore')
        ]
        level1 = [
            bytes([hi, lo]).decode('gb2312')
            for hi in range(0xB0, 0xD8)
            for lo in range(0xA1, 0xFF)
            if bytes([hi, lo]).decode('gb2312', errors='ignore')
        ]
        self.assertEqual(len(hanzi), 6763)
        self.assertEqual(len(level1), 3755)
        self.assertEqual(font_support.missing_chars(font, ''.join(hanzi)), [])
        self.assertEqual(len(hanzi) - len(level1), 3008)
        self.assertEqual(font_support.missing_chars(font, ''.join(chr(code) for code in range(32, 127))), [])
        symbols = '−–—±×÷≥≤°％‰·…“”‘’（）【】《》、。，；：？！￥√✓｜ηΩμ'
        self.assertEqual(font_support.missing_chars(font, symbols), [])
        missing = set()
        for path in (ROOT / 'skills').rglob('*'):
            if not path.is_file() or path.suffix.lower() in {'.otf', '.ttf', '.ttc', '.png', '.pyc', '.xlsx'}:
                continue
            try:
                text = path.read_text(encoding='utf-8')
            except (UnicodeDecodeError, OSError):
                continue
            missing.update(font_support.missing_chars(font, text))
        self.assertEqual(missing, set(), ''.join(sorted(missing)))


@unittest.skipUnless(HAS_PIL, 'Pillow 未安装（Python 3.10 无法安装 Pillow 13）')
class NoSystemCjkRendering(unittest.TestCase):
    def test_pil_font_and_backends_use_bundled_font_without_system_cjk(self):
        from PIL import Image, ImageChops

        with NoCjkEnvironment():
            self.assertEqual(canvas.FONT_FILES['cjk'], ())
            self.assertEqual(canvas.FACES['cjk'], ())
            font = canvas.pil_font(24, 'sans', '输入电压')
            self.assertEqual(Path(font.path).resolve(), FONT_FILE.resolve())
            for char in '输入电压':
                self.assertFalse(font_support.glyph_missing(font, char), char)
            with tempfile.TemporaryDirectory() as folder:
                for renderer in ('gdi', 'pillow'):
                    stderr = io.StringIO()
                    with contextlib.redirect_stderr(stderr):
                        target = Path(folder) / f'{renderer}.png'
                        canvas_obj = canvas.open_canvas(target, 260, 90, 1, '#ffffff', renderer=renderer)
                        canvas_obj.text(10, 30, '输入电压估算', 18, '#000000', 'sans')
                        canvas_obj.text(10, 65, '电感电流 Uout', 14, '#000000', 'sans')
                        canvas_obj.save(target, '#ffffff')
                    coverage = canvas_obj.glyph_coverage()
                    self.assertEqual(coverage['missing_chars'], [], renderer)
                    self.assertIn('bundled', coverage['font_source'], renderer)
                    self.assertNotIn('缺少以下字形', stderr.getvalue(), renderer)
                    with Image.open(target) as image:
                        diff = ImageChops.difference(image.convert('RGB'), Image.new('RGB', image.size, '#ffffff'))
                        self.assertIsNotNone(diff.getbbox(), renderer)

    def test_waveforms_and_sweep_report_bundled_font_without_system_cjk(self):
        import sweep
        import waveforms

        with NoCjkEnvironment():
            self.assertEqual(waveforms.CJK_FONTS, ())
            with tempfile.TemporaryDirectory() as folder:
                work = Path(folder)
                csv = work / 'wave.csv'
                rows = ['Time,输入电压,电感电流'] + [
                    f'{i * 1e-4:.4f},{311 + i:.2f},{5 + 0.1 * i:.2f}' for i in range(24)
                ]
                csv.write_text('\n'.join(rows) + '\n', encoding='utf-8')
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    wave = waveforms.waveforms(csv, work / 'wave', scale=0.5, dpi=96)
                self.assertEqual(wave['glyph_coverage']['missing_chars'], [])
                self.assertIn('bundled', wave['glyph_coverage']['font_source'])
                self.assertEqual(wave['glyph_coverage']['bundled_font'], font_support.BUNDLED_RELATIVE)
                self.assertNotIn('缺少以下字形', stderr.getvalue())
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    out = sweep.run_sweep_matrix(work / 'sweep', max_cases=4, scale=0.5)
                self.assertEqual(out['glyph_coverage']['missing_chars'], [])
                self.assertIn('bundled', out['glyph_coverage']['font_source'])
                self.assertNotIn('缺少以下字形', stderr.getvalue())

    def test_pcb_preview_chinese_title_uses_bundled_font_without_system_cjk(self):
        import pcb_render

        source = ROOT / 'skills/ad-pcb/assets/charger-7kw/pcb-good.json'
        ir = json.loads(source.read_text(encoding='utf-8'))
        ir['board']['name'] = '七千瓦充电模块PCB'
        with NoCjkEnvironment(), tempfile.TemporaryDirectory() as folder:
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                result = pcb_render.render_pcb_png(ir, Path(folder) / 'pcb.png', scale=2)
            coverage = result['glyph_coverage']
            self.assertEqual(coverage['missing_chars'], [])
            self.assertIn('bundled', coverage['font_source'])
            self.assertNotIn('缺少以下字形', stderr.getvalue())
            self.assertTrue(Path(result['render']).is_file())


@unittest.skipUnless(HAS_PIL, 'Pillow 未安装（Python 3.10 无法安装 Pillow 13）')
class MissingGlyphWarning(unittest.TestCase):
    def test_glyph_audit_lists_rare_char_and_writes_stderr(self):
        with NoCjkEnvironment():
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                audit = font_support.GlyphAudit('测试渲染')
                font = canvas.pil_font(20, 'sans', '库存' + RARE_CHAR)
                audit.check(font, '库存' + RARE_CHAR, '测试渲染')
                report = audit.report('测试渲染')
            self.assertEqual(report['missing_chars'], [RARE_CHAR])
            self.assertEqual(report['missing_count'], 1)
            self.assertIn('缺少以下字形', report['warning'])
            self.assertIn(RARE_CHAR, report['warning'])
            self.assertIn('缺少以下字形', stderr.getvalue())
            self.assertIn(RARE_CHAR, stderr.getvalue())

    def test_waveforms_warns_and_records_missing_char(self):
        import waveforms

        with NoCjkEnvironment(), tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            csv = work / 'rare.csv'
            rows = ['Time,库存' + RARE_CHAR] + [f'{i * 1e-4:.4f},{i}' for i in range(24)]
            csv.write_text('\n'.join(rows) + '\n', encoding='utf-8')
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                result = waveforms.waveforms(csv, work / 'out', scale=0.5, dpi=96)
            coverage = result['glyph_coverage']
            self.assertEqual(coverage['missing_chars'], [RARE_CHAR])
            self.assertIn('缺少以下字形', coverage['warning'])
            self.assertIn(RARE_CHAR, stderr.getvalue())
            self.assertIn('缺少以下字形', stderr.getvalue())


class PackagingAndDocs(unittest.TestCase):
    def test_package_files_include_bundled_font_and_manifest(self):
        package = json.loads((ROOT / 'package.json').read_text(encoding='utf-8'))
        self.assertIn('skills/*/assets/fonts/*', package['files'])

    @unittest.skipUnless(shutil.which('npm') or shutil.which('npm.cmd'), 'npm 未安装')
    def test_npm_pack_contains_single_copy_of_font_and_license(self):
        npm = shutil.which('npm') or shutil.which('npm.cmd')
        env = {**os.environ, 'PATH': os.environ.get('PATH', '')}
        done = subprocess.run(
            [npm, 'pack', '--dry-run', '--ignore-scripts', '--json'],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding='utf-8',
            check=False,
            env=env,
            timeout=180,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        data = json.loads(done.stdout)
        package = data[0] if isinstance(data, list) else next(iter(data.values()))
        paths = {entry['path'].replace('\\', '/') for entry in package['files']}
        self.assertIn('skills/ad-schematic/assets/fonts/SourceHanSansSC-Regular.otf', paths)
        self.assertIn('skills/ad-schematic/assets/fonts/LICENSE.txt', paths)
        self.assertIn('skills/ad-schematic/assets/fonts/README.md', paths)
        fonts = [path for path in paths if path.lower().endswith(('.otf', '.ttf', '.ttc'))]
        self.assertEqual(fonts, ['skills/ad-schematic/assets/fonts/SourceHanSansSC-Regular.otf'])
        self.assertIn('skills/ad-schematic/scripts/font_support.py', paths)
        self.assertIn('skills/ad-pcb/scripts/font_support.py', paths)
        self.assertIn('skills/psim-simulation/scripts/font_support.py', paths)

    def test_docs_and_agents_register_font_location(self):
        agents = (ROOT / 'AGENTS.md').read_text(encoding='utf-8')
        self.assertIn('font_support.py', agents)
        self.assertIn('assets/fonts', agents)
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        readme_en = (ROOT / 'README.en.md').read_text(encoding='utf-8')
        self.assertIn('中文字体', readme)
        self.assertIn('Source Han Sans SC', readme)
        self.assertIn('Source Han Sans SC', readme_en)
        self.assertIn('SIL OFL 1.1', readme_en)


if __name__ == '__main__':
    unittest.main()
