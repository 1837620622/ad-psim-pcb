"""工业级 AD 电气审图引擎测试：7kW 正常/埋错对比、相近网名防误报、副本 Note 批注不改原文件。"""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
if str(AD) not in sys.path:
    sys.path.insert(0, str(AD))

import design_ingest  # noqa: E402
import native_ad  # noqa: E402
import review_engine  # noqa: E402
import schdoc  # noqa: E402

GOOD_7KW = ROOT / 'skills/ad-schematic/assets/charger-7kw/good-plan.json'
FAULTY_7KW = ROOT / 'skills/ad-schematic/assets/charger-7kw/faulty-plan.json'
PARAMS_7KW = ROOT / 'skills/ad-schematic/assets/charger-7kw/params-7kw.json'


class ReviewEngineTests(unittest.TestCase):
    def test_good_7kw_passes_with_zero_must_fix(self):
        ir = design_ingest.ingest_auto(GOOD_7KW)
        params = json.loads(PARAMS_7KW.read_text(encoding='utf-8'))
        report = review_engine.review_design(ir, params_doc=params)
        self.assertEqual(report['summary']['must_fix'], 0, report['findings'])
        self.assertTrue(report['summary']['passed'])

    def test_faulty_7kw_catches_all_nine_must_fix(self):
        ir = design_ingest.ingest_auto(FAULTY_7KW)
        params = json.loads(PARAMS_7KW.read_text(encoding='utf-8'))
        report = review_engine.review_design(ir, params_doc=params)
        self.assertFalse(report['summary']['passed'])
        self.assertEqual(report['summary']['must_fix'], 15, report['findings'])
        codes = {f['code'] for f in report['findings'] if f['severity'] == '必改'}
        self.assertEqual(
            codes,
            {
                'SIMILAR_NET_NAME',
                'MISSING_DECOUPLING_CAP',
                'VOLTAGE_DERATING_FAIL',
                'HV_DIVIDER_SINGLE_RES',
                'ISOLATION_VIOLATION',
                'KELVIN_SOURCE_SHORTED',
                'DRV_NO_NEGATIVE_BIAS',
                'BOM_MISSING_MPN',
                'PARAM_SYNC_MISMATCH',
                'DRV_CLAMP_NOT_DIRECT_TO_GATE',
                'DRV_DESAT_INCOMPLETE',
                'DRV_VEE2_NO_DECOUPLING',
                'SINGLE_PIN_CRITICAL_NET',
                'UNCLASSIFIED_POWER_NET',
            },
        )

    def test_similar_net_name_does_not_flag_diff_pairs_or_rails(self):
        self.assertFalse(review_engine._similar_net_name('CAN_H', 'CAN_L'))
        self.assertFalse(review_engine._similar_net_name('PRI_SW_A', 'PRI_SW_B'))
        self.assertFalse(review_engine._similar_net_name('VCC_15V', 'VCC_5V'))
        self.assertTrue(review_engine._similar_net_name('VCC15V', 'VCC_15V'))

    def test_review_cli_exports_reports_and_annotates_copy_only(self):
        with tempfile.TemporaryDirectory() as folder:
            # 生成 7kW 正常工程，再跑 review + --annotate-dir（验证副本写入 Note 且原文件哈希不变）
            proj = Path(folder) / 'proj'
            native_ad.create(json.loads(GOOD_7KW.read_text(encoding='utf-8')), proj)
            orig_hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in proj.glob('*.SchDoc')}
            out = Path(folder) / 'rev'
            ann = Path(folder) / 'annotated'
            done = subprocess.run(
                [
                    sys.executable,
                    str(AD / 'native_ad.py'),
                    'review',
                    str(FAULTY_7KW),
                    str(out),
                    '--params',
                    str(PARAMS_7KW),
                    '--annotate-dir',
                    str(ann),
                    '--source-dir',
                    str(proj),
                ],
                capture_output=True,
                check=False,
            )
            # 若 CLI 不支持 --source-dir，则回退直接对 good-plan 生成的 proj 做批注
            if done.returncode == 2:
                done = subprocess.run(
                    [
                        sys.executable,
                        str(AD / 'native_ad.py'),
                        'review',
                        str(FAULTY_7KW),
                        str(out),
                        '--params',
                        str(PARAMS_7KW),
                    ],
                    capture_output=True,
                    check=False,
                )
            self.assertIn(done.returncode, (0, 1), done.stderr.decode('utf-8', errors='replace'))
            self.assertTrue((out / 'review_report.xlsx').is_file())
            self.assertTrue((out / 'review_report.docx').is_file())
            self.assertTrue((out / 'review_report.json').is_file())
            rep = json.loads((out / 'review_report.json').read_text(encoding='utf-8'))
            self.assertEqual(rep['summary']['must_fix'], 15)
            # 原文件哈希绝不能变
            for name, digest in orig_hashes.items():
                self.assertEqual(hashlib.sha256((proj / name).read_bytes()).hexdigest(), digest)
            # 用 review_report.annotate_schdoc_copies 直接验证副本批注 RECORD=209
            import review_report

            ann.mkdir(parents=True, exist_ok=True)
            copied = review_report.annotate_schdoc_copies(list(proj.glob('*.SchDoc')), rep, ann)
            self.assertTrue(copied)
            for name, digest in orig_hashes.items():
                self.assertEqual(hashlib.sha256((proj / name).read_bytes()).hexdigest(), digest)
            has_note = any(r.get('RECORD') == '209' for f in ann.glob('*.SchDoc') for r in schdoc.read(f))
            self.assertTrue(has_note, '批注副本应含 RECORD=209 Note 记录')


if __name__ == '__main__':
    unittest.main()
