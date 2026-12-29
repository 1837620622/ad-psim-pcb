"""AD/KiCad PCB 技能测试：IPC-2152 计算、KiCad .kicad_dru 导出、4 大板厂预设、12 维审板与渲染。"""

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
PCB = ROOT / 'skills/ad-pcb/scripts'
AD_GOOD = ROOT / 'skills/ad-schematic/assets/charger-7kw/good-plan.json'
PCB_GOOD = ROOT / 'skills/ad-pcb/assets/charger-7kw/pcb-good.json'
PCB_FAULTY = ROOT / 'skills/ad-pcb/assets/charger-7kw/pcb-faulty.json'
for p in (str(AD), str(PCB)):
    if p not in sys.path:
        sys.path.insert(0, p)

import design_ingest  # noqa: E402
import pcb_calc  # noqa: E402
import pcb_render  # noqa: E402
import pcb_review  # noqa: E402


class PcbToolsTests(unittest.TestCase):
    def test_ipc2152_and_via_calculations(self):
        w = pcb_calc.ipc2152_trace_width_mm(20.0, copper_oz=2.0, delta_t_c=20.0, internal=False)
        self.assertGreater(w['width_mm'], 3.0)
        self.assertLess(w['width_mm'], 25.0)
        self.assertGreater(w['recommended_mm'], w['width_mm'])
        vias = pcb_calc.via_current_count(20.0, drill_mm=0.4)
        self.assertGreaterEqual(vias['min_vias_recommended'], 4)

    def test_kicad_dru_export_avoids_generic_clearance_override(self):
        with tempfile.TemporaryDirectory() as folder:
            dru = Path(folder) / 'charger_hv.kicad_dru'
            pcb_calc.export_kicad_dru(dru)
            text = dru.read_text(encoding='utf-8')
            self.assertIn('(version 1)', text)
            self.assertIn('(rule', text)
            self.assertNotIn('(constraint clearance (min 0.2mm))', text)
            self.assertNotIn('edge_clearance (min 0.3mm)', text)

    def test_7kw_pcb_review_good_and_faulty_across_fab_presets(self):
        good_pcb = json.loads(PCB_GOOD.read_text(encoding='utf-8'))
        faulty_pcb = json.loads(PCB_FAULTY.read_text(encoding='utf-8'))
        sch_components = design_ingest.ingest_auto(AD_GOOD)['components']
        for preset in ('hv-industrial-2oz', 'jlcpcb-4l-2oz', 'jlcpcb-2l', 'pcbway-2oz'):
            with self.subTest(fab=preset):
                rep = pcb_review.review_pcb(good_pcb, sch_components=sch_components, fab_preset=preset)
                self.assertEqual(rep['summary']['must_fix'], 0, rep['findings'])
        bad_rep = pcb_review.review_pcb(faulty_pcb, sch_components=sch_components, fab_preset='jlcpcb-4l-2oz')
        self.assertFalse(bad_rep['summary']['passed'])
        self.assertGreaterEqual(bad_rep['summary']['must_fix'], 10, bad_rep['findings'])
        codes = {f['code'] for f in bad_rep['findings']}
        self.assertTrue(
            {'PCB_MISSING_ISOLATION_SLOT', 'PCB_ISOLATION_CLEARANCE_FAIL', 'PCB_DRIVER_TOO_FAR', 'PCB_PART_COLLISION'}
            <= codes,
            codes,
        )

    def test_pcb_render_svg_and_issue_markers(self):
        good_pcb = json.loads(PCB_GOOD.read_text(encoding='utf-8'))
        bad_pcb = json.loads(PCB_FAULTY.read_text(encoding='utf-8'))
        bad_rep = pcb_review.review_pcb(bad_pcb)
        with tempfile.TemporaryDirectory() as folder:
            good_svg = Path(folder) / 'good.svg'
            res_g = pcb_render.render_pcb_svg(good_pcb, good_svg)
            self.assertTrue(Path(res_g['render']).is_file())
            self.assertIn('SLOT 2.5MM', good_svg.read_text(encoding='utf-8').upper())
            self.assertIn('STACKUP: 4L / 2OZ', good_svg.read_text(encoding='utf-8').upper())
            svg_path = Path(folder) / 'board.svg'
            res = pcb_render.render_pcb_svg(bad_pcb, svg_path, review_report=bad_rep)
            self.assertTrue(Path(res['render']).is_file())
            text = svg_path.read_text(encoding='utf-8')
            self.assertIn('<svg', text)
            self.assertIn('MUST-FIX', text.upper())


if __name__ == '__main__':
    unittest.main()
