"""两层 9 维 AD 原理图电气审图引擎。

规则分层：
- 脚本判：确定性电气、连接、应力、隔离、SiC 驱动、BOM、参数一致性规则；
- 人工判：需要工程师/Agent 结合完整原理图 PDF/图面核查的工程判断清单。

底线：本审查与 AD 编译 0 error 都不构成可直接制板或安规认证结论。
"""

from collections import defaultdict
import heapq
from pathlib import Path
import re

from params_sync import compare_params_with_design, parse_si
from reference_designs import REFERENCES, compare_subcircuits
from review_config import calc_y_cap_limit, classify_net, load_config

ISOLATION_BARRIER_KINDS = {'TRANSFORMER', 'ISO_DRIVER', 'OPTOCOUPLER', 'HALL_SENSOR', 'RELAY', 'CONTACTOR'}
DECOUPLING_PIN_NAMES = {'VCC', 'VDD', 'VDDIO', 'VDDA', 'VCC1', 'VCC2', 'AVDD', 'DVDD', 'PVDD', 'VBUS_DRV', 'VS'}


def _parse_rating(text, unit_char):
    """从 '1200V', '450Vdc', '20A', '1/4W', '0.25W', '16V_X7R', '470uF/450V' 中提取指定物理量数值。"""
    s = str(text or '').strip()
    if not s:
        return None
    if unit_char.upper() == 'W':
        mf = re.search(r'(?<!\d)(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*[wW](?![A-Za-z])', s)
        if mf and float(mf.group(2)) > 0:
            return float(mf.group(1)) / float(mf.group(2))
    unit_pat = f'[{unit_char.lower()}{unit_char.upper()}]'
    m = re.search(
        rf'(\d+(?:\.\d+)?)\s*([uµμmkKM]?)\s*{unit_pat}'
        rf'(?:[dD][cC]|[aA][cC]|[rR][mM][sS]|[pP][kK]|[dD][sS]|[rR][rR][mM]|[cC][eE][sS]|[mM][aA][xX]|[nN][oO][mM]|[wW])?'
        rf'(?![A-Za-z])',
        s,
    )
    if not m:
        m2 = re.fullmatch(r'(\d+(?:\.\d+)?)', s)
        return float(m2.group(1)) if m2 else None
    val = float(m.group(1))
    prefix = m.group(2) or ''
    scale = {'u': 1e-6, 'µ': 1e-6, 'μ': 1e-6, 'm': 1e-3, 'k': 1e3, 'K': 1e3, 'M': 1e6}.get(prefix, 1.0)
    return val * scale


def _is_barrier_part(comp):
    ref = str(comp.get('ref', '')).upper()
    kind = str(comp.get('kind', '')).upper()
    lib = str(comp.get('lib_ref', '')).upper()
    val = str(comp.get('value', '')).upper()
    mpn = str(comp.get('mpn', '')).upper()
    role = str(comp.get('role', '')).upper()
    if kind in ISOLATION_BARRIER_KINDS or role in (
        'ISOLATOR',
        'TRANSFORMER',
        'Y_CAP',
        'RELAY',
        'ISO_PSU',
        'NEG_SUPPLY',
        'AUX_PSU',
    ):
        return True
    if re.match(r'^(?:TX|TR|T\d|T_|K\d|K_|RL|RY|OC|OPTO|CY)', ref) or 'Y_CAP' in val or 'Y1' in val or 'Y2' in val:
        return True
    iso_keys = (
        'TRANSFORMER',
        'ISO',
        'OPTO',
        'PC817',
        'TLP',
        'UCC217',
        'SI827',
        '1ED',
        'AMC13',
        'ACS7',
        'TMCS',
        'ADUM',
        'HALL',
        'RELAY',
        'CONTACTOR',
    )
    return bool(any(k in lib or k in mpn for k in iso_keys))


def _is_y_cap(comp):
    ref = str(comp.get('ref', '')).upper()
    val = str(comp.get('value', '')).upper()
    role = str(comp.get('role', '')).upper()
    desc = str(comp.get('description', '')).upper()
    return (
        role == 'Y_CAP' or ref.startswith('CY') or 'Y1' in desc or 'Y2' in desc or ('Y-CAP' in val) or ('YCAP' in val)
    )


def _comp_type(comp):
    ref = str(comp.get('ref', '')).upper()
    kind = str(comp.get('kind', '')).upper()
    role = str(comp.get('role', '')).upper()
    if kind in ('SIC_MOSFET', 'MOSFET_4P', 'MOSFET') or role == 'MOSFET' or re.match(r'^Q\d|^Q_', ref):
        return 'mosfet'
    if (
        kind in ('ISO_DRIVER', 'OPTOCOUPLER', 'HALL_SENSOR')
        or role in ('ISO_DRIVER', 'DRIVER', 'MCU', 'HW_OCP', 'OPAMP')
        or re.match(r'^(?:U|IC|DRV|DSP|MCU)\d|^(?:U|IC|DRV)_', ref)
    ):
        return 'ic'
    if (
        kind in ('DIODE', 'SCHOTTKY', 'ZENER', 'TVS')
        or role in ('DIODE', 'DESAT_DIODE')
        or re.match(r'^(?:D|DD|ZD|CR|TVS)\d|^(?:D|ZD|CR|TVS)_', ref)
    ):
        return 'diode'
    if kind == 'C' or re.match(r'^(?:C|CY|CX|CD|CB)\d|^(?:C|CY|CX)_', ref):
        return 'cap'
    if kind == 'R' or (re.match(r'^(?:R|RD|RS|RG|RN)\d|^R_', ref) and not re.match(r'^(?:RL|RY|RV)', ref)):
        return 'res'
    if kind == 'L' or re.match(r'^L(?:R|M|PFC|F|\d|_)', ref):
        return 'ind'
    return 'other'


PAIRED_SUFFIXES = {
    ('_P', '_N'),
    ('_H', '_L'),
    ('_A', '_B'),
    ('_TX', '_RX'),
    ('_POS', '_NEG'),
    ('_HI', '_LO'),
    ('_IN', '_OUT'),
    ('_A', '_K'),
    ('TX', 'RX'),
    ('P', 'N'),
    ('H', 'L'),
}


def _similar_net_name(a, b):
    """判定两网络名是否疑似拼写错误（例如 VCC15 与 VCC_15），排除正常差分/极性/通道与不同电压轨。"""
    ua, ub = a.upper(), b.upper()
    if ua == ub:
        return False
    na, nb = re.sub(r'[_\-\s]', '', ua), re.sub(r'[_\-\s]', '', ub)
    if na == nb:
        return True
    # 电压轨/通道中的数字序列不同（如 VCC_15V vs VCC_5V、PWM1 vs PWM2），视为不同网络不误报
    nums_a, nums_b = re.findall(r'\d+', ua), re.findall(r'\d+', ub)
    if nums_a != nums_b:
        return False
    # 若仅末尾数字不同（如 PWM1/PWM2），不误报
    ma, mb = re.match(r'^([A-Z_]+?)(\d+)$', ua), re.match(r'^([A-Z_]+?)(\d+)$', ub)
    if ma and mb and ma.group(1) == mb.group(1) and ma.group(2) != mb.group(2):
        return False
    # 排除常见成对差分/极性/收发/阳阴极后缀
    prefix_len = 0
    for ca, cb in zip(ua, ub):
        if ca == cb:
            prefix_len += 1
        else:
            break
    # 回退到最后一个下划线前比较后缀（覆盖 _TX/_RX、_A/_B、_P/_N、_H/_L 等）
    sa, sb = ua[prefix_len:], ub[prefix_len:]
    us_pos = ua.rfind('_', 0, prefix_len + 1)
    if us_pos >= 0 and ub.startswith(ua[:us_pos]):
        pair_us = tuple(sorted((ua[us_pos:], ub[us_pos:])))
        if pair_us in {tuple(sorted(p)) for p in PAIRED_SUFFIXES}:
            return False
    if tuple(sorted((sa, sb))) in {tuple(sorted(p)) for p in PAIRED_SUFFIXES}:
        return False
    # 编辑距离 == 1 且长度 >= 5
    if min(len(ua), len(ub)) >= 5 and abs(len(ua) - len(ub)) <= 1:
        if len(ua) == len(ub):
            diffs = sum(x != y for x, y in zip(ua, ub))
            if diffs == 1:
                pos = next(i for i, (x, y) in enumerate(zip(ua, ub)) if x != y)
                return not (ua[pos].isdigit() and ub[pos].isdigit())
        else:
            longer, shorter = (ua, ub) if len(ua) > len(ub) else (ub, ua)
            for i in range(len(longer)):
                if longer[:i] + longer[i + 1 :] == shorter:
                    return True
    return False


def _is_power_pin(comp, pin):
    """判定某个引脚是否属于需要电压域归类的功率主回路引脚。"""
    ct = _comp_type(comp)
    kind = str(comp.get('kind', '')).upper()
    pno = str(pin.get('number', ''))
    pname = str(pin.get('name', '')).upper()
    if ct == 'mosfet':
        if pname in ('D', 'DRAIN', 'S', 'SOURCE'):
            return True
        if pname in ('G', 'GATE', 'KS', 'KELVIN'):
            return False
        # 无引脚名且为 3 脚封装（如 TO-247: 1=G, 2=D, 3=S）时，避免把脚 1 误判为漏极
        total_pins = len(comp.get('pins') or [])
        if not pname and total_pins == 3:
            return pno in ('2', '3')
        return pno in ('1', '2')
    if ct == 'diode':
        return True
    if kind == 'FUSE' or re.match(r'^F(?:U|\d|_)', str(comp.get('ref', '')).upper()):
        return True
    if ct == 'ind':
        return True
    if kind == 'TRANSFORMER' or re.match(r'^(?:TX|TR|T\d|T_)', str(comp.get('ref', '')).upper()):
        return True
    if kind in ('CONTACTOR', 'RELAY'):
        if any(k in pname for k in ('COIL', 'A1', 'A2')):
            return False
        if any(k in pname for k in ('NO', 'NC', 'COM', 'LOAD', 'SW', 'OUT')):
            return True
        return not pname and pno in ('3', '4')
    return False


def _is_iso_driver(comp):
    """统一识别隔离栅极驱动芯片（兼容 kind / lib_ref / role / mpn / value）。"""
    kind = str(comp.get('kind', '')).upper()
    lib = str(comp.get('lib_ref', '')).upper()
    role = str(comp.get('role', '')).upper()
    mpn = str(comp.get('mpn', '')).upper()
    val = str(comp.get('value', '')).upper()
    ref = str(comp.get('ref', '')).upper()
    if kind == 'ISO_DRIVER' or lib == 'ISO_DRIVER' or role in ('ISO_DRIVER', 'DRIVER'):
        return True
    if 'DRV' in lib or bool(re.match(r'^DRV', ref)):
        return True
    return any(k in mpn or k in val for k in ('UCC217', 'UCC21', 'ISO58', '1ED3', '1ED0', 'SI82'))


def _propagation_edges(comp, max_pass_res_ohm=10.0):
    """返回单个器件内部允许电压域传播的引脚对（分压电阻/变压器/隔离器件/电容/DESAT二极管处阻断）。"""
    ct = _comp_type(comp)
    kind = str(comp.get('kind', '') or comp.get('lib_ref', '')).upper()
    role = str(comp.get('role', '')).upper()
    pins = [p for p in comp.get('pins', []) if p.get('net')]
    if len(pins) < 2:
        return []
    # 隔离器件、变压器、Y 电容、普通电容与 DESAT 高压阻塞二极管处阻断反向域传播
    if role in ('Y_CAP', 'ISOLATOR', 'TRANSFORMER', 'ISO_PSU', 'NEG_SUPPLY', 'DESAT_DIODE') or kind in (
        'TRANSFORMER',
        'ISO_DRIVER',
        'OPTOCOUPLER',
        'C',
    ):
        return []
    if ct == 'cap':
        return []
    # 保险丝与电感传播（4 脚共模电感仅两两同侧传播，不跨 L/N 绕组；3 脚双二极管不随意互传）
    if kind == 'FUSE' or re.match(r'^F(?:U|\d|_)', str(comp.get('ref', '')).upper()):
        return [(pins[0]['net'], pins[1]['net'])] if len(pins) == 2 else []
    if ct == 'ind':
        if len(pins) == 2:
            return [(pins[0]['net'], pins[1]['net'])]
        return []
    # 电阻仅在 <= max_pass_res_ohm（如 0Ω/毫欧采样电阻）时传播，高压分压电阻阻断
    if ct == 'res':
        r_val = parse_si(comp.get('value') or (comp.get('params') or {}).get('Value', ''))
        if r_val is not None and r_val <= max_pass_res_ohm:
            return [(pins[0]['net'], pins[1]['net'])]
        return []
    # 继电器/接触器优先按引脚名识别触点对，排除线圈 A1/A2/COIL；仅无有效名时兜底 3<->4
    if kind in ('RELAY', 'CONTACTOR'):
        contacts = []
        for p in pins:
            pn = str(p.get('name', '')).upper()
            if any(k in pn for k in ('COIL', 'A1', 'A2')):
                continue
            if any(k in pn for k in ('NO', 'NC', 'COM', 'LOAD', 'SW', 'OUT')):
                contacts.append(p['net'])
        if len(contacts) >= 2:
            return [(contacts[0], contacts[1])]
        has_any_name = any(str(p.get('name', '')).strip() for p in pins)
        if not has_any_name:
            by_no = {str(p.get('number', '')): p['net'] for p in pins}
            if '3' in by_no and '4' in by_no:
                return [(by_no['3'], by_no['4'])]
        return []
    # MOSFET 仅功率脚 D <-> S 传播，绝不传向 G/KS（优先按引脚名识别，3 脚无名不猜脚 1 为 D）
    if ct == 'mosfet':
        d_net = next((p['net'] for p in pins if str(p.get('name', '')).upper() in ('D', 'DRAIN')), '')
        s_net = next((p['net'] for p in pins if str(p.get('name', '')).upper() in ('S', 'SOURCE')), '')
        if not d_net or not s_net:
            has_any_name = any(str(p.get('name', '')).strip() for p in pins)
            if not has_any_name and len(pins) >= 4:
                d_net = d_net or next((p['net'] for p in pins if str(p['number']) == '1'), '')
                s_net = s_net or next((p['net'] for p in pins if str(p['number']) == '2'), '')
        return [(d_net, s_net)] if (d_net and s_net) else []
    # 二极管 A <-> K 传播（仅 2 脚单管）
    if ct == 'diode':
        return [(pins[0]['net'], pins[1]['net'])] if len(pins) == 2 else []
    # 霍尔传感器仅原边电流通路 1 <-> 2 传播
    if kind == 'HALL_SENSOR':
        by_no = {str(p.get('number', '')): p['net'] for p in pins}
        if '1' in by_no and '2' in by_no:
            return [(by_no['1'], by_no['2'])]
        return []
    return []


def propagate_voltage_domains(components, nets, cfg, explicit_domains=None, explicit_iso=None):
    """从源头种子按电压从高到低优先传播电压域，且禁止 LV_CTRL (<60V) 越过功率器件污染高压未知节点。"""
    max_r = float((cfg.get('propagation') or {}).get('max_pass_res_ohm', 10.0))
    info_map = {}
    heap = []  # (-voltage_v, seq, net_name)
    seq = 0

    for net_name in nets:
        res = classify_net(net_name, cfg, explicit_domains, explicit_iso)
        if res[0] or res[2]:
            info_map[net_name] = res
            if res[0] and res[0] != 'PE':
                heapq.heappush(heap, (-float(res[1] or 0.0), seq, net_name))
                seq += 1

    # 记录每条可传播边是否经过功率器件（MOSFET/二极管/继电器/电感/保险丝）
    adj = defaultdict(list)
    for comp in components:
        ct = _comp_type(comp)
        kind = str(comp.get('kind', '')).upper()
        is_power_edge = ct in ('mosfet', 'diode', 'ind') or kind in ('FUSE', 'RELAY', 'CONTACTOR', 'HALL_SENSOR')
        for na, nb in _propagation_edges(comp, max_pass_res_ohm=max_r):
            if na and nb and na != nb:
                adj[na].append((nb, is_power_edge))
                adj[nb].append((na, is_power_edge))

    while heap:
        neg_v, _s, cur = heapq.heappop(heap)
        cur_v = -neg_v
        dom, v_dom, iso, ncls = info_map[cur]
        if not dom or dom == 'PE' or float(v_dom or 0.0) < cur_v - 1e-6:
            continue
        for nxt, is_power_edge in adj.get(cur, ()):
            # 禁止 LV_CTRL (<60V) 越过功率器件污染未知高压节点
            if (dom == 'LV_CTRL' or float(v_dom or 0.0) < 60.0) and is_power_edge:
                continue
            prev = info_map.get(nxt)
            if prev and prev[0]:
                continue
            info_map[nxt] = (dom, v_dom, (prev[2] if prev and prev[2] else iso), ncls)
            heapq.heappush(heap, (-float(v_dom or 0.0), seq, nxt))
            seq += 1

    return info_map


def _is_neg_supply_part(comp):
    """判定器件是否可作为驱动负压源（隔离电源模块、反激绕组、稳压二极管等）。"""
    role = str(comp.get('role', '')).upper()
    kind = str(comp.get('kind', '')).upper()
    blob = (
        f'{comp.get("ref", "")} {comp.get("lib_ref", "")} {comp.get("value", "")} '
        f'{comp.get("mpn", "")} {comp.get("description", "")}'
    ).upper()
    if role in ('ISO_PSU', 'NEG_SUPPLY', 'ZENER_REG', 'AUX_PSU'):
        return True
    if kind in ('TRANSFORMER', 'ZENER', 'TVS'):
        return True
    return any(
        k in blob
        for k in (
            'MGJ',
            'RKZ',
            'RFM',
            'PEM',
            'PSU',
            'ISO_PWR',
            'ZENER',
            'MMSZ',
            'BZX',
            'NEG',
            '-4V',
            '-3V',
            '-5V',
            'AUX',
            'DC-DC',
        )
    )


def review_design(design_ir, *, config_path=None, params_doc=None):
    """执行完整两层 9 维电气审图，返回结构化结果字典。"""
    cfg = load_config(config_path)
    y_calc = calc_y_cap_limit(cfg)
    meta = design_ir.get('meta') or {}
    explicit_domains = meta.get('net_domains') or {}
    explicit_iso = meta.get('net_isolation') or {}
    components = design_ir.get('components') or []
    nets = design_ir.get('nets') or {}
    hierarchy = design_ir.get('hierarchy') or {}
    no_erc_list = design_ir.get('no_erc') or []
    no_erc_pins = {(str(x.get('ref', '')), str(x.get('pin', ''))) for x in no_erc_list if x.get('ref')}
    no_erc_nets = {str(x.get('net', '')) for x in no_erc_list if x.get('net')}
    comp_by_ref = {c['ref']: c for c in components if c.get('ref')}
    derating = cfg['derating']
    domain_map = propagate_voltage_domains(components, nets, cfg, explicit_domains, explicit_iso)

    findings = []
    seq = 1

    def add(
        severity, category, sheet, refs, net_list, issue, basis, suggestion, judge_mode='脚本判', code='', location=None
    ):
        nonlocal seq
        findings.append(
            {
                'id': seq,
                'severity': severity,
                'category': category,
                'sheet': sheet or '',
                'refs': ', '.join(refs) if isinstance(refs, (list, tuple, set)) else str(refs or ''),
                'nets': ', '.join(net_list) if isinstance(net_list, (list, tuple, set)) else str(net_list or ''),
                'issue': issue,
                'basis': basis,
                'suggestion': suggestion,
                'judge_mode': judge_mode,
                'code': code,
                'location': location,
            }
        )
        seq += 1

    def net_info(net_name):
        return domain_map.get(net_name) or classify_net(net_name, cfg, explicit_domains, explicit_iso)

    def has_cap_between(net_a, net_b):
        if not net_a or not net_b or net_a == net_b:
            return False
        for m in nets.get(net_a, ()):
            c = comp_by_ref.get(m['ref'])
            if c and _comp_type(c) == 'cap':
                c_nets = {p.get('net', '') for p in c.get('pins', [])}
                if net_b in c_nets:
                    return True
        return False

    def has_res_between(net_a, net_b):
        if not net_a or not net_b or net_a == net_b:
            return []
        found = []
        for m in nets.get(net_a, ()):
            c = comp_by_ref.get(m['ref'])
            if c and _comp_type(c) == 'res':
                c_nets = {p.get('net', '') for p in c.get('pins', [])}
                if net_b in c_nets:
                    found.append(c['ref'])
        return found

    # 检测硬件过流比较器封锁 PWM 替代路径
    has_hw_ocp_path = any(
        (
            str(c.get('role', '')).upper() in ('HW_OCP', 'OCP_COMP', 'COMPARATOR')
            or any(
                k
                in (
                    f'{c.get("lib_ref", "")} {c.get("value", "")} {c.get("mpn", "")} {c.get("description", "")}'
                ).upper()
                for k in ('TLV3', 'LM393', 'LMV3', 'CMP', 'OCP')
            )
        )
        and any(
            any(tk in str(p.get('net', '')).upper() for tk in ('PWM', 'TZ', 'FLT', 'OCP', 'DIS', 'EN', 'SHDN'))
            for p in c.get('pins', [])
        )
        for c in components
    )

    # ================================================================ 0. 数据读取完整性
    for warn in design_ir.get('ingest_warnings') or (meta.get('ingest_warnings') or []):
        add(
            warn.get('severity', '必改'),
            '0.数据读取',
            warn.get('sheet', ''),
            warn.get('refs', []),
            warn.get('nets', []),
            warn.get('message', ''),
            '连通性未提取时电压域传播、耐压降额、隔离与单脚网络等基于网络的规则全部不可信，禁止静默放行',
            warn.get('suggestion', '在 KiCad 中导出 .net 网表后重新审图'),
            '脚本判',
            warn.get('code', 'INGEST_WARNING'),
            None,
        )

    # ================================================================ 1. 连接
    for comp in components:
        ref = comp['ref']
        sheet = comp.get('sheet', '')
        loc = comp.get('location')
        for pin in comp.get('pins', []):
            pname = str(pin.get('name', '')).upper()
            pnet = str(pin.get('net', '')).strip()
            elec = str(pin.get('electrical', '')).lower()
            if not pnet:
                if (ref, str(pin['number'])) in no_erc_pins:
                    continue
                if elec == 'power' or pname in DECOUPLING_PIN_NAMES:
                    add(
                        '必改',
                        '1.连接',
                        sheet,
                        [ref],
                        [],
                        f'{ref}.{pin["number"]}({pin.get("name", "")}) 电源引脚未连接',
                        '电源引脚悬空将导致器件无法供电或工作异常',
                        '补接对应供电网络及去耦电容',
                        '脚本判',
                        'POWER_PIN_UNCONNECTED',
                        loc,
                    )
                else:
                    add(
                        '建议',
                        '1.连接',
                        sheet,
                        [ref],
                        [],
                        f'{ref}.{pin["number"]}({pin.get("name", "")}) 引脚悬空未连接',
                        '未确认是否为刻意 NC',
                        '需要连接则补线，确认为 NC 请明确标记并复核',
                        '脚本判',
                        'PIN_FLOATING',
                        loc,
                    )

    for net_name, members in nets.items():
        if len(members) == 1 and not net_name.startswith('NC'):
            m = members[0]
            if net_name in no_erc_nets or (m['ref'], str(m['pin'])) in no_erc_pins:
                continue
            comp = comp_by_ref.get(m['ref'])
            dom, v_dom, iso, _ = net_info(net_name)
            up_n = net_name.upper()
            is_critical = (
                v_dom >= cfg['hv_threshold_v']
                or iso in ('PRI_HV', 'SEC_HV', 'AC_IN')
                or str(iso).startswith('DRV_')
                or bool(re.search(r'(^|_)(PWM|DRV|GATE|CLAMP|DESAT|VEE|VCC2|FLT|SW)', up_n))
            )
            if is_critical:
                add(
                    '必改',
                    '1.连接',
                    m.get('sheet', ''),
                    [m['ref']],
                    [net_name],
                    f'关键单引脚网络 {net_name} 仅连接 {m["ref"]}.{m["pin"]}（高压/驱动/PWM 严禁悬空）',
                    '高压域、浮地驱动域或 PWM 控制网络出现单脚断连将直接导致功率级失控或保护失效',
                    '补接对端器件/跨页端口，如确为刻意不接须放 NoERC 并说明',
                    '脚本判',
                    'SINGLE_PIN_CRITICAL_NET',
                    (comp or {}).get('location'),
                )
            else:
                add(
                    '建议',
                    '1.连接',
                    m.get('sheet', ''),
                    [m['ref']],
                    [net_name],
                    f'单引脚网络 {net_name} 仅连接 {m["ref"]}.{m["pin"]}',
                    '单一引脚网络通常意味着漏接或跨页端口命名错误',
                    '确认是否漏接对端器件或跨页端口拼写不一致',
                    '脚本判',
                    'SINGLE_PIN_NET',
                    (comp or {}).get('location'),
                )

    # 重复位号检测（防止字典推导静默覆盖）
    seen_refs = {}
    for comp in components:
        cref = str(comp.get('ref', '')).strip()
        if not cref:
            continue
        if cref.upper() in seen_refs:
            add(
                '必改',
                '1.连接',
                comp.get('sheet', ''),
                [cref],
                [],
                f'检测到重复位号：{cref}（前次出现在 {seen_refs[cref.upper()] or "主图"}）',
                '重复位号会导致网表覆盖、BOM 错算及贴片错位',
                '使用重编号功能确保全工程位号唯一',
                '脚本判',
                'DUPLICATE_DESIGNATOR',
                comp.get('location'),
            )
        else:
            seen_refs[cref.upper()] = comp.get('sheet', '')

    # 跨页层次端口配对检查（剥离子目录、.SchDoc/.kicad_sch 且大小写无关）
    ports_by_sheet = defaultdict(dict)
    for port in hierarchy.get('ports', []):
        sh_key = Path(str(port.get('sheet', '')).replace('\\', '/')).stem.upper()
        pname = str(port.get('name', ''))
        if pname:
            ports_by_sheet[sh_key][pname.upper()] = pname
    for sym in hierarchy.get('sheet_symbols', []):
        raw_fn = str(sym.get('filename', '')).replace('\\', '/')
        target_stem = Path(raw_fn).stem if raw_fn else ''
        target_key = target_stem.upper()
        target_map = ports_by_sheet.get(target_key, {})
        entry_map = {str(e['name']).upper(): e['name'] for e in sym.get('entries', []) if e.get('name')}
        for ek in sorted(set(entry_map) - set(target_map)):
            e_name = entry_map[ek]
            add(
                '必改',
                '1.连接',
                sym.get('sheet', ''),
                [sym.get('name', target_stem)],
                [e_name],
                f'图纸块 {sym.get("name")} 的端口 {e_name} 在子页 {target_stem} 中缺少同名 Port',
                '跨页层次端口不配对将导致网络断开',
                f'在子页 {target_stem} 补放同名 Port {e_name}',
                '脚本判',
                'HIERARCHY_PORT_MISSING',
            )
        for pk in sorted(set(target_map) - set(entry_map)):
            p_name = target_map[pk]
            add(
                '建议',
                '1.连接',
                target_stem,
                [sym.get('name', target_stem)],
                [p_name],
                f'子页 {target_stem} 的 Port {p_name} 未在顶层图纸块 {sym.get("name")} 引出 SheetEntry',
                '未引出的子页端口可能造成跨页信号孤立',
                f'在图纸块 {sym.get("name")} 中添加 SheetEntry {p_name} 或确认是否冗余',
                '脚本判',
                'HIERARCHY_ENTRY_MISSING',
            )

    # 网络名相近检测
    net_names = sorted(nets.keys())
    reported_pairs = set()
    for i in range(len(net_names)):
        for j in range(i + 1, len(net_names)):
            a, b = net_names[i], net_names[j]
            if a.startswith('NET_') or b.startswith('NET_'):
                continue
            if _similar_net_name(a, b) and (a, b) not in reported_pairs:
                reported_pairs.add((a, b))
                add(
                    '必改',
                    '1.连接',
                    '',
                    [],
                    [a, b],
                    f'发现疑似拼写错误/分叉的相近网络名：{a} 与 {b}',
                    '仅相差下划线或单字符的网络名极易导致电源或信号断连',
                    '核对设计意图，统一网络命名避免意外开路',
                    '脚本判',
                    'SIMILAR_NET_NAME',
                )

    # IC 电源引脚去耦电容检查
    for comp in components:
        ctype = _comp_type(comp)
        if ctype != 'ic':
            continue
        for pin in comp.get('pins', []):
            pname = str(pin.get('name', '')).upper()
            pnet = str(pin.get('net', ''))
            if not pnet:
                continue
            is_pwr = pname in DECOUPLING_PIN_NAMES or (
                str(pin.get('electrical', '')).lower() == 'power'
                and 'GND' not in pname
                and 'VEE' not in pname
                and 'VSS' not in pname
            )
            if not is_pwr:
                continue
            members = nets.get(pnet, [])
            ic_sheet = comp.get('sheet', '')
            if ic_sheet:
                # 多页工程要求本页就近去耦，避免因其他页同电源轨存在电容而漏报
                has_cap = any(
                    _comp_type(comp_by_ref[m['ref']]) == 'cap' and comp_by_ref[m['ref']].get('sheet', '') == ic_sheet
                    for m in members
                    if m['ref'] in comp_by_ref
                )
            else:
                has_cap = any(_comp_type(comp_by_ref[m['ref']]) == 'cap' for m in members if m['ref'] in comp_by_ref)
            if not has_cap:
                add(
                    '必改',
                    '1.连接',
                    comp.get('sheet', ''),
                    [comp['ref']],
                    [pnet],
                    f'IC {comp["ref"]} 电源引脚 {pin["number"]}({pname}) 所在网络 {pnet} 未检测到去耦电容',
                    'IC 电源引脚缺少就近去耦易引起电源跌落、逻辑复位或 EMI 超标',
                    f'在 {comp["ref"]} 的 {pnet} 引脚与参考地之间就近增加 100nF(+1~10uF) 去耦电容',
                    '脚本判',
                    'MISSING_DECOUPLING_CAP',
                    comp.get('location'),
                )

    # ================================================================ 2. 器件应力
    for comp in components:
        if comp.get('dnp'):
            continue
        ctype = _comp_type(comp)
        if ctype not in ('cap', 'diode', 'mosfet', 'res'):
            continue
        ref = comp['ref']
        sheet = comp.get('sheet', '')
        loc = comp.get('location')
        vr = _parse_rating(
            comp.get('voltage_rating')
            or (comp.get('params') or {}).get('VoltageRating')
            or (comp.get('value', '') if '/' in str(comp.get('value', '')) else ''),
            'V',
        )
        cr = _parse_rating(comp.get('current_rating') or (comp.get('params') or {}).get('CurrentRating', ''), 'A')
        pr = _parse_rating(comp.get('power_rating') or (comp.get('params') or {}).get('PowerRating', ''), 'W')
        if vr is None:
            add(
                '建议',
                '2.器件应力',
                sheet,
                [ref],
                [],
                f'{ref} 缺少额定耐压参数（不自动猜测）',
                '缺耐压参数无法校验电压降额裕量',
                '在器件属性或 BOM 中补齐 VoltageRating',
                '脚本判',
                'MISSING_VOLTAGE_RATING',
                loc,
            )
        if ctype in ('mosfet', 'diode') and cr is None:
            add(
                '建议',
                '2.器件应力',
                sheet,
                [ref],
                [],
                f'{ref} 缺少额定电流参数（不自动猜测）',
                '功率器件需核对额定电流与峰值电流余量',
                '在器件属性或 BOM 中补齐 CurrentRating',
                '脚本判',
                'MISSING_CURRENT_RATING',
                loc,
            )
        if ctype == 'res' and pr is None:
            add(
                '提示',
                '2.器件应力',
                sheet,
                [ref],
                [],
                f'{ref} 缺少额定功率参数（不自动猜测）',
                '高压或功率电阻需确认单颗功耗裕量',
                '在器件属性或 BOM 中补齐 PowerRating',
                '脚本判',
                'MISSING_POWER_RATING',
                loc,
            )

        # 按相连网络电压域核查耐压降额（Y 电容按安规交流耐压单独提示）
        if vr is not None and not _is_y_cap(comp):
            pin_nets = [p['net'] for p in comp.get('pins', []) if p.get('net')]
            dom_vs = [(n, *net_info(n)) for n in pin_nets]
            max_v = max((x[2] for x in dom_vs), default=0.0)
            # 局部浮地低压去耦电容（如隔离运放/驱动芯片原边 5V/15V 对 PGND_PFC/KS）：
            # 实际跨压为局部供电电压而非对 PE 共模母线电位
            if ctype == 'cap' and len(dom_vs) == 2:
                names_up = [x[0].upper() for x in dom_vs]
                volts = [x[2] for x in dom_vs]
                is_local_supply = (
                    any(re.search(r'(^|_)(VCC|VDD|VEE|AVDD|DVDD|PVDD)', nm) for nm in names_up) and min(volts) <= 30.0
                )
                is_local_gnd = any(re.search(r'(GND|VSS|KS|COM)', nm) for nm in names_up)
                if is_local_supply and is_local_gnd:
                    max_v = min(volts) if min(volts) > 0 else max_v
            if max_v >= 10.0:
                if ctype == 'mosfet':
                    factor = derating['mosfet_v']
                elif ctype == 'diode':
                    factor = derating['diode_v']
                elif ctype == 'cap':
                    desc_up = f'{comp.get("description", "")} {comp.get("footprint", "")}'.upper()
                    factor = (
                        derating['cap_mlcc_v']
                        if ('MLCC' in desc_up or re.search(r'0[468]0[235]|1206', desc_up))
                        else derating['cap_v']
                    )
                else:
                    factor = derating['res_v']
                req_v = max_v / factor
                if ctype == 'res' and max_v >= cfg['hv_threshold_v']:
                    r_ohms = parse_si(comp.get('value') or (comp.get('params') or {}).get('Value', ''))
                    if r_ohms is not None and r_ohms < 1.0:
                        continue
                    # 高压电阻：沿中间仅连接电阻的真正串联链核查总降额耐压（并联或单颗直挂必报）
                    if vr * factor < max_v:

                        def _is_series_node(n_name):
                            members_n = nets.get(n_name, [])
                            res_cnt = 0
                            for mn in members_n:
                                mc_n = comp_by_ref.get(mn['ref'])
                                if not mc_n:
                                    continue
                                mct = _comp_type(mc_n)
                                if mct == 'res':
                                    res_cnt += 1
                                elif mct in ('mosfet', 'diode', 'ind', 'cap', 'transformer', 'relay', 'fuse', 'conn'):
                                    return False
                            # 串联中间节点必须恰好连接 2 颗电阻（允许额外挂高阻 ADC/运放/隔离放大器感测脚）
                            if res_cnt != 2:
                                return False
                            _bad_mid = (
                                r'(?:^|_)(?:GND|PGND|DGND|AGND|HV_BUS|VOUT_P|VOUT_N|'
                                r'VOUT_INT|AC_L|AC_N|PFC_SW|PRI_SW|SEC_SW|VCC|VDD)(?:$|_)'
                            )
                            return not re.search(_bad_mid, n_name.upper())

                        chain_refs = {ref}
                        frontier_r = [pn for pn in pin_nets if _is_series_node(pn)]
                        chain_ok = False
                        seen_r_nets = set()
                        while frontier_r:
                            rn = frontier_r.pop(0)
                            if rn in seen_r_nets:
                                continue
                            seen_r_nets.add(rn)
                            if not _is_series_node(rn):
                                continue
                            members_r = nets.get(rn, [])
                            for m in members_r:
                                mr = m['ref']
                                if mr in chain_refs or mr not in comp_by_ref:
                                    continue
                                mc = comp_by_ref[mr]
                                if _comp_type(mc) != 'res':
                                    continue
                                m_nets = {p.get('net', '') for p in mc.get('pins', []) if p.get('net')}
                                if m_nets == set(pin_nets):
                                    continue
                                chain_refs.add(mr)
                                for mn in m_nets:
                                    if mn != rn and mn not in seen_r_nets and _is_series_node(mn):
                                        frontier_r.append(mn)
                        if len(chain_refs) >= 2:
                            total_vr_derated = 0.0
                            for cr_ref in chain_refs:
                                cr_c = comp_by_ref[cr_ref]
                                cr_vr = _parse_rating(
                                    cr_c.get('voltage_rating') or (cr_c.get('params') or {}).get('VoltageRating', ''),
                                    'V',
                                )
                                total_vr_derated += (cr_vr if cr_vr is not None else vr) * factor
                            chain_ok = total_vr_derated >= max_v
                        if not chain_ok:
                            add(
                                '必改',
                                '2.器件应力',
                                sheet,
                                sorted(chain_refs),
                                pin_nets,
                                f'高压电阻 {ref} 单颗耐压 {vr:.0f}V 在 {max_v:.0f}V 网络下不满足降额'
                                f'（单颗上限 {vr * factor:.0f}V，未检测到有效串联分压或串联总耐压仍不足）',
                                f'配置降额系数 res_v={factor}，高压采样/泄放应多颗真正串联分压（并联不能分压）',
                                f'建议至少串联 {max(2, int(max_v / max(vr * factor, 1.0)) + 1)} 颗或更换高压电阻封装',
                                '脚本判',
                                'HV_DIVIDER_SINGLE_RES',
                                loc,
                            )
                elif vr < req_v:
                    add(
                        '必改',
                        '2.器件应力',
                        sheet,
                        [ref],
                        pin_nets,
                        f'{ref} 额定耐压 {vr:.0f}V 低于所在网络电压 {max_v:.0f}V '
                        f'按降额系数 {factor} 要求的 {req_v:.0f}V',
                        f'耐压校核公式：V_rated >= V_net / derating ({max_v:.0f} / {factor} = {req_v:.0f}V)',
                        f'更换耐压不低于 {req_v:.0f}V 的器件，或采用两串均压方案',
                        '脚本判',
                        'VOLTAGE_DERATING_FAIL',
                        loc,
                    )

    # 未归类且连接功率器件的未知网络必须报错，不能静默跳过（模块 2.2）
    unclassified_reported = set()
    for comp in components:
        ref = comp['ref']
        for pin in comp.get('pins', []):
            pnet = str(pin.get('net', '')).strip()
            if not pnet or pnet.startswith('NC') or pnet in unclassified_reported:
                continue
            if not _is_power_pin(comp, pin):
                continue
            dom, _v, iso, _nc = net_info(pnet)
            if not dom and not str(iso).startswith('DRV_'):
                unclassified_reported.add(pnet)
                add(
                    '必改',
                    '2.器件应力',
                    comp.get('sheet', ''),
                    [ref],
                    [pnet],
                    f'功率网络 {pnet}（连接 {ref}.{pin["number"]}）未能归类电压域，拒绝静默跳过',
                    '非标准网名若未指定种子电压域且未从源头传播到达，将漏查耐压降额与跨隔离违规',
                    f'在配置文件 net_domains 中显式指定 {pnet} 所属电压域（如 AC_IN/PFC_BUS/SEC_OUT/LV_CTRL）',
                    '脚本判',
                    'UNCLASSIFIED_POWER_NET',
                    comp.get('location'),
                )

    # ================================================================ 3. 隔离
    y_cap_total_nf = 0.0
    y_cap_refs = []
    for comp in components:
        if _is_y_cap(comp):
            val = parse_si(comp.get('value') or (comp.get('params') or {}).get('Value', ''))
            if val is not None:
                y_cap_total_nf += val * 1e9
            y_cap_refs.append(comp['ref'])

    # 跨隔离域直连检测：同一网络出现两个不同隔离域；或非隔离器件连接了不同隔离域的网络
    hv_net_table = []
    for net_name, _members in sorted(nets.items()):
        dom, v_dom, iso, ncls = net_info(net_name)
        if v_dom >= cfg['hv_threshold_v'] or iso in ('PRI_HV', 'SEC_HV', 'PE'):
            hv_net_table.append(
                [
                    net_name,
                    dom or '待确认',
                    f'{v_dom:.0f}V',
                    iso or '待确认',
                    ncls or '待定义',
                    '由 PCB 工程师按 IEC/GB 标准与 CTI/污染等级确定',
                ]
            )

    # 同一物理网络若合并了来自多个不同主隔离域的别名（如导线误把 PGND_PFC 与 DGND 短接）
    for net_name, aliases in sorted((design_ir.get('net_aliases') or {}).items()):
        alias_zones = {}
        for al in aliases:
            _ad, _av, aiso, _ac = classify_net(al, cfg, explicit_domains, explicit_iso)
            if aiso and not aiso.startswith('DRV_'):
                alias_zones.setdefault(aiso, []).append(al)
        if len(alias_zones) > 1:
            add(
                '必改',
                '3.隔离',
                '',
                [],
                aliases,
                f'网络 {net_name} 合并了多个冲突隔离域的别名：{", ".join(sorted(alias_zones))}',
                '同一根导线直接短接不同隔离域（如原边地与低压控制地）将彻底破坏安规隔离',
                '断开跨隔离域的误连导线或错误同名网络标号，仅经隔离器件/变压器/Y 电容跨接',
                '脚本判',
                'ISOLATION_NET_SHORT',
            )

    for comp in components:
        ref = comp['ref']
        pin_nets = [p['net'] for p in comp.get('pins', []) if p.get('net')]
        zones = {net_info(n)[2] for n in pin_nets if net_info(n)[2]}
        # 去掉仅涉及局部驱动地与其所驱动的高压桥臂节点的正常浮地关系
        if _comp_type(comp) == 'mosfet':
            # MOSFET 的 D/S 在高压域、G/KS 在浮地驱动域是正常的，不视为跨原副边短路
            non_drv = {z for z in zones if not z.startswith('DRV_')}
            if len(non_drv) > 1:
                add(
                    '必改',
                    '3.隔离',
                    comp.get('sheet', ''),
                    [ref],
                    pin_nets,
                    f'功率管 {ref} 跨越多个主隔离域：{", ".join(sorted(non_drv))}',
                    '非隔离器件严禁跨隔离域直连',
                    '检查引脚连线与隔离域划分',
                    '脚本判',
                    'ISOLATION_VIOLATION',
                    comp.get('location'),
                )
            continue
        if len(zones) > 1 and not _is_barrier_part(comp):
            role_up = str(comp.get('role', '')).upper()
            non_drv = {z for z in zones if not z.startswith('DRV_')}
            # DESAT 高压快恢复二极管一端接浮地 DRV_*、另一端接对应功率管漏极主域属正常拓扑，但严禁跨原副边
            if role_up == 'DESAT_DIODE' and len(non_drv) <= 1:
                continue
            # 外部电源输入接线端子（J*/CONN/TERM）同时含 AC_IN/PRI_HV 与 PE 引脚属物理连接器，由 PCB 爬电把关
            if (
                str(comp.get('ref', '')).upper().startswith('J')
                and 'CONN' in f'{comp.get("value", "")} {comp.get("lib_ref", "")} {comp.get("description", "")}'.upper()
                and len(non_drv - {'PE'}) <= 1
            ):
                continue
            # Net Tie 允许在同一主隔离域内单点连接 AGND/DGND，但严禁跨高压隔离域
            if comp.get('is_net_tie') and not ({'PRI_HV', 'SEC_HV'} <= zones or len(zones - {'LV_CTRL'}) > 1):
                continue
            add(
                '必改',
                '3.隔离',
                comp.get('sheet', ''),
                [ref],
                pin_nets,
                f'非隔离器件 {ref}({comp.get("value", "")}) 跨接不同隔离域：{", ".join(sorted(zones))}',
                '跨隔离域连接只能经过变压器、隔离器件（光耦/隔离驱动/霍尔/继电器）或 Y 电容',
                '改为隔离器件桥接或修正错误网络归属',
                '脚本判',
                'ISOLATION_VIOLATION',
                comp.get('location'),
            )

    max_y = float(y_calc['max_total_nf'])
    y_formula = y_calc['formula']
    if y_cap_total_nf > max_y:
        add(
            '必改',
            '3.隔离',
            '',
            y_cap_refs,
            [],
            f'Y 电容总容量 {y_cap_total_nf:.2f}nF 超过接触电流计算上限 {max_y:.2f}nF',
            f'漏电流公式：{y_formula}',
            f'减小 Y 电容容值或调整配置 y_cap_calc 核定漏电流预算（当前上限 {max_y:.2f}nF）',
            '脚本判',
            'Y_CAP_EXCEED_LIMIT',
        )
    elif y_cap_refs:
        add(
            '提示',
            '3.隔离',
            '',
            y_cap_refs,
            [],
            f'已识别 {len(y_cap_refs)} 颗 Y 电容，总容量 {y_cap_total_nf:.2f}nF（上限 {max_y:.2f}nF）',
            f'漏电流公式：{y_formula}',
            '请核对 Y1/Y2 安规认证等级与实际耐压',
            '脚本判',
            'Y_CAP_SUMMARY',
        )

    # ================================================================ 4. SiC 驱动（逐 MOSFET 检查）
    mosfets = [c for c in components if _comp_type(c) == 'mosfet']
    drv_supplies_used = {}
    for q in mosfets:
        qref = q['ref']
        qsheet = q.get('sheet', '')
        qloc = q.get('location')
        p_list = q.get('pins', [])
        pins = {str(p.get('name', '')).upper(): p for p in p_list if str(p.get('name', '')).strip()}
        p_by_num = {str(p.get('number', '')): p for p in p_list if str(p.get('number', '')).strip()}
        is_3pin_to247 = len(p_list) == 3 and not pins
        if is_3pin_to247:
            g_pin = p_by_num.get('1')
            d_pin = p_by_num.get('2')
            s_pin = p_by_num.get('3')
            ks_pin = None
        else:
            g_pin = pins.get('G') or pins.get('GATE') or p_by_num.get('4') or p_by_num.get('3')
            ks_pin = pins.get('KS') or pins.get('KELVIN') or (p_by_num.get('3') if len(p_list) >= 4 else None)
            s_pin = pins.get('S') or pins.get('SOURCE') or p_by_num.get('2')
            d_pin = pins.get('D') or pins.get('DRAIN') or p_by_num.get('1')
        d_net = d_pin.get('net', '') if d_pin else ''
        g_net = g_pin.get('net', '') if g_pin else ''
        ks_net = ks_pin.get('net', '') if ks_pin else ''
        s_net = s_pin.get('net', '') if s_pin else ''
        ret_net = ks_net if ks_pin else s_net

        # 检查 4 脚开尔文源接法
        if ks_pin:
            ks_connected_to_drv = False
            if ks_net:
                for m in nets.get(ks_net, []):
                    c = comp_by_ref.get(m['ref'])
                    if c and (
                        str(c.get('kind', '')).upper() == 'ISO_DRIVER'
                        or 'DRV' in str(c.get('ref', '')).upper()
                        or 'DRV' in str(c.get('value', '')).upper()
                    ):
                        ks_connected_to_drv = True
            if ks_net and ks_net == s_net:
                add(
                    '必改',
                    '4.SiC驱动',
                    qsheet,
                    [qref],
                    [ks_net, s_net],
                    f'4 脚器件 {qref} 的开尔文源 KS 与功率源 S 短接在同一网络 {ks_net}',
                    'KS 与功率源 S 在芯片外短接会引入功率回路 di/dt 干扰，失去开尔文源优势并可能误触发',
                    '将 KS 单独引回驱动芯片 GND2/VEE 参考端，功率源 S 仅走主功率回路',
                    '脚本判',
                    'KELVIN_SOURCE_SHORTED',
                    qloc,
                )
            elif not ks_connected_to_drv:
                add(
                    '必改',
                    '4.SiC驱动',
                    qsheet,
                    [qref],
                    [ks_net or '(悬空)'],
                    f'4 脚器件 {qref} 的开尔文源 KS 未接到隔离驱动参考地',
                    'SiC 高速开关依赖 KS 提供独立栅极返回路径',
                    '将 KS 连接至对应隔离驱动芯片的参考地（GND2）',
                    '脚本判',
                    'KELVIN_SOURCE_MISSING_DRV',
                    qloc,
                )

        # 通过栅极网络追踪栅极电阻与驱动芯片
        drv_comp = None
        rg_found = []
        rgs_found = []
        visited_nets = {g_net} if g_net else set()
        queue = list(visited_nets)
        depth = 0
        while queue and depth < 3:
            nxt = []
            for cn in queue:
                for m in nets.get(cn, []):
                    c = comp_by_ref.get(m['ref'])
                    if not c or c is q:
                        continue
                    ct = _comp_type(c)
                    is_drv = _is_iso_driver(c)
                    if is_drv:
                        drv_comp = c
                    elif ct == 'res':
                        other_nets = [p['net'] for p in c.get('pins', []) if p.get('net') and p['net'] != cn]
                        if any(on in (s_net, ks_net) and on for on in other_nets):
                            rgs_found.append(c['ref'])
                        else:
                            rg_found.append(c['ref'])
                            for on in other_nets:
                                if on not in visited_nets:
                                    visited_nets.add(on)
                                    nxt.append(on)
                    elif ct == 'diode':
                        other_nets = [p['net'] for p in c.get('pins', []) if p.get('net') and p['net'] != cn]
                        for on in other_nets:
                            if on not in visited_nets:
                                visited_nets.add(on)
                                nxt.append(on)
            queue = nxt
            depth += 1

        # 若从栅极未找到，尝试通过开尔文源 KS 反查驱动芯片（确保 CLAMP/Rg 错连时仍能定位驱动器）
        if drv_comp is None and ks_net:
            for m in nets.get(ks_net, []):
                c = comp_by_ref.get(m['ref'])
                if c and _is_iso_driver(c):
                    drv_comp = c
                    break

        # 3.4: 栅极电阻必须在驱动 OUT 和栅极 G 之间；Rgs 必须在 G 和 KS（4 脚管）之间
        if drv_comp:
            dpins_pre = {str(p.get('name', '')).upper(): p for p in drv_comp.get('pins', [])}
            out_pin = dpins_pre.get('OUT') or dpins_pre.get('OUTH') or dpins_pre.get('7')
            out_net = out_pin.get('net', '') if out_pin else ''
            if out_net and g_net:
                direct_rg = has_res_between(out_net, g_net)
                if not direct_rg:
                    # 允许经二极管并联分支 1 跳
                    diode_rg = False
                    for m in nets.get(out_net, ()):
                        dc = comp_by_ref.get(m['ref'])
                        if dc and _comp_type(dc) == 'diode':
                            for dp in dc.get('pins', []):
                                if dp.get('net') and dp['net'] != out_net and has_res_between(dp['net'], g_net):
                                    diode_rg = True
                    if not diode_rg:
                        if rg_found:
                            add(
                                '必改',
                                '4.SiC驱动',
                                qsheet,
                                [qref, drv_comp['ref'], *rg_found[:2]],
                                [out_net, g_net],
                                f'{qref} 栅极电阻未正确连接在驱动 OUT({out_net}) 与栅极 G({g_net}) 之间',
                                'SiC 门极电阻必须串联在驱动输出与栅极之间以有效阻尼并限制峰值电流',
                                f'核对 {qref} 驱动回路，将 Rg 跨接在 {out_net} 与 {g_net} 之间',
                                '脚本判',
                                'DRV_RG_TOPOLOGY_ERROR',
                                qloc,
                            )
                        else:
                            add(
                                '建议',
                                '4.SiC驱动',
                                qsheet,
                                [qref],
                                [g_net],
                                f'{qref} 栅极路径未检测到限流驱动电阻（Rg_on / Rg_off）',
                                'SiC MOSFET 需外置开通/关断栅极电阻抑制振荡与控制 dv/dt',
                                '在驱动输出与栅极间增加独立 Rg_on 与 Rg_off（并联快速关断二极管）',
                                '脚本判',
                                'DRV_NO_RG',
                                qloc,
                            )
        elif not rg_found:
            add(
                '建议',
                '4.SiC驱动',
                qsheet,
                [qref],
                [g_net],
                f'{qref} 栅极路径未检测到限流驱动电阻（Rg_on / Rg_off）',
                'SiC MOSFET 需外置开通/关断栅极电阻抑制振荡与控制 dv/dt',
                '在驱动输出与栅极间增加独立 Rg_on 与 Rg_off（并联快速关断二极管）',
                '脚本判',
                'DRV_NO_RG',
                qloc,
            )

        rgs_correct = has_res_between(g_net, ret_net) if (g_net and ret_net) else []
        # 阻值合理性：Rg > 200Ω 建议复核；Rgs < 1kΩ 必改（去重）
        for rg_ref in dict.fromkeys(rg_found):
            rc = comp_by_ref.get(rg_ref)
            if rc:
                rv = parse_si(rc.get('value') or (rc.get('params') or {}).get('Value', ''))
                if rv is not None and rv > 200.0:
                    add(
                        '建议',
                        '4.SiC驱动',
                        qsheet,
                        [qref, rg_ref],
                        [g_net],
                        f'{qref} 栅极电阻 {rg_ref} 阻值偏高（{rv:g}Ω > 200Ω）',
                        'SiC MOSFET 栅极驱动电阻通常为几欧至几十欧，过高将显著增大开关损耗',
                        f'核对 {rg_ref} 阻值与器件规格书推荐值',
                        '脚本判',
                        'DRV_RG_VALUE_ABNORMAL',
                        qloc,
                    )
        for rgs_ref in rgs_correct:
            rc = comp_by_ref.get(rgs_ref)
            if rc:
                rv = parse_si(rc.get('value') or (rc.get('params') or {}).get('Value', ''))
                if rv is not None and rv < 1000.0:
                    add(
                        '必改',
                        '4.SiC驱动',
                        qsheet,
                        [qref, rgs_ref],
                        [g_net, ret_net],
                        f'{qref} 栅源下拉电阻 {rgs_ref} 阻值过低（{rv:g}Ω < 1kΩ）',
                        '过低的下拉电阻会导致驱动静态功耗激增、拉低开通栅压甚至烧毁驱动输出',
                        f'将 {rgs_ref} 调整为典型 10kΩ~47kΩ',
                        '脚本判',
                        'DRV_RGS_VALUE_TOO_LOW',
                        qloc,
                    )
        rgs_to_power_s = has_res_between(g_net, s_net) if (ks_pin and g_net and s_net and s_net != ks_net) else []
        if rgs_to_power_s and not rgs_correct:
            add(
                '必改',
                '4.SiC驱动',
                qsheet,
                [qref, *rgs_to_power_s[:2]],
                [g_net, s_net, ks_net],
                f'4 脚器件 {qref} 的下拉电阻 Rgs 错接在 G 与功率源 S({s_net}) 之间，未接到开尔文源 KS({ks_net})',
                'Rgs 跨接到功率源会把功率回路 di/dt 噪声耦合进栅极，易误导通',
                f'将下拉电阻 Rgs 改接在 G({g_net}) 与 KS({ks_net}) 之间',
                '脚本判',
                'DRV_RGS_TOPOLOGY_ERROR',
                qloc,
            )
        elif not rgs_correct and not rgs_found:
            add(
                '建议',
                '4.SiC驱动',
                qsheet,
                [qref],
                [g_net],
                f'{qref} 未检测到栅源下拉电阻（Rgs）',
                '上电/异常高阻态时缺下拉电阻易造成误导通炸管',
                '在 G 与 KS 之间并联 10k~47k 下拉电阻',
                '脚本判',
                'DRV_NO_RGS_PULLDOWN',
                qloc,
            )

        if drv_comp:
            dpins = {str(p.get('name', '')).upper(): p for p in drv_comp.get('pins', [])}
            dref = drv_comp['ref']
            vee_pin = dpins.get('VEE2') or dpins.get('VEE') or dpins.get('VSS2')
            gnd2_pin = dpins.get('GND2') or dpins.get('COM') or dpins.get('KS_RET')
            clamp_pin = dpins.get('CLAMP') or dpins.get('AMC')
            desat_pin = dpins.get('DESAT') or dpins.get('OC') or dpins.get('DESAT_IN')
            vcc2_pin = dpins.get('VCC2') or dpins.get('VDD2')
            gnd2_net = gnd2_pin.get('net', '') if gnd2_pin else ks_net
            if vee_pin:
                vee_net = vee_pin.get('net', '')
                if not vee_net or (gnd2_net and vee_net == gnd2_net) or vee_net.upper().endswith(('GND', 'GND2', 'KS')):
                    add(
                        '必改',
                        '4.SiC驱动',
                        qsheet,
                        [qref, dref],
                        [vee_net, gnd2_net],
                        f'{qref} 驱动器 {dref} 缺失负压关断（VEE2 接 {vee_net or "悬空"}，与参考地同网或未接负压）',
                        '1200V SiC MOSFET 桥臂高 dv/dt 下 0V 关断易发生米勒误导通直通',
                        '将 VEE2 接入独立 -3V~-5V 负压隔离电源',
                        '脚本判',
                        'DRV_NO_NEGATIVE_BIAS',
                        drv_comp.get('location'),
                    )
                else:
                    # 3.1: VEE2 必须连到负压源且与驱动参考地间有去耦电容
                    vee_has_source = any(
                        comp_by_ref.get(m['ref']) and _is_neg_supply_part(comp_by_ref[m['ref']])
                        for m in nets.get(vee_net, ())
                        if m['ref'] != dref
                    )
                    if not vee_has_source:
                        add(
                            '必改',
                            '4.SiC驱动',
                            qsheet,
                            [qref, dref],
                            [vee_net],
                            f'{qref} 驱动器 {dref} 的 VEE2({vee_net}) 未连接到负压源（疑似单脚或空网）',
                            '仅有 VEE2 网名没有真实隔离负压电源或稳压分压无法提供关断负偏压',
                            f'将 {vee_net} 接入独立隔离电源负输出（-3V~-5V）或稳压负压电路',
                            '脚本判',
                            'DRV_VEE2_NO_SOURCE',
                            drv_comp.get('location'),
                        )
                    if not has_cap_between(vee_net, gnd2_net or ks_net):
                        add(
                            '必改',
                            '4.SiC驱动',
                            qsheet,
                            [qref, dref],
                            [vee_net, gnd2_net or ks_net],
                            f'{qref} 驱动器 {dref} 的 VEE2({vee_net}) 与参考地({gnd2_net or ks_net}) 间缺少去耦电容',
                            '负压轨缺乏就近储能去耦将导致关断瞬间负压跌落引发误导通',
                            f'在 {vee_net} 与 {gnd2_net or ks_net} 间就近并联 1uF+100nF 去耦电容',
                            '脚本判',
                            'DRV_VEE2_NO_DECOUPLING',
                            drv_comp.get('location'),
                        )
            else:
                add(
                    '建议',
                    '4.SiC驱动',
                    qsheet,
                    [qref, dref],
                    [],
                    f'{qref} 驱动器 {dref} 未定义 VEE2 负压引脚，请人工核查是否具备负压关断',
                    '1200V SiC 建议负压关断',
                    '确认驱动方案是否含负压关断',
                    '人工判',
                    'DRV_CHECK_NEGATIVE_BIAS',
                    drv_comp.get('location'),
                )
            # 3.2: CLAMP 必须直接连接到对应 MOSFET 栅极 G，不经栅阻
            if not clamp_pin or not clamp_pin.get('net'):
                add(
                    '建议',
                    '4.SiC驱动',
                    qsheet,
                    [qref, dref],
                    [],
                    f'{qref} 驱动器 {dref} 未接米勒钳位（CLAMP）引脚',
                    '有源米勒钳位可进一步抑制高速关断串扰',
                    '接入 CLAMP 引脚至 MOSFET 栅极或说明替代防串扰措施',
                    '脚本判',
                    'DRV_NO_MILLER_CLAMP',
                    drv_comp.get('location'),
                )
            elif g_net and clamp_pin['net'] != g_net:
                add(
                    '必改',
                    '4.SiC驱动',
                    qsheet,
                    [qref, dref],
                    [clamp_pin['net'], g_net],
                    f'{qref} 驱动器 {dref} 的 CLAMP 引脚接至 {clamp_pin["net"]}，未直连 MOSFET 栅极 {g_net}',
                    '有源米勒钳位必须在栅阻之后的 MOSFET 栅极就近接入，经栅阻或悬空将失去钳位作用',
                    f'将 {dref}.CLAMP 直接连接至 {g_net}',
                    '脚本判',
                    'DRV_CLAMP_NOT_DIRECT_TO_GATE',
                    drv_comp.get('location'),
                )
            # 3.3: DESAT 必须经高压快恢复二极管连到漏极并有消隐电容（否则须找到替代硬件过流路径）
            if not desat_pin or not desat_pin.get('net'):
                add(
                    '必改',
                    '4.SiC驱动',
                    qsheet,
                    [qref, dref],
                    [],
                    f'{qref} 驱动器 {dref} 未接退饱和/过流保护（DESAT）',
                    '7kW 高压功率模块短路时必须有硬件微秒级保护',
                    '连接 DESAT 采样网络（快恢复高压二极管+消隐电容）或说明独立硬件过流替代方案',
                    '脚本判',
                    'DRV_NO_DESAT',
                    drv_comp.get('location'),
                )
            else:
                desat_net = desat_pin['net']
                has_blk_cap = has_cap_between(desat_net, gnd2_net or ks_net)
                has_hv_diode_to_d = False
                desat_diodes = []
                # 允许最多 4 跳的 DESAT -> D -> R -> Q.D / DESAT -> R -> D -> Q.D / 串联多二极管，至少经过 1 颗二极管
                frontier = [(desat_net, 0, [])]
                seen_states = {(desat_net, False)}
                while frontier:
                    cn, hops, path_diodes = frontier.pop(0)
                    if hops >= 4:
                        continue
                    for m in nets.get(cn, ()):
                        dc = comp_by_ref.get(m['ref'])
                        if not dc:
                            continue
                        dt = _comp_type(dc)
                        if dt == 'diode':
                            for dp in dc.get('pins', []):
                                dn = dp.get('net', '')
                                if not dn or dn == cn:
                                    continue
                                new_diodes = [*path_diodes, (dc, cn, dn)]
                                if dn == d_net:
                                    has_hv_diode_to_d = True
                                    desat_diodes.extend(new_diodes)
                                elif (dn, True) not in seen_states:
                                    seen_states.add((dn, True))
                                    frontier.append((dn, hops + 1, new_diodes))
                        elif dt == 'res':
                            for rp in dc.get('pins', []):
                                rn = rp.get('net', '')
                                if not rn or rn == cn:
                                    continue
                                if rn == d_net and path_diodes:
                                    has_hv_diode_to_d = True
                                    desat_diodes.extend(path_diodes)
                                elif (rn, bool(path_diodes)) not in seen_states:
                                    seen_states.add((rn, bool(path_diodes)))
                                    frontier.append((rn, hops + 1, path_diodes))
                # 核查 DESAT 高压二极管耐压与 A/K 极性
                d_dom_v = net_info(d_net)[1] if d_net else 0.0
                for dc, des_side_net, drain_side_net in desat_diodes:
                    d_vr = _parse_rating(
                        dc.get('voltage_rating') or (dc.get('params') or {}).get('VoltageRating', ''), 'V'
                    )
                    req_d_vr = max(600.0, d_dom_v)
                    if d_vr is not None and d_vr < req_d_vr:
                        add(
                            '必改',
                            '4.SiC驱动',
                            qsheet,
                            [qref, dref, dc['ref']],
                            [des_side_net, drain_side_net],
                            f'{qref} 的 DESAT 二极管 {dc["ref"]} 耐压 {d_vr:.0f}V 不足（需 >= {req_d_vr:.0f}V）',
                            'DESAT 阻塞二极管必须承受对应 MOSFET 关断时的全部漏源母线高压',
                            f'更换耐压 >= {max(1200.0, req_d_vr):.0f}V 的高压快恢复二极管',
                            '脚本判',
                            'DRV_DESAT_DIODE_VOLTAGE_LOW',
                            dc.get('location'),
                        )
                    dp_by_name = {
                        str(p.get('name', '')).upper(): p.get('net', '')
                        for p in dc.get('pins', [])
                        if str(p.get('name', '')).upper() in ('A', 'K', 'ANODE', 'CATHODE')
                    }
                    a_net = dp_by_name.get('A') or dp_by_name.get('ANODE') or ''
                    k_net = dp_by_name.get('K') or dp_by_name.get('CATHODE') or ''
                    if a_net and k_net and (a_net == drain_side_net or k_net == des_side_net):
                        add(
                            '必改',
                            '4.SiC驱动',
                            qsheet,
                            [qref, dref, dc['ref']],
                            [des_side_net, drain_side_net],
                            f'{qref} 的 DESAT 二极管 {dc["ref"]} 极性反接（A 接 {a_net}、K 接 {k_net}）',
                            'DESAT 二极管须阳极(A)朝驱动 DESAT 端、阴极(K)朝 MOSFET 漏极(D)，反接会引入高压击穿驱动',
                            f'将 {dc["ref"]} 翻转，使 A 接 {des_side_net} 侧、K 接 {drain_side_net} 侧',
                            '脚本判',
                            'DRV_DESAT_DIODE_REVERSED',
                            dc.get('location'),
                        )
                if not has_hv_diode_to_d or not has_blk_cap:
                    if has_hw_ocp_path:
                        add(
                            '提示',
                            '4.SiC驱动',
                            qsheet,
                            [qref, dref],
                            [desat_net, d_net],
                            f'{qref} 驱动器 {dref} 的 DESAT 回路未完备，已检测到硬件过流比较器封锁 PWM 路径作为替代',
                            '硬件 OCP 替代 DESAT 须人工核对比较器是否确实覆盖该桥臂与响应延时（<2us）',
                            '确认硬件过流检测通道覆盖本管并在设计说明中归档',
                            '人工判',
                            'DRV_DESAT_REPLACED_BY_HW_OCP',
                            drv_comp.get('location'),
                        )
                    else:
                        miss_parts = []
                        if not has_hv_diode_to_d:
                            miss_parts.append(f'至漏极({d_net or "?"})的高压快恢复二极管')
                        if not has_blk_cap:
                            miss_parts.append(f'至参考地({gnd2_net or ks_net or "?"})的消隐电容')
                        add(
                            '必改',
                            '4.SiC驱动',
                            qsheet,
                            [qref, dref],
                            [desat_net, d_net],
                            f'{qref} 驱动器 {dref} 的 DESAT({desat_net}) 回路不完整，缺少：{"、".join(miss_parts)}',
                            '不完整的 DESAT 回路无法检测短路且未检测到替代硬件过流比较器封锁 PWM 路径',
                            '补齐高压快恢复二极管至对应漏极与消隐电容，或提供直封 PWM 的硬件过流比较器',
                            '脚本判',
                            'DRV_DESAT_INCOMPLETE',
                            drv_comp.get('location'),
                        )
            if vcc2_pin and vcc2_pin.get('net'):
                sup = vcc2_pin['net']
                drv_gnd_ref = gnd2_net or ks_net or s_net
                if sup in drv_supplies_used:
                    prev_q, prev_gnd = drv_supplies_used[sup]
                    if prev_gnd and drv_gnd_ref and prev_gnd == drv_gnd_ref:
                        add(
                            '提示',
                            '4.SiC驱动',
                            qsheet,
                            [qref, prev_q],
                            [sup],
                            f'驱动供电网络 {sup} 由共参考地（{drv_gnd_ref}）的两颗管子共享（{prev_q} 与 {qref}）',
                            '共参考地的双低边或并联 SiC 管允许共享隔离电源，仍需人工校核功率与退耦容量',
                            '确认电源输出功率、瞬态电流与去耦电容覆盖多管同时开关需求',
                            '人工判',
                            'DRV_SHARED_SUPPLY_COMMON_GND',
                            drv_comp.get('location'),
                        )
                    else:
                        add(
                            '必改',
                            '4.SiC驱动',
                            qsheet,
                            [qref, prev_q],
                            [sup],
                            f'驱动供电网络 {sup} 被不同参考地的管子复用（{prev_q} 与 {qref}）',
                            '桥臂上下管或不同参考地驱动供电必须各自独立隔离，共用供电会导致短路或浮地冲突',
                            '为每个独立参考地桥臂管配置独立隔离驱动电源',
                            '脚本判',
                            'DRV_SHARED_SUPPLY',
                            drv_comp.get('location'),
                        )
                else:
                    drv_supplies_used[sup] = (qref, drv_gnd_ref)
        else:
            add(
                '建议',
                '4.SiC驱动',
                qsheet,
                [qref],
                [g_net],
                f'{qref} 未自动关联到隔离驱动芯片，请人工核查驱动链路',
                '可能经层次端口跨页连接驱动',
                '核查对应驱动页的负压关断、米勒钳位、DESAT 与独立供电',
                '人工判',
                'DRV_NOT_LINKED',
                qloc,
            )

    # ================================================================ 5. 采样和保护
    has_fuse = any(
        str(c['ref']).upper().startswith('F') or str(c.get('kind', '')).upper() == 'FUSE' for c in components
    )
    has_mov = any(
        str(c['ref']).upper().startswith('RV') or str(c.get('kind', '')).upper() in ('MOV', 'VARISTOR')
        for c in components
    )
    has_prechg = any(
        'PRE' in f'{c["ref"]} {c.get("description", "")} {c.get("role", "")}'.upper()
        or str(c.get('kind', '')).upper() == 'RELAY'
        for c in components
    )
    has_contactor = any(
        str(c.get('kind', '')).upper() == 'CONTACTOR'
        or 'CONT' in f'{c["ref"]} {c.get("description", "")} {c.get("role", "")}'.upper()
        or 'K_OUT' in str(c['ref']).upper()
        for c in components
    )
    has_estop = any(
        'ESTOP' in f'{c["ref"]} {c.get("value", "")} {c.get("description", "")} {n}'.upper()
        for c in components
        for n in [p.get('net', '') for p in c.get('pins', [])] + ['']
    )
    for flag, label, code in (
        (has_fuse, '输入保险丝（F）', 'PROT_MISSING_FUSE'),
        (has_mov, '输入压敏电阻（MOV/RV）', 'PROT_MISSING_MOV'),
        (has_prechg, '预充电阻与预充继电器', 'PROT_MISSING_PRECHARGE'),
        (has_contactor, '输出接触器/继电器', 'PROT_MISSING_CONTACTOR'),
        (has_estop, '急停（ESTOP）硬件接口', 'PROT_MISSING_ESTOP'),
    ):
        if not flag:
            add(
                '建议',
                '5.采样和保护',
                '',
                [],
                [],
                f'未识别到 {label}',
                '7kW 直流充电模块关键保护环节须齐备',
                f'补充 {label} 或确认是否由上级机柜提供',
                '脚本判',
                code,
            )

    add(
        '提示',
        '5.采样和保护',
        '',
        [],
        [],
        '需人工复核：ADC/运放输入 RC 滤波与钳位、霍尔 VREF 偏置、硬件过流过压比较器直封 PWM 路径',
        '拓扑语义与外部接口需结合完整图面与芯片手册判断',
        '逐项确认硬件比较器（CMPSS/外部比较器）不经过软件即可直接封锁 PWM/驱动使能',
        '人工判',
        'SENSING_MANUAL_CHECK',
    )

    # ================================================================ 6. MCU 和 CAN
    has_mcu = any(
        any(
            k in f'{c.get("lib_ref", "")} {c.get("mpn", "")} {c.get("value", "")} {c.get("sheet", "")}'.upper()
            for k in ('MCU', 'STM32', 'F280', 'DSP', 'C2000')
        )
        for c in components
    )
    has_can = any(
        any(
            k in f'{c.get("lib_ref", "")} {c.get("mpn", "")} {c.get("value", "")}'.upper()
            for k in ('CAN', 'TJA10', 'SN65HVD', 'ISO1042')
        )
        for c in components
    )
    if has_mcu:
        add(
            '提示',
            '6.MCU与CAN',
            '',
            [],
            [],
            '需人工复核 MCU 最小系统：复位、时钟晶振、SWD/JTAG 下载口、BOOT 引脚、模拟电源/参考及未用引脚处理',
            '芯片引脚定义须以对应型号 Datasheet 为准',
            '按芯片手册逐脚核查并记录未用引脚状态',
            '人工判',
            'MCU_MANUAL_CHECK',
        )
    if has_can:
        has_120 = any(parse_si(c.get('value', '')) in (120.0, 60.0) for c in components if _comp_type(c) == 'res')
        if not has_120:
            add(
                '建议',
                '6.MCU与CAN',
                '',
                [],
                [],
                '检测到 CAN 收发器但未发现 120Ω 终端电阻',
                'CAN 总线缺少终端匹配易导致通信反射与丢帧',
                '在 CANH/CANL 间预留 120Ω（或分裂终端 60Ω+60Ω）终端电阻',
                '脚本判',
                'CAN_MISSING_TERM_RES',
            )

    # ================================================================ 7. BOM 检查
    val_to_mpns = defaultdict(set)
    for comp in components:
        if comp.get('dnp'):
            continue
        ref = comp['ref']
        sheet = comp.get('sheet', '')
        mpn = str(comp.get('mpn', '')).strip()
        fp = str(comp.get('footprint', '')).strip()
        if not mpn:
            add(
                '必改',
                '7.BOM',
                sheet,
                [ref],
                [],
                f'{ref} 缺少 MPN（制造商料号）',
                '缺料号无法准确采购和核验器件参数',
                '补齐 MPN 及制造商信息',
                '脚本判',
                'BOM_MISSING_MPN',
                comp.get('location'),
            )
        if not fp:
            add(
                '必改',
                '7.BOM',
                sheet,
                [ref],
                [],
                f'{ref} 缺少 Footprint（PCB 封装）',
                '缺封装将导致 AD 编译告警且无法导入 PCB',
                '指定并核验对应的 PcbLib 封装',
                '脚本判',
                'BOM_MISSING_FOOTPRINT',
                comp.get('location'),
            )
        if mpn and comp.get('value'):
            key = (_comp_type(comp), str(comp.get('value')).strip().upper(), fp.upper())
            val_to_mpns[key].add(mpn)
    for (ct, val, fp), mpns in val_to_mpns.items():
        if len(mpns) > 1 and ct in ('res', 'cap', 'ind'):
            add(
                '提示',
                '7.BOM',
                '',
                [],
                [],
                f'同规格同封装器件存在多个料号：{val} / {fp} -> {", ".join(sorted(mpns))}',
                '同值多料号会增加采购与贴片管理复杂度',
                '建议归一化为单一优选料号',
                '脚本判',
                'BOM_DUPLICATE_MPN',
            )

    # ================================================================ 8. 与仿真参数对照
    if params_doc:
        mismatches = compare_params_with_design(params_doc, components)
        for mm in mismatches:
            add(
                '必改',
                '8.仿真对照',
                mm.get('sheet', ''),
                mm['refs'],
                [],
                f'参数 {mm["param"]} 与单一参数源不一致：原理图 {mm["actual"]} '
                f'vs 参数源 {mm["expected"]}（偏差 {mm["error_pct"]}%）',
                'AD 原理图与 PSIM/Simulink 必须保持单一参数源同步',
                '运行 sync-params 同步或核查实际设计改动原因',
                '脚本判',
                'PARAM_SYNC_MISMATCH',
            )

    # ================================================================ 9. 参考设计差异对比
    ref_comparisons = compare_subcircuits(components, findings)
    pdf_paths = meta.get('pdf_paths') or []
    if pdf_paths:
        add(
            '提示',
            '9.图面复核',
            '',
            [],
            [],
            f'已关联原理图 PDF：{", ".join(pdf_paths)}',
            '离线网表/BOM 审图不含图形位置信息',
            '请 Agent 结合原理图 PDF 逐页目视复核上述「人工判」条目',
            '人工判',
            'PDF_CROSS_CHECK',
        )

    # 统计汇总
    severity_order = {'必改': 0, '建议': 1, '提示': 2}
    findings.sort(key=lambda f: (severity_order.get(f['severity'], 9), f['category'], f['id']))
    for new_id, item in enumerate(findings, 1):
        item['id'] = new_id

    summary = {
        'total': len(findings),
        'must_fix': sum(1 for f in findings if f['severity'] == '必改'),
        'suggest': sum(1 for f in findings if f['severity'] == '建议'),
        'info': sum(1 for f in findings if f['severity'] == '提示'),
        'script_judged': sum(1 for f in findings if f['judge_mode'] == '脚本判'),
        'manual_judged': sum(1 for f in findings if f['judge_mode'] == '人工判'),
        'component_count': len(components),
        'net_count': len(nets),
        'sheet_count': len(design_ir.get('sheets') or []),
        'y_cap_total_nf': round(y_cap_total_nf, 3),
        'passed': sum(1 for f in findings if f['severity'] == '必改') == 0,
    }

    return {
        'meta': {
            'source': meta.get('source', 'unknown'),
            'project_name': meta.get('project_name', meta.get('project', 'Schematic')),
            'scope_statement': (
                f'本次审图共读取 {summary["sheet_count"]} 页、'
                f'{summary["component_count"]} 个器件、{summary["net_count"]} 个网络。'
                'AD 的 verify 和 text_review 仅检查连接一致性与文字排版，不属于电气审查。'
                '本次未审项目：PCB 爬电/电气间隙实测、EMC/EMI 辐射传导、热设计与温升、磁件损耗饱和、结构安规认证。'
                '审图通过或编译 0 error 绝不代表可直接制板或量产！'
            ),
            'not_reviewed': [
                'PCB 实际爬电距离与电气间隙（需由 PCB 工程师按 IEC 61851 / GB/T 18487 / IEC 60664 标准确定）',
                'EMC / EMI 滤波效果与辐射/传导整改',
                '器件实际结温、热阻、散热器风道与热应力',
                '磁性元件绕组结构、漏感、磁芯损耗与高温饱和特性',
                '安规认证（安规距离、耐压测试、漏电流实测）与 PCB DFM 工艺',
            ],
            'config_used': {
                'derating': cfg['derating'],
                'y_cap_max_total_nf': max_y,
                'y_cap_calc': y_calc,
                'hv_threshold_v': cfg['hv_threshold_v'],
                'propagation': cfg.get('propagation', {}),
            },
            'references': REFERENCES,
        },
        'summary': summary,
        'findings': findings,
        'hv_nets': hv_net_table,
        'reference_comparisons': ref_comparisons,
        'erc_violations': design_ir.get('erc_violations') or [],
    }
