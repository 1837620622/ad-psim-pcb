"""v2.7.3 边界修复回归测试：KiCad 层次网载流/换层过孔/未匹配提示 / 覆铜内含定位点 /
畸形超长线段锐角分桶封顶 / net_zones 大小写无关匹配 / parse_si 紧贴 AC/DC 前缀。"""

import importlib.util
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
PCB = ROOT / 'skills/ad-pcb/scripts'
PSIM = ROOT / 'skills/psim-simulation/scripts'


def _load(folder, mod_name):
    sp = str(folder)
    inserted = False
    if sp not in sys.path:
        sys.path.insert(0, sp)
        inserted = True
    try:
        spec = importlib.util.spec_from_file_location(
            f'_v273_{folder.parent.name}_{mod_name}', folder / f'{mod_name}.py'
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if inserted and sp in sys.path:
            sys.path.remove(sp)


class HierarchyHighCurrentV273Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rv = _load(PCB, 'pcb_review')

    def _tr(self, net, width, layer='Top', y=50.0, x1=20.0, x2=100.0):
        return {'net': net, 'layer': layer, 'x1_mm': x1, 'y1_mm': y, 'x2_mm': x2, 'y2_mm': y, 'width_mm': width}

    def _board(self, tracks, vias=None, net_zones=None):
        return {
            'meta': {'name': 'HierHighCurrent'},
            'board': {'width_mm': 240, 'height_mm': 100, 'copper_oz': 2.0, 'layers': 4},
            'components': [],
            'tracks': tracks,
            'vias': vias or [],
            'slots': [],
            'zones': [],
            'net_zones': net_zones or {},
        }

    def test_exact_and_hierarchical_same_name_coexist_both_checked(self):
        # 顶层 AC_L_IN 12mm 合格 + 层次网 /Sub/AC_L_IN 0.5mm 过细：不能因精确命中短路而漏检后者
        for tracks in (
            [self._tr('AC_L_IN', 12.0), self._tr('/Sub/AC_L_IN', 0.5, y=60.0)],
            [self._tr('/Sub/AC_L_IN', 0.5, y=60.0), self._tr('AC_L_IN', 12.0)],
        ):
            rep = self.rv.review_pcb(self._board(tracks), fab_preset='jlcpcb-4l-2oz')
            narrow = [f for f in rep['findings'] if f['code'] == 'PCB_TRACE_TOO_NARROW']
            self.assertEqual(len(narrow), 1, rep['findings'])
            self.assertEqual(narrow[0]['nets'], '/Sub/AC_L_IN')
            self.assertFalse(rep['summary']['passed'])

    def test_two_hierarchical_sheets_same_leaf_both_checked(self):
        tracks = [
            self._tr('/SheetA/VOUT_P', 12.0, y=40.0),
            self._tr('/SheetB/VOUT_P', 1.0, y=60.0),
        ]
        rep = self.rv.review_pcb(self._board(tracks), fab_preset='jlcpcb-4l-2oz')
        narrow = [f for f in rep['findings'] if f['code'] == 'PCB_TRACE_TOO_NARROW']
        self.assertEqual(len(narrow), 1, rep['findings'])
        self.assertEqual(narrow[0]['nets'], '/SheetB/VOUT_P')

    def test_layer_change_vias_not_borrowed_across_hierarchical_sheets(self):
        # /A/VOUT_P 换层但 0 过孔，/B/VOUT_P 有 20 过孔：不得把 /B/VOUT_P 的过孔借给 /A/VOUT_P
        tracks = [
            self._tr('/A/VOUT_P', 10.0, layer='Top', y=30.0, x1=20.0, x2=60.0),
            self._tr('/A/VOUT_P', 10.0, layer='Bottom', y=30.0, x1=60.0, x2=100.0),
            self._tr('/B/VOUT_P', 10.0, layer='Top', y=60.0),
        ]
        vias = [
            {'net': '/B/VOUT_P', 'x_mm': 20.0 + i * 2.0, 'y_mm': 60.0, 'drill_mm': 0.5, 'diameter_mm': 1.0}
            for i in range(20)
        ]
        rep = self.rv.review_pcb(self._board(tracks, vias), fab_preset='jlcpcb-4l-2oz')
        via_f = [f for f in rep['findings'] if f['code'] == 'PCB_INSUFFICIENT_VIAS']
        self.assertEqual(len(via_f), 1, rep['findings'])
        self.assertEqual(via_f[0]['nets'], '/A/VOUT_P')
        self.assertIn('0 个过孔', via_f[0]['issue'])

        # 补上属于 /A/VOUT_P 自己的过孔（允许省略前导根斜杠及大小写差异）后通过
        vias_ok = vias + [
            {'net': 'a/vout_p', 'x_mm': 55.0 + i * 1.5, 'y_mm': 30.0, 'drill_mm': 0.5, 'diameter_mm': 1.0}
            for i in range(16)
        ]
        rep_ok = self.rv.review_pcb(self._board(tracks, vias_ok), fab_preset='jlcpcb-4l-2oz')
        self.assertEqual([f for f in rep_ok['findings'] if f['code'] == 'PCB_INSUFFICIENT_VIAS'], [])

    def test_root_slash_via_matches_plain_track_but_subsheet_never_borrows_root(self):
        # 顶层走线 VOUT_P 搭配 /VOUT_P 过孔正常匹配
        tracks_root = [
            self._tr('VOUT_P', 10.0, layer='Top', y=30.0, x1=20.0, x2=60.0),
            self._tr('VOUT_P', 10.0, layer='Bottom', y=30.0, x1=60.0, x2=100.0),
        ]
        vias_root = [
            {'net': '/VOUT_P', 'x_mm': 50.0 + i * 1.5, 'y_mm': 30.0, 'drill_mm': 0.5, 'diameter_mm': 1.0}
            for i in range(16)
        ]
        rep_root = self.rv.review_pcb(self._board(tracks_root, vias_root), fab_preset='jlcpcb-4l-2oz')
        self.assertEqual([f for f in rep_root['findings'] if f['code'] == 'PCB_INSUFFICIENT_VIAS'], [])

        # 子页 /Sub/VOUT_P（0 过孔）不得借用顶层 VOUT_P 的过孔
        tracks_sub = [
            self._tr('/Sub/VOUT_P', 10.0, layer='Top', y=60.0, x1=20.0, x2=60.0),
            self._tr('/Sub/VOUT_P', 10.0, layer='Bottom', y=60.0, x1=60.0, x2=100.0),
        ]
        rep_sub = self.rv.review_pcb(self._board(tracks_sub, vias_root), fab_preset='jlcpcb-4l-2oz')
        via_f = [f for f in rep_sub['findings'] if f['code'] == 'PCB_INSUFFICIENT_VIAS']
        self.assertEqual(len(via_f), 1, rep_sub['findings'])
        self.assertEqual(via_f[0]['nets'], '/Sub/VOUT_P')

    def test_unmatched_hint_matches_hierarchical_prefixed_nets(self):
        for net_name in ('/AC_L_EMI', '/Power/AC_L_EMI'):
            with self.subTest(net=net_name):
                rep = self.rv.review_pcb(self._board([self._tr(net_name, 12.0)]), fab_preset='jlcpcb-4l-2oz')
                hints = [f for f in rep['findings'] if f['code'] == 'PCB_HIGH_CURRENT_NET_UNMATCHED']
                self.assertEqual(len(hints), 1, rep['findings'])
                self.assertEqual(hints[0]['severity'], '提示')
                self.assertIn(net_name, hints[0]['issue'])
                self.assertTrue(rep['summary']['passed'])


class GeometrySafetyV273Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rv = _load(PCB, 'pcb_review')

    def test_track_inside_zone_location_points_to_track_center(self):
        rect = [[10, 10], [190, 10], [190, 110], [10, 110]]
        ir = {
            'meta': {'name': 'InsideLoc'},
            'board': {'width_mm': 200, 'height_mm': 120, 'copper_oz': 2.0, 'layers': 4},
            'components': [],
            'slots': [{'x1_mm': 100, 'y1_mm': 5, 'x2_mm': 100, 'y2_mm': 115, 'width_mm': 2.0}],
            'tracks': [
                {
                    'net': 'HV_BUS_P',
                    'layer': 'Top',
                    'x1_mm': 80,
                    'y1_mm': 50,
                    'x2_mm': 120,
                    'y2_mm': 50,
                    'width_mm': 1.0,
                }
            ],
            'vias': [],
            'copper_zones': [{'net': 'VOUT_P', 'layer': 'Bottom', 'polygons': [rect]}],
            'net_zones': {},
        }
        rep = self.rv.review_pcb(ir)
        iso = [f for f in rep['findings'] if f['code'] == 'PCB_ISOLATION_CLEARANCE_FAIL']
        self.assertEqual(len(iso), 1, rep['findings'])
        self.assertEqual(iso[0]['location'], [100.0, 50.0])

    def test_extreme_length_and_nan_tracks_acute_bucket_bounded(self):
        tracks = [
            # 畸形 1e7 mm 超长走线：不得卡死或 OOM
            {'net': 'SIG1', 'layer': 'Top', 'x1_mm': 0.0, 'y1_mm': 0.0, 'x2_mm': 1e7, 'y2_mm': 0.0, 'width_mm': 0.2},
            # 正常 30° 锐角对仍被检出
            {
                'net': 'SIG1',
                'layer': 'Top',
                'x1_mm': 20.0,
                'y1_mm': 20.0,
                'x2_mm': 40.0,
                'y2_mm': 20.0,
                'width_mm': 0.2,
            },
            {
                'net': 'SIG1',
                'layer': 'Top',
                'x1_mm': 20.0,
                'y1_mm': 20.0,
                'x2_mm': 37.32,
                'y2_mm': 30.0,
                'width_mm': 0.2,
            },
            # 非有限坐标不得抛异常
            {
                'net': 'SIG2',
                'layer': 'Top',
                'x1_mm': float('nan'),
                'y1_mm': 10.0,
                'x2_mm': 20.0,
                'y2_mm': 10.0,
                'width_mm': 0.2,
            },
            {
                'net': 'SIG2',
                'layer': 'Top',
                'x1_mm': 20.0,
                'y1_mm': 10.0,
                'x2_mm': 30.0,
                'y2_mm': 10.0,
                'width_mm': 0.2,
            },
        ]
        ir = {
            'meta': {'name': 'ExtremeAcute'},
            'board': {'width_mm': 100, 'height_mm': 100, 'copper_oz': 2.0},
            'components': [],
            'tracks': tracks,
            'vias': [],
            'slots': [],
            'net_zones': {},
        }
        start = time.perf_counter()
        rep = self.rv.review_pcb(ir)
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 2.0, f'畸形超长走线锐角检查耗时过长：{elapsed:.2f}s')
        acute = [f for f in rep['findings'] if f['code'] == 'PCB_ACUTE_ANGLE']
        self.assertEqual(len(acute), 1, rep['findings'])


class ZoneCaseInsensitiveV273Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.native_pcb = _load(PCB, 'native_pcb')
        cls.rv = _load(PCB, 'pcb_review')

    def test_merge_sch_net_zones_case_insensitive_pin_map_and_no_duplicate(self):
        plan = {
            'net_domains': {'HV_BUS_P': 'PFC_BUS', 'PFC_SW': 'PFC_BUS'},
            'sheets': [
                {
                    'pin_map': {
                        'Q1.1': 'hv_bus_p',
                        'Q1.2': 'pfc_sw',
                        'Q1.3': 'DRV_Q1_G',
                        'Q1.4': 'DRV_Q1_KS',
                    }
                }
            ],
        }
        # PCB 已有小写键 hv_bus_p: LV_CTRL，不得被覆盖，也不应重复插入大写 HV_BUS_P
        ir = {'net_zones': {'hv_bus_p': 'LV_CTRL'}}
        self.native_pcb.merge_sch_net_zones(ir, plan)
        nz = ir['net_zones']
        self.assertEqual(nz['hv_bus_p'], 'LV_CTRL')
        self.assertNotIn('HV_BUS_P', nz)
        self.assertEqual(nz.get('DRV_Q1_G'), 'PRI_HV')
        self.assertEqual(nz.get('DRV_Q1_KS'), 'PRI_HV')

    def test_review_pcb_matches_lowercase_net_zones_entries(self):
        ir = {
            'meta': {'name': 'LowercaseZones'},
            'board': {'width_mm': 120, 'height_mm': 80, 'copper_oz': 2.0, 'layers': 4},
            'components': [],
            'slots': [{'x1_mm': 60, 'y1_mm': 5, 'x2_mm': 60, 'y2_mm': 75, 'width_mm': 2.0}],
            'tracks': [
                {
                    'net': 'MY_PRI_NET',
                    'layer': 'Top',
                    'x1_mm': 20,
                    'y1_mm': 40,
                    'x2_mm': 55,
                    'y2_mm': 40,
                    'width_mm': 1.0,
                },
                {
                    'net': 'MY_SEC_NET',
                    'layer': 'Top',
                    'x1_mm': 58,
                    'y1_mm': 40,
                    'x2_mm': 95,
                    'y2_mm': 40,
                    'width_mm': 1.0,
                },
            ],
            'vias': [],
            'net_zones': {'my_pri_net': 'PRI_HV', 'my_sec_net': 'SEC_HV'},
        }
        rep = self.rv.review_pcb(ir)
        iso = [f for f in rep['findings'] if f['code'] == 'PCB_ISOLATION_CLEARANCE_FAIL']
        self.assertEqual(len(iso), 1, rep['findings'])


class ParseSiTightPrefixV273Tests(unittest.TestCase):
    def test_tight_ac_dc_prefix_in_all_three_copies(self):
        positives = [
            ('AC220V', 220.0),
            ('DC750V', 750.0),
            ('AC/DC100V', 100.0),
            ('ac230v', 230.0),
            ('DC-48V', -48.0),
            ('AC.5V', 0.5),
            ('AC 220V', 220.0),
            ('AC/DC 100V', 100.0),
        ]
        negatives = ['ACTIVE', 'DCDC', 'AC_L', 'AC', 'DC', 'DC_BUS']
        for folder in (AD, PCB, PSIM):
            ps = _load(folder, 'params_sync')
            for raw, want in positives:
                with self.subTest(skill=folder.parent.name, raw=raw):
                    self.assertAlmostEqual(ps.parse_si(raw), want, places=9)
            for raw in negatives:
                with self.subTest(skill=folder.parent.name, raw=raw):
                    self.assertIsNone(ps.parse_si(raw))


if __name__ == '__main__':
    unittest.main()
