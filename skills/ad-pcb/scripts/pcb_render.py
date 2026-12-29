"""工业级 PCB 便携布局预览：高对比 SVG + Pillow 高清 PNG 同步渲染。

特性：
- 10mm 精密背景网格 + 上/左精确毫米标尺
- 5 大功能区半透明色块、虚线边界与醒目分区标题
- 黄黑斑马斜条纹安规隔离铣槽（Slot/Cutout）与宽度标注
- 器件外框、焊盘示意、1 脚圆点方向标、清晰丝印位号
- 高对比顶层红 / 底层青蓝按实际线宽缩放走线 + 黄铜环过孔 + 四角 M4 安装孔
- 底部图例、4 层 2oz 叠层示意、板级统计与安规免责声明
- 审板必改点红圈双环光环与 #ID 徽章高亮

底线：本输出为便携审板预览，不是 Altium Designer 原生 PcbDoc 导出。
"""

import html
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont

    HAS_PIL = True
except ImportError:
    HAS_PIL = False

ZONE_COLORS_HEX = {
    'AC_IN': ('#4e342e', '#ffab91'),
    'PRI_HV': ('#4a1c1c', '#ff8a80'),
    'BARRIER': ('#3e2723', '#ffd54f'),
    'SEC_HV': ('#132f4c', '#80d8ff'),
    'LV_CTRL': ('#143d2c', '#a5d6a7'),
    'PE': ('#1c313a', '#b0bec5'),
}

TOP_COLOR = '#ff5252'
BOT_COLOR = '#40c4ff'
BOARD_BG = '#0d1520'
MASK_BG = '#123326'
BORDER_GOLD = '#f4d35e'
GRID_COLOR = '#1d2d3d'
RULER_TEXT = '#90a4ae'
VIA_RING = '#ffd166'
VIA_HOLE = '#0b1016'
ERR_RED = '#ff1744'


def _load_font(size):
    if not HAS_PIL:
        return None
    for name in (
        'C:/Windows/Fonts/msyh.ttc',
        'C:/Windows/Fonts/arial.ttf',
        'C:/Windows/Fonts/consola.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    ):
        p = Path(name)
        if p.is_file():
            try:
                return ImageFont.truetype(str(p), size)
            except OSError:
                continue
    return ImageFont.load_default()


def _place_badge(fx, fy, bw_px, bh_px, placed, avoid_circles=(), min_x=10, min_y=10, max_x=1400, max_y=1000):
    """为审板必改点选择不与已有徽章及其他红圈重叠的多圈候选框。"""
    candidates = [
        (36, -bh_px / 2),
        (-36 - bw_px, -bh_px / 2),
        (-bw_px / 2, -36 - bh_px),
        (-bw_px / 2, 36),
        (34, -34 - bh_px),
        (34, 34),
        (-34 - bw_px, -34 - bh_px),
        (-34 - bw_px, 34),
        (68, -bh_px / 2),
        (-68 - bw_px, -bh_px / 2),
        (-bw_px / 2, -68 - bh_px),
        (-bw_px / 2, 68),
        (62, -56 - bh_px),
        (62, 56),
        (-62 - bw_px, -56 - bh_px),
        (-62 - bw_px, 56),
    ]

    def hits_circle(rect):
        rx1, ry1, rx2, ry2 = rect
        for cx, cy, cr in avoid_circles:
            nx = max(rx1, min(cx, rx2))
            ny = max(ry1, min(cy, ry2))
            if (nx - cx) ** 2 + (ny - cy) ** 2 < (cr + 3) ** 2:
                return True
        return False

    for dx, dy in candidates:
        x1 = max(min_x, min(max_x - bw_px, fx + dx))
        y1 = max(min_y, min(max_y - bh_px, fy + dy))
        rect = (x1, y1, x1 + bw_px, y1 + bh_px)
        if not hits_circle(rect) and not any(
            not (rect[2] + 3 < r[0] or rect[0] - 3 > r[2] or rect[3] + 3 < r[1] or rect[1] - 3 > r[3]) for r in placed
        ):
            placed.append(rect)
            return rect
    idx = len(placed)
    x1 = max(min_x, min(max_x - bw_px, fx + 40))
    y1 = max(min_y, min(max_y - bh_px, fy - bh_px / 2 + (idx % 6) * (bh_px + 6)))
    rect = (x1, y1, x1 + bw_px, y1 + bh_px)
    placed.append(rect)
    return rect


def _stats(pcb_ir, review_report):
    comps = pcb_ir.get('components') or []
    tracks = pcb_ir.get('tracks') or []
    vias = pcb_ir.get('vias') or []
    slots = pcb_ir.get('slots') or []
    must_fix = 0
    if review_report:
        must_fix = sum(1 for f in (review_report.get('findings') or []) if f.get('severity') == '必改')
    return len(comps), len(tracks), len(vias), len(slots), must_fix


def render_pcb_svg(pcb_ir, target, review_report=None, scale=5.0):
    """输出高对比工业级 SVG 预览（若目标后缀为 .png 则转调 PNG 渲染）。"""
    target = Path(target)
    if target.suffix.lower() == '.png':
        return render_pcb_png(pcb_ir, target, review_report=review_report, scale=scale)

    board = pcb_ir.get('board') or {}
    bw = float(board.get('width_mm', 240.0))
    bh = float(board.get('height_mm', 140.0))
    layers = int(board.get('layers', 4))
    copper_oz = float(board.get('copper_oz', 2.0))
    pad_l, pad_t, pad_r, pad_b = 26.0, 26.0, 20.0, 44.0
    w_px = round((bw + pad_l + pad_r) * scale)
    h_px = round((bh + pad_t + pad_b) * scale)

    def pt(x, y):
        return (x + pad_l) * scale, (bh - y + pad_t) * scale

    n_comp, n_tr, n_via, n_slot, n_err = _stats(pcb_ir, review_report)
    title = html.escape(str(board.get('name', pcb_ir.get('name', 'PCB Layout Preview'))))

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w_px}" height="{h_px}" viewBox="0 0 {w_px} {h_px}">',
        '<defs>',
        '<pattern id="slotStripe" width="12" height="12" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">',
        '<rect width="12" height="12" fill="#111111"/>',
        '<rect width="6" height="12" fill="#ffd54f"/>',
        '</pattern>',
        '</defs>',
        f'<rect width="100%" height="100%" fill="{BOARD_BG}"/>',
        f'<text x="{pad_l * scale:.1f}" y="26" fill="#eceff1" font-family="Arial,sans-serif" '
        f'font-size="18" font-weight="bold">{title}</text>',
        f'<text x="{w_px - pad_r * scale:.1f}" y="26" fill="#90a4ae" '
        'font-family="Arial,sans-serif" font-size="12" text-anchor="end">'
        f'{bw:.0f} x {bh:.0f} mm | {layers}L / {copper_oz:g}oz | Parts {n_comp} | '
        f'Tracks {n_tr} | Vias {n_via} | Slots {n_slot} | Must-Fix {n_err}</text>',
    ]

    # 板框背景
    bx, by = pt(0, bh)
    out.append(
        f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw * scale:.1f}" height="{bh * scale:.1f}" '
        f'fill="{MASK_BG}" stroke="{BORDER_GOLD}" stroke-width="2.5"/>'
    )

    # 10mm 背景网格与毫米标尺
    gx = 0
    while gx <= bw + 0.01:
        x1, y1 = pt(gx, bh)
        x2, y2 = pt(gx, 0)
        major = gx % 20 == 0
        out.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{GRID_COLOR}" stroke-width="{"1.1" if major else "0.6"}" opacity="0.85"/>'
        )
        tick_h = 8 if major else 4
        out.append(
            f'<line x1="{x1:.1f}" y1="{y1 - tick_h:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" '
            f'stroke="{RULER_TEXT}" stroke-width="1"/>'
        )
        if major:
            out.append(
                f'<text x="{x1:.1f}" y="{y1 - 12:.1f}" fill="{RULER_TEXT}" '
                f'font-family="Consolas,monospace" font-size="10" text-anchor="middle">{gx}</text>'
            )
        gx += 10

    gy = 0
    while gy <= bh + 0.01:
        x1, y1 = pt(0, gy)
        x2, y2 = pt(bw, gy)
        major = gy % 20 == 0
        out.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{GRID_COLOR}" stroke-width="{"1.1" if major else "0.6"}" opacity="0.85"/>'
        )
        tick_w = 8 if major else 4
        out.append(
            f'<line x1="{x1 - tick_w:.1f}" y1="{y1:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" '
            f'stroke="{RULER_TEXT}" stroke-width="1"/>'
        )
        if major:
            out.append(
                f'<text x="{x1 - 12:.1f}" y="{y1 + 3:.1f}" fill="{RULER_TEXT}" '
                f'font-family="Consolas,monospace" font-size="10" text-anchor="end">{gy}</text>'
            )
        gy += 10

    # 四角 M4 安装孔
    for mx, my in ((6, 6), (bw - 6, 6), (6, bh - 6), (bw - 6, bh - 6)):
        hx, hy = pt(mx, my)
        out.append(
            f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{3.6 * scale:.1f}" fill="#c5a059" stroke="#222" stroke-width="1"/>'
        )
        out.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{2.1 * scale:.1f}" fill="{BOARD_BG}"/>')

    # 顶边散热冷板安装带示意（TI TIDA-01604 / PMP22650 工业布局规范）
    hx1, hy1 = pt(60, bh)
    hx2, hy2 = pt(232, bh - 4.5)
    out.append(
        f'<rect x="{hx1:.1f}" y="{hy1:.1f}" width="{hx2 - hx1:.1f}" height="{hy2 - hy1:.1f}" '
        'fill="#90a4ae" fill-opacity="0.59" stroke="#cfd8dc" stroke-width="1"/>'
    )
    out.append(
        f'<text x="{(hx1 + hx2) / 2:.1f}" y="{(hy1 + hy2) / 2 + 4:.1f}" fill="#0d1520" '
        'font-family="Arial,sans-serif" font-size="11" font-weight="bold" text-anchor="middle">'
        'HEATSINK / COLD PLATE EDGE (12x SiC MOSFET)</text>'
        if bw > 250
        else 'HEATSINK / COLD PLATE EDGE</text>'
    )

    # 5 大功能分区
    for z in pcb_ir.get('zones') or []:
        x1, y1, x2, y2 = z['rect_mm']
        px1, py1 = pt(min(x1, x2), max(y1, y2))
        zw, zh = abs(x2 - x1) * scale, abs(y2 - y1) * scale
        fill, stroke = ZONE_COLORS_HEX.get(z.get('isolation_zone', ''), ('#263238', '#90a4ae'))
        out.append(
            f'<rect x="{px1:.1f}" y="{py1:.1f}" width="{zw:.1f}" height="{zh:.1f}" '
            f'fill="{fill}" fill-opacity="0.48" stroke="{stroke}" stroke-dasharray="8,4" stroke-width="1.4"/>'
        )
        zname = html.escape(str(z.get('name', '')))
        out.append(
            f'<text x="{px1 + 8:.1f}" y="{py1 + 18:.1f}" fill="{stroke}" '
            f'font-family="Arial,sans-serif" font-size="12" font-weight="bold">{zname}</text>'
        )

    # 隔离挖槽（黄黑斑马警示条纹）
    for slot in pcb_ir.get('slots') or []:
        x1, y1 = pt(slot['x1_mm'], slot['y1_mm'])
        x2, y2 = pt(slot['x2_mm'], slot['y2_mm'])
        sw_mm = float(slot.get('width_mm', 2.5))
        sw = max(6.0, sw_mm * scale)
        if abs(x1 - x2) < 1.0:
            sx, sy = x1 - sw / 2, min(y1, y2)
            out.append(
                f'<rect x="{sx:.1f}" y="{sy:.1f}" width="{sw:.1f}" height="{abs(y2 - y1):.1f}" '
                'fill="url(#slotStripe)" stroke="#ffd54f" stroke-width="1.2"/>'
            )
            out.append(
                f'<text x="{x1:.1f}" y="{(y1 + y2) / 2:.1f}" fill="#ffd54f" '
                'font-family="Arial,sans-serif" font-size="10" font-weight="bold" '
                f'text-anchor="middle" transform="rotate(-90 {x1:.1f} {(y1 + y2) / 2:.1f})">SLOT {sw_mm:g}mm</text>'
            )
        else:
            sx, sy = min(x1, x2), y1 - sw / 2
            out.append(
                f'<rect x="{sx:.1f}" y="{sy:.1f}" width="{abs(x2 - x1):.1f}" height="{sw:.1f}" '
                'fill="url(#slotStripe)" stroke="#ffd54f" stroke-width="1.2"/>'
            )
            out.append(
                f'<text x="{(x1 + x2) / 2:.1f}" y="{y1 + 4:.1f}" fill="#ffd54f" '
                'font-family="Arial,sans-serif" font-size="10" font-weight="bold" '
                f'text-anchor="middle">SLOT {sw_mm:g}mm</text>'
            )

    # 走线：先画 L4 Bottom，再半透明画 L1 Top，呈现叠层正负母排双层可视
    ordered_tracks = sorted(
        pcb_ir.get('tracks') or [],
        key=lambda tr: 1 if str(tr.get('layer', 'Top')).lower().startswith('top') else 0,
    )
    for tr in ordered_tracks:
        x1, y1 = pt(tr['x1_mm'], tr['y1_mm'])
        x2, y2 = pt(tr['x2_mm'], tr['y2_mm'])
        is_top = str(tr.get('layer', 'Top')).lower().startswith('top')
        col = TOP_COLOR if is_top else BOT_COLOR
        op = '0.74' if is_top else '0.88'
        sw = max(1.5, float(tr.get('width_mm', 0.3)) * scale)
        out.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{col}" stroke-width="{sw:.1f}" stroke-linecap="round" opacity="{op}"/>'
        )

    # 过孔
    for v in pcb_ir.get('vias') or []:
        vx, vy = pt(v['x_mm'], v['y_mm'])
        r_out = max(2.6, float(v.get('dia_mm', 0.8)) * scale / 2)
        r_in = max(1.2, float(v.get('drill_mm', 0.4)) * scale / 2)
        out.append(
            f'<circle cx="{vx:.1f}" cy="{vy:.1f}" r="{r_out:.1f}" '
            f'fill="{VIA_RING}" stroke="#263238" stroke-width="0.7"/>'
        )
        out.append(f'<circle cx="{vx:.1f}" cy="{vy:.1f}" r="{r_in:.1f}" fill="{VIA_HOLE}"/>')

    # 器件外框、焊盘示意、1脚圆点与位号
    for c in pcb_ir.get('components') or []:
        cx, cy = float(c.get('x_mm', 0.0)), float(c.get('y_mm', 0.0))
        cw, ch = float(c.get('width_mm', 6.0)), float(c.get('height_mm', 6.0))
        rx, ry = pt(cx - cw / 2, cy + ch / 2)
        rw, rh = cw * scale, ch * scale
        is_top = str(c.get('layer', 'Top')).lower().startswith('top')
        stroke = '#f5f7fa' if is_top else '#80d8ff'
        fill = '#243442' if is_top else '#1b2838'
        out.append(
            f'<rect x="{rx:.1f}" y="{ry:.1f}" width="{rw:.1f}" height="{rh:.1f}" rx="2" '
            f'fill="{fill}" fill-opacity="0.85" stroke="{stroke}" stroke-width="1.3"/>'
        )
        # 简易焊盘端头
        pw = min(rw * 0.22, 6.0)
        if rw >= 16:
            out.append(
                f'<rect x="{rx + 1.5:.1f}" y="{ry + rh * 0.28:.1f}" width="{pw:.1f}" '
                f'height="{rh * 0.44:.1f}" fill="#c5a059" opacity="0.75"/>'
            )
            out.append(
                f'<rect x="{rx + rw - pw - 1.5:.1f}" y="{ry + rh * 0.28:.1f}" width="{pw:.1f}" '
                f'height="{rh * 0.44:.1f}" fill="#c5a059" opacity="0.75"/>'
            )
        # 1 脚圆点方向标与位号（避免微小阻容重叠压字，仅在像素尺寸足够时绘制丝印位号）
        if rw >= 22 and rh >= 10:
            out.append(f'<circle cx="{rx + 5:.1f}" cy="{ry + 5:.1f}" r="2.2" fill="#ffd54f"/>')
            tx, ty = pt(cx, cy)
            fsize = 11 if rw >= 40 else 9
            out.append(
                f'<text x="{tx:.1f}" y="{ty + 3.5:.1f}" fill="#ffffff" '
                f'font-family="Consolas,monospace" font-size="{fsize:.1f}" font-weight="bold" '
                f'text-anchor="middle">{html.escape(str(c.get("ref", "")))}</text>'
            )

    # 高亮审板必改点（8 方位防碰撞徽章 + 细引导线）
    if review_report:
        placed_badges = []
        for f in review_report.get('findings') or []:
            if f.get('severity') != '必改' or not f.get('location'):
                continue
            fx, fy = pt(f['location'][0], f['location'][1])
            out.append(f'<circle cx="{fx:.1f}" cy="{fy:.1f}" r="18" fill="none" stroke="{ERR_RED}" stroke-width="3"/>')
            out.append(
                f'<circle cx="{fx:.1f}" cy="{fy:.1f}" r="24" fill="none" '
                f'stroke="{ERR_RED}" stroke-width="1.2" stroke-dasharray="4,3"/>'
            )
            bx1, by1, bx2, by2 = _place_badge(
                fx, fy, 30, 18, placed_badges, min_x=8, min_y=36, max_x=w_px - 8, max_y=h_px - 75
            )
            bcx, bcy = (bx1 + bx2) / 2, (by1 + by2) / 2
            out.append(
                f'<line x1="{fx:.1f}" y1="{fy:.1f}" x2="{bcx:.1f}" y2="{bcy:.1f}" '
                f'stroke="{ERR_RED}" stroke-width="1.3" opacity="0.85"/>'
            )
            out.append(f'<rect x="{bx1:.1f}" y="{by1:.1f}" width="30" height="18" rx="4" fill="{ERR_RED}"/>')
            out.append(
                f'<text x="{bcx:.1f}" y="{by1 + 13:.1f}" fill="#ffffff" '
                'font-family="Arial,sans-serif" font-size="11" font-weight="bold" '
                f'text-anchor="middle">#{f["id"]}</text>'
            )

    # 底部图例、4层叠层示意与免责声明
    ly = (bh + pad_t) * scale + 28
    lx = pad_l * scale
    legend_items = [
        (TOP_COLOR, 'L1 Top Copper'),
        (BOT_COLOR, 'L4 Bottom Copper'),
        (VIA_RING, 'Plated Via'),
        ('#ffd54f', 'Isolation Slot'),
        (ERR_RED, 'Must-Fix Finding'),
    ]
    ox = lx
    for col, label in legend_items:
        out.append(f'<rect x="{ox:.1f}" y="{ly:.1f}" width="18" height="10" rx="2" fill="{col}"/>')
        out.append(
            f'<text x="{ox + 24:.1f}" y="{ly + 9:.1f}" fill="#cfd8dc" '
            f'font-family="Arial,sans-serif" font-size="11">{label}</text>'
        )
        ox += 145

    # 右下角简易叠层框
    sx = w_px - pad_r * scale - 240
    out.append(
        f'<rect x="{sx:.1f}" y="{ly - 4:.1f}" width="240" height="62" rx="4" '
        'fill="#13202e" stroke="#455a64" stroke-width="1"/>'
    )
    out.append(
        f'<text x="{sx + 10:.1f}" y="{ly + 11:.1f}" fill="#ffd54f" '
        'font-family="Arial,sans-serif" font-size="10" font-weight="bold">'
        f'Stackup: {layers}L / {copper_oz:g}oz FR4 (TG170)</text>'
    )
    stack_cols = [('L1 Top', TOP_COLOR), ('L2 GND', '#66bb6a'), ('L3 PWR', '#ffa726'), ('L4 Bot', BOT_COLOR)]
    for i, (nm, cc) in enumerate(stack_cols):
        ry_bar = ly + 17 + i * 10
        out.append(f'<rect x="{sx + 10:.1f}" y="{ry_bar:.1f}" width="130" height="6" fill="{cc}"/>')
        out.append(
            f'<text x="{sx + 148:.1f}" y="{ry_bar + 6:.1f}" fill="#b0bec5" '
            f'font-family="Consolas,monospace" font-size="9">{nm}</text>'
        )

    out.append(
        f'<text x="{lx:.1f}" y="{ly + 48:.1f}" fill="#90a4ae" font-family="Arial,sans-serif" font-size="11">'
        'Portable PCB review preview (SVG) — not a native Altium PcbDoc export. '
        'DRC/review pass != ready for PCB fabrication or safety certification.</text>'
    )
    out.append('</svg>\n')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('\n'.join(out), encoding='utf-8')
    return {'render': str(target.resolve()), 'source': 'portable_pcb_svg', 'native_verified': False}


def render_pcb_png(pcb_ir, target, review_report=None, scale=6.0):
    """使用 Pillow 渲染工业级高清 PNG 预览；无 Pillow 时退回 SVG。"""
    target = Path(target)
    if not HAS_PIL:
        svg_path = target.with_suffix('.svg')
        return render_pcb_svg(pcb_ir, svg_path, review_report=review_report, scale=scale)

    board = pcb_ir.get('board') or {}
    bw = float(board.get('width_mm', 240.0))
    bh = float(board.get('height_mm', 140.0))
    layers = int(board.get('layers', 4))
    copper_oz = float(board.get('copper_oz', 2.0))
    pad_l, pad_t, pad_r, pad_b = 26.0, 26.0, 20.0, 44.0
    w_px = round((bw + pad_l + pad_r) * scale)
    h_px = round((bh + pad_t + pad_b) * scale)

    def pt(x, y):
        return (x + pad_l) * scale, (bh - y + pad_t) * scale

    img = Image.new('RGBA', (w_px, h_px), BOARD_BG)
    draw = ImageDraw.Draw(img, 'RGBA')
    f_title = _load_font(26)
    f_sub = _load_font(15)
    f_zone = _load_font(14)
    f_tick = _load_font(12)
    f_ref_lg = _load_font(14)
    f_ref_sm = _load_font(9)
    f_leg = _load_font(14)

    n_comp, n_tr, n_via, n_slot, n_err = _stats(pcb_ir, review_report)
    title = str(board.get('name', pcb_ir.get('name', 'PCB Layout Preview')))
    draw.text((pad_l * scale, 22), title, fill='#eceff1', font=f_title)
    meta_txt = (
        f'{bw:.0f}x{bh:.0f} mm | {layers}L / {copper_oz:g}oz | Parts {n_comp} | '
        f'Tracks {n_tr} | Vias {n_via} | Slots {n_slot} | Must-Fix {n_err}'
    )
    draw.text((w_px - pad_r * scale, 30), meta_txt, fill='#90a4ae', font=f_sub, anchor='ra')

    # 板框
    bx, by = pt(0, bh)
    draw.rectangle([bx, by, bx + bw * scale, by + bh * scale], fill=MASK_BG, outline=BORDER_GOLD, width=3)

    # 网格与标尺
    gx = 0
    while gx <= bw + 0.01:
        x1, y1 = pt(gx, bh)
        x2, y2 = pt(gx, 0)
        major = gx % 20 == 0
        draw.line([(x1, y1), (x2, y2)], fill=GRID_COLOR, width=2 if major else 1)
        draw.line([(x1, y1 - (10 if major else 5)), (x1, y1)], fill=RULER_TEXT, width=1)
        if major:
            draw.text((x1, y1 - 18), str(gx), fill=RULER_TEXT, font=f_tick, anchor='mm')
        gx += 10
    gy = 0
    while gy <= bh + 0.01:
        x1, y1 = pt(0, gy)
        x2, y2 = pt(bw, gy)
        major = gy % 20 == 0
        draw.line([(x1, y1), (x2, y2)], fill=GRID_COLOR, width=2 if major else 1)
        draw.line([(x1 - (10 if major else 5), y1), (x1, y1)], fill=RULER_TEXT, width=1)
        if major:
            draw.text((x1 - 15, y1), str(gy), fill=RULER_TEXT, font=f_tick, anchor='rm')
        gy += 10

    # 安装孔
    for mx, my in ((6, 6), (bw - 6, 6), (6, bh - 6), (bw - 6, bh - 6)):
        hx, hy = pt(mx, my)
        r_o, r_i = 3.6 * scale, 2.1 * scale
        draw.ellipse([hx - r_o, hy - r_o, hx + r_o, hy + r_o], fill='#c5a059', outline='#222')
        draw.ellipse([hx - r_i, hy - r_i, hx + r_i, hy + r_i], fill=BOARD_BG)

    # 顶边散热冷板安装带示意（TI TIDA-01604 / PMP22650 工业布局规范）
    hx1, hy1 = pt(60, bh)
    hx2, hy2 = pt(232, bh - 4.5)
    draw.rectangle([hx1, hy1, hx2, hy2], fill=(144, 164, 174, 150), outline='#cfd8dc', width=1)
    draw.text(
        ((hx1 + hx2) / 2, (hy1 + hy2) / 2),
        'HEATSINK / COLD PLATE EDGE (12x SiC MOSFET)' if bw > 250 else 'HEATSINK / COLD PLATE EDGE',
        fill='#0d1520',
        font=f_tick,
        anchor='mm',
    )

    # 功能区
    for z in pcb_ir.get('zones') or []:
        x1, y1, x2, y2 = z['rect_mm']
        px1, py1 = pt(min(x1, x2), max(y1, y2))
        px2, py2 = pt(max(x1, x2), min(y1, y2))
        fill_hex, stroke = ZONE_COLORS_HEX.get(z.get('isolation_zone', ''), ('#263238', '#90a4ae'))
        rgb = tuple(int(fill_hex[i : i + 2], 16) for i in (1, 3, 5))
        draw.rectangle([px1, py1, px2, py2], fill=(*rgb, 115), outline=stroke, width=2)
        draw.text((px1 + 10, py1 + 8), str(z.get('name', '')), fill=stroke, font=f_zone)

    # 隔离器件 / 变压器底部 Keepout 禁布区警示带
    for c in pcb_ir.get('components') or []:
        if str(c.get('role', '')).lower() not in ('isolator', 'transformer'):
            continue
        cx, cy = float(c.get('x_mm', 0.0)), float(c.get('y_mm', 0.0))
        cw, ch = float(c.get('width_mm', 8.0)), float(c.get('height_mm', 8.0))
        kx1, ky1 = pt(cx - cw * 0.25, cy + ch * 0.48)
        kx2, ky2 = pt(cx + cw * 0.25, cy - ch * 0.48)
        draw.rectangle([kx1, ky1, kx2, ky2], fill=(255, 213, 79, 55), outline='#ffd54f', width=1)

    # 隔离槽（斑马斜纹）
    for slot in pcb_ir.get('slots') or []:
        x1, y1 = pt(slot['x1_mm'], slot['y1_mm'])
        x2, y2 = pt(slot['x2_mm'], slot['y2_mm'])
        sw_mm = float(slot.get('width_mm', 2.5))
        sw = max(10.0, sw_mm * scale)
        if abs(x1 - x2) < 1.0:
            sx1, sy1, sx2, sy2 = x1 - sw / 2, min(y1, y2), x1 + sw / 2, max(y1, y2)
            draw.rectangle([sx1, sy1, sx2, sy2], fill='#111111', outline='#ffd54f', width=2)
            yy = sy1
            while yy < sy2 - 4:
                draw.polygon(
                    [(sx1 + 1, yy), (sx2 - 1, yy + 6), (sx2 - 1, min(sy2, yy + 14)), (sx1 + 1, min(sy2, yy + 8))],
                    fill='#ffd54f',
                )
                yy += 18
            draw.rectangle(
                [x1 - 54, (sy1 + sy2) / 2 - 14, x1 + 54, (sy1 + sy2) / 2 + 14],
                fill='#111111',
                outline='#ffd54f',
                width=2,
            )
            draw.text((x1, (sy1 + sy2) / 2), f'SLOT {sw_mm:g}mm', fill='#ffd54f', font=f_tick, anchor='mm')
        else:
            sx1, sy1, sx2, sy2 = min(x1, x2), y1 - sw / 2, max(x1, x2), y1 + sw / 2
            draw.rectangle([sx1, sy1, sx2, sy2], fill='#111111', outline='#ffd54f', width=2)
            draw.text(((sx1 + sx2) / 2, y1), f'SLOT {sw_mm:g}mm', fill='#ffd54f', font=f_tick, anchor='mm')

    # 走线：先画 L4 Bottom，再半透明叠加 L1 Top（清楚呈现正负叠层母排）
    ordered_tracks = sorted(
        pcb_ir.get('tracks') or [],
        key=lambda tr: 1 if str(tr.get('layer', 'Top')).lower().startswith('top') else 0,
    )
    track_overlay = Image.new('RGBA', (w_px, h_px), (0, 0, 0, 0))
    tdraw = ImageDraw.Draw(track_overlay, 'RGBA')
    for tr in ordered_tracks:
        x1, y1 = pt(tr['x1_mm'], tr['y1_mm'])
        x2, y2 = pt(tr['x2_mm'], tr['y2_mm'])
        is_top = str(tr.get('layer', 'Top')).lower().startswith('top')
        rgb = (255, 82, 82, 185) if is_top else (64, 196, 255, 225)
        sw = max(2, round(float(tr.get('width_mm', 0.3)) * scale))
        target_d = tdraw if is_top else draw
        target_d.line([(x1, y1), (x2, y2)], fill=rgb, width=sw)
        r = sw / 2
        for cx, cy in ((x1, y1), (x2, y2)):
            target_d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=rgb)
    img.alpha_composite(track_overlay)
    draw = ImageDraw.Draw(img, 'RGBA')

    # 过孔
    for v in pcb_ir.get('vias') or []:
        vx, vy = pt(v['x_mm'], v['y_mm'])
        r_out = max(3.5, float(v.get('dia_mm', 0.8)) * scale / 2)
        r_in = max(1.6, float(v.get('drill_mm', 0.4)) * scale / 2)
        draw.ellipse([vx - r_out, vy - r_out, vx + r_out, vy + r_out], fill=VIA_RING, outline='#263238')
        draw.ellipse([vx - r_in, vy - r_in, vx + r_in, vy + r_in], fill=VIA_HOLE)

    # 器件
    for c in pcb_ir.get('components') or []:
        cx, cy = float(c.get('x_mm', 0.0)), float(c.get('y_mm', 0.0))
        cw, ch = float(c.get('width_mm', 6.0)), float(c.get('height_mm', 6.0))
        rx1, ry1 = pt(cx - cw / 2, cy + ch / 2)
        rx2, ry2 = pt(cx + cw / 2, cy - ch / 2)
        is_top = str(c.get('layer', 'Top')).lower().startswith('top')
        stroke = '#f5f7fa' if is_top else '#80d8ff'
        fill = (36, 52, 66, 220) if is_top else (27, 40, 56, 220)
        draw.rounded_rectangle([rx1, ry1, rx2, ry2], radius=3, fill=fill, outline=stroke, width=2)
        if rx2 - rx1 >= 34:
            pw = min((rx2 - rx1) * 0.16, 8.0)
            draw.rectangle([rx1 + 2, ry1 + (ry2 - ry1) * 0.28, rx1 + 2 + pw, ry1 + (ry2 - ry1) * 0.72], fill='#c5a059')
            draw.rectangle([rx2 - 2 - pw, ry1 + (ry2 - ry1) * 0.28, rx2 - 2, ry1 + (ry2 - ry1) * 0.72], fill='#c5a059')
        if (rx2 - rx1) >= 28:
            draw.ellipse([rx1 + 4, ry1 + 4, rx1 + 9, ry1 + 9], fill='#ffd54f')
        if (rx2 - rx1) >= 22 and (ry2 - ry1) >= 10:
            tx, ty = pt(cx, cy)
            fnt = f_ref_lg if (rx2 - rx1) >= 48 else f_ref_sm
            draw.text((tx, ty), str(c.get('ref', '')), fill='#ffffff', font=fnt, anchor='mm')

    # 高亮审板必改点（防碰撞避开红圈本身，引导线从外圈边缘连至徽章）
    if review_report:
        must_items = [
            f for f in (review_report.get('findings') or []) if f.get('severity') == '必改' and f.get('location')
        ]
        avoid_circles = [
            (pt(f['location'][0], f['location'][1])[0], pt(f['location'][0], f['location'][1])[1], 24)
            for f in must_items
        ]
        placed_badges = []
        for f in must_items:
            fx, fy = pt(f['location'][0], f['location'][1])
            draw.ellipse([fx - 22, fy - 22, fx + 22, fy + 22], outline=ERR_RED, width=4)
            draw.ellipse([fx - 30, fy - 30, fx + 30, fy + 30], outline=ERR_RED, width=2)
            bx1, by1, bx2, by2 = _place_badge(
                fx,
                fy,
                38,
                24,
                placed_badges,
                avoid_circles=avoid_circles,
                min_x=10,
                min_y=52,
                max_x=w_px - 10,
                max_y=h_px - 95,
            )
            bcx, bcy = (bx1 + bx2) / 2, (by1 + by2) / 2
            dist = max(((bcx - fx) ** 2 + (bcy - fy) ** 2) ** 0.5, 1.0)
            sx_l = fx + (bcx - fx) / dist * 22.0
            sy_l = fy + (bcy - fy) / dist * 22.0
            draw.line([(sx_l, sy_l), (bcx, bcy)], fill=ERR_RED, width=2)
            draw.rounded_rectangle([bx1, by1, bx2, by2], radius=5, fill=ERR_RED)
            draw.text((bcx, bcy), f'#{f["id"]}', fill='#ffffff', font=f_leg, anchor='mm')

    # 底部图例与叠层框
    ly = (bh + pad_t) * scale + 32
    lx = pad_l * scale
    ox = lx
    for col, label in (
        (TOP_COLOR, 'L1 Top Copper'),
        (BOT_COLOR, 'L4 Bottom Copper'),
        (VIA_RING, 'Plated Via'),
        ('#ffd54f', 'Isolation Slot'),
        (ERR_RED, 'Must-Fix Finding'),
    ):
        draw.rounded_rectangle([ox, ly + 2, ox + 22, ly + 16], radius=3, fill=col)
        draw.text((ox + 30, ly + 1), label, fill='#cfd8dc', font=f_leg)
        ox += 178

    sx = w_px - pad_r * scale - 320
    draw.rounded_rectangle([sx, ly - 8, sx + 320, ly + 88], radius=6, fill='#13202e', outline='#455a64', width=2)
    draw.text((sx + 14, ly + 2), f'Stackup: {layers}L / {copper_oz:g}oz FR4 (TG170)', fill='#ffd54f', font=f_tick)
    for i, (nm, cc) in enumerate(
        (('L1 Top', TOP_COLOR), ('L2 GND', '#66bb6a'), ('L3 PWR', '#ffa726'), ('L4 Bot', BOT_COLOR))
    ):
        ry_bar = ly + 24 + i * 15
        draw.rectangle([sx + 14, ry_bar, sx + 184, ry_bar + 8], fill=cc)
        draw.text((sx + 196, ry_bar - 2), nm, fill='#b0bec5', font=f_tick)

    draw.text(
        (lx, ly + 56),
        'Portable PCB review preview (PNG) — not a native Altium PcbDoc export. '
        'Review pass != ready for PCB fab or safety certification.',
        fill='#90a4ae',
        font=f_tick,
    )

    target.parent.mkdir(parents=True, exist_ok=True)
    img.convert('RGB').save(target, 'PNG')
    return {'render': str(target.resolve()), 'source': 'portable_pcb_png', 'native_verified': False}
