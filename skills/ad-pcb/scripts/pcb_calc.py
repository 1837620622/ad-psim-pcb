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
    circumference_mm = math.pi * drill_mm
    area_mm2 = circumference_mm * (plating_um * 1e-3)
    area_mil2 = area_mm2 / (0.0254 * 0.0254)
    i_single = 0.024 * (delta_t_c**0.44) * (area_mil2**0.725)
    count = max(2, math.ceil(current_a / max(i_single * 0.8, 0.1)))
    return {
        'current_a': current_a,
        'drill_mm': drill_mm,
        'plating_um': plating_um,
        'single_via_a': round(i_single, 2),
        'min_vias_recommended': count,
    }


def clearance_creepage_ref(voltage_v, pollution_degree=2, altitude_m=2000, cti_group='IIIA', reinforced=True):
    """给出可参考的电气间隙与爬电距离估算值（mm），明确不替代正式安规认证判定。"""
    # 海拔修正系数（>2000m 按 IEC 60664-1 近似查表放大）
    alt_factor = 1.0 if altitude_m <= 2000 else 1.0 + (altitude_m - 2000) / 1000.0 * 0.14
    base_clr = 1.5 if voltage_v <= 300 else (3.0 if voltage_v <= 600 else (4.0 if voltage_v <= 800 else 5.5))
    if reinforced:
        base_clr *= 2.0
    # 爬电按 CTI 与污染等级系数估算
    pd_factor = {1: 0.7, 2: 1.0, 3: 1.6}.get(int(pollution_degree), 1.0)
    cti_factor = {'I': 0.8, 'II': 0.9, 'IIIA': 1.0, 'IIIB': 1.15}.get(str(cti_group).upper(), 1.0)
    base_crp = (voltage_v / 100.0) * 1.0 * pd_factor * cti_factor
    if reinforced:
        base_crp *= 2.0
    base_crp = max(base_crp, base_clr)
    return {
        'working_voltage_v': voltage_v,
        'insulation_type': '加强绝缘' if reinforced else '基本绝缘',
        'pollution_degree': pollution_degree,
        'altitude_m': altitude_m,
        'cti_group': cti_group,
        'ref_clearance_mm': round(base_clr * alt_factor, 2),
        'ref_creepage_mm': round(base_crp, 2),
        'disclaimer': (
            '仅供参考初选，最终爬电与电气间隙必须由 PCB/安规工程师依据适用标准'
            '（IEC 61851 / GB/T 18487 / IEC 60664）核定！'
        ),
    }


def generate_7kw_pcb_plan_and_rules(copper_oz=2.0, delta_t_c=20.0):
    """生成 7kW 充电模块典型 PCB 载流表、安规参考间距表、Net Class 规则 JSON 与叠层建议。"""
    current_specs = [
        ('HV_AC_IN', '交流输入大电流（176V 满载）', 42.0),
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

    spacings = [
        {'pair': 'PRI_HV <-> SEC_HV', **clearance_creepage_ref(750, reinforced=True)},
        {'pair': 'PRI_HV <-> LV_CTRL', **clearance_creepage_ref(450, reinforced=True)},
        {'pair': 'SEC_HV <-> LV_CTRL', **clearance_creepage_ref(750, reinforced=True)},
        {'pair': 'AC_IN <-> PE', **clearance_creepage_ref(374, reinforced=False)},
        {'pair': 'PFC_BUS_P <-> PGND_PFC', **clearance_creepage_ref(450, reinforced=False)},
    ]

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
    """导出 KiCad 9+ 高压安全自定义规则（.kicad_dru）。

    按行业最佳实践：绝不写入无条件的通用 clearance/edge_clearance 规则，
    避免静默覆盖板厂最小间距或高压 Net Class 间距！仅针对 HV Net Class 施加加强绝缘约束。
    """
    lines = [
        '(version 1)',
        f'# {project_note} — High-Voltage Creepage & Clearance Custom Rules (KiCad 9+ only)',
        '# NOTE: No unconditional fab-minimum clearance rule is written here so it never overrides',
        '#       Board Setup -> Constraints or Net Class clearances.',
        '# Required Net Classes: AC_IN, PRI_HV, SEC_HV, LV_CTRL, PE',
        '# Disclaimer: Starting values only. Final creepage/clearance MUST be verified against',
        '#             IEC 61851 / GB/T 18487 / IEC 60664-1 with actual pollution degree & CTI.',
        '',
        '(rule "HV_AC_IN functional: clearance"',
        '\t(constraint clearance (min 2.5mm))',
        "\t(condition \"(A.hasNetclass('AC_IN') && B.hasNetclass('AC_IN')) && A.Net != B.Net\"))",
        '(rule "HV_AC_IN functional: creepage"',
        '\t(constraint creepage (min 3.2mm))',
        "\t(condition \"(A.hasNetclass('AC_IN') && B.hasNetclass('AC_IN')) && A.Net != B.Net\"))",
        '(rule "PRI_HV to SEC_HV: reinforced clearance"',
        '\t(constraint clearance (min 6.4mm))',
        "\t(condition \"(A.hasNetclass('PRI_HV') && B.hasNetclass('SEC_HV')) "
        "|| (A.hasNetclass('SEC_HV') && B.hasNetclass('PRI_HV'))\"))",
        '(rule "PRI_HV to SEC_HV: reinforced creepage"',
        '\t(constraint creepage (min 8.0mm))',
        "\t(condition \"(A.hasNetclass('PRI_HV') && B.hasNetclass('SEC_HV')) "
        "|| (A.hasNetclass('SEC_HV') && B.hasNetclass('PRI_HV'))\"))",
        '(rule "HV to LV_CTRL: reinforced clearance"',
        '\t(constraint clearance (min 5.0mm))',
        "\t(condition \"((A.hasNetclass('PRI_HV') || A.hasNetclass('SEC_HV') || A.hasNetclass('AC_IN')) "
        "&& B.hasNetclass('LV_CTRL')) || ((B.hasNetclass('PRI_HV') || B.hasNetclass('SEC_HV') "
        "|| B.hasNetclass('AC_IN')) && A.hasNetclass('LV_CTRL'))\"))",
        '(rule "HV to LV_CTRL: reinforced creepage"',
        '\t(constraint creepage (min 6.4mm))',
        "\t(condition \"((A.hasNetclass('PRI_HV') || A.hasNetclass('SEC_HV') || A.hasNetclass('AC_IN')) "
        "&& B.hasNetclass('LV_CTRL')) || ((B.hasNetclass('PRI_HV') || B.hasNetclass('SEC_HV') "
        "|| B.hasNetclass('AC_IN')) && A.hasNetclass('LV_CTRL'))\"))",
        '',
    ]
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('\n'.join(lines), encoding='utf-8')
    return str(p)
