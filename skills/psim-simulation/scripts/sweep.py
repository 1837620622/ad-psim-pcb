"""7kW 直流充电模块批量扫工况矩阵引擎（默认 36 工况：Vac 176/220/264 × Vout 200/350/500/750 × Load 20/50/100%）。

支持两种模式：
1. PSIM 真机批量仿真模式（传入 --schematic 且本机可用 PSIM 时，逐工况覆写参数调用 PsimSimulate）；
2. 离线解析/估算矩阵模式（任意 OS 均可快速生成 36 工况工作点、谐振频率估算、效率/损耗汇总 Excel）。
"""

import json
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


def run_sweep_matrix(
    output_dir,
    *,
    vac_list=DEFAULT_VAC,
    vout_list=DEFAULT_VOUT,
    load_list=DEFAULT_LOAD,
    max_cases=None,
    schematic_path=None,
    psim_dir=None,
):
    """执行批量扫工况并输出 sweep_summary.xlsx 与 sweep_results.json。"""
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
    for c in cases:
        row = dict(c)
        if native_mode:
            # 对给定 .psimsch 真机覆写负载电阻/输入电压并运行仿真
            graph_out = out / f'case_{c["case_id"]:02d}.smv'
            try:
                sim_res = sim_api.PsimSimulate(
                    str(schematic_path),
                    str(graph_out),
                    Rload=c['r_load_ohm'],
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
            row['sim_ok'] = True
            row['mode'] = 'analytical_estimate'
            row['error'] = ''

        loss = summarize_charger_7kw_losses(p_out_w=c['p_out_w'], v_ac_rms=c['vac_rms'], v_bus=450.0, v_out=c['vout_v'])
        row['p_loss_est_w'] = loss['totals_w']['total_loss_est']
        row['eff_est_pct'] = loss['efficiency_est_pct']
        row['pfc_tj_est_c'] = loss['pfc_hf_mosfet_each']['tj_est_c']
        row['cllc_tj_est_c'] = loss['cllc_pri_mosfet_each']['tj_est_c']
        # 估算直流母线电流与输入电流有效值
        row['i_in_rms_a'] = round(c['p_out_w'] / (max(loss['efficiency_est_pct'] / 100.0, 0.8) * c['vac_rms']), 2)
        results.append(row)

    headers = [
        '工况ID',
        '模式',
        'Vac(V)',
        'Vout(V)',
        '负载(%)',
        'Pout(W)',
        'Iout(A)',
        'Rload(Ω)',
        'Iin(Arms)',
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
            r['p_out_w'],
            r['i_out_a'],
            r['r_load_ohm'],
            r['i_in_rms_a'],
            r['p_loss_est_w'],
            r['eff_est_pct'],
            r['pfc_tj_est_c'],
            r['cllc_tj_est_c'],
            'OK' if r['sim_ok'] else 'FAIL',
            r['error'],
        ]
        for r in results
    ]
    effs = [r['eff_est_pct'] for r in results]
    summary_rows = [
        ['工况总数', len(results)],
        ['真机模式', '是（PSIM 原生）' if native_mode else '否（离线解析估算）'],
        ['效率范围 (%)', f'{min(effs):.2f} ~ {max(effs):.2f}'],
        ['最高估计结温 (°C)', max(max(r['pfc_tj_est_c'], r['cllc_tj_est_c']) for r in results)],
        ['说明', '离线解析估算用于初选与工况规划，不可替代 PSIM 实机波形与温升实测。'],
    ]
    xlsx_path = out / 'sweep_summary.xlsx'
    write_xlsx(
        xlsx_path,
        [
            {'title': '扫参汇总', 'headers': ['指标', '数值'], 'rows': summary_rows},
            {'title': '工况明细', 'headers': headers, 'rows': xlsx_rows},
        ],
    )
    json_path = out / 'sweep_results.json'
    payload = {'native_mode': native_mode, 'case_count': len(results), 'xlsx': str(xlsx_path), 'results': results}
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return payload
