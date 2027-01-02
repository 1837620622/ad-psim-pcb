"""v2.7.1 深审修复回归测试：隔离间距剪枝 / 锐角网格索引 / 渲染像素上限 / 网名别名与域表回填 /
NPTH 椭圆槽角度 / merge_reports / 覆铜板边距 / 安装器回滚 / params_sync 边界。"""

import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
PCB = ROOT / 'skills/ad-pcb/scripts'
PSIM = ROOT / 'skills/psim-simulation/scripts'
GOOD_AD = ROOT / 'skills/ad-schematic/assets/charger-7kw/good-plan.json'
GOOD_PCB = ROOT / 'skills/ad-pcb/assets/charger-7kw/pcb-good.json'
FAULTY_PCB = ROOT / 'skills/ad-pcb/assets/charger-7kw/pcb-faulty.json'
KICAD_PCB = ROOT / 'skills/ad-pcb/assets/charger-7kw/charger-7kw-sample.kicad_pcb'
HAS_PIL = importlib.util.find_spec('PIL') is not None


def _load(folder, mod_name):
    sp = str(folder)
    inserted = False
    if sp not in sys.path:
        sys.path.insert(0, sp)
        inserted = True
    try:
        spec = importlib.util.spec_from_file_location(
            f'_v271_{folder.parent.name}_{mod_name}', folder / f'{mod_name}.py'
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if inserted and sp in sys.path:
            sys.path.remove(sp)


def _codes(report):
    return [f['code'] for f in report['findings']]


def _poly(cx, cy, rad, n):
    return [
        [round(cx + rad * math.cos(2 * math.pi * i / n), 3), round(cy + rad * math.sin(2 * math.pi * i / n), 3)]
        for i in range(n)
    ]


class PcbReviewV271Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rv = _load(PCB, 'pcb_review')
        cls.kpi = _load(PCB, 'kicad_pcb_ingest')
        cls.native_pcb = _load(PCB, 'native_pcb')

    def test_isolation_spacing_pruning_benchmark_and_verdicts(self):
        tracks = []
        for i in range(60):
            y = 5 + i * 2.0
            tracks.append(
                {'net': 'DGND', 'layer': 'Top', 'x1_mm': 5, 'y1_mm': y, 'x2_mm': 140, 'y2_mm': y, 'width_mm': 0.3}
            )
        for i in range(60):
            y = 5 + i * 2.0
            tracks.append(
                {'net': 'VOUT_P', 'layer': 'Top', 'x1_mm': 150, 'y1_mm': y, 'x2_mm': 235, 'y2_mm': y, 'width_mm': 1.0}
            )
        for i in range(3000):
            x = 5 + (i % 150) * 1.5
            y = 130 - (i // 150) * 0.3
            tracks.append({'net': 'VCC_5V', 'layer': 'Top', 'x1_mm': x, 'y1_mm': y, 'x2_mm': x + 0.5, 'y2_mm': y + 0.5})
        ir = {
            'meta': {'name': 'Bench'},
            'board': {'width_mm': 240, 'height_mm': 140, 'copper_oz': 2.0, 'layers': 4},
            'components': [],
            'tracks': tracks,
            'vias': [],
            'slots': [{'x1_mm': 120, 'y1_mm': 2, 'x2_mm': 120, 'y2_mm': 138, 'width_mm': 2.5}],
            'copper_zones': [
                {'net': 'HV_BUS_P', 'layer': 'Top', 'polygons': [_poly(60, 70, 25, 800)]},
                {'net': 'VOUT_N', 'layer': 'Top', 'polygons': [_poly(190, 70, 25, 800)]},
            ],
            'net_zones': {
                'HV_BUS_P': 'PRI_HV',
                'VOUT_P': 'SEC_HV',
                'VOUT_N': 'SEC_HV',
                'DGND': 'LV_CTRL',
                'VCC_5V': 'LV_CTRL',
            },
        }
        start = time.perf_counter()
        rep = self.rv.review_pcb(ir, fab_preset='jlcpcb-4l-2oz')
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 5.0, f'隔离间距剪枝后 800 顶点覆铜板仍耗时 {elapsed:.2f}s')
        self.assertEqual(rep['summary']['tracks'], 3120)
        # 槽在 x=120 未隔开覆铜与走线，仍应报隔离间距必改
        self.assertIn('PCB_ISOLATION_CLEARANCE_FAIL', _codes(rep))

    def test_track_deep_inside_zone_far_from_boundary_still_reports_zero(self):
        rect = [[10, 10], [190, 10], [190, 110], [10, 110]]
        ir = {
            'meta': {'name': 'Inside'},
            'board': {'width_mm': 200, 'height_mm': 120, 'copper_oz': 2.0, 'layers': 4},
            'components': [],
            'slots': [{'x1_mm': 100, 'y1_mm': 5, 'x2_mm': 100, 'y2_mm': 115, 'width_mm': 2.0}],
            # 走线在 180×100 覆铜中部，离任何覆铜边都 > 30mm（bbox 剪枝不得漏报）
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
        self.assertIn('边缘距仅 0.00mm', iso[0]['issue'])
        self.assertFalse(rep['summary']['passed'])

    def test_valid_isolation_slot_still_reduces_required_spacing(self):
        def board(slots):
            return {
                'meta': {'name': 'Slot'},
                'board': {'width_mm': 240, 'height_mm': 140, 'copper_oz': 2.0, 'layers': 4},
                'components': [],
                'tracks': [
                    {
                        'net': 'HV_BUS_P',
                        'layer': 'Top',
                        'x1_mm': 20,
                        'y1_mm': 81.5,
                        'x2_mm': 200,
                        'y2_mm': 81.5,
                        'width_mm': 8.0,
                    },
                    {
                        'net': 'VOUT_P',
                        'layer': 'Top',
                        'x1_mm': 20,
                        'y1_mm': 66.5,
                        'x2_mm': 200,
                        'y2_mm': 66.5,
                        'width_mm': 8.0,
                    },
                ],
                'vias': [],
                'slots': slots,
                'zones': [],
            }

        no_slot = self.rv.review_pcb(board([]))
        iso = [f['issue'] for f in no_slot['findings'] if f['code'] == 'PCB_ISOLATION_CLEARANCE_FAIL']
        self.assertTrue(any('边缘距仅 7.00mm' in s and '爬电距离' in s and '15.00mm' in s for s in iso), iso)
        valid = self.rv.review_pcb(board([{'x1_mm': 2, 'y1_mm': 74, 'x2_mm': 218, 'y2_mm': 74, 'width_mm': 2.0}]))
        iso_v = [f['issue'] for f in valid['findings'] if f['code'] == 'PCB_ISOLATION_CLEARANCE_FAIL']
        self.assertTrue(any('边缘距仅 7.00mm' in s and '电气间隙' in s and '8.00mm' in s for s in iso_v), iso_v)
        short = self.rv.review_pcb(board([{'x1_mm': 18, 'y1_mm': 74, 'x2_mm': 202, 'y2_mm': 74, 'width_mm': 2.0}]))
        iso_s = [f['issue'] for f in short['findings'] if f['code'] == 'PCB_ISOLATION_CLEARANCE_FAIL']
        self.assertTrue(any('爬电距离' in s for s in iso_s), iso_s)

    def test_existing_7kw_samples_unchanged(self):
        good = json.loads(GOOD_PCB.read_text(encoding='utf-8'))
        faulty = json.loads(FAULTY_PCB.read_text(encoding='utf-8'))
        rep_good = self.rv.review_pcb(good, fab_preset='jlcpcb-4l-2oz')
        self.assertEqual(rep_good['summary']['must_fix'], 0, rep_good['findings'])
        self.assertNotIn('PCB_TRACE_TOO_NARROW', _codes(rep_good))
        rep_bad = self.rv.review_pcb(faulty, fab_preset='jlcpcb-4l-2oz')
        self.assertFalse(rep_bad['summary']['passed'])
        self.assertGreaterEqual(rep_bad['summary']['must_fix'], 15, rep_bad['findings'])

    def test_high_current_net_alias_and_unmatched_hint(self):
        def board(width):
            return {
                'meta': {'name': 'Alias'},
                'board': {'width_mm': 240, 'height_mm': 100, 'copper_oz': 2.0, 'layers': 4},
                'components': [],
                'tracks': [
                    {
                        'net': 'AC_L_IN',
                        'layer': 'Top',
                        'x1_mm': 20,
                        'y1_mm': 50,
                        'x2_mm': 100,
                        'y2_mm': 50,
                        'width_mm': width,
                    }
                ],
                'vias': [],
                'slots': [],
                'zones': [],
            }

        rep12 = self.rv.review_pcb(board(12.0), fab_preset='jlcpcb-4l-2oz')
        self.assertNotIn('PCB_TRACE_TOO_NARROW', _codes(rep12))
        self.assertTrue(rep12['summary']['passed'])
        rep8 = self.rv.review_pcb(board(8.0), fab_preset='jlcpcb-4l-2oz')
        narrow = [f for f in rep8['findings'] if f['code'] == 'PCB_TRACE_TOO_NARROW']
        self.assertEqual(len(narrow), 1, rep8['findings'])
        self.assertIn('AC_L_IN', narrow[0]['issue'])
        # 配置里高流键 AC_L 但别名表被清空：板上只有 AC_L_IN → 发一条提示，不改变 passed
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / 'cfg.json'
            cfg.write_text(
                json.dumps({'high_current_nets': {'AC_L': 32.0}, 'high_current_net_aliases': {'AC_L': []}}),
                encoding='utf-8',
            )
            rep_hint = self.rv.review_pcb(board(12.0), config_path=cfg, fab_preset='jlcpcb-4l-2oz')
            hints = [f for f in rep_hint['findings'] if f['code'] == 'PCB_HIGH_CURRENT_NET_UNMATCHED']
            self.assertEqual(len(hints), 1, rep_hint['findings'])
            self.assertEqual(hints[0]['severity'], '提示')
            self.assertIn('AC_L_IN', hints[0]['issue'])
            self.assertTrue(rep_hint['summary']['passed'])

    def test_sch_net_zone_backfill_mapping_priority_and_7kw(self):
        plan = {
            'net_domains': {
                'N_AC': 'AC_IN',
                'N_PFC': 'PFC_BUS',
                'N_SEC': 'SEC_OUT',
                'N_LV': 'LV_CTRL',
                'N_PE': 'PE',
                'ISO_OVERRIDE': 'LV_CTRL',
            },
            'net_isolation': {'ISO_OVERRIDE': 'SEC_HV'},
            'sheets': [{'net_domains': {'SHEET_NET': 'PFC_BUS'}}],
        }
        ir = {'net_zones': {'N_PFC': 'LV_CTRL'}}
        self.native_pcb.merge_sch_net_zones(ir, plan)
        nz = ir['net_zones']
        self.assertEqual(nz['N_AC'], 'AC_IN')
        self.assertEqual(nz['N_PFC'], 'LV_CTRL', 'PCB 已有 net_zones 键优先，不得覆盖')
        self.assertEqual(nz['N_SEC'], 'SEC_HV')
        self.assertEqual(nz['N_LV'], 'LV_CTRL')
        self.assertEqual(nz['N_PE'], 'PE')
        self.assertEqual(nz['ISO_OVERRIDE'], 'SEC_HV', 'net_isolation 覆盖 net_domains')
        self.assertEqual(nz['SHEET_NET'], 'PRI_HV', 'sheets[].net_domains 也要回填')
        # good-plan.json + KiCad 样例：回填后 DRV_Q1_G 归 PRI_HV，VCC_5V_ISO 按 net_isolation 归 PRI_HV
        board = self.kpi.ingest_kicad_pcb(KICAD_PCB)
        good_plan = json.loads(GOOD_AD.read_text(encoding='utf-8'))
        self.native_pcb.merge_sch_net_zones(board, good_plan)
        zones = board['net_zones']
        self.assertEqual(self.rv._zone_of_net('DRV_Q1_G', zones), 'PRI_HV')
        self.assertEqual(self.rv._zone_of_net('DRV_Q1_KS', zones), 'PRI_HV')
        self.assertEqual(self.rv._zone_of_net('VCC_5V_ISO', zones), 'PRI_HV')
        self.assertEqual(self.rv._zone_of_net('HV_BUS_P', zones), 'PRI_HV')
        self.assertEqual(self.rv._zone_of_net('VOUT_P', zones), 'SEC_HV')
        self.assertEqual(self.rv._zone_of_net('AC_L_IN', zones), 'AC_IN')
        rep_board = self.rv.review_pcb(board, fab_preset='jlcpcb-4l-2oz')
        self.assertEqual(rep_board['summary']['must_fix'], 0, rep_board['findings'])
        # pcb-good.json 补 VCC_5V_ISO 且与原理图一致
        good_pcb = json.loads(GOOD_PCB.read_text(encoding='utf-8'))
        self.assertEqual(good_pcb['net_zones']['VCC_5V_ISO'], 'PRI_HV')
        rep_good = self.rv.review_pcb(good_pcb, fab_preset='jlcpcb-4l-2oz')
        self.assertEqual(rep_good['summary']['must_fix'], 0, rep_good['findings'])
        self.assertEqual(rep_good['summary']['total'], 7)


class AcuteAngleV271Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rv = _load(PCB, 'pcb_review')

    def _acute(self, tracks):
        ir = {
            'meta': {'name': 'Acute'},
            'board': {'width_mm': 100, 'height_mm': 100, 'copper_oz': 2.0},
            'components': [],
            'tracks': tracks,
            'vias': [],
            'slots': [],
            'net_zones': {},
        }
        return [f for f in self.rv.review_pcb(ir)['findings'] if f['code'] == 'PCB_ACUTE_ANGLE']

    def test_4000_segment_single_net_under_two_seconds(self):
        tracks = []
        x, y = 5.0, 50.0
        for i in range(4000):
            nx, ny = x + 0.4, y + (0.4 if i % 2 else -0.4)
            tracks.append(
                {
                    'net': 'DGND',
                    'layer': 'Top',
                    'x1_mm': round(x, 3),
                    'y1_mm': round(y, 3),
                    'x2_mm': round(nx, 3),
                    'y2_mm': round(ny, 3),
                    'width_mm': 0.2,
                }
            )
            x, y = nx, ny
        ir = {
            'meta': {'name': 'Bench'},
            'board': {'width_mm': 300, 'height_mm': 100, 'copper_oz': 2.0},
            'components': [],
            'tracks': tracks,
            'vias': [],
            'slots': [],
            'net_zones': {},
        }
        start = time.perf_counter()
        rep = self.rv.review_pcb(ir)
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 2.0, f'4000 段单网锐角检查耗时 {elapsed:.2f}s')
        self.assertEqual(rep['summary']['tracks'], 4000)

    def test_shared_endpoint_t_branch_and_straight_angles(self):
        a = (50.0, 50.0)
        b = (60.0, 50.0)
        up30 = (round(50 + 10 * math.cos(math.radians(30)), 4), round(50 + 10 * math.sin(math.radians(30)), 4))

        def seg(p, q, **kw):
            return {
                'net': 'N1',
                'layer': 'Top',
                'x1_mm': p[0],
                'y1_mm': p[1],
                'x2_mm': q[0],
                'y2_mm': q[1],
                'width_mm': 0.2,
                **kw,
            }

        self.assertEqual(len(self._acute([seg(a, b), seg(a, up30)])), 1, '共享端点 30° 应报')
        self.assertEqual(len(self._acute([seg(a, b), seg(a, (50.0, 60.0))])), 0, '共享端点 90° 不应报')
        # T 型：第二段端点落在第一段中部，夹角 30°
        self.assertEqual(len(self._acute([seg((40.0, 50.0), (60.0, 50.0)), seg(a, up30)])), 1, 'T 型分支 30° 应报')
        # 两段不相接，不报
        self.assertEqual(len(self._acute([seg((10.0, 10.0), (20.0, 10.0)), seg((30.0, 30.0), up30)])), 0)
        # 圆弧离散段（均标 from_arc）即使共端点也跳过
        self.assertEqual(len(self._acute([seg(a, b, from_arc=True), seg(a, up30, from_arc=True)])), 0)


class RenderPixelLimitV271Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.canvas = _load(AD, 'canvas')
        cls.pcb_render = _load(PCB, 'pcb_render')

    @unittest.skipUnless(HAS_PIL, '需要 Pillow')
    def test_raster_supersample_fallback_and_final_size_limits(self):
        # A4 横版 4K 仍保持 2× 超采样（缓冲 7680×5076=39M < 64M）
        ctx = self.canvas.Raster(1150, 760, 3840 / 1150, 0, '#ffffff')
        self.assertEqual(ctx.final, (3840, 2538))
        self.assertEqual(ctx.size, (7680, 5076))
        del ctx
        # A4 竖版 4K：最终 3840×5811；2× 缓冲会超 64M，自动降为 ss=1
        ctx = self.canvas.Raster(760, 1150, 3840 / 760, 0, '#ffffff')
        self.assertEqual(ctx.final, (3840, 5811))
        self.assertEqual(ctx.size, (3840, 5811))
        del ctx
        # A3 默认 scale=4.0：6200×4440，ss=1 正常出图
        ctx = self.canvas.Raster(1550, 1110, 4.0, 0, '#ffffff')
        self.assertEqual(ctx.final, (6200, 4440))
        self.assertEqual(ctx.size, (6200, 4440))
        del ctx
        # 700×3000×4K：最终 3840×16458 超单边上限，必须报错
        with self.assertRaises(ValueError):
            self.canvas.Raster(700, 3000, 3840 / 700, 0, '#ffffff')

    def test_resvg_and_pcb_render_pixel_guards(self):
        with self.assertRaises(ValueError):
            self.canvas.Resvg(700, 3000, 3840 / 700, 0)
        ctx = self.canvas.Resvg(760, 1150, 3840 / 760, 0)
        self.assertEqual(ctx.size, (3840, 5811))
        board = {
            'meta': {'name': 'Tall'},
            'board': {'width_mm': 40, 'height_mm': 900, 'copper_oz': 2.0, 'layers': 4},
            'components': [],
            'tracks': [],
            'vias': [],
            'slots': [],
            'zones': [],
        }
        if HAS_PIL:
            # 无 Pillow 时 render_pcb_png 直接回退 SVG，不做像素上限校验
            with tempfile.TemporaryDirectory() as td, self.assertRaises(ValueError):
                self.pcb_render.render_pcb_png(board, Path(td) / 'tall.png', fourk=True)
            ok_board = {
                'meta': {'name': 'Normal'},
                'board': {'width_mm': 240, 'height_mm': 140, 'copper_oz': 2.0, 'layers': 4},
                'components': [],
                'tracks': [],
                'vias': [],
                'slots': [],
                'zones': [],
            }
            with tempfile.TemporaryDirectory() as td:
                res = self.pcb_render.render_pcb_png(ok_board, Path(td) / 'ok.png', fourk=True)
                self.assertEqual(res['pixel_size'], [3840, 2732])
        # 死代码 _fourk_scene 已删除，只保留 _rescale_scene 路径
        self.assertFalse(hasattr(self.pcb_render, '_fourk_scene'))


class NpthSlotV271Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kpi = _load(PCB, 'kicad_pcb_ingest')

    HEADER = (
        '(kicad_pcb (version 20240108) (generator "pcbnew")\n'
        ' (layers (0 "F.Cu") (2 "B.Cu") (4 "Edge.Cuts"))\n (net 0 "")\n'
        ' (gr_rect (start 0 0) (end 100 80) (layer "Edge.Cuts") (width 0.1))\n'
    )

    def _make(self, frot, prot, drill):
        return (
            self.HEADER
            + f' (footprint "Test:Slot" (layer "F.Cu") (at 50 40 {frot})\n'
            + '  (fp_text reference "J1" (at 0 0) (layer "F.SilkS"))\n'
            + f'  (pad "" np_thru_hole oval (at 10 5 {prot}) (size 3 8) (drill oval {drill[0]} {drill[1]})'
            + ' (layers "*.Cu" "*.Mask"))\n )\n)\n'
        )

    def test_npth_oval_slot_rotation_matrix_matches_hand_calc(self):
        cases = [
            (0, 0, (8, 3)),
            (0, 30, (8, 3)),
            (30, 30, (8, 3)),
            (45, 45, (8, 3)),
            (90, 90, (8, 3)),
            (180, 180, (8, 3)),
            (30, 30, (3, 8)),
            (45, 45, (3, 8)),
            (90, 90, (3, 8)),
            (180, 180, (3, 8)),
            (270, 270, (8, 3)),
            (-90, 270, (8, 3)),
        ]
        for frot, prot, drill in cases:
            with self.subTest(frot=frot, prot=prot, drill=drill), tempfile.TemporaryDirectory() as td:
                path = Path(td) / 'slot.kicad_pcb'
                path.write_text(self._make(frot, prot, drill), encoding='utf-8')
                ir = self.kpi.ingest_kicad_pcb(path)
                self.assertEqual(len(ir['slots']), 1, ir['slots'])
                # 手算：焊盘中心 = 封装原点 + R(-frot)·局部(10,5)（KiCad y 向下）；转本技能 y 向上坐标
                j = math.radians(-frot)
                wx = 50 + 10 * math.cos(j) - 5 * math.sin(j)
                wy = 40 + 10 * math.sin(j) + 5 * math.cos(j)
                cx, cy = wx, 80 - wy
                # pad at 角度 prot 为板坐标绝对角；长轴沿焊盘 X（dw>=dh）或 Y（+90°）
                vis = math.radians(prot + (0.0 if drill[0] >= drill[1] else 90.0))
                half = max(drill) / 2.0
                dx, dy = math.cos(vis) * half, math.sin(vis) * half
                expect = sorted([(round(cx - dx, 3), round(cy - dy, 3)), (round(cx + dx, 3), round(cy + dy, 3))])
                slot = ir['slots'][0]
                got = sorted([(slot['x1_mm'], slot['y1_mm']), (slot['x2_mm'], slot['y2_mm'])])
                for g, e in zip(got, expect):
                    self.assertAlmostEqual(g[0], e[0], delta=0.01, msg=f'{got} vs {expect}')
                    self.assertAlmostEqual(g[1], e[1], delta=0.01, msg=f'{got} vs {expect}')
                self.assertAlmostEqual(slot['width_mm'], min(drill), delta=0.01)


class FontSupportV271Tests(unittest.TestCase):
    def test_merge_reports_checked_three_cases(self):
        fs = _load(PCB, 'font_support')
        self.assertIsNone(fs.merge_reports([]))
        self.assertIsNone(fs.merge_reports([None, {}]))
        all_true = fs.merge_reports(
            [
                {'checked': True, 'missing_chars': [], 'font_source': 'bundled', 'bundled_font': 'x.otf'},
                {'checked': True, 'missing_chars': ['a'], 'font_source': 'system', 'bundled_font': None},
            ]
        )
        self.assertTrue(all_true['checked'])
        self.assertEqual(all_true['missing_chars'], ['a'])
        one_false = fs.merge_reports([{'checked': True}, {'checked': False}])
        self.assertFalse(one_false['checked'])
        missing_field = fs.merge_reports([{'checked': True}, {'missing_chars': []}])
        self.assertFalse(missing_field['checked'])


class CopperZoneEdgeV271Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rv = _load(PCB, 'pcb_review')

    def _ir(self, zones, key='zones'):
        return {
            'meta': {'name': 'Edge'},
            'board': {'width_mm': 100, 'height_mm': 80, 'copper_oz': 2.0, 'layers': 4},
            'components': [],
            'tracks': [],
            'vias': [],
            'slots': [],
            'net_zones': {'HV_BUS_P': 'PRI_HV'},
            key: zones,
        }

    def test_concave_l_zone_and_multi_island_zone_edge_distance(self):
        # L 形凹形覆铜（无 bbox_mm）：左臂尖端 x=1.5 距板边 1.5mm < HV 2.0mm，必须报出最近顶点
        lpoly = [[1.5, 10], [60, 10], [60, 78], [50, 78], [50, 20], [1.5, 20]]
        rep = self.rv.review_pcb(self._ir([{'net': 'HV_BUS_P', 'layer': 'Top', 'polygons': [lpoly]}]))
        edge = [f for f in rep['findings'] if f['code'] == 'PCB_COPPER_TO_EDGE']
        self.assertEqual(len(edge), 1, rep['findings'])
        self.assertIn('1.50mm', edge[0]['issue'])
        self.assertEqual(edge[0]['location'], [1.5, 10.0])
        # 多岛覆铜（无 bbox_mm，放在 copper_zones）：近边小岛 y=78.5 距上边 1.5mm 必须报，且 loc 为该岛顶点
        islands = [[[40, 40], [60, 40], [60, 60], [40, 60]], [[30, 77.5], [80, 77.5], [80, 78.5], [30, 78.5]]]
        rep2 = self.rv.review_pcb(
            self._ir([{'net': 'HV_BUS_P', 'layer': 'Top', 'polygons': islands}], key='copper_zones')
        )
        edge2 = [f for f in rep2['findings'] if f['code'] == 'PCB_COPPER_TO_EDGE']
        self.assertEqual(len(edge2), 1, rep2['findings'])
        self.assertIn('1.50mm', edge2[0]['issue'])
        self.assertEqual(edge2[0]['location'], [80.0, 78.5])
        # 整块内缩覆铜（距边 5mm >= 2mm）不报
        inset = [[5, 5], [95, 5], [95, 75], [5, 75]]
        rep3 = self.rv.review_pcb(self._ir([{'net': 'HV_BUS_P', 'layer': 'Top', 'polygons': [inset]}]))
        self.assertEqual([f for f in rep3['findings'] if f['code'] == 'PCB_COPPER_TO_EDGE'], [])


class InstallerRollbackV271Tests(unittest.TestCase):
    def test_copy_install_rollback_keeps_old_directory(self):
        inst = _load(ROOT / 'scripts', 'install_skills')
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'root'
            (root / 'skills').mkdir(parents=True)
            for name in inst.SKILLS:
                d = root / 'skills' / name
                d.mkdir(parents=True)
                (d / 'SKILL.md').write_text(f'v1 {name}\n', encoding='utf-8')
            base = Path(td) / 'base'
            orig_root, orig_replace = inst.ROOT, os.replace
            inst.ROOT = root
            try:
                first = inst.install(base, 'copy')
                self.assertTrue(all(r['passed'] for r in first), first)
                target = base / 'ad-pcb'
                self.assertEqual((target / 'SKILL.md').read_text(encoding='utf-8'), 'v1 ad-pcb\n')
                for name in inst.SKILLS:
                    (root / 'skills' / name / 'SKILL.md').write_text(f'v2 {name}\n', encoding='utf-8')

                def fail_staging_replace(src, dst):
                    if Path(src).name.startswith('.ad-pcb.tmp-') and Path(dst).name == 'ad-pcb':
                        raise OSError('simulated sharing violation')
                    return orig_replace(src, dst)

                os.replace = fail_staging_replace
                try:
                    recs = inst.install(base, 'copy')
                finally:
                    os.replace = orig_replace
                pcb_rec = next(r for r in recs if Path(r['entry']).name == 'ad-pcb')
                self.assertFalse(pcb_rec['passed'])
                self.assertIn('simulated sharing violation', pcb_rec['error'])
                # 旧目录完整恢复（含旧内容），staging/backup 不残留
                self.assertTrue(target.is_dir())
                self.assertEqual((target / 'SKILL.md').read_text(encoding='utf-8'), 'v1 ad-pcb\n')
                self.assertEqual(sorted(p.name for p in base.iterdir()), ['ad-pcb', 'ad-schematic', 'psim-simulation'])

                # 备份改名本身也失败时，旧目录同样不动
                def fail_any_replace(src, dst):
                    raise OSError('always fail')

                os.replace = fail_any_replace
                try:
                    recs2 = inst.install(base, 'copy')
                finally:
                    os.replace = orig_replace
                self.assertFalse(any(r['passed'] for r in recs2))
                self.assertEqual((target / 'SKILL.md').read_text(encoding='utf-8'), 'v1 ad-pcb\n')
                self.assertEqual(sorted(p.name for p in base.iterdir()), ['ad-pcb', 'ad-schematic', 'psim-simulation'])

                # 修复后重新安装成功，旧备份与临时目录都被清理
                recs3 = inst.install(base, 'copy')
                self.assertTrue(all(r['passed'] for r in recs3), recs3)
                self.assertEqual((target / 'SKILL.md').read_text(encoding='utf-8'), 'v2 ad-pcb\n')
                self.assertEqual(sorted(p.name for p in base.iterdir()), ['ad-pcb', 'ad-schematic', 'psim-simulation'])
            finally:
                inst.ROOT = orig_root
                os.replace = orig_replace


class ParamsSyncV271Tests(unittest.TestCase):
    def test_parse_si_edges_and_null_params(self):
        ps = _load(AD, 'params_sync')
        self.assertEqual(ps.parse_si('AC/DC 100V'), 100.0)
        self.assertEqual(ps.parse_si('AC 230V'), 230.0)
        self.assertEqual(ps.parse_si('DC 24V'), 24.0)
        self.assertIsNone(ps.parse_si(float('nan')))
        self.assertIsNone(ps.parse_si(float('inf')))
        # 既有解析不回退
        self.assertAlmostEqual(ps.parse_si('470μF/450V'), 470e-6)
        self.assertAlmostEqual(ps.parse_si('4k7'), 4700.0)
        self.assertAlmostEqual(ps.parse_si('100 kVdc'), 100_000.0)
        # params 为 None 时 compare_params_with_design 不得崩
        params_doc = {
            'params': {'C_bus_total': 1880e-6, 'n_turn': 1.25},
            'spec': {'binding': {'C_bus_unit': ['C_BUS1', 'C_BUS2'], 'L_m': ['T1']}},
        }
        comps = [
            {'ref': 'C_BUS1', 'value': '', 'params': None, 'sheet': 'PFC'},
            {'ref': 'C_BUS2', 'value': '470uF', 'params': None, 'sheet': 'PFC'},
            {'ref': 'T1', 'value': 'n=2.0', 'params': None, 'sheet': 'CLLC'},
        ]
        mismatches = ps.compare_params_with_design(params_doc, comps)
        params = {m['param'] for m in mismatches}
        self.assertIn('C_bus_total', params)
        self.assertIn('n_turn', params)
        # 三份共享脚本逐字节一致
        names = ('canvas.py', 'font_support.py', 'params_sync.py')
        for name in names:
            base = (AD / name).read_bytes()
            self.assertEqual(base, (PCB / name).read_bytes(), name)
            self.assertEqual(base, (PSIM / name).read_bytes(), name)


if __name__ == '__main__':
    unittest.main()
