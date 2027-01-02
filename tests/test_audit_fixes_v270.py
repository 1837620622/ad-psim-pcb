"""v2.7.0 第六轮全仓深度审计修复回归测试。"""

import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
PCB = ROOT / 'skills/ad-pcb/scripts'
PSIM = ROOT / 'skills/psim-simulation/scripts'
GOOD_AD = ROOT / 'skills/ad-schematic/assets/charger-7kw/good-plan.json'
FAULTY_AD = ROOT / 'skills/ad-schematic/assets/charger-7kw/faulty-plan.json'
GOOD_PCB = ROOT / 'skills/ad-pcb/assets/charger-7kw/pcb-good.json'
PARAMS_7KW = ROOT / 'skills/ad-schematic/assets/charger-7kw/params-7kw.json'


def _load(folder, mod_name):
    sp = str(folder)
    inserted = False
    if sp not in sys.path:
        sys.path.insert(0, sp)
        inserted = True
    try:
        spec = importlib.util.spec_from_file_location(
            f'_v270_{folder.parent.name}_{mod_name}', folder / f'{mod_name}.py'
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if inserted and sp in sys.path:
            sys.path.remove(sp)


class SharedScriptsV270Tests(unittest.TestCase):
    def test_deliver_blocks_archives_drafts_and_reserved_names(self):
        dl = _load(AD, 'deliver')
        with tempfile.TemporaryDirectory() as td:
            work = Path(td) / 'work'
            out = Path(td) / 'out'
            work.mkdir()
            (work / 'proj.SchDoc').write_bytes(b'sch')
            (work / 'pack.7z').write_bytes(b'7z')
            (work / 'bundle.tar.gz').write_bytes(b'gz')
            (work / 'draft_review_report.docx').write_bytes(b'draft')
            (work / 'schematic_draft.pdf').write_bytes(b'pdf')
            with self.assertRaises(ValueError):
                dl.deliver(work, out, name='v2.7')
            res = dl.deliver(work, out, include=['pack.7z', 'draft_review_report.docx'])
            delivered = [Path(p).name for p in res['delivered']]
            self.assertEqual(delivered, ['proj.SchDoc'])
            with self.assertRaises(ValueError):
                dl.deliver(work, out, name='CON')

    def test_params_sync_si_and_turns_ratio(self):
        ps = _load(AD, 'params_sync')
        self.assertAlmostEqual(ps.parse_si('100\u2126'), 100.0)
        self.assertAlmostEqual(ps.parse_si('1.5 MEG'), 1.5e6)
        self.assertAlmostEqual(ps.parse_si('450 VDC'), 450.0)
        self.assertAlmostEqual(ps.parse_si('1200 Vrms'), 1200.0)
        self.assertAlmostEqual(ps.parse_si('2.2kW'), 2200.0)
        params = {'cllc': {'n': 1.25}, 'pfc': {}, 'bus': {}}
        comps = [
            {'ref': 'T1', 'value': '100V/10A', 'params': {'Value': '100V/10A'}, 'description': 'Transformer'},
            {'ref': 'T2', 'value': 'n=1.25', 'params': {'Value': 'n=1.25'}, 'description': 'Transformer'},
        ]
        findings = ps.compare_params_with_design(params, comps)
        self.assertEqual([f for f in findings if '100V/10A' in str(f)], [])

    def test_font_support_and_canvas_limits(self):
        fs = _load(AD, 'font_support')
        cv = _load(AD, 'canvas')
        audit = fs.GlyphAudit('test')
        self.assertIn('checked', audit.report())
        self.assertEqual(audit.report()['bundled_font'], fs.BUNDLED_RELATIVE)
        self.assertIn('Source Han Sans SC', cv.SVG_FAMILIES['serif'])
        self.assertIn('Source Han Sans SC', cv.SVG_FAMILIES['mono'])
        self.assertGreaterEqual(cv.MAX_PNG_SIDE_PX, 4096)


class AdSchematicV270Tests(unittest.TestCase):
    def test_schdoc_rejects_short_compound_file(self):
        sc = _load(AD, 'schdoc')
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / 'tiny.SchDoc'
            bad.write_bytes(b'short')
            with self.assertRaises(ValueError):
                sc.read_compound(bad)

    def test_native_dump_pin_lines_and_duplicate_refs(self):
        di = _load(AD, 'design_ingest')
        with tempfile.TemporaryDirectory() as td:
            dump = Path(td) / 'dump.txt'
            dump.write_text(
                '\n'.join(
                    [
                        'META|FLATTENED|True',
                        'DOC|0|C:/p/S1.SchDoc|S1.SchDoc',
                        'COMP|S1.SchDoc|U1|OPAMP|SOIC-8|Lib|OpAmp',
                        'PIN|S1.SchDoc|U1|1|OUT|2|1',
                        'PIN|S1.SchDoc|U1|2|IN-|0|1',
                        'NETPIN|FLAT|SIG_OUT|U1|1|OUT|2',
                    ]
                ),
                encoding='utf-16',
            )
            ir = di.ingest_native_dump(dump)
            pins = {p['number']: p for p in ir['components'][0]['pins']}
            self.assertEqual(pins['1']['net'], 'SIG_OUT')
            self.assertEqual(pins['1']['electrical'], 'output')
            self.assertEqual(pins['2']['net'], '')
            self.assertEqual(pins['2']['electrical'], 'input')

    def test_7kw_assets_have_zero_missing_wire_anchors(self):
        for path in (GOOD_AD, FAULTY_AD):
            data = json.loads(path.read_text(encoding='utf-8'))
            for sheet in data['sheets']:
                refs = {p['ref'] for p in sheet.get('parts', [])}
                for w in sheet.get('wires', []):
                    for pt in w:
                        if isinstance(pt, str) and '.' in pt:
                            self.assertIn(pt.split('.', 1)[0], refs, f'{path.name}:{sheet["name"]}:{w}')
        good = json.loads(GOOD_AD.read_text(encoding='utf-8'))
        self.assertLessEqual(good['sheets'][0]['notes'][0]['rect'][3], 60)

    def test_binary_duplicate_single_part_not_merged(self):
        sc = _load(AD, 'schdoc')
        di = _load(AD, 'design_ingest')
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'dup.SchDoc'
            s = sc.Sheet((400, 300))
            for x in (100, 220):
                r = s.add(1, LIBREFERENCE='RES', **{'LOCATION.X': x, 'LOCATION.Y': 150, 'CURRENTPARTID': 1})
                s.add(34, OWNERINDEX=r - 1, TEXT='R1', **{'LOCATION.X': x, 'LOCATION.Y': 165})
                s.add(
                    2,
                    OWNERINDEX=r - 1,
                    NAME='1',
                    DESIGNATOR='1',
                    PINLENGTH=10,
                    PINCONGLOMERATE=0x38 | 2,
                    **{'LOCATION.X': x, 'LOCATION.Y': 150},
                )
            sc.write_compound(
                p,
                {
                    'FileHeader': b''.join(sc.encode(rec) for rec in s.records),
                    'Storage': sc.encode({'HEADER': 'Icon storage'}),
                    'Additional': sc.encode(
                        {'HEADER': 'Protel for Windows - Schematic Capture Binary File Version 5.0'}
                    ),
                },
            )
            parsed = di._extract_schdoc_file(p)
            self.assertEqual([c['ref'] for c in parsed['components']], ['R1', 'R1'])


class PcbV270Tests(unittest.TestCase):
    def test_kicad_pcb_copper_zones_slash_and_arc_tracks(self):
        kpi = _load(PCB, 'kicad_pcb_ingest')
        pr = _load(PCB, 'pcb_render')
        pcb_txt = """(kicad_pcb (version 20240108) (generator pcbnew)
          (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
          (net 0 "")
          (net 1 "/HV_BUS_P")
          (gr_rect (start 0 0) (end 100 60) (layer "Edge.Cuts"))
          (footprint "Resistor_SMD:R_0603" (layer "F.Cu") (at 20 20 0)
            (property "Reference" "R1") (property "Value" "10k")
            (pad "1" smd rect (at -0.75 0) (size 0.8 0.9) (layers "F.Cu"))
            (pad "2" smd rect (at 0.75 0) (size 0.8 0.9) (layers "F.Cu")))
          (footprint "Diode_SMD:D_SOD-123" (layer "F.Cu") (at 30 20 0)
            (property "Reference" "D1") (property "Value" "1N4148"))
          (arc (start 40 20) (mid 45 25) (end 50 20) (width 0.5) (layer "F.Cu") (net 1))
          (zone (net 1) (net_name "/HV_BUS_P") (layer "F.Cu")
            (filled_polygon (layer "F.Cu") (pts (xy 10 10) (xy 30 10) (xy 30 30) (xy 10 30))))
        )"""
        with tempfile.TemporaryDirectory() as td:
            kp = Path(td) / 't.kicad_pcb'
            kp.write_text(pcb_txt, encoding='utf-8')
            ir = kpi.ingest_kicad_pcb(kp)
            self.assertEqual(ir['zones'], [])
            self.assertEqual(len(ir['copper_zones']), 1)
            self.assertEqual(ir['copper_zones'][0]['net'], 'HV_BUS_P')
            self.assertTrue(all(t.get('from_arc') for t in ir['tracks']))
            r1 = next(c for c in ir['components'] if c['ref'] == 'R1')
            self.assertLess(r1['width_mm'], 3.0)
            d1 = next(c for c in ir['components'] if c['ref'] == 'D1')
            self.assertEqual(d1['role'], '')
            svg = Path(td) / 'out.svg'
            pr.render_pcb_svg(ir, svg)
            self.assertIn('<svg', svg.read_text(encoding='utf-8'))

    def test_pcb_review_ohms_slot_width_and_invalid_fab(self):
        rv = _load(PCB, 'pcb_review')
        self.assertAlmostEqual(rv._parse_ohms('10mΩ 1% 3W'), 0.01, places=6)
        self.assertAlmostEqual(rv._parse_ohms('4m7'), 0.0047, places=6)
        # 0.1mm 细缝不得放行
        thin = [{'x1_mm': 50.0, 'y1_mm': 0.0, 'x2_mm': 50.0, 'y2_mm': 100.0, 'width_mm': 0.1}]
        self.assertFalse(rv._slot_separates((40, 50), (42, 50), (58, 50), (60, 50), thin, min_creepage_mm=15.0))
        with self.assertRaises(ValueError):
            rv.review_pcb({'board': {'width_mm': 50, 'height_mm': 50}}, fab_preset='bad-fab')

    def test_pcb_calc_validation_and_kicad_dru_drv_iso(self):
        pc = _load(PCB, 'pcb_calc')
        with self.assertRaises(ValueError):
            pc.clearance_creepage_ref(400, ovc='V')
        with self.assertRaises(ValueError):
            pc.clearance_creepage_ref(400, cti_group='IV')
        with self.assertRaises(ValueError):
            pc.clearance_creepage_ref(400, u_imp_kv=0)
        hi = pc.clearance_creepage_ref(400, u_imp_kv=15.0)
        self.assertIn('12kV', hi.get('out_of_table_warning', ''))
        with tempfile.TemporaryDirectory() as td:
            dru = Path(td) / 'hv.kicad_dru'
            pc.export_kicad_dru(dru, pollution_degree=3, cti_group='II', ovc='III', altitude_m=3000)
            txt = dru.read_text(encoding='utf-8')
            self.assertIn('DRV_ISO', txt)
            self.assertIn('PD3', txt)
            self.assertIn('3000m', txt)


class PsimV270Tests(unittest.TestCase):
    def test_psim_review_detects_shorted_element(self):
        pr = _load(PSIM, 'psim_review')
        plan = {
            'elements': [
                {
                    'type': 'R',
                    'name': 'R1',
                    'attributes': {'PORTS': '{100,100}', 'DIRECTION': 0, 'Resistance': '100'},
                },
                {'type': 'WIRE', 'name': '', 'attributes': {'X1': 100, 'Y1': 100, 'X2': 150, 'Y2': 100}},
                {'type': 'Ground', 'name': 'GND', 'attributes': {'PORTS': '{100,100}', 'DIRECTION': 0}},
                {
                    'type': 'SIMCONTROL',
                    'name': '',
                    'attributes': {'POINT': '{40,50}', 'TIMESTEP': '1e-7', 'TOTALTIME': '1e-4'},
                },
            ]
        }
        rep = pr.review_psim_plan(plan)
        codes = {f['code'] for f in rep['findings']}
        self.assertIn('PSIM_SHORTED_ELEMENT', codes)

    def test_analyze_waveform_rejects_partial_cycle_and_zero_vds(self):
        aw = _load(PSIM, 'analyze_waveform')
        ts = [i * 1e-4 for i in range(100)]
        vals = [math.sin(2 * math.pi * 50 * t) for t in ts]
        # 0.01s < 1/50 = 0.02s
        self.assertIsNone(aw.compute_dft_harmonics(ts, vals, 50.0))
        z = aw.detect_zvs(ts, [0 if i % 10 < 5 else 15 for i in range(100)], [0.0] * 100)
        self.assertEqual(z['status'], 'zero_vds_signal')
        self.assertFalse(z['zvs_achieved'])

    def test_waveforms_fortran_d_as_text(self):
        wf = _load(PSIM, 'waveforms')
        cell = wf._as_cell('1.0D-04', 2)
        self.assertEqual(cell, ('s', '1.0D-04'))

    def test_sweep_validation_and_nested_params(self):
        sw = _load(PSIM, 'sweep')
        with self.assertRaises(ValueError):
            sw.build_sweep_cases(vac_list=[])
        with self.assertRaises(ValueError):
            sw.build_sweep_cases(max_cases=0)
        nested = json.loads(PARAMS_7KW.read_text(encoding='utf-8'))
        nested['unknown_extra_key'] = 123
        lp, warns = sw._normalize_sweep_loss_params(nested)
        self.assertIsNotNone(lp)
        self.assertTrue(any('unknown_extra_key' in w for w in warns))


class CliAndMcpV270Tests(unittest.TestCase):
    def test_cli_rejects_multiple_mcp_only_flags(self):
        done = subprocess.run(
            ['node', str(ROOT / 'bin/cli.mjs'), 'mcp', '--ad-only', '--pcb-only'],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(done.returncode, 0)

    def test_mcp_tool_count_stays_48_with_new_params(self):
        ad_t = _load(AD, 'mcp_tools').TOOLS
        pcb_t = _load(PCB, 'mcp_tools').TOOLS
        psim_t = _load(PSIM, 'mcp_tools').TOOLS
        self.assertEqual((len(ad_t), len(pcb_t), len(psim_t)), (19, 7, 22))
        by_name = {t['name']: t for t in ad_t + pcb_t + psim_t}
        for name in ('ad_preflight', 'pcb_review', 'pcb_render', 'psim_waveforms', 'psim_sweep'):
            props = by_name[name]['schema']['properties']
            self.assertTrue({'scale', 'fourk', 'dpi'} <= set(props), name)
        for name in ('ad_deliver', 'pcb_deliver', 'psim_deliver'):
            self.assertIn('dry_run', by_name[name]['schema']['properties'], name)


if __name__ == '__main__':
    unittest.main()
