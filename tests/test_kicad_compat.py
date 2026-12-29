"""KiCad 6/7/8/9 零依赖兼容测试：.kicad_sch、KiCad .net 与 .kicad_pcb 解析、审图、审板与渲染。"""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
PCB = ROOT / 'skills/ad-pcb/scripts'
KICAD_SCH = ROOT / 'skills/ad-schematic/assets/charger-7kw/charger-7kw-sample.kicad_sch'
KICAD_PCB = ROOT / 'skills/ad-pcb/assets/charger-7kw/charger-7kw-sample.kicad_pcb'
for p in (str(AD), str(PCB)):
    if p not in sys.path:
        sys.path.insert(0, p)

import kicad_ingest  # noqa: E402
import kicad_pcb_ingest  # noqa: E402


class KiCadCompatTests(unittest.TestCase):
    def test_kicad_sch_review_passes(self):
        self.assertTrue(KICAD_SCH.is_file())
        ir = kicad_ingest.ingest_kicad_sch(KICAD_SCH)
        self.assertGreater(len(ir['components']), 0)
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run(
                [sys.executable, str(AD / 'native_ad.py'), 'review', str(KICAD_SCH), folder],
                capture_output=True,
                check=False,
            )
            self.assertEqual(done.returncode, 0, done.stderr.decode('utf-8', errors='replace'))
            data = json.loads(done.stdout.decode('utf-8'))
            self.assertEqual(data['summary']['must_fix'], 0, data)

    def test_kicad_net_parser(self):
        sample_net = """(export (version "E")
          (components
            (comp (ref "R1") (value "10k") (footprint "Resistor_SMD:R_0805")
              (property (name "MPN") (value "RC0805FR-0710KL"))
              (property (name "Voltage") (value "150V"))))
          (nets
            (net (code "1") (name "VIN")
              (node (ref "R1") (pin "1")))
            (net (code "2") (name "GND")
              (node (ref "R1") (pin "2")))))"""
        with tempfile.TemporaryDirectory() as folder:
            net_path = Path(folder) / 'sample.net'
            net_path.write_text(sample_net, encoding='utf-8')
            ir = kicad_ingest.ingest_kicad_net(net_path)
            self.assertEqual(len(ir['components']), 1)
            self.assertEqual(ir['components'][0]['ref'], 'R1')
            self.assertIn('VIN', ir['nets'])

    def test_kicad_pcb_review_and_render(self):
        self.assertTrue(KICAD_PCB.is_file())
        board = kicad_pcb_ingest.ingest_kicad_pcb(KICAD_PCB)
        self.assertGreater(len(board['components']), 0)
        self.assertTrue(board.get('slots'), 'KiCad 样例 PCB 应包含 Edge.Cuts 机械隔离槽')
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'rev'
            done = subprocess.run(
                [
                    sys.executable,
                    str(PCB / 'native_pcb.py'),
                    'review',
                    str(KICAD_PCB),
                    str(out),
                    '--sch-ir',
                    str(KICAD_SCH),
                ],
                capture_output=True,
                check=False,
            )
            self.assertEqual(done.returncode, 0, done.stderr.decode('utf-8', errors='replace'))
            data = json.loads(done.stdout.decode('utf-8'))
            self.assertEqual(data['summary']['must_fix'], 0, data)
            self.assertEqual(data['summary']['suggest'], 0, data)
            svg_out = Path(folder) / 'kpcb.svg'
            r_done = subprocess.run(
                [sys.executable, str(PCB / 'native_pcb.py'), 'render', str(KICAD_PCB), str(svg_out)],
                capture_output=True,
                check=False,
            )
            self.assertEqual(r_done.returncode, 0, r_done.stderr.decode('utf-8', errors='replace'))
            self.assertIn('<svg', svg_out.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
