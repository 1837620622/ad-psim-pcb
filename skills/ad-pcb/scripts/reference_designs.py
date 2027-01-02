"""TI 与 Wolfspeed 官方公开参考设计要点与子电路差异对比。

只收录公开参考设计的拓扑特性与官方 URL，不包含厂商 PDF/原理图副本。
三项技能各带一份相同的副本。只依赖 Python 3.10+ 标准库。
"""

REFERENCES = {
    'TI-PMP22650': {
        'vendor': 'Texas Instruments',
        'title': '6.6kW Bidirectional Totem-Pole PFC + Full-Bridge CLLC OBC Reference Design',
        'url': 'https://www.ti.com/tool/PMP22650',
        'power_kw': 6.6,
        'topology': 'totem_pfc + cllc',
        'highlights': [
            '高频臂采用 SiC MOSFET（TO-247-4 开尔文源），工频臂采用低导通损耗 Si MOSFET/SiC',
            'CLLC 谐振频率典型 100~300kHz，宽输出电压采用变频 + 调母线/移相',
            '隔离驱动使用 ISO5852S/UCC21750 等带 DESAT 与米勒钳位驱动器，双极性供电（+15V/-4V）',
            '输入输出配备保险丝、MOV、预充电阻继电器与霍尔/隔离电流采样',
        ],
    },
    'TI-TIDM-02002': {
        'vendor': 'Texas Instruments',
        'title': 'Bidirectional CLLLC Resonant Dual Active Bridge (DAB) Reference Design for HEV/EV',
        'url': 'https://www.ti.com/tool/TIDM-02002',
        'power_kw': 6.6,
        'topology': 'full_bridge_cllc',
        'highlights': [
            '对称原副边谐振腔（Lr1/Cr1 与 Lr2/Cr2）实现双向能量传输',
            'C2000 MCU（TMS320F280049）配合同步整流和硬件比较器 CMPSS 直封 PWM',
            '母线与输出端配置高压分压采样（多颗串联电阻）+ RC 滤波 + 二极管钳位',
        ],
    },
    'TI-TIDA-01604': {
        'vendor': 'Texas Instruments',
        'title': '6.6kW Totem-Pole Bridgeless PFC Reference Design',
        'url': 'https://www.ti.com/tool/TIDA-01604',
        'power_kw': 6.6,
        'topology': 'totem_pfc',
        'highlights': [
            '图腾柱无桥 PFC 取消工频整流桥，满载效率 >98.5%',
            '采用隔离霍尔电流传感器进行输入电感电流逐周期采样与过流保护',
            '继电器旁路预充电阻以抑制上电母线浪涌电流',
        ],
    },
    'WOLFSPEED-CRD-06600FF10N': {
        'vendor': 'Wolfspeed',
        'title': '6.6kW Bi-Directional EV On-Board Charger Reference Design (SiC)',
        'url': 'https://www.wolfspeed.com/products/power/reference-designs/',
        'power_kw': 6.6,
        'topology': 'totem_pfc + cllc',
        'highlights': [
            '1200V/900V SiC MOSFET（TO-247-4 封装）强制开尔文源独立接驱动地',
            '推荐 +15V/-4V 负压关断、米勒钳位与硬件退饱和保护（DESAT）',
            '原副边上下管各自独立隔离辅助供电，减少共模耦合与桥臂直通风险',
        ],
    },
}


def _detect_subcircuits(components):
    """按位号、值、描述识别图纸中存在的功能子电路。"""
    text_all = ' '.join(
        f'{c.get("ref", "")} {c.get("value", "")} {c.get("lib_ref", "")} '
        f'{(c.get("params") or {}).get("MPN", "")} {c.get("sheet", "")}'
        for c in components
    ).upper()
    detected = set()
    if any(k in text_all for k in ('PFC', 'TOTEM', 'L_PFC')):
        detected.add('totem_pfc')
    if any(k in text_all for k in ('CLLC', 'LLC', 'L_R1', 'C_R1', 'T1')):
        detected.add('full_bridge_cllc')
    if any(k in text_all for k in ('DRV', 'UCC217', 'ISO58', 'SI827', '1ED', 'DRIVER')):
        detected.add('sic_iso_driver')
    if any(k in text_all for k in ('HALL', 'ACS', 'AMC', 'SENSE', 'SENS', 'ADC')):
        detected.add('voltage_current_sensing')
    if any(k in text_all for k in ('FLYBACK', 'AUX', 'PSU', '15V', 'VEE')):
        detected.add('aux_flyback')
    if any(k in text_all for k in ('RELAY', 'PRECHG', 'PRECHARGE', 'CONTACTOR', 'K_PRE', 'K_OUT')):
        detected.add('precharge_relay')
    if any(k in text_all for k in ('MCU', 'STM32', 'F280', 'DSP', 'CAN', 'TJA10', 'SN65HVD')):
        detected.add('mcu_can')
    return sorted(detected)


def compare_subcircuits(components, findings=()):
    """对比被审设计与 TI / Wolfspeed 官方参考设计，返回差异与工程理由清单。"""
    detected = _detect_subcircuits(components)
    finding_codes = {f.get('code', '') for f in findings}
    mosfets = [c for c in components if c.get('role') == 'mosfet' or str(c.get('ref', '')).upper().startswith('Q')]
    four_pin = [c for c in mosfets if len(c.get('pins', [])) >= 4]
    has_fuse = any(str(c.get('ref', '')).upper().startswith('F') for c in components)
    has_mov = any(
        'MOV' in str(c.get('value', '')).upper() or str(c.get('ref', '')).upper().startswith('RV') for c in components
    )
    has_relay = any(str(c.get('ref', '')).upper().startswith(('K', 'RL')) for c in components)
    has_hall = any(
        'HALL' in f'{c.get("lib_ref", "")} {c.get("value", "")}'.upper()
        or str((c.get('params') or {}).get('MPN', '')).upper().startswith(('ACS', 'TMCS', 'LEM', 'CH70'))
        for c in components
    )

    comparisons = []

    def add(sub, feature, target, ref_desc, ref_id, status, reason, note=''):
        url = REFERENCES[ref_id]['url']
        comparisons.append(
            {
                'subcircuit': sub,
                'feature': feature,
                'target_design': target,
                'reference_design': ref_desc,
                'reference_id': f'{ref_id} ({url})',
                'status': status,
                'possible_reason': reason,
                'engineering_note': note,
            }
        )

    if 'totem_pfc' in detected or mosfets:
        add(
            '图腾柱 PFC',
            '功率管封装与开尔文源',
            f'共识别 {len(mosfets)} 颗 MOSFET，其中 {len(four_pin)} 颗为 4 脚器件',
            'TI PMP22650 / Wolfspeed CRD-06600FF10N 高频臂均采用 4 脚开尔文源 SiC MOSFET（TO-247-4）',
            'WOLFSPEED-CRD-06600FF10N',
            '一致' if four_pin and len(four_pin) == len(mosfets) else '有差异',
            '3 脚封装寄生源极电感会引起负反馈减缓开关速度并增加开关损耗，仅适合低频工频臂或降成本场景',
            '高频硬开关或 SiC 谐振臂建议优先 4 脚开尔文源封装',
        )
        add(
            '图腾柱 PFC / 保护',
            '输入浪涌与预充电路',
            f'保险丝:{"有" if has_fuse else "缺"} / '
            f'MOV:{"有" if has_mov else "缺"} / '
            f'预充继电器:{"有" if has_relay else "缺"}',
            'TI TIDA-01604 配备输入慢断保险丝、MOV 压敏及预充电阻+旁路继电器',
            'TI-TIDA-01604',
            '一致' if (has_fuse and has_mov and has_relay) else '有差异',
            '若输入依赖上游整机配电箱提供预充或浪涌保护，模块内部可简化，但需在规格书中写清接口责任',
            '独立模块级设计必须完整配置 F/MOV/预充继电器',
        )
    if 'sic_iso_driver' in detected or mosfets:
        neg_bad = 'DRV_NO_NEGATIVE_BIAS' in finding_codes
        clamp_bad = 'DRV_NO_MILLER_CLAMP' in finding_codes
        desat_bad = 'DRV_NO_DESAT' in finding_codes
        add(
            'SiC 隔离驱动',
            '负压关断 / 米勒钳位 / DESAT 退饱和',
            f'负压问题:{"存在" if neg_bad else "未检出"}；'
            f'钳位缺失:{"存在" if clamp_bad else "未检出"}；'
            f'DESAT缺失:{"存在" if desat_bad else "未检出"}',
            'TI PMP22650 / Wolfspeed CRD-06600FF10N 推荐 +15V/-4V 关断、有源米勒钳位与硬件 DESAT 保护',
            'TI-PMP22650',
            '有差异' if (neg_bad or clamp_bad or desat_bad) else '一致',
            '高 dv/dt SiC 桥臂在 0V 关断时易因米勒电容触发误导通直通；'
            '低功率验证板有时省略 DESAT，但充电模块量产不可省略',
            '请对照驱动芯片手册核查 UVLO 与 DESAT 消隐时间',
        )
    if 'full_bridge_cllc' in detected:
        add(
            '全桥 CLLC',
            '开关频率与谐振腔对称性',
            '参考 7kW 规格为 80kHz 谐振变频（200~750V 宽范围输出，实际工程按 params.json 参数核对）',
            'TI TIDM-02002 采用 100~300kHz+ 高频化磁集成设计（6.6kW OBC）',
            'TI-TIDM-02002',
            '有差异',
            '7kW 充电模块选 80kHz 谐振可在开关损耗、EMI 与磁件成本间折中，且便于满足普通利兹线与常规磁芯供货',
            '200~750V 宽范围需校核轻载高频上限与低频满载感性区边界（ZVS 条件）',
        )
    if 'voltage_current_sensing' in detected or has_hall:
        add(
            '电压/电流采样',
            '隔离电流采样方式',
            f'霍尔隔离传感器:{"已识别" if has_hall else "未识别"}',
            'TI TIDA-01604 采用隔离霍尔进行电感电流逐周期测量',
            'TI-TIDA-01604',
            '一致' if has_hall else '待确认',
            '也可采用分流器+隔离运放（如 AMC1301/1302）提高低温漂精度，但需评估分流功耗',
            '霍尔器件需核查参考电压 VREF 偏置与共模抗扰度',
        )
    return comparisons
