"""v2.3.0 第三轮审计修复回归测试（PCB 安全几何 / 字体与工程图 / 原理图与 PSIM 逻辑）。"""

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
PCB = ROOT / 'skills/ad-pcb/scripts'
PSIM = ROOT / 'skills/psim-simulation/scripts'
GOOD_7KW = ROOT / 'skills/ad-schematic/assets/charger-7kw/good-plan.json'
PCB_GOOD = ROOT / 'skills/ad-pcb/assets/charger-7kw/pcb-good.json'
RC_PLAN = ROOT / 'skills/ad-schematic/assets/rc-filter-plan.json'
KICAD_SCH = ROOT / 'skills/ad-schematic/assets/charger-7kw/charger-7kw-sample.kicad_sch'

for p in (str(AD), str(PCB)):
    if p not in sys.path:
        sys.path.insert(0, p)

import canvas  # noqa: E402
import check_layout  # noqa: E402
import kicad_ingest  # noqa: E402
import native_ad  # noqa: E402
import params_sync  # noqa: E402
import pcb_calc  # noqa: E402
import pcb_ingest  # noqa: E402
import pcb_render  # noqa: E402
import pcb_review  # noqa: E402
import plan_tools  # noqa: E402
import render  # noqa: E402
import review_engine  # noqa: E402
import review_report  # noqa: E402


def _load_psim_mod(name):
    added = False
    if str(PSIM) not in sys.path:
        sys.path.insert(0, str(PSIM))
        added = True
    try:
        spec = importlib.util.spec_from_file_location(f'psim_v230_{name}', PSIM / f'{name}.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if added and str(PSIM) in sys.path:
            sys.path.remove(str(PSIM))


psim_review = _load_psim_mod('psim_review')
psim_sweep = _load_psim_mod('sweep')


def _pcb_ir(tracks, vias=None, slots=None, comps=None):
    return {
        'name': 'r3-test',
        'board': {'width_mm': 280, 'height_mm': 160, 'layers': 4, 'copper_oz': 2.0},
        'slots': slots or [],
        'components': comps or [],
        'tracks': tracks,
        'vias': vias or [],
        'net_zones': {},
        'zones': [],
    }


def _codes(report):
    return [f['code'] for f in report['findings']]


class PcbSafetyGeometryTests(unittest.TestCase):
    def test_r1_h1_crossing_tracks_are_detected(self):
        self.assertEqual(pcb_review._seg_dist((0, 0), (10, 10), (0, 10), (10, 0)), 0.0)
        ir = _pcb_ir(
            [
                {
                    'net': 'HV_BUS_P',
                    'layer': 'Top',
                    'x1_mm': 20,
                    'y1_mm': 80,
                    'x2_mm': 200,
                    'y2_mm': 80,
                    'width_mm': 8.0,
                },
                {
                    'net': 'VOUT_P',
                    'layer': 'Top',
                    'x1_mm': 110,
                    'y1_mm': 20,
                    'x2_mm': 110,
                    'y2_mm': 140,
                    'width_mm': 8.0,
                },
            ],
            slots=[{'x1_mm': 184.0, 'y1_mm': 14.0, 'x2_mm': 184.0, 'y2_mm': 138.0, 'width_mm': 2.5}],
        )
        rep = pcb_review.review_pcb(ir)
        self.assertIn('PCB_ISOLATION_CLEARANCE_FAIL', _codes(rep))
        self.assertFalse(rep['summary']['passed'])

    def test_r1_h3_slot_must_really_separate(self):
        tracks = [
            {'net': 'HV_BUS_P', 'layer': 'Top', 'x1_mm': 20, 'y1_mm': 84, 'x2_mm': 200, 'y2_mm': 84, 'width_mm': 8.0},
            {'net': 'VOUT_P', 'layer': 'Top', 'x1_mm': 20, 'y1_mm': 64, 'x2_mm': 200, 'y2_mm': 64, 'width_mm': 8.0},
        ]
        # 2x2mm 小槽：不构成横跨隔离带的屏蔽
        tiny = pcb_review.review_pcb(
            _pcb_ir(tracks, slots=[{'x1_mm': 110, 'y1_mm': 73, 'x2_mm': 110, 'y2_mm': 75, 'width_mm': 2.0}])
        )
        self.assertIn('PCB_ISOLATION_CLEARANCE_FAIL', _codes(tiny))
        self.assertTrue(any('爬电距离' in f['issue'] for f in tiny['findings']))
        # 与走线平行（纵向贯穿走线本身）的槽也不是有效隔槽
        parallel = pcb_review.review_pcb(
            _pcb_ir(tracks, slots=[{'x1_mm': 110, 'y1_mm': 50, 'x2_mm': 110, 'y2_mm': 100, 'width_mm': 2.0}])
        )
        self.assertIn('PCB_ISOLATION_CLEARANCE_FAIL', _codes(parallel))
        # 仅伸出走线端点 2mm 的槽可轻松绕行（绕槽路径 < 15mm），仍按爬电距离校验并报错
        short_overhang = pcb_review.review_pcb(
            _pcb_ir(tracks, slots=[{'x1_mm': 18, 'y1_mm': 74, 'x2_mm': 202, 'y2_mm': 74, 'width_mm': 2.0}])
        )
        self.assertIn('PCB_ISOLATION_CLEARANCE_FAIL', _codes(short_overhang))
        # 真正横跨两条平行走线且两端留足绕槽爬电距离的水平隔槽：按电气间隙校验并通过
        good_slot = pcb_review.review_pcb(
            _pcb_ir(tracks, slots=[{'x1_mm': 12, 'y1_mm': 74, 'x2_mm': 208, 'y2_mm': 74, 'width_mm': 2.0}])
        )
        self.assertNotIn('PCB_ISOLATION_CLEARANCE_FAIL', _codes(good_slot))
        self.assertTrue(
            pcb_review._slot_separates(
                (20, 40),
                (45, 40),
                (56, 40),
                (80, 40),
                [{'x1_mm': 50.5, 'y1_mm': 30, 'x2_mm': 50.5, 'y2_mm': 50, 'width_mm': 2.0}],
            )
        )

    def test_r1_h4_new_pairs_and_via_isolation(self):
        src = pcb_calc.default_isolation_spacings()
        self.assertIn('AC_IN__SEC_HV', src)
        self.assertIn('SEC_HV__PE', src)
        self.assertGreaterEqual(src['AC_IN__SEC_HV']['ref_creepage_mm'], 15.0)
        self.assertGreaterEqual(src['SEC_HV__PE']['ref_creepage_mm'], 15.0)
        # AC_L ↔ VOUT_P 同层交叉
        ac_sec = pcb_review.review_pcb(
            _pcb_ir(
                [
                    {
                        'net': 'AC_L',
                        'layer': 'Top',
                        'x1_mm': 20,
                        'y1_mm': 80,
                        'x2_mm': 200,
                        'y2_mm': 80,
                        'width_mm': 12.0,
                    },
                    {
                        'net': 'VOUT_P',
                        'layer': 'Top',
                        'x1_mm': 110,
                        'y1_mm': 20,
                        'x2_mm': 110,
                        'y2_mm': 140,
                        'width_mm': 12.0,
                    },
                ]
            )
        )
        self.assertIn('PCB_ISOLATION_CLEARANCE_FAIL', _codes(ac_sec))
        # SEC_HV 与 PE 平行重叠
        sec_pe = pcb_review.review_pcb(
            _pcb_ir(
                [
                    {
                        'net': 'VOUT_P',
                        'layer': 'Top',
                        'x1_mm': 20,
                        'y1_mm': 80,
                        'x2_mm': 200,
                        'y2_mm': 80,
                        'width_mm': 8.0,
                    },
                    {'net': 'PE', 'layer': 'Top', 'x1_mm': 20, 'y1_mm': 76, 'x2_mm': 200, 'y2_mm': 76, 'width_mm': 8.0},
                ]
            )
        )
        self.assertIn('PCB_ISOLATION_CLEARANCE_FAIL', _codes(sec_pe))
        # PRI_HV 过孔距 SEC_HV 走线 0.1mm
        via_ir = _pcb_ir(
            [{'net': 'VOUT_P', 'layer': 'Top', 'x1_mm': 20, 'y1_mm': 80, 'x2_mm': 200, 'y2_mm': 80, 'width_mm': 8.0}],
            vias=[{'net': 'HV_BUS_P', 'x_mm': 100, 'y_mm': 76.5, 'dia_mm': 0.8, 'drill_mm': 0.4}],
        )
        via_rep = pcb_review.review_pcb(via_ir)
        self.assertIn('PCB_ISOLATION_CLEARANCE_FAIL', _codes(via_rep))
        self.assertTrue(any('(Via)' in f['issue'] for f in via_rep['findings']))
        with tempfile.TemporaryDirectory() as folder:
            dru = Path(folder) / 'hv.kicad_dru'
            pcb_calc.export_kicad_dru(dru)
            text = dru.read_text(encoding='utf-8')
            self.assertIn('AC_IN to SEC_HV', text)
            self.assertIn('SEC_HV to PE', text)

    def test_r1_m1_liang_barsky_keepout(self):
        self.assertTrue(pcb_review._seg_intersects_rect((0, 50), (200, 50), 58, 46.4, 62, 53.6))
        self.assertTrue(pcb_review._seg_intersects_rect((0, 50), (60, 50), 58, 46.4, 62, 53.6))
        self.assertFalse(pcb_review._seg_intersects_rect((0, 10), (200, 10), 58, 46.4, 62, 53.6))
        ir = _pcb_ir(
            [
                {
                    'net': 'VCC_5V',
                    'layer': 'Top',
                    'x1_mm': 0.0,
                    'y1_mm': 50,
                    'x2_mm': 200.0,
                    'y2_mm': 50,
                    'width_mm': 0.2,
                }
            ],
            comps=[
                {
                    'ref': 'T1',
                    'role': 'transformer',
                    'x_mm': 60.0,
                    'y_mm': 50,
                    'width_mm': 8.0,
                    'height_mm': 8.0,
                    'layer': 'Top',
                }
            ],
        )
        rep = pcb_review.review_pcb({**ir, 'board': {'width_mm': 240, 'height_mm': 100, 'copper_oz': 2.0}})
        self.assertIn('PCB_COPPER_UNDER_ISOLATOR', _codes(rep))

    def test_r1_l2_parse_ohms(self):
        self.assertAlmostEqual(pcb_review._parse_ohms('4k7'), 4700.0)
        self.assertAlmostEqual(pcb_review._parse_ohms('2M2'), 2.2e6)
        self.assertAlmostEqual(pcb_review._parse_ohms('10R5'), 10.5)
        self.assertAlmostEqual(pcb_review._parse_ohms('1e6'), 1e6)
        self.assertAlmostEqual(pcb_review._parse_ohms('4.7e3'), 4700.0)
        self.assertAlmostEqual(pcb_review._parse_ohms('4.7k'), 4700.0)
        self.assertAlmostEqual(pcb_review._parse_ohms('470R'), 470.0)
        self.assertAlmostEqual(pcb_review._parse_ohms('100k'), 1e5)

    def test_r1_l4_via_current_validation(self):
        with self.assertRaises(ValueError):
            pcb_calc.via_current_count(20.0, drill_mm=0.0)
        with self.assertRaises(ValueError):
            pcb_calc.via_current_count(20.0, plating_um=0.0)
        with self.assertRaises(ValueError):
            pcb_calc.via_current_count(-1.0)
        zero = pcb_calc.via_current_count(0.0)
        self.assertEqual(zero['min_vias_recommended'], 0)
        self.assertGreaterEqual(pcb_calc.via_current_count(20.0)['min_vias_recommended'], 4)

    def test_r2_h2_pnp_csv_robust_formats(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)

            def write(name, text, encoding='utf-8'):
                p = d / name
                p.write_bytes(text.encode(encoding))
                return p

            refdes = pcb_ingest.ingest_pnp_csv(
                write('a.csv', 'RefDes,Val,Package,LocX,LocY,Rot\nR1,10k,0402,100.5,50.2,90\nU1,MCU,QFP,20,30,0\n')
            )
            self.assertEqual(
                [(c['ref'], c['x_mm'], c['y_mm'], c['rotation']) for c in refdes['components']],
                [
                    ('R1', 100.5, 50.2, 90.0),
                    ('U1', 20.0, 30.0, 0.0),
                ],
            )
            semi = pcb_ingest.ingest_pnp_csv(
                write('b.csv', 'Designator;Footprint;Mid X;Mid Y;Layer;Rotation\nR1;0402;100,5;50,2;Bottom;90\n')
            )
            self.assertEqual(semi['components'][0]['x_mm'], 100.5)
            self.assertEqual(semi['components'][0]['layer'], 'Bottom')
            tab = pcb_ingest.ingest_pnp_csv(
                write(
                    'c.csv',
                    'Designator\tFootprint\tMid X\tMid Y\tLayer\tRotation\nR1\t0402\t100.5\t50.2\tTop\t90\n',
                    'utf-16',
                )
            )
            self.assertEqual(tab['components'][0]['x_mm'], 100.5)
            mil = pcb_ingest.ingest_pnp_csv(
                write(
                    'd.csv',
                    'Designator,Footprint,Mid X,Mid Y,Layer,Rotation\n'
                    'R1,0402,1000 mil,500 mil,Top,90\nU1,QFP,10.5mm,20.2mm,Bottom,-45\n',
                )
            )
            self.assertAlmostEqual(mil['components'][0]['x_mm'], 25.4)
            self.assertAlmostEqual(mil['components'][0]['y_mm'], 12.7)
            self.assertAlmostEqual(mil['components'][1]['rotation'], -45.0)
            gbk = pcb_ingest.ingest_pnp_csv(
                write('e.csv', '位号,封装,中心X,中心Y,层,旋转\nR1,0402,100.5,50.2,Top,90\n', 'gbk')
            )
            self.assertEqual(gbk['components'][0]['x_mm'], 100.5)
            # N/A 与畸形坐标不再静默归零，而是显式报错
            with self.assertRaises(ValueError):
                pcb_ingest.ingest_pnp_csv(
                    write('na.csv', 'Designator,Footprint,Mid X,Mid Y,Layer,Rotation\nR1,0402,N/A,N/A,Top,90\n')
                )
            with self.assertRaises(ValueError):
                pcb_ingest.ingest_pnp_csv(
                    write('bad.csv', 'Designator,Footprint,Mid X,Mid Y,Layer,Rotation\nR1,0402,1.2.3,50,Top,90\n')
                )
            with self.assertRaises(ValueError):
                pcb_ingest.ingest_pnp_csv(write('nohdr.csv', 'Foo,Bar,Baz\n1,2,3\n'))
            # GBK 编码的 pcb-plan.json 也能读取
            gbk_plan = write(
                'plan.json',
                json.dumps(
                    {'name': '板1', 'board': {'width_mm': 100, 'height_mm': 80}, 'components': []}, ensure_ascii=False
                ),
                'gbk',
            )
            self.assertEqual(pcb_ingest.ingest_pcb_plan(gbk_plan)['meta']['name'], '板1')


class PcbRenderEngineeringTests(unittest.TestCase):
    def test_r2_h1_svg_valid_xml_and_engineering_frame(self):
        good = json.loads(PCB_GOOD.read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            narrow = json.loads(json.dumps(good))
            narrow['board']['width_mm'] = 240.0
            svg240 = d / 'svg_240.svg'
            pcb_render.render_pcb_svg(narrow, svg240)
            text = svg240.read_text(encoding='utf-8')
            ET.parse(svg240)  # 合法 XML
            hs_line = [ln for ln in text.splitlines() if 'COLD PLATE EDGE' in ln][0]
            self.assertTrue(hs_line.startswith('<text ') and hs_line.endswith('</text>'))
            self.assertIn('HEATSINK / COLD PLATE EDGE</text>', text)
            good_svg = d / 'good.svg'
            pcb_render.render_pcb_svg(good, good_svg)
            gtxt = good_svg.read_text(encoding='utf-8')
            ET.parse(good_svg)
            self.assertIn('SLOT 2.5MM', gtxt.upper())
            self.assertIn('STACKUP: 4L / 2OZ', gtxt.upper())
            self.assertIn('Portable Review Preview', gtxt)
            self.assertIn('BOARD SIZE: 280 × 160 mm', gtxt)
            self.assertIn('UNITS: mm', gtxt)
            self.assertIn('TITLE', gtxt)
            self.assertIn('280 mm', gtxt)
            self.assertIn('160 mm', gtxt)
            # 参考分区 1–6 与 A–D
            for token in ('>1<', '>6<', '>A<', '>D<'):
                self.assertIn(token, gtxt)
            small = {
                'board': {'name': 'Small 100x80', 'width_mm': 100, 'height_mm': 80, 'layers': 2, 'copper_oz': 1},
                'zones': [],
                'slots': [],
                'components': [],
                'tracks': [],
                'vias': [],
            }
            small_svg = d / 'small.svg'
            pcb_render.render_pcb_svg(small, small_svg)
            stxt = small_svg.read_text(encoding='utf-8')
            root = ET.parse(small_svg).getroot()
            width = float(root.attrib['width'])
            xs = [float(el.attrib['x']) for el in root.iter('{http://www.w3.org/2000/svg}text')]
            self.assertTrue(xs)
            self.assertLessEqual(max(xs), width - 10)
            self.assertIn('Must-Fix Finding', stxt)
            self.assertIn('BOARD SIZE: 100 × 80 mm', stxt)

    def test_r2_m5_rotation_keepout_and_small_board(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)

            def dump(rot):
                p = d / f'rot_{rot}.txt'
                p.write_text(f'BOARD|100|80|4\nCOMP|T1|PQ3220|TopLayer|50|40|{rot}|20|10\n', encoding='utf-8')
                return pcb_ingest.ingest_pcb_dump(p)

            s0, s90 = d / 'rot0.svg', d / 'rot90.svg'
            pcb_render.render_pcb_svg(dump(0), s0)
            pcb_render.render_pcb_svg(dump(90), s90)

            def comp_rects(path):
                return [
                    line
                    for line in path.read_text(encoding='utf-8').splitlines()
                    if '<rect x=' in line and 'rx="2"' in line and 'F8FAFC' in line
                ]

            self.assertNotEqual(comp_rects(s0), comp_rects(s90))
            self.assertIn('width="100.0" height="50.0"', comp_rects(s0)[0])
            self.assertIn('width="50.0" height="100.0"', comp_rects(s90)[0])
            # Keepout：SVG 有半透明带与斜纹，PNG 在器件中心也能看到警示带
            ir = {
                'board': {'name': 'T', 'width_mm': 100, 'height_mm': 80, 'layers': 2, 'copper_oz': 1.0},
                'zones': [],
                'slots': [],
                'tracks': [],
                'vias': [],
                'components': [
                    {
                        'ref': 'T1',
                        'x_mm': 50,
                        'y_mm': 40,
                        'width_mm': 20,
                        'height_mm': 16,
                        'layer': 'Top',
                        'role': 'transformer',
                    }
                ],
            }
            ksvg = d / 'keepout.svg'
            kpng = d / 'keepout.png'
            pcb_render.render_pcb_svg(ir, ksvg)
            pcb_render.render_pcb_png(ir, kpng)
            ktxt = ksvg.read_text(encoding='utf-8')
            self.assertIn('fill-opacity="0.22"', ktxt)
            self.assertIn('KEEPOUT', ktxt.upper())
            try:
                from PIL import Image
            except ImportError:
                return
            im = Image.open(kpng).convert('RGB')
            w, h = im.size
            # 板中心 = 器件中心；警示带叠加后不应等于纯器件填充色 #F8FAFC
            board_left = round((26 + 80) * 1.2)
            board_top = round((26 + 36) * 1.2)
            cx = board_left + 50 * 6
            cy = board_top + 40 * 6
            self.assertNotEqual(im.getpixel((cx, cy)), (248, 250, 252))
            self.assertLess(cx, w)
            self.assertLess(cy, h)


class FontAndSweepPlotTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec('PIL') is not None, 'Pillow 未安装（Python 3.10 无法安装 Pillow 13）')
    def test_r1_m6_font_fallback_cjk_and_symbols(self):
        faces = canvas._font_faces()
        self.assertIn('CJK', canvas.SVG_FAMILIES['sans'])
        self.assertIn('WenQuanYi', canvas.SVG_FAMILIES['sans'])
        with tempfile.TemporaryDirectory() as folder:
            out = canvas.open_canvas(Path(folder) / 'cn.svg', 200, 80, 2.0, '#FFFFFF')
            out.text(10, 40, '输入电压', 12, '#000000', 'serif')
            out.save(Path(folder) / 'cn.svg', '#FFFFFF')
            txt = (Path(folder) / 'cn.svg').read_text(encoding='utf-8')
            self.assertIn('输入电压', txt)
            self.assertIn('WenQuanYi', txt)
        if 'cjk' not in faces:
            self.skipTest('当前环境未安装 CJK 字体（仅验证 SVG 回退字族配置）')
        cjk_font = canvas.pil_font(20, 'sans', '输入电压')
        for ch in '输入电压估算非仿真':
            self.assertGreater(cjk_font.getmask(ch).size[0], 0, ch)
        sym_font = canvas.pil_font(20, 'sans', '—·ηΩμ≤≥±')
        for ch in '—·ηΩμ≤≥±':
            self.assertGreater(sym_font.getmask(ch).size[0], 0, ch)

    def test_r1_m7_sweep_engineering_plot_and_label_avoidance(self):
        with tempfile.TemporaryDirectory() as folder:
            out = psim_sweep.run_sweep_matrix(folder)
            png = Path(out['efficiency_plot'])
            svg = png.with_suffix('.svg')
            self.assertTrue(png.is_file())
            self.assertTrue(svg.is_file())
            stxt = svg.read_text(encoding='utf-8')
            self.assertIn('估算', stxt)
            self.assertIn('非仿真', stxt)
            self.assertIn('ESTIMATED — NOT PSIM SIMULATION', stxt)
            self.assertIn('P_out (W)', stxt)
            self.assertIn('η (%)', stxt)
            self.assertNotIn('□', stxt)
            ET.parse(svg)
            try:
                from PIL import Image
            except ImportError:
                return
            im = Image.open(png).convert('RGB')
            self.assertEqual(im.getpixel((2, 2)), (255, 255, 255))
            # SVG 数据标签（% 结尾的 <text>，anchor=middle，font-size=11）与数据点圆（r=5）不重叠
            root = ET.parse(svg).getroot()
            ns = '{http://www.w3.org/2000/svg}'
            labels = []
            dots = []
            for el in root.iter(ns + 'text'):
                body = (el.text or '').strip()
                if (
                    body.endswith('%')
                    and el.attrib.get('font-size') == '11'
                    and el.attrib.get('text-anchor') == 'middle'
                    and 'paint-order' in el.attrib
                ):
                    labels.append((float(el.attrib['x']), float(el.attrib['y']) - 4.0, body))
            for el in root.iter(ns + 'circle'):
                r = float(el.attrib.get('r', '0'))
                if abs(r - 5.0) < 0.01 or abs(r - 5.5) < 0.01:
                    dots.append((float(el.attrib['cx']), float(el.attrib['cy'])))
            self.assertGreaterEqual(len(labels), 9)
            self.assertGreaterEqual(len(dots), 9)
            boxes = []
            for x, y, body in labels:
                tw = psim_sweep._text_width(body, 11)
                boxes.append((x - tw / 2, y - 5.5, x + tw / 2, y + 5.5))
            for i, a in enumerate(boxes):
                for b in boxes[i + 1 :]:
                    self.assertTrue(a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3], '数据标签不应互相重叠')
                for dx, dy in dots:
                    self.assertFalse(
                        a[0] - 2 <= dx <= a[2] + 2 and a[1] - 2 <= dy <= a[3] + 2, '数据标签不应压住数据点'
                    )


class SchematicAndPsimLogicTests(unittest.TestCase):
    def test_r1_h2_kicad_zero_net_blocks_false_pass(self):
        sch = """(kicad_sch (version 20231120) (generator "eeschema")
  (lib_symbols (symbol "Device:R" (symbol "R_1_1" (pin passive line (at 0 3.81 270)
      (length 1.27) (name "~") (number "1")))))
  (symbol (lib_id "Device:R") (at 50 50 0) (unit 1)
    (property "Reference" "R1" (at 50 47 0)) (property "Value" "10k" (at 50 53 0))
    (property "VoltageRating" "50V" (at 50 62 0))
    (pin "1" (uuid 11111111-1111-1111-1111-111111111111))
  )
  (wire (pts (xy 50 46.19) (xy 50 30)) (stroke (width 0) (type default)) (uuid 33333333-3333-3333-3333-333333333333))
  (global_label "HV_BUS_P" (shape input) (at 50 30 90) (uuid 44444444-4444-4444-4444-444444444444))
)
"""
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / 'real.kicad_sch'
            p.write_text(sch, encoding='utf-8')
            ir = kicad_ingest.ingest_kicad_sch(p)
            self.assertEqual(len(ir['nets']), 0)
            self.assertTrue(any(w['code'] == 'KICAD_CONNECTIVITY_NOT_EXTRACTED' for w in ir['ingest_warnings']))
            rep = review_engine.review_design(ir)
            self.assertFalse(rep['summary']['passed'])
            self.assertIn('KICAD_CONNECTIVITY_NOT_EXTRACTED', {f['code'] for f in rep['findings']})
        # 仓库自带样例（仅 PinNet_* 属性、无 wire/label）不受影响
        sample = kicad_ingest.ingest_kicad_sch(KICAD_SCH)
        self.assertFalse(sample.get('ingest_warnings'))
        rep_sample = review_engine.review_design(sample)
        self.assertEqual(rep_sample['summary']['must_fix'], 0)

    def test_r1_m2_l5_psim_review_timestep_and_empty_plan(self):
        def plan(fsw, tstep):
            return {
                'name': 'fsw-test',
                'elements': [
                    {'type': 'SIMCONTROL', 'name': '', 'attributes': {'TIMESTEP': tstep, 'TOTALTIME': '0.01'}},
                    {
                        'type': 'GATING',
                        'name': 'G_H',
                        'attributes': {'Frequency': fsw, 'No__of_Points': '2', 'Switching_Points': '0, 170'},
                    },
                    {
                        'type': 'GATING',
                        'name': 'G_L',
                        'attributes': {'Frequency': fsw, 'No__of_Points': '2', 'Switching_Points': '180, 350'},
                    },
                ],
            }

        ok20 = psim_review.review_psim_plan(plan('20000', '1e-6'))
        self.assertNotIn('PSIM_TIMESTEP_TOO_LARGE', _codes(ok20))
        self.assertEqual(ok20['summary']['must_fix'], 0)
        bad120 = psim_review.review_psim_plan(plan('120000', '5e-7'))
        self.assertIn('PSIM_TIMESTEP_TOO_LARGE', _codes(bad120))
        empty = psim_review.review_psim_plan({})
        self.assertEqual(empty['summary']['elements'], 0)
        self.assertIn('PSIM_MANUAL_CHECK', _codes(empty))

    def test_r1_m3_psim_review_gate_overlap_zero_deadtime_and_pairing(self):
        def two_gates(n1, p1, n2, p2):
            return {
                'elements': [
                    {'type': 'GATING', 'name': n1, 'attributes': {'Frequency': '80000', 'Switching_Points': p1}},
                    {'type': 'GATING', 'name': n2, 'attributes': {'Frequency': '80000', 'Switching_Points': p2}},
                ]
            }

        zero = psim_review.review_psim_plan(two_gates('G_H', '0, 180', 'G_L', '180, 360'))
        self.assertIn('PSIM_GATE_OVERLAP', _codes(zero))
        highlow = psim_review.review_psim_plan(two_gates('G_HIGH', '0, 190', 'G_LOW', '180, 360'))
        self.assertIn('PSIM_GATE_OVERLAP', _codes(highlow))
        hvlv = psim_review.review_psim_plan(two_gates('PWM_HV', '0, 190', 'PWM_LV', '180, 360'))
        self.assertNotIn('PSIM_GATE_OVERLAP', _codes(hvlv))
        with_dead = psim_review.review_psim_plan(two_gates('G_H', '0, 170', 'G_L', '180, 350'))
        self.assertNotIn('PSIM_GATE_OVERLAP', _codes(with_dead))

    def test_r1_m4_m5_multisheet_render_and_sheet_name_validation(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            out = d / 'top.png'
            res = render.render_file(GOOD_7KW, out)
            self.assertTrue(out.is_file())
            self.assertEqual(res.get('sheet'), 'Top')
            self.assertEqual(res.get('sheet_count'), 11)
            # 路径穿越的 sheets[].name 被拒绝且不落盘
            plan = json.loads(GOOD_7KW.read_text(encoding='utf-8'))
            bad = {'name': 'Bad', 'units': '10mil', 'grid': 10, 'sheets': [dict(plan['sheets'][0], name='../escaped')]}
            hier = check_layout.check_hierarchy(bad)
            self.assertTrue(any(f['code'] == 'SHEET_NAME_INVALID' for f in hier['findings']))
            out_dir = d / 'out'
            with self.assertRaises(ValueError):
                native_ad.create(bad, out_dir)
            self.assertFalse((d / 'escaped.SchDoc').exists())

    def test_r1_l1_calc_report_small_si_values(self):
        params = json.loads(
            (ROOT / 'skills/ad-schematic/assets/charger-7kw/params-7kw.json').read_text(encoding='utf-8')
        )
        calc = params_sync.calculate_design(params.get('spec') or params)
        cr1 = next(it for it in calc['items'] if it['symbol'] == 'Cr1')
        self.assertGreater(cr1['value'], 1e-7)
        self.assertAlmostEqual(cr1['value'], 2.386e-7, delta=1e-9)
        with tempfile.TemporaryDirectory() as folder:
            written = params_sync.export_calc_report(calc, folder)
            md = Path(written['markdown']).read_text(encoding='utf-8')
            self.assertNotIn('| 0.0 F |', md)
            self.assertIn('238.6nF', md)

    def test_r2_h5_import_keeps_footprint_record44(self):
        plan = json.loads(RC_PLAN.read_text(encoding='utf-8'))
        plan['parts'][1]['footprint'] = 'R_0402'
        records = native_ad.build(plan).records
        imp, unsupported = plan_tools.import_records(records, 'T')
        self.assertEqual(len(imp['parts']), len(plan['parts']))
        self.assertEqual(unsupported, [])
        r1 = next(p for p in imp['parts'] if p['ref'] == plan['parts'][1]['ref'])
        self.assertEqual(r1.get('footprint'), 'R_0402')

    def test_r2_m4_annotate_global_once_and_report_truncation(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            base = json.loads(RC_PLAN.read_text(encoding='utf-8'))
            for name in ('SheetA', 'SheetB'):
                one = json.loads(json.dumps(base))
                one['name'] = name
                native_ad.create(one, d / name)
            sources = [d / 'SheetA' / 'SheetA.SchDoc', d / 'SheetB' / 'SheetB.SchDoc']
            findings = [
                {
                    'id': 1,
                    'severity': '必改',
                    'judge_mode': '脚本判',
                    'sheet': 'SheetA',
                    'refs': 'R1',
                    'issue': 'A 页问题',
                },
                {
                    'id': 2,
                    'severity': '必改',
                    'judge_mode': '脚本判',
                    'sheet': 'SheetB',
                    'refs': 'R1',
                    'issue': 'B 页问题',
                },
                {'id': 3, 'severity': '必改', 'judge_mode': '脚本判', 'sheet': '', 'refs': '', 'issue': '全局问题'},
            ]
            out = d / 'ann'
            res = review_report.annotate_schdoc_copies(sources, {'findings': findings}, out)
            self.assertEqual(res[0]['notes_added'], 2)
            self.assertEqual(res[0].get('global_findings_included'), 1)
            self.assertEqual(res[1]['notes_added'], 1)
            self.assertNotIn('global_findings_included', res[1])
            text_a = out / 'SheetA.annotated.SchDoc'
            text_b = out / 'SheetB.annotated.SchDoc'
            from schdoc import read

            notes_a = [r.get('TEXT', '') for r in read(text_a) if r.get('RECORD') == '209']
            notes_b = [r.get('TEXT', '') for r in read(text_b) if r.get('RECORD') == '209']
            self.assertTrue(any('全局问题' in t for t in notes_a))
            self.assertFalse(any('全局问题' in t for t in notes_b))
            # 超过每页上限时如实报告截断数量
            many = {
                'findings': [
                    {
                        'id': i,
                        'severity': '必改',
                        'judge_mode': '脚本判',
                        'sheet': 'SheetA',
                        'refs': 'R1',
                        'issue': 'x' * 8,
                    }
                    for i in range(1, 36)
                ]
            }
            cap = review_report.annotate_schdoc_copies([sources[0]], many, d / 'cap')
            self.assertEqual(cap[0]['notes_added'], 30)
            self.assertEqual(cap[0]['findings_matched'], 35)
            self.assertEqual(cap[0]['notes_skipped'], 5)
            self.assertTrue(cap[0]['truncated'])


if __name__ == '__main__':
    unittest.main()
