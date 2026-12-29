"""PSIM 2026 标定元件、7kW 谐振级审阅、热损、36 工况扫频与 DFT/ZVS 波形分析测试。"""

import csv
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PSIM = ROOT / 'skills/psim-simulation/scripts'
GOOD_PSIM = ROOT / 'skills/psim-simulation/assets/charger-7kw/charger-7kw-plan.json'
FAULTY_PSIM = ROOT / 'skills/psim-simulation/assets/charger-7kw/charger-7kw-faulty-plan.json'


def _load_psim_mod(name):
    added = False
    if str(PSIM) not in sys.path:
        sys.path.insert(0, str(PSIM))
        added = True
    try:
        spec = importlib.util.spec_from_file_location(f'psim_{name}', PSIM / f'{name}.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if added and str(PSIM) in sys.path:
            sys.path.remove(str(PSIM))


psim_plan = _load_psim_mod('psim_plan')
psim_check_layout = _load_psim_mod('check_layout')
psim_review = _load_psim_mod('psim_review')
thermal_loss = _load_psim_mod('thermal_loss')
sweep = _load_psim_mod('sweep')


class PsimPowerAndReviewTests(unittest.TestCase):
    def test_24_calibrated_symbols_and_xflip_order(self):
        self.assertGreaterEqual(len(psim_plan.SYMBOLS), 24)
        self.assertIn('TF_1F_1', psim_plan.SYMBOLS)
        self.assertIn('TF_IDEAL', psim_plan.SYMBOLS)
        self.assertIn('LABEL', psim_plan.SYMBOLS)
        # TF_1F_1 与 TF_IDEAL 的副边端口顺序相反
        self.assertNotEqual(psim_plan.SYMBOLS['TF_1F_1']['ports'][2:], psim_plan.SYMBOLS['TF_IDEAL']['ports'][2:])
        # XFLIP 须在旋转前先做水平镜像
        el_no_flip = {'type': 'MOSFET', 'name': 'Q1', 'attributes': {'PORTS': '{100,100}', 'DIRECTION': 0, 'XFLIP': 0}}
        el_flip = {'type': 'MOSFET', 'name': 'Q1', 'attributes': {'PORTS': '{100,100}', 'DIRECTION': 0, 'XFLIP': 1}}
        p0 = psim_plan.ports(el_no_flip)
        p1 = psim_plan.ports(el_flip)
        self.assertNotEqual(p0[2][0], p1[2][0], 'XFLIP=1 应镜像栅极端口 X 坐标')

    def test_7kw_psim_good_and_faulty_review(self):
        good = json.loads(GOOD_PSIM.read_text(encoding='utf-8'))
        chk = psim_check_layout.check_plan(good)
        self.assertEqual(chk['summary']['errors'], 0, chk['findings'])
        self.assertEqual(chk['summary']['warnings'], 0, chk['findings'])
        rep_good = psim_review.review_psim_plan(good)
        self.assertEqual(rep_good['summary']['must_fix'], 0, rep_good['findings'])
        self.assertTrue(rep_good['summary']['passed'])

        faulty = json.loads(FAULTY_PSIM.read_text(encoding='utf-8'))
        rep_bad = psim_review.review_psim_plan(faulty)
        self.assertFalse(rep_bad['summary']['passed'])
        self.assertGreaterEqual(rep_bad['summary']['must_fix'], 5, rep_bad['findings'])

    def test_thermal_loss_and_36_case_sweep_matrix(self):
        summary = thermal_loss.summarize_charger_7kw_losses(p_out_w=7000.0, v_ac_rms=220.0, v_out=500.0)
        self.assertGreater(summary['totals_w']['total_loss_est'], 0.0)
        self.assertGreater(summary['efficiency_est_pct'], 90.0)
        cases = sweep.build_sweep_cases()
        self.assertEqual(len(cases), 36)
        with tempfile.TemporaryDirectory() as folder:
            out = sweep.run_sweep_matrix(folder, max_cases=4)
            self.assertTrue(Path(out['xlsx']).is_file())
            self.assertEqual(out['case_count'], 4)

    def test_analyze_waveform_signal_mode_dft_zvs_and_xlsx(self):
        with tempfile.TemporaryDirectory() as folder:
            csv_path = Path(folder) / 'wave.csv'
            xlsx_path = Path(folder) / 'wave.xlsx'
            fs = 50.0
            n = 400
            with csv_path.open('w', newline='', encoding='utf-8') as fh:
                writer = csv.writer(fh)
                writer.writerow(['Time', 'Vin', 'Iin', 'Vout', 'Iout', 'GateQ1', 'VdsQ1'])
                for k in range(n):
                    t = k / (n - 1) * (1.0 / fs)
                    vin = 311.0 * math.sin(2 * math.pi * fs * t)
                    iin = 45.0 * math.sin(2 * math.pi * fs * t) + 2.0 * math.sin(6 * math.pi * fs * t)
                    vout = 500.0 + 1.5 * math.sin(2 * math.pi * 200 * t)
                    iout = 14.0
                    gate = 1.0 if (k % 40) >= 10 else 0.0
                    vds = 0.5 if (k % 40) in (9, 10, 11) else 450.0 * (1.0 - gate)
                    writer.writerow([f'{t:.8e}', f'{vin:.4f}', f'{iin:.4f}', f'{vout:.4f}', iout, gate, vds])
            done = subprocess.run(
                [
                    sys.executable,
                    str(PSIM / 'analyze_waveform.py'),
                    str(csv_path),
                    '--vin',
                    'Vin',
                    '--iin',
                    'Iin',
                    '--vout',
                    'Vout',
                    '--iout',
                    'Iout',
                    '--ac-input',
                    '--fundamental-hz',
                    str(fs),
                    '--cycles',
                    '1',
                    '--switch',
                    'Q1:GateQ1:VdsQ1',
                    '--xlsx',
                    str(xlsx_path),
                ],
                capture_output=True,
                check=False,
            )
            self.assertEqual(done.returncode, 0, done.stderr.decode('utf-8', errors='replace'))
            data = json.loads(done.stdout.decode('utf-8'))
            self.assertGreater(data['thdi_percent'], 3.0)
            self.assertIn('input_displacement_pf', data)
            self.assertIn('vout_ripple_vpp', data)
            self.assertTrue(data['zvs']['Q1']['zvs_achieved'])
            self.assertTrue(xlsx_path.is_file())


if __name__ == '__main__':
    unittest.main()
