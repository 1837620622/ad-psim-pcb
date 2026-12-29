"""7kW 直流充电模块批量扫工况矩阵引擎（默认 36 工况：Vac 176/220/264 × Vout 200/350/500/750 × Load 20/50/100%）。

支持两种模式：
1. PSIM 真机批量仿真模式（传入 --schematic 且本机可用 PSIM 时，逐工况覆写参数调用 PsimSimulate）；
2. 离线解析/估算矩阵模式（任意 OS 均可快速生成 36 工况工作点、谐振频率估算、效率/损耗汇总 Excel）。
"""

import json
import math
from pathlib import Path

from office_export import write_xlsx
from thermal_loss import summarize_charger_7kw_losses

DEFAULT_VAC = (176.0, 220.0, 264.0)
DEFAULT_VOUT = (200.0, 350.0, 500.0, 750.0)
DEFAULT_LOAD = (0.2, 0.5, 1.0)


def build_sweep_cases(
    vac_list=DEFAULT_VAC, vout_list=DEFAULT_VOUT, load_list=DEFAULT_LOAD, p_max_w=7000.0, i_max_a=20.0, max_cases=None
):
    """生成完整工况矩阵列表，自动受最大输出电流 20A 限幅（如 200V 时最大 4kW）。"""
    cases = []
    idx = 1
    for vac in vac_list:
        for vout in vout_list:
            p_limit = min(p_max_w, vout * i_max_a)
            for ld in load_list:
                p_out = round(p_limit * ld, 1)
                i_out = round(p_out / vout, 2)
                r_load = round(vout / max(i_out, 1e-3), 3)
                cases.append(
                    {
                        'case_id': idx,
                        'vac_rms': float(vac),
                        'vout_v': float(vout),
                        'load_pct': round(ld * 100.0, 1),
                        'p_out_w': p_out,
                        'i_out_a': i_out,
                        'r_load_ohm': r_load,
                    }
                )
                idx += 1
                if max_cases and len(cases) >= max_cases:
                    return cases
    return cases


def _render_efficiency_plot(results, out_dir, i_in_max_a=32.0):
    """生成带醒目「估算非仿真 / ESTIMATED (NOT SIMULATION)」水印与标题的效率曲线（SVG + 可选 PNG）。"""
    out_dir = Path(out_dir)
    svg_path = out_dir / 'sweep_efficiency_est.svg'
    png_path = out_dir / 'sweep_efficiency_est.png'

    w, h = 980, 560
    ml, mr, mt, mb = 78, 42, 82, 74
    pw, ph = w - ml - mr, h - mt - mb
    colors = {176.0: '#ff7043', 220.0: '#29b6f6', 264.0: '#66bb6a'}

    xs = [float(r['p_out_w']) for r in results] or [0.0, 7000.0]
    ys = [float(r['eff_est_pct']) for r in results] or [85.0, 98.0]
    x_min, x_max = 0.0, max(7200.0, max(xs) * 1.04)
    y_min = max(75.0, math.floor((min(ys) - 2.0) / 2.0) * 2.0)
    y_max = min(99.0, math.ceil((max(ys) + 1.5) / 1.0) * 1.0)
    if y_max <= y_min:
        y_max = y_min + 10.0

    def sx(val):
        return ml + (val - x_min) / (x_max - x_min) * pw

    def sy(val):
        return mt + ph - (val - y_min) / (y_max - y_min) * ph

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#0f172a"/>',
        f'<rect x="{ml}" y="{mt}" width="{pw}" height="{ph}" fill="#111e33" stroke="#334155" stroke-width="1.2"/>',
        '<rect x="18" y="14" width="944" height="34" rx="5" fill="#7f1d1d" stroke="#ef4444" stroke-width="1.2"/>',
        '<text x="490" y="36" fill="#fecaca" font-family="Microsoft YaHei,Arial,sans-serif" font-size="14" '
        'font-weight="bold" text-anchor="middle">'
        f'离线解析估算非仿真 | ESTIMATED - NOT PSIM SIMULATION | 单相输入限幅 {i_in_max_a:g}A</text>',
        '<text x="490" y="68" fill="#e2e8f0" font-family="Microsoft YaHei,Arial,sans-serif" font-size="15" '
        'font-weight="bold" text-anchor="middle">'
        '7kW SiC PFC + CLLC 效率曲线估算（含固定损耗、EMI/工频臂/ESR 与副边 SiC 同步整流 Rds_on）</text>',
        # 背景斜水印
        '<text x="490" y="310" fill="#ef4444" fill-opacity="0.11" font-family="Arial,sans-serif" font-size="46" '
        'font-weight="bold" text-anchor="middle" transform="rotate(-18 490 310)">ESTIMATED / 估算非仿真</text>',
    ]

    # 网格与坐标刻度
    for xv in range(0, int(x_max) + 1, 1000):
        px = sx(xv)
        lines.append(f'<line x1="{px:.1f}" y1="{mt}" x2="{px:.1f}" y2="{mt + ph}" stroke="#24344d" stroke-width="1"/>')
        lines.append(
            f'<text x="{px:.1f}" y="{mt + ph + 22}" fill="#94a3b8" font-family="Consolas,monospace" '
            f'font-size="11" text-anchor="middle">{xv}</text>'
        )
    step_y = 2.0 if (y_max - y_min) <= 14 else 4.0
    yv = y_min
    while yv <= y_max + 0.01:
        py = sy(yv)
        lines.append(f'<line x1="{ml}" y1="{py:.1f}" x2="{ml + pw}" y2="{py:.1f}" stroke="#24344d" stroke-width="1"/>')
        lines.append(
            f'<text x="{ml - 10}" y="{py + 4:.1f}" fill="#94a3b8" font-family="Consolas,monospace" '
            f'font-size="11" text-anchor="end">{yv:.0f}%</text>'
        )
        yv += step_y

    # 按 Vac 分组绘制代表曲线（Vout=500V，若无则取全部点按功率排序）
    for vac in sorted({float(r['vac_rms']) for r in results}):
        grp = [r for r in results if float(r['vac_rms']) == vac and float(r['vout_v']) == 500.0]
        if not grp:
            grp = [r for r in results if float(r['vac_rms']) == vac]
        grp.sort(key=lambda r: (float(r['p_out_w']), float(r['load_pct'])))
        col = colors.get(vac, '#e2e8f0')
        if len(grp) >= 2:
            pts = ' '.join(f'{sx(r["p_out_w"]):.1f},{sy(r["eff_est_pct"]):.1f}' for r in grp)
            lines.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="2.6"/>')
        for r in grp:
            px, py = sx(r['p_out_w']), sy(r['eff_est_pct'])
            mark = '#ffd54f' if r.get('input_derated') else col
            lines.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4.5" fill="{mark}" stroke="#0f172a" stroke-width="1"/>'
            )
            lines.append(
                f'<text x="{px:.1f}" y="{py - 9:.1f}" fill="#e2e8f0" font-family="Consolas,monospace" '
                f'font-size="10" text-anchor="middle">{r["eff_est_pct"]:.1f}%</text>'
            )

    # 图例
    lx = ml + 14
    for idx, vac in enumerate(sorted({float(r['vac_rms']) for r in results})):
        col = colors.get(vac, '#e2e8f0')
        ly = mt + 20 + idx * 20
        lines.append(f'<line x1="{lx}" y1="{ly}" x2="{lx + 26}" y2="{ly}" stroke="{col}" stroke-width="3"/>')
        lines.append(
            f'<text x="{lx + 34}" y="{ly + 4}" fill="#e2e8f0" font-family="Microsoft YaHei,Arial,sans-serif" '
            f'font-size="12">Vac = {vac:g} Vrms</text>'
        )
    lines.append(
        f'<circle cx="{lx + 13}" cy="{mt + 22 + 3 * 20}" r="4.5" fill="#ffd54f" stroke="#0f172a" stroke-width="1"/>'
    )
    lines.append(
        f'<text x="{lx + 34}" y="{mt + 26 + 3 * 20}" fill="#ffd54f" font-family="Microsoft YaHei,Arial,sans-serif" '
        'font-size="11">黄点 = 触发输入限幅降额</text>'
    )
    lines.append(
        f'<text x="{ml + pw / 2:.1f}" y="{h - 24}" fill="#cbd5e1" font-family="Microsoft YaHei,Arial,sans-serif" '
        'font-size="13" text-anchor="middle">实际输出功率 Pout (W)</text>'
    )
    lines.append(
        f'<text x="24" y="{mt + ph / 2:.1f}" fill="#cbd5e1" font-family="Microsoft YaHei,Arial,sans-serif" '
        f'font-size="13" text-anchor="middle" transform="rotate(-90 24 {mt + ph / 2:.1f})">估算效率 η (%)</text>'
    )
    lines.append('</svg>')
    svg_path.write_text('\n'.join(lines), encoding='utf-8')

    # 若可用 Pillow，同步生成高清 PNG 便于 README 直接展示
    plot_ret = str(svg_path)
    try:
        from PIL import Image, ImageDraw, ImageFont

        def _f(sz):
            for p in (
                'C:/Windows/Fonts/msyh.ttc',
                'C:/Windows/Fonts/arial.ttf',
                '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
            ):
                if Path(p).is_file():
                    try:
                        return ImageFont.truetype(p, sz)
                    except OSError:
                        pass
            return ImageFont.load_default()

        img = Image.new('RGB', (w, h), '#0f172a')
        dr = ImageDraw.Draw(img, 'RGBA')
        dr.rectangle([ml, mt, ml + pw, mt + ph], fill='#111e33', outline='#334155', width=2)
        dr.rectangle([18, 14, w - 18, 48], fill='#7f1d1d', outline='#ef4444', width=2)
        f_banner = _f(14)
        f_title = _f(15)
        f_sm = _f(11)
        f_wm = _f(38)
        dr.text(
            (w / 2, 31),
            f'离线解析估算非仿真 | ESTIMATED - NOT PSIM SIMULATION | 单相输入限幅 {i_in_max_a:g}A',
            fill='#fecaca',
            font=f_banner,
            anchor='mm',
        )
        dr.text(
            (w / 2, 66),
            '7kW SiC PFC + CLLC 效率曲线估算（含固定损耗、EMI/工频臂/ESR 与副边 SiC 同步整流）',
            fill='#e2e8f0',
            font=f_title,
            anchor='mm',
        )
        for xv in range(0, int(x_max) + 1, 1000):
            px = sx(xv)
            dr.line([(px, mt), (px, mt + ph)], fill='#24344d', width=1)
            dr.text((px, mt + ph + 16), str(xv), fill='#94a3b8', font=f_sm, anchor='mm')
        yv = y_min
        while yv <= y_max + 0.01:
            py = sy(yv)
            dr.line([(ml, py), (ml + pw, py)], fill='#24344d', width=1)
            dr.text((ml - 10, py), f'{yv:.0f}%', fill='#94a3b8', font=f_sm, anchor='rm')
            yv += step_y
        dr.text((ml + pw / 2, mt + ph / 2), 'ESTIMATED / 估算非仿真', fill=(239, 68, 68, 36), font=f_wm, anchor='mm')
        for vac in sorted({float(r['vac_rms']) for r in results}):
            grp = [r for r in results if float(r['vac_rms']) == vac and float(r['vout_v']) == 500.0]
            if not grp:
                grp = [r for r in results if float(r['vac_rms']) == vac]
            grp.sort(key=lambda r: (float(r['p_out_w']), float(r['load_pct'])))
            col = colors.get(vac, '#e2e8f0')
            if len(grp) >= 2:
                dr.line([(sx(r['p_out_w']), sy(r['eff_est_pct'])) for r in grp], fill=col, width=3)
            for r in grp:
                px, py = sx(r['p_out_w']), sy(r['eff_est_pct'])
                mark = '#ffd54f' if r.get('input_derated') else col
                dr.ellipse([px - 5, py - 5, px + 5, py + 5], fill=mark, outline='#0f172a', width=1)
                dy_txt = 15 if (vac == 176.0 or (vac == 220.0 and float(r['load_pct']) == 20.0)) else -14
                dr.text((px, py + dy_txt), f'{r["eff_est_pct"]:.1f}%', fill='#e2e8f0', font=f_sm, anchor='mm')
        for idx, vac in enumerate(sorted({float(r['vac_rms']) for r in results})):
            col = colors.get(vac, '#e2e8f0')
            ly = mt + 24 + idx * 22
            dr.line([(lx, ly), (lx + 26, ly)], fill=col, width=3)
            dr.text((lx + 34, ly), f'Vac = {vac:g} Vrms', fill='#e2e8f0', font=f_sm, anchor='lm')
        dr.ellipse([lx + 8, mt + 24 + 3 * 22 - 5, lx + 18, mt + 24 + 3 * 22 + 5], fill='#ffd54f', outline='#0f172a')
        dr.text((lx + 34, mt + 24 + 3 * 22), '黄点 = 触发输入限幅降额', fill='#ffd54f', font=f_sm, anchor='lm')
        dr.text((ml + pw / 2, h - 22), '实际输出功率 Pout (W)', fill='#cbd5e1', font=f_title, anchor='mm')
        dr.text((22, mt + ph / 2), 'η (%)', fill='#cbd5e1', font=f_title, anchor='mm')
        img.save(png_path)
        plot_ret = str(png_path)
    except ImportError:
        pass
    return plot_ret


def run_sweep_matrix(
    output_dir,
    *,
    vac_list=DEFAULT_VAC,
    vout_list=DEFAULT_VOUT,
    load_list=DEFAULT_LOAD,
    max_cases=None,
    schematic_path=None,
    psim_dir=None,
    i_in_max_a=32.0,
    loss_params=None,
):
    """执行批量扫工况并输出 sweep_summary.xlsx、sweep_results.json 与效率曲线图。"""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    cases = build_sweep_cases(vac_list, vout_list, load_list, max_cases=max_cases)

    native_mode = False
    sim_api = None
    if schematic_path and Path(schematic_path).is_file():
        try:
            import psimapipy

            sim_api = psimapipy.PSIM(str(psim_dir or ''))
            if sim_api and sim_api.IsValid():
                native_mode = True
        except Exception:
            native_mode = False

    results = []
    pf_est = float((loss_params or {}).get('pf_est', 0.99))
    for c in cases:
        row = dict(c)
        p_req = float(c['p_out_w'])
        p_actual = p_req
        input_derated = False
        # 单相输入电流限幅（默认 32A）：固定点迭代至 Iin <= i_in_max_a
        for _ in range(4):
            loss = summarize_charger_7kw_losses(
                p_out_w=p_actual, v_ac_rms=c['vac_rms'], v_bus=450.0, v_out=c['vout_v'], loss_params=loss_params
            )
            p_in_est = p_actual + loss['totals_w']['total_loss_est']
            i_in_rms = p_in_est / max(c['vac_rms'] * pf_est, 1.0)
            if i_in_rms > i_in_max_a + 1e-3:
                input_derated = True
                p_in_cap = c['vac_rms'] * pf_est * i_in_max_a
                p_actual = max(0.0, p_in_cap - loss['totals_w']['total_loss_est'])
            else:
                break
        loss = summarize_charger_7kw_losses(
            p_out_w=p_actual, v_ac_rms=c['vac_rms'], v_bus=450.0, v_out=c['vout_v'], loss_params=loss_params
        )
        i_in_rms = (p_actual + loss['totals_w']['total_loss_est']) / max(c['vac_rms'] * pf_est, 1.0)
        i_in_rms = min(i_in_rms, i_in_max_a)
        p_actual = round(p_actual, 1)
        i_actual = round(p_actual / c['vout_v'], 2)
        row['p_requested_w'] = p_req
        row['p_out_w'] = p_actual
        row['i_out_a'] = i_actual
        row['r_load_ohm'] = round(c['vout_v'] / max(i_actual, 1e-3), 3)
        row['input_derated'] = input_derated
        row['derating_reason'] = f'输入电流限幅 {i_in_max_a:g}A 降额' if input_derated else ''

        if native_mode:
            graph_out = out / f'case_{c["case_id"]:02d}.smv'
            try:
                sim_res = sim_api.PsimSimulate(
                    str(schematic_path),
                    str(graph_out),
                    Rload=row['r_load_ohm'],
                    Vout_ref=c['vout_v'],
                    Vac_rms=c['vac_rms'],
                )
                row['sim_ok'] = bool(getattr(sim_res, 'IsError', 1) == 0)
                row['mode'] = 'psim_native'
                row['graph'] = str(graph_out)
                row['error'] = str(getattr(sim_res, 'ErrorMessage', ''))
            except Exception as exc:
                row['sim_ok'] = False
                row['mode'] = 'psim_native_error'
                row['error'] = str(exc)
        else:
            row['sim_ok'] = 'estimated'
            row['mode'] = 'analytical_estimate'
            row['error'] = '估算非仿真'

        row['p_loss_est_w'] = loss['totals_w']['total_loss_est']
        row['eff_est_pct'] = loss['efficiency_est_pct']
        row['pfc_tj_est_c'] = loss['pfc_hf_mosfet_each']['tj_est_c']
        row['cllc_tj_est_c'] = loss['cllc_pri_mosfet_each']['tj_est_c']
        row['loss_breakdown_w'] = loss['totals_w']
        row['i_in_rms_a'] = round(i_in_rms, 2)
        results.append(row)

    headers = [
        '工况ID',
        '模式',
        'Vac(V)',
        'Vout(V)',
        '负载(%)',
        '请求功率(W)',
        '实际输出功率(W)',
        'Iout(A)',
        'Rload(Ω)',
        'Iin(Arms)',
        '输入限幅降额',
        '总损耗估算(W)',
        '效率估算(%)',
        'PFC Tj(°C)',
        'CLLC Tj(°C)',
        '状态',
        '备注',
    ]
    xlsx_rows = [
        [
            r['case_id'],
            r['mode'],
            r['vac_rms'],
            r['vout_v'],
            r['load_pct'],
            r['p_requested_w'],
            r['p_out_w'],
            r['i_out_a'],
            r['r_load_ohm'],
            r['i_in_rms_a'],
            '是' if r['input_derated'] else '否',
            r['p_loss_est_w'],
            r['eff_est_pct'],
            r['pfc_tj_est_c'],
            r['cllc_tj_est_c'],
            'ESTIMATED(估算非仿真)' if r['sim_ok'] == 'estimated' else ('OK' if r['sim_ok'] else 'FAIL'),
            r['derating_reason'] or r['error'],
        ]
        for r in results
    ]
    effs = [r['eff_est_pct'] for r in results]
    derated_cnt = sum(1 for r in results if r['input_derated'])
    summary_rows = [
        ['性质声明', '估算非仿真（ESTIMATED - NOT PSIM SIMULATION）' if not native_mode else 'PSIM 真机原生仿真'],
        ['工况总数', len(results)],
        ['单相输入电流限幅 (A)', i_in_max_a],
        ['触发输入限幅降额工况数', derated_cnt],
        ['效率范围 (%)', f'{min(effs):.2f} ~ {max(effs):.2f}'],
        ['最高估计结温 (°C)', max(max(r['pfc_tj_est_c'], r['cllc_tj_est_c']) for r in results)],
        [
            '说明',
            '离线解析估算含固定损耗、EMI/工频臂/ESR 与副边 SiC 同步整流 Rds_on，不可替代 PSIM 实机波形与温升实测。',
        ],
    ]
    xlsx_path = out / 'sweep_summary.xlsx'
    write_xlsx(
        xlsx_path,
        [
            {'title': '估算非仿真_扫参汇总', 'headers': ['指标', '数值'], 'rows': summary_rows},
            {'title': '工况明细_估算非仿真', 'headers': headers, 'rows': xlsx_rows},
        ],
    )
    eff_plot = _render_efficiency_plot(results, out, i_in_max_a=i_in_max_a)
    json_path = out / 'sweep_results.json'
    payload = {
        'native_mode': native_mode,
        'sim_ok_mode': 'native' if native_mode else 'estimated',
        'i_in_max_a': i_in_max_a,
        'case_count': len(results),
        'derated_count': derated_cnt,
        'xlsx': str(xlsx_path),
        'efficiency_plot': eff_plot,
        'results': results,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return payload
