"""AD 电力电子符号、6 套子电路模板、9 页层次图、BOM 与 SheetEntry 100mil 编解码测试。"""

import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
if str(AD) not in sys.path:
    sys.path.insert(0, str(AD))

import bom_export  # noqa: E402
import native_ad  # noqa: E402
import schdoc  # noqa: E402
import symbols  # noqa: E402


def _load_ad_check_layout():
    spec = importlib.util.spec_from_file_location('ad_check_layout', AD / 'check_layout.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ad_check_layout = _load_ad_check_layout()

GOOD_7KW = ROOT / 'skills/ad-schematic/assets/charger-7kw/good-plan.json'
TEMPLATES_DIR = ROOT / 'skills/ad-schematic/assets/templates'
RC_PLAN = ROOT / 'skills/ad-schematic/assets/rc-filter-plan.json'
RC_SHA256 = 'bd8a32b1df5075a3ebedfcc4c89ce5359bd79a0842b54bbfa27505f85180cedc'


class AdPowerAndHierarchyTests(unittest.TestCase):
    def test_power_symbol_kinds_exist_and_stay_on_10mil_grid(self):
        self.assertGreaterEqual(len(symbols.POWER_KINDS), 10)
        for kind in sorted(symbols.POWER_KINDS):
            sheet = schdoc.Sheet(size=(600, 400))
            part = {'kind': kind, 'ref': 'X1', 'value': kind, 'at': [200, 200]}
            if kind == 'sic_mosfet':
                part['kelvin'] = True
            elif kind == 'transformer':
                part['primaries'] = 1
                part['secondaries'] = 1
            _, pins = symbols.add_power_symbol(sheet, part)
            self.assertTrue(pins, f'{kind} 应至少生成 1 个引脚')
            for pid, pos in pins.items():
                x, y = pos
                self.assertEqual((x % 10, y % 10), (0, 0), f'{kind} 引脚 {pid} 离 10mil 栅格: {(x, y)}')

    def test_all_six_templates_pass_strict_check(self):
        files = sorted(TEMPLATES_DIR.glob('*.json'))
        self.assertEqual(len(files), 6)
        for tpl in files:
            with self.subTest(template=tpl.name):
                plan = json.loads(tpl.read_text(encoding='utf-8'))
                result = ad_check_layout.check_plan(plan)
                self.assertEqual(result['summary']['errors'], 0, result['findings'])
                self.assertEqual(result['summary']['warnings'], 0, result['findings'])

    def test_7kw_9_sheet_preflight_create_and_bom(self):
        plan = json.loads(GOOD_7KW.read_text(encoding='utf-8'))
        self.assertEqual(len(plan.get('sheets') or []), 11)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'proj'
            created = native_ad.create(plan, out)
            self.assertTrue(created.get('project') or (out / f'{plan["name"]}.PrjPcb').is_file())
            sch_files = list(out.glob('*.SchDoc'))
            self.assertEqual(len(sch_files), 11)
            # 校验 Top.SchDoc 中 RECORD=16 SheetEntry 的 DISTANCEFROMTOP 为 100mil 单位
            top_records = schdoc.read(out / 'Top.SchDoc')
            entries = [r for r in top_records if r.get('RECORD') == '16']
            self.assertTrue(entries, 'Top.SchDoc 应包含 RECORD=16 SheetEntry')
            for rec in entries:
                self.assertIn('DISTANCEFROMTOP', rec)
                dist_100mil = int(rec['DISTANCEFROMTOP'])
                self.assertGreaterEqual(dist_100mil, 0)
                self.assertLess(dist_100mil, 100, f'DISTANCEFROMTOP 疑似未按 100mil 单位编码: {rec}')
            all_parts = [p for s in plan['sheets'] for p in s.get('parts', [])]
            bom_path = Path(folder) / 'bom.xlsx'
            bom_result = bom_export.export_bom_xlsx(all_parts, bom_path)
            self.assertTrue(bom_path.is_file())
            self.assertGreater(bom_result['unique_lines'], 20)
            self.assertEqual(bom_result['total_parts'], 172)

    def test_batch_export_prjpcb_invokes_single_ad_session(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            proj_dir = root / 'proj'
            out_dir = root / 'out'
            proj_dir.mkdir()
            (proj_dir / 'Top.SchDoc').write_bytes(b'top')
            (proj_dir / 'Sub1.SchDoc').write_bytes(b'sub1')
            prj = proj_dir / 'Demo.PrjPcb'
            prj.write_text(
                '[Design]\r\nVersion=1.0\r\n[Document1]\r\nDocumentPath=Top.SchDoc\r\n'
                '[Document2]\r\nDocumentPath=Sub1.SchDoc\r\n',
                encoding='utf-8-sig',
            )
            captured = {}

            def fake_invoke(_exe, _script, proc, job, _timeout):
                captured['proc'] = proc
                lines = (job / 'inputs.txt').read_text(encoding='utf-16').splitlines()
                captured['lines'] = lines
                for line in lines:
                    _, dst = line.split('|', 1)
                    Path(dst).write_bytes(b'emf-stub')
                return 'Complete'

            fake_finalize = lambda raw, fld, stem, dpi, orig: {  # noqa: E731
                'emf': str(fld / f'{stem}.emf'),
                'native_original': str(orig),
                'graphics_unchanged': True,
                'text_review': {
                    'passed': True,
                    'text_count': 1,
                    'overlaps': [],
                    'outside': [],
                    'text_line_conflicts': [],
                },
            }
            with (
                mock.patch.object(native_ad, 'invoke', side_effect=fake_invoke) as mocked,
                mock.patch.object(native_ad, '_finalize_emf_and_png', side_effect=fake_finalize),
            ):
                res = native_ad.export(Path('X2.EXE'), prj, out_dir, 60, 35)
            self.assertEqual(mocked.call_count, 1)
            self.assertEqual(captured['proc'], 'ExportSchematic')
            self.assertEqual(len(captured['lines']), 2)
            self.assertTrue(res['batch'])
            self.assertTrue(res['passed'])
            self.assertEqual(res['sheet_count'], 2)
            self.assertEqual(res['passed_count'], 2)
            self.assertTrue(res['text_review']['passed'])
            report = json.loads((out_dir / 'batch-export-report.json').read_text(encoding='utf-8'))
            self.assertEqual([s['sheet'] for s in report['sheets']], ['Top.SchDoc', 'Sub1.SchDoc'])

    def test_rc_filter_sha256_remains_frozen(self):
        plan = json.loads(RC_PLAN.read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as folder:
            result = native_ad.create(plan, folder)
            actual = hashlib.sha256(Path(result['schematic']).read_bytes()).hexdigest()
            self.assertEqual(actual, RC_SHA256)


if __name__ == '__main__':
    unittest.main()
