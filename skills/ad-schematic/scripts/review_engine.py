"""两层 9 维 AD 原理图电气审图引擎。

规则分层：
- 脚本判：确定性电气、连接、应力、隔离、SiC 驱动、BOM、参数一致性规则；
- 人工判：需要工程师/Agent 结合完整原理图 PDF/图面核查的工程判断清单。

底线：本审查与 AD 编译 0 error 都不构成可直接制板或安规认证结论。
"""

from collections import defaultdict
import re

from params_sync import compare_params_with_design, parse_si
from reference_designs import REFERENCES, compare_subcircuits
from review_config import classify_net, load_config

ISOLATION_BARRIER_KINDS = {'TRANSFORMER', 'ISO_DRIVER', 'OPTOCOUPLER', 'HALL_SENSOR', 'RELAY', 'CONTACTOR'}
DECOUPLING_PIN_NAMES = {'VCC', 'VDD', 'VDDIO', 'VDDA', 'VCC1', 'VCC2', 'AVDD', 'DVDD', 'PVDD', 'VBUS_DRV', 'VS'}


def _parse_rating(text, unit_char):
    """从 '1200V', '450Vdc', '20A', '0.25W', '470uF/450V' 中提取指定物理量数值。"""
    s = str(text or '').strip()
    if not s:
        return None
    m = re.search(rf'(\d+(?:\.\d+)?)\s*(m|k|K)?\s*{unit_char}(?:dc|ac|rms|pk|W)?\b', s, re.I)
    if not m:
        # 纯数字直接接受
        m2 = re.fullmatch(r'(\d+(?:\.\d+)?)', s)
        return float(m2.group(1)) if m2 else None
    val = float(m.group(1))
    prefix = m.group(2) or ''
    if prefix == 'm':
        val *= 1e-3
    elif prefix in ('k', 'K'):
        val *= 1e3
    return val


def _is_barrier_part(comp):
    ref = str(comp.get('ref', '')).upper()
    kind = str(comp.get('kind', '')).upper()
    lib = str(comp.get('lib_ref', '')).upper()
    val = str(comp.get('value', '')).upper()
    mpn = str(comp.get('mpn', '')).upper()
    role = str(comp.get('role', '')).upper()
    if kind in ISOLATION_BARRIER_KINDS or role in ('ISOLATOR', 'TRANSFORMER', 'Y_CAP', 'RELAY'):
        return True
    if ref.startswith(('T', 'K', 'RL', 'OC', 'OPTO', 'CY')) or 'Y_CAP' in val or 'Y1' in val or 'Y2' in val:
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
    if kind in ('SIC_MOSFET', 'MOSFET_4P', 'MOSFET') or role == 'MOSFET' or ref.startswith('Q'):
        return 'mosfet'
    if kind in ('DIODE', 'SCHOTTKY', 'ZENER', 'TVS') or role == 'DIODE' or ref.startswith(('D', 'TVS', 'ZD')):
        return 'diode'
    if kind == 'C' or ref.startswith(('C', 'CY', 'CX')):
        return 'cap'
    if kind == 'R' or ref.startswith('R') and not ref.startswith('RL') and not ref.startswith('RV'):
        return 'res'
    if kind == 'L' or ref.startswith('L'):
        return 'ind'
    if kind in ('ISO_DRIVER', 'OPTOCOUPLER', 'HALL_SENSOR') or ref.startswith('U'):
        return 'ic'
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


def review_design(design_ir, *, config_path=None, params_doc=None):
    """执行完整两层 9 维电气审图，返回结构化结果字典。"""
    cfg = load_config(config_path)
    meta = design_ir.get('meta') or {}
    explicit_domains = meta.get('net_domains') or {}
    explicit_iso = meta.get('net_isolation') or {}
    components = design_ir.get('components') or []
    nets = design_ir.get('nets') or {}
    hierarchy = design_ir.get('hierarchy') or {}
    comp_by_ref = {c['ref']: c for c in components if c.get('ref')}
    derating = cfg['derating']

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
        return classify_net(net_name, cfg, explicit_domains, explicit_iso)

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
            comp = comp_by_ref.get(m['ref'])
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

    # 跨页层次端口配对检查
    ports_by_sheet = defaultdict(set)
    for port in hierarchy.get('ports', []):
        ports_by_sheet[port.get('sheet', '')].add(port.get('name', ''))
    for sym in hierarchy.get('sheet_symbols', []):
        target_stem = re.sub(r'\.schdoc$', '', sym.get('filename', ''), flags=re.I)
        target_ports = ports_by_sheet.get(target_stem, set())
        entry_names = {e['name'] for e in sym.get('entries', [])}
        for e_name in sorted(entry_names - target_ports):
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
        for p_name in sorted(target_ports - entry_names):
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
        ctype = _comp_type(comp)
        if ctype not in ('cap', 'diode', 'mosfet', 'res'):
            continue
        ref = comp['ref']
        sheet = comp.get('sheet', '')
        loc = comp.get('location')
        vr = _parse_rating(
            comp.get('voltage_rating')
            or comp.get('params', {}).get('VoltageRating')
            or (comp.get('value', '') if '/' in str(comp.get('value', '')) else ''),
            'V',
        )
        cr = _parse_rating(comp.get('current_rating') or comp.get('params', {}).get('CurrentRating', ''), 'A')
        pr = _parse_rating(comp.get('power_rating') or comp.get('params', {}).get('PowerRating', ''), 'W')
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
                    # 高压电阻单颗耐压不足时提示串联检查
                    if vr * factor < max_v:
                        # 检查是否属于高压串联链（另一端不是地，或对端接另一颗电阻）
                        other_res = False
                        for pn in pin_nets:
                            for m in nets.get(pn, []):
                                if (
                                    m['ref'] != ref
                                    and m['ref'] in comp_by_ref
                                    and _comp_type(comp_by_ref[m['ref']]) == 'res'
                                ):
                                    other_res = True
                        if not other_res:
                            add(
                                '必改',
                                '2.器件应力',
                                sheet,
                                [ref],
                                pin_nets,
                                f'高压电阻 {ref} 单颗耐压 {vr:.0f}V 在 {max_v:.0f}V 网络下不满足降额'
                                f'（单颗上限 {vr * factor:.0f}V）且未检测到串联分压',
                                f'配置降额系数 res_v={factor}，高压采样/泄放应多颗串联分压',
                                f'建议至少串联 {max(2, int(max_v / (vr * factor)) + 1)} 颗或更换高压电阻封装',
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

    # ================================================================ 3. 隔离
    y_cap_total_nf = 0.0
    y_cap_refs = []
    for comp in components:
        if _is_y_cap(comp):
            val = parse_si(comp.get('value') or comp.get('params', {}).get('Value', ''))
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

    max_y = float(cfg.get('y_cap_max_total_nf', 10.0))
    if y_cap_total_nf > max_y:
        add(
            '必改',
            '3.隔离',
            '',
            y_cap_refs,
            [],
            f'Y 电容总容量 {y_cap_total_nf:.2f}nF 超过配置上限 {max_y:.2f}nF',
            'Y 电容总容值过大会导致漏电流超出安规限值',
            f'减小 Y 电容容值或重新评估漏电流预算（上限配置 {max_y:.2f}nF）',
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
            '统计结果用于漏电流初核',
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
        pins = {str(p.get('name', '')).upper(): p for p in q.get('pins', [])}
        g_pin = pins.get('G') or pins.get('4') or pins.get('3')
        ks_pin = pins.get('KS') or pins.get('KELVIN')
        s_pin = pins.get('S') or pins.get('2')
        g_net = g_pin.get('net', '') if g_pin else ''
        ks_net = ks_pin.get('net', '') if ks_pin else ''
        s_net = s_pin.get('net', '') if s_pin else ''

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
                    if ct == 'res':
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
                    elif (
                        str(c.get('kind', '')).upper() == 'ISO_DRIVER'
                        or 'DRV' in str(c.get('lib_ref', '')).upper()
                        or 'DRV' in str(c.get('ref', '')).upper()
                        or 'UCC217' in str(c.get('mpn', '')).upper()
                        or 'ISO58' in str(c.get('mpn', '')).upper()
                    ):
                        drv_comp = c
            queue = nxt
            depth += 1

        if not rg_found:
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
        if not rgs_found:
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
            if vee_pin:
                vee_net = vee_pin.get('net', '')
                gnd2_net = gnd2_pin.get('net', '') if gnd2_pin else ''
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
            if vcc2_pin and vcc2_pin.get('net'):
                sup = vcc2_pin['net']
                if sup in drv_supplies_used:
                    add(
                        '必改',
                        '4.SiC驱动',
                        qsheet,
                        [qref, drv_supplies_used[sup]],
                        [sup],
                        f'驱动供电网络 {sup} 被多个管子复用（{drv_supplies_used[sup]} 与 {qref}）',
                        '桥臂上下管驱动供电必须各自独立隔离，共用供电会导致短路或浮地冲突',
                        '为每个桥臂高边（及建议低边）配置独立隔离驱动电源',
                        '脚本判',
                        'DRV_SHARED_SUPPLY',
                        drv_comp.get('location'),
                    )
                else:
                    drv_supplies_used[sup] = qref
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
                'y_cap_max_total_nf': cfg['y_cap_max_total_nf'],
                'hv_threshold_v': cfg['hv_threshold_v'],
            },
            'references': REFERENCES,
        },
        'summary': summary,
        'findings': findings,
        'hv_nets': hv_net_table,
        'reference_comparisons': ref_comparisons,
        'erc_violations': design_ir.get('erc_violations') or [],
    }
