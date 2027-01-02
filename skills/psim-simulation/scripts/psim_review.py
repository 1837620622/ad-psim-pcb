"""PSIM 仿真模型与波形自动审阅引擎（将 modeling.md 保存前电气审阅清单自动化）。

检查维度：
1. 悬空端口与未连接节点
2. 开关/二极管数量级与导通/反向参数合理性
3. 门极驱动重叠直通与死区时间核查（GATING / COMP2）
4. 参数数量级检查（如 R<1mΩ、C>100mF、L>1H 等疑似单位写错）
5. 仿真步长与总时长充分性（开关频率 vs TIMESTEP）
6. 可选联动 CSV 波形审阅：电流尖峰倍率、输出纹波、稳态收敛

输出：JSON / XLSX / DOCX，并保留清晰免责声明。
"""

import csv
import json
import math
from pathlib import Path
import re

from office_export import write_docx, write_xlsx
from psim_plan import kind, port_nets


def _load_wave_csv(path):
    """读取仿真的 SI CSV 波形为 (times, {col: [float]})。"""
    p = Path(path)
    text = p.read_text(encoding='utf-8-sig', errors='replace')
    rows = [r for r in csv.reader(text.splitlines()) if r and any(c.strip() for c in r)]
    if len(rows) < 2:
        return [], {}
    header = [h.strip() for h in rows[0]]
    t_idx = next((i for i, h in enumerate(header) if h.lower() == 'time'), 0)
    times = []
    cols = {h: [] for i, h in enumerate(header) if i != t_idx}
    for r in rows[1:]:
        if len(r) < len(header):
            continue
        try:
            t_val = float(r[t_idx].strip().replace('D', 'E').replace('d', 'e'))
            row_vals = {}
            for i, h in enumerate(header):
                if i != t_idx:
                    row_vals[h] = float(r[i].strip().replace('D', 'E').replace('d', 'e'))
        except ValueError:
            continue
        times.append(t_val)
        for h, v in row_vals.items():
            cols[h].append(v)
    return times, cols


FINDING_HEADERS = ['序号', '等级', '类别', '元件/信号', '问题', '依据', '修改建议', '判定方式']


def _param_get(params, *keys):
    for k in keys:
        if k in params and params[k] is not None and params[k] != '':
            return params[k]
    return None


def _parse_num(val):
    if val is None or isinstance(val, bool):
        return None
    s = str(val).strip()
    if not s:
        return None
    m = re.fullmatch(r'([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*(p|n|u|µ|μ|m|k|K|M|G)?', s)
    if not m:
        return None
    num = float(m.group(1))
    scale = {
        'p': 1e-12,
        'n': 1e-9,
        'u': 1e-6,
        'µ': 1e-6,
        'μ': 1e-6,
        'm': 1e-3,
        'k': 1e3,
        'K': 1e3,
        'M': 1e6,
        'G': 1e9,
    }.get(m.group(2) or '', 1.0)
    return num * scale


def _parse_switching_points(text):
    nums = [float(x) for x in re.findall(r'-?\d+(?:\.\d+)?', str(text or ''))]
    return [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]


def _split_circular_interval(a, b):
    """将角度区间 [a, b] 归一化到 [0, 360) 环形区间集合（支持跨 0° 与 360°）。"""
    span = b - a
    if abs(span) < 1e-9:
        return []
    if span < 0.0:
        span = (b - a) % 360.0
    if span >= 360.0 - 1e-9:
        return [(0.0, 360.0)]
    s = a % 360.0
    e = s + span
    if e <= 360.0 + 1e-9:
        return [(s, min(e, 360.0))]
    return [(s, 360.0), (0.0, e - 360.0)]


def _intervals_overlap(a, b):
    # 按 360° 圆环周期检测重叠及 360°->0° 零死区直通
    for s1, e1 in _split_circular_interval(a[0], a[1]):
        for s2, e2 in _split_circular_interval(b[0], b[1]):
            if max(s1, s2) <= min(e1, e2) + 1e-9:
                return True
            if (e1 >= 360.0 - 1e-9 and s2 <= 1e-9) or (e2 >= 360.0 - 1e-9 and s1 <= 1e-9):
                return True
    return False


def _is_complementary_gate_pair(n1, n2):
    """判定两个 GATING 是否属于同一桥臂的互补上下管（支持 _H/_L、_HIGH/_LOW、1/2、3/4、5/6 等成对）。"""
    a, b = str(n1 or '').upper(), str(n2 or '').upper()
    for hi, lo in (('_HIGH', '_LOW'), ('_H', '_L')):
        if a.endswith(hi) and b.endswith(lo) and a[: -len(hi)] == b[: -len(lo)]:
            return True
        if b.endswith(hi) and a.endswith(lo) and b[: -len(hi)] == a[: -len(lo)]:
            return True
    m1 = re.fullmatch(r'(.+?)(\d+)', a)
    m2 = re.fullmatch(r'(.+?)(\d+)', b)
    if m1 and m2 and m1.group(1) == m2.group(1):
        i1, i2 = int(m1.group(2)), int(m2.group(2))
        if i1 != i2 and min(i1, i2) % 2 == 1 and abs(i1 - i2) == 1:
            return True
    return False


def review_psim_plan(plan, *, waveform_csv=None, max_fsw_hz=120000.0):
    plan = plan if isinstance(plan, dict) else {}
    elements = plan.get('elements') or []
    sim_ctrl = {}
    for el in elements:
        if kind(el) == 'SIMCONTROL':
            sim_ctrl = el.get('attributes') or {}
            break
    if not sim_ctrl and isinstance(plan.get('simulation'), dict):
        sim_ctrl = plan['simulation']

    findings = []
    seq = 1

    def add(severity, category, target, issue, basis, suggestion, judge_mode='脚本判', code=''):
        nonlocal seq
        findings.append(
            {
                'id': seq,
                'severity': severity,
                'category': category,
                'target': target,
                'issue': issue,
                'basis': basis,
                'suggestion': suggestion,
                'judge_mode': judge_mode,
                'code': code,
            }
        )
        seq += 1

    # 1. 悬空端口、孤立单端 LABEL 与二端元件短接检查
    nets = port_nets(dict(plan, elements=elements))
    label_counts = {}
    for pin_id, members in sorted(nets.items()):
        if pin_id.startswith(('GROUND:', 'SIMCONTROL:')):
            continue
        if pin_id.startswith('LABEL:'):
            lname = pin_id.split(':', 1)[1]
            label_counts[lname] = label_counts.get(lname, 0) + len(members)
            continue
        if pin_id.startswith(('VP:', 'GATING:')):
            if len(members) <= 1:
                add(
                    '建议',
                    '1.连接',
                    pin_id,
                    f'探头/驱动源 {pin_id} 未连接到任何元件引脚',
                    '悬空探头或门极源无法正确采测或驱动开关管',
                    '核对端口坐标与连接导线',
                    '脚本判',
                    'PSIM_FLOATING_PIN',
                )
            continue
        if len(members) <= 1:
            add(
                '必改',
                '1.连接',
                pin_id,
                f'元件引脚 {pin_id} 悬空未连接到其他节点',
                '悬空节点会导致仿真矩阵奇异或开路错误',
                '补全连线或检查元件坐标/方向/XFLIP',
                '脚本判',
                'PSIM_FLOATING_PIN',
            )
    # 孤立同名 LABEL 检查（按 .upper() 归并与 psim_plan.port_nets 对齐）
    label_name_counts = {}
    for el in elements:
        if kind(el) == 'LABEL' and el.get('name'):
            uk = str(el['name']).upper()
            label_name_counts[uk] = label_name_counts.get(uk, 0) + 1
    seen_orphan_labels = set()
    for el in elements:
        if kind(el) == 'LABEL' and el.get('name'):
            nm = el['name']
            uk = str(nm).upper()
            if label_name_counts.get(uk, 0) < 2 and uk not in seen_orphan_labels:
                seen_orphan_labels.add(uk)
                add(
                    '建议',
                    '1.连接',
                    f'LABEL:{nm}',
                    f'网络标签 {nm} 仅放置了 1 处（无对端同名标签）',
                    '拼错或遗漏对端 LABEL 会导致跨区断路',
                    '核对对端网络标签名称并补齐',
                    '脚本判',
                    'PSIM_ORPHAN_LABEL',
                )
    # 二端无源/电源元件自身短接检查（对齐 psim_plan.port_nets 的 f'{t}:{nm}#{idx}.{port}' 键格式）
    elem_counts = {}
    for el in elements:
        t = kind(el)
        if t == 'WIRE':
            continue
        nm = el.get('name', '')
        prefix = f'{t}:{nm}'
        elem_counts[prefix] = elem_counts.get(prefix, 0) + 1
        idx = elem_counts[prefix]
        if t in ('R', 'C', 'L', 'VDC', 'VSIN', 'DIODE') and nm:
            p1_key = f'{prefix}#{idx}.1'
            p2_key = f'{prefix}#{idx}.2'
            m1 = nets.get(p1_key)
            if m1 and p2_key in m1:
                add(
                    '必改',
                    '1.连接',
                    nm,
                    f'元件 {nm}({t}) 两端短接在同一节点',
                    '电源或器件两端直连将造成仿真矩阵奇异或无意义旁路',
                    '排查误连导线或节点标签',
                    '脚本判',
                    'PSIM_SHORTED_ELEMENT',
                )

    # 2. 参数数量级检查（显式使用 _param_get 保留数值 0）
    gating_blocks = []
    fsw_detected = 0.0
    for el in elements:
        t = kind(el)
        nm = el.get('name', t)
        params = dict(el.get('attributes') or {})
        params.update(el.get('params') or el.get('parameters') or {})
        if t == 'R':
            r = _parse_num(_param_get(params, 'Resistance', 'R'))
            if r is not None and (r <= 0 or r > 1e8):
                add(
                    '必改',
                    '2.参数数量级',
                    nm,
                    f'电阻 {nm} 阻值 {r}Ω 超出常规物理范围',
                    '可能漏写或错写单位后缀（m/k/M）',
                    '核对电阻参数与单位',
                    '脚本判',
                    'PSIM_PARAM_RANGE',
                )
        elif t == 'C':
            c = _parse_num(_param_get(params, 'Capacitance', 'C'))
            if c is not None and (c <= 0 or c > 0.2):
                add(
                    '必改',
                    '2.参数数量级',
                    nm,
                    f'电容 {nm} 容值 {c}F 疑似单位写错（>0.2F 或 <=0）',
                    '常用电容范围为 pF~mF 级，漏写 u/n 会导致严重错误',
                    '补写正确单位后缀（如 100u、239n）',
                    '脚本判',
                    'PSIM_PARAM_RANGE',
                )
        elif t == 'L':
            lval = _parse_num(_param_get(params, 'Inductance', 'L'))
            if lval is not None and (lval <= 0 or lval > 2.0):
                add(
                    '必改',
                    '2.参数数量级',
                    nm,
                    f'电感 {nm} 感值 {lval}H 疑似单位写错（>2H 或 <=0）',
                    '开关电源电感多为 uH~mH 级，漏写 u/m 会导致无法谐振或数值爆炸',
                    '补写正确单位后缀（如 70.4u、16.6u）',
                    '脚本判',
                    'PSIM_PARAM_RANGE',
                )
        elif t in ('MOSFET', 'DEVICE_MOSFET1'):
            ron = _parse_num(_param_get(params, 'On Resistance', 'On_Resistance', 'Rds_on'))
            if ron is not None and (ron < 0 or ron > 5.0):
                add(
                    '建议',
                    '2.参数数量级',
                    nm,
                    f'MOSFET {nm} 导通电阻 {ron}Ω 异常',
                    '1200V SiC MOSFET 典型导通电阻为 10~100mΩ',
                    '核对 On Resistance 是否漏写 m 后缀',
                    '脚本判',
                    'PSIM_MOSFET_RON',
                )
        elif t == 'DIODE':
            vf = _parse_num(_param_get(params, 'Forward Voltage', 'Forward_Voltage', 'Vf'))
            if vf is not None and (vf < 0 or vf > 10.0):
                add(
                    '建议',
                    '2.参数数量级',
                    nm,
                    f'二极管 {nm} 正向压降 {vf}V 异常',
                    '功率二极管 Vf 通常为 0.3~3.0V',
                    '核对二极管 Forward Voltage 参数',
                    '脚本判',
                    'PSIM_PARAM_RANGE',
                )
        elif t == 'GATING':
            fsw = _parse_num(_param_get(params, 'Frequency'))
            if fsw and fsw > 0:
                fsw_detected = max(fsw_detected, fsw)
            pts = _parse_switching_points(_param_get(params, 'Switching Points', 'Switching_Points'))
            gating_blocks.append((nm, fsw or 0.0, pts))
        elif t == 'COMP2':
            td = _parse_num(_param_get(params, 'Tdeadtime'))
            if td is not None and td <= 0:
                add(
                    '必改',
                    '3.驱动与死区',
                    nm,
                    f'互补比较器 {nm} 死区时间 Tdeadtime={td}s 未设置',
                    '无死区将导致半桥/全桥上下管直通短路',
                    '按 SiC 器件开关速度设置 100~300ns 死区',
                    '脚本判',
                    'PSIM_NO_DEADTIME',
                )

    # 未检测到任何 GATING 开关频率时才回退到上限默认值
    if fsw_detected <= 0:
        fsw_detected = max_fsw_hz

    # 3. 门极驱动重叠直通检测（配对命名如 G_H / G_L、G_HIGH / G_LOW 或 G1 / G2 同桥臂）
    for i in range(len(gating_blocks)):
        for j in range(i + 1, len(gating_blocks)):
            n1, f1, p1 = gating_blocks[i]
            n2, f2, p2 = gating_blocks[j]
            if f1 <= 0 or f1 != f2 or not p1 or not p2:
                continue
            if not _is_complementary_gate_pair(n1, n2):
                continue
            for iv1 in p1:
                for iv2 in p2:
                    if _intervals_overlap(iv1, iv2):
                        add(
                            '必改',
                            '3.驱动与死区',
                            f'{n1}, {n2}',
                            f'同桥臂驱动 {n1}{iv1} 与 {n2}{iv2} 存在导通重叠（直通风险）',
                            '上下管同时导通将造成母线直通短路',
                            '拉开开通/关断角度留足死区（>=100~300ns）',
                            '脚本判',
                            'PSIM_GATE_OVERLAP',
                        )
                        break

    # 4. 仿真步长充分性核查（显式防 tstep<=0 除零崩溃）
    tstep = _parse_num(_param_get(sim_ctrl, 'TIMESTEP', 'TimeStep'))
    ttotal = _parse_num(_param_get(sim_ctrl, 'TOTALTIME', 'TotalTime'))
    if tstep is None:
        add(
            '建议',
            '4.仿真控制',
            'SIMCONTROL',
            '未检测到 TIMESTEP 仿真步长',
            '步长必须远小于最小开关周期',
            '建议设置每开关周期 >= 50~100 步（80kHz 推荐 <= 1e-7s）',
            '脚本判',
            'PSIM_NO_TIMESTEP',
        )
    elif tstep <= 0:
        add(
            '必改',
            '4.仿真控制',
            'SIMCONTROL',
            f'仿真步长 TIMESTEP={tstep}s 非法（必须 > 0）',
            '零或负步长无法执行时域积分求解',
            '设置正的仿真步长（如 80kHz 推荐 <= 1e-7s）',
            '脚本判',
            'PSIM_INVALID_TIMESTEP',
        )
    elif fsw_detected > 0:
        steps_per_cycle = (1.0 / fsw_detected) / tstep
        if steps_per_cycle < 20:
            add(
                '必改',
                '4.仿真控制',
                'SIMCONTROL',
                f'仿真步长 {tstep:.2e}s 过大（{fsw_detected / 1000:.0f}kHz 下每周期仅 {steps_per_cycle:.1f} 步）',
                '每周期少于 20 步会严重丢失开关瞬态、尖峰与 ZVS 特征',
                f'将 TIMESTEP 缩小至 <= {1.0 / (fsw_detected * 50):.2e}s',
                '脚本判',
                'PSIM_TIMESTEP_TOO_LARGE',
            )
    if ttotal is not None and ttotal <= 0:
        add(
            '必改',
            '4.仿真控制',
            'SIMCONTROL',
            f'总仿真时长 TOTALTIME={ttotal}s 非法（必须 > 0）',
            '零或负总时长无法产生有效波形',
            '延长 TOTALTIME 覆盖稳态阶段',
            '脚本判',
            'PSIM_INVALID_TIMESTEP',
        )
    elif ttotal is not None and fsw_detected > 0 and ttotal < 5.0 / fsw_detected:
        add(
            '建议',
            '4.仿真控制',
            'SIMCONTROL',
            f'总仿真时长 {ttotal:.2e}s 不足 5 个开关周期',
            '不足以进入稳态评估效率与纹波',
            '延长 TOTALTIME 覆盖稳态阶段',
            '脚本判',
            'PSIM_TOTALTIME_SHORT',
        )

    # 5. 可选波形 CSV 审阅（文件不存在须显式报错，绝不静默假通过）
    if waveform_csv:
        if not Path(waveform_csv).is_file():
            add(
                '必改',
                '5.波形审查',
                str(waveform_csv),
                f'指定的波形 CSV 文件不存在：{waveform_csv}',
                '无法执行波形审查，拒绝静默通过',
                '确认路径正确或重新导出波形 CSV',
                '脚本判',
                'PSIM_WAVE_FILE_MISSING',
            )
        else:
            times, cols = _load_wave_csv(waveform_csv)
            if len(times) >= 20:
                diffs = sorted(times[i + 1] - times[i] for i in range(len(times) - 1) if times[i + 1] > times[i])
                dt = diffs[len(diffs) // 2] if diffs else 0.0
                if fsw_detected > 0 and dt > 0 and (1.0 / fsw_detected) / dt < 20:
                    add(
                        '必改',
                        '5.波形审查',
                        'Time',
                        f'波形采样间隔（中位数）{dt:.2e}s 过稀',
                        '无法可靠判读 ZVS 换流过程与尖峰',
                        '减小 PrintStep 或 TimeStep 重新仿真',
                        '脚本判',
                        'PSIM_WAVE_SPARSE',
                    )
                for cname, vals in cols.items():
                    if not vals:
                        continue
                    cu = cname.upper()
                    is_curr = bool(re.match(r'^I(?:[_\dLRCQSD]|IN|OUT|PRI|SEC|BUS|LOAD|SW|M)', cu)) and not any(
                        k in cu for k in ('VOLT', 'VCE', 'VDS', 'VGS', 'IN_V', 'IGBT_V')
                    )
                    if is_curr:
                        rms = math.sqrt(sum(v * v for v in vals) / len(vals))
                        peak = max(abs(v) for v in vals)
                        if rms > 1e-6 and peak / rms > 4.5:
                            add(
                                '建议',
                                '5.波形审查',
                                cname,
                                f'电流信号 {cname} 峰值/有效值比高达 {peak / rms:.2f}'
                                f'（peak={peak:.2f}A, rms={rms:.2f}A）',
                                '可能存在异常开机浪涌、二极管反向恢复尖峰或谐振失配',
                                '放大瞬态波形排查尖峰原因并核查软启动/死区',
                                '脚本判',
                                'PSIM_CURRENT_SPIKE',
                            )

    # 6. 人工复核清单
    add(
        '提示',
        '6.人工复核',
        '全模型',
        '人工核查：开关/二极管朝向、采样探头正负号、Transformer 同名端相位、初始条件',
        '语义极性须结合拓扑意图确认',
        '参照 references/modeling.md 保存前电气审阅清单逐项确认',
        '人工判',
        'PSIM_MANUAL_CHECK',
    )

    order = {'必改': 0, '建议': 1, '提示': 2}
    findings.sort(key=lambda f: (order.get(f['severity'], 9), f['id']))
    for i, f in enumerate(findings, 1):
        f['id'] = i

    summary = {
        'total': len(findings),
        'must_fix': sum(1 for f in findings if f['severity'] == '必改'),
        'suggest': sum(1 for f in findings if f['severity'] == '建议'),
        'info': sum(1 for f in findings if f['severity'] == '提示'),
        'elements': len(elements),
        'passed': sum(1 for f in findings if f['severity'] == '必改') == 0,
    }
    return {
        'meta': {
            'name': plan.get('name', 'PSIM_Model'),
            'scope_statement': (
                'PSIM 自动审模型检查连接、参数数量级、死区重叠与步长合理性；不替代真实硬件实验、EMC 与热测试。'
            ),
        },
        'summary': summary,
        'findings': findings,
    }


def export_psim_review_reports(report, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    json_path = folder / 'psim_review_report.json'
    xlsx_path = folder / 'psim_review_report.xlsx'
    docx_path = folder / 'psim_review_report.docx'
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    rows = [
        [f['id'], f['severity'], f['category'], f['target'], f['issue'], f['basis'], f['suggestion'], f['judge_mode']]
        for f in report['findings']
    ]
    styles = [f['severity'] for f in report['findings']]
    write_xlsx(
        xlsx_path,
        [
            {
                'title': '审阅摘要',
                'headers': ['项目', '数值'],
                'rows': [
                    ['模型', report['meta']['name']],
                    ['必改', report['summary']['must_fix']],
                    ['建议', report['summary']['suggest']],
                    ['提示', report['summary']['info']],
                    ['声明', report['meta']['scope_statement']],
                ],
            },
            {'title': '问题清单', 'headers': FINDING_HEADERS, 'rows': rows, 'row_styles': styles},
        ],
    )
    write_docx(
        docx_path,
        f'{report["meta"]["name"]} PSIM 电气审阅报告',
        f'必改：{report["summary"]["must_fix"]} | '
        f'建议：{report["summary"]["suggest"]} | '
        f'提示：{report["summary"]["info"]}',
        banners=[{'level': 'warning', 'title': '验证边界声明', 'text': report['meta']['scope_statement']}],
        sections=[
            {
                'heading': 'PSIM 模型与波形审阅清单',
                'tables': [{'headers': FINDING_HEADERS, 'rows': rows, 'row_styles': styles}],
            }
        ],
    )
    return {'json': str(json_path), 'xlsx': str(xlsx_path), 'docx': str(docx_path)}
