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

from bisect import bisect_right
from collections import defaultdict
import json
import math
from pathlib import Path
import re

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
        'AC_L': 32.0,
        'AC_N': 32.0,
        'HV_BUS_P': 18.0,
        'PGND_PFC': 18.0,
        'VOUT_P': 20.0,
        'VOUT_N': 20.0,
    },
    'high_current_net_aliases': {'AC_L': ['AC_L_IN', 'AC_L_FUSED']},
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


def _closest_points_between_segs(a, b, c, d):
    def proj(p, s1, s2):
        dx, dy = s2[0] - s1[0], s2[1] - s1[1]
        den = dx * dx + dy * dy
        if den == 0:
            return s1
        t = max(0.0, min(1.0, ((p[0] - s1[0]) * dx + (p[1] - s1[1]) * dy) / den))
        return (s1[0] + t * dx, s1[1] + t * dy)

    cands = [(p, proj(p, c, d)) for p in (a, b)] + [(p, proj(p, a, b)) for p in (c, d)]
    return min(cands, key=lambda t: math.hypot(t[0][0] - t[1][0], t[0][1] - t[1][1]))


def _norm_net_for_match(net):
    s = str(net or '').strip()
    if s.startswith('/'):
        s = s.lstrip('/')
    if '/' in s:
        s = s.rsplit('/', 1)[-1]
    return s.upper()


def _safe_float(val, default=0.0):
    if val is None or val == '':
        return float(default)
    return float(val)


def _point_in_poly(pt, poly):
    x, y = pt
    inside = False
    n = len(poly)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y):
            x_int = xi + (y - yi) * (xj - xi) / (yj - yi)
            if x < x_int:
                inside = not inside
        j = i
    return inside


def _point_in_zone_obj(pt, zone_obj):
    polys = zone_obj.get('polygons') or []
    if polys:
        return any(_point_in_poly(pt, pl) for pl in polys)
    bb = zone_obj.get('bbox_mm')
    if isinstance(bb, (list, tuple)) and len(bb) == 4:
        x1, y1, x2, y2 = map(float, bb)
        return min(x1, x2) <= pt[0] <= max(x1, x2) and min(y1, y2) <= pt[1] <= max(y1, y2)
    return False


def _slot_separates(a, b, c, d, slots, width1=0.0, width2=0.0, min_creepage_mm=0.0, min_slot_width_mm=1.0):
    """判断物理隔离槽是否真正横跨在线段 ab 与 cd 的隔离带之间，满足最小槽宽且绕槽两端爬电 >= min_creepage_mm。"""
    if not slots:
        return False

    p_m, q_m = _closest_points_between_segs(a, b, c, d)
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
        ext = abs(half_w) if length < 1e-9 else abs((-dy / length) * vx + (dx / length) * vy) * abs(half_w)
        return min(t1, t2) - ext, max(t1, t2) + ext

    for s in slots:
        s_w = _safe_float(s.get('width_mm'), 0.0)
        if s_w < float(min_slot_width_mm) - 1e-9:
            continue
        sx1, sy1 = _safe_float(s.get('x1_mm'), 0.0), _safe_float(s.get('y1_mm'), 0.0)
        sx2, sy2 = _safe_float(s.get('x2_mm'), 0.0), _safe_float(s.get('y2_mm'), 0.0)
        sx, sy = sx2 - sx1, sy2 - sy1
        slen = math.hypot(sx, sy)
        if slen < 1e-6:
            continue
        vx, vy = sx / slen, sy / slen
        # (1) 横切：槽走向与最短隔离连线近似垂直（±30° 内）
        if abs(ux * vx + uy * vy) > 0.5:
            continue
        # (2) 槽中心线必须与最短隔离连线相交，且走线（含线宽）不得切入槽洞宽带
        if not _segments_intersect(p_m, q_m, (sx1, sy1), (sx2, sy2)):
            continue
        s_half_w = 0.5 * s_w
        if _seg_dist(a, b, (sx1, sy1), (sx2, sy2)) <= s_half_w + width1 * 0.5 + 1e-6:
            continue
        if _seg_dist(c, d, (sx1, sy1), (sx2, sy2)) <= s_half_w + width2 * 0.5 + 1e-6:
            continue
        # (3) 沿槽方向须覆盖两条走线（含线宽）的投影范围并两侧留有余量
        margin = max(1.0, s_half_w)
        s_proj = (sx1 * vx + sy1 * vy, sx2 * vx + sy2 * vy)
        s_lo, s_hi = min(s_proj), max(s_proj)
        e1 = span_of(a, b, width1 * 0.5, vx, vy)
        e2 = span_of(c, d, width2 * 0.5, vx, vy)
        t_lo, t_hi = min(e1[0], e2[0]), max(e1[1], e2[1])
        if s_lo > t_lo - margin + 1e-9 or s_hi < t_hi + margin - 1e-9:
            continue
        # (4) 核查绕过隔离槽两端点的真实表面爬电路径 >= 所需爬电距离（从槽端到两线段真实距离）
        if min_creepage_mm > 0.0:
            detour1 = (
                _point_to_seg_dist((sx1, sy1), a, b) + _point_to_seg_dist((sx1, sy1), c, d) - (width1 + width2) * 0.5
            )
            detour2 = (
                _point_to_seg_dist((sx2, sy2), a, b) + _point_to_seg_dist((sx2, sy2), c, d) - (width1 + width2) * 0.5
            )
            if min(detour1, detour2) < min_creepage_mm:
                continue
        return True
    return False


def _parse_ohms(val):
    import re as _re

    raw = str(val or '').strip()
    if not raw:
        return None
    # 先在原始大小写上匹配毫欧写法（包括带公差/功率后缀如 '10mΩ 1% 3W'、'4m7'）
    m_milli_eng = _re.match(r'^([-+]?\d+)m(\d+)(?:\s|$|Ω|[Oo][Hh][Mm]|%|W|V|ppm)', raw)
    if m_milli_eng:
        return float(f'{m_milli_eng.group(1)}.{m_milli_eng.group(2)}') * 1e-3
    m_milli = _re.match(r'^([-+]?(?:\d+\.?\d*|\.\d+))\s*m\s*(?:Ω|[Oo][Hh][Mm]|\b)', raw)
    if m_milli:
        # 避免把 '10MΩ' 误识别（这里限定小写 m）；若后面紧接公差/功率/空格/结束均判毫欧
        tail = raw[m_milli.end() :]
        if not tail or _re.match(r'^[\s,;/]*(\d+(?:\.\d+)?\s*(?:%|W|V|ppm|PPM)|±)', tail, _re.I):
            return float(m_milli.group(1)) * 1e-3
    # 剥离尾随公差/功率/耐压/温漂标注
    cleaned = _re.sub(r'\s*[±]?\s*\d+(?:\.\d+)?\s*(?:%|W|mW|V|kV|ppm(?:/[KC°])?)\b', ' ', raw, flags=_re.I)
    s = cleaned.upper().replace('Ω', '').replace('OHM', '').replace(' ', '')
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


def _obb_corners(comp, default_w=4.0, default_h=4.0):
    cx, cy = float(comp.get('x_mm', 0.0)), float(comp.get('y_mm', 0.0))
    w = float(comp.get('width_mm', default_w))
    h = float(comp.get('height_mm', default_h))
    rot = math.radians(float(comp.get('rotation', 0.0) or 0.0))
    ca, sa = math.cos(rot), math.sin(rot)
    return [
        (cx + dx * ca - dy * sa, cy + dx * sa + dy * ca)
        for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))
    ]


def _obb_overlap(c1, c2, shrink=0.05):
    """二维定向包围盒（OBB）分离轴定理（SAT）精确碰撞判定，容差为固定 0.05mm。"""

    def axes(pts):
        res = []
        for i in range(2):
            ex, ey = pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]
            ln = math.hypot(ex, ey)
            if ln > 1e-9:
                res.append((ex / ln, ey / ln))
        return res

    a1, a2 = axes(c1), axes(c2)
    if not a1 or not a2:
        return False
    for ax, ay in a1 + a2:
        p1 = [p[0] * ax + p[1] * ay for p in c1]
        p2 = [p[0] * ax + p[1] * ay for p in c2]
        if max(p1) - shrink <= min(p2) or max(p2) - shrink <= min(p1):
            return False
    return True


def _point_to_seg_dist(p, a, b):
    px, py = p
    x1, y1 = a
    x2, y2 = b
    dx, dy = x2 - x1, y2 - y1
    if dx == 0 and dy == 0:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _seg_to_rect_dist(a, b, rx1, ry1, rx2, ry2):
    if _seg_intersects_rect(a, b, rx1, ry1, rx2, ry2):
        return 0.0
    corners = [(rx1, ry1), (rx2, ry1), (rx2, ry2), (rx1, ry2)]
    return min(_seg_dist(a, b, corners[i], corners[(i + 1) % 4]) for i in range(4))


def _point_to_rect_dist(p, rx1, ry1, rx2, ry2):
    px, py = p
    dx = max(rx1 - px, 0.0, px - rx2)
    dy = max(ry1 - py, 0.0, py - ry2)
    return math.hypot(dx, dy)


def _zone_of_net(net, net_zones):
    if net in net_zones:
        return net_zones[net]
    u = _norm_net_for_match(net)
    if not u:
        return ''
    if u in net_zones:
        return net_zones[u]
    # 保护地词元优先
    if re.search(r'(?:^|[_/.-])(?:PE|EARTH|FG|CHASSIS)(?:$|[_/.-])', u):
        return 'PE'
    # 副边高压与原边高压优先（避免 PRI_VCC_15V / VOUT_SENSE_P 被误判成 LV_CTRL）
    if re.search(r'(?:^|[_/.-])(?:VOUT|SEC|BAT)(?:$|[_/.-])', u):
        return 'SEC_HV'
    if re.search(r'(?:^|[_/.-])(?:HV_?BUS|PFC|PRI|PGND|HV_?MID)(?:$|[_/.-])', u):
        return 'PRI_HV'
    if re.search(r'(?:^|[_/.-])(?:AC|ACIN)(?:$|[_/.-])', u) or u in ('L_IN', 'N_IN', 'LINE', 'NEUTRAL'):
        return 'AC_IN'
    if re.search(r'(?:^|[_/.-])(?:VCC|VDD|DGND|AGND|PWM|CAN|ADC|SNS|SENSE|I2C|SPI|UART)(?:$|[_/.-])', u):
        return 'LV_CTRL'
    return ''


def _isolation_consider(state, o1, o2, edge_dist, use_slot_clr, order, clr_mm, need, loc_override=None):
    """隔离间距候选对比较：保留 edge_dist 最小、同值取原遍历顺序在前的一对。"""
    min_mm = float(clr_mm) if use_slot_clr else need
    if edge_dist >= min_mm:
        return
    worst, worst_order = state
    if worst is not None and (
        edge_dist > worst['edge_dist'] or (edge_dist == worst['edge_dist'] and order >= worst_order)
    ):
        return
    if loc_override is not None:
        loc = [float(loc_override[0]), float(loc_override[1])]
    else:
        p_m, q_m = _closest_points_between_segs(o1['a'], o1['b'], o2['a'], o2['b'])
        loc = [(p_m[0] + q_m[0]) / 2, (p_m[1] + q_m[1]) / 2]
    state[0] = {
        'edge_dist': edge_dist,
        'o1': o1,
        'o2': o2,
        'min_mm': min_mm,
        'use_slot_clr': use_slot_clr,
        'loc': loc,
    }
    state[1] = order


def review_pcb(pcb_ir, *, sch_components=None, config_path=None, fab_preset='hv-industrial-2oz'):
    cfg = dict(DEFAULT_PCB_CONFIG)
    if fab_preset:
        if fab_preset not in FAB_PRESETS:
            raise ValueError(f'未知板厂预设：{fab_preset}；可选：{", ".join(sorted(FAB_PRESETS))}')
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
    raw_net_zones = pcb_ir.get('net_zones') or {}
    net_zones = dict(raw_net_zones)
    for k, v in raw_net_zones.items():
        uk = _norm_net_for_match(k)
        if uk and uk not in net_zones:
            net_zones[uk] = v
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

    # 1. 原理图 ↔ PCB 双向一致性（大小写无关 + 重复位号显式报错）
    pcb_by_ref = {}
    for c in comps:
        raw_r = str(c.get('ref', '') or '').strip()
        if not raw_r:
            continue
        ur = raw_r.upper()
        if ur in pcb_by_ref:
            add(
                '必改',
                '一致性',
                [raw_r],
                [],
                f'PCB 中存在重复位号：{raw_r}',
                '重复位号会导致贴片与 BOM 错位',
                '在 PCB 中核对并重编唯一位号',
                '脚本判',
                'SCH_PCB_DUPLICATE_REF',
            )
        else:
            pcb_by_ref[ur] = c
    sch_by_ref = {}
    for c in sch_components or []:
        raw_r = str(c.get('ref', '') or '').strip()
        if not raw_r:
            continue
        ur = raw_r.upper()
        if ur in sch_by_ref:
            add(
                '必改',
                '一致性',
                [raw_r],
                [],
                f'原理图中存在重复位号：{raw_r}',
                '重复位号会导致一致性核对覆盖遗漏',
                '在原理图中重编唯一位号',
                '脚本判',
                'SCH_PCB_DUPLICATE_REF',
            )
        else:
            sch_by_ref[ur] = c
    if sch_components is not None:
        for ref in sorted(set(sch_by_ref) - set(pcb_by_ref)):
            if sch_by_ref[ref].get('dnp'):
                continue
            disp_ref = sch_by_ref[ref].get('ref', ref)
            add(
                '必改',
                '一致性',
                [disp_ref],
                [],
                f'原理图器件 {disp_ref} 在 PCB 中遗漏未放置',
                '原理图与 PCB 必须 1:1 对应',
                f'在 PCB 中导入并布局 {disp_ref}',
                '脚本判',
                'SCH_PCB_MISSING_PART',
            )
        for ref in sorted(set(pcb_by_ref) - set(sch_by_ref)):
            disp_ref = pcb_by_ref[ref].get('ref', ref)
            add(
                '建议',
                '一致性',
                [disp_ref],
                [],
                f'PCB 器件 {disp_ref} 未在原理图中找到',
                '可能是安装孔/测试点或旧版残留器件',
                '核对并同步原理图与 PCB',
                '脚本判',
                'SCH_PCB_EXTRA_PART',
            )
        for ref in sorted(set(sch_by_ref) & set(pcb_by_ref)):
            sfp = str(sch_by_ref[ref].get('footprint', '')).strip()
            pfp = str(pcb_by_ref[ref].get('footprint', '')).strip()
            disp_ref = pcb_by_ref[ref].get('ref', ref)
            if sfp and pfp and sfp.upper() != pfp.upper():
                add(
                    '必改',
                    '一致性',
                    [disp_ref],
                    [],
                    f'{disp_ref} 封装不一致：原理图 {sfp} vs PCB {pfp}',
                    '封装不符会导致焊接失败或短路风险',
                    '统一原理图与 PCB 封装定义',
                    '脚本判',
                    'SCH_PCB_FOOTPRINT_MISMATCH',
                )

    # 2. 高压隔离间距与隔离槽检查（走线/过孔/焊盘/覆铜，含多边形内部 0mm 检测）
    zone_objs = defaultdict(list)
    for tr in tracks:
        z = _zone_of_net(tr.get('net', ''), net_zones)
        if z:
            zone_objs[z].append(
                {
                    'kind': 'track',
                    'net': tr.get('net', ''),
                    'layer': tr.get('layer', 'Top'),
                    'a': (_safe_float(tr.get('x1_mm')), _safe_float(tr.get('y1_mm'))),
                    'b': (_safe_float(tr.get('x2_mm')), _safe_float(tr.get('y2_mm'))),
                    'half': 0.5 * max(0.0, _safe_float(tr.get('width_mm'))),
                }
            )
    for v in vias:
        z = _zone_of_net(v.get('net', ''), net_zones)
        if z:
            vp = (_safe_float(v.get('x_mm')), _safe_float(v.get('y_mm')))
            zone_objs[z].append(
                {
                    'kind': 'via',
                    'net': v.get('net', ''),
                    'layer': 'Via',
                    'a': vp,
                    'b': vp,
                    'half': 0.5 * max(0.0, _safe_float(v.get('dia_mm'), 0.8)),
                }
            )
    all_copper_zones = list(pcb_ir.get('copper_zones') or []) + [
        zn
        for zn in (pcb_ir.get('zones') or [])
        if isinstance(zn.get('bbox_mm'), (list, tuple)) or (zn.get('polygons') or [])
    ]
    for zn in all_copper_zones:
        z = _zone_of_net(zn.get('net', ''), net_zones)
        if not z:
            continue
        polys = zn.get('polygons') or []
        if polys:
            for pl in polys:
                if len(pl) >= 3:
                    for i in range(len(pl)):
                        p_a = (float(pl[i][0]), float(pl[i][1]))
                        p_b = (float(pl[(i + 1) % len(pl)][0]), float(pl[(i + 1) % len(pl)][1]))
                        zone_objs[z].append(
                            {
                                'kind': 'zone',
                                'net': zn.get('net', ''),
                                'layer': zn.get('layer', 'Top'),
                                'a': p_a,
                                'b': p_b,
                                'half': 0.0,
                                'zone_ref': zn,
                            }
                        )
        else:
            bb = zn.get('bbox_mm')
            if isinstance(bb, (list, tuple)) and len(bb) == 4:
                x1, y1, x2, y2 = map(float, bb)
                for p_a, p_b in (
                    ((x1, y1), (x2, y1)),
                    ((x2, y1), (x2, y2)),
                    ((x2, y2), (x1, y2)),
                    ((x1, y2), (x1, y1)),
                ):
                    zone_objs[z].append(
                        {
                            'kind': 'zone',
                            'net': zn.get('net', ''),
                            'layer': zn.get('layer', 'Top'),
                            'a': p_a,
                            'b': p_b,
                            'half': 0.0,
                            'zone_ref': zn,
                        }
                    )

    # 每个隔离对象预存含线宽的外包 bbox，覆铜 zoneref 另存整体多边形 bbox，供隔离间距检查空间剪枝
    zone_ref_bbox = {}
    for objs in zone_objs.values():
        for obj in objs:
            ax, ay = obj['a']
            bx, by = obj['b']
            half = obj['half']
            obj['bbox'] = (min(ax, bx) - half, min(ay, by) - half, max(ax, bx) + half, max(ay, by) + half)
            zr = obj.get('zone_ref')
            if zr is None or id(zr) in zone_ref_bbox:
                continue
            xs, ys = [], []
            for pl in zr.get('polygons') or []:
                for pt in pl:
                    if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                        xs.append(float(pt[0]))
                        ys.append(float(pt[1]))
            if xs and ys:
                zone_ref_bbox[id(zr)] = (min(xs), min(ys), max(xs), max(ys))
                continue
            bb = zr.get('bbox_mm')
            if isinstance(bb, (list, tuple)) and len(bb) == 4:
                x1, y1, x2, y2 = map(float, bb)
                zone_ref_bbox[id(zr)] = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
            else:
                zone_ref_bbox[id(zr)] = None
    inside_cache = {}

    def _bbox_gap(b1, b2):
        dx = max(0.0, b2[0] - b1[2], b1[0] - b2[2])
        dy = max(0.0, b2[1] - b1[3], b1[1] - b2[3])
        return math.hypot(dx, dy)

    def _obj_in_zone_ref(obj, zr):
        """对象任一端点是否落在覆铜多边形/bbox 内；按 (id(zone_ref), id(obj)) 缓存。"""
        key = (id(zr), id(obj))
        cached = inside_cache.get(key)
        if cached is not None:
            return cached
        ob = obj['bbox']
        zb = zone_ref_bbox.get(id(zr))
        if zb is not None and (ob[0] > zb[2] or ob[2] < zb[0] or ob[1] > zb[3] or ob[3] < zb[1]):
            inside_cache[key] = False
            return False
        hit = _point_in_zone_obj(obj['a'], zr) or _point_in_zone_obj(obj['b'], zr)
        inside_cache[key] = hit
        return hit

    pd_cfg = int(cfg.get('pollution_degree', 2))
    min_slot_w = float(cfg.get('min_slot_width_mm', 0.25 if pd_cfg <= 1 else (1.0 if pd_cfg == 2 else 1.5)))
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
        need = max(float(clr_mm), crp_mm)
        objs1 = zone_objs.get(z1, [])
        objs2 = zone_objs.get(z2, [])
        if not objs1 or not objs2:
            continue
        state = [None, None]
        first_ref1 = {}
        for idx, o in enumerate(objs1):
            zr = o.get('zone_ref')
            if zr is not None and id(zr) not in first_ref1:
                first_ref1[id(zr)] = (idx, o, zr)
        first_ref2 = {}
        for idx, o in enumerate(objs2):
            zr = o.get('zone_ref')
            if zr is not None and id(zr) not in first_ref2:
                first_ref2[id(zr)] = (idx, o, zr)

        # 覆铜内部重叠（0mm）按 zone_ref 级判断，避免远处的覆铜边被 bbox 剪枝漏报；定位点取入内对象中心
        for i1, o1 in enumerate(objs1):
            b1 = o1['bbox']
            loc1 = ((o1['a'][0] + o1['b'][0]) / 2.0, (o1['a'][1] + o1['b'][1]) / 2.0)
            for idx2, first2, zr2 in first_ref2.values():
                zb = zone_ref_bbox.get(id(zr2))
                if zb is not None and (b1[0] > zb[2] or b1[2] < zb[0] or b1[1] > zb[3] or b1[3] < zb[1]):
                    continue
                if _obj_in_zone_ref(o1, zr2):
                    _isolation_consider(state, o1, first2, 0.0, False, (i1, idx2), clr_mm, need, loc_override=loc1)
        for idx1, first1, zr1 in first_ref1.values():
            zb = zone_ref_bbox.get(id(zr1))
            for i2, o2 in enumerate(objs2):
                b2 = o2['bbox']
                if zb is not None and (b2[0] > zb[2] or b2[2] < zb[0] or b2[1] > zb[3] or b2[3] < zb[1]):
                    continue
                if _obj_in_zone_ref(o2, zr1):
                    loc2 = ((o2['a'][0] + o2['b'][0]) / 2.0, (o2['a'][1] + o2['b'][1]) / 2.0)
                    _isolation_consider(state, first1, o2, 0.0, False, (idx1, i2), clr_mm, need, loc_override=loc2)

        # 一维扫描线：按 minx 排序，只枚举 minx <= o1.maxx+need 且 maxx >= o1.minx-need、bbox 间距 <= need 的对
        order2 = sorted(range(len(objs2)), key=lambda k: objs2[k]['bbox'][0])
        mins2 = [objs2[k]['bbox'][0] for k in order2]
        prefix_max = []
        running = -math.inf
        for k in order2:
            running = max(running, objs2[k]['bbox'][2])
            prefix_max.append(running)
        for i1, o1 in enumerate(objs1):
            b1 = o1['bbox']
            low = b1[0] - need
            hi = bisect_right(mins2, b1[2] + need)
            k = hi - 1
            while k >= 0 and prefix_max[k] >= low:
                pos = order2[k]
                o2 = objs2[pos]
                k -= 1
                b2 = o2['bbox']
                if b2[2] < low or _bbox_gap(b1, b2) > need:
                    continue
                zr2 = o2.get('zone_ref')
                if zr2 is not None and _obj_in_zone_ref(o1, zr2):
                    continue
                zr1 = o1.get('zone_ref')
                if zr1 is not None and _obj_in_zone_ref(o2, zr1):
                    continue
                edge_dist = _seg_dist(o1['a'], o1['b'], o2['a'], o2['b']) - (o1['half'] + o2['half'])
                if edge_dist >= need:
                    continue
                use_slot_clr = _slot_separates(
                    o1['a'],
                    o1['b'],
                    o2['a'],
                    o2['b'],
                    slots,
                    o1['half'] * 2.0,
                    o2['half'] * 2.0,
                    min_creepage_mm=crp_mm,
                    min_slot_width_mm=min_slot_w,
                )
                _isolation_consider(state, o1, o2, edge_dist, use_slot_clr, (i1, pos), clr_mm, need)
        worst = state[0]
        if worst is not None:
            o1, o2 = worst['o1'], worst['o2']
            req_kind = (
                '电气间隙（已设有效隔离槽隔开）' if worst['use_slot_clr'] else '爬电距离（无有效跨带隔槽或可绕槽）'
            )
            n1 = f'{o1["net"]}(Via)' if o1['kind'] == 'via' else o1['net']
            n2 = f'{o2["net"]}(Via)' if o2['kind'] == 'via' else o2['net']
            kind_txt = '过孔' if (o1['kind'] == 'via' and o2['kind'] == 'via') else '走线/过孔'
            add(
                '必改',
                f'{o1["layer"]}/{o2["layer"]}',
                [],
                [o1['net'], o2['net']],
                f'跨隔离域{kind_txt}间距不足：{n1}({z1}) 与 {n2}({z2}) '
                f'边缘距仅 {worst["edge_dist"]:.2f}mm < {req_kind} {worst["min_mm"]:.2f}mm'
                f'（间隙参考 {clr_mm}mm / 爬电参考 {crp_mm}mm）',
                f'出处 {std_ref}；最终须由安规工程师核定',
                '拉开高压走线/过孔并确认隔离挖槽位置确实隔开跨带铜皮且绕行路径达标',
                '脚本判',
                'PCB_ISOLATION_CLEARANCE_FAIL',
                worst['loc'],
            )

    # 3. 隔离器件 / 变压器 / 隔离驱动 / 隔离电源底部 Keepout 禁布铜审查（局部坐标反旋 + 计入线宽/孔径/覆铜）
    if cfg.get('check_isolator_keepout'):
        iso_drv_keys = ('UCC21', '1ED', 'ISO', 'SI82', 'AMC13', 'DW-16', 'SOIC-16W', 'SOIC-8W')
        iso_psu_keys = ('ISO', 'SIP-7', 'DCDC', 'DC-DC', 'B05', 'B12', 'B15', 'R1D', 'MGJ', 'MEA')
        barriers = [
            c
            for c in comps
            if str(c.get('role', '')).lower() in ('isolator', 'transformer', 'iso_psu')
            or (
                str(c.get('role', '')).lower() == 'driver'
                and any(k in f'{c.get("value", "")} {c.get("footprint", "")}'.upper() for k in iso_drv_keys)
            )
            or (
                re.match(r'^PS\d+$', str(c.get('ref', '')).upper())
                and any(k in f'{c.get("value", "")} {c.get("footprint", "")}'.upper() for k in iso_psu_keys)
            )
        ]
        for b in barriers:
            bx, by = _safe_float(b.get('x_mm')), _safe_float(b.get('y_mm'))
            bw_raw = _safe_float(b.get('width_mm'), 8.0)
            bh_raw = _safe_float(b.get('height_mm'), 8.0)
            rot_rad = math.radians(-_safe_float(b.get('rotation')))
            ca, sa = math.cos(rot_rad), math.sin(rot_rad)

            def to_local(px, py, bx=bx, by=by, ca=ca, sa=sa):
                dx, dy = px - bx, py - by
                return (dx * ca - dy * sa, dx * sa + dy * ca)

            kx1, kx2 = -bw_raw * 0.25, bw_raw * 0.25
            ky1, ky2 = -bh_raw * 0.45, bh_raw * 0.45
            hit_track = None
            for tr in tracks:
                la = to_local(_safe_float(tr.get('x1_mm')), _safe_float(tr.get('y1_mm')))
                lb = to_local(_safe_float(tr.get('x2_mm')), _safe_float(tr.get('y2_mm')))
                half_w = 0.5 * max(0.0, _safe_float(tr.get('width_mm')))
                if _seg_to_rect_dist(la, lb, kx1, ky1, kx2, ky2) <= half_w + 1e-6:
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
                lv = to_local(_safe_float(v.get('x_mm')), _safe_float(v.get('y_mm')))
                vr = 0.5 * max(0.0, _safe_float(v.get('dia_mm'), 0.8))
                if _point_to_rect_dist(lv, kx1, ky1, kx2, ky2) <= vr + 1e-6:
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
                        [_safe_float(v.get('x_mm')), _safe_float(v.get('y_mm'))],
                    )
                    break
            for zn in all_copper_zones:
                polys = zn.get('polygons') or []
                hit_zone = False
                if polys:
                    for pl in polys:
                        lpl = [to_local(float(px), float(py)) for px, py in pl]
                        if any(
                            _seg_intersects_rect(lpl[i], lpl[(i + 1) % len(lpl)], kx1, ky1, kx2, ky2)
                            for i in range(len(lpl))
                        ) or _point_in_poly((0.0, 0.0), lpl):
                            hit_zone = True
                            break
                elif isinstance(zn.get('bbox_mm'), (list, tuple)) and len(zn['bbox_mm']) == 4:
                    zx1, zy1, zx2, zy2 = map(float, zn['bbox_mm'])
                    corners = [to_local(zx1, zy1), to_local(zx2, zy1), to_local(zx2, zy2), to_local(zx1, zy2)]
                    if any(
                        _seg_intersects_rect(corners[i], corners[(i + 1) % 4], kx1, ky1, kx2, ky2) for i in range(4)
                    ) or _point_in_poly((0.0, 0.0), corners):
                        hit_zone = True
                if hit_zone:
                    add(
                        '必改',
                        zn.get('layer', 'Top'),
                        [b['ref']],
                        [zn.get('net', '')],
                        f'隔离器件 {b["ref"]} 底部 Keepout 禁布区侵入覆铜 {zn.get("net", "")}',
                        '隔离带底部禁铺任何铜皮以保证加强绝缘爬电与 CMTI',
                        f'在 {b["ref"]} 底部建立 Keepout 禁铺区挖空覆铜',
                        '脚本判',
                        'PCB_COPPER_UNDER_ISOLATOR',
                        [bx, by],
                    )
                    break

    # 4. 大电流载流线宽（区分外层/内层铜厚）与换层过孔检查（规范化网名 + 逐颗累加）
    def _via_net_key(net):
        """走线与过孔的精准网名对齐键：忽略空白、大小写与前导根斜杠，保留层次子路径（防跨页借孔）。"""
        return str(net or '').strip().lstrip('/').upper()

    vias_by_net = defaultdict(list)
    vias_by_key = defaultdict(list)
    for v in vias:
        nm = v.get('net', '')
        vias_by_net[nm].append(v)
        vk = _via_net_key(nm)
        if vk:
            vias_by_key[vk].append(v)

    tracks_by_net = defaultdict(list)
    tracks_by_norm = defaultdict(list)
    for tr in tracks:
        nm = tr.get('net', '')
        tracks_by_net[nm].append(tr)
        tracks_by_norm[_norm_net_for_match(nm)].append(tr)

    inner_oz = _safe_float(board.get('inner_copper_oz'), copper_oz)
    aliases_cfg = cfg.get('high_current_net_aliases') or {}
    board_nets = [n for n in tracks_by_net if str(n or '').strip()]

    def _match_all_net_lists(candidates, by_net, by_norm):
        """返回所有命中候选网的 (板上实际网名, 对象列表)，按 candidates 顺序并按网名去重。

        别名网（如 `AC_L_IN` 与 `AC_L_FUSED`）或顶层/层次同名网（如 `AC_L_IN` 与 `/Sub/AC_L_IN`）
        可能同时在板上，每个命中的网都要逐一检查，不能命中第一个或精确名就短路跳过。
        """
        matched = []
        seen = set()
        for cand in candidates:
            groups = defaultdict(list)
            seen_ids = set()
            for obj in by_net.get(cand, ()):
                seen_ids.add(id(obj))
                nm = str(obj.get('net', '') or '').strip() or str(cand)
                groups[nm].append(obj)
            norm = _norm_net_for_match(cand)
            if norm:
                for obj in by_norm.get(norm, ()):
                    if id(obj) in seen_ids:
                        continue
                    seen_ids.add(id(obj))
                    nm = str(obj.get('net', '') or '').strip() or str(cand)
                    groups[nm].append(obj)
            for nm, group in groups.items():
                if nm in seen:
                    continue
                seen.add(nm)
                matched.append((nm, group))
        return matched

    for net_name, current_a in cfg['high_current_nets'].items():
        candidates = [net_name, *(aliases_cfg.get(net_name) or [])]
        matched_nets = _match_all_net_lists(candidates, tracks_by_net, tracks_by_norm)
        if not matched_nets:
            key_up = _norm_net_for_match(net_name)
            similar = sorted(
                n
                for n in board_nets
                if n != net_name
                and key_up
                and (n.upper().startswith(key_up) or _norm_net_for_match(n).startswith(key_up))
            )
            if similar:
                add(
                    '提示',
                    '大电流网络',
                    [],
                    [net_name],
                    f'大电流配置网络 {net_name}({current_a:.0f}A) 在板上未找到匹配走线，'
                    f'但存在相近网络 {", ".join(similar[:3])}，载流线宽检查已跳过',
                    '网络改名或层级前缀会导致载流检查静默跳过',
                    f'在配置 high_current_nets / high_current_net_aliases 中登记 {similar[0]} 或统一网名',
                    '脚本判',
                    'PCB_HIGH_CURRENT_NET_UNMATCHED',
                )
            continue
        req_outer = ipc2152_trace_width_mm(current_a, copper_oz=copper_oz, delta_t_c=20.0, internal=False)
        req_inner = ipc2152_trace_width_mm(current_a, copper_oz=inner_oz, delta_t_c=20.0, internal=True)
        for matched_name, net_trs in matched_nets:
            for tr in net_trs:
                lay_l = str(tr.get('layer', 'Top')).strip().lower()
                is_outer = lay_l in ('top', 'bottom', 'f.cu', 'b.cu') or lay_l.startswith(('top', 'bot'))
                req = req_outer if is_outer else req_inner
                w_mm = _safe_float(tr.get('width_mm'), 0.0)
                if w_mm < req['width_mm'] * 0.85:
                    layer_tag = '外层' if is_outer else '内层'
                    oz_used = copper_oz if is_outer else inner_oz
                    add(
                        '必改',
                        tr.get('layer', 'Top'),
                        [],
                        [matched_name],
                        f'大电流网络 {matched_name}({current_a:.0f}A) {layer_tag}线宽 {w_mm:.2f}mm '
                        f'小于 IPC 估算需求 {req["width_mm"]:.2f}mm',
                        f'{oz_used}oz {layer_tag}铜厚 / 温升 20°C 近似计算',
                        f'加宽至 >= {req["recommended_mm"]:.2f}mm 或改用多层铺铜并联开窗堆锡',
                        '脚本判',
                        'PCB_TRACE_TOO_NARROW',
                    )
                    break
            layers_used = {t.get('layer', 'Top') for t in net_trs}
            if len(layers_used) > 1:
                net_vias = vias_by_net.get(matched_name)
                if not net_vias:
                    vk = _via_net_key(matched_name)
                    net_vias = vias_by_key.get(vk, []) if vk else []
                cap_a = 0.0
                for v in net_vias:
                    via_drill = max(0.05, _safe_float(v.get('drill_mm'), 0.4))
                    cap_a += via_current_count(1.0, drill_mm=via_drill)['single_via_a'] * 0.8
                if len(net_vias) < 2 or cap_a < current_a:
                    sample_drill = _safe_float(net_vias[0].get('drill_mm'), 0.4) if net_vias else 0.4
                    need_vias = via_current_count(current_a, drill_mm=max(0.05, sample_drill))['min_vias_recommended']
                    add(
                        '必改',
                        '过孔',
                        [],
                        [matched_name],
                        f'换层大电流网络 {matched_name}({current_a:.0f}A) 仅 {len(net_vias)} 个过孔'
                        f'（按实际孔径估算载流 {cap_a:.1f}A），建议至少 {need_vias} 个并联',
                        '单孔载流有限，换层过孔不足易局部过热烧毁',
                        f'在换层处补足至少 {need_vias} 颗过孔阵列或增大钻孔径',
                        '脚本判',
                        'PCB_INSUFFICIENT_VIAS',
                    )

    # 5. SiC 驱动距 MOSFET 与栅极驱动环路检查（过滤小信号 SOT-23 管；规范化网名匹配 DRV_*_G / _KS）
    iso_drv_keys_5 = ('UCC21', '1ED', 'ISO58', 'SI82')
    drivers = [
        c
        for c in comps
        if str(c.get('role', '')).lower() == 'driver'
        or 'DRV' in str(c.get('ref', '')).upper()
        or any(k in f'{c.get("value", "")} {c.get("footprint", "")}'.upper() for k in iso_drv_keys_5)
    ]
    mosfets = [
        c
        for c in comps
        if str(c.get('role', '')).lower() == 'mosfet'
        or (
            str(c.get('ref', '')).upper().startswith('Q')
            and not any(k in str(c.get('footprint', '')).upper() for k in ('SOT-23', 'SOT23', 'SC-70', 'SOT-323'))
        )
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

    tracks_by_net_up = tracks_by_norm
    for net_name, net_trs in tracks_by_net.items():
        norm_g = _norm_net_for_match(net_name)
        if re_match_gate(norm_g):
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
            ks_partner = norm_g[:-2] + '_KS' if norm_g.endswith('_G') else ''
            ks_trs = tracks_by_net_up.get(ks_partner, []) if ks_partner else []
            if ks_partner and not ks_trs:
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
            elif ks_trs:
                ks_len = sum(math.hypot(t['x2_mm'] - t['x1_mm'], t['y2_mm'] - t['y1_mm']) for t in ks_trs)
                if ks_len > cfg['max_gate_loop_mm']:
                    add(
                        '建议',
                        '驱动环路',
                        [],
                        [ks_partner],
                        f'开尔文源回流线 {ks_partner} 总长 {ks_len:.1f}mm 超过建议上限 {cfg["max_gate_loop_mm"]:.0f}mm',
                        '过长的 KS 回流路径会同样增大栅极驱动寄生电感',
                        f'缩短 {ks_partner} 并与 {net_name} 紧耦合平行走线',
                        '脚本判',
                        'PCB_GATE_LOOP_TOO_LONG',
                    )

    # 6. 通用高压分压电阻排下方禁走低压铜线（沿纯电阻串联链传播整条分压链，覆盖如 R5 串联中段电阻）
    hv_res_refs = set()
    sch_res_by_net = defaultdict(list)
    for ur, sc in sch_by_ref.items():
        if re.match(r'^R(?:\d|$)', ur) and str(sc.get('role', '')).lower() not in (
            'mosfet',
            'diode',
            'ic',
            'mcu',
            'driver',
            'isolator',
            'transformer',
            'cap',
            'inductor',
        ):
            r_ohms = _parse_ohms(sc.get('value') or (sc.get('params') or {}).get('Value', ''))
            if r_ohms is not None and r_ohms >= 50000.0:
                for p in sc.get('pins', []):
                    pn = _norm_net_for_match(p.get('net', ''))
                    if pn:
                        sch_res_by_net[pn].append(ur)
    # 以直连高压域的高阻电阻为种子，沿仅接电阻的中间节点传播整条分压链
    div_queue = []
    for ur, sc in sch_by_ref.items():
        if not re.match(r'^R(?:\d|$)', ur):
            continue
        r_ohms = _parse_ohms(sc.get('value') or (sc.get('params') or {}).get('Value', ''))
        if r_ohms is None or r_ohms < 50000.0:
            continue
        pin_zones = {_zone_of_net(p.get('net', ''), net_zones) for p in sc.get('pins', []) if p.get('net')}
        if bool(pin_zones & {'PRI_HV', 'SEC_HV', 'AC_IN'}):
            hv_res_refs.add(ur)
            div_queue.append(ur)
    while div_queue:
        cur_r = div_queue.pop(0)
        sc = sch_by_ref.get(cur_r, {})
        for p in sc.get('pins', []):
            pn = _norm_net_for_match(p.get('net', ''))
            if not pn:
                continue
            for nxt_r in sch_res_by_net.get(pn, ()):
                if nxt_r not in hv_res_refs:
                    hv_res_refs.add(nxt_r)
                    div_queue.append(nxt_r)

    hv_div_res = []
    for c in comps:
        ref = str(c.get('ref', '')).upper()
        role_l = str(c.get('role', '')).lower()
        meta_u = f'{c.get("value", "")} {c.get("description", "")} {c.get("role", "")}'.upper()
        is_div = role_l in ('hv_divider', 'divider') or 'HV_DIV' in meta_u or 'DIVIDER' in meta_u or ref in hv_res_refs
        if is_div:
            hv_div_res.append(c)
    for r in hv_div_res:
        rx, ry = _safe_float(r.get('x_mm')), _safe_float(r.get('y_mm'))
        rw, rh = _effective_bbox_mm(r, 5.0, 3.0)
        rx1, ry1, rx2, ry2 = rx - rw / 2, ry - rh / 2, rx + rw / 2, ry + rh / 2
        for tr in tracks:
            hw_t = 0.5 * max(0.0, _safe_float(tr.get('width_mm')))
            if _zone_of_net(tr.get('net', ''), net_zones) == 'LV_CTRL' and (
                _seg_to_rect_dist(
                    (_safe_float(tr.get('x1_mm')), _safe_float(tr.get('y1_mm'))),
                    (_safe_float(tr.get('x2_mm')), _safe_float(tr.get('y2_mm'))),
                    rx1,
                    ry1,
                    rx2,
                    ry2,
                )
                <= hw_t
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
        for zn in all_copper_zones:
            if _zone_of_net(zn.get('net', ''), net_zones) != 'LV_CTRL':
                continue
            polys = zn.get('polygons') or []
            hit_z = False
            if polys:
                hit_z = any(
                    _point_in_poly((rx, ry), pl)
                    or any(
                        _seg_intersects_rect(pl[i], pl[(i + 1) % len(pl)], rx1, ry1, rx2, ry2) for i in range(len(pl))
                    )
                    for pl in polys
                )
            elif isinstance(zn.get('bbox_mm'), (list, tuple)) and len(zn['bbox_mm']) == 4:
                zx1, zy1, zx2, zy2 = map(float, zn['bbox_mm'])
                hit_z = not (zx2 < rx1 or zx1 > rx2 or zy2 < ry1 or zy1 > ry2)
            if hit_z:
                add(
                    '建议',
                    zn.get('layer', 'Bottom'),
                    [r['ref']],
                    [zn.get('net', '')],
                    f'高压分压电阻 {r["ref"]} 下方铺有低压覆铜 {zn.get("net", "")}',
                    '官方规范建议高压分压电阻下方各层禁铺铜/禁走低压线',
                    '在分压电阻排投影下方挖空低压覆铜',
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

    # 8. 器件重叠碰撞（OBB SAT）& 出板框检查（真实 4 顶点，固定容差 0.05mm）
    comp_obbs = [_obb_corners(c, 4.0, 4.0) for c in comps]
    for i in range(len(comps)):
        a = comps[i]
        ax, ay = float(a.get('x_mm', 0)), float(a.get('y_mm', 0))
        ca_pts = comp_obbs[i]
        xs_a = [p[0] for p in ca_pts]
        ys_a = [p[1] for p in ca_pts]
        if (
            min(xs_a) < origin_x - 0.05
            or max(xs_a) > origin_x + bw + 0.05
            or min(ys_a) < origin_y - 0.05
            or max(ys_a) > origin_y + bh + 0.05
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
            if _obb_overlap(ca_pts, comp_obbs[j], shrink=0.05):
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

    # 9. 板边安全距检查（走线 + 过孔；出板框一律必改）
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
            sev = '必改' if (d_edge < 0.0 or (is_hv and d_edge < 0.8)) else '建议'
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
    for v in vias:
        z = _zone_of_net(v.get('net', ''), net_zones)
        is_hv = z in ('AC_IN', 'PRI_HV', 'SEC_HV')
        min_edge = cfg['edge_clearance_hv_mm'] if is_hv else cfg['edge_clearance_lv_mm']
        vr = 0.5 * float(v.get('dia_mm', 0.8))
        vx, vy = float(v.get('x_mm', 0.0)), float(v.get('y_mm', 0.0))
        d_edge = min(vx - origin_x - vr, origin_x + bw - vx - vr, vy - origin_y - vr, origin_y + bh - vy - vr)
        if d_edge < min_edge:
            sev = '必改' if (d_edge < 0.0 or (is_hv and d_edge < 0.8)) else '建议'
            add(
                sev,
                'Via',
                [],
                [v.get('net', '')],
                f'过孔 {v.get("net", "")} 距板边仅 {d_edge:.2f}mm < 建议 {min_edge:.2f}mm',
                'V-Cut/铣边及机壳装配要求过孔焊盘保留安全距',
                f'将过孔向板内移动至少至 >= {min_edge:.2f}mm',
                '脚本判',
                'PCB_COPPER_TO_EDGE',
                [vx, vy],
            )

    for zn in all_copper_zones:
        z = _zone_of_net(zn.get('net', ''), net_zones)
        is_hv = z in ('AC_IN', 'PRI_HV', 'SEC_HV')
        min_edge = cfg['edge_clearance_hv_mm'] if is_hv else cfg['edge_clearance_lv_mm']
        pts = []
        for pl in zn.get('polygons') or []:
            for pt in pl:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    pts.append((float(pt[0]), float(pt[1])))
        if pts:
            # 有真实多边形时按全部顶点求最小板边距（凹形/多岛精确），loc 取最近顶点
            d_edge, loc_x, loc_y = min(
                ((min(px - origin_x, origin_x + bw - px, py - origin_y, origin_y + bh - py), px, py) for px, py in pts),
                key=lambda item: item[0],
            )
        else:
            bb = zn.get('bbox_mm')
            if not (isinstance(bb, (list, tuple)) and len(bb) == 4):
                continue
            zx1, zy1, zx2, zy2 = map(float, bb)
            d_edge = min(zx1 - origin_x, origin_x + bw - zx2, zy1 - origin_y, origin_y + bh - zy2)
            loc_x, loc_y = (zx1 + zx2) / 2, (zy1 + zy2) / 2
        if d_edge < min_edge:
            sev = '必改' if (d_edge < 0.0 or (is_hv and d_edge < 0.8)) else '建议'
            add(
                sev,
                zn.get('layer', 'Top'),
                [],
                [zn.get('net', '')],
                f'覆铜 {zn.get("net", "")} 距板边仅 {d_edge:.2f}mm < 建议 {min_edge:.2f}mm',
                'V-Cut/铣边及机壳装配要求覆铜保留安全距',
                f'将覆铜向板内内缩至少至 >= {min_edge:.2f}mm',
                '脚本判',
                'PCB_COPPER_TO_EDGE',
                [loc_x, loc_y],
            )

    # 10. DFM 线宽 / 钻孔 / 过孔焊环检查（<=0 异常值直接报必改）
    for tr in tracks:
        tw = float(tr.get('width_mm', 1.0))
        if tw <= 0:
            add(
                '必改',
                tr.get('layer', 'Top'),
                [],
                [tr.get('net', '')],
                f'走线 {tr.get("net", "")} 宽度异常（{tw:.3f}mm <= 0）',
                '非法零宽或负宽走线无法制板',
                '修正走线宽度为有效正值',
                '脚本判',
                'PCB_DFM_MIN_WIDTH',
            )
        elif tw < cfg['dfm_min_width_mm']:
            add(
                '建议',
                tr.get('layer', 'Top'),
                [],
                [tr.get('net', '')],
                f'走线宽度 {tw:.3f}mm 小于 {fab_preset} 建议下限 {cfg["dfm_min_width_mm"]}mm',
                '过细走线增加板厂制程风险',
                '适当加宽走线或确认板厂工艺能力',
                '脚本判',
                'PCB_DFM_MIN_WIDTH',
            )
    for v in vias:
        drill = float(v.get('drill_mm', 0.4))
        dia = float(v.get('dia_mm', 0.8))
        if drill <= 0 or dia <= 0:
            add(
                '必改',
                'Via',
                [],
                [v.get('net', '')],
                f'过孔几何尺寸异常：外径 {dia:.3f}mm / 钻孔 {drill:.3f}mm',
                '非法零值或负值过孔无法加工',
                '修正过孔外径与钻孔尺寸为有效正值',
                '脚本判',
                'PCB_DFM_MIN_DRILL',
                [v.get('x_mm', 0), v.get('y_mm', 0)],
            )
            continue
        annular = (dia - drill) / 2.0
        if drill < cfg['dfm_min_drill_mm']:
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
        if annular < cfg['dfm_min_annular_mm'] - 1e-6:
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

    # 11. 相邻同网走线锐角（<45°）酸蚀陷阱检查（0.5mm 网格索引，跳过空网络，含 T/Y 型中段分支）
    acute_cell = 0.5
    max_acute_sample_steps = 8192

    def _bucket_cells(x1, y1, x2, y2):
        """线段触及的 0.5mm 网格（bbox 扩 0.05mm 铺满；跨格过多时改沿线段采样并封顶步数防畸形坐标卡死）。"""
        if not all(math.isfinite(v) for v in (x1, y1, x2, y2)):
            return []
        cx0 = int(math.floor((min(x1, x2) - 0.05) / acute_cell))
        cx1 = int(math.floor((max(x1, x2) + 0.05) / acute_cell))
        cy0 = int(math.floor((min(y1, y2) - 0.05) / acute_cell))
        cy1 = int(math.floor((max(y1, y2) + 0.05) / acute_cell))
        if (cx1 - cx0 + 1) * (cy1 - cy0 + 1) <= 256:
            return [(cx, cy) for cx in range(cx0, cx1 + 1) for cy in range(cy0, cy1 + 1)]
        cells = {
            (int(math.floor(x1 / acute_cell)), int(math.floor(y1 / acute_cell))),
            (int(math.floor(x2 / acute_cell)), int(math.floor(y2 / acute_cell))),
        }
        steps = min(max_acute_sample_steps, max(1, int(math.hypot(x2 - x1, y2 - y1) / (acute_cell * 0.25))))
        for k in range(1, steps):
            t = k / steps
            cells.add(
                (
                    int(math.floor((x1 + (x2 - x1) * t) / acute_cell)),
                    int(math.floor((y1 + (y2 - y1) * t) / acute_cell)),
                )
            )
        return list(cells)

    for net_name, net_trs in tracks_by_net.items():
        if not str(net_name or '').strip() or len(net_trs) < 2:
            continue
        buckets = defaultdict(list)
        for idx, tr in enumerate(net_trs):
            for cell_xy in _bucket_cells(
                float(tr['x1_mm']), float(tr['y1_mm']), float(tr['x2_mm']), float(tr['y2_mm'])
            ):
                buckets[(tr.get('layer'), *cell_xy)].append(idx)
        pairs = set()
        for i, t1 in enumerate(net_trs):
            layer = t1.get('layer')
            for px, py in ((t1['x1_mm'], t1['y1_mm']), (t1['x2_mm'], t1['y2_mm'])):
                fpx, fpy = float(px), float(py)
                if not (math.isfinite(fpx) and math.isfinite(fpy)):
                    continue
                cx = int(math.floor(fpx / acute_cell))
                cy = int(math.floor(fpy / acute_cell))
                for ax in (cx - 1, cx, cx + 1):
                    for ay in (cy - 1, cy, cy + 1):
                        for j in buckets.get((layer, ax, ay), ()):
                            if j != i:
                                pairs.add((i, j) if i < j else (j, i))
        for i, j in sorted(pairs):
            t1 = net_trs[i]
            t2 = net_trs[j]
            if t1.get('from_arc') and t2.get('from_arc'):
                continue
            if t1.get('layer') != t2.get('layer'):
                continue
            p1a, p1b = (t1['x1_mm'], t1['y1_mm']), (t1['x2_mm'], t1['y2_mm'])
            p2a, p2b = (t2['x1_mm'], t2['y1_mm']), (t2['x2_mm'], t2['y2_mm'])
            triples = []
            for a, b in ((p1a, p1b), (p1b, p1a)):
                for c, d in ((p2a, p2b), (p2b, p2a)):
                    if math.hypot(a[0] - c[0], a[1] - c[1]) < 0.05:
                        triples.append((a, b, d))
                        break
                if triples:
                    break
            if not triples:
                # T/Y 型中段分支：检查任一线段端点是否落在另一线段内部
                for pt, other_end, seg_a, seg_b in (
                    (p2a, p2b, p1a, p1b),
                    (p2b, p2a, p1a, p1b),
                    (p1a, p1b, p2a, p2b),
                    (p1b, p1a, p2a, p2b),
                ):
                    if _point_to_seg_dist(pt, seg_a, seg_b) < 0.05:
                        triples.append((pt, other_end, seg_a))
                        triples.append((pt, other_end, seg_b))
                        break
            for s, e1, e2 in triples:
                v1 = (e1[0] - s[0], e1[1] - s[1])
                v2 = (e2[0] - s[0], e2[1] - s[1])
                l1, l2 = math.hypot(*v1), math.hypot(*v2)
                if l1 > 0.2 and l2 > 0.2:
                    cos_ang = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
                    deg = math.degrees(math.acos(cos_ang))
                    if 1.0 < deg < 44.9:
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
                        break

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
    u = _norm_net_for_match(net_name)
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
