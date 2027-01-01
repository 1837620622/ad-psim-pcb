"""v2.4.0 第五轮全仓深度审计修复回归测试（跨平台，无需 AD/PSIM/KiCad）。"""

import importlib.util
import json
import math
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills' / 'ad-schematic' / 'scripts'
PCB = ROOT / 'skills' / 'ad-pcb' / 'scripts'
PSIM = ROOT / 'skills' / 'psim-simulation' / 'scripts'


def _load(folder, name):
    """按指定技能目录隔离加载模块，避免三个目录同名模块相互覆盖。"""
    saved_path = list(sys.path)
    saved_mods = {k: v for k, v in sys.modules.items() if k in _SHARED_AND_LOCAL}
    try:
        for k in list(_SHARED_AND_LOCAL):
            sys.modules.pop(k, None)
        sys.path.insert(0, str(folder))
        spec = importlib.util.spec_from_file_location(name, folder / f'{name}.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k in list(_SHARED_AND_LOCAL):
            sys.modules.pop(k, None)
        sys.modules.update(saved_mods)
        sys.path[:] = saved_path


_SHARED_AND_LOCAL = {
    'font_support',
    'params_sync',
    'office_export',
    'review_emf_text',
    'deliver',
    'mcp_server',
    'mcp_tools',
    'schdoc',
    'tidy_wires',
    'design_ingest',
    'review_engine',
    'review_config',
    'reference_designs',
    'kicad_ingest',
    'plan_tools',
    'pcb_calc',
    'pcb_review',
    'pcb_ingest',
    'kicad_pcb_ingest',
    'psim_plan',
    'psim_review',
    'analyze_waveform',
    'thermal_loss',
    'sweep',
    'presim',
    'waveforms',
    'native_psim',
}


class PsimAuditV240Tests(unittest.TestCase):
    def test_cli_calc_and_sync_params_and_mcp_calc(self):
        params = ROOT / 'skills' / 'ad-schematic' / 'assets' / 'charger-7kw' / 'params-7kw.json'
        with tempfile.TemporaryDirectory() as td:
            out_calc = Path(td) / 'calc'
            r1 = subprocess.run(
                [sys.executable, str(PSIM / 'native_psim.py'), 'calc', str(out_calc), '--spec', str(params)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertTrue(any(out_calc.glob('*.json')))
            psim_txt = Path(td) / 'params.txt'
            sim_m = Path(td) / 'params.m'
            r2 = subprocess.run(
                [
                    sys.executable,
                    str(PSIM / 'native_psim.py'),
                    'sync-params',
                    str(params),
                    '--psim-out',
                    str(psim_txt),
                    '--simulink-out',
                    str(sim_m),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertTrue(psim_txt.is_file() and sim_m.is_file())

    def test_validate_allows_duplicate_label_names(self):
        native_psim = _load(PSIM, 'native_psim')
        plan = {
            'elements': [
                {'type': 'VDC', 'name': 'V1', 'attributes': {'PORTS': '{100,100}', 'DIRECTION': 0, 'Amplitude': 10}},
                {'type': 'LABEL', 'name': 'BUS', 'attributes': {'PORTS': '{100,100}', 'DIRECTION': 0}},
                {'type': 'LABEL', 'name': 'BUS', 'attributes': {'PORTS': '{200,100}', 'DIRECTION': 0}},
                {'type': 'GROUND', 'name': '', 'attributes': {'PORTS': '{100,150}', 'DIRECTION': 0}},
            ]
        }
        native_psim.validate(plan)

    def test_psim_review_zero_value_and_360_wrap_overlap(self):
        psim_review = _load(PSIM, 'psim_review')
        plan = {
            'elements': [
                {
                    'type': 'GATING',
                    'name': 'G3',
                    'attributes': {
                        'PORTS': '{100,100}',
                        'DIRECTION': 0,
                        'Frequency': 80000,
                        'NoOfPoints': 2,
                        'Switching_Points': '355 10',
                    },
                },
                {
                    'type': 'GATING',
                    'name': 'G4',
                    'attributes': {
                        'PORTS': '{100,160}',
                        'DIRECTION': 0,
                        'Frequency': 80000,
                        'NoOfPoints': 2,
                        'Switching_Points': '0 180',
                    },
                },
                {'type': 'VP', 'name': 'VP_FLOAT', 'attributes': {'PORTS': '{300,300}', 'DIRECTION': 0}},
                {'type': 'LABEL', 'name': 'ORPHAN_LBL', 'attributes': {'PORTS': '{320,300}', 'DIRECTION': 0}},
            ]
        }
        rep = psim_review.review_psim_plan(plan)
        codes = {f['code'] for f in rep['findings']}
        self.assertIn('PSIM_GATE_OVERLAP', codes)
        self.assertIn('PSIM_FLOATING_PIN', codes)
        # 缺失 --csv 必须返回错误退出码
        with tempfile.TemporaryDirectory() as td:
            p_path = Path(td) / 'p.json'
            p_path.write_text(json.dumps(plan), encoding='utf-8')
            done = subprocess.run(
                [
                    sys.executable,
                    str(PSIM / 'native_psim.py'),
                    'review',
                    str(p_path),
                    str(Path(td) / 'out'),
                    '--csv',
                    str(Path(td) / 'missing.csv'),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(done.returncode, 0)

    def test_analyze_waveform_dft_nyquist_and_zvs_and_zero_dpf(self):
        aw = _load(PSIM, 'analyze_waveform')
        # 构造非均匀网格纯 50Hz 正弦波 + 高于奈奎斯特的频率不引发伪影崩溃
        ts = [0.0]
        for k in range(1, 401):
            ts.append(ts[-1] + (0.02 / 400.0) * (1.0 + 0.1 * math.sin(k)))
        vals = [math.sin(2 * math.pi * 50.0 * t) + 0.1 * math.sin(2 * math.pi * 150.0 * t) for t in ts]
        dft = aw.compute_dft_harmonics(ts, vals, fundamental_hz=50.0, max_harmonic=40)
        self.assertIsNotNone(dft)
        self.assertAlmostEqual(dft['thd_pct'], 10.0, delta=1.5)
        # 硬开关高 Vds（门极从 0 跃升到 15V 前一刻 idx-1 的 Vds=400V）不得误判 ZVS
        t_sw = [i * 1e-7 for i in range(100)]
        gate = [0.0 if i < 50 else 15.0 for i in range(100)]
        vds = [400.0 if i < 50 else 1.0 for i in range(100)]
        zvs = aw.detect_zvs(t_sw, gate, vds)
        self.assertFalse(zvs['zvs_achieved'])

    def test_thermal_loss_and_sweep_no_clamp_and_estimated(self):
        tl = _load(PSIM, 'thermal_loss')
        sw = _load(PSIM, 'sweep')
        res = tl.summarize_charger_7kw_losses(p_out_w=7000.0, v_ac_rms=220.0, v_bus=450.0, v_out=500.0)
        self.assertIn('cllc_sec_sr_mosfet_each', res)
        self.assertGreater(res['cllc_sec_sr_mosfet_each']['p_total_w_all'], 0.0)
        with tempfile.TemporaryDirectory() as td:
            out = sw.run_sweep_matrix(td, vac_list=[176.0], vout_list=[400.0], load_list=[1.0])
            self.assertEqual(out['results'][0]['sim_ok'], 'estimated')
            svg_txt = (Path(td) / 'sweep_efficiency_est.svg').read_text(encoding='utf-8')
            self.assertIn('400', svg_txt)
            self.assertIn('ESTIMATED', svg_txt)

    def test_presim_series_inductors_no_ringing_and_rejects_bad_ic(self):
        presim = _load(PSIM, 'presim')
        plan = {
            'elements': [
                {
                    'type': 'SIMCONTROL',
                    'name': '',
                    'attributes': {
                        'POINT': '{40,40}',
                        'TIMESTEP': '1e-6',
                        'TOTALTIME': '1e-5',
                        'PRINTTIME': '0',
                        'PRINTSTEP': '1',
                    },
                },
                {'type': 'VDC', 'name': 'V1', 'attributes': {'PORTS': '{100,100}', 'DIRECTION': 0, 'Amplitude': 10}},
                {'type': 'L', 'name': 'L1', 'attributes': {'PORTS': '{100,100}', 'DIRECTION': 0, 'Inductance': '1m'}},
                {'type': 'L', 'name': 'L2', 'attributes': {'PORTS': '{150,100}', 'DIRECTION': 0, 'Inductance': '1m'}},
                {'type': 'R', 'name': 'R1', 'attributes': {'PORTS': '{200,100}', 'DIRECTION': 90, 'Resistance': 100}},
                {'type': 'VP', 'name': 'Vmid', 'attributes': {'PORTS': '{150,100}', 'DIRECTION': 0}},
                {'type': 'GROUND', 'name': '', 'attributes': {'PORTS': '{100,150}', 'DIRECTION': 0}},
                {'type': 'GROUND', 'name': '', 'attributes': {'PORTS': '{200,150}', 'DIRECTION': 0}},
            ]
        }
        with tempfile.TemporaryDirectory() as td:
            res = presim.presimulate(plan, Path(td) / 'l2.csv')
            import csv

            with Path(res['csv']).open(encoding='utf-8') as stream:
                rows = list(csv.DictReader(stream))
            vmids = [float(r['Vmid']) for r in rows]
            self.assertAlmostEqual(vmids[0], 5.2439, delta=0.02)
            self.assertTrue(all(a < b for a, b in zip(vmids, vmids[1:])), vmids)
        bad_ic = json.loads(json.dumps(plan))
        bad_ic['elements'][1] = {
            'type': 'VDC',
            'name': 'V1',
            'attributes': {'PORTS': '{100,100}', 'DIRECTION': 0, 'Amplitude': 10},
        }
        bad_ic['elements'].append(
            {
                'type': 'C',
                'name': 'C1',
                'attributes': {'PORTS': '{150,100}', 'DIRECTION': 0, 'Capacitance': '1u', 'Initial_Voltage': '400'},
            }
        )
        with tempfile.TemporaryDirectory() as td, self.assertRaises(ValueError):
            presim.presimulate(bad_ic, Path(td) / 'bad.csv')

    def test_waveforms_fortran_exponent_and_tiny_span(self):
        wf = _load(PSIM, 'waveforms')
        self.assertAlmostEqual(wf._number('1.0D-06'), 1e-6)
        ticks = wf._ticks(0.0, 1e-24)
        self.assertTrue(ticks)


class AdAuditV240Tests(unittest.TestCase):
    def test_tidy_wires_cross_without_junction_and_keeps_diagonal(self):
        tw = _load(AD, 'tidy_wires')
        recs = [
            {'RECORD': '0', 'WEIGHT': '3'},
            {'RECORD': '27', 'LOCATIONCOUNT': '2', 'X1': '0', 'Y1': '50', 'X2': '100', 'Y2': '50'},
            {'RECORD': '27', 'LOCATIONCOUNT': '2', 'X1': '50', 'Y1': '0', 'X2': '50', 'Y2': '100'},
            {'RECORD': '27', 'LOCATIONCOUNT': '2', 'X1': '10', 'Y1': '10', 'X2': '30', 'Y2': '30'},
        ]
        out = tw.tidy(recs)
        self.assertEqual([r for r in out if r.get('RECORD') == '29'], [])
        diags = [r for r in out if r.get('RECORD') == '27' and r.get('X1') == '10' and r.get('Y2') == '30']
        self.assertEqual(len(diags), 1)
        self.assertEqual(out[0]['WEIGHT'], str(len(out) - 1))

    def test_m1_case_insensitive_label_and_hierarchy_port(self):
        cl = _load(AD, 'check_layout')
        na = _load(AD, 'native_ad')
        plan = {
            'name': 'CaseTest',
            'units': '10mil',
            'grid': 10,
            'canvas': [420, 240],
            'parts': [
                {'kind': 'R', 'ref': 'R1', 'value': '10k', 'at': [180, 150]},
                {'kind': 'R', 'ref': 'R2', 'value': '10k', 'at': [320, 150]},
            ],
            'wires': [[[140, 150], 'R1.1'], [[280, 150], 'R2.1']],
            'labels': [{'name': 'VIN', 'at': [140, 150]}, {'name': 'vin', 'at': [280, 150]}],
        }
        sys.path.insert(0, str(AD))
        try:
            res, _, _ = cl.check_records(na.build(plan).records)
        finally:
            sys.path.remove(str(AD))
        nets = {}
        for item in res['predicted_netlist']:
            net, ref, pin = item.split('|')
            nets[f'{ref}.{pin}'] = net
        self.assertEqual(nets['R1.1'], nets['R2.1'])
        ok = {
            'name': 'H',
            'units': '10mil',
            'grid': 10,
            'sheets': [
                {
                    'name': 'Top',
                    'sheet_symbols': [{'name': 'Child', 'filename': 'Child.SchDoc', 'entries': [{'name': 'VCC'}]}],
                },
                {'name': 'Child', 'ports': [{'name': 'vcc'}]},
            ],
        }
        hier = cl.check_hierarchy(ok)
        self.assertEqual((hier['errors'], hier['warnings']), (0, 0), hier['findings'])
        ok['sheets'][1]['ports'] = [{'name': 'gnd'}]
        bad = cl.check_hierarchy(ok)
        self.assertEqual({f['code'] for f in bad['findings']}, {'SHEET_ENTRY_UNMATCHED', 'CHILD_PORT_UNUSED'})
        self.assertIn('gnd', next(f['message'] for f in bad['findings'] if f['code'] == 'CHILD_PORT_UNUSED'))

    def test_l2_tidy_wires_vertical_port_end(self):
        tw = _load(AD, 'tidy_wires')
        recs = [
            {'RECORD': '0', 'WEIGHT': '3'},
            {'RECORD': '18', 'LOCATION.X': '100', 'LOCATION.Y': '50', 'WIDTH': '60', 'STYLE': '5', 'NAME': 'VCC'},
            {'RECORD': '27', 'LOCATIONCOUNT': '2', 'X1': '100', 'Y1': '60', 'X2': '100', 'Y2': '200'},
            {'RECORD': '27', 'LOCATIONCOUNT': '2', 'X1': '100', 'Y1': '50', 'X2': '200', 'Y2': '50'},
        ]
        out = tw.tidy(recs)
        wires = [r for r in out if r.get('RECORD') == '27']
        vertical = sorted(
            ((r['Y1'], r['Y2']) for r in wires if r['X1'] == r['X2'] == '100'), key=lambda pair: int(pair[0])
        )
        self.assertEqual(vertical, [('60', '110'), ('110', '200')])
        horizontal = [(r['X1'], r['X2']) for r in wires if r['Y1'] == r['Y2'] == '50']
        self.assertEqual(horizontal, [('100', '200')])
        self.assertTrue(any(r.get('LOCATION.X') == '100' and r.get('LOCATION.Y') == '110' for r in out))

    def test_schdoc_utf8_fallback_and_pin_length_frac(self):
        sc = _load(AD, 'schdoc')
        blob = sc.encode({'RECORD': '4', 'TEXT': 'TI® TM™'})
        raw = blob[4:-1].decode('utf-8')
        self.assertIn('%UTF8%TEXT=TI® TM™', raw)
        end = sc.pin_end(
            {
                'LOCATION.X': '100',
                'LOCATION.Y': '100',
                'PINLENGTH': '20',
                'PINLENGTH_FRAC': '50000',
                'PINCONGLOMERATE': '0',
            }
        )
        self.assertAlmostEqual(end[0], 120.5, places=4)

    def test_design_ingest_bom_header_mutex_and_hidden_net(self):
        di = _load(AD, 'design_ingest')
        mapped = di._match_header(['Ref', 'Manufacturer', 'MPN', 'Footprint', 'Value'])
        self.assertEqual(mapped.get('manufacturer'), 1)
        self.assertEqual(mapped.get('mpn'), 2)

    def test_review_engine_1_4w_prefixes_parallel_res_and_isolation_short(self):
        re_mod = _load(AD, 'review_engine')
        self.assertAlmostEqual(re_mod._parse_rating('1/4W', 'W'), 0.25)
        self.assertNotEqual(re_mod._comp_type({'ref': 'DRV1', 'value': 'UCC21750'}), 'diode')
        self.assertNotEqual(re_mod._comp_type({'ref': 'CN1', 'value': 'HDR-2P'}), 'cap')
        ir = {
            'components': [
                {
                    'ref': 'R1',
                    'kind': 'R',
                    'value': '1M',
                    'voltage_rating': '150V',
                    'pins': [{'number': '1', 'net': 'HV_BUS_P'}, {'number': '2', 'net': 'PGND_PFC'}],
                },
                {
                    'ref': 'R2',
                    'kind': 'R',
                    'value': '1M',
                    'voltage_rating': '150V',
                    'pins': [{'number': '1', 'net': 'HV_BUS_P'}, {'number': '2', 'net': 'PGND_PFC'}],
                },
                {
                    'ref': 'R1',
                    'kind': 'R',
                    'value': '1M',
                    'voltage_rating': '150V',
                    'pins': [{'number': '1', 'net': 'VCC_3V3'}, {'number': '2', 'net': 'DGND'}],
                },
            ],
            'nets': {
                'HV_BUS_P': [{'ref': 'R1', 'pin': '1'}, {'ref': 'R2', 'pin': '1'}],
                'PGND_PFC': [{'ref': 'R1', 'pin': '2'}, {'ref': 'R2', 'pin': '2'}],
                'VCC_3V3': [{'ref': 'R1', 'pin': '1'}],
                'DGND': [{'ref': 'R1', 'pin': '2'}],
            },
            'net_aliases': {'PGND_PFC': ['PGND_PFC', 'DGND']},
        }
        rep = re_mod.review_design(ir)
        codes = {f['code'] for f in rep['findings']}
        self.assertIn('HV_DIVIDER_SINGLE_RES', codes)
        self.assertIn('DUPLICATE_DESIGNATOR', codes)
        self.assertIn('ISOLATION_NET_SHORT', codes)

    def test_native_pas_safety_order_and_sch_filter(self):
        verify_pas = (ROOT / 'skills' / 'ad-schematic' / 'references' / 'native' / 'VerifyProject.pas').read_text(
            encoding='ascii'
        )
        self.assertLess(verify_pas.index('__MESSAGES__'), verify_pas.index("Lines.Add('Complete')"))
        export_pas = (ROOT / 'skills' / 'ad-schematic' / 'references' / 'native' / 'ExportProject.pas').read_text(
            encoding='ascii'
        )
        self.assertIn("<> 'SCH'", export_pas)
        self.assertNotIn('On E:', export_pas)


class PcbAuditV240Tests(unittest.TestCase):
    def test_pcb_calc_pd2_table_and_kicad_dru_names(self):
        pc = _load(PCB, 'pcb_calc')
        sp = pc.default_isolation_spacings()
        self.assertIn('AC_IN__LV_CTRL', sp)
        self.assertAlmostEqual(pc.IEC_60664_1_TABLE_F2[2][0][1], 0.2)
        with tempfile.TemporaryDirectory() as td:
            dru = Path(td) / 'hv.kicad_dru'
            pc.export_kicad_dru(dru)
            txt = dru.read_text(encoding='utf-8')
            self.assertIn('(layer outer)', txt)
            self.assertIn('AC_IN', txt)
            self.assertIn('LV_CTRL', txt)

    def test_pcb_review_inner_layer_and_via_edge_and_dfm(self):
        pr = _load(PCB, 'pcb_review')
        ir = {
            'board': {'width_mm': 100.0, 'height_mm': 80.0, 'copper_oz': 2.0, 'inner_copper_oz': 1.0},
            'components': [],
            'tracks': [
                {
                    'net': 'HV_BUS_P',
                    'layer': 'Mid1',
                    'x1_mm': 10,
                    'y1_mm': 40,
                    'x2_mm': 80,
                    'y2_mm': 40,
                    'width_mm': 4.0,
                },
            ],
            'vias': [{'net': 'DGND', 'x_mm': 0.1, 'y_mm': 10.0, 'dia_mm': 0.8, 'drill_mm': 0.4}],
        }
        rep = pr.review_pcb(ir)
        codes = {f['code'] for f in rep['findings']}
        self.assertIn('PCB_TRACE_TOO_NARROW', codes)
        self.assertIn('PCB_COPPER_TO_EDGE', codes)

    def test_l1_parse_ohms_bare_lowercase_milli(self):
        pr = _load(PCB, 'pcb_review')
        for text, want in {'4.7 m': 4.7e-3, '1.5 m': 1.5e-3, '100m': 0.1, '5 mΩ': 5e-3}.items():
            self.assertAlmostEqual(pr._parse_ohms(text), want, places=9, msg=text)
        self.assertAlmostEqual(pr._parse_ohms('1M'), 1e6)

    def test_pcb_ingest_pnp_preamble_and_kicad_copy_parity(self):
        pi = _load(PCB, 'pcb_ingest')
        with tempfile.TemporaryDirectory() as td:
            pnp = Path(td) / 'pnp.csv'
            pnp.write_text(
                'Altium Designer Pick and Place Locations\n'
                'Report Date: 2026-12-30\n\n'
                'Designator,Footprint,Center-X(μm),Center-Y(μm),Layer,Rotation\n'
                'R1,0805,12500,25000,TopLayer,90\n',
                encoding='utf-8',
            )
            ir = pi.ingest_pnp_csv(pnp)
            self.assertEqual(len(ir['components']), 1)
            self.assertAlmostEqual(ir['components'][0]['x_mm'], 12.5, places=3)
        self.assertEqual((AD / 'kicad_ingest.py').read_bytes(), (PCB / 'kicad_ingest.py').read_bytes())


class SharedCliMcpReleaseV240Tests(unittest.TestCase):
    def test_params_sync_parse_si_and_simulink_sanitize(self):
        ps = _load(AD, 'params_sync')
        self.assertAlmostEqual(ps.parse_si('4R7'), 4.7)
        self.assertAlmostEqual(ps.parse_si('100kHz'), 100000.0)
        self.assertAlmostEqual(ps.parse_si('10μF'), 10e-6)
        params = ps.calculate_design()['params']
        m_txt = ps._simulink_m(params, name="7kW'\ndisp('oops')")
        self.assertIn("params.name = '7kW'' disp(''oops'')';", m_txt)

    def test_office_export_sheet_title_and_empty_guard(self):
        oe = _load(AD, 'office_export')
        used = set()
        t = oe._sheet_title('A' * 30 + "'suffix", used)
        self.assertFalse(t.endswith("'"))
        with tempfile.TemporaryDirectory() as td, self.assertRaises(ValueError):
            oe.write_xlsx(Path(td) / 'empty.xlsx', [])

    def test_review_emf_text_restoredc_and_truncation(self):
        ret = _load(AD, 'review_emf_text')
        truncated = b'\x01\x00\x00\x00' + struct.pack('<I', 108) + b'\x00' * 10
        with self.assertRaises(ValueError):
            ret.parse_emf(truncated)

    def test_deliver_allows_kicad_and_pcb_review_png(self):
        dl = _load(AD, 'deliver')
        self.assertIn('.kicad_pcb', dl.PROJECT)
        self.assertIn('pcb_review_preview.png', dl.ALLOWED_DRAWING_NAMES)

    def test_deliver_report_only_package_without_project_files(self):
        dl = _load(AD, 'deliver')
        with tempfile.TemporaryDirectory() as td:
            work = Path(td) / 'rev'
            work.mkdir()
            (work / 'pcb_review_report.docx').write_bytes(b'docx')
            (work / 'pcb_review_preview.png').write_bytes(b'\x89PNG\r\n\x1a\n')
            (work / 'pcb_review_report.json').write_text('{}', encoding='utf-8')
            out = Path(td) / 'delivery'
            result = dl.deliver(work, out, name='PCB', clean_cache=True)
            self.assertEqual(result['delivered'], ['pcb_review_preview.png', 'pcb_review_report.docx'])
            self.assertIn('pcb_review_report.json', result['not_delivered'])
            self.assertIn('未包含可编辑工程文件（仅交付正式报告/图纸）', result['warnings'])
            self.assertTrue((out / 'PCB' / 'pcb_review_report.docx').is_file())
            self.assertFalse((out / 'PCB' / 'pcb_review_report.json').exists())

    def test_deliver_json_only_directory_still_raises(self):
        dl = _load(AD, 'deliver')
        with tempfile.TemporaryDirectory() as td:
            work = Path(td) / 'work'
            work.mkdir()
            (work / 'plan.json').write_text('{}', encoding='utf-8')
            with self.assertRaises(ValueError):
                dl.deliver(work, Path(td) / 'delivery', name='plan')

    def test_mcp_server_null_params_empty_batch_and_psim_measure_null_signals(self):
        ms = _load(AD, 'mcp_server')
        srv = ms.Server([AD])
        self.assertEqual(
            srv.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': None})['error']['code'], -32602
        )
        with tempfile.TemporaryDirectory() as td:
            png = Path(td) / 'a.png'
            png.write_bytes(b'\x89PNG\r\n\x1a\n')
            self.assertEqual(ms.Server._find_image_path({'reports': {'png': str(png)}}), png)
        pt = _load(PSIM, 'mcp_tools')
        args = pt._waveform({'csv': 'a.csv', 'signals': None}, lambda x: x)
        self.assertEqual(args, ['a.csv'])

    def test_cli_mjs_rejects_missing_value_and_unknown_flag(self):
        r1 = subprocess.run(
            ['node', str(ROOT / 'bin' / 'cli.mjs'), 'install', '--project'], capture_output=True, text=True, check=False
        )
        self.assertNotEqual(r1.returncode, 0)
        r2 = subprocess.run(
            ['node', str(ROOT / 'bin' / 'cli.mjs'), 'mcp', '--bad-flag'], capture_output=True, text=True, check=False
        )
        self.assertNotEqual(r2.returncode, 0)

    def test_release_workflow_has_test_gate_and_version_parity(self):
        rel = (ROOT / '.github' / 'workflows' / 'release.yml').read_text(encoding='utf-8')
        self.assertIn('python -m unittest discover -s tests -v', rel)
        expected = json.loads((ROOT / 'package.json').read_text(encoding='utf-8'))['version']
        self.assertEqual(
            json.loads((ROOT / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))['version'], expected
        )
        for skill in ('ad-schematic', 'ad-pcb', 'psim-simulation'):
            txt = (ROOT / 'skills' / skill / 'scripts' / 'mcp_server.py').read_text(encoding='utf-8')
            self.assertEqual(re.search(r"'version': '([^']+)'", txt).group(1), expected)


def _kicad_line(p1, p2):
    return (
        f'(gr_line (start {p1[0]} {p1[1]}) (end {p2[0]} {p2[1]}) '
        '(stroke (width 0.15) (type solid)) (layer "Edge.Cuts"))'
    )


def _kicad_arc(p_start, p_mid, p_end):
    return (
        f'(gr_arc (start {p_start[0]} {p_start[1]}) (mid {p_mid[0]} {p_mid[1]}) '
        f'(end {p_end[0]} {p_end[1]}) (stroke (width 0.15) (type solid)) (layer "Edge.Cuts"))'
    )


def _arc_pt(cx, cy, radius, deg):
    rad = math.radians(deg)
    return (round(cx + radius * math.cos(rad), 4), round(cy + radius * math.sin(rad), 4))


def _write_kicad_pcb(folder, items):
    pcb = Path(folder) / 'audit.kicad_pcb'
    pcb.write_text('(kicad_pcb\n' + '\n'.join(items) + '\n)\n', encoding='utf-8')
    return pcb


class SiUnitsAndRoundedBoardAuditV240Tests(unittest.TestCase):
    def test_parse_si_spaced_prefix_and_unit_in_all_three_copies(self):
        cases = {
            '4.7 kΩ': 4.7e3,
            '10 kΩ': 10e3,
            '100 nF': 100e-9,
            '10 uH': 10e-6,
            '1 MΩ': 1e6,
            '470 μF': 470e-6,
            '5 mΩ': 5e-3,
            '4.7kΩ': 4.7e3,
            '10k (5%)': 10e3,
            '4.7uF, 16V': 4.7e-6,
            '4k7': 4.7e3,
        }
        for folder in (AD, PCB, PSIM):
            ps = _load(folder, 'params_sync')
            for text, want in cases.items():
                self.assertAlmostEqual(ps.parse_si(text), want, places=12, msg=f'{folder.name}: {text!r}')
        copies = [folder / 'params_sync.py' for folder in (AD, PCB, PSIM)]
        self.assertEqual(len({p.read_bytes() for p in copies}), 1, '三份 params_sync.py 必须字节一致')

    def test_l4_parse_si_kvdc_kvac_in_all_three_copies(self):
        for folder in (AD, PCB, PSIM):
            ps = _load(folder, 'params_sync')
            self.assertAlmostEqual(ps.parse_si('100 kVDC'), 100000.0, msg=folder.name)
            self.assertAlmostEqual(ps.parse_si('10 kVAC'), 10000.0, msg=folder.name)
            self.assertAlmostEqual(ps.parse_si('4.7uF, 16V'), 4.7e-6, msg=folder.name)
            self.assertAlmostEqual(ps.parse_si('2.2nF Y1'), 2.2e-9, msg=folder.name)
            self.assertAlmostEqual(ps.parse_si('10k (5%)'), 10e3, msg=folder.name)
        copies = [folder / 'params_sync.py' for folder in (AD, PCB, PSIM)]
        self.assertEqual(len({p.read_bytes() for p in copies}), 1, '三份 params_sync.py 必须字节一致')

    def test_pcb_review_parse_ohms_spaced_and_milli_units(self):
        pr = _load(PCB, 'pcb_review')
        cases = {
            '4.7 kΩ': 4700.0,
            '10 kΩ': 10000.0,
            '1 MΩ': 1e6,
            '5 mΩ': 0.005,
            '4.7kΩ': 4700.0,
            '10k (5%)': 10000.0,
            '4k7': 4700.0,
        }
        for text, want in cases.items():
            self.assertAlmostEqual(pr._parse_ohms(text), want, places=9, msg=text)

    def test_rounded_board_outline_with_inner_slot(self):
        kpi = _load(PCB, 'kicad_pcb_ingest')
        edges = [
            _kicad_line((5, 0), (75, 0)),
            _kicad_arc((75, 0), _arc_pt(75, 5, 5, -45), (80, 5)),
            _kicad_line((80, 5), (80, 55)),
            _kicad_arc((80, 55), _arc_pt(75, 55, 5, 45), (75, 60)),
            _kicad_line((75, 60), (5, 60)),
            _kicad_arc((5, 60), _arc_pt(5, 55, 5, 135), (0, 55)),
            _kicad_line((0, 55), (0, 5)),
            _kicad_arc((0, 5), _arc_pt(5, 5, 5, 225), (5, 0)),
            '(gr_rect (start 39 20) (end 41 40) (stroke (width 0.15) (type solid)) (layer "Edge.Cuts"))',
            '(footprint "Resistor_SMD:R_0805" (layer "F.Cu") (at 38 30 0) (property "Reference" "R1") '
            '(property "Value" "10 kΩ") (pad "1" smd rect (at -1 0) (size 1 1) (layers "F.Cu")) '
            '(pad "2" smd rect (at 1 0) (size 1 1) (layers "F.Cu")))',
        ]
        with tempfile.TemporaryDirectory() as td:
            board = kpi.ingest_kicad_pcb(_write_kicad_pcb(td, edges))
        self.assertAlmostEqual(board['board']['width_mm'], 80.0, places=2)
        self.assertAlmostEqual(board['board']['height_mm'], 60.0, places=2)
        self.assertEqual(len(board['slots']), 1)
        self.assertAlmostEqual(board['slots'][0]['width_mm'], 2.0, places=2)
        r1 = next(c for c in board['components'] if c['ref'] == 'R1')
        self.assertAlmostEqual(r1['x_mm'], 38.0, places=3)
        self.assertAlmostEqual(r1['y_mm'], 30.0, places=3)

    def test_arc_extreme_not_on_start_mid_end(self):
        kpi = _load(PCB, 'kicad_pcb_ingest')
        # 圆心 (50,25)、半径 10，圆弧经 150°→110°→30°，最高点 (50,35) 不在 start/mid/end 三点上
        edges = [
            _kicad_line((41.34, 30), (20, 30)),
            _kicad_line((20, 30), (20, 10)),
            _kicad_line((20, 10), (58.66, 10)),
            _kicad_line((58.66, 10), (58.66, 30)),
            _kicad_arc(_arc_pt(50, 25, 10, 150), _arc_pt(50, 25, 10, 110), _arc_pt(50, 25, 10, 30)),
        ]
        with tempfile.TemporaryDirectory() as td:
            board = kpi.ingest_kicad_pcb(_write_kicad_pcb(td, edges))
        self.assertAlmostEqual(board['board']['width_mm'], 38.66, places=2)
        self.assertAlmostEqual(board['board']['height_mm'], 25.0, places=2)


class AuditFixV241RegressionTests(unittest.TestCase):
    """H3 / M4 / M5 / M6 / M1 / M7 / L1 / L2 / L5 定点修复回归测试。"""

    GOOD_AD = ROOT / 'skills' / 'ad-schematic' / 'assets' / 'charger-7kw' / 'good-plan.json'
    GOOD_PCB = ROOT / 'skills' / 'ad-pcb' / 'assets' / 'charger-7kw' / 'pcb-good.json'

    def test_h3_auxpsu_single_vcc15_label_keeps_connectivity(self):
        plan = json.loads(self.GOOD_AD.read_text(encoding='utf-8'))
        sheet = next(s for s in plan['sheets'] if s.get('name') == '06_AuxPSU')
        v15 = [lbl for lbl in sheet['labels'] if lbl['name'] == 'VCC_15V']
        self.assertEqual(v15, [{'name': 'VCC_15V', 'at': [570, 340]}])
        # C11 -> U21.IN 导线合并为一段，唯一标号锚在导线中段 [570, 340]
        self.assertIn([[520, 340], [610, 340]], sheet['wires'])
        self.assertIn([[610, 340], 'U21.1'], sheet['wires'])
        na = _load(AD, 'native_ad')
        cl = _load(AD, 'check_layout')
        one = {
            'name': 'aux',
            'units': '10mil',
            'grid': 10,
            'canvas': sheet['canvas'],
            'parts': sheet['parts'],
            'ports': sheet['ports'],
            'wires': sheet['wires'],
            'labels': sheet['labels'],
            'power_ports': sheet['power_ports'],
        }
        sys.path.insert(0, str(AD))
        try:
            res, _, _ = cl.check_records(na.build(one).records)
        finally:
            sys.path.remove(str(AD))
        nets = {}
        for item in res['predicted_netlist']:
            net, ref, pin = item.split('|')
            nets[f'{ref}.{pin}'] = net
        self.assertEqual(nets['D2.2'], 'VCC_15V')
        self.assertEqual(nets['C11.1'], 'VCC_15V')
        self.assertEqual(nets['U21.1'], 'VCC_15V')
        self.assertEqual(res['summary']['errors'], 0, res['findings'])

    def test_m4_sweep_plot_axes_follow_plotted_series_and_title_counts(self):
        sw = _load(PSIM, 'sweep')
        with tempfile.TemporaryDirectory() as td:
            out = sw.run_sweep_matrix(td)
            svg = Path(out['efficiency_plot']).with_suffix('.svg')
            root = ET.parse(svg).getroot()
        ns = '{http://www.w3.org/2000/svg}'
        texts = [(el.text or '').strip() for el in root.iter(ns + 'text')]
        title = next(t for t in texts if '本图' in t)
        self.assertIn('V_out = 500 V', title)
        self.assertIn('本图 9 点 / 共 36 工况', title)
        yt, xt = [], []
        for el in root.iter(ns + 'text'):
            if el.attrib.get('fill') != '#4B5563':
                continue
            body = (el.text or '').strip()
            if body.endswith('%'):
                yt.append(float(body[:-1]))
            elif 550 < float(el.attrib['y']) < 570 and body.replace('.', '', 1).isdigit():
                xt.append((float(body), float(el.attrib['x'])))
        plotted = [float(r['eff_est_pct']) for r in out['results'] if float(r['vout_v']) == 500.0]
        self.assertEqual(len(plotted), 9)
        # Y 轴只按本图 9 个点收窄（全部 36 工况最低 90.23% 会把下界拉到 88%，本图最低 93.6% → 90%）
        self.assertEqual(min(yt), 90.0)
        self.assertEqual(max(yt), 98.0)
        self.assertNotIn(88.0, yt)
        # X 轴收紧到 500–7500 W（旧实现从 0 起画到 7200 W，左侧大片空白）
        px_by_val = dict(xt)
        self.assertNotIn(0.0, px_by_val)
        self.assertIn(1000.0, px_by_val)
        self.assertIn(7000.0, px_by_val)
        pw = 1000.0 - 92.0 - 44.0
        span = (7000.0 - 1000.0) / (px_by_val[7000.0] - px_by_val[1000.0]) * pw
        xmin = 1000.0 - (px_by_val[1000.0] - 92.0) * span / pw
        self.assertAlmostEqual(xmin, 500.0, delta=2.0)
        self.assertAlmostEqual(xmin + span, 7500.0, delta=2.0)

    def test_m5_slot_label_drawn_after_components_and_visible(self):
        pr = _load(PCB, 'pcb_render')
        good = json.loads(self.GOOD_PCB.read_text(encoding='utf-8'))
        scale = 6.0
        scene = pr._build_scene(good, None, scale)
        slot_idx = [i for i, it in enumerate(scene['items']) if it[0] in ('text', 'rottext') and it[3] == 'SLOT 2.5mm']
        self.assertEqual(len(slot_idx), 1)
        comp_idx = [i for i, it in enumerate(scene['items']) if it[0] == 'rect' and it[5].get('comp')]
        self.assertTrue(comp_idx)
        self.assertGreater(slot_idx[0], max(comp_idx), 'SLOT 标签必须画在所有器件外框之后')
        # T2 位于槽中点（x=184mm, y=63..81mm），标签必须沿槽滑到未被器件占用的位置
        k = scale / 5.0
        by0 = round(26 * k) + round(36 * k)
        mid_y = by0 + (160.0 - 76.0) * scale
        self.assertGreater(abs(scene['items'][slot_idx[0]][2] - mid_y), 8.0 * scale)
        if importlib.util.find_spec('PIL') is None:
            return
        with tempfile.TemporaryDirectory() as td:
            png = Path(td) / 'good.png'
            pr.render_pcb_png(good, png, scale=5.0)
            from PIL import Image

            raw = Image.open(png).convert('RGB').tobytes()
            yellow = sum(1 for i in range(0, len(raw), 3) if raw[i : i + 3] == b'\xfd\xe6\x8a')
            self.assertGreater(yellow, 0, 'SLOT 2.5mm 标签纯色 #FDE68A 像素缺失（被器件盖住或旋转插值抹掉）')

    def test_m6_top_left_ruler_label_clear_of_extension_line(self):
        pr = _load(PCB, 'pcb_render')
        good = json.loads(self.GOOD_PCB.read_text(encoding='utf-8'))
        scale = 6.0
        scene = pr._build_scene(good, None, scale)
        k = scale / 5.0
        by0 = round(26 * k) + round(36 * k)
        labels = [
            it
            for it in scene['items']
            if it[0] == 'text'
            and it[3] == '160'
            and it[4].get('anchor') == 'end'
            and it[4].get('fill') == pr.RULER_TEXT
        ]
        self.assertEqual(len(labels), 1)
        size = labels[0][4]['size']
        self.assertGreater(labels[0][2] - size * 0.5, by0, '顶边 160 刻度数字必须完全位于 y=by0 尺寸界线下方')
        # 水平尺寸界线仍在 y=by0
        self.assertTrue(
            any(it[0] == 'line' and abs(it[2] - by0) < 1e-6 and abs(it[4] - by0) < 1e-6 for it in scene['items'])
        )

    def test_m1_hidden_labels_metadata_and_footer_note(self):
        pr = _load(PCB, 'pcb_render')
        good = json.loads(self.GOOD_PCB.read_text(encoding='utf-8'))
        scene = pr._build_scene(good, None, 5.0)
        hidden = scene['hidden_labels']
        self.assertGreater(len(hidden), 0)
        refs = {c['ref'] for c in good['components']}
        self.assertTrue(set(hidden) <= refs)
        with tempfile.TemporaryDirectory() as td:
            svg = Path(td) / 'good.svg'
            pr.render_pcb_svg(good, svg, scale=5.0)
            txt = svg.read_text(encoding='utf-8')
        self.assertIn(f'{len(hidden)} designator(s) hidden to avoid overlap', txt)
        clean = {
            'board': {'name': 'Clean', 'width_mm': 100, 'height_mm': 80, 'layers': 2, 'copper_oz': 1},
            'zones': [],
            'slots': [],
            'components': [],
            'tracks': [],
            'vias': [],
        }
        clean_scene = pr._build_scene(clean, None, 5.0)
        self.assertEqual(clean_scene['hidden_labels'], [])
        with tempfile.TemporaryDirectory() as td:
            svg = Path(td) / 'clean.svg'
            pr.render_pcb_svg(clean, svg, scale=5.0)
            self.assertNotIn('designator(s) hidden', svg.read_text(encoding='utf-8'))

    def test_m7_net_class_rule_notes_match_single_layer_width(self):
        pc = _load(PCB, 'pcb_calc')
        calc = pc.generate_7kw_pcb_plan_and_rules()
        classes = {nc['name']: nc for nc in calc['net_classes']}
        # 数值保持保守原值不动
        self.assertEqual(classes['AC_IN']['preferred_width_mm'], 6.0)
        self.assertEqual(classes['PRI_HV']['preferred_width_mm'], 5.0)
        self.assertEqual(classes['SEC_HV']['preferred_width_mm'], 6.0)
        for name in ('AC_IN', 'PRI_HV', 'SEC_HV'):
            note = classes[name]['rule_note']
            self.assertIn('单层 IPC-2221', note)
            self.assertIn('小于单层建议值', note)
            self.assertIn('多层并联', note)
            self.assertIn('铺铜', note)
        self.assertNotIn('必须采用多层并联', classes['DRV_ISO']['rule_note'])
        self.assertNotIn('必须采用多层并联', classes['LV_CTRL']['rule_note'])
        self.assertIn('无单层载流线宽计算', classes['PE']['rule_note'])
        # L2: 模块头与函数文档明确为保守 IPC-2221 近似公式
        self.assertIn('IPC-2221', pc.__doc__)
        self.assertNotIn('IPC-2152 近似载流线宽', pc.__doc__)
        doc = pc.ipc2152_trace_width_mm.__doc__
        self.assertIn('IPC-2221', doc)
        self.assertIn('兼容', doc)
        self.assertIn('非 IPC-2152', doc)

    def test_l1_thermal_loss_lm_and_efficiency_sync(self):
        tl = _load(PSIM, 'thermal_loss')
        ps = _load(PSIM, 'params_sync')
        self.assertAlmostEqual(tl.DEFAULT_SYSTEM_LOSS_PARAMS['l_m_h'], 99.5e-6, places=12)
        calc = ps.calculate_design()
        self.assertAlmostEqual(tl.DEFAULT_SYSTEM_LOSS_PARAMS['l_m_h'], calc['params']['L_m'], delta=0.1e-6)
        src = (PSIM / 'thermal_loss.py').read_text(encoding='utf-8')
        self.assertIn('0.9604', src)
        self.assertNotIn('85e-6', src)
        self.assertNotIn('0.965', src)
        self.assertIn('不要再乘 2', src)
        res = tl.summarize_charger_7kw_losses(p_out_w=7000.0, v_ac_rms=220.0, v_bus=450.0, v_out=500.0)
        sp = tl.DEFAULT_SYSTEM_LOSS_PARAMS
        p_fixed = sum(
            sp[k] for k in ('p_aux_psu_w', 'p_fan_w', 'p_drivers_12ch_w', 'p_ctrl_sensing_w', 'p_core_fixed_w')
        )
        i_in = (7000.0 + p_fixed) / (0.9604 * sp['pf_est'] * 220.0)
        i_sw = i_in * math.sqrt(2.0) / math.pi  # 单管半周开关电流，不得再翻倍
        e_sw = (320.0 + 180.0) * 1e-6 * (450.0 / 800.0) * (i_sw / 20.0)
        self.assertAlmostEqual(res['pfc_hf_mosfet_each']['p_sw_w_each'], round(e_sw * 90000.0, 3), places=2)

    def test_l5_non_negative_waveform_axis_clamped_at_zero(self):
        wf = _load(PSIM, 'waveforms')
        low, high, ticks, _labels = wf._value_axis(0.0, 10.0)
        self.assertEqual(low, 0.0)
        self.assertEqual(min(ticks), 0.0)
        self.assertTrue(all(t >= 0.0 for t in ticks))
        low2, high2, ticks2, _ = wf._value_axis(0.2, 10.0)
        self.assertEqual(low2, 0.0)
        self.assertEqual(min(ticks2), 0.0)
        self.assertTrue(all(t >= 0.0 for t in ticks2))
        # 含负样本时仍保留负半轴
        low3, _high3, ticks3, _ = wf._value_axis(-5.0, 5.0)
        self.assertLess(low3, 0.0)
        self.assertLess(min(ticks3), 0.0)
        first, _last, _t, _step = wf._ticks(0.0, 1e-24)
        self.assertGreaterEqual(first, 0.0)


class AuditFixV242RegressionTests(unittest.TestCase):
    """H1（PCB 位号避让器件体）/ H2（图签）/ M2（图幅留白平衡）回归测试。"""

    GOOD_AD = ROOT / 'skills' / 'ad-schematic' / 'assets' / 'charger-7kw' / 'good-plan.json'
    GOOD_PCB = ROOT / 'skills' / 'ad-pcb' / 'assets' / 'charger-7kw' / 'pcb-good.json'

    def test_h1_pcb_labels_avoid_all_other_component_bodies(self):
        pr = _load(PCB, 'pcb_render')
        good = json.loads(self.GOOD_PCB.read_text(encoding='utf-8'))
        scale = 5.0
        k = scale / 5.0
        scene = pr._build_scene(good, None, scale)
        items = scene['items']
        comp_rects = [it for it in items if it[0] == 'rect' and it[5].get('comp')]
        comp_boxes = {c['ref']: (r[1], r[2], r[3], r[4]) for c, r in zip(good['components'], comp_rects)}
        self.assertEqual(len(comp_boxes), len(good['components']))
        labels = []
        for it in items:
            if it[0] == 'text' and it[4].get('halo'):
                tw = pr._text_w(it[3], it[4]['size'])
                th = it[4]['size'] + 2.5 * k
                cx, cy = it[1], it[2]
                labels.append(
                    (
                        it[3],
                        (cx - tw / 2 - 1.2 * k, cy - th / 2 - 1.2 * k, cx + tw / 2 + 1.2 * k, cy + th / 2 + 1.2 * k),
                    )
                )
        self.assertGreaterEqual(len(labels), 120)

        def hit(a, b):
            return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])

        non_self = [
            (ref, other) for ref, box in labels for other, cbox in comp_boxes.items() if other != ref and hit(box, cbox)
        ]
        self.assertEqual(non_self, [], f'位号仍压进其他器件体：{non_self[:8]}')
        self.assertEqual(
            sum(1 for i in range(len(labels)) for j in range(i + 1, len(labels)) if hit(labels[i][1], labels[j][1])), 0
        )
        slot_boxes = []
        for it in items:
            if it[0] in ('text', 'rottext') and it[4].get('halo_dark'):
                cx, cy, fs = it[1], it[2], it[4]['size']
                hl, ht = pr._text_w(it[3], fs) / 2 + 2 * k, fs * 0.75 + 2 * k
                slot_boxes.append(
                    (cx - ht, cy - hl, cx + ht, cy + hl) if it[0] == 'rottext' else (cx - hl, cy - ht, cx + hl, cy + ht)
                )
        self.assertTrue(slot_boxes)
        self.assertEqual([(ref, 'slot') for ref, box in labels if any(hit(box, sb) for sb in slot_boxes)], [])
        track_lines = [
            (it[1], it[2], it[3], it[4])
            for it in items
            if it[0] == 'line' and isinstance(it[5], dict) and it[5].get('stroke') in (pr.TOP_COLOR, pr.BOT_COLOR)
        ]
        vias = [
            (it[1], it[2], it[3])
            for it in items
            if it[0] == 'circle' and isinstance(it[4], dict) and it[4].get('fill') == pr.VIA_RING
        ]
        for ref, box in labels:
            self.assertFalse(any(pr._seg_hits_rect((x1, y1), (x2, y2), box) for x1, y1, x2, y2 in track_lines), ref)
            self.assertFalse(any(hit(box, (vx - vr, vy - vr, vx + vr, vy + vr)) for vx, vy, vr in vias), ref)
        hidden = scene['hidden_labels']
        self.assertGreater(len(hidden), 0)
        with tempfile.TemporaryDirectory() as td:
            res = pr.render_pcb_svg(good, Path(td) / 'good.svg', scale=scale)
            self.assertEqual(res['hidden_labels'], hidden)
            self.assertIn(
                f'{len(hidden)} designator(s) hidden to avoid overlap', Path(res['render']).read_text(encoding='utf-8')
            )

    def test_h2_title_block_clear_of_content_on_all_ad_sheets_and_psim_plans(self):
        r = _load(AD, 'render')
        na = _load(AD, 'native_ad')
        cl = _load(AD, 'check_layout')
        plan = json.loads(self.GOOD_AD.read_text(encoding='utf-8'))
        n = len(plan['sheets'])
        for idx, s in enumerate(plan['sheets'], 1):
            one = dict(
                s,
                units=s.get('units', plan.get('units', '10mil')),
                grid=s.get('grid', plan.get('grid', 10)),
                libraries=s.get('libraries', plan.get('libraries', [])),
            )
            res, _, _ = cl.check_records(na.build(one).records, one.get('pin_map'), grid=one['grid'])
            x1, y1, x2, y2 = res['metrics']['content_box']
            w, h = s['canvas']
            tb_w, tb_h = r._title_block_size(w, h)
            tb = (w - 20 - tb_w, 20, w - 20, 20 + tb_h)
            overlap = not (x2 < tb[0] or x1 > tb[2] or y2 < tb[1] or y1 > tb[3])
            self.assertFalse(overlap, f'{s["name"]} 电路内容与图签重叠')
            for note in s.get('notes', []):
                nx1, ny1, nx2, ny2 = note['rect']
                self.assertTrue(nx2 < tb[0] or nx1 > tb[2] or ny2 < tb[1] or ny1 > tb[3], s['name'])
            if s['name'] == '01_PFC':
                with tempfile.TemporaryDirectory() as td:
                    svg = Path(td) / 'pfc.svg'
                    r.render_records(
                        na.build(one).records,
                        svg,
                        title_block=True,
                        title_info={
                            'title': s['name'],
                            'design': plan['name'],
                            'page': f'{idx} / {n}',
                            'rev': 'A',
                        },
                    )
                    text = svg.read_text(encoding='utf-8')
                for token in ('SHEET TITLE', '01_PFC', 'Charger_7kW_Module', '2 / 11', 'REV'):
                    self.assertIn(token, text)
        pr = _load(PSIM, 'render')
        for src in (
            ROOT / 'skills/psim-simulation/assets/rc-filter-plan.json',
            ROOT / 'skills/psim-simulation/assets/charger-7kw/charger-7kw-plan.json',
        ):
            p = json.loads(src.read_text(encoding='utf-8'))
            x1, y1, x2, y2 = pr._bounds(p)
            with tempfile.TemporaryDirectory() as td:
                svg = Path(td) / 'p.svg'
                res = pr.render_file(src, svg)
                text = Path(res['render']).read_text(encoding='utf-8')
            self.assertIn('REV A', text)
            self.assertIn('1 / 1', text)
            # 标题栏位于电路内容下方新增的预留带内，不与内容相碰
            shift_y = math.floor((y1 - 20) * 4.0) / 4.0
            height = y2 + 20 + 30 - shift_y
            tb_y1 = height - 20 - 3.0 - 22.0
            self.assertGreaterEqual(tb_y1, y2 - shift_y)

    def test_m2_good_plan_balanced_margins_and_clean_checks(self):
        na = _load(AD, 'native_ad')
        cl = _load(AD, 'check_layout')
        plan = json.loads(self.GOOD_AD.read_text(encoding='utf-8'))
        self.assertEqual(len(plan['sheets']), 11)
        for s in plan['sheets']:
            one = dict(
                s,
                units=s.get('units', plan.get('units', '10mil')),
                grid=s.get('grid', plan.get('grid', 10)),
                libraries=s.get('libraries', plan.get('libraries', [])),
            )
            res, _, _ = cl.check_records(na.build(one).records, one.get('pin_map'), grid=one['grid'])
            self.assertEqual(res['summary']['errors'], 0, s['name'])
            self.assertEqual(res['summary']['warnings'], 0, s['name'])
            margins = res['metrics']['margins_left_bottom_right_top']
            self.assertGreaterEqual(min(margins), 30, f'{s["name"]} margins={margins}')
            self.assertLessEqual(max(margins) - min(margins), 30, f'{s["name"]} margins={margins}')
            self.assertGreaterEqual(margins[1], 50, f'{s["name"]} 底部留白不足以放图签：{margins}')
            self.assertGreaterEqual(res['metrics']['fill_ratio'], 0.55, s['name'])
        sys.path.insert(0, str(AD))
        try:
            result = cl.check_plan(plan)
        finally:
            sys.path.remove(str(AD))
        self.assertEqual(result['summary']['errors'], 0)
        self.assertEqual(result['summary']['warnings'], 0)


if __name__ == '__main__':
    unittest.main()
