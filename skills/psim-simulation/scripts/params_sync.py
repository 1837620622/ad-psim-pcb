"""单一参数源同步与 7kW 直流充电模块设计计算书。

一份 params.json 同时生成：
1. AD 原理图器件值映射与更新副本；
2. PSIM 参数文件 params.txt（可直接用于 Parameter File）；
3. Simulink 初始化脚本 init_params.m；
4. 设计计算书（JSON、Markdown、XLSX、DOCX），每项写清公式、显式假设、计算值和推荐标称值。

三项技能各带一份相同的副本。只依赖 Python 3.10+ 标准库。
"""

import argparse
import copy
import json
import math
from pathlib import Path
import re
import sys

DEFAULT_SPEC = {
    'project_name': '7kW_DC_Charger_Module',
    'topology': '图腾柱无桥 SiC PFC + 隔离全桥 CLLC',
    'input': {
        'vac_nom_rms': 220.0,
        'vac_min_rms': 176.0,
        'vac_max_rms': 264.0,
        'f_line_hz': 50.0,
        'pf_target': 0.99,
    },
    'output': {
        'p_rated_w': 7000.0,
        'vout_min': 200.0,
        'vout_nom': 500.0,
        'vout_max': 750.0,
        'iout_max': 20.0,
        'vout_ripple_pct': 1.0,
    },
    'pfc': {
        'vbus_nom': 400.0,
        'vbus_max': 450.0,
        'vbus_ripple_vpp': 20.0,
        'fsw_min_hz': 60000.0,
        'fsw_nom_hz': 80000.0,
        'fsw_max_hz': 120000.0,
        'inductor_ripple_ratio': 0.30,
        'eff_est': 0.985,
        'cbus_unit_uf': 470.0,
        'cbus_unit_v': 450.0,
    },
    'cllc': {
        'fr_hz': 80000.0,
        'fsw_min_hz': 55000.0,
        'fsw_max_hz': 140000.0,
        'k_lm_lr': 6.0,
        'q_nom': 0.45,
        'eff_est': 0.975,
        'deadtime_ns': 250.0,
    },
    'sic_driver': {
        'mosfet_mpn': 'C3M0032120K',
        'vds_rated': 1200.0,
        'qg_nc': 120.0,
        'v_gs_on': 15.0,
        'v_gs_off': -4.0,
        'rg_on_ohm': 5.1,
        'rg_off_ohm': 2.2,
        'r_drv_int_ohm': 1.5,
        'fsw_hz': 80000.0,
    },
    'sensing': {
        'adc_vref': 3.3,
        'adc_headroom': 0.85,
        'res_pkg_vmax': 200.0,
        'res_derate_v': 0.75,
        'res_pkg_pmax': 0.25,
        'res_derate_p': 0.50,
        'divider_current_ma': 0.30,
        'ac_fc_hz': 5000.0,
        'dc_fc_hz': 2000.0,
    },
    'binding': {
        'L_pfc': ['L_PFC1', 'L1'],
        'C_bus_unit': ['C_BUS1', 'C_BUS2', 'C_BUS3', 'C_BUS4'],
        'L_r1': ['L_R1', 'Lr1'],
        'C_r1': ['C_R1', 'Cr1'],
        'L_r2': ['L_R2', 'Lr2'],
        'C_r2': ['C_R2', 'Cr2'],
        'L_m': ['T1'],
    },
}

UNIT_SCALE = {
    'p': 1e-12,
    'n': 1e-9,
    'u': 1e-6,
    'µ': 1e-6,
    'μ': 1e-6,
    'm': 1e-3,
    '': 1.0,
    'R': 1.0,
    'r': 1.0,
    'k': 1e3,
    'K': 1e3,
    'M': 1e6,
    'G': 1e9,
}


def parse_si(text):
    """解析工程值字符串（如 '220uH', '4.7k', '4R7', '0R', '470μF/450V', '100 kVdc', '4.7 kΩ±1%', '7 kW'）为 SI 数值。"""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        value = float(text)
        return value if math.isfinite(value) else None
    s = str(text or '').strip()
    if not s:
        return None
    # 统一 Unicode Ohm Sign (U+2126) -> Greek Omega (U+03A9)
    s = s.replace('\u2126', 'Ω')
    # 剥离前导 AC/DC、AC、DC 前缀 token（支持空格或紧贴数字，如 'AC/DC 100V'/'AC220V'/'DC750V'），再取斜杠前的耐压段
    s = re.sub(r'^(?:AC|DC)(?:\s*/\s*(?:AC|DC))?(?:\s+|(?=[+-]?(?:\d|\.\d)))', '', s, flags=re.I)
    # 去掉斜杠后的耐压描述（如 '470uF/450V'）
    s = s.split('/', 1)[0].strip()
    if not s:
        return None
    # 优先处理 SPICE/工程 'meg'/'MEG'（兆，1e6）
    m_meg = re.match(
        r'^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(?i:meg)(?:ohm|Ω|r)?(?=$|[\s,(;±%+/])',
        s,
    )
    if m_meg:
        return float(m_meg.group(1)) * 1e6
    # 合并数值与 SI 词头/单位之间的空白（支持 ± ; % 紧邻精度后缀与大小写无关 DC/AC/RMS/PK）
    unit_tail = r'(?:[Hh][Zz]|[Oo][Hh][Mm]|[FfHhΩRrVvAaWwSsCc](?:[Dd][Cc]|[Aa][Cc]|[Rr][Mm][Ss]|[Pp][Kk])?)?'
    s = re.sub(
        rf'(?<=[0-9])\s+(?=[pnuµμmRrKkMG]{unit_tail}(?=$|[\s,(;±%+]))',
        '',
        s,
    )
    # 提取首个完整 token（截断 ±1%、;、空格、逗号、左括号后的说明）
    token = re.split(r'[\s,(;±%]', s, maxsplit=1)[0].strip()
    if not token:
        return None
    # 处理 4k7、2u2、4R7、0R01、1m5 这种缩写写法
    m2 = re.fullmatch(rf'(\d+)([pnuµμmRrKkMG])(\d+){unit_tail}', token)
    if m2:
        val = float(f'{m2.group(1)}.{m2.group(3)}')
        return val * UNIT_SCALE[m2.group(2)]
    match = re.fullmatch(
        rf'([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([pnuµμmRrKkMG]?)\s*{unit_tail}',
        token,
    )
    if not match:
        return None
    return float(match.group(1)) * UNIT_SCALE.get(match.group(2), 1.0)


def fmt_eng(value, unit='', digits=3):
    """把 SI 数值格式化成工程后缀字符串（不用 µ 以兼容 AD GBK 编码）。"""
    if value == 0:
        return f'0{unit}'
    prefixes = ((1e9, 'G'), (1e6, 'M'), (1e3, 'k'), (1, ''), (1e-3, 'm'), (1e-6, 'u'), (1e-9, 'n'), (1e-12, 'p'))
    for scale, sym in prefixes:
        if abs(value) >= scale * 0.9999:
            return f'{value / scale:.{digits}g}{sym}{unit}'
    return f'{value / 1e-12:.{digits}g}p{unit}'


def _merge(base, override):
    result = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _merge(result[k], v)
        else:
            result[k] = copy.deepcopy(v)
    return result


def _fha_gain(fn, q, k):
    """CLLC（对称谐振腔近似）基波谐波近似电压增益 M(fn)。"""
    term1 = 1.0 + 1.0 / k - 1.0 / (k * fn * fn)
    term2 = q * (fn - 1.0 / fn)
    return 1.0 / math.sqrt(term1 * term1 + term2 * term2)


def calculate_design(spec=None):
    """按规格书生成完整 7kW 直流充电模块设计计算书与同步参数。"""
    s = _merge(DEFAULT_SPEC, spec or {})
    inp, out, pfc, cllc, drv, sens = s['input'], s['output'], s['pfc'], s['cllc'], s['sic_driver'], s['sensing']

    items = []

    def add(section, name, symbol, formula, assumptions, value_si, unit, recommended, notes=''):
        items.append(
            {
                'section': section,
                'name': name,
                'symbol': symbol,
                'formula': formula,
                'assumptions': assumptions,
                'value': float(f'{value_si:.6g}') if value_si else 0.0,
                'unit': unit,
                'recommended': recommended,
                'notes': notes,
            }
        )

    # 1. 输入/输出边界
    p_rated = float(out['p_rated_w'])
    eta_total = float(pfc['eff_est']) * float(cllc['eff_est'])
    pin_max = p_rated / eta_total
    vac_min, vac_nom, vac_max = float(inp['vac_min_rms']), float(inp['vac_nom_rms']), float(inp['vac_max_rms'])
    pf = float(inp['pf_target'])
    iin_max_rms = pin_max / (vac_min * pf)
    iin_nom_rms = pin_max / (vac_nom * pf)
    iin_min_rms = pin_max / (vac_max * pf)
    iin_max_pk = iin_max_rms * math.sqrt(2)
    v_knee = p_rated / float(out['iout_max'])

    add(
        '1. 系统边界',
        '额定输出功率 / 总效率估算',
        'P_in,max',
        'P_in,max = P_out / (eta_PFC * eta_CLLC)',
        f'eta_PFC={pfc["eff_est"]}, eta_CLLC={cllc["eff_est"]}, PF={pf}',
        pin_max,
        'W',
        f'{pin_max:.0f} W (总效率估算 {eta_total * 100:.1f}%)',
        f'恒流区 {out["vout_min"]:.0f}~{v_knee:.0f}V @ {out["iout_max"]:.0f}A，'
        f'恒功率区 {v_knee:.0f}~{out["vout_max"]:.0f}V @ {p_rated:.0f}W',
    )
    add(
        '1. 系统边界',
        '最低输入电压满载电流（有效值/峰值）',
        'I_in,max_rms',
        'I_in,max_rms = P_in,max / (V_ac,min * PF)',
        f'V_ac,min={vac_min:.0f}Vrms',
        iin_max_rms,
        'A',
        f'RMS={iin_max_rms:.1f}A, Peak={iin_max_pk:.1f}A',
        f'标称220V下={iin_nom_rms:.1f}A；高压264V下={iin_min_rms:.1f}A；建议输入保险丝>=63A/慢断（按启动与降额复核）',
    )

    # 2. 图腾柱 PFC 电感
    vbus_nom = float(pfc['vbus_nom'])
    vbus_max = float(pfc['vbus_max'])
    f_pfc = float(pfc['fsw_nom_hz'])
    ripple_ratio = float(pfc['inductor_ripple_ratio'])
    di_max = iin_max_pk * ripple_ratio
    # 最恶劣电流纹波点位于 D = 0.5（Vin_inst = Vbus / 2）
    l_pfc = vbus_nom / (4.0 * f_pfc * di_max)
    il_pk = iin_max_pk + di_max / 2.0
    e_lpfc = 0.5 * l_pfc * il_pk * il_pk
    add(
        '2. 图腾柱 PFC',
        'PFC 升压电感',
        'L_pfc',
        'L_pfc = V_bus / (4 * f_sw * delta_I_L); delta_I_L = r * I_in,pk',
        f'V_bus={vbus_nom:.0f}V, f_sw={f_pfc / 1e3:.0f}kHz, 纹波率 r={ripple_ratio * 100:.0f}%, D=0.5 最恶劣点',
        l_pfc,
        'H',
        f'{fmt_eng(math.ceil(l_pfc * 1e6 / 10) * 10e-6, "H")} (计算 {l_pfc * 1e6:.1f}uH)',
        f'峰值电流 {il_pk:.1f}A，储能 {e_lpfc * 1e3:.1f}mJ；若采用 60kHz 最低频工作需进一步加大电感量并校核磁饱和',
    )

    # 3. PFC 母线电容
    dv_bus = float(pfc['vbus_ripple_vpp'])
    f_line = float(inp['f_line_hz'])
    cbus_min = pin_max / (2.0 * math.pi * f_line * vbus_nom * dv_bus)
    unit_uf = float(pfc['cbus_unit_uf'])
    n_cbus = max(2, math.ceil((cbus_min * 1e6) / unit_uf))
    # 估算工频二倍频电容纹波电流 RMS（忽略高频分量近似）
    i_cbus_lf_rms = (pin_max / vbus_nom) / math.sqrt(2.0)
    cbus_total_f = n_cbus * unit_uf * 1e-6
    add(
        '2. 图腾柱 PFC',
        'PFC 直流母线电容',
        'C_bus',
        'C_bus >= P_in,max / (2 * pi * f_line * V_bus * delta_V_bus,pp)',
        f'f_line={f_line:.0f}Hz, V_bus={vbus_nom:.0f}V, delta_V_bus={dv_bus:.0f}Vpp',
        cbus_min,
        'F',
        f'{n_cbus} 颗 {unit_uf:.0f}uF/{pfc["cbus_unit_v"]:.0f}V 并联 (总 {n_cbus * unit_uf:.0f}uF)',
        f'工频二倍频纹波电流约 {i_cbus_lf_rms:.1f}A_rms；'
        '须再就近并联 450V~630V 薄膜吸收电容（如 2~4.7uF）吸收高频脉动；'
        f'注：{pfc["cbus_unit_v"]:.0f}V 电容在 {vbus_nom:.0f}V 母线下裕量 '
        f'{((float(pfc["cbus_unit_v"]) - vbus_nom) / float(pfc["cbus_unit_v"]) * 100.0):.1f}%'
        f'（按 0.8 降额建议 >= {vbus_nom / 0.8:.0f}V）',
    )

    # 4. CLLC 谐振腔
    vout_nom = float(out['vout_nom'])
    vout_min = float(out['vout_min'])
    vout_max = float(out['vout_max'])
    n_turn = vbus_nom / vout_nom
    fr = float(cllc['fr_hz'])
    q = float(cllc['q_nom'])
    k = float(cllc['k_lm_lr'])
    rl_nom = (vout_nom * vout_nom) / p_rated
    rac = (8.0 * n_turn * n_turn / (math.pi * math.pi)) * rl_nom
    lr1 = (q * rac) / (2.0 * math.pi * fr)
    cr1 = 1.0 / (2.0 * math.pi * fr * q * rac)
    lm = k * lr1
    lr2 = lr1 / (n_turn * n_turn)
    cr2 = cr1 * (n_turn * n_turn)
    # 估算谐振电流 RMS 与电容峰值电压（满载谐振点近似）
    ipri_load_rms = (math.pi / (2.0 * math.sqrt(2.0))) * (p_rated / vbus_nom)
    im_pk = (vbus_nom * 1.0) / (4.0 * fr * lm)
    ir_rms = math.sqrt(ipri_load_rms * ipri_load_rms + (im_pk / math.sqrt(3.0)) ** 2)
    vcr1_pk = (ir_rms * math.sqrt(2.0)) / (2.0 * math.pi * fr * cr1)
    m_min_req = vout_min / vout_nom
    m_max_req = vout_max / vout_nom
    m_at_fmin = _fha_gain(float(cllc['fsw_min_hz']) / fr, q, k)
    m_at_fmax = _fha_gain(float(cllc['fsw_max_hz']) / fr, q, k)

    add(
        '3. 隔离 CLLC',
        '变压器原副边匝比',
        'n',
        'n = Np / Ns = V_bus,nom / V_out,nom',
        f'V_bus,nom={vbus_nom:.0f}V, V_out,nom={vout_nom:.0f}V',
        n_turn,
        'Np/Ns',
        f'{n_turn:.3f} (如 16:20 即 4:5)',
        f'所需增益范围 M={m_min_req:.2f}~{m_max_req:.2f}；'
        f'低频 {cllc["fsw_min_hz"] / 1e3:.0f}kHz 增益约 {m_at_fmin:.2f}，'
        f'高频 {cllc["fsw_max_hz"] / 1e3:.0f}kHz 增益约 {m_at_fmax:.2f}'
        '（需结合变频+移相或调母线电压覆盖 200~750V 宽范围）',
    )
    add(
        '3. 隔离 CLLC',
        '原边谐振电感（含漏感）',
        'Lr1',
        'R_ac = (8*n^2/pi^2)*R_L; Lr1 = Q*R_ac / (2*pi*fr)',
        f'R_L={rl_nom:.2f}Ohm, R_ac={rac:.2f}Ohm, Q={q}, fr={fr / 1e3:.0f}kHz',
        lr1,
        'H',
        f'{fmt_eng(lr1, "H")}',
        f'谐振电流约 {ir_rms:.1f}A_rms；须扣除变压器原边实测漏感后再定外置电感值',
    )
    add(
        '3. 隔离 CLLC',
        '原边谐振电容',
        'Cr1',
        'Cr1 = 1 / (2*pi*fr*Q*R_ac)',
        f'fr={fr / 1e3:.0f}kHz, Q={q}',
        cr1,
        'F',
        f'{fmt_eng(cr1, "F")} (耐压 >= 1000Vdc 薄膜/C0G)',
        f'额定谐振点峰值电压约 {vcr1_pk:.0f}V（轻载/启动/过载下会更高，须按最高电压再留裕量）',
    )
    add(
        '3. 隔离 CLLC',
        '励磁电感',
        'Lm',
        'Lm = k * Lr1',
        f'k=Lm/Lr1={k}',
        lm,
        'H',
        f'{fmt_eng(lm, "H")}',
        f'死区时间 {cllc["deadtime_ns"]:.0f}ns 内需满足励磁电流峰值 {im_pk:.1f}A 可完成 Coss 充放电以实现 ZVS',
    )
    add(
        '3. 隔离 CLLC',
        '副边折算谐振电感/电容',
        'Lr2 / Cr2',
        'Lr2 = Lr1 / n^2; Cr2 = n^2 * Cr1',
        f'对称 CLLC 折算，n={n_turn:.3f}',
        lr2,
        'H',
        f'Lr2={fmt_eng(lr2, "H")}, Cr2={fmt_eng(cr2, "F")}',
        '实际工程中副边亦可通过变压器副边漏感承担部分或全部 Lr2',
    )

    # 5. SiC 驱动功率
    qg = float(drv['qg_nc']) * 1e-9
    dv_gs = float(drv['v_gs_on']) - float(drv['v_gs_off'])
    f_drv = float(drv['fsw_hz'])
    p_drv = qg * dv_gs * f_drv
    p_drv_supply = p_drv * 2.5 + 0.35
    ig_on_pk = dv_gs / (float(drv['rg_on_ohm']) + float(drv['r_drv_int_ohm']))
    ig_off_pk = dv_gs / (float(drv['rg_off_ohm']) + float(drv['r_drv_int_ohm']))
    p_rg_on = 0.5 * p_drv * (float(drv['rg_on_ohm']) / (float(drv['rg_on_ohm']) + float(drv['r_drv_int_ohm'])))
    p_rg_off = 0.5 * p_drv * (float(drv['rg_off_ohm']) / (float(drv['rg_off_ohm']) + float(drv['r_drv_int_ohm'])))
    add(
        '4. SiC 隔离驱动',
        '单管门极驱动功率',
        'P_drv',
        'P_drv = Q_g * (V_on - V_off) * f_sw',
        f'{drv["mosfet_mpn"]}: Q_g={drv["qg_nc"]}nC, '
        f'Vgs={drv["v_gs_on"]:+.0f}/{drv["v_gs_off"]:+.0f}V, fsw={f_drv / 1e3:.0f}kHz',
        p_drv,
        'W',
        f'理论 {p_drv:.2f}W，每路隔离电源建议 >= {max(1.5, p_drv_supply):.1f}W',
        f'峰值拉电流约 {ig_on_pk:.2f}A / 灌电流约 {ig_off_pk:.2f}A；'
        f'Rg_on 功耗 {p_rg_on:.2f}W，Rg_off 功耗 {p_rg_off:.2f}W'
        '（若按 120kHz 最高频设计，功率乘以 1.5）',
    )

    # 6. 高压采样分压网络
    v_adc_full = float(sens['adc_vref']) * float(sens['adc_headroom'])
    v_res_allow = float(sens['res_pkg_vmax']) * float(sens['res_derate_v'])
    p_res_allow = float(sens['res_pkg_pmax']) * float(sens['res_derate_p'])
    i_div = float(sens['divider_current_ma']) * 1e-3
    for label, v_peak, fc in (
        ('AC 输入电压采样（峰值）', vac_max * math.sqrt(2.0), float(sens['ac_fc_hz'])),
        ('PFC 母线电压采样', vbus_max, float(sens['dc_fc_hz'])),
        ('副边输出电压采样', vout_max, float(sens['dc_fc_hz'])),
    ):
        r_total = v_peak / i_div
        n_ser = max(2, math.ceil(v_peak / v_res_allow))
        r_each = r_total / n_ser
        p_each = (v_peak / n_ser) ** 2 / r_each
        # 下电阻匹配 ADC 满量程留余量
        r_bot = r_total * v_adc_full / max(v_peak - v_adc_full, 1.0)
        c_filt = 1.0 / (2.0 * math.pi * r_bot * fc)
        note = (
            f'单颗耐压折算 {v_res_allow:.0f}V，每颗压降 {v_peak / n_ser:.0f}V，功耗 {p_each * 1e3:.1f}mW'
            f'（限值 {p_res_allow * 1e3:.0f}mW）；'
        )
        if p_each > p_res_allow:
            note += '警告：单颗功耗超限，请增大总阻值或换更大封装！'
        add(
            '5. 高压采样分压',
            label,
            'R_div',
            'N_ser >= ceil(V_pk / (V_pkg * derate)); R_bot = R_top * V_adc / (V_pk - V_adc)',
            f'V_pk={v_peak:.0f}V, I_div={sens["divider_current_ma"]}mA, V_adc,max={v_adc_full:.2f}V, fc={fc:.0f}Hz',
            r_total,
            'Ohm',
            f'{n_ser} 颗 {fmt_eng(r_each, "Ohm")} 串联 + 下电阻 {fmt_eng(r_bot, "Ohm")} + C_f={fmt_eng(c_filt, "F")}',
            note,
        )

    sync_values = {
        'L_pfc': l_pfc,
        'C_bus_total': cbus_total_f,
        'C_bus_unit': unit_uf * 1e-6,
        'C_bus_count': n_cbus,
        'V_bus_nom': vbus_nom,
        'V_bus_max': vbus_max,
        'n_turn': n_turn,
        'L_r1': lr1,
        'C_r1': cr1,
        'L_r2': lr2,
        'C_r2': cr2,
        'L_m': lm,
        'f_r': fr,
        'f_pfc': f_pfc,
        'deadtime_ns': float(cllc['deadtime_ns']),
        'P_rated': p_rated,
        'I_out_max': float(out['iout_max']),
        'V_out_min': vout_min,
        'V_out_nom': vout_nom,
        'V_out_max': vout_max,
        'V_ac_min': vac_min,
        'V_ac_nom': vac_nom,
        'V_ac_max': vac_max,
    }
    return {
        'project_name': s['project_name'],
        'topology': s['topology'],
        'spec': s,
        'params': sync_values,
        'items': items,
        'disclaimer': (
            '本计算书基于理想化基波近似（FHA）与显式工程假设生成，用于初步选型与仿真初值设定；'
            '磁芯损耗与饱和、散热温升、寄生参数、EMI 与安规爬电距离须由工程师复核与实测确认，'
            '不能直接据此下单制板。'
        ),
    }


def export_calc_report(calc, folder):
    """把设计计算书导出为 JSON、Markdown、XLSX 和 DOCX。"""
    from office_export import write_docx, write_xlsx

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r'[^\w-]+', '_', calc.get('project_name', 'design_calc'))
    json_path = folder / f'{stem}_calc.json'
    md_path = folder / f'{stem}_calc.md'
    xlsx_path = folder / f'{stem}_calc.xlsx'
    docx_path = folder / f'{stem}_calc.docx'

    json_path.write_text(json.dumps(calc, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    md_lines = [
        f'# {calc["project_name"]} 设计计算书',
        '',
        f'> 拓扑：{calc["topology"]}',
        f'> 声明：{calc["disclaimer"]}',
        '',
        '| 模块 | 项目 | 符号 | 计算公式 | 假设 | 计算值 | 推荐值 | 说明 |',
        '| --- | --- | --- | --- | --- | --- | --- | --- |',
    ]
    rows = []
    for item in calc['items']:
        v = float(item['value'])
        unit = str(item.get('unit', ''))
        if unit and v and (abs(v) < 1e-2 or abs(v) >= 1e5):
            val_text = fmt_eng(v, unit, 4)
        else:
            val_text = f'{v:g} {unit}'.strip()
        row = [
            item['section'],
            item['name'],
            item['symbol'],
            item['formula'],
            item['assumptions'],
            val_text,
            item['recommended'],
            item['notes'],
        ]
        rows.append(row)
        md_lines.append('| ' + ' | '.join(str(c).replace('|', '/') for c in row) + ' |')
    md_path.write_text('\n'.join(md_lines) + '\n', encoding='utf-8')

    headers = ['模块', '项目', '符号', '计算公式', '显式假设', '计算值', '推荐选型', '工程备注']
    write_xlsx(
        xlsx_path,
        [
            {'title': '设计计算书', 'headers': headers, 'rows': rows},
            {
                'title': '同步参数汇总',
                'headers': ['参数名', '数值(SI)'],
                'rows': [[k, v] for k, v in calc['params'].items()],
            },
        ],
    )
    write_docx(
        docx_path,
        f'{calc["project_name"]} 设计计算书',
        f'拓扑：{calc["topology"]}',
        banners=[{'level': 'warning', 'title': '工程边界声明', 'text': calc['disclaimer']}],
        sections=[
            {
                'heading': '关键参数计算与选型汇总',
                'tables': [{'headers': headers, 'rows': rows}],
            }
        ],
    )
    return {
        'json': str(json_path),
        'markdown': str(md_path),
        'xlsx': str(xlsx_path),
        'docx': str(docx_path),
    }


def _psim_txt(params):
    lines = [
        '// Auto-generated from single source params.json (do not edit manually)',
        f'P_rated = {params["P_rated"]:.6g}',
        f'V_ac_min = {params["V_ac_min"]:.6g}',
        f'V_ac_nom = {params["V_ac_nom"]:.6g}',
        f'V_ac_max = {params["V_ac_max"]:.6g}',
        f'V_bus_nom = {params["V_bus_nom"]:.6g}',
        f'V_bus_max = {params["V_bus_max"]:.6g}',
        f'V_out_min = {params["V_out_min"]:.6g}',
        f'V_out_nom = {params["V_out_nom"]:.6g}',
        f'V_out_max = {params["V_out_max"]:.6g}',
        f'I_out_max = {params["I_out_max"]:.6g}',
        f'L_pfc = {params["L_pfc"]:.8g}',
        f'C_bus = {params["C_bus_total"]:.8g}',
        f'C_bus_unit = {params["C_bus_unit"]:.8g}',
        f'f_pfc = {params["f_pfc"]:.6g}',
        f'f_r = {params["f_r"]:.6g}',
        f'n_turn = {params["n_turn"]:.6g}',
        'N_p = 1',
        f'N_s = {1.0 / params["n_turn"]:.6g}',
        f'L_r1 = {params["L_r1"]:.8g}',
        f'C_r1 = {params["C_r1"]:.8g}',
        f'L_r2 = {params["L_r2"]:.8g}',
        f'C_r2 = {params["C_r2"]:.8g}',
        f'L_m = {params["L_m"]:.8g}',
        f't_dead = {params["deadtime_ns"] * 1e-9:.6g}',
        '',
    ]
    return '\n'.join(lines)


def _simulink_m(params, name='charger_7kw'):
    safe_name = re.sub(r'[\r\n]+', ' ', str(name)).strip()
    m_name = safe_name.replace("'", "''")
    lines = [
        f'%% {safe_name} 参数初始化脚本（由单一参数源 params.json 自动生成，请勿手工分别修改）',
        'clear params;',
        f"params.name = '{m_name}';",
        f'params.P_rated = {params["P_rated"]:.6g};        % 额定输出功率 [W]',
        f'params.V_ac_min = {params["V_ac_min"]:.6g};      % 最低输入电压 [Vrms]',
        f'params.V_ac_nom = {params["V_ac_nom"]:.6g};      % 标称输入电压 [Vrms]',
        f'params.V_ac_max = {params["V_ac_max"]:.6g};      % 最高输入电压 [Vrms]',
        f'params.V_bus_nom = {params["V_bus_nom"]:.6g};    % 标称母线电压 [V]',
        f'params.V_bus_max = {params["V_bus_max"]:.6g};    % 最高母线电压 [V]',
        f'params.V_out_min = {params["V_out_min"]:.6g};    % 最低输出电压 [V]',
        f'params.V_out_nom = {params["V_out_nom"]:.6g};    % 标称输出电压 [V]',
        f'params.V_out_max = {params["V_out_max"]:.6g};    % 最高输出电压 [V]',
        f'params.I_out_max = {params["I_out_max"]:.6g};    % 最大输出电流 [A]',
        f'params.L_pfc = {params["L_pfc"]:.8g};            % PFC 电感 [H]',
        f'params.C_bus = {params["C_bus_total"]:.8g};      % PFC 母线总电容 [F]',
        f'params.C_bus_unit = {params["C_bus_unit"]:.8g};  % 单颗母线电容 [F]',
        f'params.C_bus_count = {int(params["C_bus_count"])};            % 并联颗数',
        f'params.f_pfc = {params["f_pfc"]:.6g};            % PFC 开关频率 [Hz]',
        f'params.f_r = {params["f_r"]:.6g};                % CLLC 谐振频率 [Hz]',
        f'params.n_turn = {params["n_turn"]:.6g};          % 变压器原副边匝比 Np/Ns',
        f'params.L_r1 = {params["L_r1"]:.8g};              % 原边谐振电感 [H]',
        f'params.C_r1 = {params["C_r1"]:.8g};              % 原边谐振电容 [F]',
        f'params.L_r2 = {params["L_r2"]:.8g};              % 副边谐振电感 [H]',
        f'params.C_r2 = {params["C_r2"]:.8g};              % 副边谐振电容 [F]',
        f'params.L_m = {params["L_m"]:.8g};                % 励磁电感 [H]',
        f'params.t_dead = {params["deadtime_ns"] * 1e-9:.6g};      % 死区时间 [s]',
        'params.fr_check = 1 / (2 * pi * sqrt(params.L_r1 * params.C_r1));',
        'params.k_lm_lr = params.L_m / params.L_r1;',
        '',
    ]
    return '\n'.join(lines)


def _ad_value_map(params):
    return {
        'L_pfc': fmt_eng(params['L_pfc'], 'H'),
        'C_bus_unit': fmt_eng(params['C_bus_unit'], 'F'),
        'L_r1': fmt_eng(params['L_r1'], 'H'),
        'C_r1': fmt_eng(params['C_r1'], 'F'),
        'L_r2': fmt_eng(params['L_r2'], 'H'),
        'C_r2': fmt_eng(params['C_r2'], 'F'),
        'L_m': f'n={params["n_turn"]:.3f} Lm={fmt_eng(params["L_m"], "H")}',
    }


ROLE_MAP = {
    'L_pfc': 'pfc_inductor',
    'C_bus_unit': 'bus_cap',
    'L_r1': 'cllc_lr1',
    'C_r1': 'cllc_cr1',
    'L_r2': 'cllc_lr2',
    'C_r2': 'cllc_cr2',
    'L_m': 'cllc_tx',
}


def _match_refs(components, refs, param_key):
    role_name = ROLE_MAP.get(param_key)
    matched = [c for c in components if c.get('ref') in refs]
    if not matched and role_name:
        matched = [c for c in components if str(c.get('role', '')).lower() == role_name]
    return matched


def _apply_to_ad_plan(plan, value_map, binding):
    updated = copy.deepcopy(plan)
    touched = []
    ref_to_key = {}
    role_to_key = {v: k for k, v in ROLE_MAP.items()}
    for key, refs in binding.items():
        for ref in refs:
            ref_to_key[ref] = key

    def walk_parts(parts):
        for part in parts or []:
            key = ref_to_key.get(part.get('ref')) or role_to_key.get(str(part.get('role', '')).lower())
            if key and key in value_map:
                old = part.get('value')
                part['value'] = value_map[key]
                touched.append({'ref': part['ref'], 'param': key, 'old': old, 'new': value_map[key]})

    walk_parts(updated.get('parts'))
    for sheet in updated.get('sheets', []):
        walk_parts(sheet.get('parts'))
    return updated, touched


def sync_params(params_doc, *, ad_plan_in=None, ad_plan_out=None, psim_txt_out=None, simulink_m_out=None):
    """根据同一份 params JSON 同步生成 AD 器件值、PSIM 参数文件与 Simulink .m 文件。"""
    if 'params' in params_doc:
        base_calc = calculate_design(params_doc.get('spec'))
        params = dict(base_calc['params'])
        params.update(params_doc['params'])
        binding = (params_doc.get('spec') or {}).get('binding', DEFAULT_SPEC['binding'])
        name = params_doc.get('project_name', base_calc['project_name'])
    else:
        calc = calculate_design(params_doc)
        params = calc['params']
        binding = calc['spec'].get('binding', DEFAULT_SPEC['binding'])
        name = calc['project_name']
    value_map = _ad_value_map(params)
    result = {'project_name': name, 'ad_values': value_map, 'written': {}}
    if psim_txt_out:
        path = Path(psim_txt_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_psim_txt(params), encoding='utf-8')
        result['written']['psim_params'] = str(path)
    if simulink_m_out:
        path = Path(simulink_m_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_simulink_m(params, name), encoding='utf-8')
        result['written']['simulink_m'] = str(path)
    if ad_plan_in and ad_plan_out:
        plan = json.loads(Path(ad_plan_in).read_text(encoding='utf-8-sig'))
        updated, touched = _apply_to_ad_plan(plan, value_map, binding)
        path = Path(ad_plan_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        result['written']['ad_plan'] = str(path)
        result['ad_updated_parts'] = touched
    return result


def compare_params_with_design(params_doc, components, tol_pct=5.0):
    """对比单一参数源与原理图器件值，返回不一致项列表。"""
    if 'params' in params_doc:
        params = params_doc['params']
        binding = (params_doc.get('spec') or {}).get('binding', DEFAULT_SPEC['binding'])
    else:
        calc = calculate_design(params_doc)
        params = calc['params']
        binding = calc['spec'].get('binding', DEFAULT_SPEC['binding'])

    mismatches = []
    checks = [
        ('L_pfc', 'L_pfc', 'single', 'H'),
        ('C_bus_unit', 'C_bus_total', 'sum', 'F'),
        ('L_r1', 'L_r1', 'single', 'H'),
        ('C_r1', 'C_r1', 'single', 'F'),
        ('L_r2', 'L_r2', 'single', 'H'),
        ('C_r2', 'C_r2', 'single', 'F'),
    ]
    for bind_key, param_key, mode, unit in checks:
        refs = binding.get(bind_key, [])
        expected = params.get(param_key)
        if expected is None or expected <= 0:
            continue
        found = _match_refs(components, refs, bind_key)
        if not found:
            continue
        if mode == 'sum':
            vals = [parse_si(c.get('value') or (c.get('params') or {}).get('Value', '')) for c in found]
            valid = [v for v in vals if v is not None]
            if not valid:
                continue
            actual = sum(valid)
            err = abs(actual - expected) / expected * 100.0
            if err > tol_pct:
                mismatches.append(
                    {
                        'param': param_key,
                        'refs': [c['ref'] for c in found],
                        'sheet': found[0].get('sheet', ''),
                        'expected': fmt_eng(expected, unit),
                        'actual': fmt_eng(actual, unit),
                        'error_pct': round(err, 2),
                    }
                )
        else:
            for c in found:
                actual = parse_si(c.get('value') or (c.get('params') or {}).get('Value', ''))
                if actual is None:
                    continue
                err = abs(actual - expected) / expected * 100.0
                if err > tol_pct:
                    mismatches.append(
                        {
                            'param': param_key,
                            'refs': [c['ref']],
                            'sheet': c.get('sheet', ''),
                            'expected': fmt_eng(expected, unit),
                            'actual': fmt_eng(actual, unit),
                            'error_pct': round(err, 2),
                        }
                    )
    # 变压器匝比对比
    for comp in _match_refs(components, binding.get('L_m', []), 'L_m'):
        ref = comp['ref']
        text = str(comp.get('value', '')) + ' ' + str((comp.get('params') or {}).get('TurnsRatio', ''))
        m_n = re.search(r'\bn\s*=\s*(\d+(?:\.\d+)?)(?![:\d])', text, re.I)
        m_colon = re.search(r'(?:n\s*=\s*)?(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)', text)
        m_slash = re.search(
            r'(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)(?!\s*(?:[kKmM]?[VvAaWwHhFfΩΩ]|[Hh][Zz]))',
            text,
        )
        expected_n = params.get('n_turn')
        actual_n = None
        if m_n:
            actual_n = float(m_n.group(1))
        elif m_colon:
            actual_n = float(m_colon.group(1)) / max(float(m_colon.group(2)), 1e-9)
        elif m_slash:
            actual_n = float(m_slash.group(1)) / max(float(m_slash.group(2)), 1e-9)
        if actual_n is not None and expected_n:
            err = abs(actual_n - expected_n) / expected_n * 100.0
            if err > tol_pct:
                mismatches.append(
                    {
                        'param': 'n_turn',
                        'refs': [ref],
                        'sheet': comp.get('sheet', ''),
                        'expected': f'{expected_n:.3f}',
                        'actual': f'{actual_n:.3f}',
                        'error_pct': round(err, 2),
                    }
                )
    return mismatches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('calc', help='生成设计计算书')
    c.add_argument('--spec', type=Path)
    c.add_argument('output', type=Path)
    s = sub.add_parser('sync', help='从 params.json 同步生成 AD / PSIM / Simulink 参数')
    s.add_argument('params', type=Path)
    s.add_argument('--ad-in', type=Path)
    s.add_argument('--ad-out', type=Path)
    s.add_argument('--psim-out', type=Path)
    s.add_argument('--simulink-out', type=Path)
    args = parser.parse_args()
    try:
        if args.cmd == 'calc':
            spec = json.loads(args.spec.read_text(encoding='utf-8-sig')) if args.spec else None
            calc = calculate_design(spec)
            written = export_calc_report(calc, args.output)
            print(json.dumps({'params': calc['params'], 'written': written}, ensure_ascii=False, indent=2))
        else:
            doc = json.loads(args.params.read_text(encoding='utf-8-sig'))
            res = sync_params(
                doc,
                ad_plan_in=args.ad_in,
                ad_plan_out=args.ad_out,
                psim_txt_out=args.psim_out,
                simulink_m_out=args.simulink_out,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except Exception as error:
        print(json.dumps({'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
