"""v2.3.2 深度审计收口回归测试（_FRAC 全链路 / PCB 原点与旋转 / PnP 单位 / DNP 一致性 / 版本号对齐）。"""

import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
PCB = ROOT / 'skills/ad-pcb/scripts'
for _p in (str(AD), str(PCB)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bom_export  # noqa: E402
import check_layout  # noqa: E402
import design_ingest  # noqa: E402
import pcb_ingest  # noqa: E402
import pcb_render  # noqa: E402
import pcb_review  # noqa: E402
import review_engine  # noqa: E402
import schdoc  # noqa: E402
import tidy_wires  # noqa: E402


class AuditFixesV232Tests(unittest.TestCase):
    def test_frac_wire_full_pipeline_check_and_ingest(self):
        """验证 .5 格坐标导线经 schdoc -> tidy_wires -> check_layout -> design_ingest 全链路保持连通且无悬空。"""
        sheet = schdoc.Sheet((400, 300))
        idx = sheet.component(
            'U1',
            'BUF',
            [100, 100, 140, 140],
            [('1', 'IN', 100, 120.5, 2, 4)],
        )
        sheet.wire((60.5, 120.5), (80, 120.5))
        sheet.label(60.5, 120.5, 'SIG_FRAC')
        sheet.records = tidy_wires.tidy(sheet.records)
        # 确保写出的是整数 + _FRAC 拆分，且 check_layout 不报 DANGLING_WIRE
        wire_recs = [r for r in sheet.records if r.get('RECORD') == '27']
        self.assertTrue(any(r.get('Y1_FRAC') == '50000' for r in wire_recs), wire_recs)
        layout, _, _ = check_layout.check_records(sheet.records, grid=10)
        dangling = [f for f in layout['findings'] if f['code'] == 'DANGLING_WIRE']
        self.assertEqual(dangling, [], layout['findings'])
        # 落盘后由 design_ingest 二进制回读，验证引脚 1 已正确接入 SIG_FRAC
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / 'frac_test.SchDoc'
            sheet.save(sp)
            ir = design_ingest.ingest_schdoc_or_prj(sp)
            u1 = next(c for c in ir['components'] if c['ref'] == 'U1')
            self.assertEqual(u1['pins'][0]['net'], 'SIG_FRAC', u1)
        self.assertGreater(idx, 0)

    def test_tidy_negative_frac_truncates_toward_zero(self):
        """负小数坐标按 AD 原生朝零截断拆分：-0.5 -> whole='0', frac='-50000'。"""
        fields = tidy_wires._coord_fields('X1', -50000)
        self.assertEqual(fields, {'X1': '0', 'X1_FRAC': '-50000'})
        fields_neg_big = tidy_wires._coord_fields('X1', -125000)
        self.assertEqual(fields_neg_big, {'X1': '-1', 'X1_FRAC': '-25000'})

    def test_pcb_render_handles_nonzero_origin(self):
        """非零板框原点（origin_x_mm=100, origin_y_mm=50）时，器件与红圈应落在板框像素范围内部。"""
        pcb_ir = {
            'name': 'OffsetBoard',
            'board': {'width_mm': 120.0, 'height_mm': 80.0, 'origin_x_mm': 100.0, 'origin_y_mm': 50.0, 'layers': 4},
            'components': [
                {'ref': 'U1', 'layer': 'Top', 'x_mm': 160.0, 'y_mm': 90.0, 'width_mm': 20.0, 'height_mm': 12.0}
            ],
            'tracks': [],
            'vias': [],
            'slots': [],
            'zones': [],
        }
        review = {'findings': [{'id': 1, 'severity': '必改', 'location': [160.0, 90.0]}]}
        with tempfile.TemporaryDirectory() as td:
            svg_path = Path(td) / 'offset.svg'
            pcb_render.render_pcb_svg(pcb_ir, svg_path, review_report=review, scale=5.0)
            root = ET.fromstring(svg_path.read_text(encoding='utf-8'))
            ns = {'s': 'http://www.w3.org/2000/svg'}
            # 找到板框矩形（width=600, height=400）与器件中心附近红圈（r=18）
            rects = root.findall('.//s:rect', ns)
            board_rect = next(
                r
                for r in rects
                if not r.attrib['width'].endswith('%')
                and not r.attrib['height'].endswith('%')
                and abs(float(r.attrib['width']) - 600.0) < 1
                and abs(float(r.attrib['height']) - 400.0) < 1
            )
            bx0, by0 = float(board_rect.attrib['x']), float(board_rect.attrib['y'])
            circles = root.findall('.//s:circle', ns)
            marker = next(c for c in circles if abs(float(c.attrib['r']) - 18.0) < 0.5)
            mx, my = float(marker.attrib['cx']), float(marker.attrib['cy'])
            self.assertAlmostEqual(mx, bx0 + 300.0, delta=1.0)
            self.assertAlmostEqual(my, by0 + 200.0, delta=1.0)

    def test_pcb_review_uses_rotated_bbox_for_collision_and_board_edge(self):
        """旋转 90° 的长条器件应按交换后的包围盒检出出框与碰撞。"""
        pcb_ir = {
            'board': {'width_mm': 100.0, 'height_mm': 100.0, 'layers': 4, 'copper_oz': 2.0},
            'components': [
                {
                    'ref': 'U1',
                    'layer': 'Top',
                    'x_mm': 10.0,
                    'y_mm': 50.0,
                    'width_mm': 30.0,
                    'height_mm': 6.0,
                    'rotation': 90,
                },
                {
                    'ref': 'U2',
                    'layer': 'Top',
                    'x_mm': 10.0,
                    'y_mm': 66.0,
                    'width_mm': 6.0,
                    'height_mm': 6.0,
                    'rotation': 0,
                },
                # 右侧贴边：不旋转(30x6)在 x=92 会越界，旋转 90°(6x30)在 x=92 不会越界
                {
                    'ref': 'U3',
                    'layer': 'Top',
                    'x_mm': 92.0,
                    'y_mm': 50.0,
                    'width_mm': 30.0,
                    'height_mm': 6.0,
                    'rotation': 90,
                },
            ],
            'tracks': [],
            'vias': [],
            'slots': [],
        }
        rep = pcb_review.review_pcb(pcb_ir)
        collisions = [f for f in rep['findings'] if f['code'] == 'PCB_PART_COLLISION']
        outside = [f for f in rep['findings'] if f['code'] == 'PCB_PART_OUTSIDE_BOARD']
        self.assertTrue(any('U1' in str(f['refs']) and 'U2' in str(f['refs']) for f in collisions), collisions)
        self.assertFalse(any('U3' in str(f['refs']) for f in outside), outside)

    def test_pcb_review_requires_slot_when_only_pri_sec_vias_present(self):
        """仅存在 PRI_HV 与 SEC_HV 过孔（无走线）时也应触发缺隔离槽必改。"""
        pcb_ir = {
            'board': {'width_mm': 160.0, 'height_mm': 100.0, 'layers': 4, 'copper_oz': 2.0},
            'components': [],
            'tracks': [],
            'vias': [
                {'net': 'HV_BUS_P', 'x_mm': 40.0, 'y_mm': 50.0, 'dia_mm': 1.0, 'drill_mm': 0.5},
                {'net': 'VOUT_P', 'x_mm': 120.0, 'y_mm': 50.0, 'dia_mm': 1.0, 'drill_mm': 0.5},
            ],
            'slots': [],
        }
        rep = pcb_review.review_pcb(pcb_ir)
        codes = {f['code'] for f in rep['findings']}
        self.assertIn('PCB_MISSING_ISOLATION_SLOT', codes)

    def test_pnp_explicit_mm_overrides_mil_header_unit(self):
        """表头声明 (mil) 时，单元格显式写 12.5mm 不得被当成 mil 乘以 0.0254。"""
        with tempfile.TemporaryDirectory() as td:
            csv_p = Path(td) / 'pnp.csv'
            csv_p.write_text('Designator,Mid X (mil),Mid Y (mil)\nR1,12.5mm,1000\n', encoding='utf-8')
            ir = pcb_ingest.ingest_pnp_csv(csv_p)
            r1 = ir['components'][0]
            self.assertAlmostEqual(r1['x_mm'], 12.5, places=3)
            self.assertAlmostEqual(r1['y_mm'], 25.4, places=3)

    def test_export_pcb_pas_keeps_board_precision_and_prefers_top_layer(self):
        pas = (ROOT / 'skills/ad-pcb/references/native/ExportPcb.pas').read_text(encoding='ascii')
        self.assertIn('LayerObj.LayerID = eTopLayer', pas)
        board_block = pas[pas.index("'BOARD|'") : pas.index('If CopperUm > 0')]
        self.assertNotIn('Round(', board_block)

    def test_dnp_consistency_across_review_pcb_and_bom(self):
        plan = {
            'name': 'DnpDemo',
            'units': '10mil',
            'grid': 10,
            'canvas': [400, 200],
            'parts': [
                {'kind': 'R', 'ref': 'R1', 'value': '10k', 'at': [100, 100], 'dnp': True},
                {
                    'kind': 'R',
                    'ref': 'R2',
                    'value': '10k',
                    'at': [200, 100],
                    'footprint': '0603',
                    'mpn': 'RC0603FR-0710KL',
                    'manufacturer': 'Yageo',
                    'voltage_rating': '50V',
                    'power_rating': '0.1W',
                },
            ],
            'pin_map': {'R1.1': 'NET_A', 'R1.2': 'NET_B', 'R2.1': 'NET_A', 'R2.2': 'NET_B'},
        }
        with tempfile.TemporaryDirectory() as td:
            p_path = Path(td) / 'plan.json'
            p_path.write_text(json.dumps(plan), encoding='utf-8')
            ir = design_ingest.ingest_plan(p_path)
            r1 = next(c for c in ir['components'] if c['ref'] == 'R1')
            self.assertTrue(r1['dnp'])
            rep = review_engine.review_design(ir)
            dnp_bom = [f for f in rep['findings'] if f['code'] in ('BOM_MISSING_MPN', 'BOM_MISSING_FOOTPRINT')]
            self.assertEqual(dnp_bom, [], dnp_bom)
            pcb_ir = {
                'board': {'width_mm': 100.0, 'height_mm': 80.0, 'layers': 2, 'copper_oz': 1.0},
                'components': [
                    {
                        'ref': 'R2',
                        'footprint': '0603',
                        'layer': 'Top',
                        'x_mm': 40.0,
                        'y_mm': 40.0,
                        'width_mm': 4.0,
                        'height_mm': 3.0,
                    }
                ],
                'tracks': [],
                'vias': [],
                'slots': [],
            }
            pcb_rep = pcb_review.review_pcb(pcb_ir, sch_components=ir['components'])
            missing = [f for f in pcb_rep['findings'] if f['code'] == 'SCH_PCB_MISSING_PART']
            self.assertEqual(missing, [], missing)
            bom_info = bom_export.export_bom_xlsx(plan['parts'], Path(td) / 'bom.xlsx')
            self.assertEqual(bom_info['total_parts'], 2)
            self.assertEqual(bom_info['active_parts'], 1)
            self.assertEqual(bom_info['dnp_parts'], 1)

    def test_version_parity_across_manifests_and_mcp_servers(self):
        pkg_ver = json.loads((ROOT / 'package.json').read_text(encoding='utf-8'))['version']
        plugin_ver = json.loads((ROOT / '.claude-plugin/plugin.json').read_text(encoding='utf-8'))['version']
        self.assertEqual(pkg_ver, plugin_ver)
        for skill in ('ad-schematic', 'ad-pcb', 'psim-simulation'):
            text = (ROOT / 'skills' / skill / 'scripts' / 'mcp_server.py').read_text(encoding='utf-8')
            m = re.search(r"SERVER\s*=\s*\{[^}]*'version':\s*'([^']+)'", text)
            self.assertIsNotNone(m, skill)
            self.assertEqual(m.group(1), pkg_ver, f'{skill} mcp_server.py version mismatch')

    def test_release_workflow_extracts_current_changelog_section(self):
        pkg_ver = json.loads((ROOT / 'package.json').read_text(encoding='utf-8'))['version']
        workflow = (ROOT / '.github/workflows/release.yml').read_text(encoding='utf-8')
        m = re.search(r"rf'(\^## .*?\\Z\))'", workflow)
        self.assertIsNotNone(m, 'release.yml 缺少 CHANGELOG 章节提取正则')
        pattern = m.group(1).replace('{re.escape(version)}', re.escape(pkg_ver))
        changelog = (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8')
        sec = re.search(pattern, changelog, re.M | re.S)
        self.assertIsNotNone(sec, f'无法从 CHANGELOG.md 提取 {pkg_ver} 章节')
        self.assertTrue(sec.group(1).strip())
        # 同时兼容裸版本号与 Keep a Changelog 括号日期标题，并在下一个 ## 处截断
        for header in (f'## {pkg_ver}', f'## [{pkg_ver}] - 2026-12-30'):
            sample = f'# Log\n\n{header}\n\nbody line\n\n## 0.0.1\n\nold\n'
            sm = re.search(pattern, sample, re.M | re.S)
            self.assertIsNotNone(sm, header)
            self.assertEqual(sm.group(1).strip(), 'body line')


if __name__ == '__main__':
    unittest.main()
