"""PSIM 热模块与 SiC MOSFET 损耗估算辅助（纯 Python 标准库）。

功能：
1. 生成/读取 1200V SiC MOSFET（如 Wolfspeed C3M0032120K）简化热模型参数 XML；
2. 探测本机 PSIM 安装目录下的官方热模型 XML 库（如 Device/Infineon/Thermal/MOSFET）；
3. 根据开关电流、母线电压、开关频率、Rds(on)、Eon/Eoff 与散热热阻估算 Pcond / Psw / 结温 Tj，
   或直接汇总 PSIM 热模块仿真导出的损耗 CSV 列。
"""

import math
from pathlib import Path
import xml.etree.ElementTree as ET

# 典型 1200V/32mOhm SiC MOSFET（参考 Wolfspeed C3M0032120K 数据手册量级，仅供工程初算）
DEFAULT_SIC_DEVICE = {
    'part': 'C3M0032120K',
    'manufacturer': 'Wolfspeed',
    'vds_max_v': 1200.0,
    'rds_on_25c_ohm': 0.032,
    'rds_on_125c_ohm': 0.048,
    'eon_uj_at_800v_20a': 320.0,
    'eoff_uj_at_800v_20a': 180.0,
    'v_ref_v': 800.0,
    'i_ref_a': 20.0,
    'rth_jc_c_w': 0.48,
    'rth_cs_c_w': 0.25,
    'tj_max_c': 175.0,
}


def find_psim_thermal_xmls(psim_dir):
    """列出 PSIM 安装目录内置的原生热模型 XML 文件。"""
    if not psim_dir:
        return []
    base = Path(psim_dir) / 'Device'
    if not base.is_dir():
        return []
    return sorted(str(p) for p in base.rglob('*.xml') if 'thermal' in str(p).lower())[:50]


def write_sic_thermal_xml(path, device=None):
    """写出简明规范的 SiC MOSFET 热损耗参数 XML（便于与 PSIM 热模型管理及参数归档对照）。"""
    d = dict(DEFAULT_SIC_DEVICE, **(device or {}))
    root = ET.Element('ThermalDevice', part=d['part'], manufacturer=d['manufacturer'])
    for k, v in d.items():
        if k in ('part', 'manufacturer'):
            continue
        el = ET.SubElement(root, 'Param', name=k)
        el.text = str(v)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(p, encoding='utf-8', xml_declaration=True)
    return str(p)


def estimate_switch_loss(
    *,
    i_rms_a,
    v_sw_v,
    i_sw_a,
    fsw_hz,
    zvs_turn_on=False,
    ta_c=45.0,
    rth_sa_c_w=0.6,
    device=None,
    parallel=1,
):
    """估算单管导通损耗、开关损耗与结温（热阻网络初算）。"""
    d = dict(DEFAULT_SIC_DEVICE, **(device or {}))
    n_par = max(1, int(parallel))
    i_per_rms = i_rms_a / n_par
    i_per_sw = i_sw_a / n_par
    p_cond = (i_per_rms**2) * d['rds_on_125c_ohm']
    scale_v = v_sw_v / d['v_ref_v']
    scale_i = i_per_sw / d['i_ref_a']
    e_on = 0.0 if zvs_turn_on else d['eon_uj_at_800v_20a'] * 1e-6 * scale_v * scale_i
    e_off = d['eoff_uj_at_800v_20a'] * 1e-6 * scale_v * scale_i
    p_sw = (e_on + e_off) * fsw_hz
    p_total_each = p_cond + p_sw
    p_total_all = p_total_each * n_par
    rth_ja = d['rth_jc_c_w'] + d['rth_cs_c_w'] + rth_sa_c_w
    tj_est = ta_c + p_total_each * rth_ja
    return {
        'device': d['part'],
        'parallel': n_par,
        'zvs_turn_on': bool(zvs_turn_on),
        'p_cond_w_each': round(p_cond, 3),
        'p_sw_w_each': round(p_sw, 3),
        'p_total_w_each': round(p_total_each, 3),
        'p_total_w_all': round(p_total_all, 3),
        'tj_est_c': round(tj_est, 1),
        'tj_margin_c': round(d['tj_max_c'] - tj_est, 1),
        'over_temp': tj_est > d['tj_max_c'],
        'note': '基于数据手册典型值的热阻网络估算，不替代 PSIM 热模块实时结温仿真与实测热成像。',
    }


def summarize_charger_7kw_losses(
    p_out_w=7000.0, v_ac_rms=220.0, v_bus=450.0, v_out=500.0, fsw_pfc=90000.0, fsw_cllc=80000.0
):
    """估算 7kW 图腾柱 PFC + 全桥 CLLC 主要开关器件损耗汇总。"""
    i_in_rms = p_out_w / (0.97 * v_ac_rms)
    i_cllc_pri_rms = (p_out_w / 0.98) / (v_bus * 0.9) * math.sqrt(1.15)
    pfc_q = estimate_switch_loss(
        i_rms_a=i_in_rms / math.sqrt(2), v_sw_v=v_bus, i_sw_a=i_in_rms * math.sqrt(2), fsw_hz=fsw_pfc, zvs_turn_on=False
    )
    cllc_pri_q = estimate_switch_loss(
        i_rms_a=i_cllc_pri_rms / math.sqrt(2),
        v_sw_v=v_bus,
        i_sw_a=i_cllc_pri_rms * 0.5,
        fsw_hz=fsw_cllc,
        zvs_turn_on=True,
    )
    # 估算 2 颗高频 PFC + 4 颗 CLLC 原边管子损耗
    p_pfc_mos = pfc_q['p_total_w_each'] * 2
    p_cllc_pri_mos = cllc_pri_q['p_total_w_each'] * 4
    p_sec_rect = (p_out_w / max(v_out, 1.0)) * 1.1 * 2
    p_mag = p_out_w * 0.012
    p_loss_total = p_pfc_mos + p_cllc_pri_mos + p_sec_rect + p_mag
    eta = p_out_w / (p_out_w + p_loss_total) * 100.0
    return {
        'operating_point': {'p_out_w': p_out_w, 'v_ac_rms': v_ac_rms, 'v_bus': v_bus, 'v_out': v_out},
        'pfc_hf_mosfet_each': pfc_q,
        'cllc_pri_mosfet_each': cllc_pri_q,
        'totals_w': {
            'pfc_hf_2x': round(p_pfc_mos, 2),
            'cllc_pri_4x': round(p_cllc_pri_mos, 2),
            'cllc_sec_rect': round(p_sec_rect, 2),
            'magnetics_est': round(p_mag, 2),
            'total_loss_est': round(p_loss_total, 2),
        },
        'efficiency_est_pct': round(eta, 2),
    }
