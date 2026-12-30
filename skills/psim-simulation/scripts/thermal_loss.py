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
    # 共享散热器热阻按全部并联管总损耗核算，避免少算热耦合温升
    tj_est = ta_c + p_total_all * rth_sa_c_w + p_total_each * (d['rth_jc_c_w'] + d['rth_cs_c_w'])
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


# 典型 7kW 模块系统附加/固定损耗默认参数（全部可配，供离线估算）
DEFAULT_SYSTEM_LOSS_PARAMS = {
    'p_aux_psu_w': 8.0,  # 辅助电源静态/变换损耗
    'p_fan_w': 12.0,  # 强制风冷风扇功耗
    'p_drivers_12ch_w': 6.0,  # 12 路 SiC 隔离驱动总功耗
    'p_ctrl_sensing_w': 4.0,  # MCU/CAN/采样调理供电功耗
    'p_core_fixed_w': 14.0,  # PFC 电感 + CLLC 主变固定磁芯铁损估算
    'r_emi_relay_ohm': 0.035,  # EMI 滤波电感 + 继电器触点 + 保险丝等效串联电阻
    'rds_pfc_lf_ohm': 0.025,  # 图腾柱工频桥臂单管等效导通电阻
    'r_bus_esr_ohm': 0.035,  # 高压母线电解电容组等效 ESR
    'r_mag_cu_pri_ohm': 0.020,  # 原边磁件绕组铜阻
    'r_mag_cu_sec_ohm': 0.025,  # 副边磁件绕组铜阻
    't_dead_s': 200e-9,  # 同步整流死区时间
    'vf_body_v': 2.2,  # SiC MOSFET 死区体二极管压降
    'pf_est': 0.99,  # 满载目标功率因数
    'rds_sr_ohm': DEFAULT_SIC_DEVICE['rds_on_125c_ohm'],  # 副边 SiC 同步整流单管高温导通电阻
    # CLLC 主变励磁电感：与 params_sync.calculate_design 及 7kW 样例 T1（Lm=99.5uH）一致
    'l_m_h': 99.5e-6,
}


def summarize_charger_7kw_losses(
    p_out_w=7000.0,
    v_ac_rms=220.0,
    v_bus=450.0,
    v_out=500.0,
    fsw_pfc=90000.0,
    fsw_cllc=80000.0,
    loss_params=None,
):
    """估算 7kW 图腾柱 PFC(4管) + 全桥 CLLC(原边4管+副边SiC同步整流4管) 与系统固定损耗汇总。"""
    sp = dict(DEFAULT_SYSTEM_LOSS_PARAMS, **(loss_params or {}))
    p_out_w = max(0.0, float(p_out_w))
    v_ac_rms = max(float(v_ac_rms), 1.0)
    v_out = max(float(v_out), 1.0)
    v_bus = max(float(v_bus), 1.0)

    # 固定损耗（轻载不随输出归零，避免 20% 负载效率倒挂）
    p_fixed = sp['p_aux_psu_w'] + sp['p_fan_w'] + sp['p_drivers_12ch_w'] + sp['p_ctrl_sensing_w'] + sp['p_core_fixed_w']

    # 输入侧电流（含固定损耗估算迭代）与 CLLC 励磁环流有效值
    # 效率估算 0.9604 = η_PFC 0.985 × η_CLLC 0.975，与 params_sync.calculate_design 的总效率估算一致
    i_in_rms = (p_out_w + p_fixed) / (0.9604 * sp['pf_est'] * v_ac_rms)
    # FHA 基波系数 2*sqrt(2)/pi ≈ 0.9003，无冗余 sqrt(1.15)
    i_load_pri_rms = (p_out_w / 0.98) / (v_bus * (2.0 * math.sqrt(2.0) / math.pi))
    l_m_h = max(float(sp.get('l_m_h', 99.5e-6)), 1e-6)
    i_m_pk = v_bus / (4.0 * max(float(fsw_cllc), 1.0) * l_m_h)
    i_m_rms = i_m_pk / math.sqrt(3.0)
    i_cllc_pri_rms = math.hypot(i_load_pri_rms, i_m_rms)
    i_out = p_out_w / v_out
    i_sec_rms = i_out * math.pi / (2.0 * math.sqrt(2.0))

    # 图腾柱 CCM PFC 高频臂：正、负半周各由 1 只管高频斩波，每管只在半个工频周期导通。
    # i_sw_a = sqrt(2)/pi * I_in,rms 已是“单管按整个工频周期平均”的半周正弦等效开关电流
    # （等效于把半周抬升的电流再 ×0.5），直接用即可，不要再乘 2 或除以 0.5，否则重复翻倍。
    pfc_q = estimate_switch_loss(
        i_rms_a=i_in_rms / math.sqrt(2),
        v_sw_v=v_bus,
        i_sw_a=i_in_rms * math.sqrt(2.0) / math.pi,
        fsw_hz=fsw_pfc,
        zvs_turn_on=False,
    )
    # CLLC 原边谐振点真实关断电流 ≈ 励磁电流峰值 i_m_pk
    cllc_pri_q = estimate_switch_loss(
        i_rms_a=i_cllc_pri_rms / math.sqrt(2),
        v_sw_v=v_bus,
        i_sw_a=i_m_pk,
        fsw_hz=fsw_cllc,
        zvs_turn_on=True,
    )
    # 副边 4 颗 SiC MOSFET 同步整流 Rds_on + 死区体二极管导通模型（支持配置 rds_sr_ohm）
    sr_rds = float(sp.get('rds_sr_ohm', DEFAULT_SIC_DEVICE['rds_on_125c_ohm']))
    duty_dead = min(0.15, 2.0 * sp['t_dead_s'] * fsw_cllc)
    p_sr_cond = 4.0 * ((i_sec_rms / math.sqrt(2.0)) ** 2) * sr_rds  # 4 颗 SR 管（每半周期 2 管串联）
    p_sr_dead = 2.0 * i_out * sp['vf_body_v'] * duty_dead
    p_sec_sr = p_sr_cond + p_sr_dead
    sr_each_w = p_sec_sr / 4.0
    sr_rth_ja = DEFAULT_SIC_DEVICE['rth_jc_c_w'] + DEFAULT_SIC_DEVICE['rth_cs_c_w'] + 0.6
    sr_tj_est = 45.0 + sr_each_w * sr_rth_ja
    cllc_sec_sr_q = {
        'device': DEFAULT_SIC_DEVICE['part'],
        'rds_sr_ohm': sr_rds,
        'p_cond_w_each': round(p_sr_cond / 4.0, 3),
        'p_dead_w_each': round(p_sr_dead / 4.0, 3),
        'p_total_w_each': round(sr_each_w, 3),
        'p_total_w_all': round(p_sec_sr, 3),
        'tj_est_c': round(sr_tj_est, 1),
        'tj_margin_c': round(DEFAULT_SIC_DEVICE['tj_max_c'] - sr_tj_est, 1),
        'over_temp': sr_tj_est > DEFAULT_SIC_DEVICE['tj_max_c'],
    }

    p_pfc_hf = pfc_q['p_total_w_each'] * 2
    p_pfc_lf = 2.0 * ((i_in_rms / math.sqrt(2.0)) ** 2) * sp['rds_pfc_lf_ohm']
    p_emi_relay = (i_in_rms**2) * sp['r_emi_relay_ohm']
    # 工频二倍频母线电容纹波电流近似：P_in / (sqrt(2) * V_bus)
    i_bus_ripple = (p_out_w + p_fixed) / (math.sqrt(2.0) * v_bus)
    p_bus_esr = (i_bus_ripple**2) * sp['r_bus_esr_ohm']
    p_cllc_pri_mos = cllc_pri_q['p_total_w_each'] * 4
    p_mag_cu = (i_cllc_pri_rms**2) * sp['r_mag_cu_pri_ohm'] + (i_sec_rms**2) * sp['r_mag_cu_sec_ohm']

    p_loss_total = p_fixed + p_emi_relay + p_pfc_lf + p_bus_esr + p_pfc_hf + p_cllc_pri_mos + p_sec_sr + p_mag_cu
    eta = p_out_w / (p_out_w + p_loss_total) * 100.0 if p_out_w > 0 else 0.0
    return {
        'operating_point': {'p_out_w': p_out_w, 'v_ac_rms': v_ac_rms, 'v_bus': v_bus, 'v_out': v_out},
        'pfc_hf_mosfet_each': pfc_q,
        'cllc_pri_mosfet_each': cllc_pri_q,
        'cllc_sec_sr_mosfet_each': cllc_sec_sr_q,
        'totals_w': {
            'fixed_aux_fan_drv_core': round(p_fixed, 2),
            'emi_and_relay': round(p_emi_relay, 2),
            'pfc_lf_2x': round(p_pfc_lf, 2),
            'bus_cap_esr': round(p_bus_esr, 2),
            'pfc_hf_2x': round(p_pfc_hf, 2),
            'cllc_pri_4x': round(p_cllc_pri_mos, 2),
            'cllc_sec_sr_4x': round(p_sec_sr, 2),
            'magnetics_copper': round(p_mag_cu, 2),
            'total_loss_est': round(p_loss_total, 2),
        },
        'efficiency_est_pct': round(eta, 2),
    }
