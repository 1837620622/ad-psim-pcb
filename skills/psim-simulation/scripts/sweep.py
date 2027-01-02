"""7kW 直流充电模块批量扫工况矩阵引擎（默认 36 工况：Vac 176/220/264 × Vout 200/350/500/750 × Load 20/50/100%）。

支持两种模式：
1. PSIM 真机批量仿真模式（传入 --schematic 且本机可用 PSIM 时，逐工况覆写参数调用 PsimSimulate）；
2. 离线解析/估算矩阵模式（任意 OS 均可快速生成 36 工况工作点、谐振频率估算、效率/损耗汇总 Excel）。
"""

import json
import math
from pathlib import Path

import font_support
from office_export import write_xlsx
from thermal_loss import summarize_charger_7kw_losses

DEFAULT_VAC = (176.0, 220.0, 264.0)
DEFAULT_VOUT = (200.0, 350.0, 500.0, 750.0)
DEFAULT_LOAD = (0.2, 0.5, 1.0)


def build_sweep_cases(
    vac_list=DEFAULT_VAC, vout_list=DEFAULT_VOUT, load_list=DEFAULT_LOAD, p_max_w=7000.0, i_max_a=20.0, max_cases=None
):
    """生成完整工况矩阵列表，自动受最大输出电流 20A 限幅（如 200V 时最大 4kW）。"""
    vac_list = list(vac_list or ())
    vout_list = list(vout_list or ())
    load_list = list(load_list or ())
    if not vac_list or not vout_list or not load_list:
        raise ValueError('扫参列表 vac_list / vout_list / load_list 均不能为空')
    if any(float(v) <= 0 for v in vac_list) or any(float(v) <= 0 for v in vout_list):
        raise ValueError('输入/输出电压工况须全部为正数')
    if any(float(ld) <= 0 for ld in load_list):
        raise ValueError('负载系数须全部为正数')
    if max_cases is not None and int(max_cases) <= 0:
        raise ValueError(f'max_cases 须为正整数：{max_cases}')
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


def _xml_escape(text):
    return str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _text_width(text, size):
    """估算文字像素宽度：全角/CJK 约 1.0 em，西文/数字约 0.58 em。"""
    return sum(size * (1.0 if ord(ch) > 0x2E80 else 0.58) for ch in str(text))


def _seg_hits_box(p1, p2, box):
    """线段与矩形是否相交（Liang–Barsky 裁剪）。"""
    x1, y1 = p1
    x2, y2 = p2
    rx1, ry1, rx2, ry2 = box
    dx, dy = x2 - x1, y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x1 - rx1), (dx, rx2 - x1), (-dy, y1 - ry1), (dy, ry2 - y1)):
        if abs(p) < 1e-12:
            if q < 0:
                return False
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return False
                t0 = max(t0, r)
            else:
                if r < t0:
                    return False
                t1 = min(t1, r)
    return t0 <= t1


def _render_efficiency_plot(results, out_dir, i_in_max_a=32.0, scale=None, fourk=False, dpi=96):
    """生成干净的工程数据手册风格效率曲线（白底、细网格、防碰撞数据标签）SVG + PNG。

    scale（相对默认 1000×640 的像素倍率）/fourk（宽 3840）/dpi（PNG 的 pHYs 元数据，72–600）只影响 PNG；
    SVG 输出与默认参数下的 PNG 尺寸不变。
    """
    out_dir = Path(out_dir)
    svg_path = out_dir / 'sweep_efficiency_est.svg'
    png_path = out_dir / 'sweep_efficiency_est.png'

    try:
        from canvas import SVG_FAMILIES, ScaledDraw, pil_font, png_output_options
    except ImportError:  # pragma: no cover - canvas 与 sweep 同目录
        SVG_FAMILIES = {'sans': 'Arial, Helvetica, sans-serif'}

        def pil_font(size, family='sans', text=''):
            from PIL import ImageFont

            return ImageFont.load_default()

        ScaledDraw = None

        def png_output_options(*args, **kwargs):
            return 1.0, dpi

    w, h = 1000, 640
    factor, dpi = png_output_options(scale, fourk, dpi, w)
    audit = font_support.GlyphAudit('效率图')
    ml, mr, mt, mb = 92, 44, 104, 104
    pw, ph = w - ml - mr, h - mt - mb
    colors = {176.0: '#C2410C', 220.0: '#1D4ED8', 264.0: '#15803D'}
    series_colors = ('#C2410C', '#1D4ED8', '#15803D', '#7C3AED', '#0F766E')
    INK = '#111827'
    AXIS = '#374151'
    TICK = '#4B5563'
    GRID = '#E5E7EB'
    GRID_MINOR = '#F1F5F9'
    DERATED = '#F59E0B'
    DERATED_EDGE = '#92400E'
    SANS = SVG_FAMILIES['sans']

    avail_vouts = sorted({float(r['vout_v']) for r in results})
    target_vout = 500.0 if 500.0 in avail_vouts else (avail_vouts[len(avail_vouts) // 2] if avail_vouts else 500.0)
    vacs = sorted({float(r['vac_rms']) for r in results})
    vac_colors = {vac: colors.get(vac, series_colors[i % len(series_colors)]) for i, vac in enumerate(vacs)}
    series = []
    for vac in vacs:
        grp = [r for r in results if float(r['vac_rms']) == vac and float(r['vout_v']) == target_vout]
        grp.sort(key=lambda r: (float(r['p_out_w']), float(r['load_pct'])))
        if grp:
            series.append((vac, grp))

    # 坐标范围只按本图实际绘制的数据点（vout_v == target_vout）计算，避免被未画出的工况拉宽
    plotted = [r for _, grp in series for r in grp]
    xs = [float(r['p_out_w']) for r in plotted] or [float(r['p_out_w']) for r in results] or [0.0, 7000.0]
    ys = [float(r['eff_est_pct']) for r in plotted] or [float(r['eff_est_pct']) for r in results] or [85.0, 98.0]
    x_lo, x_hi = min(xs), max(xs)
    x_pad = max(250.0, (x_hi - x_lo) * 0.08)
    x_min = max(0.0, math.floor((x_lo - x_pad) / 500.0) * 500.0)
    x_max = max(x_min + 500.0, math.ceil((x_hi + x_pad) / 500.0) * 500.0)
    y_min = max(0.0, math.floor((min(ys) - 2.0) / 2.0) * 2.0)
    y_max = min(100.0, math.ceil((max(ys) + 1.5) / 1.0) * 1.0)
    if y_max <= y_min:
        if y_min >= 90.0:
            y_min = max(0.0, y_max - 10.0)
        else:
            y_max = min(100.0, y_min + 10.0)
    step_y = 2.0 if (y_max - y_min) <= 14 else (5.0 if (y_max - y_min) <= 30 else 10.0)
    minor_y = 1.0 if step_y <= 5.0 else 2.5

    def sx(val):
        return ml + (val - x_min) / (x_max - x_min) * pw

    def sy(val):
        return mt + ph - (val - y_min) / (y_max - y_min) * ph

    segments = []
    markers = []  # (px, py, derated)
    raw_labels = []  # (px, py, text, color)
    for vac, grp in series:
        col = vac_colors[vac]
        pts = [(sx(float(r['p_out_w'])), sy(float(r['eff_est_pct']))) for r in grp]
        for a, b in zip(pts, pts[1:]):
            segments.append((a, b))
        for (px, py), r in zip(pts, grp):
            derated = bool(r.get('input_derated'))
            markers.append((px, py, derated, col))
            raw_labels.append((px, py, f'{float(r["eff_est_pct"]):.1f}%', col))

    # ---- 数据标签自动避让：以数据点为圆心做多环搜索，避开数据点、曲线与已放标签 ----
    fs = 11.0
    th = fs + 3.0
    placed = []
    labels = []

    def box_cost(box):
        if box[0] < ml + 2 or box[2] > ml + pw - 2 or box[1] < mt + 2 or box[3] > mt + ph - 2:
            return 1000.0
        cost = 0.0
        for mx, my, _, _ in markers:
            if box[0] - 5 <= mx <= box[2] + 5 and box[1] - 5 <= my <= box[3] + 5:
                cost += 4.0
        for s in segments:
            if _seg_hits_box(s[0], s[1], box):
                cost += 3.0
        for b in placed:
            if not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]):
                cost += 20.0
        return cost

    ring_angles = (-90, 90, 0, 180, -45, -135, 45, 135, -60, -120, 60, 120, -30, -150, 30, 150)
    for px, py, txt, col in raw_labels:
        tw = _text_width(txt, fs)
        chosen = None
        best_cost = None
        for radius in (12.0, 20.0, 28.0, 38.0, 50.0, 64.0):
            for ang in ring_angles:
                rad = math.radians(ang)
                ex = abs(math.cos(rad)) * (tw / 2)
                ey = abs(math.sin(rad)) * (th / 2)
                r_eff = (
                    radius + max(ex, ey)
                    if (abs(math.cos(rad)) > 0.2 and abs(math.sin(rad)) > 0.2)
                    else radius + (ex if abs(math.cos(rad)) > 0.2 else ey)
                )
                cx = px + math.cos(rad) * r_eff
                cy = py + math.sin(rad) * r_eff
                box = (cx - tw / 2 - 2, cy - th / 2 - 2, cx + tw / 2 + 2, cy + th / 2 + 2)
                cost = box_cost(box)
                if chosen is None or cost < best_cost:
                    best_cost = cost
                    chosen = (cx, cy, box)
                if cost <= 0.0:
                    break
            if best_cost is not None and best_cost <= 0.0:
                break
        if chosen is None:
            cx, cy = px, py - 13 - th / 2
            chosen = (cx, cy, (cx - tw / 2 - 2, cy - th / 2 - 2, cx + tw / 2 + 2, cy + th / 2 + 2))
        placed.append(chosen[2])
        labels.append((chosen[0], chosen[1], txt, col))

    banner_text = f'ESTIMATED — NOT PSIM SIMULATION ｜ 离线解析估算 · 非 PSIM 仿真 ｜ 单相输入限幅 {i_in_max_a:g} A'
    title_text = (
        f'7kW SiC PFC + CLLC 效率曲线估算（V_out = {target_vout:g} V，'
        f'本图 {len(plotted)} 点 / 共 {len(results)} 工况；η 为估算值非仿真结果）'
    )
    title_fs = 17.0
    while title_fs > 11.0 and _text_width(title_text, title_fs) > w - 48.0:
        title_fs -= 1.0
    xlabel = 'P_out (W) — 实际输出功率'
    ylabel = 'η (%) — 估算效率'

    has_derated = any(bool(r.get('input_derated')) for _, grp in series for r in grp)
    legend_items = [(vac_colors[vac], f'Vac = {vac:g} Vrms') for vac, _grp in series]
    if has_derated:
        legend_items.append((DERATED, '限幅降额点'))
    leg_fs = 12.0
    leg_sw, leg_gap, leg_space = 22.0, 6.0, 24.0
    leg_rows = []
    cur_row, cur_w = [], 0.0
    max_leg_w = w - 48.0
    for item in legend_items:
        iw = leg_sw + leg_gap + _text_width(item[1], leg_fs)
        needed = iw if not cur_row else (leg_space + iw)
        if cur_row and cur_w + needed > max_leg_w:
            leg_rows.append((cur_row, cur_w))
            cur_row, cur_w = [item], iw
        else:
            cur_row.append(item)
            cur_w += needed
    if cur_row:
        leg_rows.append((cur_row, cur_w))
    leg_y_start = h - 18.0 - (len(leg_rows) - 1) * 20.0

    # ---------------------------------------------------------------- SVG
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#FFFFFF"/>',
        f'<rect x="24" y="14" width="{w - 48}" height="34" rx="4" fill="#FEF2F2" stroke="#DC2626" stroke-width="1.4"/>',
        f'<text x="{w / 2:.1f}" y="36.5" fill="#991B1B" font-family="{SANS}" font-size="14" font-weight="bold" '
        f'text-anchor="middle">{_xml_escape(banner_text)}</text>',
        f'<text x="{w / 2:.1f}" y="84" fill="{INK}" font-family="{SANS}" font-size="{title_fs:g}" font-weight="bold" '
        f'text-anchor="middle">{_xml_escape(title_text)}</text>',
        f'<rect x="{ml}" y="{mt}" width="{pw}" height="{ph}" fill="#FFFFFF" stroke="#9CA3AF" stroke-width="1.2"/>',
    ]
    # 网格与刻度
    xv = x_min
    while xv <= x_max + 0.01:
        px = sx(xv)
        major = abs(xv % 1000.0) < 1e-6
        svg.append(
            f'<line x1="{px:.1f}" y1="{mt}" x2="{px:.1f}" y2="{mt + ph}" stroke="{GRID if major else GRID_MINOR}" '
            f'stroke-width="{1.0 if major else 0.8}"/>'
        )
        if major:
            svg.append(
                f'<line x1="{px:.1f}" y1="{mt + ph}" x2="{px:.1f}" y2="{mt + ph + 5}" stroke="{AXIS}" '
                'stroke-width="1"/>'
            )
            svg.append(
                f'<text x="{px:.1f}" y="{mt + ph + 20}" fill="{TICK}" font-family="{SANS}" font-size="11" '
                f'text-anchor="middle">{xv:.0f}</text>'
            )
        xv += 500.0
    yv = y_min
    while yv <= y_max + 0.01:
        py = sy(yv)
        major = abs((yv - y_min) % step_y) < 1e-6 or abs((yv - y_min) % step_y - step_y) < 1e-6
        svg.append(
            f'<line x1="{ml}" y1="{py:.1f}" x2="{ml + pw}" y2="{py:.1f}" stroke="{GRID if major else GRID_MINOR}" '
            f'stroke-width="{1.0 if major else 0.8}"/>'
        )
        if major:
            svg.append(f'<line x1="{ml - 5}" y1="{py:.1f}" x2="{ml}" y2="{py:.1f}" stroke="{AXIS}" stroke-width="1"/>')
            svg.append(
                f'<text x="{ml - 9}" y="{py + 4:.1f}" fill="{TICK}" font-family="{SANS}" font-size="11" '
                f'text-anchor="end">{yv:g}%</text>'
            )
        yv += minor_y
    svg.append(
        f'<text x="{ml + pw / 2:.1f}" y="{mt + ph + 52}" fill="{AXIS}" font-family="{SANS}" font-size="13" '
        f'font-weight="bold" text-anchor="middle">{_xml_escape(xlabel)}</text>'
    )
    svg.append(
        f'<text x="30" y="{mt + ph / 2:.1f}" fill="{AXIS}" font-family="{SANS}" font-size="13" font-weight="bold" '
        f'text-anchor="middle" transform="rotate(-90 30 {mt + ph / 2:.1f})">{_xml_escape(ylabel)}</text>'
    )
    # 斜水印（浅灰）
    svg.append(
        f'<text x="{ml + pw / 2:.1f}" y="{mt + ph / 2 + 12:.1f}" fill="#94A3B8" fill-opacity="0.10" '
        f'font-family="{SANS}" font-size="52" font-weight="bold" text-anchor="middle" '
        f'transform="rotate(-16 {ml + pw / 2:.1f} {mt + ph / 2:.1f})">ESTIMATED — NOT SIMULATION</text>'
    )
    # 曲线
    for vac, grp in series:
        col = vac_colors[vac]
        pts = [(sx(float(r['p_out_w'])), sy(float(r['eff_est_pct']))) for r in grp]
        if len(pts) >= 2:
            svg.append(
                '<polyline points="' + ' '.join(f'{x:.1f},{y:.1f}' for x, y in pts) + f'" fill="none" stroke="{col}" '
                'stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round"/>'
            )
    for px, py, derated, col in markers:
        if derated:
            svg.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="5.5" fill="{DERATED}" stroke="{DERATED_EDGE}" '
                'stroke-width="1.6"/>'
            )
        else:
            svg.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="5" fill="#FFFFFF" stroke="{col}" stroke-width="2.4"/>')
    for cx, cy, txt, _col in labels:
        svg.append(
            f'<text x="{cx:.1f}" y="{cy + fs * 0.36:.1f}" fill="{INK}" font-family="{SANS}" font-size="{fs:g}" '
            f'text-anchor="middle" stroke="#FFFFFF" stroke-width="3" stroke-linejoin="round" '
            f'paint-order="stroke">{_xml_escape(txt)}</text>'
        )
    # 图例（支持自动折行，仅显示本图实际系列）
    for r_idx, (r_items, r_width) in enumerate(leg_rows):
        item_x = max(24.0, (w - r_width) / 2)
        leg_y = leg_y_start + r_idx * 20.0
        for col, txt in r_items:
            if txt == '限幅降额点':
                svg.append(
                    f'<circle cx="{item_x + leg_sw / 2:.1f}" cy="{leg_y:.1f}" r="5.2" fill="{col}" '
                    f'stroke="{DERATED_EDGE}" stroke-width="1.4"/>'
                )
            else:
                svg.append(
                    f'<line x1="{item_x:.1f}" y1="{leg_y:.1f}" x2="{item_x + leg_sw:.1f}" y2="{leg_y:.1f}" '
                    f'stroke="{col}" stroke-width="3"/>'
                )
                svg.append(
                    f'<circle cx="{item_x + leg_sw / 2:.1f}" cy="{leg_y:.1f}" r="3.6" fill="#FFFFFF" '
                    f'stroke="{col}" stroke-width="2"/>'
                )
            svg.append(
                f'<text x="{item_x + leg_sw + leg_gap:.1f}" y="{leg_y + 4:.1f}" fill="{INK}" font-family="{SANS}" '
                f'font-size="{leg_fs:g}">{_xml_escape(txt)}</text>'
            )
            item_x += leg_sw + leg_gap + _text_width(txt, leg_fs) + leg_space
    svg.append('</svg>')
    svg_path.write_text('\n'.join(svg), encoding='utf-8')

    # ---------------------------------------------------------------- PNG
    plot_ret = str(svg_path)
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return plot_ret, None

    img = Image.new('RGB', (round(w * factor), round(h * factor)), '#FFFFFF')
    dr = ScaledDraw(ImageDraw.Draw(img), factor)

    def font(size, text=''):
        face = pil_font(max(6, round(size * factor)), 'sans', text)
        if text:
            audit.check(face, text, '效率图')
        return face

    dr.rounded_rectangle([24, 14, w - 24, 48], radius=4, fill='#FEF2F2', outline='#DC2626', width=2)
    dr.text((w / 2, 31), banner_text, fill='#991B1B', font=font(14, banner_text), anchor='mm')
    dr.text((w / 2, 76), title_text, fill=INK, font=font(title_fs, title_text), anchor='mm')
    dr.rectangle([ml, mt, ml + pw, mt + ph], fill='#FFFFFF', outline='#9CA3AF', width=1)

    xv = x_min
    while xv <= x_max + 0.01:
        px = sx(xv)
        major = abs(xv % 1000.0) < 1e-6
        dr.line([(px, mt), (px, mt + ph)], fill=GRID if major else GRID_MINOR, width=1)
        if major:
            dr.line([(px, mt + ph), (px, mt + ph + 5)], fill=AXIS, width=1)
            dr.text((px, mt + ph + 20), f'{xv:.0f}', fill=TICK, font=font(11), anchor='mm')
        xv += 500.0
    yv = y_min
    while yv <= y_max + 0.01:
        py = sy(yv)
        major = abs((yv - y_min) % step_y) < 1e-6 or abs((yv - y_min) % step_y - step_y) < 1e-6
        dr.line([(ml, py), (ml + pw, py)], fill=GRID if major else GRID_MINOR, width=1)
        if major:
            dr.line([(ml - 5, py), (ml, py)], fill=AXIS, width=1)
            dr.text((ml - 9, py), f'{yv:g}%', fill=TICK, font=font(11), anchor='rm')
        yv += minor_y
    dr.text((ml + pw / 2, mt + ph + 52), xlabel, fill=AXIS, font=font(13, xlabel), anchor='mm')

    def rotated_text(center, text, size, fill, angle=90, alpha=None):
        f = font(size, text)
        bbox = f.getbbox(text) if hasattr(f, 'getbbox') else (0, 0, int(_text_width(text, size)), int(size * 1.4))
        tw = max(16, int((bbox[2] - bbox[0]) + 24 * factor))
        th = max(16, int((bbox[3] - bbox[1]) + 24 * factor))
        layer = Image.new('RGBA', (tw, th), (0, 0, 0, 0))
        ImageDraw.Draw(layer).text((tw / 2, th / 2), text, fill=fill, font=f, anchor='mm')
        turned = layer.rotate(angle, expand=True, resample=Image.BICUBIC)
        if alpha is not None:
            r, g, b, a = turned.split()
            turned = Image.merge('RGBA', (r, g, b, a.point(lambda v: int(v * alpha))))
        base = img.convert('RGBA')
        center = (center[0] * factor, center[1] * factor)
        base.alpha_composite(turned, (int(center[0] - turned.width / 2), int(center[1] - turned.height / 2)))
        img.paste(base.convert('RGB'))

    rotated_text((24, mt + ph / 2), ylabel, 13, AXIS, angle=90)
    rotated_text(
        (ml + pw / 2, mt + ph / 2),
        'ESTIMATED — NOT SIMULATION',
        52,
        (148, 163, 184, 255),
        angle=16,
        alpha=0.10,
    )
    dr = ScaledDraw(ImageDraw.Draw(img), factor)

    for vac, grp in series:
        col = vac_colors[vac]
        pts = [(sx(float(r['p_out_w'])), sy(float(r['eff_est_pct']))) for r in grp]
        if len(pts) >= 2:
            dr.line(pts, fill=col, width=3, joint='curve')
        for (px, py), r in zip(pts, grp):
            if r.get('input_derated'):
                dr.ellipse([px - 5.5, py - 5.5, px + 5.5, py + 5.5], fill=DERATED, outline=DERATED_EDGE, width=2)
            else:
                dr.ellipse([px - 5, py - 5, px + 5, py + 5], fill='#FFFFFF', outline=col, width=3)
    for cx, cy, txt, _col in labels:
        dr.text(
            (cx, cy),
            txt,
            fill=INK,
            font=font(fs, txt),
            anchor='mm',
            stroke_width=2,
            stroke_fill='#FFFFFF',
        )
    for r_idx, (r_items, r_width) in enumerate(leg_rows):
        item_x = max(24.0, (w - r_width) / 2)
        leg_y = leg_y_start + r_idx * 20.0
        for col, txt in r_items:
            if txt == '限幅降额点':
                dr.ellipse(
                    [item_x + leg_sw / 2 - 5.2, leg_y - 5.2, item_x + leg_sw / 2 + 5.2, leg_y + 5.2],
                    fill=col,
                    outline=DERATED_EDGE,
                    width=2,
                )
            else:
                dr.line([(item_x, leg_y), (item_x + leg_sw, leg_y)], fill=col, width=3)
                dr.ellipse(
                    [item_x + leg_sw / 2 - 3.6, leg_y - 3.6, item_x + leg_sw / 2 + 3.6, leg_y + 3.6],
                    fill='#FFFFFF',
                    outline=col,
                    width=2,
                )
            dr.text((item_x + leg_sw + leg_gap, leg_y), txt, fill=INK, font=font(leg_fs, txt), anchor='lm')
            item_x += leg_sw + leg_gap + _text_width(txt, leg_fs) + leg_space
    from PIL import PngImagePlugin

    png_info = PngImagePlugin.PngInfo()
    png_info.add_text('Source', f'ad-psim-pcb analytical estimate (NOT PSIM simulation), {len(results)} cases')
    img.save(png_path, pnginfo=png_info, dpi=(dpi, dpi))
    return str(png_path), audit.report('效率图')


def _normalize_sweep_loss_params(raw_params):
    """兼容扁平 loss_params 与 params-7kw.json 嵌套结构；未知顶层键记录到 warnings。"""
    if not isinstance(raw_params, dict):
        return None, []
    flat_known = {
        'pf_est',
        'p_aux_w',
        'p_fan_w',
        'p_drv_w',
        'p_sense_w',
        'r_emi_ohm',
        'r_lf_ohm',
        'esr_bus_ohm',
        'rds_on_pfc_hf_ohm',
        'rds_on_cllc_pri_ohm',
        'rds_on_cllc_sec_sr_ohm',
        'fsw_pfc_hz',
        'fsw_cllc_hz',
        't_ambient_c',
        'r_th_jc',
        'r_th_cs',
        'r_th_sa',
        'q_g_nc',
        'v_drv_span',
        'c_oss_pf',
    }
    nested_keys = {'spec', 'pfc', 'cllc', 'loss_params', 'losses', 'thermal', 'meta', 'name', 'notes', 'description'}
    extracted = {}
    warnings = []
    if isinstance(raw_params.get('loss_params'), dict):
        extracted.update(raw_params['loss_params'])
    if isinstance(raw_params.get('losses'), dict):
        extracted.update(raw_params['losses'])
    if isinstance(raw_params.get('pfc'), dict):
        pfc = raw_params['pfc']
        if 'fsw_hz' in pfc:
            extracted.setdefault('fsw_pfc_hz', pfc['fsw_hz'])
        if 'fsw_min_hz' in pfc and 'fsw_pfc_hz' not in extracted:
            extracted.setdefault('fsw_pfc_hz', pfc['fsw_min_hz'])
    if isinstance(raw_params.get('cllc'), dict):
        cllc = raw_params['cllc']
        if 'f_r_hz' in cllc:
            extracted.setdefault('fsw_cllc_hz', cllc['f_r_hz'])
        if 'fr_hz' in cllc:
            extracted.setdefault('fsw_cllc_hz', cllc['fr_hz'])
    for k, v in raw_params.items():
        if k in flat_known:
            extracted[k] = v
        elif k not in nested_keys:
            warnings.append(f'未识别的扫参参数键：{k}')
    return (extracted or None), warnings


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
    scale=None,
    fourk=False,
    dpi=96,
):
    """执行批量扫工况并输出 sweep_summary.xlsx、sweep_results.json 与效率曲线图。"""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    cases = build_sweep_cases(vac_list, vout_list, load_list, max_cases=max_cases)
    norm_loss_params, param_warnings = _normalize_sweep_loss_params(loss_params)

    native_mode = False
    sim_api = None
    if schematic_path and Path(schematic_path).is_file():
        try:
            from native_psim import initialize as init_psim

            sim_api = init_psim(psim_dir)
            if sim_api is not None and sim_api.IsValid():
                native_mode = True
        except Exception:
            native_mode = False

    results = []
    pf_est = float((norm_loss_params or {}).get('pf_est', 0.99))
    for c in cases:
        row = dict(c)
        p_req = float(c['p_out_w'])
        p_actual = p_req
        input_derated = False
        # 单相输入电流限幅（默认 32A）：固定点迭代至 Iin <= i_in_max_a
        for _ in range(4):
            loss = summarize_charger_7kw_losses(
                p_out_w=p_actual, v_ac_rms=c['vac_rms'], v_bus=450.0, v_out=c['vout_v'], loss_params=norm_loss_params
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
            p_out_w=p_actual, v_ac_rms=c['vac_rms'], v_bus=450.0, v_out=c['vout_v'], loss_params=norm_loss_params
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
                    Simview=0,
                    Rload=row['r_load_ohm'],
                    Vout_ref=c['vout_v'],
                    Vac_rms=c['vac_rms'],
                )
                ok = sim_res is not None and getattr(sim_res, 'Result', 0) != 0 and getattr(sim_res, 'IsError', 1) == 0
                row['sim_ok'] = bool(ok)
                row['mode'] = 'psim_native_with_est_loss' if ok else 'psim_native_error'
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
        row['cllc_sec_sr_tj_est_c'] = loss['cllc_sec_sr_mosfet_each']['tj_est_c']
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
        'CLLC原边Tj(°C)',
        'CLLC副边SR Tj(°C)',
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
            r['cllc_sec_sr_tj_est_c'],
            'ESTIMATED(估算非仿真)' if r['sim_ok'] == 'estimated' else ('OK' if r['sim_ok'] else 'FAIL'),
            r['derating_reason'] or r['error'],
        ]
        for r in results
    ]
    effs = [r['eff_est_pct'] for r in results]
    derated_cnt = sum(1 for r in results if r['input_derated'])
    summary_rows = [
        [
            '性质声明',
            '估算非仿真（ESTIMATED - NOT PSIM SIMULATION）'
            if not native_mode
            else 'PSIM 求解波形已生成（效率/结温列仍为解析估算，请对照 SMV 核验）',
        ],
        ['工况总数', len(results)],
        ['单相输入电流限幅 (A)', i_in_max_a],
        ['触发输入限幅降额工况数', derated_cnt],
        ['效率范围 (%)', f'{min(effs):.2f} ~ {max(effs):.2f}'],
        [
            '最高估计结温 (°C)',
            max(max(r['pfc_tj_est_c'], r['cllc_tj_est_c'], r['cllc_sec_sr_tj_est_c']) for r in results),
        ],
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
    eff_plot, glyph_coverage = _render_efficiency_plot(
        results, out, i_in_max_a=i_in_max_a, scale=scale, fourk=fourk, dpi=dpi
    )
    json_path = out / 'sweep_results.json'
    payload = {
        'native_mode': native_mode,
        'sim_ok_mode': 'native' if native_mode else 'estimated',
        'i_in_max_a': i_in_max_a,
        'case_count': len(results),
        'derated_count': derated_cnt,
        'xlsx': str(xlsx_path),
        'efficiency_plot': eff_plot,
        'glyph_coverage': glyph_coverage,
        'warnings': param_warnings,
        'results': results,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return payload
