"""高压电源 PCB 工程计算器：IPC-2152 近似载流线宽、过孔载流、安规间距参考与 Net Class 规则生成。

底线：安规电气间隙与爬电距离计算仅作参考，最终须由 PCB 工程师与安规工程师按适用标准
（如 IEC 61851 / GB/T 18487 / IEC 60664-1 / UL）、实际污染等级、海拔与板材 CTI 组别核定。
"""

import json
import math
from pathlib import Path

from office_export import write_docx, write_xlsx


def ipc2152_trace_width_mm(current_a, copper_oz=2.0, delta_t_c=20.0, internal=False):
    """按 IPC-2221/IPC-2152 工程近似公式计算载流线宽（mm）。"""
    if current_a <= 0 or copper_oz <= 0 or delta_t_c <= 0:
        raise ValueError('电流、铜厚和允许温升须为正数')
    k = 0.024 if internal else 0.048
    area_mil2 = (current_a / (k * (delta_t_c**0.44))) ** (1.0 / 0.725)
    thickness_mil = copper_oz * 1.378  # 1oz ≈ 35um ≈ 1.378mil
    width_mil = area_mil2 / thickness_mil
    return {
        'current_a': current_a,
        'copper_oz': copper_oz,
        'delta_t_c': delta_t_c,
        'layer': '内层' if internal else '外层',
        'area_mil2': round(area_mil2, 1),
        'width_mil': round(width_mil, 1),
        'width_mm': round(width_mil * 0.0254, 2),
        'recommended_mm': round(math.ceil(width_mil * 0.0254 * 1.15 * 10) / 10, 2),
        'note': '含 15% 工艺余量；大电流母线建议多层并联铺铜并开窗堆锡评估温升',
    }


def via_current_count(current_a, drill_mm=0.4, plating_um=25.0, delta_t_c=20.0):
    """估算单颗过孔载流（IPC-2221 近似内层系数）与推荐并联最少过孔数。"""
    if drill_mm <= 0 or plating_um <= 0 or delta_t_c <= 0:
        raise ValueError('钻孔直径、镀铜厚度和允许温升须为正数')
    if current_a < 0:
        raise ValueError('电流不能为负数')
    circumference_mm = math.pi * drill_mm
    area_mm2 = circumference_mm * (plating_um * 1e-3)
    area_mil2 = area_mm2 / (0.0254 * 0.0254)
    i_single = 0.024 * (delta_t_c**0.44) * (area_mil2**0.725)
    if current_a == 0:
        count = 0
    else:
        count = max(2, math.ceil(current_a / max(i_single * 0.8, 0.1)))
    return {
        'current_a': current_a,
        'drill_mm': drill_mm,
        'plating_um': plating_um,
        'single_via_a': round(i_single, 2),
        'min_vias_recommended': count,
    }


def _interp(x, pts):
    """在有序 (x_i, y_i) 表点间做分段线性插值，越界钳位到端点。"""
    if x <= pts[0][0]:
        return float(pts[0][1])
    if x >= pts[-1][0]:
        return float(pts[-1][1])
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= x <= x1:
            t = (x - x0) / max(x1 - x0, 1e-9)
            return y0 + t * (y1 - y0)
    return float(pts[-1][1])


# IEC 60664-1:2020 Table F.1：标称系统电压（Vrms/Vdc）× 过电压类别 OVC -> 额定冲击耐压 U_imp (kV)
IEC_60664_1_TABLE_F1 = [
    (150.0, {'I': 0.8, 'II': 1.5, 'III': 2.5, 'IV': 4.0}),
    (300.0, {'I': 1.5, 'II': 2.5, 'III': 4.0, 'IV': 6.0}),
    (600.0, {'I': 2.5, 'II': 4.0, 'III': 6.0, 'IV': 8.0}),
    (1000.0, {'I': 4.0, 'II': 6.0, 'III': 8.0, 'IV': 12.0}),
]
_IMPULSE_SERIES_KV = (0.33, 0.5, 0.8, 1.5, 2.5, 4.0, 6.0, 8.0, 12.0)

# IEC 60664-1:2020 Table F.2：额定冲击耐压 U_imp (kV) -> 非均匀电场最小电气间隙 (mm)
IEC_60664_1_TABLE_F2 = {
    1: [
        (0.33, 0.01),
        (0.5, 0.04),
        (0.8, 0.1),
        (1.5, 0.5),
        (2.5, 1.5),
        (4.0, 3.0),
        (6.0, 5.5),
        (8.0, 8.0),
        (12.0, 14.0),
    ],
    2: [
        (0.33, 0.01),
        (0.5, 0.04),
        (0.8, 0.1),
        (1.5, 0.5),
        (2.5, 1.5),
        (4.0, 3.0),
        (6.0, 5.5),
        (8.0, 8.0),
        (12.0, 14.0),
    ],
    3: [
        (0.33, 0.8),
        (0.5, 0.8),
        (0.8, 0.8),
        (1.5, 0.8),
        (2.5, 1.5),
        (4.0, 3.0),
        (6.0, 5.5),
        (8.0, 8.0),
        (12.0, 14.0),
    ],
}

# IEC 60664-1:2020 Table F.4：工作电压 (V) × 污染等级 (PD) × CTI 材料组 -> 基本绝缘最小爬电距离 (mm)
_F4_VOLTS = (50, 63, 80, 100, 125, 160, 200, 250, 320, 400, 500, 630, 800, 1000)
_F4_ROWS = {
    (1, 'ALL'): (0.04, 0.063, 0.1, 0.16, 0.25, 0.4, 0.63, 1.0, 1.6, 2.0, 2.5, 3.2, 4.0, 5.0),
    (2, 'I'): (0.6, 0.63, 0.67, 0.71, 0.75, 0.8, 1.0, 1.25, 1.6, 2.0, 2.5, 3.2, 4.0, 5.0),
    (2, 'II'): (0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.4, 1.8, 2.2, 2.8, 3.6, 4.5, 5.6, 7.1),
    (2, 'IIIA'): (1.2, 1.25, 1.3, 1.4, 1.5, 1.6, 2.0, 2.5, 3.2, 4.0, 5.0, 6.3, 8.0, 10.0),
    (2, 'IIIB'): (1.2, 1.25, 1.3, 1.4, 1.5, 1.6, 2.0, 2.5, 3.2, 4.0, 5.0, 6.3, 8.0, 10.0),
    (3, 'I'): (1.5, 1.6, 1.7, 1.8, 1.9, 2.0, 2.5, 3.2, 4.0, 5.0, 6.3, 8.0, 10.0, 12.5),
    (3, 'II'): (1.7, 1.8, 1.9, 2.0, 2.1, 2.2, 2.8, 3.6, 4.5, 5.6, 7.1, 9.0, 11.0, 14.0),
    (3, 'IIIA'): (1.9, 2.0, 2.1, 2.2, 2.4, 2.5, 3.2, 4.0, 5.0, 6.3, 8.0, 10.0, 12.5, 16.0),
    (3, 'IIIB'): (1.9, 2.0, 2.1, 2.2, 2.4, 2.5, 3.2, 4.0, 5.0, 6.3, 8.0, 10.0, 12.5, 16.0),
}

# IEC 60664-1:2020 Table A.2：海拔 (>2000m) 电气间隙修正系数
IEC_60664_1_TABLE_A2 = [(2000.0, 1.00), (3000.0, 1.14), (4000.0, 1.29), (5000.0, 1.48)]


def _lookup_u_imp_kv(voltage_v, ovc='II', reinforced=True):
    ovc_key = str(ovc or 'II').upper()
    if ovc_key not in ('I', 'II', 'III', 'IV'):
        ovc_key = 'II'
    base_kv = IEC_60664_1_TABLE_F1[-1][1][ovc_key]
    for vmax, mapping in IEC_60664_1_TABLE_F1:
        if voltage_v <= vmax:
            base_kv = mapping[ovc_key]
            break
    if not reinforced:
        return base_kv
    for candidate in _IMPULSE_SERIES_KV:
        if candidate > base_kv + 1e-6:
            return candidate
    return base_kv


def clearance_creepage_ref(
    voltage_v, pollution_degree=2, altitude_m=2000, cti_group='IIIA', reinforced=True, ovc='II', u_imp_kv=None
):
    """按 IEC 60664-1:2020 Table F.1/F.2/F.4/A.2 查表插值估算电气间隙与爬电距离（mm）。

    电气间隙由额定冲击耐压 U_imp 与过电压类别 OVC 查 Table F.2 并乘以 Table A.2 海拔系数；
    爬电距离由工作电压、污染等级与材料组 CTI 查 Table F.4 插值（加强绝缘 ×2）。
    明确不替代正式安规认证与工程师核定。
    """
    pd = int(pollution_degree)
    if pd not in (1, 2, 3):
        pd = 2
    cti = str(cti_group or 'IIIA').upper()
    if cti not in ('I', 'II', 'IIIA', 'IIIB'):
        cti = 'IIIA'
    eff_uimp = float(u_imp_kv) if u_imp_kv is not None else _lookup_u_imp_kv(voltage_v, ovc=ovc, reinforced=reinforced)
    alt_factor = _interp(float(altitude_m), IEC_60664_1_TABLE_A2)
    base_clr = _interp(eff_uimp, IEC_60664_1_TABLE_F2[pd])
    ref_clr = round(base_clr * alt_factor, 2)

    row_key = (1, 'ALL') if pd == 1 else (pd, cti)
    crp_pts = list(zip(_F4_VOLTS, _F4_ROWS[row_key]))
    base_crp = _interp(float(voltage_v), crp_pts)
    if reinforced:
        base_crp *= 2.0
    ref_crp = round(max(base_crp, ref_clr), 2)
    cti_warning = ''
    if pd == 3 and cti == 'IIIB' and voltage_v > 630:
        cti_warning = (
            'IEC 60664-1 Table F.4 脚注提示：污染等级 3 下材料组 IIIb 不建议用于 >630V 工作电压，'
            '请改用 CTI 更高的 IIIa/II/I 板材并由安规工程师核定。'
        )
    result = {
        'working_voltage_v': voltage_v,
        'insulation_type': '加强绝缘' if reinforced else '基本绝缘',
        'pollution_degree': pd,
        'altitude_m': altitude_m,
        'cti_group': cti,
        'ovc': str(ovc).upper(),
        'u_imp_kv': eff_uimp,
        'altitude_factor': round(alt_factor, 3),
        'ref_clearance_mm': ref_clr,
        'ref_creepage_mm': ref_crp,
        'standard_ref': 'IEC 60664-1:2020 Table F.1 / F.2 / F.4 / A.2',
        'disclaimer': (
            '按 IEC 60664-1:2020 查表插值供初选参考；最终爬电与电气间隙必须由 PCB/安规工程师'
            '依据适用产品标准（IEC 61851 / GB/T 18487 / IEC 60664-1）核定！'
        ),
    }
    if cti_warning:
        result['cti_warning'] = cti_warning
    return result


def default_isolation_spacings(pollution_degree=2, altitude_m=2000, cti_group='IIIA', ovc='II'):
    """7kW 充电模块安规间距唯一数据源（pcb_calc / pcb_review / export_kicad_dru 共用）。"""
    return {
        'PRI_HV__SEC_HV': clearance_creepage_ref(
            750, pollution_degree=pollution_degree, altitude_m=altitude_m, cti_group=cti_group, reinforced=True, ovc=ovc
        ),
        'PRI_HV__LV_CTRL': clearance_creepage_ref(
            450, pollution_degree=pollution_degree, altitude_m=altitude_m, cti_group=cti_group, reinforced=True, ovc=ovc
        ),
        'SEC_HV__LV_CTRL': clearance_creepage_ref(
            750, pollution_degree=pollution_degree, altitude_m=altitude_m, cti_group=cti_group, reinforced=True, ovc=ovc
        ),
        'AC_IN__PE': clearance_creepage_ref(
            264,
            pollution_degree=pollution_degree,
            altitude_m=altitude_m,
            cti_group=cti_group,
            reinforced=False,
            ovc='III',
        ),
        'PRI_HV__PE': clearance_creepage_ref(
            450,
            pollution_degree=pollution_degree,
            altitude_m=altitude_m,
            cti_group=cti_group,
            reinforced=False,
            ovc=ovc,
        ),
        'AC_IN__SEC_HV': clearance_creepage_ref(
            750, pollution_degree=pollution_degree, altitude_m=altitude_m, cti_group=cti_group, reinforced=True, ovc=ovc
        ),
        'SEC_HV__PE': clearance_creepage_ref(
            750, pollution_degree=pollution_degree, altitude_m=altitude_m, cti_group=cti_group, reinforced=True, ovc=ovc
        ),
    }


def generate_7kw_pcb_plan_and_rules(copper_oz=2.0, delta_t_c=20.0):
    """生成 7kW 充电模块典型 PCB 载流表、安规参考间距表、Net Class 规则 JSON 与叠层建议。"""
    current_specs = [
        ('HV_AC_IN', '交流输入大电流（176V 满载限幅 32A）', 32.0),
        ('HV_PFC_BUS', 'PFC 母线直流电流', 18.0),
        ('HV_SEC_OUT', '副边输出最大电流', 20.0),
        ('DRV_ISO', 'SiC 门极峰值/平均驱动走线', 2.0),
        ('LV_CTRL', '低压控制供电', 2.0),
    ]
    traces = []
    vias = []
    for ncls, desc, i_a in current_specs:
        tw = ipc2152_trace_width_mm(i_a, copper_oz=copper_oz, delta_t_c=delta_t_c, internal=False)
        vc = via_current_count(i_a, drill_mm=0.4, plating_um=25.0, delta_t_c=delta_t_c)
        traces.append({'net_class': ncls, 'desc': desc, **tw})
        vias.append({'net_class': ncls, 'desc': desc, **vc})

    src = default_isolation_spacings()
    spacings = [{'pair': k.replace('__', ' <-> '), **v} for k, v in src.items()]

    net_classes = [
        {
            'name': 'HV_AC_IN',
            'voltage_v': 374,
            'isolation_zone': 'PRI_HV',
            'min_width_mm': 2.0,
            'preferred_width_mm': 6.0,
        },
        {
            'name': 'HV_PFC_BUS',
            'voltage_v': 450,
            'isolation_zone': 'PRI_HV',
            'min_width_mm': 1.5,
            'preferred_width_mm': 5.0,
        },
        {
            'name': 'HV_SEC_OUT',
            'voltage_v': 750,
            'isolation_zone': 'SEC_HV',
            'min_width_mm': 2.0,
            'preferred_width_mm': 6.0,
        },
        {
            'name': 'DRV_ISO',
            'voltage_v': 25,
            'isolation_zone': 'DRV_ISO',
            'min_width_mm': 0.35,
            'preferred_width_mm': 0.6,
        },
        {
            'name': 'LV_CTRL',
            'voltage_v': 15,
            'isolation_zone': 'LV_CTRL',
            'min_width_mm': 0.2,
            'preferred_width_mm': 0.3,
        },
        {'name': 'PE_EARTH', 'voltage_v': 0, 'isolation_zone': 'PE', 'min_width_mm': 2.0, 'preferred_width_mm': 4.0},
    ]

    stackup_advice = [
        '推荐 4 层板（2oz/1oz/1oz/2oz）或 6 层板（2oz 外层 + 1~2oz 内层），板厚 1.6mm~2.0mm，FR-4 Tg170。',
        '分区顺序：左侧 AC 输入/EMI/继电器 -> 中左图腾柱 PFC 与母线电容 -> '
        '中部隔离挖槽与主变 T1 -> 中右 CLLC 副边整流与输出接触器 -> 下/边缘独立低压控制/MCU/CAN。',
        '开尔文源（KS）从 4 脚 SiC MOSFET 引脚直接独立走线回隔离驱动参考地，与功率源极铜皮仅在器件封装内单点连接。',
        '高压采样分压电阻串联区域下方各层挖空铺铜，降低局部放电与寄生电容干扰。',
        '跨隔离带（PRI_HV <-> SEC_HV / LV_CTRL）除参考安规间距外，建议开设 >=2mm 宽隔离铣槽并核查结构件距离。',
    ]

    return {
        'copper_oz': copper_oz,
        'delta_t_c': delta_t_c,
        'traces': traces,
        'vias': vias,
        'spacings': spacings,
        'net_classes': net_classes,
        'stackup_advice': stackup_advice,
        'disclaimer': (
            '载流公式基于 IPC-2221/2152 工程近似；安规间距仅供参考，不能代替安规认证与工程师复核，也不代表可直接投板。'
        ),
    }


def export_pcb_calc(calc, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    json_path = folder / 'pcb_rules_and_calc.json'
    xlsx_path = folder / 'pcb_calc_report.xlsx'
    docx_path = folder / 'pcb_calc_report.docx'

    json_path.write_text(json.dumps(calc, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    trace_headers = ['Net Class', '用途', '电流(A)', '铜厚(oz)', '温升(°C)', '理论线宽(mm)', '建议线宽(mm)', '备注']
    trace_rows = [
        [
            t['net_class'],
            t['desc'],
            t['current_a'],
            t['copper_oz'],
            t['delta_t_c'],
            t['width_mm'],
            t['recommended_mm'],
            t['note'],
        ]
        for t in calc['traces']
    ]
    via_headers = ['Net Class', '用途', '电流(A)', '钻孔(mm)', '镀铜(um)', '单孔载流(A)', '最少并联过孔']
    via_rows = [
        [
            v['net_class'],
            v['desc'],
            v['current_a'],
            v['drill_mm'],
            v['plating_um'],
            v['single_via_a'],
            v['min_vias_recommended'],
        ]
        for v in calc['vias']
    ]
    spc_headers = [
        '隔离边界',
        '工作电压(V)',
        '绝缘类型',
        '污染等级',
        '海拔(m)',
        'CTI',
        '参考间隙(mm)',
        '参考爬电(mm)',
        '声明',
    ]
    spc_rows = [
        [
            s['pair'],
            s['working_voltage_v'],
            s['insulation_type'],
            s['pollution_degree'],
            s['altitude_m'],
            s['cti_group'],
            s['ref_clearance_mm'],
            s['ref_creepage_mm'],
            s['disclaimer'],
        ]
        for s in calc['spacings']
    ]
    write_xlsx(
        xlsx_path,
        [
            {'title': '载流线宽计算', 'headers': trace_headers, 'rows': trace_rows},
            {'title': '过孔载流计算', 'headers': via_headers, 'rows': via_rows},
            {'title': '安规间距参考', 'headers': spc_headers, 'rows': spc_rows},
        ],
    )
    write_docx(
        docx_path,
        '7kW 直流充电模块 PCB 载流与高压规则计算书',
        f'铜厚：{calc["copper_oz"]} oz | 允许温升：{calc["delta_t_c"]} °C',
        banners=[{'level': 'warning', 'title': '边界声明', 'text': calc['disclaimer']}],
        sections=[
            {
                'heading': '一、载流线宽与过孔计算',
                'tables': [{'headers': trace_headers, 'rows': trace_rows}, {'headers': via_headers, 'rows': via_rows}],
            },
            {'heading': '二、高压隔离间距参考', 'tables': [{'headers': spc_headers, 'rows': spc_rows}]},
            {'heading': '三、叠层与分区布局建议', 'paragraphs': calc['stackup_advice']},
        ],
    )
    return {'json': str(json_path), 'xlsx': str(xlsx_path), 'docx': str(docx_path)}


def export_kicad_dru(path, *, project_note='7kW SiC DC Charger (KiCad 9+)'):
    """导出 KiCad 9+ 高压安全自定义规则（.kicad_dru），数值严格来自 IEC 60664-1 唯一数据源。

    按行业最佳实践：绝不写入无条件的通用 clearance/edge_clearance 规则，
    避免静默覆盖板厂最小间距或高压 Net Class 间距！仅针对 HV Net Class 施加加强绝缘约束。
    """
    src = default_isolation_spacings()
    ps = src['PRI_HV__SEC_HV']
    pl = src['PRI_HV__LV_CTRL']
    sl = src['SEC_HV__LV_CTRL']
    ap = src['AC_IN__PE']
    asec = src['AC_IN__SEC_HV']
    spe = src['SEC_HV__PE']
    lines = [
        '(version 1)',
        f'# {project_note} — High-Voltage Creepage & Clearance Custom Rules (KiCad 9+ only)',
        '# Source: IEC 60664-1:2020 Table F.1 / F.2 / F.4 / A.2 (PD2, CTI IIIa, <=2000m).',
        '# NOTE: No unconditional fab-minimum clearance rule is written here so it never overrides',
        '#       Board Setup -> Constraints or Net Class clearances.',
        '# Required Net Classes: AC_IN, PRI_HV, SEC_HV, LV_CTRL, PE',
        '# Disclaimer: Starting values only. Final creepage/clearance MUST be verified against',
        '#             IEC 61851 / GB/T 18487 / IEC 60664-1 with actual pollution degree & CTI.',
        '',
        '(rule "HV_AC_IN to PE: basic clearance"',
        f'\t(constraint clearance (min {ap["ref_clearance_mm"]:g}mm))',
        "\t(condition \"(A.hasNetclass('AC_IN') && B.hasNetclass('PE')) "
        "|| (A.hasNetclass('PE') && B.hasNetclass('AC_IN'))\"))",
        '(rule "HV_AC_IN to PE: basic creepage"',
        f'\t(constraint creepage (min {ap["ref_creepage_mm"]:g}mm))',
        "\t(condition \"(A.hasNetclass('AC_IN') && B.hasNetclass('PE')) "
        "|| (A.hasNetclass('PE') && B.hasNetclass('AC_IN'))\"))",
        '(rule "PRI_HV to SEC_HV: reinforced clearance"',
        f'\t(constraint clearance (min {ps["ref_clearance_mm"]:g}mm))',
        "\t(condition \"(A.hasNetclass('PRI_HV') && B.hasNetclass('SEC_HV')) "
        "|| (A.hasNetclass('SEC_HV') && B.hasNetclass('PRI_HV'))\"))",
        '(rule "PRI_HV to SEC_HV: reinforced creepage"',
        f'\t(constraint creepage (min {ps["ref_creepage_mm"]:g}mm))',
        "\t(condition \"(A.hasNetclass('PRI_HV') && B.hasNetclass('SEC_HV')) "
        "|| (A.hasNetclass('SEC_HV') && B.hasNetclass('PRI_HV'))\"))",
        '(rule "PRI_HV to LV_CTRL: reinforced clearance"',
        f'\t(constraint clearance (min {pl["ref_clearance_mm"]:g}mm))',
        "\t(condition \"(A.hasNetclass('PRI_HV') && B.hasNetclass('LV_CTRL')) "
        "|| (A.hasNetclass('LV_CTRL') && B.hasNetclass('PRI_HV'))\"))",
        '(rule "PRI_HV to LV_CTRL: reinforced creepage"',
        f'\t(constraint creepage (min {pl["ref_creepage_mm"]:g}mm))',
        "\t(condition \"(A.hasNetclass('PRI_HV') && B.hasNetclass('LV_CTRL')) "
        "|| (A.hasNetclass('LV_CTRL') && B.hasNetclass('PRI_HV'))\"))",
        '(rule "SEC_HV to LV_CTRL: reinforced clearance"',
        f'\t(constraint clearance (min {sl["ref_clearance_mm"]:g}mm))',
        "\t(condition \"(A.hasNetclass('SEC_HV') && B.hasNetclass('LV_CTRL')) "
        "|| (A.hasNetclass('LV_CTRL') && B.hasNetclass('SEC_HV'))\"))",
        '(rule "SEC_HV to LV_CTRL: reinforced creepage"',
        f'\t(constraint creepage (min {sl["ref_creepage_mm"]:g}mm))',
        "\t(condition \"(A.hasNetclass('SEC_HV') && B.hasNetclass('LV_CTRL')) "
        "|| (A.hasNetclass('LV_CTRL') && B.hasNetclass('SEC_HV'))\"))",
        '(rule "AC_IN to SEC_HV: reinforced clearance"',
        f'\t(constraint clearance (min {asec["ref_clearance_mm"]:g}mm))',
        "\t(condition \"(A.hasNetclass('AC_IN') && B.hasNetclass('SEC_HV')) "
        "|| (A.hasNetclass('SEC_HV') && B.hasNetclass('AC_IN'))\"))",
        '(rule "AC_IN to SEC_HV: reinforced creepage"',
        f'\t(constraint creepage (min {asec["ref_creepage_mm"]:g}mm))',
        "\t(condition \"(A.hasNetclass('AC_IN') && B.hasNetclass('SEC_HV')) "
        "|| (A.hasNetclass('SEC_HV') && B.hasNetclass('AC_IN'))\"))",
        '(rule "SEC_HV to PE: reinforced clearance"',
        f'\t(constraint clearance (min {spe["ref_clearance_mm"]:g}mm))',
        "\t(condition \"(A.hasNetclass('SEC_HV') && B.hasNetclass('PE')) "
        "|| (A.hasNetclass('PE') && B.hasNetclass('SEC_HV'))\"))",
        '(rule "SEC_HV to PE: reinforced creepage"',
        f'\t(constraint creepage (min {spe["ref_creepage_mm"]:g}mm))',
        "\t(condition \"(A.hasNetclass('SEC_HV') && B.hasNetclass('PE')) "
        "|| (A.hasNetclass('PE') && B.hasNetclass('SEC_HV'))\"))",
        '',
    ]
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('\n'.join(lines), encoding='utf-8')
    return str(p)
