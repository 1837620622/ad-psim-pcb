"""v2.1.0 六大深度工程修复回归测试（TDD：每条修复先 RED 后 GREEN）。

覆盖：
1. 离线 SchDoc/PrjPcb 解析（多部件/DeMorgan、隐藏脚、总线/线束/离图/Net Tie/NoERC、
   PrjPcb NetIdentifierScope、1200 器件性能、离线 vs Protel .NET 逐引脚比对）
2. 电压域源头拓扑传播与未归类功率网络报错
3. SiC 驱动深度拓扑检查（VEE2 负压源+去耦、CLAMP 直连 G、DESAT 二极管+消隐或硬件过流、
   Rg/Rgs 精确拓扑、12 管完整覆盖）
4. 7kW good-plan 0 单脚网络、关键单脚网络升必改 + NoERC 豁免、Y 电容接触电流公式可配
5. PCB IEC 60664-1:2020 Table F.1/F.2/F.4/A.2 查表插值与单一数据源
6. PSIM 离线估算 sim_ok='estimated'、固定损耗/EMI/工频臂/ESR/SiC 同步整流 Rds_on、
   32A 输入电流限幅降功率、sweep --count 参数
"""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / 'skills/ad-schematic/scripts'
PCB = ROOT / 'skills/ad-pcb/scripts'
PSIM = ROOT / 'skills/psim-simulation/scripts'
GOOD_7KW = ROOT / 'skills/ad-schematic/assets/charger-7kw/good-plan.json'
FAULTY_7KW = ROOT / 'skills/ad-schematic/assets/charger-7kw/faulty-plan.json'
PARAMS_7KW = ROOT / 'skills/ad-schematic/assets/charger-7kw/params-7kw.json'

for p in (str(AD), str(PCB)):
    if p not in sys.path:
        sys.path.insert(0, p)

import compare_pin_nets  # noqa: E402
import design_ingest  # noqa: E402
import pcb_calc  # noqa: E402
import pcb_review  # noqa: E402
import review_config  # noqa: E402
import review_engine  # noqa: E402
import schdoc  # noqa: E402


def _load_psim_mod(name):
    added = False
    if str(PSIM) not in sys.path:
        sys.path.insert(0, str(PSIM))
        added = True
    try:
        spec = importlib.util.spec_from_file_location(f'psim_audit_{name}', PSIM / f'{name}.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if added and str(PSIM) in sys.path:
            sys.path.remove(str(PSIM))


psim_thermal = _load_psim_mod('thermal_loss')
psim_sweep = _load_psim_mod('sweep')


def _save_records(path, records):
    records[0]['WEIGHT'] = str(len(records) - 1)
    header = b''.join(schdoc.encode(r) for r in records)
    schdoc.write_compound(
        path,
        {
            'FileHeader': header,
            'Storage': schdoc.encode({'HEADER': 'Icon storage'}),
            'Additional': schdoc.encode({'HEADER': schdoc.HEADER}),
        },
    )


def _add_part_with_des(s, ref, x, y, *, lib_ref='PART', current_part=1, display_mode=0, component_type=0):
    idx = s.add(
        1,
        LIBREFERENCE=lib_ref,
        CURRENTPARTID=current_part,
        DISPLAYMODE=display_mode,
        COMPONENTTYPE=component_type,
        **{'LOCATION.X': x, 'LOCATION.Y': y, 'PARTCOUNT': 2, 'DISPLAYMODECOUNT': 2},
    )
    s.add(
        34,
        OWNERINDEX=idx - 1,
        INDEXINSHEET=-1,
        OWNERPARTID=-1,
        NAME='Designator',
        TEXT=ref,
        **{'LOCATION.X': x, 'LOCATION.Y': y + 20},
    )
    return idx


def _add_pin(
    s,
    owner_idx,
    num,
    name,
    x,
    y,
    *,
    direction=0,
    length=10,
    part_id=1,
    disp_mode=0,
    flags_extra=0,
    electrical=4,
    connect_to=None,
    is_hidden=False,
):
    flags = 32 | direction | flags_extra
    kw = {
        'OWNERINDEX': owner_idx - 1,
        'OWNERPARTID': part_id,
        'OWNERPARTDISPLAYMODE': disp_mode,
        'ELECTRICAL': electrical,
        'PINCONGLOMERATE': flags,
        'PINLENGTH': length,
        'LOCATION.X': x,
        'LOCATION.Y': y,
        'NAME': name,
        'DESIGNATOR': str(num),
    }
    if connect_to is not None:
        kw['CONNECTTO'] = connect_to
    if is_hidden:
        kw['ISHIDDEN'] = 'T'
    return s.add(2, **kw)


def _make_simple_part(
    ref,
    pins,
    *,
    kind='component',
    sheet='S1',
    footprint='FP',
    mpn='MPN1',
    vr='',
    cr='',
    pr='',
    role='',
    domain='',
    iso='',
    value='',
):
    return {
        'ref': ref,
        'sheet': sheet,
        'kind': kind,
        'lib_ref': kind,
        'value': value or ref,
        'footprint': footprint,
        'mpn': mpn,
        'manufacturer': 'MFG',
        'voltage_rating': vr,
        'current_rating': cr,
        'power_rating': pr,
        'role': role,
        'domain': domain,
        'isolation_zone': iso,
        'pins': [
            {'number': str(no), 'name': nm, 'electrical': el, 'net': net, 'sheet': sheet, 'ref': ref}
            for no, nm, el, net in pins
        ],
    }


def _ir_from_parts(parts, *, net_domains=None, net_isolation=None, no_erc=None, net_ties=None):
    nets = {}
    for c in parts:
        for p in c['pins']:
            if p['net']:
                nets.setdefault(p['net'], []).append(
                    {
                        'ref': c['ref'],
                        'pin': p['number'],
                        'pin_name': p['name'],
                        'electrical': p['electrical'],
                        'sheet': c['sheet'],
                    }
                )
    return {
        'meta': {
            'source': 'unit_test',
            'project_name': 'AuditTest',
            'net_domains': net_domains or {},
            'net_isolation': net_isolation or {},
        },
        'sheets': [{'name': 'S1', 'filename': 'S1.SchDoc'}],
        'components': parts,
        'nets': nets,
        'hierarchy': {'sheet_symbols': [], 'ports': []},
        'erc_violations': [],
        'no_erc': no_erc or [],
        'net_ties': net_ties or [],
    }


class AuditFixesTests(unittest.TestCase):
    # ============================================================== 模块 1
    def test_1_1_multipart_and_demorgan_pin_filtering(self):
        with tempfile.TemporaryDirectory() as folder:
            sch_path = Path(folder) / 'multipart.SchDoc'
            s = schdoc.Sheet((600, 400))
            u1a = _add_part_with_des(s, 'U10', 100, 200, lib_ref='OPAMP_DUAL', current_part=1, display_mode=0)
            _add_pin(s, u1a, '1', 'OUTA', 120, 200, direction=0, part_id=1, disp_mode=0)
            _add_pin(s, u1a, '2', 'INA-', 100, 200, direction=2, part_id=1, disp_mode=0)
            # 属于 B 部件与 DeMorgan mode=1 的幽灵引脚，不能归入 U10A
            _add_pin(s, u1a, '7', 'OUTB', 120, 180, direction=0, part_id=2, disp_mode=0)
            _add_pin(s, u1a, '1', 'OUTA_DM', 120, 160, direction=0, part_id=1, disp_mode=1)

            u1b = _add_part_with_des(s, 'U10', 300, 200, lib_ref='OPAMP_DUAL', current_part=2, display_mode=0)
            _add_pin(s, u1b, '1', 'OUTA_GHOST', 320, 220, direction=0, part_id=1, disp_mode=0)
            _add_pin(s, u1b, '7', 'OUTB', 320, 200, direction=0, part_id=2, disp_mode=0)
            _add_pin(s, u1b, '6', 'INB-', 300, 200, direction=2, part_id=2, disp_mode=0)

            s.wire((130, 200), (180, 200))
            s.label(140, 200, 'SIG_A')
            s.wire((330, 200), (380, 200))
            s.label(340, 200, 'SIG_B')
            # 在幽灵脚坐标 (130, 180) 放一条干扰线
            s.wire((130, 180), (180, 180))
            s.label(140, 180, 'WRONG_NET')
            _save_records(sch_path, s.records)

            parsed = design_ingest._extract_schdoc_file(sch_path)
            u10 = next(c for c in parsed['components'] if c['ref'] == 'U10')
            pin_nos = sorted(p['number'] for p in u10['pins'])
            self.assertEqual(pin_nos, ['1', '2', '6', '7'], u10['pins'])
            by_no = {p['number']: p['net'] for p in u10['pins']}
            self.assertEqual(by_no['1'], 'SIG_A')
            self.assertEqual(by_no['7'], 'SIG_B')
            self.assertNotIn('WRONG_NET', by_no.values())

    def test_1_2_hidden_pins_connect_by_name_not_geometry(self):
        with tempfile.TemporaryDirectory() as folder:
            sch_path = Path(folder) / 'hidden.SchDoc'
            s = schdoc.Sheet((600, 400))
            u1 = _add_part_with_des(s, 'U1', 100, 200, lib_ref='IC_HIDDEN')
            _add_pin(s, u1, '1', 'IN', 100, 200, direction=2)
            # 隐藏电源脚：bit 2 (0x04) 置位；热端落在 (130, 200)，故意压在无关信号线 SIG_X 上
            _add_pin(s, u1, '8', 'VDD', 120, 200, direction=0, flags_extra=4, electrical=7, connect_to='VCC_5V')
            _add_pin(s, u1, '4', 'GND', 120, 180, direction=0, flags_extra=4, electrical=7)
            s.wire((130, 200), (200, 200))
            s.label(150, 200, 'SIG_X')
            s.power(240, 260, 'VCC_5V')
            s.power(240, 120, 'GND', ground=True)
            _save_records(sch_path, s.records)

            parsed = design_ingest._extract_schdoc_file(sch_path)
            u1_c = next(c for c in parsed['components'] if c['ref'] == 'U1')
            by_no = {p['number']: p['net'] for p in u1_c['pins']}
            self.assertEqual(by_no['8'], 'VCC_5V')
            self.assertEqual(by_no['4'], 'GND')
            self.assertNotEqual(by_no['8'], 'SIG_X')

    def test_1_3_bus_harness_offsheet_nettie_noerc(self):
        with tempfile.TemporaryDirectory() as folder:
            sch_path = Path(folder) / 'special.SchDoc'
            s = schdoc.Sheet((800, 500))
            u1 = _add_part_with_des(s, 'U1', 100, 300, lib_ref='MCU')
            _add_pin(s, u1, '1', 'D0', 100, 320, direction=0)
            _add_pin(s, u1, '2', 'D1', 100, 300, direction=0)
            _add_pin(s, u1, '3', 'TX', 100, 200, direction=0)
            _add_pin(s, u1, '4', 'RX', 100, 180, direction=0)
            _add_pin(s, u1, '5', 'NC_PIN', 100, 140, direction=0)
            # 总线 DATA[0..1] 与 Bus Entry
            s.wire((110, 320), (160, 320))
            s.label(120, 320, 'DATA0')
            s.wire((110, 300), (160, 300))
            s.label(120, 300, 'DATA1')
            s.add(37, **{'LOCATION.X': 160, 'LOCATION.Y': 320, 'CORNER.X': 170, 'CORNER.Y': 310})
            s.add(37, **{'LOCATION.X': 160, 'LOCATION.Y': 300, 'CORNER.X': 170, 'CORNER.Y': 290})
            s.add(26, LOCATIONCOUNT=2, X1=170, Y1=320, X2=170, Y2=280)
            s.add(26, LOCATIONCOUNT=2, X1=170, Y1=300, X2=250, Y2=300)
            s.label(190, 300, 'DATA[0..1]')
            # 对端接收总线分支
            s.add(37, **{'LOCATION.X': 260, 'LOCATION.Y': 320, 'CORNER.X': 250, 'CORNER.Y': 310})
            s.add(37, **{'LOCATION.X': 260, 'LOCATION.Y': 300, 'CORNER.X': 250, 'CORNER.Y': 290})
            s.wire((260, 320), (310, 320))
            s.label(270, 320, 'DATA0')
            s.wire((260, 300), (310, 300))
            s.label(270, 300, 'DATA1')

            # 线束 Harness Connector (215) + Entry (216) + Signal Harness (217)
            hc1 = s.add(215, **{'LOCATION.X': 150, 'LOCATION.Y': 210, 'XSIZE': 20, 'YSIZE': 40})
            s.add(216, OWNERINDEX=hc1 - 1, NAME='TX', SIDE=0, **{'LOCATION.X': 150, 'LOCATION.Y': 200})
            s.add(216, OWNERINDEX=hc1 - 1, NAME='RX', SIDE=0, **{'LOCATION.X': 150, 'LOCATION.Y': 180})
            s.wire((110, 200), (150, 200))
            s.wire((110, 180), (150, 180))
            s.add(217, LOCATIONCOUNT=2, X1=170, Y1=190, X2=260, Y2=190)
            hc2 = s.add(215, **{'LOCATION.X': 260, 'LOCATION.Y': 210, 'XSIZE': 20, 'YSIZE': 40})
            s.add(216, OWNERINDEX=hc2 - 1, NAME='TX', SIDE=1, **{'LOCATION.X': 280, 'LOCATION.Y': 200})
            s.add(216, OWNERINDEX=hc2 - 1, NAME='RX', SIDE=1, **{'LOCATION.X': 280, 'LOCATION.Y': 180})
            s.wire((280, 200), (310, 200))
            s.label(285, 200, 'UART_TX')
            s.wire((280, 180), (310, 180))
            s.label(285, 180, 'UART_RX')

            # Off-Sheet Connector (225)
            s.add(225, TEXT='OFF_SIG', **{'LOCATION.X': 400, 'LOCATION.Y': 350})
            # NoERC (22) 在 NC_PIN 热端 (110, 140)
            s.add(22, **{'LOCATION.X': 110, 'LOCATION.Y': 140})

            # Net Tie (COMPONENTTYPE=2)
            nt = _add_part_with_des(s, 'NT1', 500, 200, lib_ref='NET_TIE', component_type=2)
            _add_pin(s, nt, '1', '1', 490, 200, direction=2)
            _add_pin(s, nt, '2', '2', 510, 200, direction=0)
            s.wire((440, 200), (480, 200))
            s.label(450, 200, 'AGND')
            s.wire((520, 200), (560, 200))
            s.label(530, 200, 'DGND')
            _save_records(sch_path, s.records)

            parsed = design_ingest._extract_schdoc_file(sch_path)
            u1_c = next(c for c in parsed['components'] if c['ref'] == 'U1')
            by_no = {p['number']: p['net'] for p in u1_c['pins']}
            # DATA0 与 DATA1 必须保持分离
            self.assertNotEqual(by_no['1'], by_no['2'])
            self.assertEqual(by_no['1'], 'DATA0')
            self.assertEqual(by_no['2'], 'DATA1')
            # 线束 TX/RX 必须分别连通 UART_TX / UART_RX 且互不短接
            self.assertEqual(by_no['3'], 'UART_TX')
            self.assertEqual(by_no['4'], 'UART_RX')
            # OffSheet 与 NoERC 与 Net Tie 被正确提取
            self.assertTrue(any(o['name'] == 'OFF_SIG' for o in parsed['off_sheets']))
            self.assertTrue(parsed['no_erc'])
            self.assertTrue(any(nt_item['ref'] == 'NT1' for nt_item in parsed['net_ties']))
            # Net Tie 两侧网名保持独立
            nt_c = next(c for c in parsed['components'] if c['ref'] == 'NT1')
            nt_nets = {p['number']: p['net'] for p in nt_c['pins']}
            self.assertEqual(nt_nets['1'], 'AGND')
            self.assertEqual(nt_nets['2'], 'DGND')

    def test_1_4_prjpcb_net_identifier_scope_hierarchical_vs_flat_vs_global(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            # Top 页：仅把 SubA.PA 经导线连到 SubB.PA；不把 PB 连起来
            top = schdoc.Sheet((600, 400))
            sa = top.add(15, XSIZE=120, YSIZE=80, **{'LOCATION.X': 60, 'LOCATION.Y': 280})
            top.add(32, OWNERINDEX=sa - 1, TEXT='SubA')
            top.add(33, OWNERINDEX=sa - 1, TEXT='SubA.SchDoc')
            top.add(16, OWNERINDEX=sa - 1, NAME='PA', SIDE=1, DISTANCEFROMTOP=2, DISTANCEFROMTOP_FRAC1=0, IOTYPE=3)
            sb = top.add(15, XSIZE=120, YSIZE=80, **{'LOCATION.X': 260, 'LOCATION.Y': 280})
            top.add(32, OWNERINDEX=sb - 1, TEXT='SubB')
            top.add(33, OWNERINDEX=sb - 1, TEXT='SubB.SchDoc')
            top.add(16, OWNERINDEX=sb - 1, NAME='PA', SIDE=0, DISTANCEFROMTOP=2, DISTANCEFROMTOP_FRAC1=0, IOTYPE=3)
            top.wire((180, 260), (260, 260))
            _save_records(d / 'Top.SchDoc', top.records)

            for sname, ref in (('SubA', 'R1'), ('SubB', 'R2')):
                sub = schdoc.Sheet((500, 300))
                r = _add_part_with_des(sub, ref, 150, 150, lib_ref='RES')
                _add_pin(sub, r, '1', '1', 140, 150, direction=2)
                _add_pin(sub, r, '2', '2', 160, 150, direction=0)
                _add_pin(sub, r, '3', '3', 150, 140, direction=3)
                sub.wire((80, 150), (130, 150))
                sub.port(20, 150, 'PA', width=60)
                sub.wire((170, 150), (230, 150))
                sub.label(180, 150, 'LOCAL_SIG')
                sub.wire((150, 130), (150, 90))
                sub.port(150, 90, 'PB', width=60)
                _save_records(d / f'{sname}.SchDoc', sub.records)

            def run_scope(scope_code):
                prj = d / f'proj_{scope_code}.PrjPcb'
                prj.write_text(
                    f'[Design]\nNetIdentifierScope={scope_code}\n\n'
                    '[Document1]\nDocumentPath=Top.SchDoc\n'
                    '[Document2]\nDocumentPath=SubA.SchDoc\n'
                    '[Document3]\nDocumentPath=SubB.SchDoc\n',
                    encoding='utf-8',
                )
                return design_ingest.ingest_schdoc_or_prj(prj)

            def pin_net(ir, ref, pin):
                c = next(x for x in ir['components'] if x['ref'] == ref)
                return next(p['net'] for p in c['pins'] if p['number'] == pin)

            # Hierarchical (3): PA 连通；LOCAL_SIG 不通；PB 因 Top 未连 SheetEntry 也不通
            ir_h = run_scope(3)
            self.assertEqual(pin_net(ir_h, 'R1', '1'), pin_net(ir_h, 'R2', '1'))
            self.assertNotEqual(pin_net(ir_h, 'R1', '2'), pin_net(ir_h, 'R2', '2'))
            self.assertNotEqual(pin_net(ir_h, 'R1', '3'), pin_net(ir_h, 'R2', '3'))

            # Flat (1): PA 与 PB 跨页合并；LOCAL_SIG 仍本页独立
            ir_f = run_scope(1)
            self.assertEqual(pin_net(ir_f, 'R1', '1'), pin_net(ir_f, 'R2', '1'))
            self.assertEqual(pin_net(ir_f, 'R1', '3'), pin_net(ir_f, 'R2', '3'))
            self.assertNotEqual(pin_net(ir_f, 'R1', '2'), pin_net(ir_f, 'R2', '2'))

            # Global (2): LOCAL_SIG 也跨页合并
            ir_g = run_scope(2)
            self.assertEqual(pin_net(ir_g, 'R1', '2'), pin_net(ir_g, 'R2', '2'))

    def test_1_5_large_schematic_connectivity_performance(self):
        with tempfile.TemporaryDirectory() as folder:
            sch_path = Path(folder) / 'large_1200.SchDoc'
            s = schdoc.Sheet((15000, 10000))
            for i in range(1200):
                row, col = divmod(i, 40)
                x = 100 + col * 100
                y = 100 + row * 100
                p = _add_part_with_des(s, f'R{i + 1}', x, y, lib_ref='RES')
                _add_pin(s, p, '1', '1', x - 10, y, direction=2)
                _add_pin(s, p, '2', '2', x + 10, y, direction=0)
                s.wire((x - 40, y), (x - 20, y))
                s.label(x - 30, y, f'N{i}')
            _save_records(sch_path, s.records)

            t0 = time.monotonic()
            parsed = design_ingest._extract_schdoc_file(sch_path)
            elapsed = time.monotonic() - t0
            self.assertEqual(len(parsed['components']), 1200)
            self.assertLess(elapsed, 2.0, f'1200 器件离线解析耗时过慢：{elapsed:.2f}s')

    def test_1_6_offline_vs_protel_netlist_pin_by_pin_match(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            top = schdoc.Sheet((600, 400))
            sa = top.add(15, XSIZE=120, YSIZE=80, **{'LOCATION.X': 60, 'LOCATION.Y': 280})
            top.add(32, OWNERINDEX=sa - 1, TEXT='SubA')
            top.add(33, OWNERINDEX=sa - 1, TEXT='SubA.SchDoc')
            top.add(16, OWNERINDEX=sa - 1, NAME='OUT_A', SIDE=1, DISTANCEFROMTOP=2, DISTANCEFROMTOP_FRAC1=0, IOTYPE=1)
            sb = top.add(15, XSIZE=120, YSIZE=80, **{'LOCATION.X': 260, 'LOCATION.Y': 280})
            top.add(32, OWNERINDEX=sb - 1, TEXT='SubB')
            top.add(33, OWNERINDEX=sb - 1, TEXT='SubB.SchDoc')
            top.add(16, OWNERINDEX=sb - 1, NAME='IN_B', SIDE=0, DISTANCEFROMTOP=2, DISTANCEFROMTOP_FRAC1=0, IOTYPE=2)
            top.wire((180, 260), (260, 260))
            _save_records(d / 'Top.SchDoc', top.records)

            sub_a = schdoc.Sheet((500, 300))
            ua = _add_part_with_des(sub_a, 'U1', 150, 150, lib_ref='OPAMP', current_part=1)
            _add_pin(sub_a, ua, '1', 'OUTA', 160, 150, direction=0, part_id=1)
            _add_pin(
                sub_a,
                ua,
                '8',
                'VCC',
                150,
                160,
                direction=1,
                part_id=0,
                flags_extra=4,
                electrical=7,
                connect_to='VCC_5V',
            )
            _add_pin(sub_a, ua, '4', 'GND', 150, 140, direction=3, part_id=0, flags_extra=4, electrical=7)
            # B 部件幽灵脚应被忽略
            _add_pin(sub_a, ua, '7', 'OUTB', 160, 120, direction=0, part_id=2)
            sub_a.wire((170, 150), (220, 150))
            sub_a.port(220, 150, 'OUT_A', width=60)
            _save_records(d / 'SubA.SchDoc', sub_a.records)

            sub_b = schdoc.Sheet((500, 300))
            ub = _add_part_with_des(sub_b, 'U1', 150, 150, lib_ref='OPAMP', current_part=2)
            _add_pin(sub_b, ub, '7', 'OUTB', 160, 150, direction=0, part_id=2)
            _add_pin(sub_b, ub, '6', 'INB-', 140, 150, direction=2, part_id=2)
            nt = _add_part_with_des(sub_b, 'NT1', 300, 150, lib_ref='NET_TIE', component_type=2)
            _add_pin(sub_b, nt, '1', '1', 290, 150, direction=2)
            _add_pin(sub_b, nt, '2', '2', 310, 150, direction=0)
            sub_b.wire((70, 150), (130, 150))
            sub_b.port(10, 150, 'IN_B', width=60)
            sub_b.wire((170, 150), (230, 150))
            sub_b.label(180, 150, 'B_OUT')
            sub_b.wire((240, 150), (280, 150))
            sub_b.label(250, 150, 'GND')
            sub_b.wire((320, 150), (360, 150))
            sub_b.label(330, 150, 'AGND')
            _save_records(d / 'SubB.SchDoc', sub_b.records)

            prj = d / 'Ref.PrjPcb'
            prj.write_text(
                '[Design]\nNetIdentifierScope=3\n\n'
                '[Document1]\nDocumentPath=Top.SchDoc\n'
                '[Document2]\nDocumentPath=SubA.SchDoc\n'
                '[Document3]\nDocumentPath=SubB.SchDoc\n',
                encoding='utf-8',
            )
            protel = d / 'Ref.NET'
            protel.write_text(
                '[\nU1\nSOIC-8\nOPAMP\n\n]\n[\nNT1\nNETTIE\nNT\n\n]\n'
                '(\nLINK_AB\nU1-1\nU1-6\n)\n'
                '(\nVCC_5V\nU1-8\n)\n'
                '(\nGND\nU1-4\nNT1-1\n)\n'
                '(\nAGND\nNT1-2\n)\n'
                '(\nB_OUT\nU1-7\n)\n',
                encoding='utf-8',
            )
            ir_off = design_ingest.ingest_schdoc_or_prj(prj)
            ir_net = design_ingest.ingest_protel_and_bom(protel)
            off_map = {f'{c["ref"]}.{p["number"]}': p['net'] for c in ir_off['components'] for p in c['pins']}
            net_map = {f'{c["ref"]}.{p["number"]}': p['net'] for c in ir_net['components'] for p in c['pins']}
            cmp_res = compare_pin_nets.compare(net_map, off_map)
            self.assertTrue(cmp_res['match'], cmp_res)

    # ============================================================== 模块 2
    def test_2_1_voltage_domain_propagation_custom_net_names(self):
        parts = [
            _make_simple_part(
                'F1',
                [('1', '1', 'passive', '+400V'), ('2', '2', 'passive', 'NODE_FUSED')],
                kind='FUSE',
                vr='600V',
                cr='30A',
            ),
            _make_simple_part(
                'R_ZERO',
                [('1', '1', 'passive', 'NODE_FUSED'), ('2', '2', 'passive', 'HVDC_NODE1')],
                kind='R',
                value='0.005',
                vr='500V',
                pr='2W',
            ),
            _make_simple_part(
                'K1',
                [
                    ('1', 'COIL+', 'passive', 'COIL_P'),
                    ('2', 'COIL-', 'passive', 'COIL_N'),
                    ('3', 'NO1', 'passive', 'HVDC_NODE1'),
                    ('4', 'NO2', 'passive', 'MID_SW'),
                ],
                kind='RELAY',
                vr='600V',
                cr='20A',
            ),
            _make_simple_part(
                'C_BAD',
                [('1', '1', 'passive', 'MID_SW'), ('2', '2', 'passive', 'LOW_RET')],
                kind='C',
                value='10uF',
                vr='250V',
            ),
            _make_simple_part(
                'R_DIV',
                [('1', '1', 'passive', 'MID_SW'), ('2', '2', 'passive', 'DIV_TAP')],
                kind='R',
                value='510k',
                vr='200V',
                pr='0.25W',
            ),
            _make_simple_part(
                'C_DIV',
                [('1', '1', 'passive', 'DIV_TAP'), ('2', '2', 'passive', 'LOW_RET')],
                kind='C',
                value='1nF',
                vr='25V',
            ),
            _make_simple_part(
                'T1',
                [
                    ('1', 'P+', 'passive', 'MID_SW'),
                    ('2', 'P-', 'passive', 'LOW_RET'),
                    ('3', 'S+', 'passive', 'FOO_ISO_1'),
                    ('4', 'S-', 'passive', 'FOO_ISO_2'),
                ],
                kind='TRANSFORMER',
                vr='4000Vrms',
                cr='20A',
            ),
            _make_simple_part(
                'C_SEC',
                [('1', '1', 'passive', 'FOO_ISO_1'), ('2', '2', 'passive', 'FOO_ISO_2')],
                kind='C',
                value='10uF',
                vr='50V',
            ),
        ]
        ir = _ir_from_parts(parts, net_domains={'+400V': 'PFC_BUS', 'LOW_RET': 'LV_CTRL'})
        rep = review_engine.review_design(ir)
        derate_refs = {f['refs'] for f in rep['findings'] if f['code'] == 'VOLTAGE_DERATING_FAIL'}
        # 必须通过传播识别 MID_SW 为 PFC_BUS (450V)，抓出 C_BAD 耐压 250V 不足
        self.assertIn('C_BAD', derate_refs, rep['findings'])
        # 分压电阻后 DIV_TAP 与变压器后 FOO_ISO_1 不应被传播为 450V
        self.assertNotIn('C_DIV', derate_refs)
        self.assertNotIn('C_SEC', derate_refs)

    def test_2_2_unclassified_power_net_reported(self):
        parts = [
            _make_simple_part(
                'Q99',
                [
                    ('1', 'D', 'passive', 'MY_UNKNOWN_RAIL'),
                    ('2', 'S', 'passive', 'MY_UNKNOWN_RET'),
                    ('3', 'KS', 'passive', 'DRV_Q99_KS'),
                    ('4', 'G', 'passive', 'DRV_Q99_G'),
                ],
                kind='SIC_MOSFET',
                vr='1200V',
                cr='60A',
            ),
        ]
        ir = _ir_from_parts(parts)
        rep = review_engine.review_design(ir)
        codes = [f for f in rep['findings'] if f['code'] == 'UNCLASSIFIED_POWER_NET']
        self.assertTrue(any('MY_UNKNOWN_RAIL' in f['nets'] for f in codes), rep['findings'])
        self.assertTrue(all(f['severity'] == '必改' for f in codes))

    # ============================================================== 模块 3
    def _base_driver_parts(
        self,
        *,
        add_vee_src=True,
        add_vee_cap=True,
        clamp_net='DRV_Q1_G',
        add_desat_diode=True,
        add_desat_cap=True,
        rgs_return='DRV_Q1_KS',
        rg_src='DRV_Q1_OUT',
    ):
        parts = [
            _make_simple_part(
                'Q1',
                [
                    ('1', 'D', 'passive', 'HV_BUS_P'),
                    ('2', 'S', 'passive', 'PFC_SW'),
                    ('3', 'KS', 'passive', 'DRV_Q1_KS'),
                    ('4', 'G', 'passive', 'DRV_Q1_G'),
                ],
                kind='SIC_MOSFET',
                vr='1200V',
                cr='60A',
            ),
            _make_simple_part(
                'U1',
                [
                    ('1', 'VCC1', 'power', 'VCC_5V'),
                    ('2', 'IN+', 'input', 'PWM_Q1'),
                    ('5', 'GND1', 'power', 'DGND'),
                    ('6', 'VCC2', 'power', 'DRV_Q1_VCC2'),
                    ('7', 'OUT', 'output', 'DRV_Q1_OUT'),
                    ('8', 'CLAMP', 'bidirectional', clamp_net),
                    ('9', 'DESAT', 'input', 'DRV_Q1_DESAT'),
                    ('10', 'VEE2', 'power', 'DRV_Q1_VEE2'),
                    ('11', 'GND2', 'power', 'DRV_Q1_KS'),
                ],
                kind='ISO_DRIVER',
                vr='5700Vrms',
                cr='10A',
                role='isolator',
            ),
            _make_simple_part(
                'C_VCC1',
                [('1', '1', 'passive', 'VCC_5V'), ('2', '2', 'passive', 'DGND')],
                kind='C',
                value='100nF',
                vr='50V',
            ),
            _make_simple_part(
                'C_VCC2',
                [('1', '1', 'passive', 'DRV_Q1_VCC2'), ('2', '2', 'passive', 'DRV_Q1_KS')],
                kind='C',
                value='1uF',
                vr='50V',
            ),
            _make_simple_part(
                'R_G',
                [('1', '1', 'passive', rg_src), ('2', '2', 'passive', 'DRV_Q1_G')],
                kind='R',
                value='5.1',
                vr='200V',
                pr='0.25W',
            ),
            _make_simple_part(
                'R_GS',
                [('1', '1', 'passive', 'DRV_Q1_G'), ('2', '2', 'passive', rgs_return)],
                kind='R',
                value='10k',
                vr='150V',
                pr='0.125W',
            ),
        ]
        if add_vee_src:
            parts.append(
                _make_simple_part(
                    'PS1',
                    [
                        ('1', 'VIN', 'power', 'VCC_12V'),
                        ('2', 'GND', 'power', 'DGND'),
                        ('3', 'VP', 'power', 'DRV_Q1_VCC2'),
                        ('4', 'COM', 'power', 'DRV_Q1_KS'),
                        ('5', 'VN', 'power', 'DRV_Q1_VEE2'),
                    ],
                    kind='component',
                    role='iso_psu',
                    vr='5000Vrms',
                )
            )
        if add_vee_cap:
            parts.append(
                _make_simple_part(
                    'C_VEE',
                    [('1', '1', 'passive', 'DRV_Q1_VEE2'), ('2', '2', 'passive', 'DRV_Q1_KS')],
                    kind='C',
                    value='1uF',
                    vr='50V',
                )
            )
        if add_desat_diode:
            parts.append(
                _make_simple_part(
                    'D_DES',
                    [('1', 'A', 'passive', 'DRV_Q1_DESAT'), ('2', 'K', 'passive', 'HV_BUS_P')],
                    kind='DIODE',
                    vr='1200V',
                    cr='1A',
                )
            )
        if add_desat_cap:
            parts.append(
                _make_simple_part(
                    'C_BLK',
                    [('1', '1', 'passive', 'DRV_Q1_DESAT'), ('2', '2', 'passive', 'DRV_Q1_KS')],
                    kind='C',
                    value='100pF',
                    vr='50V',
                )
            )
        return parts

    def test_3_1_vee2_requires_negative_source_and_decoupling(self):
        rep_no_src = review_engine.review_design(_ir_from_parts(self._base_driver_parts(add_vee_src=False)))
        self.assertIn('DRV_VEE2_NO_SOURCE', {f['code'] for f in rep_no_src['findings']})
        rep_no_cap = review_engine.review_design(_ir_from_parts(self._base_driver_parts(add_vee_cap=False)))
        self.assertIn('DRV_VEE2_NO_DECOUPLING', {f['code'] for f in rep_no_cap['findings']})
        rep_ok = review_engine.review_design(_ir_from_parts(self._base_driver_parts()))
        bad_codes = {f['code'] for f in rep_ok['findings']} & {'DRV_VEE2_NO_SOURCE', 'DRV_VEE2_NO_DECOUPLING'}
        self.assertFalse(bad_codes, bad_codes)

    def test_3_2_clamp_must_connect_directly_to_gate(self):
        rep_bad = review_engine.review_design(_ir_from_parts(self._base_driver_parts(clamp_net='DRV_Q1_OUT')))
        self.assertIn('DRV_CLAMP_NOT_DIRECT_TO_GATE', {f['code'] for f in rep_bad['findings']})
        rep_ok = review_engine.review_design(_ir_from_parts(self._base_driver_parts(clamp_net='DRV_Q1_G')))
        self.assertNotIn('DRV_CLAMP_NOT_DIRECT_TO_GATE', {f['code'] for f in rep_ok['findings']})

    def test_3_3_desat_diode_blanking_or_hw_ocp(self):
        rep_no_d = review_engine.review_design(_ir_from_parts(self._base_driver_parts(add_desat_diode=False)))
        self.assertIn('DRV_DESAT_INCOMPLETE', {f['code'] for f in rep_no_d['findings']})
        rep_no_c = review_engine.review_design(_ir_from_parts(self._base_driver_parts(add_desat_cap=False)))
        self.assertIn('DRV_DESAT_INCOMPLETE', {f['code'] for f in rep_no_c['findings']})
        rep_ok = review_engine.review_design(_ir_from_parts(self._base_driver_parts()))
        self.assertNotIn('DRV_DESAT_INCOMPLETE', {f['code'] for f in rep_ok['findings']})

    def test_3_4_rg_and_rgs_exact_topology(self):
        rep_rgs = review_engine.review_design(_ir_from_parts(self._base_driver_parts(rgs_return='PFC_SW')))
        self.assertIn('DRV_RGS_TOPOLOGY_ERROR', {f['code'] for f in rep_rgs['findings']})
        rep_rg = review_engine.review_design(_ir_from_parts(self._base_driver_parts(rg_src='UNRELATED_NET')))
        self.assertIn('DRV_RG_TOPOLOGY_ERROR', {f['code'] for f in rep_rg['findings']})

    def test_3_5_good_plan_covers_all_12_mosfets(self):
        ir = design_ingest.ingest_auto(GOOD_7KW)
        q_refs = {
            c['ref']
            for c in ir['components']
            if str(c.get('kind', '')).upper() in ('SIC_MOSFET', 'MOSFET_4P', 'MOSFET')
        }
        self.assertEqual(
            len(q_refs),
            12,
            f'预期 12 颗 MOSFET（PFC 4 + CLLC 原边 4 + 副边 SR 4），实际 {sorted(q_refs)}',
        )

    # ============================================================== 模块 4
    def test_4_1_good_plan_has_zero_single_pin_nets_and_near_zero_suggest(self):
        ir = design_ingest.ingest_auto(GOOD_7KW)
        params = json.loads(PARAMS_7KW.read_text(encoding='utf-8'))
        rep = review_engine.review_design(ir, params_doc=params)
        self.assertEqual(rep['summary']['must_fix'], 0, rep['findings'])
        self.assertEqual(rep['summary']['suggest'], 0, rep['findings'])
        singles = [f for f in rep['findings'] if f['code'] in ('SINGLE_PIN_NET', 'SINGLE_PIN_CRITICAL_NET')]
        self.assertEqual(singles, [], singles)

    def test_4_2_single_pin_severity_escalation(self):
        parts = [
            _make_simple_part(
                'R_HV',
                [('1', '1', 'passive', 'HV_BUS_ONLY'), ('2', '2', 'passive', 'PGND_PFC')],
                kind='R',
                vr='1000V',
                pr='1W',
            ),
            _make_simple_part(
                'R_PWM',
                [('1', '1', 'passive', 'PWM_SOLO'), ('2', '2', 'passive', 'DGND')],
                kind='R',
                vr='50V',
                pr='0.1W',
            ),
            _make_simple_part(
                'R_LED',
                [('1', '1', 'passive', 'LED_AUX'), ('2', '2', 'passive', 'DGND')],
                kind='R',
                vr='50V',
                pr='0.1W',
            ),
            _make_simple_part(
                'R_NOERC',
                [('1', '1', 'passive', 'PWM_EXEMPT'), ('2', '2', 'passive', 'DGND')],
                kind='R',
                vr='50V',
                pr='0.1W',
            ),
        ]
        ir = _ir_from_parts(parts, no_erc=[{'ref': 'R_NOERC', 'pin': '1', 'net': 'PWM_EXEMPT'}])
        rep = review_engine.review_design(ir)
        crit = {f['nets'] for f in rep['findings'] if f['code'] == 'SINGLE_PIN_CRITICAL_NET'}
        self.assertIn('HV_BUS_ONLY', crit)
        self.assertIn('PWM_SOLO', crit)
        self.assertNotIn('PWM_EXEMPT', crit)
        norm = {f['nets'] for f in rep['findings'] if f['code'] == 'SINGLE_PIN_NET'}
        self.assertIn('LED_AUX', norm)

    def test_4_3_y_cap_touch_current_formula_configurable(self):
        cfg_def = review_config.load_config()
        lim_def = review_config.calc_y_cap_limit(cfg_def)
        self.assertAlmostEqual(lim_def['max_total_nf'], 33.76, delta=0.5)
        self.assertIn('2*pi', lim_def['formula'].replace(' ', ''))

        with tempfile.TemporaryDirectory() as folder:
            cfg_p = Path(folder) / 'cfg.json'
            cfg_p.write_text(
                json.dumps({'y_cap_calc': {'touch_current_limit_ma': 0.75, 'grid_freq_hz': 60.0}}),
                encoding='utf-8',
            )
            cfg_c = review_config.load_config(cfg_p)
            lim_c = review_config.calc_y_cap_limit(cfg_c)
            self.assertAlmostEqual(lim_c['max_total_nf'], 6.03, delta=0.3)

    # ============================================================== 模块 5
    def test_5_1_pcb_calc_and_review_share_single_spacing_source(self):
        src = pcb_calc.default_isolation_spacings()
        self.assertEqual(
            pcb_review.DEFAULT_PCB_CONFIG['isolation_clearance_mm'],
            {k: v['ref_clearance_mm'] for k, v in src.items()},
        )
        self.assertEqual(
            pcb_review.DEFAULT_PCB_CONFIG['isolation_creepage_mm'],
            {k: v['ref_creepage_mm'] for k, v in src.items()},
        )
        self.assertGreaterEqual(src['PRI_HV__SEC_HV']['ref_creepage_mm'], 15.0)
        with tempfile.TemporaryDirectory() as folder:
            dru = Path(folder) / 'hv.kicad_dru'
            pcb_calc.export_kicad_dru(dru)
            text = dru.read_text(encoding='utf-8')
            self.assertIn(f'{src["PRI_HV__SEC_HV"]["ref_creepage_mm"]:g}mm', text)
            self.assertIn(f'{src["PRI_HV__SEC_HV"]["ref_clearance_mm"]:g}mm', text)

    def test_5_2_iec_60664_1_table_interpolation_and_uimp_clearance(self):
        r750 = pcb_calc.clearance_creepage_ref(750, pollution_degree=2, cti_group='IIIA', reinforced=True, ovc='II')
        self.assertAlmostEqual(r750['ref_creepage_mm'], 15.0, delta=0.05)
        self.assertIn('IEC 60664-1', r750['standard_ref'])
        self.assertIn('u_imp_kv', r750)
        # 材料组 I 爬电 < IIIA
        r750_i = pcb_calc.clearance_creepage_ref(750, pollution_degree=2, cti_group='I', reinforced=True, ovc='II')
        self.assertLess(r750_i['ref_creepage_mm'], r750['ref_creepage_mm'])
        # 海拔 4000m 电气间隙须大于 2000m
        r_alt = pcb_calc.clearance_creepage_ref(750, pollution_degree=2, altitude_m=4000, reinforced=True, ovc='II')
        self.assertGreater(r_alt['ref_clearance_mm'], r750['ref_clearance_mm'])

    # ============================================================== 模块 6
    def test_6_1_offline_sweep_marks_estimated_not_true(self):
        with tempfile.TemporaryDirectory() as folder:
            out = psim_sweep.run_sweep_matrix(folder, max_cases=4)
            self.assertFalse(out['native_mode'])
            for r in out['results']:
                self.assertEqual(r['sim_ok'], 'estimated')
                self.assertNotIsInstance(r['sim_ok'], bool)
            self.assertTrue(Path(out['efficiency_plot']).is_file())
            svg_text = Path(out['efficiency_plot']).with_suffix('.svg').read_text(encoding='utf-8')
            self.assertIn('估算', svg_text)
            self.assertIn('非仿真', svg_text)

    def test_6_2_and_6_3_fixed_losses_and_sic_sr_model(self):
        l20 = psim_thermal.summarize_charger_7kw_losses(p_out_w=1400.0, v_ac_rms=220.0, v_out=500.0)
        l50 = psim_thermal.summarize_charger_7kw_losses(p_out_w=3500.0, v_ac_rms=220.0, v_out=500.0)
        self.assertLess(l20['efficiency_est_pct'], l50['efficiency_est_pct'], '20% 负载效率应低于 50% 负载效率')
        totals = l50['totals_w']
        for key in ('fixed_aux_fan_drv_core', 'emi_and_relay', 'pfc_lf_2x', 'bus_cap_esr', 'cllc_sec_sr_4x'):
            self.assertIn(key, totals)
            self.assertGreater(totals[key], 0.0)

    def test_6_4_input_current_32a_derating(self):
        with tempfile.TemporaryDirectory() as folder:
            out = psim_sweep.run_sweep_matrix(folder)
            self.assertEqual(out['case_count'], 36)
            for r in out['results']:
                self.assertLessEqual(r['i_in_rms_a'], 32.05, r)
            c176 = next(
                r for r in out['results'] if r['vac_rms'] == 176.0 and r['vout_v'] == 500.0 and r['load_pct'] == 100.0
            )
            c220 = next(
                r for r in out['results'] if r['vac_rms'] == 220.0 and r['vout_v'] == 500.0 and r['load_pct'] == 100.0
            )
            c264 = next(
                r for r in out['results'] if r['vac_rms'] == 264.0 and r['vout_v'] == 500.0 and r['load_pct'] == 100.0
            )
            self.assertTrue(c176['input_derated'])
            self.assertLess(c176['p_out_w'], 6500.0)
            self.assertTrue(c220['input_derated'])
            self.assertLess(c220['p_out_w'], 7000.0)
            self.assertFalse(c264['input_derated'])
            self.assertEqual(c264['p_out_w'], 7000.0)

    def test_6_5_cli_sweep_accepts_count_flag(self):
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run(
                [sys.executable, str(PSIM / 'native_psim.py'), 'sweep', folder, '--count', '4'],
                capture_output=True,
                check=False,
            )
            self.assertEqual(done.returncode, 0, done.stderr.decode('utf-8', errors='replace'))
            data = json.loads(done.stdout.decode('utf-8'))
            self.assertEqual(data['case_count'], 4)

    # ============================================================== v2.1.1 深度加固
    def test_v211_flat_dump_netpin_matching(self):
        with tempfile.TemporaryDirectory() as folder:
            dump = Path(folder) / 'dump.txt'
            dump.write_text(
                '\n'.join(
                    [
                        'META|FLATTENED|True',
                        'DOC|0|C:/p/S1.SchDoc|S1.SchDoc',
                        'DOC|1|C:/p/S2.SchDoc|S2.SchDoc',
                        'COMP|S1.SchDoc|R1|RES|0805|Lib|Resistor',
                        'COMP|S2.SchDoc|R2|RES|0805|Lib|Resistor',
                        'NETPIN|FLAT|SIG_CROSS|R1|1|1|4',
                        'NETPIN|FLAT|SIG_CROSS|R2|1|1|4',
                    ]
                ),
                encoding='utf-16',
            )
            ir = design_ingest.ingest_native_dump(dump)
            by_ref = {c['ref']: c for c in ir['components']}
            self.assertEqual(by_ref['R1']['sheet'], 'S1')
            self.assertEqual(by_ref['R2']['sheet'], 'S2')
            self.assertEqual([p['net'] for p in by_ref['R1']['pins']], ['SIG_CROSS'])
            self.assertEqual([p['net'] for p in by_ref['R2']['pins']], ['SIG_CROSS'])

    def test_v211_hierarchy_mode_parsing(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            for sname, ref in (('SheetA', 'R1'), ('SheetB', 'R2')):
                s = schdoc.Sheet((400, 300))
                r = s.add(1, LIBREFERENCE='RES', **{'LOCATION.X': 160, 'LOCATION.Y': 150, 'CURRENTPARTID': 1})
                s.add(34, OWNERINDEX=r - 1, TEXT=ref, **{'LOCATION.X': 150, 'LOCATION.Y': 165})
                _add_pin(s, r, '1', '1', 150, 150, direction=2)
                _add_pin(s, r, '2', '2', 170, 150, direction=0)
                s.wire((100, 150), (140, 150))
                s.label(100, 150, 'SIG_SHARED')
                s.save(p / f'{sname}.SchDoc')
            # AD26 实证：HierarchyMode=2 为 Hierarchical（不跨页合并孤立 Label）
            prj_h = p / 'H.PrjPcb'
            prj_h.write_text(
                '[Design]\nVersion=1.0\nHierarchyMode=2\n\n'
                '[Document1]\nDocumentPath=SheetA.SchDoc\n\n'
                '[Document2]\nDocumentPath=SheetB.SchDoc\n',
                encoding='utf-8',
            )
            ir_h = design_ingest.ingest_schdoc_or_prj(prj_h)
            nets_h = {c['ref']: {pn['number']: pn['net'] for pn in c['pins']} for c in ir_h['components']}
            self.assertNotEqual(nets_h['R1']['1'], nets_h['R2']['1'])
            # AD26 实证：HierarchyMode=3 为 Global（跨页合并同名 Label）
            prj_g = p / 'G.PrjPcb'
            prj_g.write_text(
                '[Design]\nVersion=1.0\nHierarchyMode=3\n\n'
                '[Document1]\nDocumentPath=SheetA.SchDoc\n\n'
                '[Document2]\nDocumentPath=SheetB.SchDoc\n',
                encoding='utf-8',
            )
            ir_g = design_ingest.ingest_schdoc_or_prj(prj_g)
            nets_g = {c['ref']: {pn['number']: pn['net'] for pn in c['pins']} for c in ir_g['components']}
            self.assertEqual(nets_g['R1']['1'], nets_g['R2']['1'])

    def test_v211_bus_expansion_and_hierarchical_bus(self):
        self.assertEqual(design_ingest._expand_bus_name('PWM[1..4]'), ['PWM1', 'PWM2', 'PWM3', 'PWM4'])
        self.assertEqual(design_ingest._expand_bus_name('D[3..0]'), ['D3', 'D2', 'D1', 'D0'])
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            top = schdoc.Sheet((600, 400))
            sym = top.add(15, **{'LOCATION.X': 300, 'LOCATION.Y': 260, 'XSIZE': 120, 'YSIZE': 80})
            top.add(32, OWNERINDEX=sym - 1, TEXT='Sub', **{'LOCATION.X': 300, 'LOCATION.Y': 262})
            top.add(33, OWNERINDEX=sym - 1, TEXT='Sub.SchDoc', **{'LOCATION.X': 300, 'LOCATION.Y': 168})
            top.add(16, OWNERINDEX=sym - 1, SIDE=0, DISTANCEFROMTOP=3, NAME='PWM[1..2]', IOTYPE=2)
            # 总线从 (100,230) 到 (300,230)，经 BusEntry 接支线 PWM1、PWM2 到 U1
            top.add(26, LOCATIONCOUNT=2, X1=100, Y1=230, X2=300, Y2=230)
            top.add(37, **{'LOCATION.X': 140, 'LOCATION.Y': 230, 'CORNER.X': 150, 'CORNER.Y': 210})
            top.add(37, **{'LOCATION.X': 200, 'LOCATION.Y': 230, 'CORNER.X': 210, 'CORNER.Y': 210})
            u1 = top.add(1, LIBREFERENCE='MCU', **{'LOCATION.X': 150, 'LOCATION.Y': 150, 'CURRENTPARTID': 1})
            top.add(34, OWNERINDEX=u1 - 1, TEXT='U1', **{'LOCATION.X': 140, 'LOCATION.Y': 170})
            _add_pin(top, u1, '1', 'P1', 150, 170, direction=1)
            _add_pin(top, u1, '2', 'P2', 210, 170, direction=1)
            top.wire((150, 180), (150, 210))
            top.label(150, 200, 'PWM1')
            top.wire((210, 180), (210, 210))
            top.label(210, 200, 'PWM2')
            top.label(180, 230, 'PWM[1..2]')
            top.save(p / 'Top.SchDoc')

            sub = schdoc.Sheet((500, 400))
            sub.add(18, NAME='PWM[1..2]', WIDTH=80, HEIGHT=10, IOTYPE=2, **{'LOCATION.X': 40, 'LOCATION.Y': 200})
            sub.add(26, LOCATIONCOUNT=2, X1=120, Y1=200, X2=300, Y2=200)
            sub.add(37, **{'LOCATION.X': 160, 'LOCATION.Y': 200, 'CORNER.X': 170, 'CORNER.Y': 180})
            sub.add(37, **{'LOCATION.X': 220, 'LOCATION.Y': 200, 'CORNER.X': 230, 'CORNER.Y': 180})
            r1 = sub.add(1, LIBREFERENCE='R', **{'LOCATION.X': 170, 'LOCATION.Y': 140, 'CURRENTPARTID': 1})
            sub.add(34, OWNERINDEX=r1 - 1, TEXT='R1', **{'LOCATION.X': 180, 'LOCATION.Y': 140})
            _add_pin(sub, r1, '1', '1', 170, 160, direction=1)
            r2 = sub.add(1, LIBREFERENCE='R', **{'LOCATION.X': 230, 'LOCATION.Y': 140, 'CURRENTPARTID': 1})
            sub.add(34, OWNERINDEX=r2 - 1, TEXT='R2', **{'LOCATION.X': 240, 'LOCATION.Y': 140})
            _add_pin(sub, r2, '1', '1', 230, 160, direction=1)
            sub.wire((170, 170), (170, 180))
            sub.wire((230, 170), (230, 180))
            sub.label(170, 180, 'PWM1')
            sub.label(230, 180, 'PWM2')
            sub.save(p / 'Sub.SchDoc')

            prj = p / 'Bus.PrjPcb'
            prj.write_text(
                '[Design]\nVersion=1.0\nHierarchyMode=2\n\n'
                '[Document1]\nDocumentPath=Top.SchDoc\n\n'
                '[Document2]\nDocumentPath=Sub.SchDoc\n',
                encoding='utf-8',
            )
            ir = design_ingest.ingest_schdoc_or_prj(prj)
            pm = {f'{c["ref"]}.{pn["number"]}': pn['net'] for c in ir['components'] for pn in c['pins']}
            self.assertEqual(pm['U1.1'], pm['R1.1'], pm)
            self.assertEqual(pm['U1.2'], pm['R2.1'], pm)
            self.assertNotEqual(pm['U1.1'], pm['U1.2'], pm)

    def test_v211_hv_priority_propagation_blocks_lv_pollution(self):
        cfg = review_config.load_config()
        parts = [
            _make_simple_part(
                'R_LV', [('1', '1', 'passive', 'VCC_5V'), ('2', '2', 'passive', 'NODE_MID')], kind='R', value='0'
            ),
            _make_simple_part(
                'F_HV', [('1', '1', 'passive', 'HV_BUS_P'), ('2', '2', 'passive', 'NODE_MID')], kind='FUSE', vr='1000V'
            ),
        ]
        nets = {'VCC_5V': [], 'HV_BUS_P': [], 'NODE_MID': []}
        dmap = review_engine.propagate_voltage_domains(parts, nets, cfg)
        self.assertGreaterEqual(dmap['NODE_MID'][1], 400.0, dmap['NODE_MID'])
        # LV_CTRL 单独不越过功率管污染未知高压节点
        parts_lv = [
            _make_simple_part(
                'Q_X',
                [('1', 'D', 'passive', 'MYSTERY_NODE'), ('2', 'S', 'passive', 'VCC_12V')],
                kind='SIC_MOSFET',
                vr='1200V',
                cr='30A',
            ),
        ]
        dmap_lv = review_engine.propagate_voltage_domains(parts_lv, {'MYSTERY_NODE': [], 'VCC_12V': []}, cfg)
        self.assertNotIn('MYSTERY_NODE', dmap_lv)

    def test_v211_relay_and_mosfet_pin_name_robustness(self):
        # 继电器触点在 1/2 且命名为 COM/NO，线圈在 A1/A2
        k_part = _make_simple_part(
            'K_ALT',
            [
                ('1', 'COM', 'passive', 'NET_A'),
                ('2', 'NO', 'passive', 'NET_B'),
                ('3', 'A1', 'passive', 'COIL_P'),
                ('4', 'A2', 'passive', 'COIL_N'),
            ],
            kind='RELAY',
        )
        edges = review_engine._propagation_edges(k_part)
        self.assertEqual(edges, [('NET_A', 'NET_B')])
        # 3 脚 TO-247 MOSFET：1=G, 2=D, 3=S（无引脚名时不应把 1 误判为漏极）
        q_named = _make_simple_part(
            'Q_STD',
            [('1', 'G', 'passive', 'DRV_G'), ('2', 'D', 'passive', 'HV_D'), ('3', 'S', 'passive', 'HV_S')],
            kind='SIC_MOSFET',
        )
        self.assertEqual(review_engine._propagation_edges(q_named), [('HV_D', 'HV_S')])
        self.assertFalse(review_engine._is_power_pin(q_named, q_named['pins'][0]))
        q_anon3 = _make_simple_part(
            'Q_ANON3',
            [('1', '', 'passive', 'N1'), ('2', '', 'passive', 'N2'), ('3', '', 'passive', 'N3')],
            kind='SIC_MOSFET',
        )
        self.assertFalse(review_engine._is_power_pin(q_anon3, q_anon3['pins'][0]))

    def test_v211_sic_driver_desat_diode_and_rg_rgs_values(self):
        # 1. DESAT 二极管耐压不足
        parts_lv_d = self._base_driver_parts()
        for c in parts_lv_d:
            if c['ref'] == 'D_DES':
                c['voltage_rating'] = '200V'
        codes = {f['code'] for f in review_engine.review_design(_ir_from_parts(parts_lv_d))['findings']}
        self.assertIn('DRV_DESAT_DIODE_VOLTAGE_LOW', codes)
        # 2. DESAT 二极管 A/K 反接
        parts_rev_d = self._base_driver_parts()
        for c in parts_rev_d:
            if c['ref'] == 'D_DES':
                c['pins'] = [
                    {'number': '1', 'name': 'K', 'electrical': 'passive', 'net': 'DRV_Q1_DESAT'},
                    {'number': '2', 'name': 'A', 'electrical': 'passive', 'net': 'HV_BUS_P'},
                ]
        codes = {f['code'] for f in review_engine.review_design(_ir_from_parts(parts_rev_d))['findings']}
        self.assertIn('DRV_DESAT_DIODE_REVERSED', codes)
        # 3. Rg > 200Ω 建议；Rgs < 1kΩ 必改
        parts_val = self._base_driver_parts()
        for c in parts_val:
            if c['ref'] == 'R_G':
                c['value'] = '470'
            elif c['ref'] == 'R_GS':
                c['value'] = '100'
        codes = {f['code'] for f in review_engine.review_design(_ir_from_parts(parts_val))['findings']}
        self.assertIn('DRV_RG_VALUE_ABNORMAL', codes)
        self.assertIn('DRV_RGS_VALUE_TOO_LOW', codes)
        # 4. 硬件 OCP 替代 DESAT 输出提示而不静默跳过
        parts_ocp = self._base_driver_parts(add_desat_diode=False, add_desat_cap=False)
        parts_ocp.append(
            _make_simple_part(
                'U_OCP',
                [('1', 'IN+', 'input', 'I_SNS'), ('2', 'OUT', 'output', 'PWM_FLT_DIS')],
                kind='component',
                role='hw_ocp',
                value='TLV3501',
            )
        )
        codes = {f['code'] for f in review_engine.review_design(_ir_from_parts(parts_ocp))['findings']}
        self.assertNotIn('DRV_DESAT_INCOMPLETE', codes)
        self.assertIn('DRV_DESAT_REPLACED_BY_HW_OCP', codes)

    def test_v211_pcb_slot_must_separate_trace_pair(self):
        base_pcb = {
            'meta': {'name': 'SlotTest'},
            'board': {'width_mm': 120, 'height_mm': 80, 'copper_oz': 2.0},
            'components': [],
            'tracks': [
                {
                    'net': 'HV_BUS_P',
                    'layer': 'Top',
                    'x1_mm': 20,
                    'y1_mm': 40,
                    'x2_mm': 45,
                    'y2_mm': 40,
                    'width_mm': 1.0,
                },
                {'net': 'VOUT_P', 'layer': 'Top', 'x1_mm': 56, 'y1_mm': 40, 'x2_mm': 80, 'y2_mm': 40, 'width_mm': 1.0},
            ],
            'vias': [],
            'slots': [{'x1_mm': 10, 'y1_mm': 10, 'x2_mm': 10, 'y2_mm': 20, 'width_mm': 2.0}],  # 槽在别处，未隔开走线
        }
        rep_far = pcb_review.review_pcb(base_pcb)
        codes_far = {f['code'] for f in rep_far['findings']}
        self.assertIn('PCB_ISOLATION_CLEARANCE_FAIL', codes_far)
        # 槽移至两走线之间 (x=50.5, y=30..50)：边缘距 10mm >= 间隙 8.0mm -> 通过
        base_pcb['slots'] = [{'x1_mm': 50.5, 'y1_mm': 30, 'x2_mm': 50.5, 'y2_mm': 50, 'width_mm': 2.0}]
        rep_ok = pcb_review.review_pcb(base_pcb)
        codes_ok = {f['code'] for f in rep_ok['findings']}
        self.assertNotIn('PCB_ISOLATION_CLEARANCE_FAIL', codes_ok)

    def test_v211_pcb_hv_divider_generic_detection_and_cti_warning(self):
        # PD3 + CTI IIIb + >630V 应返回 cti_warning
        r_warn = pcb_calc.clearance_creepage_ref(750, pollution_degree=3, cti_group='IIIB', reinforced=True)
        self.assertTrue(r_warn.get('cti_warning'))
        # 通用高压分压电阻识别（非 R4/R5/R6）
        pcb_ir = {
            'meta': {'name': 'DivTest'},
            'board': {'width_mm': 120, 'height_mm': 80, 'copper_oz': 2.0},
            'components': [
                {
                    'ref': 'R99',
                    'layer': 'Top',
                    'x_mm': 50,
                    'y_mm': 40,
                    'width_mm': 6,
                    'height_mm': 3,
                    'role': 'hv_divider',
                }
            ],
            'tracks': [
                {
                    'net': 'ADC_VBUS',
                    'layer': 'Bottom',
                    'x1_mm': 40,
                    'y1_mm': 40,
                    'x2_mm': 60,
                    'y2_mm': 40,
                    'width_mm': 0.3,
                }
            ],
            'vias': [],
            'slots': [],
        }
        codes = {f['code'] for f in pcb_review.review_pcb(pcb_ir)['findings']}
        self.assertIn('PCB_HV_DIVIDER_COPPER', codes)

    def test_v211_thermal_loss_magnetizing_current_and_sr_model(self):
        l_high_lm = psim_thermal.summarize_charger_7kw_losses(
            p_out_w=1400.0, v_ac_rms=220.0, v_out=500.0, loss_params={'l_m_h': 200e-6}
        )
        l_low_lm = psim_thermal.summarize_charger_7kw_losses(
            p_out_w=1400.0, v_ac_rms=220.0, v_out=500.0, loss_params={'l_m_h': 40e-6}
        )
        self.assertIn('cllc_sec_sr_mosfet_each', l_high_lm)
        self.assertGreater(l_low_lm['totals_w']['cllc_pri_4x'], l_high_lm['totals_w']['cllc_pri_4x'])
        self.assertLess(l_low_lm['efficiency_est_pct'], l_high_lm['efficiency_est_pct'])
        l_rds = psim_thermal.summarize_charger_7kw_losses(
            p_out_w=7000.0, v_ac_rms=220.0, v_out=500.0, loss_params={'rds_sr_ohm': 0.016}
        )
        l_rds_hi = psim_thermal.summarize_charger_7kw_losses(
            p_out_w=7000.0, v_ac_rms=220.0, v_out=500.0, loss_params={'rds_sr_ohm': 0.064}
        )
        self.assertGreater(l_rds_hi['totals_w']['cllc_sec_sr_4x'], l_rds['totals_w']['cllc_sec_sr_4x'])


if __name__ == '__main__':
    unittest.main()
