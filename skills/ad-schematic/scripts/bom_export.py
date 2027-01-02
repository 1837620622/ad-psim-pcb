"""BOM 检查与归并导出：输出客户可交付的 Excel BOM（.xlsx）。

只依赖 Python 3.10+ 标准库（借助 office_export.write_xlsx）。
"""

from collections import defaultdict
from pathlib import Path

from office_export import write_xlsx


def collect_parts_from_plan(plan):
    """提取单页或多页计划中的全部器件（带 sheet 名）。"""
    items = []
    if plan.get('sheets'):
        for sheet in plan['sheets']:
            sname = sheet.get('name', 'Sheet')
            for part in sheet.get('parts', []):
                items.append(dict(part, sheet=sname))
    else:
        sname = plan.get('name', 'Schematic')
        for part in plan.get('parts', []):
            items.append(dict(part, sheet=sname))
    return items


def _is_dnp(part):
    value = part.get('dnp')
    if isinstance(value, bool):
        return value
    if str(value or '').strip().lower() in ('1', 'true', 'yes', 'y', 'dnp', 'dni'):
        return True
    params = part.get('params') or {}
    for k, v in params.items():
        ku = str(k).strip().upper()
        vu = str(v or '').strip().lower()
        if ku in ('DNP', 'DNI') and vu in ('1', 'true', 'yes', 'y', 'dnp', 'dni'):
            return True
        if ku in ('FITTED', 'POPULATE') and vu in ('0', 'false', 'no', 'n', 'not fitted'):
            return True
    return False


def check_bom_completeness(parts):
    """检查每个器件的必填 BOM 字段（footprint、mpn、manufacturer、voltage_rating、current/power_rating）与重复位号。

    `dnp: true` 的器件不要求必填字段，也不计入 BOM 汇总数量。
    """
    errors = []
    refs = defaultdict(list)
    for part in parts:
        ref = str(part.get('ref', '') or '').strip()
        if not ref:
            errors.append(
                {
                    'severity': 'error',
                    'code': 'BOM_REF_MISSING',
                    'ref': '?',
                    'sheet': part.get('sheet', ''),
                    'missing': ['Ref/位号'],
                    'message': '存在缺少位号的器件记录',
                    'hint': '为每个器件补齐唯一位号后再导出 BOM。',
                }
            )
            continue
        refs[ref.upper()].append(part.get('sheet', ''))
        if _is_dnp(part):
            continue
        missing = []
        for field, label in (
            ('footprint', 'Footprint/封装'),
            ('mpn', 'MPN/料号'),
            ('manufacturer', 'Manufacturer/厂家'),
            ('voltage_rating', 'VoltageRating/耐压'),
        ):
            if not str(part.get(field) or '').strip():
                missing.append(label)
        has_curr = bool(str(part.get('current_rating') or '').strip())
        has_pwr = bool(str(part.get('power_rating') or '').strip())
        if not (has_curr or has_pwr):
            missing.append('CurrentRating或PowerRating/电流或功率')
        if missing:
            errors.append(
                {
                    'severity': 'error',
                    'code': 'BOM_FIELD_MISSING',
                    'ref': ref or '?',
                    'sheet': part.get('sheet', ''),
                    'missing': missing,
                    'message': f'{ref or "?"} 缺少必填 BOM 字段：{"、".join(missing)}',
                    'hint': (
                        '在计划中补齐 footprint、mpn、manufacturer、voltage_rating '
                        '以及 current_rating 或 power_rating。'
                    ),
                }
            )
    for ref, sheets in sorted(refs.items()):
        if not ref or len(sheets) < 2:
            continue
        where = sorted({s for s in sheets if s})
        errors.append(
            {
                'severity': 'error',
                'code': 'BOM_DUPLICATE_REF',
                'ref': ref,
                'sheets': where,
                'count': len(sheets),
                'missing': [],
                'message': f'位号 {ref} 重复出现 {len(sheets)} 次' + (f'（页：{"、".join(where)}）' if where else ''),
                'hint': '位号必须全工程唯一；删除重复器件或重新编号后再导出 BOM。',
            }
        )
    return errors


def export_bom_xlsx(parts, path):
    """按 (value, footprint, mpn, manufacturer, voltage_rating, current_rating, power_rating, description)
    归并器件并写出客户版 BOM .xlsx。`dnp: true` 的器件只进明细页（DNP 列标 yes），不计入汇总数量。
    """
    active = [part for part in parts if not _is_dnp(part)]
    groups = defaultdict(list)
    for part in active:
        key = (
            str(part.get('value', '')),
            str(part.get('footprint', '')),
            str(part.get('mpn', '')),
            str(part.get('manufacturer', '')),
            str(part.get('voltage_rating', '')),
            str(part.get('current_rating', '')),
            str(part.get('power_rating', '')),
            str(part.get('description', '')),
        )
        groups[key].append(part)

    summary_rows = []
    for idx, (key, members) in enumerate(sorted(groups.items(), key=lambda kv: str(kv[1][0].get('ref') or '')), 1):
        refs = ', '.join(sorted(str(m.get('ref') or '') for m in members))
        val, fp, mpn, mfg, vr, cr, pr, desc = key
        sheets = ', '.join(sorted({str(m.get('sheet') or '') for m in members if m.get('sheet')}))
        summary_rows.append([idx, refs, len(members), val, fp, mpn, mfg, vr, cr, pr, desc, sheets])

    detail_rows = []
    for idx, part in enumerate(sorted(parts, key=lambda p: (str(p.get('sheet') or ''), str(p.get('ref') or ''))), 1):
        detail_rows.append(
            [
                idx,
                part.get('sheet', ''),
                part.get('ref', ''),
                part.get('kind', ''),
                part.get('value', ''),
                part.get('footprint', ''),
                part.get('mpn', ''),
                part.get('manufacturer', ''),
                part.get('voltage_rating', ''),
                part.get('current_rating', ''),
                part.get('power_rating', ''),
                part.get('domain', ''),
                part.get('isolation_zone', ''),
                'yes' if _is_dnp(part) else '',
            ]
        )

    out = write_xlsx(
        Path(path),
        [
            {
                'title': 'BOM汇总',
                'headers': [
                    '序号',
                    '位号',
                    '数量',
                    '参数值',
                    '封装',
                    'MPN料号',
                    '厂家',
                    '耐压',
                    '电流',
                    '功率',
                    '描述',
                    '所在页',
                ],
                'rows': summary_rows,
            },
            {
                'title': '器件明细',
                'headers': [
                    '序号',
                    '图纸页',
                    '位号',
                    '类型',
                    '参数值',
                    '封装',
                    'MPN料号',
                    '厂家',
                    '耐压',
                    '电流',
                    '功率',
                    '电压域',
                    '隔离域',
                    'DNP',
                ],
                'rows': detail_rows,
            },
        ],
    )
    return {
        'bom_xlsx': str(out),
        'unique_lines': len(summary_rows),
        'total_parts': len(parts),
        'active_parts': len(active),
        'dnp_parts': len(parts) - len(active),
    }
