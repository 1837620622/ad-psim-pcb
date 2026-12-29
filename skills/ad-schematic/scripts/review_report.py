"""审图报告输出与 SchDoc 副本 Note 批注工具。

输出：
- review_report.json
- review_report.xlsx（含：审图摘要、问题清单 9 列、高压网络 Net Class、TI/Wolfspeed 参考对比）
- review_report.docx（含红色警示边界声明、问题表、高压网络建议、参考设计对比）
- pcb_hv_guide.md（给 PCB 工程师的高压网络说明）
- 可选：在 SchDoc 副本上插入原生 Note（RECORD=209）标出问题位置，绝不修改原文件。
"""

import json
from pathlib import Path

from office_export import write_docx, write_xlsx
from schdoc import Sheet, read as read_schdoc, write_compound, encode

FINDING_HEADERS = ['序号', '等级', '页', '位号', '网络', '问题', '依据', '修改建议', '判定方式']


def export_review_reports(report, folder):
    """写出全部审图报告文件。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    meta = report['meta']
    summary = report['summary']

    json_path = folder / 'review_report.json'
    xlsx_path = folder / 'review_report.xlsx'
    docx_path = folder / 'review_report.docx'
    guide_path = folder / 'pcb_hv_guide.md'

    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    finding_rows = [
        [
            f['id'],
            f['severity'],
            f['sheet'],
            f['refs'],
            f['nets'],
            f['issue'],
            f['basis'],
            f['suggestion'],
            f['judge_mode'],
        ]
        for f in report['findings']
    ]
    finding_styles = [f['severity'] for f in report['findings']]

    hv_headers = ['网络名', '电压域', '标称/峰值电压', '隔离域', '建议 Net Class', '爬电与电气间隙说明']
    hv_rows = report.get('hv_nets') or []

    ref_headers = ['子电路', '对比项', '当前设计', '官方参考设计', '出处链接', '结论', '可能理由', '工程备注']
    ref_rows = [
        [
            c['subcircuit'],
            c['feature'],
            c['target_design'],
            c['reference_design'],
            c['reference_id'],
            c['status'],
            c['possible_reason'],
            c['engineering_note'],
        ]
        for c in (report.get('reference_comparisons') or [])
    ]

    summary_rows = [
        ['工程名称', meta.get('project_name', '')],
        ['输入来源', meta.get('source', '')],
        [
            '图纸页数 / 器件数 / 网络数',
            f'{summary["sheet_count"]} / {summary["component_count"]} / {summary["net_count"]}',
        ],
        ['必改问题数', summary['must_fix']],
        ['建议问题数', summary['suggest']],
        ['提示/人工核查项', summary['info']],
        ['脚本判 / 人工判', f'{summary["script_judged"]} / {summary["manual_judged"]}'],
        [
            'Y 电容总容量',
            f'{summary["y_cap_total_nf"]} nF (上限 {meta["config_used"]["y_cap_max_total_nf"]} nF；'
            f'{(meta["config_used"].get("y_cap_calc") or {}).get("formula", "")})',
        ],
        ['降额系数配置', json.dumps(meta['config_used']['derating'], ensure_ascii=False)],
        ['审查边界声明', meta['scope_statement']],
        ['未审项目', '；'.join(meta['not_reviewed'])],
    ]

    write_xlsx(
        xlsx_path,
        [
            {'title': '审查边界与摘要', 'headers': ['项目', '说明'], 'rows': summary_rows},
            {
                'title': '审图问题清单',
                'headers': FINDING_HEADERS,
                'rows': finding_rows,
                'row_styles': finding_styles,
            },
            {'title': '高压网络NetClass', 'headers': hv_headers, 'rows': hv_rows},
            {'title': '参考设计对比', 'headers': ref_headers, 'rows': ref_rows},
        ],
    )

    write_docx(
        docx_path,
        f'{meta.get("project_name", "原理图")} 电气审图报告',
        f'来源：{meta.get("source", "")} | 必改：{summary["must_fix"]} | '
        f'建议：{summary["suggest"]} | 提示：{summary["info"]}',
        banners=[
            {
                'level': 'danger',
                'title': '重要红线声明（审到哪一步 / 不能直接制板）',
                'text': meta['scope_statement'],
            },
            {
                'level': 'warning',
                'title': '本次未审项目清单',
                'text': '\n'.join(f'- {item}' for item in meta['not_reviewed']),
            },
        ],
        sections=[
            {
                'heading': '一、审图问题清单（脚本判 + 人工判）',
                'tables': [{'headers': FINDING_HEADERS, 'rows': finding_rows, 'row_styles': finding_styles}],
            },
            {
                'heading': '二、给 PCB 工程师的高压网络与 Net Class 建议',
                'paragraphs': [
                    '注意：具体爬电距离与电气间隙须由 PCB 工程师根据适用安规标准、'
                    '污染等级、海拔与 PCB 材料 CTI 组别最终核定。'
                ],
                'tables': [{'headers': hv_headers, 'rows': hv_rows}],
            },
            {
                'heading': '三、与 TI / Wolfspeed 官方参考设计对比',
                'tables': [{'headers': ref_headers, 'rows': ref_rows}],
            },
        ],
    )

    guide_lines = [
        f'# {meta.get("project_name", "项目")} — 给 PCB 工程师的高压网络与隔离说明',
        '',
        '> **重要声明**：本说明仅列示原理图识别出的高压网络电压域与 Net Class 分组建议；',
        '> **具体爬电距离与电气间隙须由 PCB 工程师按适用的安规标准'
        '（如 IEC 61851 / GB/T 18487 / IEC 60664）、污染等级、海拔与板材 CTI 组别最终确定。**',
        '',
        '| 网络名 | 电压域 | 标称/峰值电压 | 隔离域 | 建议 Net Class | 备注 |',
        '| --- | --- | --- | --- | --- | --- |',
    ]
    for r in hv_rows:
        guide_lines.append('| ' + ' | '.join(str(x).replace('|', '/') for x in r) + ' |')
    guide_lines += [
        '',
        '## 关键布局提醒',
        '',
        '- 四脚 SiC MOSFET 的开尔文源（KS）走线须独立返回对应隔离驱动参考地，严禁汇入主功率源极铺铜。',
        '- 桥臂上下管驱动供电彼此独立隔离；高低压跨隔离带下方禁止无关铜皮穿过。',
        f'- Y 电容总容量统计：{summary["y_cap_total_nf"]} nF'
        f'（上限 {meta["config_used"]["y_cap_max_total_nf"]} nF；'
        f'{(meta["config_used"].get("y_cap_calc") or {}).get("formula", "")}）。',
        '',
    ]
    guide_path.write_text('\n'.join(guide_lines), encoding='utf-8')

    return {
        'json': str(json_path),
        'xlsx': str(xlsx_path),
        'docx': str(docx_path),
        'pcb_hv_guide': str(guide_path),
    }


def annotate_schdoc_copies(source_files, report, out_dir, *, max_notes_per_sheet=30):
    """在 SchDoc 副本上用 AD 原生 Note（RECORD=209）标出问题位置，绝不改动原文件。

    全局性问题（`sheet=''`）只批注在第一个副本（汇总页）上，不重复盖到每一页；
    每页批注条数超过上限时在结果中如实记录 `notes_skipped` / `truncated`，不再静默截断。
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    findings_by_sheet = {}
    for f in report.get('findings', []):
        if f['severity'] == '提示' and f['judge_mode'] == '人工判':
            continue
        findings_by_sheet.setdefault(f.get('sheet', ''), []).append(f)
    global_findings = list(findings_by_sheet.get('', []))
    sources = []
    for src_item in source_files:
        src = Path(src_item).resolve()
        if src.suffix.lower() != '.schdoc' or not src.is_file():
            continue
        sources.append(src)

    for pos, src in enumerate(sources):
        dst = out_dir / f'{src.stem}.annotated.SchDoc'
        if dst.resolve() == src:
            raise ValueError('批注输出路径不能覆盖原文件')
        records = read_schdoc(src)
        # 构造位置表：位号 -> (x, y)
        part_loc = {}
        for idx, rec in enumerate(records):
            if rec.get('RECORD') == '1':
                owner_str = str(idx - 1)
                des = next(
                    (r.get('TEXT') for r in records if r.get('OWNERINDEX') == owner_str and r.get('RECORD') == '34'),
                    None,
                )
                if des:
                    part_loc[des] = (round(float(rec.get('LOCATION.X', 100))), round(float(rec.get('LOCATION.Y', 100))))
        # 通过临时 Sheet 实例复用 note()
        helper = Sheet()
        helper.records = list(records)
        matched = list(findings_by_sheet.get(src.stem, []))
        if pos == 0 and global_findings:
            matched = matched + global_findings
        limit = max(0, int(max_notes_per_sheet))
        limited = matched[:limit]
        count = 0
        dup_by_ref = {}
        for item in limited:
            first_ref = (item.get('refs') or '').split(',')[0].strip()
            x, y = part_loc.get(first_ref, (40, 40 + count * 35))
            dup_idx = dup_by_ref.get(first_ref, 0)
            dup_by_ref[first_ref] = dup_idx + 1
            text = f'[#{item["id"]} {item["severity"]}] {item["issue"]}'
            # 截断并确保 GBK 安全
            text = text[:120].encode('gbk', errors='replace').decode('gbk')
            helper.note(x + 10, y + 10 + dup_idx * 35, x + 180, y + 40 + dup_idx * 35, text)
            count += 1
        helper.records[0]['WEIGHT'] = str(len(helper.records) - 1)
        header = b''.join(encode(r) for r in helper.records)
        from schdoc import read_compound

        orig_streams = read_compound(src)
        orig_streams['FileHeader'] = header
        orig_streams.setdefault('Storage', encode({'HEADER': 'Icon storage'}))
        orig_streams.setdefault('Additional', encode({'HEADER': helper.records[0].get('HEADER', '')}))
        write_compound(dst, orig_streams)
        entry = {
            'source': str(src),
            'annotated': str(dst),
            'notes_added': count,
            'findings_matched': len(matched),
            'notes_skipped': max(0, len(matched) - len(limited)),
            'truncated': len(matched) > len(limited),
        }
        if pos == 0 and global_findings:
            entry['global_findings_included'] = len(global_findings)
        results.append(entry)
    return results
