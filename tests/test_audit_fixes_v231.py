"""v2.3.1 第四轮审计最小修复回归测试（CI / 导线 FRAC / IntLib / 原生 PCB / BOM / MCP / 共享模块）。"""

import hashlib
import importlib.util
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest import mock
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
PCB = ROOT / 'skills/ad-pcb/scripts'
PSIM = ROOT / 'skills/psim-simulation/scripts'
for _p in (str(AD), str(PCB)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bom_export  # noqa: E402
import check_layout  # noqa: E402
import library_resolver  # noqa: E402
import native_pcb  # noqa: E402
import pcb_ingest  # noqa: E402
import pcb_review  # noqa: E402
import plan_tools  # noqa: E402
import schdoc  # noqa: E402
import tidy_wires  # noqa: E402

CFB_MAGIC = bytes.fromhex('D0CF11E0A1B11AE1')


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _codes(report):
    return {f['code'] for f in report['findings']}


def _ir(**overrides):
    base = {
        'board': {'width_mm': 100, 'height_mm': 80, 'layers': 4, 'copper_oz': 2.0},
        'zones': [],
        'slots': [],
        'components': [],
        'tracks': [],
        'vias': [],
        'net_zones': {},
        'drc_violations': [],
    }
    base.update(overrides)
    return base


class CiPython310Tests(unittest.TestCase):
    def test_v230_font_fallback_test_guarded_by_pillow(self):
        lines = (ROOT / 'tests/test_audit_fixes_v230.py').read_text(encoding='utf-8').splitlines()
        idx = next(i for i, ln in enumerate(lines) if 'def test_r1_m6_font_fallback_cjk_and_symbols' in ln)
        decorator = next(ln for ln in reversed(lines[:idx]) if ln.strip())
        self.assertIn('@unittest.skipUnless', decorator)
        self.assertIn("find_spec('PIL') is not None", decorator)


class WireFracTests(unittest.TestCase):
    def test_tidy_preserves_frac_and_merges_overlap(self):
        records = [
            {'RECORD': '0', 'HEADER': 'x'},
            {
                'RECORD': '27',
                'LINEWIDTH': '1',
                'COLOR': '8388608',
                'LOCATIONCOUNT': '2',
                'X1': '80',
                'X1_FRAC': '75000',
                'Y1': '150',
                'X2': '100',
                'X2_FRAC': '75000',
                'Y2': '150',
            },
            {
                'RECORD': '27',
                'LINEWIDTH': '1',
                'COLOR': '8388608',
                'LOCATIONCOUNT': '2',
                'X1': '100',
                'X1_FRAC': '75000',
                'Y1': '150',
                'X2': '120',
                'X2_FRAC': '75000',
                'Y2': '150',
            },
        ]
        wires = [r for r in tidy_wires.tidy(records) if r.get('RECORD') == '27']
        self.assertEqual(len(wires), 1)
        self.assertEqual(
            (wires[0]['X1'], wires[0]['X1_FRAC'], wires[0]['X2'], wires[0]['X2_FRAC']),
            ('80', '75000', '120', '75000'),
        )
        self.assertEqual((wires[0]['Y1'], wires[0]['Y2']), ('150', '150'))

    def test_tidy_reports_zero_length_wire(self):
        records = [
            {'RECORD': '0', 'HEADER': 'x'},
            {
                'RECORD': '27',
                'LINEWIDTH': '1',
                'COLOR': '8388608',
                'LOCATIONCOUNT': '2',
                'X1': '100',
                'Y1': '100',
                'X2': '100',
                'Y2': '100',
            },
        ]
        warnings = []
        kept = tidy_wires.tidy(records, warnings=warnings)
        self.assertEqual([r for r in kept if r.get('RECORD') == '27'], [])
        self.assertEqual(len(warnings), 1)
        self.assertIn('零长度', warnings[0])

    def test_import_records_keeps_frac_geometry(self):
        sheet = schdoc.Sheet()
        records = sheet.records
        records.append(
            {
                'RECORD': '27',
                'LINEWIDTH': '1',
                'COLOR': '8388608',
                'LOCATIONCOUNT': '2',
                'X1': '80',
                'X1_FRAC': '75000',
                'Y1': '150',
                'X2': '120',
                'X2_FRAC': '75000',
                'Y2': '150',
            }
        )
        records.append(
            {
                'RECORD': '25',
                'LOCATION.X': '120',
                'LOCATION.X_FRAC': '75000',
                'LOCATION.Y': '150',
                'TEXT': 'VOUT',
            }
        )
        records.append(
            {
                'RECORD': '17',
                'LOCATION.X': '80',
                'LOCATION.X_FRAC': '75000',
                'LOCATION.Y': '150',
                'TEXT': 'GND',
                'STYLE': '4',
                'ORIENTATION': '3',
            }
        )
        plan, _ = plan_tools.import_records(records, 'T')
        self.assertEqual(plan['wires'], [[[80.75, 150], [120.75, 150]]])
        self.assertEqual(plan['labels'][0]['at'], [120.75, 150])
        self.assertEqual(plan['power_ports'][0]['at'], [80.75, 150])
        result = check_layout.check_plan(plan)
        floating = {f['code'] for f in result['findings'] if f['code'] in ('LABEL_FLOATING', 'DANGLING_WIRE')}
        self.assertFalse(floating, result['findings'])


class IntLibTests(unittest.TestCase):
    def setUp(self):
        self.records = [
            {
                'RECORD': '1',
                'HEADER': 'Protel for Windows - Schematic Library Editor Binary File Version 5.0',
                'LIBREFERENCE': 'OPAMP',
                'PARTCOUNT': '2',
            },
            {
                'RECORD': '14',
                'OWNERINDEX': '0',
                'LOCATION.X': '0',
                'LOCATION.Y': '-10',
                'CORNER.X': '20',
                'CORNER.Y': '10',
            },
        ]
        self.data = b''.join(schdoc.encode(r) for r in self.records)

    def _cfb_bytes(self, folder, name, payload=b'x'):
        path = Path(folder) / name
        schdoc.write_compound(path, {'Dummy': payload})
        return path.read_bytes()

    def test_intlib_zlib_and_raw_streams(self):
        with tempfile.TemporaryDirectory() as folder:
            raw_sch = self._cfb_bytes(folder, 'inner.SchLib', b'x')
            raw_pcb = self._cfb_bytes(folder, 'inner.PcbLib', b'y')
            self.assertNotEqual(raw_sch, raw_pcb)
            self.assertEqual(raw_sch[:8], CFB_MAGIC)
            for tag, sch_payload, pcb_payload in (
                ('0x02+zlib', b'\x02' + zlib.compress(raw_sch), b'\x02' + zlib.compress(raw_pcb)),
                ('0x00+raw', b'\x00' + raw_sch, b'\x00' + raw_pcb),
                ('direct', raw_sch, raw_pcb),
            ):
                with self.subTest(tag=tag):

                    def fake_read_compound(source, sch_payload=sch_payload, pcb_payload=pcb_payload):
                        if isinstance(source, (bytes, bytearray)):
                            data = bytes(source)
                            if data[:8] != CFB_MAGIC:
                                raise ValueError('不是复合文档（CFB）')
                            if data == raw_sch:
                                return {'OPAMP/Data': self.data}
                            if data == raw_pcb:
                                return {'SOIC-8/Data': b'x', 'FileVersionInfo': b''}
                            raise AssertionError('内层库流解压结果不是原始 CFB')
                        return {'SchLib/0.schlib': sch_payload, 'PCBLib/0.pcblib': pcb_payload}

                    with mock.patch.object(library_resolver, 'read_compound', side_effect=fake_read_compound):
                        symbols, footprints = library_resolver.load_intlib(Path(folder) / 'fake.IntLib')
                self.assertIn('OPAMP', symbols)
                self.assertEqual(footprints, ['SOIC-8'])

    def test_intlib_unknown_tag_is_skipped(self):
        with mock.patch.object(
            library_resolver, 'read_compound', return_value={'SchLib/0.schlib': b'\x09junk', 'PCBLib/0.pcblib': b''}
        ):
            symbols, footprints = library_resolver.load_intlib('fake.IntLib')
        self.assertEqual((symbols, footprints), ({}, []))

    def test_plain_schlib_resolver_unaffected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'plain.SchLib'
            path.write_bytes(b'x')
            with mock.patch.object(library_resolver, 'read_compound', return_value={'OPAMP/Data': self.data}):
                resolver = library_resolver.LibraryResolver([str(path)])
            self.assertIsNotNone(resolver.find_symbol('OPAMP'))
            self.assertEqual(resolver.sources, [str(path)])


class NativePcbTests(unittest.TestCase):
    def test_export_script_escapes_single_quotes(self):
        job = Path("/tmp/O'Brien/ad_pcb_job")
        script = native_pcb.export_pcb_script(job)
        expected = str(job / 'inputs.txt').replace("'", "''")
        self.assertIn(expected, script)
        self.assertNotIn("O'Brien", script)
        self.assertNotIn('__INPUTS__', script)

    def test_export_pas_emits_copper_origin_and_stack(self):
        pas = (ROOT / 'skills/ad-pcb/references/native/ExportPcb.pas').read_text(encoding='utf-8')
        for token in ('COPPER|', 'ORIGIN|', 'LayerStack_V7', 'IntToStr(LayerCount)', 'IntToStr(CopperUm)'):
            self.assertIn(token, pas)
        self.assertNotIn("'|4'", pas)

    def _dump(self, folder, text):
        path = Path(folder) / 'board.txt'
        path.write_text(text, encoding='utf-8')
        return path

    def test_dump_copper_oz_and_origin_normalized(self):
        with tempfile.TemporaryDirectory() as folder:
            dump = self._dump(
                folder,
                '\n'.join(
                    [
                        'META|PCB|C:\\Work\\board.PcbDoc',
                        'BOARD|280|160|4',
                        'COPPER|35',
                        'ORIGIN|100000|50000',
                        'COMP|T1|PQ3220|TopLayer|240.0|100.0|0',
                        'TRACK|HV_BUS_P|TopLayer|120.0|130.0|360.0|130.0|4.0',
                        'VIA|HV_BUS_P|200.0|130.0|0.4|0.8',
                    ]
                ),
            )
            ir = pcb_ingest.ingest_pcb_dump(dump)
        board = ir['board']
        self.assertEqual(board['copper_oz'], 1.0)
        self.assertEqual(board['layers'], 4)
        self.assertFalse(board.get('copper_oz_assumed'))
        self.assertEqual(ir['warnings'], [])
        self.assertEqual(ir['meta']['source_origin_mm'], [100.0, 50.0])
        comp = ir['components'][0]
        self.assertEqual((comp['x_mm'], comp['y_mm']), (140.0, 50.0))
        track = ir['tracks'][0]
        self.assertEqual((track['x1_mm'], track['y1_mm'], track['x2_mm'], track['y2_mm']), (20.0, 80.0, 260.0, 80.0))
        rep = pcb_review.review_pcb(ir)
        codes = _codes(rep)
        self.assertNotIn('PCB_COPPER_TO_EDGE', codes, rep['findings'])
        self.assertFalse(any('距板边仅 -' in f['issue'] for f in rep['findings']))
        # 1oz 铜厚生效：18A 需要约 10.63mm，4mm 走线必须报线宽不足
        narrow = [f for f in rep['findings'] if f['code'] == 'PCB_TRACE_TOO_NARROW']
        self.assertTrue(narrow, rep['findings'])
        self.assertIn('1.0oz', narrow[0]['basis'])

    def test_dump_without_copper_warns_and_review_reports_assumed(self):
        with tempfile.TemporaryDirectory() as folder:
            dump = self._dump(folder, 'BOARD|100|80|4\nCOMP|R1|0402|TopLayer|50|40|0\n')
            ir = pcb_ingest.ingest_pcb_dump(dump)
        self.assertEqual(ir['board']['copper_oz'], 2.0)
        self.assertTrue(ir['board']['copper_oz_assumed'])
        self.assertTrue(ir['warnings'])
        rep = pcb_review.review_pcb(ir)
        found = [f for f in rep['findings'] if f['code'] == 'PCB_COPPER_OZ_ASSUMED']
        self.assertTrue(found)
        self.assertEqual(found[0]['severity'], '提示')

    def test_review_handles_non_zero_board_origin_fields(self):
        ir = _ir(
            board={
                'width_mm': 280,
                'height_mm': 160,
                'layers': 4,
                'copper_oz': 2.0,
                'min_x_mm': 100,
                'min_y_mm': 50,
            },
            components=[{'ref': 'R1', 'x_mm': 240, 'y_mm': 100, 'width_mm': 10, 'height_mm': 10, 'layer': 'Top'}],
            tracks=[
                {
                    'net': 'HV_BUS_P',
                    'layer': 'Top',
                    'x1_mm': 120,
                    'y1_mm': 80,
                    'x2_mm': 360,
                    'y2_mm': 80,
                    'width_mm': 8.0,
                }
            ],
        )
        rep = pcb_review.review_pcb(ir)
        self.assertNotIn('PCB_COPPER_TO_EDGE', _codes(rep), rep['findings'])
        self.assertNotIn('PCB_PART_OUTSIDE_BOARD', _codes(rep), rep['findings'])

    def test_drc_violations_fail_review(self):
        clean = pcb_review.review_pcb(_ir())
        self.assertTrue(clean['summary']['passed'])
        noisy = pcb_review.review_pcb(
            _ir(drc_violations=[{'rule': 'Clearance Constraint', 'level': 'Error', 'detail': 'Gap < 0.2mm'}])
        )
        self.assertFalse(noisy['summary']['passed'])
        self.assertGreaterEqual(noisy['summary']['must_fix'], 1)
        self.assertIn('PCB_DRC_VIOLATION', _codes(noisy))
        self.assertEqual(len(noisy['drc_violations']), 1)


class BomTests(unittest.TestCase):
    def _parts(self):
        full = {
            'footprint': '0402',
            'mpn': 'M2',
            'manufacturer': 'Y',
            'voltage_rating': '50V',
            'power_rating': '0.1W',
        }
        return [
            dict(full, kind='R', ref='R1', value='10k', sheet='S1'),
            dict(full, kind='R', ref='R1', value='10k', sheet='S1'),
            dict(full, kind='C', ref='C1', value='100nF', sheet='S1', current_rating='1A', description='cap A'),
            dict(full, kind='C', ref='C2', value='100nF', sheet='S1', current_rating='1A', description='cap B'),
            dict(full, kind='R', ref='R1', value='10k', sheet='S2'),
            {
                'kind': 'R',
                'ref': 'R9',
                'value': '0R',
                'footprint': '0402',
                'dnp': True,
                'manufacturer': 'Y',
                'voltage_rating': '50V',
                'power_rating': '0.1W',
                'sheet': 'S1',
            },
        ]

    def test_duplicate_refdes_and_dnp_rules(self):
        errors = bom_export.check_bom_completeness(self._parts())
        dups = [e for e in errors if e['code'] == 'BOM_DUPLICATE_REF']
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0]['ref'], 'R1')
        self.assertEqual(dups[0]['count'], 3)
        self.assertFalse(any(e['ref'] == 'R9' for e in errors))

    def test_export_excludes_dnp_from_qty_and_docstring_matches_key(self):
        doc = bom_export.export_bom_xlsx.__doc__ or ''
        for field in ('value', 'footprint', 'mpn', 'manufacturer', 'voltage_rating', 'current_rating', 'power_rating'):
            self.assertIn(field, doc)
        self.assertIn('description', doc)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'bom.xlsx'
            info = bom_export.export_bom_xlsx(self._parts(), out)
            self.assertEqual(info['total_parts'], 6)
            self.assertEqual(info['dnp_parts'], 1)
            sheet1 = zipfile.ZipFile(out).read('xl/worksheets/sheet1.xml').decode('utf-8')
        qtys = [int(q) for q in re.findall(r'<c r="C\d+"[^>]*><v>(\d+)</v>', sheet1)]
        self.assertTrue(qtys)
        self.assertNotIn(2, qtys)  # 去掉重复位号后的合计里不含 DNP 件（R1×3 的行数量=3，不是 4）
        self.assertIn(3, qtys)
        self.assertNotIn(4, qtys)


class McpDescriptionTests(unittest.TestCase):
    def test_descriptions_match_implementation(self):
        ad_tools = {t['name']: t['description'] for t in _load_module('mcp_ad_v231', AD / 'mcp_tools.py').TOOLS}
        pcb_tools = {t['name']: t['description'] for t in _load_module('mcp_pcb_v231', PCB / 'mcp_tools.py').TOOLS}
        self.assertNotIn('re-routed orthogonally', ad_tools['ad_edit'])
        self.assertIn('unchanged', ad_tools['ad_edit'])
        self.assertNotIn('DRC', pcb_tools['pcb_export'])
        self.assertIn('SVG', pcb_tools['pcb_render'])
        self.assertIn('PNG', pcb_tools['pcb_render'])
        self.assertIn('JSON/XLSX/DOCX/SVG/PNG', pcb_tools['pcb_review'])
        for desc in list(ad_tools.values()) + list(pcb_tools.values()):
            self.assertLessEqual(len(desc), 1024)


class SharedModuleParityTests(unittest.TestCase):
    SHARED = (
        'canvas.py',
        'font_support.py',
        'capture.py',
        'compare_results.py',
        'deliver.py',
        'mcp_server.py',
        'native_discovery.py',
        'native_job.py',
        'office_export.py',
        'params_sync.py',
        'reference_designs.py',
        'review_emf_text.py',
    )

    def test_shared_modules_byte_identical(self):
        for name in self.SHARED:
            digests = {
                hashlib.sha256((folder / name).read_bytes()).hexdigest()
                for folder in (AD, PCB, PSIM)
                if (folder / name).is_file()
            }
            self.assertEqual(len(digests), 1, name)


class DocAlignmentTests(unittest.TestCase):
    def test_docs_do_not_claim_old_render_style(self):
        pcb_skill = (ROOT / 'skills/ad-pcb/SKILL.md').read_text(encoding='utf-8')
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.assertNotIn('高对比 SVG/PNG', pcb_skill)
        self.assertNotIn('高对比 SVG/PNG', readme)
        self.assertIn('dnp', (ROOT / 'skills/ad-schematic/SKILL.md').read_text(encoding='utf-8'))
        self.assertIn('## [2.3.1] - 2026-12-30', (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
