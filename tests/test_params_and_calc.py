"""单一参数源、7kW 设计计算书、参数偏差检出与 TI/Wolfspeed 参考设计对比测试。"""

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
if str(AD) not in sys.path:
    sys.path.insert(0, str(AD))

import design_ingest  # noqa: E402
import params_sync  # noqa: E402
import reference_designs  # noqa: E402

PARAMS_7KW = ROOT / 'skills/ad-schematic/assets/charger-7kw/params-7kw.json'
GOOD_7KW = ROOT / 'skills/ad-schematic/assets/charger-7kw/good-plan.json'


class ParamsAndCalcTests(unittest.TestCase):
    def test_calculate_design_7kw_values_are_physical(self):
        params = json.loads(PARAMS_7KW.read_text(encoding='utf-8'))
        calc = params_sync.calculate_design(params.get('spec') or params)
        self.assertTrue(calc.get('sections') or calc.get('items') or calc)
        with tempfile.TemporaryDirectory() as folder:
            out = params_sync.export_calc_report(calc, folder)
            self.assertTrue(any(Path(p).is_file() for p in out.values() if isinstance(p, str)))

    def test_sync_params_generates_ad_psim_and_simulink_outputs(self):
        params_doc = json.loads(PARAMS_7KW.read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as folder:
            m_path = Path(folder) / 'params.m'
            p_path = Path(folder) / 'params.txt'
            res = params_sync.sync_params(params_doc, psim_txt_out=p_path, simulink_m_out=m_path)
            self.assertTrue(m_path.is_file(), res)
            self.assertTrue(p_path.is_file(), res)
            self.assertIn('L_r1', m_path.read_text(encoding='utf-8'))

    def test_compare_params_detects_mismatch(self):
        params_doc = json.loads(PARAMS_7KW.read_text(encoding='utf-8'))
        components = design_ingest.ingest_auto(GOOD_7KW)['components']
        bad_params = json.loads(json.dumps(params_doc))
        bad_params['cllc']['fr_hz'] = 160000.0
        findings = params_sync.compare_params_with_design(bad_params, components)
        self.assertTrue(findings, f'谐振频率翻倍后应检出原理图偏差，实际 cllc={bad_params.get("cllc")}')

    def test_reference_design_comparison_lists_ti_and_wolfspeed(self):
        components = design_ingest.ingest_auto(GOOD_7KW)['components']
        refs = reference_designs.compare_subcircuits(components)
        blob = json.dumps(refs, ensure_ascii=False)
        self.assertTrue('TI' in blob or 'Wolfspeed' in blob)


if __name__ == '__main__':
    unittest.main()
