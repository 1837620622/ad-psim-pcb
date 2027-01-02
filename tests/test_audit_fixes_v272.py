"""v2.7.2 独立复核修复回归测试：别名共存逐网载流 / DRV 回填收紧 / params: null 残留崩溃点。"""

import importlib.util
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
PCB = ROOT / 'skills/ad-pcb/scripts'
PSIM = ROOT / 'skills/psim-simulation/scripts'
GOOD_AD = ROOT / 'skills/ad-schematic/assets/charger-7kw/good-plan.json'
GOOD_PCB = ROOT / 'skills/ad-pcb/assets/charger-7kw/pcb-good.json'
KICAD_PCB = ROOT / 'skills/ad-pcb/assets/charger-7kw/charger-7kw-sample.kicad_pcb'
DOM_OF_NET = {
    'HV_BUS_P': 'PFC_BUS',
    'PFC_SW': 'PFC_BUS',
    'VOUT_P': 'SEC_OUT',
    'VOUT_N': 'SEC_OUT',
    'N_AC_L': 'AC_IN',
    'N_AC_N': 'AC_IN',
    'N_LV1': 'LV_CTRL',
    'DGND': 'LV_CTRL',
}


def _load(folder, mod_name):
    sp = str(folder)
    inserted = False
    if sp not in sys.path:
        sys.path.insert(0, sp)
        inserted = True
    try:
        spec = importlib.util.spec_from_file_location(
            f'_v272_{folder.parent.name}_{mod_name}', folder / f'{mod_name}.py'
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if inserted and sp in sys.path:
            sys.path.remove(sp)


class AliasCoexistV272Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rv = _load(PCB, 'pcb_review')

    def _tr(self, net, width, layer='Top', y=50.0):
        return {'net': net, 'layer': layer, 'x1_mm': 20, 'y1_mm': y, 'x2_mm': 100, 'y2_mm': y, 'width_mm': width}

    def _board(self, tracks, vias=None):
        return {
            'meta': {'name': 'AliasCoexist'},
            'board': {'width_mm': 240, 'height_mm': 100, 'copper_oz': 2.0, 'layers': 4},
            'components': [],
            'tracks': tracks,
            'vias': vias or [],
            'slots': [],
            'zones': [],
        }

    def _narrow(self, rep):
        return [f for f in rep['findings'] if f['code'] == 'PCB_TRACE_TOO_NARROW']

    def test_coexisting_alias_good_and_narrow_net_reports_narrow_one(self):
        # 复核复现：AC_L_IN 12mm 合格、AC_L_FUSED 8mm 过细，两者同板共存时后者曾被静默漏检
        for tracks in (
            [self._tr('AC_L_IN', 12.0), self._tr('AC_L_FUSED', 8.0, y=60.0)],
            [self._tr('AC_L_FUSED', 8.0, y=60.0), self._tr('AC_L_IN', 12.0)],
        ):
            rep = self.rv.review_pcb(self._board(tracks), fab_preset='jlcpcb-4l-2oz')
            narrow = self._narrow(rep)
            self.assertEqual(len(narrow), 1, rep['findings'])
            self.assertEqual(narrow[0]['nets'], 'AC_L_FUSED')
            self.assertIn('AC_L_FUSED', narrow[0]['issue'])
            self.assertFalse(rep['summary']['passed'])

    def test_coexisting_alias_both_ok_passes(self):
        rep = self.rv.review_pcb(
            self._board([self._tr('AC_L_IN', 12.0), self._tr('AC_L_FUSED', 12.0, y=60.0)]), fab_preset='jlcpcb-4l-2oz'
        )
        self.assertEqual(self._narrow(rep), [])
        self.assertTrue(rep['summary']['passed'])

    def test_coexisting_alias_both_narrow_each_reported(self):
        rep = self.rv.review_pcb(
            self._board([self._tr('AC_L_IN', 8.0), self._tr('AC_L_FUSED', 8.0, y=60.0)]), fab_preset='jlcpcb-4l-2oz'
        )
        narrow = self._narrow(rep)
        self.assertEqual(len(narrow), 2, rep['findings'])
        self.assertEqual({f['nets'] for f in narrow}, {'AC_L_IN', 'AC_L_FUSED'})
        self.assertEqual(rep['summary']['must_fix'], 2)

    def test_hierarchy_prefixed_alias_net_still_checked_alongside_exact(self):
        # 板上为层次网名 /AC_L_FUSED（规范化匹配）与精确名 AC_L_IN 共存：两者都要查
        rep = self.rv.review_pcb(
            self._board([self._tr('AC_L_IN', 12.0), self._tr('/AC_L_FUSED', 8.0, y=60.0)]), fab_preset='jlcpcb-4l-2oz'
        )
        narrow = self._narrow(rep)
        self.assertEqual(len(narrow), 1, rep['findings'])
        self.assertIn('AC_L_FUSED', narrow[0]['nets'])
        self.assertIn('AC_L_FUSED', narrow[0]['issue'])

    def test_coexisting_alias_net_via_check_not_masked_by_first_match(self):
        # AC_L_IN 单层合格；AC_L_FUSED 跨 Top/Bottom 却只有一个过孔，不得因首个候选 AC_L_IN 命中而漏检
        vias = [{'net': 'AC_L_FUSED', 'x_mm': 100.0, 'y_mm': 60.0, 'drill_mm': 0.3, 'diameter_mm': 0.6}]
        tracks = [
            self._tr('AC_L_IN', 12.0),
            self._tr('AC_L_FUSED', 12.0, layer='Top', y=60.0),
            self._tr('AC_L_FUSED', 12.0, layer='Bottom', y=60.0),
        ]
        rep = self.rv.review_pcb(self._board(tracks, vias), fab_preset='jlcpcb-4l-2oz')
        via_findings = [f for f in rep['findings'] if f['code'] == 'PCB_INSUFFICIENT_VIAS']
        self.assertEqual(len(via_findings), 1, rep['findings'])
        self.assertEqual(via_findings[0]['nets'], 'AC_L_FUSED')
        self.assertIn('AC_L_FUSED', via_findings[0]['issue'])


class DrvBackfillV272Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.native_pcb = _load(PCB, 'native_pcb')
        cls.kpi = _load(PCB, 'kicad_pcb_ingest')
        cls.rv = _load(PCB, 'pcb_review')

    def _merge(self, pin_map, net_domains=None, net_isolation=None):
        plan = {
            'net_domains': net_domains or {},
            'net_isolation': net_isolation or {},
            'sheets': [{'pin_map': pin_map}],
        }
        ir = {'net_zones': {}}
        self.native_pcb.merge_sch_net_zones(ir, plan)
        return ir['net_zones']

    def test_driver_ic_ref_is_not_backfilled(self):
        # 隔离驱动 IC U5 副边按驱动位号命名 DRV_U5_*，原边网络全在 LV_CTRL —— 不得被回填成 LV_CTRL
        zones = self._merge(
            {
                'U5.1': 'PWM_Q1',
                'U5.2': 'VCC_5V',
                'U5.3': 'DGND',
                'U5.4': 'DRV_U5_G',
                'U5.5': 'DRV_U5_KS',
                'U5.6': 'DRV_U5_OUT',
            },
            {'PWM_Q1': 'LV_CTRL', 'VCC_5V': 'LV_CTRL', 'DGND': 'LV_CTRL'},
        )
        for net in ('DRV_U5_G', 'DRV_U5_KS', 'DRV_U5_OUT'):
            self.assertNotIn(net, zones)
        self.assertEqual(zones['PWM_Q1'], 'LV_CTRL')

    def test_power_switch_with_unlisted_pin_net_is_skipped(self):
        # Q3 的 AC_N 漏写进 net_domains：其余已入表引脚只剩 PRI_HV，旧规则会错误回填，现必须跳过
        zones = self._merge(
            {'Q3.1': 'AC_N', 'Q3.2': 'HV_BUS_P', 'Q3.3': 'DRV_Q3_G', 'Q3.4': 'DRV_Q3_KS'},
            {'HV_BUS_P': 'PFC_BUS'},
        )
        self.assertNotIn('DRV_Q3_G', zones)
        self.assertNotIn('DRV_Q3_KS', zones)

    def test_power_switch_with_unconnected_pin_is_skipped(self):
        # pin_map 里该位号有网络为空的引脚（未入表）：视为可能跨域，不猜
        zones = self._merge(
            {'Q5.1': 'HV_BUS_P', 'Q5.2': 'PFC_SW', 'Q5.3': '', 'Q5.4': 'DRV_Q5_G'},
            {'HV_BUS_P': 'PFC_BUS', 'PFC_SW': 'PFC_BUS'},
        )
        self.assertNotIn('DRV_Q5_G', zones)

    def test_power_switch_cross_domain_still_not_backfilled(self):
        zones = self._merge(
            {'Q3.1': 'AC_N', 'Q3.2': 'HV_BUS_P', 'Q3.3': 'DRV_Q3_G', 'Q3.4': 'DRV_Q3_KS'},
            {'AC_N': 'AC_IN', 'HV_BUS_P': 'PFC_BUS'},
        )
        self.assertNotIn('DRV_Q3_G', zones)
        self.assertNotIn('DRV_Q3_KS', zones)

    def test_power_switch_all_pins_listed_single_domain_is_backfilled(self):
        tested = {
            'Q1': ('HV_BUS_P', 'PFC_SW', 'DRV_Q1_G', 'PRI_HV'),
            'M1': ('VOUT_P', 'VOUT_N', 'DRV_M1_G', 'SEC_HV'),
            'SW2': ('N_AC_L', 'N_AC_N', 'DRV_SW2_G', 'AC_IN'),
            'IGBT3': ('N_LV1', 'DGND', 'DRV_IGBT3_G', 'LV_CTRL'),
        }
        for ref, (n1, n2, drv, expect) in tested.items():
            pin_map = {f'{ref}.1': n1, f'{ref}.2': n2, f'{ref}.3': drv, f'{ref}.4': f'DRV_{ref}_KS'}
            with self.subTest(ref=ref):
                zones = self._merge(pin_map, {n1: DOM_OF_NET[n1], n2: DOM_OF_NET[n2]})
                self.assertEqual(zones.get(drv), expect)
                self.assertEqual(zones.get(f'DRV_{ref}_KS'), expect)

    def test_explicit_domain_wins_over_backfill(self):
        zones = self._merge(
            {'Q1.1': 'HV_BUS_P', 'Q1.2': 'PFC_SW', 'Q1.3': 'DRV_Q1_KS', 'Q1.4': 'DRV_Q1_G'},
            {'HV_BUS_P': 'PFC_BUS', 'PFC_SW': 'PFC_BUS'},
            {'DRV_Q1_G': 'SEC_HV'},
        )
        self.assertEqual(zones['DRV_Q1_G'], 'SEC_HV')
        self.assertEqual(zones['DRV_Q1_KS'], 'PRI_HV')

    def test_7kw_assets_still_classified_correctly(self):
        board = self.kpi.ingest_kicad_pcb(KICAD_PCB)
        good_plan = json.loads(GOOD_AD.read_text(encoding='utf-8'))
        self.native_pcb.merge_sch_net_zones(board, good_plan)
        zones = board['net_zones']
        self.assertEqual(self.rv._zone_of_net('DRV_Q1_G', zones), 'PRI_HV')
        self.assertEqual(self.rv._zone_of_net('DRV_Q2_G', zones), 'PRI_HV')
        self.assertEqual(self.rv._zone_of_net('DRV_Q10_G', zones), 'SEC_HV')
        self.assertEqual(self.rv._zone_of_net('DRV_Q12_G', zones), 'SEC_HV')
        # Q3/Q4 跨 AC_IN / PRI_HV，保持未分类
        self.assertNotIn('DRV_Q3_G', zones)
        self.assertNotIn('DRV_Q4_G', zones)
        # 驱动 IC U* 不再被回填
        self.assertFalse([k for k in zones if k.upper().startswith('DRV_U')], list(zones))
        good_pcb = json.loads(GOOD_PCB.read_text(encoding='utf-8'))
        rep_good = self.rv.review_pcb(good_pcb, fab_preset='jlcpcb-4l-2oz')
        self.assertEqual(rep_good['summary']['must_fix'], 0, rep_good['findings'])
        rep_board = self.rv.review_pcb(board, fab_preset='jlcpcb-4l-2oz')
        self.assertEqual(rep_board['summary']['must_fix'], 0, rep_board['findings'])


class ParamsNullResidualV272Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rv = _load(PCB, 'pcb_review')
        cls.rd = _load(PCB, 'reference_designs')
        cls.review_engine = _load(AD, 'review_engine')
        cls.design_ingest = _load(AD, 'design_ingest')

    def test_pcb_review_with_params_null_resistor_does_not_crash(self):
        # 复核复现：电阻 value 为空且 params: null 时 pcb_review 高压分压链循环 AttributeError
        board = {
            'meta': {'name': 'ParamsNull'},
            'board': {'width_mm': 100, 'height_mm': 80, 'copper_oz': 2.0},
            'components': [
                {
                    'ref': 'R5',
                    'layer': 'Top',
                    'x_mm': 50,
                    'y_mm': 40,
                    'value': '',
                    'footprint': '0805',
                    'role': 'resistor',
                    'pins': 2,
                }
            ],
            'tracks': [],
            'vias': [],
            'slots': [],
            'net_zones': {'HV_BUS_P': 'PRI_HV', 'MID_DIV': 'PRI_HV'},
        }
        sch = [
            {
                'ref': 'R5',
                'value': '',
                'params': None,
                'role': '',
                'pins': [
                    {'number': '1', 'name': '1', 'net': 'HV_BUS_P'},
                    {'number': '2', 'name': '2', 'net': 'MID_DIV'},
                ],
            }
        ]
        rep = self.rv.review_pcb(board, sch_components=sch)
        self.assertIsInstance(rep, dict)
        self.assertIn('findings', rep)

    def test_reference_designs_params_null_does_not_crash(self):
        for folder in (AD, PCB, PSIM):
            mod = self.rd if folder == PCB else _load(folder, 'reference_designs')
            comps = [
                {'ref': 'U1', 'value': 'ACS712', 'lib_ref': '', 'params': None, 'pins': [], 'sheet': 'S1'},
                {'ref': 'Q1', 'value': '', 'lib_ref': '', 'params': None, 'pins': [], 'sheet': 'S1'},
            ]
            self.assertIsInstance(mod.compare_subcircuits(comps), list, folder)
            self.assertIsInstance(mod._detect_subcircuits(comps), list, folder)

    def test_review_engine_with_params_null_components_does_not_crash(self):
        ir = self.design_ingest.ingest_plan(GOOD_AD)
        for comp in ir['components']:
            comp['params'] = None
            for key in ('value', 'voltage_rating', 'current_rating', 'power_rating', 'mpn'):
                comp[key] = ''
        rep = self.review_engine.review_design(ir)
        self.assertIsInstance(rep, dict)
        self.assertIn('findings', rep)


if __name__ == '__main__':
    unittest.main()
