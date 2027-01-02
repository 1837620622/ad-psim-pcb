"""审图可配置规则：电压域、隔离域、降额系数与 Y 电容上限（绝不在代码里写死项目阈值）。"""

import copy
import json
import math
from pathlib import Path
import re

DEFAULT_CONFIG = {
    'derating': {
        'mosfet_v': 0.80,
        'diode_v': 0.80,
        'cap_v': 0.80,
        'cap_mlcc_v': 0.70,
        'res_v': 0.75,
        'res_p': 0.50,
    },
    'propagation': {
        'max_pass_res_ohm': 10.0,
    },
    'y_cap_calc': {
        'touch_current_limit_ma': 3.5,
        'grid_voltage_rms_v': 264.0,
        'grid_freq_hz': 50.0,
        'safety_factor': 0.80,
    },
    'y_cap_max_total_nf': None,
    'hv_threshold_v': 60.0,
    'voltage_domains': {
        'AC_IN': {
            'label': '交流输入域',
            'voltage_v': 374.0,
            'isolation_zone': 'PRI_HV',
            'net_class': 'HV_AC_IN',
            'patterns': [r'^AC_', r'^L_IN', r'^N_IN', r'^LINE', r'^NEUTRAL', r'^VAC'],
        },
        'PFC_BUS': {
            'label': 'PFC 高压母线域',
            'voltage_v': 450.0,
            'isolation_zone': 'PRI_HV',
            'net_class': 'HV_PFC_BUS',
            'patterns': [r'^HV_BUS', r'^PFC_BUS', r'^VBUS', r'^DC_BUS', r'^BUS_P', r'^BUS_N', r'^PGND_PFC', r'^PRI_'],
        },
        'SEC_OUT': {
            'label': '副边高压输出域',
            'voltage_v': 750.0,
            'isolation_zone': 'SEC_HV',
            'net_class': 'HV_SEC_OUT',
            'patterns': [r'^VOUT', r'^HV_OUT', r'^SEC_', r'^OUT_P', r'^OUT_N', r'^BAT_', r'^CHG_'],
        },
        'LV_CTRL': {
            'label': '低压控制域',
            'voltage_v': 15.0,
            'isolation_zone': 'LV_CTRL',
            'net_class': 'LV_CTRL',
            'patterns': [
                r'^VCC',
                r'^VDD',
                r'^3V3',
                r'^5V',
                r'^12V',
                r'^15V',
                r'^DGND',
                r'^AGND',
                r'^SGND',
                r'^PWM',
                r'^ADC_',
                r'^CAN',
                r'^SWD',
                r'^RST',
                r'^BOOT',
            ],
        },
        'PE': {
            'label': '保护地域',
            'voltage_v': 0.0,
            'isolation_zone': 'PE',
            'net_class': 'PE_EARTH',
            'patterns': [r'^PE$', r'^PE_', r'^EARTH', r'^CHASSIS', r'^FG$'],
        },
    },
    'net_domains': {},
    'net_isolation': {},
}


def _deep_merge(base, override):
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(config_path=None):
    if not config_path:
        return copy.deepcopy(DEFAULT_CONFIG)
    custom = json.loads(Path(config_path).read_text(encoding='utf-8-sig'))
    return _deep_merge(DEFAULT_CONFIG, custom)


def calc_y_cap_limit(cfg):
    """按接触电流上限、电网电压与频率动态计算 Y 电容总量上限（nF）。

    公式：C_Y_max = k_sf * I_touch / (2 * pi * f * V_grid)
    若配置中显式给定了数值型 y_cap_max_total_nf，则尊重用户显式覆写。
    """
    yc = cfg.get('y_cap_calc') or {}
    i_ma = float(yc.get('touch_current_limit_ma', 3.5))
    v_grid = float(yc.get('grid_voltage_rms_v', 264.0))
    freq = float(yc.get('grid_freq_hz', 50.0))
    k_sf = float(yc.get('safety_factor', 0.80))
    override = cfg.get('y_cap_max_total_nf')
    if override is not None:
        val = float(override)
        return {
            'max_total_nf': round(val, 2),
            'is_override': True,
            'params': {
                'touch_current_limit_ma': i_ma,
                'grid_voltage_rms_v': v_grid,
                'grid_freq_hz': freq,
                'safety_factor': k_sf,
            },
            'formula': f'显式配置覆写 y_cap_max_total_nf = {val:.2f} nF（参考接触电流公式见默认参数）',
        }
    i_a = i_ma * 1e-3
    c_nf = (k_sf * i_a) / (2.0 * math.pi * max(freq, 1.0) * max(v_grid, 1.0)) * 1e9
    return {
        'max_total_nf': round(c_nf, 2),
        'is_override': False,
        'params': {
            'touch_current_limit_ma': i_ma,
            'grid_voltage_rms_v': v_grid,
            'grid_freq_hz': freq,
            'safety_factor': k_sf,
        },
        'formula': (
            f'C_Y_max = k_sf * I_touch / (2*pi*f*V_grid) '
            f'= {k_sf:g} * {i_ma:g}mA / (2*pi * {freq:g}Hz * {v_grid:g}V) = {c_nf:.2f} nF'
        ),
    }


def classify_net(net_name, cfg, explicit_domains=None, explicit_iso=None):
    """返回 (domain_key, voltage_v, isolation_zone, net_class)。"""
    name = str(net_name or '').strip()
    if not name:
        return ('', 0.0, '', '')
    domains = cfg['voltage_domains']
    name_up = name.upper()
    exp_dom = {str(k).upper(): v for k, v in (explicit_domains or {}).items()}
    cfg_dom = {str(k).upper(): v for k, v in (cfg.get('net_domains') or {}).items()}
    exp_iso = {str(k).upper(): v for k, v in (explicit_iso or {}).items()}
    cfg_iso = {str(k).upper(): v for k, v in (cfg.get('net_isolation') or {}).items()}
    dom = exp_dom.get(name_up) or cfg_dom.get(name_up)
    iso = exp_iso.get(name_up) or cfg_iso.get(name_up)
    if dom and dom in domains:
        info = domains[dom]
        return (dom, float(info['voltage_v']), iso or info['isolation_zone'], info.get('net_class', dom))
    # 独立浮地驱动域识别（如 DRV_Q1_G, DRV_Q1_VEE, DRV_Q1_KS）
    m_drv = re.match(r'^(DRV_[A-Z0-9]+)', name.upper())
    if m_drv:
        return ('LV_CTRL', 20.0, iso or m_drv.group(1), 'DRV_ISO')
    upper = name.upper()
    for key, info in domains.items():
        for pat in info.get('patterns', ()):
            if re.search(pat, upper):
                return (key, float(info['voltage_v']), iso or info['isolation_zone'], info.get('net_class', key))
    if iso:
        return ('', 0.0, iso, iso)
    return ('', 0.0, '', '')
