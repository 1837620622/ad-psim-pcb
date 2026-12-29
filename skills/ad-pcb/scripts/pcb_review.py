"""工业级 PCB 审板与原理图-PCB 一致性审查引擎（12 维规则 + 板厂预设 + 双栏验证边界）。

规则覆盖（融合 TI PMP22650/UCC21750、Wolfspeed CRD-06600FF10N、Infineon CoolSiC、kicad-check 最佳实践）：
1. 原理图 ↔ PCB 双向一致性（漏件、多件、封装不符）
2. 高压跨隔离域走线间距与隔离铣槽（Slot/Cutout）
3. 隔离器件/变压器底部 Keepout 禁布铜审查（保障 CMTI 与加强绝缘爬电）
4. 大电流网络 IPC-2152 载流线宽与换层并联过孔数审查
5. SiC 驱动距 MOSFET 中心距 & 栅极驱动环路长度（DRV_*_G / DRV_*_KS）
6. 高压分压电阻排下方低压走线警示
7. 大功率 MOSFET / Diode 热过孔配置检查
8. 同层器件外框重叠碰撞 & 器件出板框检查
9. 走线/过孔距板边安全距（普通 vs 高压网络）
10. 过孔焊环（Annular Ring）与 DFM 最小线宽/钻孔检查（支持 4 大板厂预设）
11. 相邻同网走线锐角（<45°）酸蚀陷阱检测
12. 人工复核清单与「本地脚本已证明 vs 客户端/板厂必须复核」双栏声明

底线：审板通过与 DRC 0 error 都不等于可直接投板或通过安规认证。
"""

from collections import defaultdict
import json
import math
from pathlib import Path

from office_export import write_docx, write_xlsx
from pcb_calc import default_isolation_spacings, ipc2152_trace_width_mm, via_current_count

_DEFAULT_SPACINGS = default_isolation_spacings()

# 常见板厂制造能力预设（工程参考基线，下单前须核对板厂最新工艺网页）
FAB_PRESETS = {
    'hv-industrial-2oz': {
        'label': '高压工业级 4L 2oz 默认基线',
        'min_width_mm': 0.20,
        'min_drill_mm': 0.30,
        'min_annular_mm': 0.15,
        'edge_clearance_lv_mm': 0.50,
        'edge_clearance_hv_mm': 2.00,
    },
    'jlcpcb-4l-2oz': {
        'label': 'JLCPCB 4 层 2oz 参考基线',
        'min_width_mm': 0.20,
        'min_drill_mm': 0.30,
        'min_annular_mm': 0.15,
        'edge_clearance_lv_mm': 0.40,
        'edge_clearance_hv_mm': 2.00,
    },
    'jlcpcb-2l': {
        'label': 'JLCPCB 2 层 1oz/2oz 参考基线',
        'min_width_mm': 0.15,
        'min_drill_mm': 0.25,
        'min_annular_mm': 0.125,
        'edge_clearance_lv_mm': 0.30,
        'edge_clearance_hv_mm': 1.50,
    },
    'pcbway-2oz': {
        'label': 'PCBWay 标准 2oz 参考基线',
        'min_width_mm': 0.18,
        'min_drill_mm': 0.30,
        'min_annular_mm': 0.15,
        'edge_clearance_lv_mm': 0.40,
        'edge_clearance_hv_mm': 2.00,
    },
}

DEFAULT_PCB_CONFIG = {
    'isolation_clearance_mm': {k: v['ref_clearance_mm'] for k, v in _DEFAULT_SPACINGS.items()},
    'isolation_creepage_mm': {k: v['ref_creepage_mm'] for k, v in _DEFAULT_SPACINGS.items()},
    'isolation_standard_ref': 'IEC 60664-1:2020 Table F.1 / F.2 / F.4 / A.2 (PD2, CTI IIIa, <=2000m)',
    'high_current_nets': {
        'AC_L': 30.0,
        'AC_N': 30.0,
        'HV_BUS_P': 18.0,
        'PGND_PFC': 18.0,
        'VOUT_P': 20.0,
        'VOUT_N': 20.0,
    },
    'max_driver_to_mosfet_mm': 25.0,
    'max_gate_loop_mm': 25.0,
    'max_decouple_dist_mm': 12.0,
    'dfm_min_width_mm': 0.20,
    'dfm_min_drill_mm': 0.30,
    'dfm_min_annular_mm': 0.15,
    'edge_clearance_lv_mm': 0.50,
    'edge_clearance_hv_mm': 2.00,
    'require_isolation_slot': True,
    'check_isolator_keepout': True,
}

PROVED_LOCALLY = [
    '原理图 ↔ PCB 位号与封装 1:1 双向核对',
    '跨隔离域二维走线投影最小边缘距与隔离槽存在性',
    '隔离器件/变压器底部 Keepout 禁布区穿线/过孔检查',
    '大电流网络最小线宽（IPC-2152 近似）与换层过孔数核查',
    '器件外框重叠碰撞、出板框、过孔焊环与板边安全距',
    'SiC 驱动距离、栅极驱动环路长度与锐角（<45°）检测',
]

MUST_VERIFY_EXTERNALLY = [
    '原生 AD DRC / KiCad DRC 全规则签核（差分等长、阻抗、铜皮避让、泪滴）',
    '实际铺铜填充质量、孤岛死铜、内层回流连续性与平面分割',
    '三维实体干涉（散热冷板、机壳、绝缘垫片、固定螺钉与线束弯折）',
    'IEC 61851 / GB/T 18487 / IEC 60664 正式爬电与电气间隙（含污染等级/CTI）',
    '热仿真/实测温升、EMC/EMI 辐射传导与耐压/漏电流安规测试',
    '贴片厂 CPL 旋转角预览、钢网开口、Gerber/Drill 与 3 个定位 Mark 点',
]

FINDING_HEADERS = ['序号', '等级', '层/区域', '位号', '网络', '问题', '依据', '修改建议', '判定方式']


def _seg_dist(a, b, c, d):
    """两条二维线段最短距离（相交时为 0）。"""
    if _segments_intersect(a, b, c, d):
        return 0.0

    def point_to_seg(p, s1, s2):
        px, py = p
        x1, y1 = s1
        x2, y2 = s2
        dx, dy = x2 - x1, y2 - y1
        if dx == 0 and dy == 0:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
        return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))

    return min(point_to_seg(a, c, d), point_to_seg(b, c, d), point_to_seg(c, a, b), point_to_seg(d, a, b))


def _segments_intersect(p1, p2, q1, q2):
    """判定两条二维线段是否相交（用于判断机械隔离槽是否真正隔开跨带走线）。"""

    def orient(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    def on_seg(o, a, b):
        return (
            min(o[0], b[0]) - 1e-6 <= a[0] <= max(o[0], b[0]) + 1e-6
            and min(o[1], b[1]) - 1e-6 <= a[1] <= max(o[1], b[1]) + 1e-6
        )

    o1, o2 = orient(p1, p2, q1), orient(p1, p2, q2)
    o3, o4 = orient(q1, q2, p1), orient(q1, q2, p2)
    if (o1 > 1e-9 and o2 < -1e-9 or o1 < -1e-9 and o2 > 1e-9) and (
        o3 > 1e-9 and o4 < -1e-9 or o3 < -1e-9 and o4 > 1e-9
    ):
        return True
    if abs(o1) <= 1e-9 and on_seg(p1, q1, p2):
        return True
    if abs(o2) <= 1e-9 and on_seg(p1, q2, p2):
        return True
    if abs(o3) <= 1e-9 and on_seg(q1, p1, q2):
        return True
    return bool(abs(o4) <= 1e-9 and on_seg(q1, p2, q2))


def _slot_separates(a, b, c, d, slots, width1=0.0, width2=0.0):
    """判断物理隔离槽是否真正横跨在线段 ab 与 cd 的隔离带之间。

    仅当槽同时满足：(1) 走向横切隔离带（与两线最短连线方向近似垂直）；(2) 与最短隔离连线相交；
    (3) 沿槽方向覆盖两条走线（含线宽）的投影并两侧留有余量，才认定该槽切断了爬电路径。
    小圆点槽、与走线平行的槽或只覆盖一小段的槽一律不算。
    """
    if not slots:
        return False

    def closest_points():
        def proj(p, s1, s2):
            dx, dy = s2[0] - s1[0], s2[1] - s1[1]
            den = dx * dx + dy * dy
            if den == 0:
                return s1
            t = max(0.0, min(1.0, ((p[0] - s1[0]) * dx + (p[1] - s1[1]) * dy) / den))
            return (s1[0] + t * dx, s1[1] + t * dy)

        cands = [(p, proj(p, c, d)) for p in (a, b)] + [(p, proj(p, a, b)) for p in (c, d)]
        return min(cands, key=lambda t: math.hypot(t[0][0] - t[1][0], t[0][1] - t[1][1]))

    p_m, q_m = closest_points()
    gx, gy = q_m[0] - p_m[0], q_m[1] - p_m[1]
    glen = math.hypot(gx, gy)
    if glen < 1e-6:
        return False
    ux, uy = gx / glen, gy / glen

    def span_of(p1, p2, half_w, vx, vy):
        t1 = p1[0] * vx + p1[1] * vy
        t2 = p2[0] * vx + p2[1] * vy
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        length = math.hypot(dx, dy)
        # 线宽只在线段法向方向扩展：与隔槽方向平行的走线沿线方向不额外加宽
        ext = abs(half_w) if length < 1e-9 else abs((-dy / length) * vx + (dx / length) * vy) * abs(half_w)
        return min(t1, t2) - ext, max(t1, t2) + ext

    for s in slots:
        sx1, sy1 = float(s.get('x1_mm', 0.0)), float(s.get('y1_mm', 0.0))
        sx2, sy2 = float(s.get('x2_mm', 0.0)), float(s.get('y2_mm', 0.0))
        sx, sy = sx2 - sx1, sy2 - sy1
        slen = math.hypot(sx, sy)
        if slen < 1e-6:
            continue
        vx, vy = sx / slen, sy / slen
        # (1) 横切：槽走向与最短隔离连线近似垂直（±30° 内）
        if abs(ux * vx + uy * vy) > 0.5:
            continue
        # (2) 槽中心线必须与最短隔离连线相交
        if not _segments_intersect(p_m, q_m, (sx1, sy1), (sx2, sy2)):
            continue
        # (3) 沿槽方向须覆盖两条走线（含线宽）的投影范围并两侧留有余量
        margin = max(1.0, 0.5 * float(s.get('width_mm', 0.0) or 0.0))
        s_proj = (sx1 * vx + sy1 * vy, sx2 * vx + sy2 * vy)
        s_lo, s_hi = min(s_proj), max(s_proj)
        e1 = span_of(a, b, width1 * 0.5, vx, vy)
        e2 = span_of(c, d, width2 * 0.5, vx, vy)
        t_lo, t_hi = min(e1[0], e2[0]), max(e1[1], e2[1])
        if s_lo > t_lo - margin + 1e-9 or s_hi < t_hi + margin - 1e-9:
            continue
        return True
    return False


def _parse_ohms(val):
    import re as _re

    s = str(val or '').strip().upper().replace('Ω', '').replace('OHM', '').replace(' ', '')
    if not s:
        return None
    # 科学计数法或带单位后缀：1e6 / 4.7e3 / 4.7k / 470R / 1M
    m = _re.fullmatch(r'([+-]?(?:\d+\.?\d*|\.\d+)(?:E[+-]?\d+)?)([KMRG]?)', s)
    if m:
        v = float(m.group(1))
        return v * {'M': 1e6, 'K': 1e3, 'G': 1e9}.get(m.group(2), 1.0)
    # 工程缩写：4k7 / 2M2 / 10R5
    m = _re.fullmatch(r'(\d+)([KMR])(\d+)', s)
    if m:
        return float(f'{m.group(1)}.{m.group(3)}') * {'M': 1e6, 'K': 1e3, 'R': 1.0}[m.group(2)]
    m = _re.search(r'(\d+(?:\.\d+)?)\s*(M|K|R)?', s)
    if not m:
        return None
    v = float(m.group(1))
    u = m.group(2) or ''
    if u == 'M':
        return v * 1e6
    if u == 'K':
        return v * 1e3
    return v


def _seg_intersects_rect(a, b, rx1, ry1, rx2, ry2):
    """二维线段是否穿过矩形（Liang–Barsky 精确裁剪，含端点落在边界或内部）。"""
    x1, y1 = a
    x2, y2 = b
    dx, dy = x2 - x1, y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x1 - rx1), (dx, rx2 - x1), (-dy, y1 - ry1), (dy, ry2 - y1)):
        if abs(p) < 1e-12:
            if q < 0:
                return False
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return False
                t0 = max(t0, r)
            else:
                if r < t0:
                    return False
                t1 = min(t1, r)
    return t0 <= t1


def _dist_comp(a, b):
    return math.hypot(a.get('x_mm', 0.0) - b.get('x_mm', 0.0), a.get('y_mm', 0.0) - b.get('y_mm', 0.0))


def _effective_bbox_mm(comp, default_w=4.0, default_h=4.0):
    """按器件 rotation 计算轴对齐外包络尺寸 (eff_w, eff_h)。"""
    w = float(comp.get('width_mm', default_w))
    h = float(comp.get('height_mm', default_h))
    rot = float(comp.get('rotation', 0.0) or 0.0)
    if abs(rot) < 1e-6:
        return w, h
    rad = math.radians(rot)
    c, s = abs(math.cos(rad)), abs(math.sin(rad))
    return w * c + h * s, w * s + h * c


def _zone_of_net(net, net_zones):
    if net in net_zones:
        return net_zones[net]
    u = str(net or '').upper()
    if any(k in u for k in ('VCC', 'VDD', 'DGND', 'AGND', 'PWM', 'CAN', 'ADC', 'SNS_', 'SENSE_')):
        return 'LV_CTRL'
    if any(k in u for k in ('VOUT', 'SEC_', 'BAT_')):
        return 'SEC_HV'
    if any(k in u for k in ('AC_', 'ACIN', 'L_IN', 'N_IN')):
        return 'AC_IN'
    if any(k in u for k in ('BUS', 'PFC', 'PRI_', 'PGND')):
        return 'PRI_HV'
    if u in ('PE', 'EARTH', 'FG'):
        return 'PE'
    return ''


def review_pcb(pcb_ir, *, sch_components=None, config_path=None, fab_preset='hv-industrial-2oz'):
    cfg = dict(DEFAULT_PCB_CONFIG)
    if fab_preset and fab_preset in FAB_PRESETS:
        fp = FAB_PRESETS[fab_preset]
        cfg['dfm_min_width_mm'] = fp['min_width_mm']
        cfg['dfm_min_drill_mm'] = fp['min_drill_mm']
        cfg['dfm_min_annular_mm'] = fp['min_annular_mm']
        cfg['edge_clearance_lv_mm'] = fp['edge_clearance_lv_mm']
        cfg['edge_clearance_hv_mm'] = fp['edge_clearance_hv_mm']
    if config_path:
        custom = json.loads(Path(config_path).read_text(encoding='utf-8-sig'))
        for k, v in custom.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k] = dict(cfg[k], **v)
            else:
                cfg[k] = v

    comps = pcb_ir.get('components') or []
    tracks = pcb_ir.get('tracks') or []
    vias = pcb_ir.get('vias') or []
    slots = pcb_ir.get('slots') or []
    net_zones = pcb_ir.get('net_zones') or {}
    board = pcb_ir.get('board') or {}
    bw = float(board.get('width_mm', 240.0))
    bh = float(board.get('height_mm', 140.0))
    copper_oz = float(board.get('copper_oz', 2.0))
    # 板框原点：板框范围是 [origin_x, origin_x + bw] × [origin_y, origin_y + bh]（默认 0 原点）。
    origin_x = float(board.get('origin_x_mm', board.get('min_x_mm', 0.0)) or 0.0)
    origin_y = float(board.get('origin_y_mm', board.get('min_y_mm', 0.0)) or 0.0)

    findings = []
    seq = 1

    def add(severity, layer, refs, nets, issue, basis, suggestion, judge_mode='脚本判', code='', location=None):
        nonlocal seq
        findings.append(
            {
                'id': seq,
                'severity': severity,
                'layer': layer,
                'refs': ', '.join(refs) if isinstance(refs, (list, tuple, set)) else str(refs or ''),
                'nets': ', '.join(nets) if isinstance(nets, (list, tuple, set)) else str(nets or ''),
                'issue': issue,
                'basis': basis,
                'suggestion': suggestion,
                'judge_mode': judge_mode,
                'code': code,
                'location': location,
            }
        )
        seq += 1

    if board.get('copper_oz_assumed'):
        add(
            '提示',
            '载流',
            [],
            [],
            'PCB 数据源未提供铜厚，IPC-2152 载流按默认 2oz 估算',
            '铜厚未知时按 2oz 可能高估载流能力（1oz 需接近两倍线宽）',
            '在导出数据或 pcb-plan.json 的 board.copper_oz 中明确铜厚后重审',
            '脚本判',
            'PCB_COPPER_OZ_ASSUMED',
        )

    # 1. 原理图 ↔ PCB 双向一致性
    pcb_by_ref = {c['ref']: c for c in comps if c.get('ref')}
    sch_by_ref = {c['ref']: c for c in (sch_components or []) if c.get('ref')}
    if sch_components is not None:
        for ref in sorted(set(sch_by_ref) - set(pcb_by_ref)):
            if sch_by_ref[ref].get('dnp'):
                continue
            add(
                '必改',
                '一致性',
                [ref],
                [],
                f'原理图器件 {ref} 在 PCB 中遗漏未放置',
                '原理图与 PCB 必须 1:1 对应',
                f'在 PCB 中导入并布局 {ref}',
                '脚本判',
                'SCH_PCB_MISSING_PART',
            )
        for ref in sorted(set(pcb_by_ref) - set(sch_by_ref)):
            add(
                '建议',
                '一致性',
                [ref],
                [],
                f'PCB 器件 {ref} 未在原理图中找到',
                '可能是安装孔/测试点或旧版残留器件',
                '核对并同步原理图与 PCB',
                '脚本判',
                'SCH_PCB_EXTRA_PART',
            )
        for ref in sorted(set(sch_by_ref) & set(pcb_by_ref)):
            sfp = str(sch_by_ref[ref].get('footprint', '')).strip()
            pfp = str(pcb_by_ref[ref].get('footprint', '')).strip()
            if sfp and pfp and sfp.upper() != pfp.upper():
                add(
                    '必改',
                    '一致性',
                    [ref],
                    [],
                    f'{ref} 封装不一致：原理图 {sfp} vs PCB {pfp}',
                    '封装不符会导致焊接失败或短路风险',
                    '统一原理图与 PCB 封装定义',
                    '脚本判',
                    'SCH_PCB_FOOTPRINT_MISMATCH',
                )

    # 2. 高压隔离间距与隔离槽检查
    zone_tracks = defaultdict(list)
    for tr in tracks:
        z = _zone_of_net(tr.get('net', ''), net_zones)
        if z:
            zone_tracks[z].append(tr)

    # 隔离间距检查对象：走线与过孔（过孔按焊盘外径计半径，同样参与跨域间距核查）
    zone_objs = defaultdict(list)
    for tr in tracks:
        z = _zone_of_net(tr.get('net', ''), net_zones)
        if z:
            zone_objs[z].append(
                {
                    'kind': 'track',
                    'net': tr.get('net', ''),
                    'layer': tr.get('layer', 'Top'),
                    'a': (float(tr['x1_mm']), float(tr['y1_mm'])),
                    'b': (float(tr['x2_mm']), float(tr['y2_mm'])),
                    'half': 0.5 * float(tr.get('width_mm', 0.0)),
                }
            )
    for v in vias:
        z = _zone_of_net(v.get('net', ''), net_zones)
        if z:
            vp = (float(v.get('x_mm', 0.0)), float(v.get('y_mm', 0.0)))
            zone_objs[z].append(
                {
                    'kind': 'via',
                    'net': v.get('net', ''),
                    'layer': 'Via',
                    'a': vp,
                    'b': vp,
                    'half': 0.5 * float(v.get('dia_mm', 0.8)),
                }
            )

    has_pri_sec = bool(zone_objs.get('PRI_HV') and zone_objs.get('SEC_HV'))
    if has_pri_sec and cfg.get('require_isolation_slot') and not slots:
        add(
            '必改',
            '隔离槽',
            [],
            [],
            '检测到原边高压区与副边高压区，但未检测到 PCB 隔离铣槽（Slot/Cutout）',
            '加强绝缘跨隔离带建议设置机械开槽提高爬电距离',
            '在主变与隔离器件下方增加 >=2mm 宽隔离挖槽（注意结构强度）',
            '脚本判',
            'PCB_MISSING_ISOLATION_SLOT',
        )

    creep_cfg = cfg.get('isolation_creepage_mm') or {}
    std_ref = cfg.get('isolation_standard_ref', 'IEC 60664-1:2020 Table F.1 / F.2 / F.4 / A.2')
    for pair_key, clr_mm in cfg['isolation_clearance_mm'].items():
        z1, z2 = pair_key.split('__', 1)
        crp_mm = float(creep_cfg.get(pair_key, clr_mm))
        reported_pair = False
        for o1 in zone_objs.get(z1, []):
            if reported_pair:
                break
            for o2 in zone_objs.get(z2, []):
                a, b = o1['a'], o1['b']
                c, d = o2['a'], o2['b']
                # 只有物理隔离槽真正横跨在该对铜皮之间时才按电气间隙校验；否则严格按爬电距离校验
                use_slot_clr = _slot_separates(a, b, c, d, slots, o1['half'] * 2.0, o2['half'] * 2.0)
                min_mm = float(clr_mm) if use_slot_clr else max(float(clr_mm), crp_mm)
                req_kind = '电气间隙（已设隔离槽隔开）' if use_slot_clr else '爬电距离（无跨带隔槽）'
                edge_dist = _seg_dist(a, b, c, d) - (o1['half'] + o2['half'])
                if edge_dist < min_mm:
                    n1 = f'{o1["net"]}(Via)' if o1['kind'] == 'via' else o1['net']
                    n2 = f'{o2["net"]}(Via)' if o2['kind'] == 'via' else o2['net']
                    kind_txt = '过孔' if (o1['kind'] == 'via' and o2['kind'] == 'via') else '走线/过孔'
                    add(
                        '必改',
                        f'{o1["layer"]}/{o2["layer"]}',
                        [],
                        [o1['net'], o2['net']],
                        f'跨隔离域{kind_txt}间距不足：{n1}({z1}) 与 {n2}({z2}) '
                        f'边缘距仅 {edge_dist:.2f}mm < {req_kind} {min_mm:.2f}mm'
                        f'（间隙参考 {clr_mm}mm / 爬电参考 {crp_mm}mm）',
                        f'出处 {std_ref}；最终须由安规工程师核定',
                        '拉开高压走线/过孔并确认隔离挖槽位置确实隔开跨带铜皮',
                        '脚本判',
                        'PCB_ISOLATION_CLEARANCE_FAIL',
                        [(a[0] + c[0]) / 2, (a[1] + c[1]) / 2],
                    )
                    reported_pair = True
                    break

    # 3. 隔离器件 / 变压器底部 Keepout 禁布铜审查（官方 UCC21750 / PMP22650 核心规范）
    if cfg.get('check_isolator_keepout'):
        barriers = [c for c in comps if str(c.get('role', '')).lower() in ('isolator', 'transformer')]
        for b in barriers:
            bx, by = float(b.get('x_mm', 0.0)), float(b.get('y_mm', 0.0))
            bw_c, bh_c = _effective_bbox_mm(b, 8.0, 8.0)
            # 取器件中心 50% 宽度作为加强绝缘内部禁布带（避免误报两侧焊盘引线）
            kx1, kx2 = bx - bw_c * 0.25, bx + bw_c * 0.25
            ky1, ky2 = by - bh_c * 0.45, by + bh_c * 0.45
            hit_track = None
            for tr in tracks:
                a = (tr['x1_mm'], tr['y1_mm'])
                c_pt = (tr['x2_mm'], tr['y2_mm'])
                if _seg_intersects_rect(a, c_pt, kx1, ky1, kx2, ky2):
                    hit_track = tr
                    break
            if hit_track:
                add(
                    '必改',
                    hit_track.get('layer', 'Top'),
                    [b['ref']],
                    [hit_track.get('net', '')],
                    f'隔离器件 {b["ref"]} 底部 Keepout 禁布区违规穿过走线 {hit_track.get("net", "")}',
                    'TI UCC21750 / Wolfspeed 规范：隔离器件底部禁布任何铜皮走线以保证 CMTI 与加强绝缘爬电',
                    f'将走线 {hit_track.get("net", "")} 绕开 {b["ref"]} 投影隔离带',
                    '脚本判',
                    'PCB_COPPER_UNDER_ISOLATOR',
                    [bx, by],
                )
            for v in vias:
                vx, vy = float(v.get('x_mm', 0.0)), float(v.get('y_mm', 0.0))
                if kx1 < vx < kx2 and ky1 < vy < ky2:
                    add(
                        '必改',
                        'Via',
                        [b['ref']],
                        [v.get('net', '')],
                        f'隔离器件 {b["ref"]} 底部 Keepout 禁布区违规放置过孔 {v.get("net", "")}',
                        '隔离带下方禁止过孔破坏爬电/电气间隙',
                        f'将过孔移出 {b["ref"]} 投影禁布区',
                        '脚本判',
                        'PCB_COPPER_UNDER_ISOLATOR',
                        [vx, vy],
                    )
                    break

    # 4. 大电流载流线宽与换层过孔检查
    vias_by_net = defaultdict(list)
    for v in vias:
        vias_by_net[v.get('net', '')].append(v)

    tracks_by_net = defaultdict(list)
    for tr in tracks:
        tracks_by_net[tr.get('net', '')].append(tr)

    for net_name, current_a in cfg['high_current_nets'].items():
        net_trs = tracks_by_net.get(net_name, [])
        if not net_trs:
            continue
        req = ipc2152_trace_width_mm(current_a, copper_oz=copper_oz, delta_t_c=20.0, internal=False)
        min_w = min(t.get('width_mm', 0.0) for t in net_trs)
        if min_w < req['width_mm'] * 0.85:
            add(
                '必改',
                '载流',
                [],
                [net_name],
                f'大电流网络 {net_name}({current_a:.0f}A) 最小线宽 {min_w:.2f}mm '
                f'小于 IPC-2152 估算需求 {req["width_mm"]:.2f}mm',
                f'{copper_oz}oz 铜厚 / 温升 20°C 近似计算',
                f'加宽至 >= {req["recommended_mm"]:.2f}mm 或改用多层铺铜并联开窗堆锡',
                '脚本判',
                'PCB_TRACE_TOO_NARROW',
            )
        layers_used = {t.get('layer', 'Top') for t in net_trs}
        if len(layers_used) > 1:
            need_vias = via_current_count(current_a, drill_mm=0.4)['min_vias_recommended']
            got_vias = len(vias_by_net.get(net_name, []))
            if got_vias < need_vias:
                add(
                    '必改',
                    '过孔',
                    [],
                    [net_name],
                    f'换层大电流网络 {net_name}({current_a:.0f}A) 仅 {got_vias} 个过孔，建议至少 {need_vias} 个并联',
                    '单孔载流有限，换层过孔不足易局部过热烧毁',
                    f'在换层处补足至少 {need_vias} 颗过孔阵列',
                    '脚本判',
                    'PCB_INSUFFICIENT_VIAS',
                )

    # 5. SiC 驱动距 MOSFET 与栅极驱动环路检查
    drivers = [c for c in comps if str(c.get('role', '')).lower() == 'driver' or 'DRV' in str(c.get('ref', '')).upper()]
    mosfets = [
        c for c in comps if str(c.get('role', '')).lower() == 'mosfet' or str(c.get('ref', '')).upper().startswith('Q')
    ]
    for d in drivers:
        if not mosfets:
            continue
        nearest = min(mosfets, key=lambda q: _dist_comp(d, q))
        dist = _dist_comp(d, nearest)
        if dist > cfg['max_driver_to_mosfet_mm']:
            add(
                '建议',
                d.get('layer', 'Top'),
                [d['ref'], nearest['ref']],
                [],
                f'驱动芯片 {d["ref"]} 与最近 SiC MOSFET {nearest["ref"]} '
                f'中心距 {dist:.1f}mm 超过建议值 {cfg["max_driver_to_mosfet_mm"]:.0f}mm',
                '栅极驱动环路过长会增大寄生电感导致振铃与米勒误导通',
                '尽量将驱动芯片紧靠 MOSFET 栅极与开尔文源引脚布置',
                '脚本判',
                'PCB_DRIVER_TOO_FAR',
                [d.get('x_mm', 0), d.get('y_mm', 0)],
            )

    for net_name, net_trs in tracks_by_net.items():
        if re_match_gate(net_name):
            total_len = sum(math.hypot(t['x2_mm'] - t['x1_mm'], t['y2_mm'] - t['y1_mm']) for t in net_trs)
            if total_len > cfg['max_gate_loop_mm']:
                add(
                    '建议',
                    '驱动环路',
                    [],
                    [net_name],
                    f'栅极驱动走线 {net_name} 总长 {total_len:.1f}mm 超过建议上限 {cfg["max_gate_loop_mm"]:.0f}mm',
                    'SiC 高速开关要求最短栅极/开尔文源耦合回路以抑制振荡',
                    '缩短驱动走线并与对应 KS 回流线紧耦合平行走线',
                    '脚本判',
                    'PCB_GATE_LOOP_TOO_LONG',
                )
            ks_partner = net_name[:-2] + '_KS' if net_name.upper().endswith('_G') else ''
            if ks_partner and ks_partner not in tracks_by_net:
                add(
                    '建议',
                    '驱动环路',
                    [],
                    [net_name, ks_partner],
                    f'发现栅极走线 {net_name} 但未检测到配对开尔文源回流线 {ks_partner}',
                    'TO-247-4 SiC 须将 KS 独立紧耦合引回驱动参考地',
                    f'补充与 {net_name} 紧耦合的 {ks_partner} 回流走线',
                    '脚本判',
                    'PCB_GATE_LOOP_TOO_LONG',
                )

    # 6. 通用高压分压电阻排下方禁走低压铜线（role / 描述 / 原理图>=100V且>=50kΩ / 兼容 R4-R6）
    hv_div_res = []
    for c in comps:
        ref = str(c.get('ref', '')).upper()
        role_l = str(c.get('role', '')).lower()
        meta_u = f'{c.get("value", "")} {c.get("description", "")} {c.get("role", "")}'.upper()
        is_div = (
            role_l in ('hv_divider', 'divider')
            or 'HV_DIV' in meta_u
            or 'DIVIDER' in meta_u
            or ref in ('R4', 'R5', 'R6')
        )
        if not is_div and ref in sch_by_ref:
            sc = sch_by_ref[ref]
            r_ohms = _parse_ohms(sc.get('value') or sc.get('params', {}).get('Value', ''))
            pin_zones = {_zone_of_net(p.get('net', ''), net_zones) for p in sc.get('pins', []) if p.get('net')}
            if (r_ohms is not None and r_ohms >= 50000.0) and bool(pin_zones & {'PRI_HV', 'SEC_HV', 'AC_IN'}):
                is_div = True
        if is_div:
            hv_div_res.append(c)
    for r in hv_div_res:
        rx, ry = float(r.get('x_mm', 0.0)), float(r.get('y_mm', 0.0))
        rw, rh = _effective_bbox_mm(r, 5.0, 3.0)
        for tr in tracks:
            if _zone_of_net(tr.get('net', ''), net_zones) == 'LV_CTRL' and _seg_intersects_rect(
                (tr['x1_mm'], tr['y1_mm']),
                (tr['x2_mm'], tr['y2_mm']),
                rx - rw / 2,
                ry - rh / 2,
                rx + rw / 2,
                ry + rh / 2,
            ):
                add(
                    '建议',
                    tr.get('layer', 'Bottom'),
                    [r['ref']],
                    [tr.get('net', '')],
                    f'高压分压电阻 {r["ref"]} 下方穿过低压走线 {tr.get("net", "")}',
                    '官方规范建议高压分压电阻下方各层禁铺铜/禁走低压线，避免寄生耦合与爬电降低',
                    '将低压走线绕离分压电阻排下方',
                    '脚本判',
                    'PCB_HV_DIVIDER_COPPER',
                    [rx, ry],
                )

    # 7. 大功率器件热过孔检查
    for q in comps:
        if str(q.get('role', '')).lower() in ('mosfet', 'diode'):
            qx, qy = float(q.get('x_mm', 0.0)), float(q.get('y_mm', 0.0))
            nearby_vias = [
                v
                for v in vias
                if math.hypot(v['x_mm'] - qx, v['y_mm'] - qy) <= max(q.get('width_mm', 12.0), q.get('height_mm', 16.0))
            ]
            if not nearby_vias:
                add(
                    '提示',
                    q.get('layer', 'Top'),
                    [q['ref']],
                    [],
                    f'功率器件 {q["ref"]} 附近未检测到热过孔阵列',
                    '高功率 SiC 器件建议结合散热冷板与热过孔降低热阻（通孔管以散热器绝缘垫为主）',
                    '确认散热途径（冷板/TIM/热过孔 VIPPO）并校核结温',
                    '人工判',
                    'PCB_THERMAL_VIAS',
                    [qx, qy],
                )

    # 8. 器件重叠碰撞 & 出板框检查
    for i in range(len(comps)):
        a = comps[i]
        ax, ay = float(a.get('x_mm', 0)), float(a.get('y_mm', 0))
        aw, ah = _effective_bbox_mm(a, 4.0, 4.0)
        if (
            ax - aw / 2 < origin_x
            or ax + aw / 2 > origin_x + bw
            or ay - ah / 2 < origin_y
            or ay + ah / 2 > origin_y + bh
        ):
            add(
                '必改',
                a.get('layer', 'Top'),
                [a['ref']],
                [],
                f'器件 {a["ref"]} 外框超出板框范围（{bw:.0f}x{bh:.0f}mm）',
                '装配越界无法生产或干涉机壳',
                '将器件完整移入板框内并保留工艺边',
                '脚本判',
                'PCB_PART_OUTSIDE_BOARD',
                [ax, ay],
            )
        for j in range(i + 1, len(comps)):
            b = comps[j]
            if a.get('layer', 'Top') != b.get('layer', 'Top'):
                continue
            bw_e, bh_e = _effective_bbox_mm(b, 4.0, 4.0)
            dx = abs(ax - float(b.get('x_mm', 0)))
            dy = abs(ay - float(b.get('y_mm', 0)))
            min_dx = 0.5 * (aw + bw_e)
            min_dy = 0.5 * (ah + bh_e)
            if dx < min_dx * 0.9 and dy < min_dy * 0.9:
                add(
                    '必改',
                    a.get('layer', 'Top'),
                    [a['ref'], b['ref']],
                    [],
                    f'器件 {a["ref"]} 与 {b["ref"]} 在同层外框重叠',
                    '物理装配干涉，无法贴装或焊接',
                    '拉开器件间距并保留散热/返修空间',
                    '脚本判',
                    'PCB_PART_COLLISION',
                    [ax, ay],
                )

    # 9. 板边安全距检查
    for tr in tracks:
        z = _zone_of_net(tr.get('net', ''), net_zones)
        is_hv = z in ('AC_IN', 'PRI_HV', 'SEC_HV')
        min_edge = cfg['edge_clearance_hv_mm'] if is_hv else cfg['edge_clearance_lv_mm']
        hw = 0.5 * float(tr.get('width_mm', 0.2))
        d_edge = min(
            tr['x1_mm'] - origin_x - hw,
            origin_x + bw - tr['x1_mm'] - hw,
            tr['x2_mm'] - origin_x - hw,
            origin_x + bw - tr['x2_mm'] - hw,
            tr['y1_mm'] - origin_y - hw,
            origin_y + bh - tr['y1_mm'] - hw,
            tr['y2_mm'] - origin_y - hw,
            origin_y + bh - tr['y2_mm'] - hw,
        )
        if d_edge < min_edge:
            sev = '必改' if is_hv and d_edge < 0.8 else '建议'
            add(
                sev,
                tr.get('layer', 'Top'),
                [],
                [tr.get('net', '')],
                f'走线 {tr.get("net", "")} 距板边仅 {d_edge:.2f}mm < 建议 {min_edge:.2f}mm',
                'V-Cut/铣边及机壳装配要求铜皮保留安全距',
                f'向板内收缩至少至 >= {min_edge:.2f}mm',
                '脚本判',
                'PCB_COPPER_TO_EDGE',
                [(tr['x1_mm'] + tr['x2_mm']) / 2, (tr['y1_mm'] + tr['y2_mm']) / 2],
            )

    # 10. DFM 线宽 / 钻孔 / 过孔焊环检查
    for tr in tracks:
        if 0 < tr.get('width_mm', 1.0) < cfg['dfm_min_width_mm']:
            add(
                '建议',
                tr.get('layer', 'Top'),
                [],
                [tr.get('net', '')],
                f'走线宽度 {tr["width_mm"]:.3f}mm 小于 {fab_preset} 建议下限 {cfg["dfm_min_width_mm"]}mm',
                '过细走线增加板厂制程风险',
                '适当加宽走线或确认板厂工艺能力',
                '脚本判',
                'PCB_DFM_MIN_WIDTH',
            )
    for v in vias:
        drill = float(v.get('drill_mm', 0.4))
        dia = float(v.get('dia_mm', 0.8))
        annular = (dia - drill) / 2.0
        if 0 < drill < cfg['dfm_min_drill_mm']:
            add(
                '建议',
                'Via',
                [],
                [v.get('net', '')],
                f'过孔钻孔 {drill:.2f}mm 小于 {fab_preset} 建议下限 {cfg["dfm_min_drill_mm"]}mm',
                '小孔径增加钻孔成本与厚径比风险',
                '优先使用 >=0.3mm 机械钻孔',
                '脚本判',
                'PCB_DFM_MIN_DRILL',
            )
        if dia > 0 and annular < cfg['dfm_min_annular_mm'] - 1e-6:
            add(
                '必改',
                'Via',
                [],
                [v.get('net', '')],
                f'过孔焊环仅 {annular:.3f}mm < {fab_preset} 下限 {cfg["dfm_min_annular_mm"]:.3f}mm',
                '焊环过窄在钻偏时易破环开路',
                f'增大焊盘外径使单边焊环 >= {cfg["dfm_min_annular_mm"]:.3f}mm',
                '脚本判',
                'PCB_VIA_ANNULAR_RING',
                [v.get('x_mm', 0), v.get('y_mm', 0)],
            )

    # 11. 相邻同网走线锐角（<45°）酸蚀陷阱检查
    for net_name, net_trs in tracks_by_net.items():
        for i in range(len(net_trs)):
            for j in range(i + 1, len(net_trs)):
                t1, t2 = net_trs[i], net_trs[j]
                if t1.get('layer') != t2.get('layer'):
                    continue
                p1a, p1b = (t1['x1_mm'], t1['y1_mm']), (t1['x2_mm'], t1['y2_mm'])
                p2a, p2b = (t2['x1_mm'], t2['y1_mm']), (t2['x2_mm'], t2['y2_mm'])
                shared = None
                for a, b in ((p1a, p1b), (p1b, p1a)):
                    for c, d in ((p2a, p2b), (p2b, p2a)):
                        if math.hypot(a[0] - c[0], a[1] - c[1]) < 0.05:
                            shared = (a, b, d)
                            break
                if shared:
                    s, e1, e2 = shared
                    v1 = (e1[0] - s[0], e1[1] - s[1])
                    v2 = (e2[0] - s[0], e2[1] - s[1])
                    l1, l2 = math.hypot(*v1), math.hypot(*v2)
                    if l1 > 0.2 and l2 > 0.2:
                        cos_ang = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
                        deg = math.degrees(math.acos(cos_ang))
                        if deg < 44.0 and deg > 1.0:
                            add(
                                '建议',
                                t1.get('layer', 'Top'),
                                [],
                                [net_name],
                                f'同网走线 {net_name} 存在锐角夹角 {deg:.1f}°（<45°）',
                                '锐角拐角易产生蚀刻酸液残留陷阱与高频反射',
                                '改为 45°/圆弧走线',
                                '脚本判',
                                'PCB_ACUTE_ANGLE',
                                list(s),
                            )

    # 11b. 原生 DRC 违规（有则计入必改，避免 passed 假通过）
    drc_violations = pcb_ir.get('drc_violations') or []
    for violation in drc_violations:
        v = violation if isinstance(violation, dict) else {'detail': str(violation)}
        rule = str(v.get('rule', '') or 'DRC')
        level = str(v.get('level', '') or '')
        detail = str(v.get('detail', '') or '')
        add(
            '必改',
            'DRC',
            [],
            [],
            f'原生 DRC 违规：{rule}' + (f'（{level}）' if level else '') + (f' {detail}' if detail else ''),
            '原生 DRC 违规须先修正或在 AD/KiCad 中明确豁免',
            '在 AD/KiCad 中清除该 DRC 违规后重新导出核对',
            '脚本判',
            'PCB_DRC_VIOLATION',
        )

    # 12. 人工复核清单
    add(
        '提示',
        '全板',
        [],
        [],
        '人工复核项（DFM/DFA/安规）：开尔文源独立返回、高压分压下禁铺铜、3 个定位 Mark 点、'
        'CPL 贴片旋转角预览、Gerber/Drill 与正式安规认证',
        '几何投影脚本无法完全取代 3D、热仿真、贴片预览与安规评审',
        '参照 references/dfm-dfa-checklist.md 逐项签署',
        '人工判',
        'PCB_MANUAL_REVIEW',
    )

    order = {'必改': 0, '建议': 1, '提示': 2}
    findings.sort(key=lambda f: (order.get(f['severity'], 9), f['id']))
    for idx, f in enumerate(findings, 1):
        f['id'] = idx

    summary = {
        'total': len(findings),
        'must_fix': sum(1 for f in findings if f['severity'] == '必改'),
        'suggest': sum(1 for f in findings if f['severity'] == '建议'),
        'info': sum(1 for f in findings if f['severity'] == '提示'),
        'components': len(comps),
        'tracks': len(tracks),
        'vias': len(vias),
        'slots': len(slots),
        'fab_preset': fab_preset,
        'passed': sum(1 for f in findings if f['severity'] == '必改') == 0,
    }
    return {
        'meta': {
            'name': pcb_ir.get('meta', {}).get('name', 'PCB'),
            'source': pcb_ir.get('meta', {}).get('source', 'unknown'),
            'fab_preset': fab_preset,
            'proved_locally': PROVED_LOCALLY,
            'must_verify_externally': MUST_VERIFY_EXTERNALLY,
            'scope_statement': (
                f'本次审板（预设 {fab_preset}）共检查 {summary["components"]} 个器件、'
                f'{summary["tracks"]} 条走线、{summary["vias"]} 个过孔、{summary["slots"]} 处隔离槽。'
                '本检查不代替 AD/KiCad 原生 DRC、EMC 仿真、热仿真或正式安规认证，审板通过不等于可直接下单制板！'
            ),
        },
        'summary': summary,
        'findings': findings,
        'drc_violations': drc_violations,
    }


def re_match_gate(net_name):
    u = str(net_name or '').upper()
    return u.startswith('DRV_') and u.endswith('_G')


def export_pcb_review_reports(report, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    json_path = folder / 'pcb_review_report.json'
    xlsx_path = folder / 'pcb_review_report.xlsx'
    docx_path = folder / 'pcb_review_report.docx'
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    rows = [
        [
            f['id'],
            f['severity'],
            f['layer'],
            f['refs'],
            f['nets'],
            f['issue'],
            f['basis'],
            f['suggestion'],
            f['judge_mode'],
        ]
        for f in report['findings']
    ]
    styles = [f['severity'] for f in report['findings']]
    boundary_rows = [['本地脚本已证明', item] for item in report['meta'].get('proved_locally', [])] + [
        ['客户端/板厂必须复核', item] for item in report['meta'].get('must_verify_externally', [])
    ]
    write_xlsx(
        xlsx_path,
        [
            {
                'title': '审板摘要',
                'headers': ['项目', '内容'],
                'rows': [
                    ['名称', report['meta']['name']],
                    ['来源', report['meta']['source']],
                    ['板厂预设', report['meta'].get('fab_preset', '')],
                    ['必改数', report['summary']['must_fix']],
                    ['建议数', report['summary']['suggest']],
                    ['提示数', report['summary']['info']],
                    ['边界声明', report['meta']['scope_statement']],
                ],
            },
            {'title': 'PCB审板问题清单', 'headers': FINDING_HEADERS, 'rows': rows, 'row_styles': styles},
            {'title': '验证边界', 'headers': ['类别', '项目'], 'rows': boundary_rows},
        ],
    )
    write_docx(
        docx_path,
        f'{report["meta"]["name"]} PCB 审板报告',
        f'板厂预设：{report["meta"].get("fab_preset", "")} | '
        f'必改：{report["summary"]["must_fix"]} | '
        f'建议：{report["summary"]["suggest"]} | '
        f'提示：{report["summary"]["info"]}',
        banners=[{'level': 'danger', 'title': '红线声明（不可直接投板）', 'text': report['meta']['scope_statement']}],
        sections=[
            {
                'heading': 'PCB 审板问题清单',
                'tables': [{'headers': FINDING_HEADERS, 'rows': rows, 'row_styles': styles}],
            },
            {
                'heading': '本地已证明 vs 客户端/板厂必须复核',
                'tables': [{'headers': ['类别', '项目'], 'rows': boundary_rows}],
            },
        ],
    )
    return {'json': str(json_path), 'xlsx': str(xlsx_path), 'docx': str(docx_path)}
