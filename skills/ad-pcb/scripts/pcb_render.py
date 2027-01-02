"""工业级 PCB 工程图预览（GB/T 6988.1-2024 / IEC 61082-1 / IPC-2614 风格）：SVG + Pillow PNG 同源渲染。

图纸要素：
- 白底工程图纸、外框 + 内框 + 分区参考坐标（A–D / 1–6）
- 右下角标准化标题栏（Title / Board Size / Layers & Copper / Units: mm / Status: Portable Review Preview）
- 板框轮廓尺寸线（280 mm / 160 mm）与 10 mm 毫米刻度标尺
- 5 大功能区浅色分区、隔离挖槽（SLOT）、器件旋转、焊盘与 1 脚方向标
- 隔离器件 / 变压器底部 Keepout 警示带（斜纹叠加在器件之上，绝不被不透明器件框盖住）
- 丝印位号带白色描边光晕并自动避让（不压走线 / 过孔，不互叠、不出图框）
- 审板必改点红圈双环 + #ID 徽章高亮、底部图例与叠层说明

底线：本输出为便携审板预览，不是 Altium Designer 原生 PcbDoc 导出。
"""

import html
import math
from pathlib import Path
import re

import font_support

try:
    import PIL  # noqa: F401

    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    from canvas import FOURK_WIDTH, PNG_DPI_DEFAULT, SVG_FAMILIES, pil_font
except ImportError:  # pragma: no cover - canvas 与 pcb_render 同目录
    SVG_FAMILIES = {'sans': 'Arial, Helvetica, sans-serif'}
    PNG_DPI_DEFAULT = 96
    FOURK_WIDTH = 3840

    def pil_font(size, family='sans', text=''):
        from PIL import ImageFont

        return ImageFont.load_default()


ZONE_COLORS_HEX = {
    'AC_IN': ('#FEF3C7', '#B45309'),
    'PRI_HV': ('#FEE2E2', '#B91C1C'),
    'BARRIER': ('#FEF9C3', '#A16207'),
    'SEC_HV': ('#DBEAFE', '#1D4ED8'),
    'LV_CTRL': ('#DCFCE7', '#15803D'),
    'PE': ('#E5E7EB', '#4B5563'),
}

PAPER = '#FFFFFF'
INK = '#0F172A'
FRAME = '#1F2937'
BOARD_FILL = '#FCFDFE'
BOARD_EDGE = '#111827'
GRID_COLOR = '#E2E8F0'
GRID_MAJOR = '#CBD5E1'
RULER_TEXT = '#475569'
TOP_COLOR = '#DC2626'
BOT_COLOR = '#1D4ED8'
VIA_RING = '#B45309'
VIA_HOLE = '#FFFFFF'
ERR_RED = '#DC2626'
DIM_COLOR = '#334155'
KEEPOUT_FILL = '#F59E0B'
KEEPOUT_EDGE = '#B45309'
KEEPOUT_HATCH = '#D97706'

_SANS = SVG_FAMILIES.get('sans', 'Arial, Helvetica, sans-serif')


def _load_font(size, text=''):
    if not HAS_PIL:
        return None
    return pil_font(max(6, round(size)), 'sans', text)


def _text_w(text, size):
    """估算文字像素宽度（偏保守，供位号避让用）：CJK 约 1.0 em，大写 0.68 em，数字 0.58 em，小写 0.54 em。"""
    total = 0.0
    for ch in str(text):
        o = ord(ch)
        if o > 0x2E80:
            total += 1.0
        elif ch.isupper():
            total += 0.68
        elif ch.isdigit():
            total += 0.58
        elif ch.islower():
            total += 0.54
        else:
            total += 0.5
    return total * size


def _seg_hits_rect(p1, p2, box):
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


def _hatch_segments(x1, y1, x2, y2, step):
    """矩形内 45° 斜纹线段（y = x + c 裁剪到矩形）。"""
    segs = []
    c = (x1 - y2) + step * 0.5
    while c < (x2 - y1):
        lo = max(x1, y1 - c)
        hi = min(x2, y2 - c)
        if hi - lo > 0.5:
            segs.append(((lo, lo + c), (hi, hi + c)))
        c += step
    return segs


def _place_badge(fx, fy, bw_px, bh_px, placed, avoid_circles=(), min_x=10, min_y=10, max_x=1400, max_y=1000, unit=1.0):
    """为审板必改点选择不与已有徽章及其他红圈重叠的多圈候选框。"""
    u = unit
    candidates = [
        (36 * u, -bh_px / 2),
        (-36 * u - bw_px, -bh_px / 2),
        (-bw_px / 2, -36 * u - bh_px),
        (-bw_px / 2, 36 * u),
        (34 * u, -34 * u - bh_px),
        (34 * u, 34 * u),
        (-34 * u - bw_px, -34 * u - bh_px),
        (-34 * u - bw_px, 34 * u),
        (68 * u, -bh_px / 2),
        (-68 * u - bw_px, -bh_px / 2),
        (-bw_px / 2, -68 * u - bh_px),
        (-bw_px / 2, 68 * u),
        (62 * u, -56 * u - bh_px),
        (62 * u, 56 * u),
        (-62 * u - bw_px, -56 * u - bh_px),
        (-62 * u - bw_px, 56 * u),
    ]

    def hits_circle(rect):
        rx1, ry1, rx2, ry2 = rect
        for cx, cy, cr in avoid_circles:
            nx = max(rx1, min(cx, rx2))
            ny = max(ry1, min(cy, ry2))
            if (nx - cx) ** 2 + (ny - cy) ** 2 < (cr + 3 * u) ** 2:
                return True
        return False

    pad = 3 * u
    for dx, dy in candidates:
        x1 = max(min_x, min(max_x - bw_px, fx + dx))
        y1 = max(min_y, min(max_y - bh_px, fy + dy))
        rect = (x1, y1, x1 + bw_px, y1 + bh_px)
        if not hits_circle(rect) and not any(
            not (rect[2] + pad < r[0] or rect[0] - pad > r[2] or rect[3] + pad < r[1] or rect[1] - pad > r[3])
            for r in placed
        ):
            placed.append(rect)
            return rect
    idx = len(placed)
    x1 = max(min_x, min(max_x - bw_px, fx + 40 * u))
    y1 = max(min_y, min(max_y - bh_px, fy - bh_px / 2 + (idx % 6) * (bh_px + 6 * u)))
    rect = (x1, y1, x1 + bw_px, y1 + bh_px)
    placed.append(rect)
    return rect


def _slot_label_box(offset, mid_x, mid_y, ux, uy, half_len, half_thk):
    """沿槽方向偏移 offset 像素后的标签包围盒 (cx, cy, (x1, y1, x2, y2))。"""
    cx = mid_x + ux * offset
    cy = mid_y + uy * offset
    ex = abs(ux) * half_len + abs(uy) * half_thk
    ey = abs(uy) * half_len + abs(ux) * half_thk
    return cx, cy, (cx - ex, cy - ey, cx + ex, cy + ey)


def _box_covered_by_comps(box, comp_boxes, margin):
    """标签框是否落入任一器件外框（含 margin 余量）。"""
    for _c, cbox, _cx, _cy in comp_boxes:
        if not (
            box[2] + margin < cbox[0]
            or box[0] - margin > cbox[2]
            or box[3] + margin < cbox[1]
            or box[1] - margin > cbox[3]
        ):
            return True
    return False


def _stats(pcb_ir, review_report):
    comps = pcb_ir.get('components') or []
    tracks = pcb_ir.get('tracks') or []
    vias = pcb_ir.get('vias') or []
    slots = pcb_ir.get('slots') or []
    must_fix = 0
    if review_report:
        must_fix = sum(1 for f in (review_report.get('findings') or []) if f.get('severity') == '必改')
    return len(comps), len(tracks), len(vias), len(slots), must_fix


def _comp_dims(c):
    """返回器件原始外框尺寸与归一化旋转角（未交换宽高；90°/270° 的宽高交换由绘制处处理）。"""
    cw = float(c.get('width_mm', 6.0)) or 6.0
    ch = float(c.get('height_mm', 6.0)) or 6.0
    rot = float(c.get('rotation', 0.0) or 0.0) % 360.0
    return cw, ch, rot


def _rescale_scene(scene, factor, size):
    """把场景的坐标、线宽、字号与虚线比例整体乘 factor，并把输出尺寸定为 size。"""

    def style(st):
        out = dict(st)
        for key in ('sw', 'size', 'rx'):
            if isinstance(out.get(key), (int, float)):
                out[key] = out[key] * factor
        if isinstance(out.get('dash'), (list, tuple)):
            out['dash'] = tuple(v * factor for v in out['dash'])
        return out

    items = []
    for prim in scene['items']:
        kind = prim[0]
        if kind in ('rect', 'line'):
            _, x1, y1, x2, y2, st = prim
            items.append((kind, x1 * factor, y1 * factor, x2 * factor, y2 * factor, style(st)))
        elif kind == 'circle':
            _, cx, cy, r, st = prim
            items.append((kind, cx * factor, cy * factor, r * factor, style(st)))
        elif kind == 'poly':
            _, pts, st = prim
            items.append((kind, [(x * factor, y * factor) for x, y in pts], style(st)))
        elif kind == 'text':
            _, x, y, text, st = prim
            items.append((kind, x * factor, y * factor, text, style(st)))
        elif kind == 'rottext':
            _, cx, cy, text, st = prim
            items.append((kind, cx * factor, cy * factor, text, style(st)))
        else:
            items.append(prim)
    out = dict(scene)
    out.update(size=size, items=items, unit=scene.get('unit', 1.0) * factor, scale=scene.get('scale', 1.0) * factor)
    return out


def _fourk_scene(pcb_ir, review_report, base_scale, target_width=FOURK_WIDTH):
    """--4k：先按比例迭代求出接近 3840 宽的图纸尺寸，再整体线性归一，宽度严格等于 target_width。"""
    scale = float(base_scale)
    scene = _build_scene(pcb_ir, review_report, scale)
    width, height = scene['size']
    for _ in range(4):
        if width == target_width or width <= 0:
            break
        scale = scale * target_width / width
        rebuilt = _build_scene(pcb_ir, review_report, scale)
        if rebuilt['size'][0] == width:
            break
        scene = rebuilt
        width, height = scene['size']
    if width == target_width:
        return scene
    factor = target_width / width
    return _rescale_scene(scene, factor, (target_width, max(1, round(height * factor))))


def _build_scene(pcb_ir, review_report, scale):
    """把 PCB IR 转为同源矢量图元场景（像素坐标），供 SVG 与 PNG 两套后端共用。"""
    board = pcb_ir.get('board') or {}
    bw = float(board.get('width_mm', 240.0))
    bh = float(board.get('height_mm', 140.0))
    origin_x = float(board.get('origin_x_mm', board.get('min_x_mm', 0.0)) or 0.0)
    origin_y = float(board.get('origin_y_mm', board.get('min_y_mm', 0.0)) or 0.0)
    layers = int(board.get('layers', 4))
    copper_oz = float(board.get('copper_oz', 2.0))
    comps = pcb_ir.get('components') or []
    tracks = pcb_ir.get('tracks') or []
    vias = pcb_ir.get('vias') or []
    slots = pcb_ir.get('slots') or []
    zones = pcb_ir.get('zones') or []
    n_comp, n_tr, n_via, n_slot, n_err = _stats(pcb_ir, review_report)
    title = str(
        board.get('name') or (pcb_ir.get('meta') or {}).get('name') or pcb_ir.get('name') or 'PCB Layout Preview'
    )

    S = float(scale)
    k = max(0.5, S / 5.0)  # 版面元素缩放系数（以 5 px/mm 为基准）
    outer = round(10 * k)
    fin = round(26 * k)
    pad_left = round(80 * k)
    pad_top = round(36 * k)
    pad_right = round(28 * k)
    pad_bottom = round(68 * k)
    title_w = round(372 * k)
    title_h = round(112 * k)
    min_w = round(900 * k)

    bw_px = bw * S
    bh_px = bh * S
    page_w = int(math.ceil(max(fin * 2 + pad_left + bw_px + pad_right, min_w)))
    band_top = int(round(fin + pad_top + bh_px + pad_bottom))
    page_h = int(round(band_top + title_h + fin))
    bx0 = fin + pad_left
    by0 = fin + pad_top

    def pt(x, y):
        return bx0 + (x - origin_x) * S, by0 + (bh - (y - origin_y)) * S

    items = []

    # ---------------- 图纸外框 + 分区参考坐标（列 1–6 / 行 A–D） ----------------
    items.append(('rect', outer, outer, page_w - outer, page_h - outer, {'stroke': FRAME, 'sw': 2.2 * k, 'fill': None}))
    items.append(('rect', fin, fin, page_w - fin, page_h - fin, {'stroke': FRAME, 'sw': 1.2 * k, 'fill': None}))
    nx, ny = 6, 4
    xs = [fin + (page_w - 2 * fin) * i / nx for i in range(nx + 1)]
    ys = [fin + (page_h - 2 * fin) * j / ny for j in range(ny + 1)]
    for i in range(1, nx):
        items.append(('line', xs[i], outer, xs[i], fin, {'stroke': FRAME, 'sw': 0.9 * k}))
        items.append(('line', xs[i], page_h - fin, xs[i], page_h - outer, {'stroke': FRAME, 'sw': 0.9 * k}))
    for i in range(nx):
        label = str(i + 1)
        cx = (xs[i] + xs[i + 1]) / 2
        items.append(
            ('text', cx, (outer + fin) / 2, label, {'size': 10 * k, 'fill': FRAME, 'anchor': 'middle', 'vcenter': True})
        )
        items.append(
            (
                'text',
                cx,
                page_h - (outer + fin) / 2,
                label,
                {'size': 10 * k, 'fill': FRAME, 'anchor': 'middle', 'vcenter': True},
            )
        )
    for j in range(1, ny):
        items.append(('line', outer, ys[j], fin, ys[j], {'stroke': FRAME, 'sw': 0.9 * k}))
        items.append(('line', page_w - fin, ys[j], page_w - outer, ys[j], {'stroke': FRAME, 'sw': 0.9 * k}))
    for j in range(ny):
        label = chr(ord('A') + j)
        cy = (ys[j] + ys[j + 1]) / 2
        items.append(
            ('text', (outer + fin) / 2, cy, label, {'size': 10 * k, 'fill': FRAME, 'anchor': 'middle', 'vcenter': True})
        )
        items.append(
            (
                'text',
                page_w - (outer + fin) / 2,
                cy,
                label,
                {'size': 10 * k, 'fill': FRAME, 'anchor': 'middle', 'vcenter': True},
            )
        )

    # ---------------- 板框、网格与毫米标尺 ----------------
    items.append(
        ('rect', bx0, by0, bx0 + bw_px, by0 + bh_px, {'fill': BOARD_FILL, 'stroke': BOARD_EDGE, 'sw': 2.0 * k})
    )
    gx = 0.0
    while gx <= bw + 1e-6:
        px = bx0 + gx * S
        major = abs(gx % 20.0) < 1e-6
        items.append(
            (
                'line',
                px,
                by0,
                px,
                by0 + bh_px,
                {'stroke': GRID_MAJOR if major else GRID_COLOR, 'sw': (1.0 if major else 0.7) * k},
            )
        )
        gx += 10.0
    gy = 0.0
    while gy <= bh + 1e-6:
        py = by0 + bh_px - gy * S
        major = abs(gy % 20.0) < 1e-6
        items.append(
            (
                'line',
                bx0,
                py,
                bx0 + bw_px,
                py,
                {'stroke': GRID_MAJOR if major else GRID_COLOR, 'sw': (1.0 if major else 0.7) * k},
            )
        )
        gy += 10.0
    # 毫米刻度（板框上方与左侧）
    gx = 0.0
    while gx <= bw + 1e-6:
        px = bx0 + gx * S
        major = abs(gx % 20.0) < 1e-6
        items.append(('line', px, by0 - (5.5 if major else 3.0) * k, px, by0, {'stroke': RULER_TEXT, 'sw': 0.9 * k}))
        if major and gx > 0.01:
            items.append(
                (
                    'text',
                    px,
                    by0 - 12 * k,
                    f'{origin_x + gx:.0f}',
                    {'size': 9 * k, 'fill': RULER_TEXT, 'anchor': 'middle', 'vcenter': True},
                )
            )
        gx += 10.0
    gy = 0.0
    while gy <= bh + 1e-6:
        py = by0 + bh_px - gy * S
        major = abs(gy % 20.0) < 1e-6
        items.append(('line', bx0 - (5.5 if major else 3.0) * k, py, bx0, py, {'stroke': RULER_TEXT, 'sw': 0.9 * k}))
        if major and gy > 0.01:
            label_y = py
            if abs(gy - bh) < 1e-6:
                # 顶边（如 160）下移，避开 y = by0 的水平尺寸界线横穿数字
                label_y = py + 8 * k
            items.append(
                (
                    'text',
                    bx0 - 8 * k,
                    label_y,
                    f'{origin_y + gy:.0f}',
                    {'size': 9 * k, 'fill': RULER_TEXT, 'anchor': 'end', 'vcenter': True},
                )
            )
        gy += 10.0

    # ---------------- 尺寸线（板宽 / 板高） ----------------
    y_dim = by0 + bh_px + round(30 * k)
    for xe in (bx0, bx0 + bw_px):
        items.append(('line', xe, by0 + bh_px + 4 * k, xe, y_dim + 6 * k, {'stroke': DIM_COLOR, 'sw': 0.8 * k}))
    items.append(('line', bx0, y_dim, bx0 + bw_px, y_dim, {'stroke': DIM_COLOR, 'sw': 1.0 * k}))
    a, b = 8 * k, 2.8 * k
    items.append(
        (
            'poly',
            [(bx0, y_dim), (bx0 + a, y_dim - b), (bx0 + a, y_dim + b)],
            {'fill': DIM_COLOR, 'stroke': None, 'sw': 0},
        )
    )
    items.append(
        (
            'poly',
            [(bx0 + bw_px, y_dim), (bx0 + bw_px - a, y_dim - b), (bx0 + bw_px - a, y_dim + b)],
            {'fill': DIM_COLOR, 'stroke': None, 'sw': 0},
        )
    )
    items.append(
        (
            'text',
            bx0 + bw_px / 2,
            y_dim - 10 * k,
            f'{bw:g} mm',
            {'size': 11 * k, 'fill': INK, 'anchor': 'middle', 'bold': True, 'vcenter': True},
        )
    )

    x_dim = bx0 - round(46 * k)
    for ye in (by0, by0 + bh_px):
        items.append(('line', bx0 - 4 * k, ye, x_dim - 6 * k, ye, {'stroke': DIM_COLOR, 'sw': 0.8 * k}))
    items.append(('line', x_dim, by0, x_dim, by0 + bh_px, {'stroke': DIM_COLOR, 'sw': 1.0 * k}))
    items.append(
        (
            'poly',
            [(x_dim, by0), (x_dim - b, by0 + a), (x_dim + b, by0 + a)],
            {'fill': DIM_COLOR, 'stroke': None, 'sw': 0},
        )
    )
    items.append(
        (
            'poly',
            [(x_dim, by0 + bh_px), (x_dim - b, by0 + bh_px - a), (x_dim + b, by0 + bh_px - a)],
            {'fill': DIM_COLOR, 'stroke': None, 'sw': 0},
        )
    )
    items.append(
        (
            'rottext',
            x_dim - 10 * k,
            by0 + bh_px / 2,
            f'{bh:g} mm',
            {'size': 11 * k, 'fill': INK, 'bold': True, 'angle': -90},
        )
    )

    # ---------------- 功能分区 ----------------
    for z in zones:
        if 'rect_mm' not in z:
            continue
        x1, y1, x2, y2 = z['rect_mm']
        px1, py1 = pt(min(x1, x2), max(y1, y2))
        px2, py2 = pt(max(x1, x2), min(y1, y2))
        fill, stroke = ZONE_COLORS_HEX.get(z.get('isolation_zone', ''), ('#F1F5F9', '#64748B'))
        items.append(
            ('rect', px1, py1, px2, py2, {'fill': fill, 'stroke': stroke, 'sw': 1.2 * k, 'dash': (6 * k, 3.5 * k)})
        )
        items.append(
            (
                'text',
                px1 + 5 * k,
                py1 + 10 * k,
                str(z.get('name', '')),
                {'size': 9.5 * k, 'fill': stroke, 'anchor': 'start', 'bold': True, 'vcenter': True},
            )
        )

    # ---------------- 覆铜区域（KiCad / AD filled_polygon 浅色半透明渲染） ----------------
    for cz in pcb_ir.get('copper_zones') or []:
        lay_l = str(cz.get('layer', 'Top')).lower()
        fill_c = '#FCA5A5' if lay_l.startswith('top') else ('#93C5FD' if lay_l.startswith('bot') else '#CBD5E1')
        stroke_c = '#DC2626' if lay_l.startswith('top') else ('#2563EB' if lay_l.startswith('bot') else '#64748B')
        polys = cz.get('polygons') or []
        if polys:
            for pl in polys:
                if len(pl) >= 3:
                    wpts = [pt(px, py) for px, py in pl]
                    items.append(('poly', wpts, {'fill': fill_c, 'opacity': 0.16, 'stroke': stroke_c, 'sw': 0.6 * k}))
        elif isinstance(cz.get('bbox_mm'), (list, tuple)) and len(cz['bbox_mm']) == 4:
            zx1, zy1, zx2, zy2 = cz['bbox_mm']
            px1, py1 = pt(min(zx1, zx2), max(zy1, zy2))
            px2, py2 = pt(max(zx1, zx2), min(zy1, zy2))
            items.append(
                ('rect', px1, py1, px2, py2, {'fill': fill_c, 'opacity': 0.16, 'stroke': stroke_c, 'sw': 0.6 * k})
            )

    # ---------------- 顶边散热冷板安装带示意（仅显式声明或含大功率 MOSFET 的 >=200mm 功率板显示） ----------------
    mos_count = sum(1 for c in comps if str(c.get('role', '')).lower() == 'mosfet')
    if board.get('heatsink_edge') or (bw >= 200 and bh >= 80 and mos_count > 0):
        x_start = min(60.0, bw * 0.15)
        x_end = max(x_start + 20.0, min(232.0, bw - 8.0))
        hx1, hy1 = pt(origin_x + x_start, origin_y + bh)
        hx2, hy2 = pt(origin_x + x_end, origin_y + bh - 4.5)
        items.append(
            (
                'rect',
                hx1,
                hy1,
                hx2,
                hy2,
                {'fill': '#CBD5E1', 'opacity': 0.55, 'stroke': '#64748B', 'sw': 1.0 * k, 'dash': (4 * k, 3 * k)},
            )
        )
        hs_text = f'HEATSINK / COLD PLATE EDGE ({mos_count}x SiC MOSFET)' if bw > 250 else 'HEATSINK / COLD PLATE EDGE'
        items.append(
            (
                'text',
                (hx1 + hx2) / 2,
                (hy1 + hy2) / 2,
                hs_text,
                {'size': 8.5 * k, 'fill': '#0F172A', 'anchor': 'middle', 'bold': True, 'vcenter': True},
            )
        )

    # ---------------- 隔离器件 / 变压器底部 Keepout 禁布带（支持任意旋转角） ----------------
    barriers = [c for c in comps if str(c.get('role', '')).lower() in ('isolator', 'transformer')]
    keepout_polys = []
    for c in barriers:
        cx, cy = float(c.get('x_mm', 0.0)), float(c.get('y_mm', 0.0))
        cw, ch, rot = _comp_dims(c)
        rad = math.radians(rot)
        ca, sa = math.cos(rad), math.sin(rad)
        kw, kh = cw * 0.25, ch * 0.45
        poly = [
            pt(cx + dx * ca - dy * sa, cy + dx * sa + dy * ca)
            for dx, dy in ((-kw, kh), (kw, kh), (kw, -kh), (-kw, -kh))
        ]
        keepout_polys.append(poly)

    # ---------------- 隔离挖槽（支持垂直、水平与斜向/微倾槽） ----------------
    # 槽标签几何先记下来，等器件外框算完后统一放置并避让（避免被 T2 等器件盖住）
    slot_label_specs = []
    for slot in slots:
        x1, y1 = pt(slot['x1_mm'], slot['y1_mm'])
        x2, y2 = pt(slot['x2_mm'], slot['y2_mm'])
        sw_mm = float(slot.get('width_mm', 2.5))
        sw = max(6.0 * k, sw_mm * S)
        sdx, sdy = x2 - x1, y2 - y1
        slen = math.hypot(sdx, sdy)
        if slen < 1e-6:
            continue
        nx_s, ny_s = -sdy / slen * (sw / 2), sdx / slen * (sw / 2)
        spoly = [(x1 + nx_s, y1 + ny_s), (x2 + nx_s, y2 + ny_s), (x2 - nx_s, y2 - ny_s), (x1 - nx_s, y1 - ny_s)]
        ang_deg = math.degrees(math.atan2(sdy, sdx))
        if abs(ang_deg) > 90:
            ang_deg -= 180 if ang_deg > 0 else -180
        items.append(('poly', spoly, {'fill': '#111827', 'stroke': KEEPOUT_EDGE, 'sw': 1.2 * k}))
        step = max(4.0 * k, sw * 0.9)
        pos = 0.0
        ux_s, uy_s = sdx / slen, sdy / slen
        while pos < slen - 1.0:
            p_end = min(slen, pos + step * 0.6)
            ha = (x1 + ux_s * pos - nx_s * 0.85, y1 + uy_s * pos - ny_s * 0.85)
            hb = (x1 + ux_s * p_end + nx_s * 0.85, y1 + uy_s * p_end + ny_s * 0.85)
            items.append(('line', ha[0], ha[1], hb[0], hb[1], {'stroke': '#F59E0B', 'sw': 1.4 * k}))
            pos += step
        slot_label_specs.append(
            {
                'label': f'SLOT {sw_mm:g}mm',
                'x1': x1,
                'y1': y1,
                'x2': x2,
                'y2': y2,
                'vertical': abs(sdx) < abs(sdy) * 0.25,
                'angle': ang_deg,
            }
        )

    # ---------------- 走线（先底层后顶层） ----------------
    ordered_tracks = sorted(
        tracks,
        key=lambda tr: 1 if str(tr.get('layer', 'Top')).lower().startswith('top') else 0,
    )
    track_segs = []
    for tr in ordered_tracks:
        x1, y1 = pt(tr['x1_mm'], tr['y1_mm'])
        x2, y2 = pt(tr['x2_mm'], tr['y2_mm'])
        is_top = str(tr.get('layer', 'Top')).lower().startswith('top')
        sw = max(1.4 * k, float(tr.get('width_mm', 0.3)) * S)
        items.append(('line', x1, y1, x2, y2, {'stroke': TOP_COLOR if is_top else BOT_COLOR, 'sw': sw, 'cap': 'round'}))
        track_segs.append(((x1, y1), (x2, y2)))

    # ---------------- 过孔 ----------------
    via_pts = []
    for v in vias:
        vx, vy = pt(v['x_mm'], v['y_mm'])
        r_out = max(2.6 * k, float(v.get('dia_mm', 0.8)) * S / 2)
        r_in = max(1.2 * k, float(v.get('drill_mm', 0.4)) * S / 2)
        items.append(('circle', vx, vy, r_out, {'fill': VIA_RING, 'stroke': '#78350F', 'sw': 0.8 * k}))
        items.append(('circle', vx, vy, r_in, {'fill': VIA_HOLE, 'stroke': None, 'sw': 0}))
        via_pts.append((vx, vy, r_out))

    # ---------------- 器件外框（含旋转）、焊盘、1 脚方向标 ----------------
    comp_boxes = []
    for c in comps:
        cx, cy = float(c.get('x_mm', 0.0)), float(c.get('y_mm', 0.0))
        cw, ch, rot = _comp_dims(c)
        is_top = str(c.get('layer', 'Top')).lower().startswith('top')
        stroke = '#0F172A' if is_top else '#0369A1'
        fill = '#F8FAFC' if is_top else '#E0F2FE'
        ccx, ccy = pt(cx, cy)
        axis_aligned = abs(rot - round(rot / 90.0) * 90.0) < 1e-6
        if axis_aligned:
            dw, dh = (ch, cw) if round(rot / 90.0) % 2 == 1 else (cw, ch)
            lx, ly = pt(cx - dw / 2, cy + dh / 2)
            dw_px, dh_px = dw * S, dh * S
            items.append(
                (
                    'rect',
                    lx,
                    ly,
                    lx + dw_px,
                    ly + dh_px,
                    {'fill': fill, 'stroke': stroke, 'sw': 1.2 * k, 'rx': 2 * k, 'comp': True},
                )
            )
            box = (lx, ly, lx + dw_px, ly + dh_px)
            # 焊盘端头：沿长边两端
            if max(dw_px, dh_px) >= 16 * k:
                if dw_px >= dh_px:
                    pw = min(dw_px * 0.18, 7 * k)
                    items.append(
                        (
                            'rect',
                            lx + 1.5 * k,
                            ly + dh_px * 0.28,
                            lx + 1.5 * k + pw,
                            ly + dh_px * 0.72,
                            {'fill': '#B45309', 'stroke': None, 'sw': 0},
                        )
                    )
                    items.append(
                        (
                            'rect',
                            lx + dw_px - 1.5 * k - pw,
                            ly + dh_px * 0.28,
                            lx + dw_px - 1.5 * k,
                            ly + dh_px * 0.72,
                            {'fill': '#B45309', 'stroke': None, 'sw': 0},
                        )
                    )
                else:
                    ph = min(dh_px * 0.18, 7 * k)
                    items.append(
                        (
                            'rect',
                            lx + dw_px * 0.28,
                            ly + 1.5 * k,
                            lx + dw_px * 0.72,
                            ly + 1.5 * k + ph,
                            {'fill': '#B45309', 'stroke': None, 'sw': 0},
                        )
                    )
                    items.append(
                        (
                            'rect',
                            lx + dw_px * 0.28,
                            ly + dh_px - 1.5 * k - ph,
                            lx + dw_px * 0.72,
                            ly + dh_px - 1.5 * k,
                            {'fill': '#B45309', 'stroke': None, 'sw': 0},
                        )
                    )
            if min(dw_px, dh_px) >= 9 * k and max(dw_px, dh_px) >= 16 * k:
                rot_q = int(round(rot / 90.0)) % 4
                p1x = (lx + dw_px - 3.6 * k) if rot_q in (1, 2) else (lx + 3.6 * k)
                p1y = (ly + dh_px - 3.6 * k) if rot_q in (2, 3) else (ly + 3.6 * k)
                items.append(
                    (
                        'circle',
                        p1x,
                        p1y,
                        1.9 * k,
                        {'fill': '#F59E0B', 'stroke': '#78350F', 'sw': 0.7 * k},
                    )
                )
        else:
            th_rad = math.radians(rot)
            ca, sa = math.cos(th_rad), math.sin(th_rad)
            corners = []
            for dx, dy in ((-cw / 2, -ch / 2), (cw / 2, -ch / 2), (cw / 2, ch / 2), (-cw / 2, ch / 2)):
                corners.append(pt(cx + dx * ca - dy * sa, cy + dx * sa + dy * ca))
            items.append(('poly', corners, {'fill': fill, 'stroke': stroke, 'sw': 1.2 * k}))
            xs_, ys_ = [p[0] for p in corners], [p[1] for p in corners]
            box = (min(xs_), min(ys_), max(xs_), max(ys_))
        comp_boxes.append((c, box, ccx, ccy))

    # ---------------- Keepout 半透明填充 + 斜纹 + 边框（器件之上，支持旋转多边形） ----------------
    for poly in keepout_polys:
        xs_k = [p[0] for p in poly]
        ys_k = [p[1] for p in poly]
        x1, y1, x2, y2 = min(xs_k), min(ys_k), max(xs_k), max(ys_k)
        is_axis_k = abs(poly[0][1] - poly[1][1]) < 1e-3 or abs(poly[0][0] - poly[1][0]) < 1e-3
        if is_axis_k:
            items.append(('rect', x1, y1, x2, y2, {'fill': KEEPOUT_FILL, 'opacity': 0.22, 'stroke': None, 'sw': 0}))
            for (ax, ay), (bx, by) in _hatch_segments(x1, y1, x2, y2, max(5.0 * k, 6 * k)):
                items.append(('line', ax, ay, bx, by, {'stroke': KEEPOUT_HATCH, 'sw': 1.1 * k}))
            items.append(
                ('rect', x1, y1, x2, y2, {'fill': None, 'stroke': KEEPOUT_EDGE, 'sw': 1.1 * k, 'dash': (4 * k, 3 * k)})
            )
        else:
            items.append(('poly', poly, {'fill': KEEPOUT_FILL, 'opacity': 0.22, 'stroke': KEEPOUT_EDGE, 'sw': 1.1 * k}))

    # ---------------- 隔离挖槽标签（置于器件框 / Keepout 之上；中点被器件占用时沿槽滑到最近空位） ----------------
    slot_fs = max(9.5 * k, 12.0)
    slot_boxes = []
    for spec in slot_label_specs:
        x1, y1, x2, y2 = spec['x1'], spec['y1'], spec['x2'], spec['y2']
        sdx, sdy = x2 - x1, y2 - y1
        slen = math.hypot(sdx, sdy)
        if slen < 1e-6:
            continue
        ux_s, uy_s = sdx / slen, sdy / slen
        label = spec['label']
        tw = _text_w(label, slot_fs)
        half_len = tw / 2 + 2 * k
        half_thk = slot_fs * 0.75 + 2 * k
        mid_x, mid_y = (x1 + x2) / 2, (y1 + y2) / 2

        max_off = max(0.0, slen / 2 - half_len - 1.0)
        step_off = max(2.0 * k, 3.0)
        offsets = [0.0]
        i = 1
        while i * step_off <= max_off + 1e-6:
            offsets.extend([i * step_off, -i * step_off])
            i += 1
        chosen = _slot_label_box(0.0, mid_x, mid_y, ux_s, uy_s, half_len, half_thk)
        for off in offsets:
            cand = _slot_label_box(off, mid_x, mid_y, ux_s, uy_s, half_len, half_thk)
            if not _box_covered_by_comps(cand[2], comp_boxes, 2 * k):
                chosen = cand
                break
        cx, cy = chosen[0], chosen[1]
        slot_boxes.append(chosen[2])
        if spec['vertical']:
            items.append(
                (
                    'rottext',
                    cx,
                    cy,
                    label,
                    {'size': slot_fs, 'fill': '#FDE68A', 'bold': True, 'angle': -90, 'halo_dark': True},
                )
            )
        elif abs(spec.get('angle', 0.0)) > 10.0:
            items.append(
                (
                    'rottext',
                    cx,
                    cy,
                    label,
                    {
                        'size': slot_fs,
                        'fill': '#FDE68A',
                        'bold': True,
                        'angle': round(spec['angle'], 1),
                        'halo_dark': True,
                    },
                )
            )
        else:
            items.append(
                (
                    'text',
                    cx,
                    cy,
                    label,
                    {
                        'size': slot_fs,
                        'fill': '#FDE68A',
                        'anchor': 'middle',
                        'bold': True,
                        'vcenter': True,
                        'halo_dark': True,
                    },
                )
            )

    # ---------------- 丝印位号（白色光晕、自动避让、最高 z 序，放宽至内图框保留出框器件位号） ----------------
    label_boxes = []
    hidden_labels = []
    limit = (fin + 4 * k, fin + 4 * k, page_w - fin - 4 * k, band_top - 4 * k)
    for c, box, ccx, ccy in sorted(comp_boxes, key=lambda t: -(t[1][2] - t[1][0]) * (t[1][3] - t[1][1])):
        ref = str(c.get('ref', ''))
        if not ref:
            continue
        left, top, right, bot = box
        dw_px, dh_px = right - left, bot - top
        fs = 9.5 * k if max(dw_px, dh_px) >= 40 * k else 8.5 * k
        fs = max(6.5 * k, fs)
        tw = _text_w(ref, fs)
        th = fs + 2.5 * k
        gap = 3.0 * k
        cands = []
        # 逐圈向外扩展候选位（上/下/右/左/四角 → 更远的外圈），保证小器件位号不会被迫塞进
        # 包围它的大器件框里；候选按离本器件由近到远排序，第一个完全无碰撞的候选即采用。
        for ring in range(1, 5):
            extra = (ring - 1) * (th + 2.0 * k)
            if ring == 1:
                cands += [
                    ('out', ccx, top - gap - th / 2),
                    ('out', ccx, bot + gap + th / 2),
                    ('out', right + gap + tw / 2, ccy),
                    ('out', left - gap - tw / 2, ccy),
                    ('out', right + gap + tw / 2, top - gap - th / 2),
                    ('out', left - gap - tw / 2, top - gap - th / 2),
                    ('out', right + gap + tw / 2, bot + gap + th / 2),
                    ('out', left - gap - tw / 2, bot + gap + th / 2),
                ]
            else:
                cands += [
                    ('out', ccx, top - gap - th / 2 - extra),
                    ('out', ccx, bot + gap + th / 2 + extra),
                    ('out', right + gap + tw / 2 + extra, ccy),
                    ('out', left - gap - tw / 2 - extra, ccy),
                    ('out', right + gap + tw / 2 + extra, top - gap - th / 2 - extra),
                    ('out', left - gap - tw / 2 - extra, top - gap - th / 2 - extra),
                    ('out', right + gap + tw / 2 + extra, bot + gap + th / 2 + extra),
                    ('out', left - gap - tw / 2 - extra, bot + gap + th / 2 + extra),
                    ('out', left + tw / 2 + 1.2 * k, top - gap - th / 2 - extra),
                    ('out', right - tw / 2 - 1.2 * k, top - gap - th / 2 - extra),
                    ('out', left + tw / 2 + 1.2 * k, bot + gap + th / 2 + extra),
                    ('out', right - tw / 2 - 1.2 * k, bot + gap + th / 2 + extra),
                    ('out', left - gap - tw / 2 - extra, top - th / 2),
                    ('out', left - gap - tw / 2 - extra, bot + th / 2),
                    ('out', right + gap + tw / 2 + extra, top - th / 2),
                    ('out', right + gap + tw / 2 + extra, bot + th / 2),
                ]
        if dw_px >= tw + 6 * k and dh_px >= th + 4 * k:
            # 自己框内中心是最后备选：只有外侧都找不到干净位置时才用（仍须避开其他器件框）。
            cands.append(('in', ccx, ccy))
        occupied = label_boxes + slot_boxes
        best = None
        for kind, tx, ty in cands:
            lbox = (tx - tw / 2 - 1.2 * k, ty - th / 2 - 1.2 * k, tx + tw / 2 + 1.2 * k, ty + th / 2 + 1.2 * k)
            if lbox[0] < limit[0] or lbox[2] > limit[2] or lbox[1] < limit[1] or lbox[3] > limit[3]:
                continue
            # 硬约束：绝不压其他位号/挖槽标签、不压走线/过孔、不压非本器件的器件框。
            if any(
                not (
                    lbox[2] + 2 * k < b2[0]
                    or lbox[0] - 2 * k > b2[2]
                    or lbox[3] + 2 * k < b2[1]
                    or lbox[1] - 2 * k > b2[3]
                )
                for b2 in occupied
            ):
                continue
            if any(_seg_hits_rect(p1, p2, lbox) for p1, p2 in track_segs):
                continue
            if any(
                lbox[0] - vr - 1 * k <= vx <= lbox[2] + vr + 1 * k
                and lbox[1] - vr - 1 * k <= vy <= lbox[3] + vr + 1 * k
                for vx, vy, vr in via_pts
            ):
                continue
            if any(
                not (lbox[2] < cbox[0] or lbox[0] > cbox[2] or lbox[3] < cbox[1] or lbox[1] > cbox[3])
                for other, cbox, _cx, _cy in comp_boxes
                if not (kind == 'in' and other is c)
            ):
                continue
            best = (kind, tx, ty, lbox)
            break
        if best is None:
            # 无法无碰撞安放的位号（密集小阻容等）宁可隐藏，也绝不压字/压器件/压铜线
            hidden_labels.append(ref)
            continue
        label_boxes.append(best[3])
        items.append(
            (
                'text',
                best[1],
                best[2],
                ref,
                {'size': fs, 'fill': INK, 'anchor': 'middle', 'bold': True, 'halo': True, 'vcenter': True},
            )
        )

    # ---------------- 审板必改点高亮（红圈双环 + #ID 徽章） ----------------
    if review_report:
        must_items = [
            f for f in (review_report.get('findings') or []) if f.get('severity') == '必改' and f.get('location')
        ]
        avoid = []
        for f in must_items:
            fx, fy = pt(f['location'][0], f['location'][1])
            avoid.append((fx, fy, 24 * k))
        placed_badges = []
        for f in must_items:
            fx, fy = pt(f['location'][0], f['location'][1])
            items.append(('circle', fx, fy, 18 * k, {'fill': None, 'stroke': ERR_RED, 'sw': 2.6 * k}))
            items.append(
                ('circle', fx, fy, 24 * k, {'fill': None, 'stroke': ERR_RED, 'sw': 1.1 * k, 'dash': (4 * k, 3 * k)})
            )
            b_w, b_h = 34 * k, 20 * k
            bx1, by1, bx2, by2 = _place_badge(
                fx,
                fy,
                b_w,
                b_h,
                placed_badges,
                avoid_circles=avoid,
                min_x=fin + 4 * k,
                min_y=fin + 4 * k,
                max_x=page_w - fin - 4 * k,
                max_y=band_top - 4 * k,
                unit=k,
            )
            bcx, bcy = (bx1 + bx2) / 2, (by1 + by2) / 2
            items.append(('line', fx, fy, bcx, bcy, {'stroke': ERR_RED, 'sw': 1.3 * k}))
            items.append(('rect', bx1, by1, bx2, by2, {'fill': ERR_RED, 'stroke': None, 'sw': 0, 'rx': 4 * k}))
            items.append(
                (
                    'text',
                    bcx,
                    bcy,
                    f'#{f["id"]}',
                    {'size': 11 * k, 'fill': '#FFFFFF', 'anchor': 'middle', 'bold': True, 'vcenter': True},
                )
            )

    # ---------------- 底部图例（自适应换行，不越界、不与标题栏重叠） ----------------
    tb_x1 = page_w - fin - title_w
    tb_y1 = band_top
    legend_right = tb_x1 - round(14 * k)
    legend_items = [
        ('line', TOP_COLOR, 'L1 Top Copper'),
        ('line', BOT_COLOR, f'L{layers} Bottom Copper'),
        ('circle', VIA_RING, 'Plated Via'),
        ('hatch', '#F59E0B', 'Isolation Slot'),
        ('square', KEEPOUT_FILL, 'Keepout Zone'),
        ('ring', ERR_RED, 'Must-Fix Finding'),
    ]
    leg_fs = 9.5 * k
    sw_w, sw_gap, item_space = 20 * k, 5 * k, 16 * k
    lx = fin + 8 * k
    ly = band_top + 16 * k
    rows_used = 1
    for icon, col, text in legend_items:
        iw = sw_w + sw_gap + _text_w(text, leg_fs)
        if lx + iw > legend_right and lx > fin + 8 * k:
            lx = fin + 8 * k
            ly += 20 * k
            rows_used += 1
        if icon == 'line':
            items.append(('line', lx, ly, lx + sw_w, ly, {'stroke': col, 'sw': 2.6 * k}))
        elif icon == 'circle':
            items.append(('circle', lx + sw_w / 2, ly, 4 * k, {'fill': col, 'stroke': '#78350F', 'sw': 0.8 * k}))
            items.append(('circle', lx + sw_w / 2, ly, 1.6 * k, {'fill': VIA_HOLE, 'stroke': None, 'sw': 0}))
        elif icon == 'hatch':
            items.append(
                (
                    'rect',
                    lx,
                    ly - 5 * k,
                    lx + sw_w,
                    ly + 5 * k,
                    {'fill': '#111827', 'stroke': KEEPOUT_EDGE, 'sw': 0.8 * k},
                )
            )
            items.append(('line', lx + 3 * k, ly + 4 * k, lx + 9 * k, ly - 4 * k, {'stroke': '#F59E0B', 'sw': 1.4 * k}))
        elif icon == 'square':
            items.append(
                (
                    'rect',
                    lx,
                    ly - 5.5 * k,
                    lx + sw_w,
                    ly + 5.5 * k,
                    {'fill': KEEPOUT_FILL, 'opacity': 0.35, 'stroke': KEEPOUT_EDGE, 'sw': 0.9 * k},
                )
            )
        elif icon == 'ring':
            items.append(('circle', lx + sw_w / 2, ly, 4.8 * k, {'fill': None, 'stroke': col, 'sw': 2.2 * k}))
        items.append(
            ('text', lx + sw_w + sw_gap, ly, text, {'size': leg_fs, 'fill': INK, 'anchor': 'start', 'vcenter': True})
        )
        lx += iw + item_space
    note_y = band_top + 16 * k + max(1, rows_used) * 20 * k + 4 * k
    foot_lines = [
        'Portable PCB review preview — not a native Altium PcbDoc export.',
        'DRC/review pass != ready for PCB fabrication or safety certification.',
    ]
    if hidden_labels:
        foot_lines.append(f'{len(hidden_labels)} designator(s) hidden to avoid overlap (see hidden_labels metadata).')
    for i, line in enumerate(foot_lines):
        items.append(
            (
                'text',
                fin + 8 * k,
                note_y + i * 12 * k,
                line,
                {'size': 8 * k, 'fill': '#475569', 'anchor': 'start', 'vcenter': True},
            )
        )

    # ---------------- 右下角标准化标题栏 ----------------
    tb_x2, tb_y2 = page_w - fin, page_h - fin
    items.append(('rect', tb_x1, tb_y1, tb_x2, tb_y2, {'fill': '#FFFFFF', 'stroke': FRAME, 'sw': 1.4 * k}))
    row_fracs = (0.28, 0.18, 0.18, 0.18, 0.18)
    row_y = [tb_y1]
    for frac in row_fracs:
        row_y.append(row_y[-1] + title_h * frac)
    for yy in row_y[1:-1]:
        items.append(('line', tb_x1, yy, tb_x2, yy, {'stroke': FRAME, 'sw': 0.8 * k}))
    # 第 2 行分左右两格
    mid_x = tb_x1 + title_w * 0.62
    items.append(('line', mid_x, row_y[1], mid_x, row_y[2], {'stroke': FRAME, 'sw': 0.8 * k}))

    def tb_text(x, cy, text, size, *, bold=False, fill=INK, anchor='start', max_w=None):
        t = str(text)
        sz = size
        if max_w:
            while sz > 5 * k and _text_w(t, sz) > max_w:
                sz -= 0.5 * k
        items.append(('text', x, cy, t, {'size': sz, 'fill': fill, 'anchor': anchor, 'bold': bold, 'vcenter': True}))

    pad = 7 * k
    row_c = lambda i: (row_y[i] + row_y[i + 1]) / 2  # noqa: E731
    tb_text(tb_x1 + pad, row_y[0] + 8 * k, 'TITLE', 6.5 * k, fill='#64748B')
    tb_text(tb_x1 + pad, row_c(0) + 5 * k, title, 10.5 * k, bold=True, max_w=title_w - 2 * pad)
    tb_text(tb_x1 + pad, row_c(1), f'BOARD SIZE: {bw:g} × {bh:g} mm', 8.5 * k, max_w=mid_x - tb_x1 - 2 * pad)
    tb_text(mid_x + pad, row_c(1), 'UNITS: mm', 8.5 * k, max_w=tb_x2 - mid_x - 2 * pad)
    tb_text(
        tb_x1 + pad,
        row_c(2),
        f'LAYERS / COPPER: {layers}L / {copper_oz:g} oz   ·   Stackup: {layers}L / {copper_oz:g}oz FR4 (TG170)',
        8.5 * k,
        max_w=title_w - 2 * pad,
    )
    tb_text(
        tb_x1 + pad,
        row_c(3),
        f'PARTS {n_comp}   TRACKS {n_tr}   VIAS {n_via}   SLOTS {n_slot}   MUST-FIX {n_err}',
        8.5 * k,
        max_w=title_w - 2 * pad,
    )
    tb_text(
        tb_x1 + pad,
        row_c(4),
        'STATUS: Portable Review Preview — not native Altium export',
        8.5 * k,
        fill='#991B1B',
        max_w=title_w - 2 * pad,
    )

    return {
        'size': (page_w, page_h),
        'background': PAPER,
        'items': items,
        'unit': k,
        'scale': S,
        'hidden_labels': hidden_labels,
    }


def _esc(text):
    cleaned = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', str(text))
    return html.escape(cleaned)


def _render_scene_svg(scene, target):
    w, h = scene['size']
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        f'<rect width="100%" height="100%" fill="{scene["background"]}"/>',
    ]
    for prim in scene['items']:
        kind = prim[0]
        if kind == 'rect':
            _, x1, y1, x2, y2, st = prim
            attrs = [
                f'x="{min(x1, x2):.1f}"',
                f'y="{min(y1, y2):.1f}"',
                f'width="{abs(x2 - x1):.1f}"',
                f'height="{abs(y2 - y1):.1f}"',
            ]
            if st.get('rx'):
                attrs.append(f'rx="{st["rx"]:g}"')
            attrs.append(f'fill="{st.get("fill") or "none"}"')
            if st.get('opacity') is not None:
                attrs.append(f'fill-opacity="{st["opacity"]:g}"')
            if st.get('stroke'):
                attrs.append(f'stroke="{st["stroke"]}"')
                attrs.append(f'stroke-width="{st.get("sw", 1):.2f}"')
                if st.get('dash'):
                    attrs.append(f'stroke-dasharray="{st["dash"][0]:.1f},{st["dash"][1]:.1f}"')
            out.append(f'<rect {" ".join(attrs)}/>')
        elif kind == 'line':
            _, x1, y1, x2, y2, st = prim
            attrs = [
                f'x1="{x1:.1f}"',
                f'y1="{y1:.1f}"',
                f'x2="{x2:.1f}"',
                f'y2="{y2:.1f}"',
                f'stroke="{st["stroke"]}"',
                f'stroke-width="{st.get("sw", 1):.2f}"',
            ]
            if st.get('cap'):
                attrs.append(f'stroke-linecap="{st["cap"]}"')
            if st.get('dash'):
                attrs.append(f'stroke-dasharray="{st["dash"][0]:.1f},{st["dash"][1]:.1f}"')
            out.append(f'<line {" ".join(attrs)}/>')
        elif kind == 'circle':
            _, cx, cy, r, st = prim
            attrs = [f'cx="{cx:.1f}"', f'cy="{cy:.1f}"', f'r="{r:.1f}"', f'fill="{st.get("fill") or "none"}"']
            if st.get('stroke'):
                attrs.append(f'stroke="{st["stroke"]}"')
                attrs.append(f'stroke-width="{st.get("sw", 1):.2f}"')
            if st.get('dash'):
                attrs.append(f'stroke-dasharray="{st["dash"][0]:.1f},{st["dash"][1]:.1f}"')
            out.append(f'<circle {" ".join(attrs)}/>')
        elif kind == 'poly':
            _, pts, st = prim
            coords = ' '.join(f'{x:.1f},{y:.1f}' for x, y in pts)
            attrs = [f'points="{coords}"', f'fill="{st.get("fill") or "none"}"']
            if st.get('opacity') is not None:
                attrs.append(f'fill-opacity="{st["opacity"]:g}"')
            if st.get('stroke'):
                attrs.append(f'stroke="{st["stroke"]}"')
                attrs.append(f'stroke-width="{st.get("sw", 1):.2f}"')
            out.append(f'<polygon {" ".join(attrs)}/>')
        elif kind == 'text':
            _, x, y, text, st = prim
            size = st.get('size', 10)
            baseline = y + 0.35 * size if st.get('vcenter') else y
            attrs = [
                f'x="{x:.1f}"',
                f'y="{baseline:.1f}"',
                f'fill="{st.get("fill", INK)}"',
                f'font-family="{_esc(_SANS)}"',
                f'font-size="{size:.1f}"',
                f'text-anchor="{st.get("anchor", "start")}"',
            ]
            if st.get('bold'):
                attrs.append('font-weight="bold"')
            if st.get('halo'):
                attrs.append('stroke="#FFFFFF" stroke-width="3" stroke-linejoin="round" paint-order="stroke"')
            elif st.get('halo_dark'):
                attrs.append('stroke="#111827" stroke-width="3" stroke-linejoin="round" paint-order="stroke"')
            out.append(f'<text {" ".join(attrs)}>{_esc(text)}</text>')
        elif kind == 'rottext':
            _, cx, cy, text, st = prim
            size = st.get('size', 10)
            attrs = [
                f'x="{cx:.1f}"',
                f'y="{cy + 0.35 * size:.1f}"',
                f'fill="{st.get("fill", INK)}"',
                f'font-family="{_esc(_SANS)}"',
                f'font-size="{size:.1f}"',
                'text-anchor="middle"',
                f'transform="rotate({st.get("angle", -90)} {cx:.1f} {cy:.1f})"',
            ]
            if st.get('bold'):
                attrs.append('font-weight="bold"')
            if st.get('halo_dark'):
                attrs.append('stroke="#111827" stroke-width="3" stroke-linejoin="round" paint-order="stroke"')
            out.append(f'<text {" ".join(attrs)}>{_esc(text)}</text>')
    out.append('</svg>')
    target.write_text('\n'.join(out) + '\n', encoding='utf-8')


def _dashed_line(draw, p1, p2, fill, width, dash):
    x1, y1 = p1
    x2, y2 = p2
    dist = math.hypot(x2 - x1, y2 - y1)
    if dist < 1e-6:
        return
    ux, uy = (x2 - x1) / dist, (y2 - y1) / dist
    on, off = dash
    pos = 0.0
    while pos < dist:
        end = min(pos + on, dist)
        draw.line([(x1 + ux * pos, y1 + uy * pos), (x1 + ux * end, y1 + uy * end)], fill=fill, width=width)
        pos += on + off


def _render_scene_png(scene, target, dpi=None):
    from PIL import Image, ImageDraw

    w, h = scene['size']
    img = Image.new('RGB', (w, h), scene['background'])
    dr = ImageDraw.Draw(img)
    font_cache = {}
    audit = font_support.GlyphAudit('PCB 预览')

    def get_font(size, text):
        key = (int(round(size)), bool(any(ord(ch) > 0x2E80 for ch in str(text))))
        if key not in font_cache:
            font_cache[key] = _load_font(size, text)
        return font_cache[key]

    for prim in scene['items']:
        kind = prim[0]
        if kind == 'rect':
            _, x1, y1, x2, y2, st = prim
            box = [min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)]
            fill = st.get('fill')
            has_opacity = bool(fill and st.get('opacity') is not None)
            if has_opacity:
                img = _composite_rect(img, box, fill, st['opacity'])
                dr = ImageDraw.Draw(img)
                fill = None
                if not st.get('stroke') and not st.get('dash'):
                    continue
            sw = st.get('sw', 1)
            if st.get('dash'):
                if fill:
                    dr.rectangle(box, fill=fill)
                pts = [(box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3]), (box[0], box[1])]
                for a, b in zip(pts, pts[1:]):
                    _dashed_line(dr, a, b, st.get('stroke') or INK, max(1, round(sw)), st['dash'])
            elif st.get('rx'):
                dr.rounded_rectangle(
                    box,
                    radius=st['rx'],
                    fill=fill,
                    outline=st.get('stroke'),
                    width=max(1, round(sw)) if st.get('stroke') else 0,
                )
            else:
                dr.rectangle(
                    box, fill=fill, outline=st.get('stroke'), width=max(1, round(sw)) if st.get('stroke') else 0
                )
        elif kind == 'line':
            _, x1, y1, x2, y2, st = prim
            sw = max(1, round(st.get('sw', 1)))
            if st.get('dash'):
                _dashed_line(dr, (x1, y1), (x2, y2), st['stroke'], sw, st['dash'])
            else:
                dr.line([(x1, y1), (x2, y2)], fill=st['stroke'], width=sw)
                if st.get('cap') == 'round' and sw > 2:
                    r = sw / 2
                    for cx, cy in ((x1, y1), (x2, y2)):
                        dr.ellipse([cx - r, cy - r, cx + r, cy + r], fill=st['stroke'])
        elif kind == 'circle':
            _, cx, cy, r, st = prim
            box = [cx - r, cy - r, cx + r, cy + r]
            fill = st.get('fill')
            if fill and st.get('opacity') is not None:
                fill = _blend_hex(fill, scene['background'], st['opacity'])
            if st.get('dash'):
                if fill:
                    dr.ellipse(box, fill=fill)
                on_len, off_len = st['dash']
                period = max(1e-3, on_len + off_len)
                circ = 2.0 * math.pi * max(r, 1.0)
                steps = max(24, int(circ / 2.0))
                sw_c = max(1, round(st.get('sw', 1)))
                stroke_c = st.get('stroke') or INK
                for i in range(steps):
                    arc_pos = (circ * i / steps) % period
                    if arc_pos < on_len:
                        a0 = 2.0 * math.pi * i / steps
                        a1 = 2.0 * math.pi * (i + 1) / steps
                        dr.line(
                            [
                                (cx + r * math.cos(a0), cy + r * math.sin(a0)),
                                (cx + r * math.cos(a1), cy + r * math.sin(a1)),
                            ],
                            fill=stroke_c,
                            width=sw_c,
                        )
            else:
                dr.ellipse(
                    box,
                    fill=fill,
                    outline=st.get('stroke'),
                    width=max(1, round(st.get('sw', 1))) if st.get('stroke') else 0,
                )
        elif kind == 'poly':
            _, pts, st = prim
            if st.get('fill') and st.get('opacity') is not None:
                img = _composite_poly(img, pts, st['fill'], st['opacity'], st.get('stroke'), st.get('sw', 1))
                dr = ImageDraw.Draw(img)
            elif st.get('fill'):
                dr.polygon(pts, fill=st['fill'], outline=st.get('stroke'))
            elif st.get('stroke'):
                dr.line(pts + pts[:1], fill=st['stroke'], width=max(1, round(st.get('sw', 1))))
        elif kind == 'text':
            _, x, y, text, st = prim
            size = st.get('size', 10)
            fnt = get_font(size, text)
            audit.check(fnt, str(text), 'PCB 预览')
            anchor = {'start': 'l', 'middle': 'm', 'end': 'r'}.get(st.get('anchor', 'start'), 'l') + 'm'
            halo_sw = max(2, round(2 * scene.get('unit', 1.0)))
            kwargs = {}
            if st.get('halo'):
                kwargs = {'stroke_width': halo_sw, 'stroke_fill': '#FFFFFF'}
            elif st.get('halo_dark'):
                kwargs = {'stroke_width': halo_sw, 'stroke_fill': '#111827'}
            dr.text((x, y), str(text), fill=st.get('fill', INK), font=fnt, anchor=anchor, **kwargs)
            if st.get('bold'):
                dr.text((x + 0.5, y), str(text), fill=st.get('fill', INK), font=fnt, anchor=anchor)
        elif kind == 'rottext':
            _, cx, cy, text, st = prim
            size = st.get('size', 10)
            fnt = get_font(size, text)
            audit.check(fnt, str(text), 'PCB 预览')
            tw = int(_text_w(text, size)) + 14
            th = int(size * 1.6) + 12
            layer = Image.new('RGBA', (tw, th), (0, 0, 0, 0))
            ld = ImageDraw.Draw(layer)
            halo_sw = max(2, round(2 * scene.get('unit', 1.0)))
            kwargs = {}
            if st.get('halo_dark'):
                kwargs = {'stroke_width': halo_sw, 'stroke_fill': '#111827'}
            ld.text((tw / 2, th / 2), str(text), fill=st.get('fill', INK), font=fnt, anchor='mm', **kwargs)
            if st.get('bold'):
                ld.text((tw / 2 + 0.5, th / 2), str(text), fill=st.get('fill', INK), font=fnt, anchor='mm')
            angle = float(st.get('angle', -90))
            transpose = getattr(Image, 'Transpose', Image)  # 兼容 Pillow < 9.1
            if abs(angle + 90.0) < 1e-6:
                turned = layer.transpose(transpose.ROTATE_90)  # 无损 90°，保住文字纯色像素
            elif abs(angle - 90.0) < 1e-6:
                turned = layer.transpose(transpose.ROTATE_270)
            elif abs(abs(angle) - 180.0) < 1e-6:
                turned = layer.transpose(transpose.ROTATE_180)
            elif abs(angle) < 1e-6:
                turned = layer
            else:
                turned = layer.rotate(-angle, expand=True, resample=Image.BICUBIC)
            base = img.convert('RGBA')
            base.alpha_composite(turned, (int(cx - turned.width / 2), int(cy - turned.height / 2)))
            img.paste(base.convert('RGB'))
            dr = ImageDraw.Draw(img)
    if dpi:
        img.save(target, 'PNG', dpi=(dpi, dpi))
    else:
        img.save(target, 'PNG')
    return audit.report('PCB 预览')


def _composite_poly(img, pts, fill, opacity, stroke=None, sw=1):
    from PIL import Image as _Image
    from PIL import ImageDraw as _Draw

    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x1c = max(0, int(math.floor(min(xs))) - 2)
    y1c = max(0, int(math.floor(min(ys))) - 2)
    x2c = min(img.width, int(math.ceil(max(xs))) + 2)
    y2c = min(img.height, int(math.ceil(max(ys))) + 2)
    if x2c <= x1c or y2c <= y1c:
        return img
    rgb = tuple(int(fill[i : i + 2], 16) for i in (1, 3, 5))
    layer = _Image.new('RGBA', (x2c - x1c, y2c - y1c), (0, 0, 0, 0))
    ld = _Draw.Draw(layer)
    local_pts = [(px - x1c, py - y1c) for px, py in pts]
    ld.polygon(local_pts, fill=(*rgb, round(opacity * 255)))
    if stroke:
        srgb = tuple(int(stroke[i : i + 2], 16) for i in (1, 3, 5))
        ld.line(local_pts + local_pts[:1], fill=(*srgb, 255), width=max(1, round(sw)))
    base = img.convert('RGBA')
    base.alpha_composite(layer, (x1c, y1c))
    return base.convert('RGB')


def _composite_rect(img, box, fill, opacity):
    from PIL import Image as _Image

    x1, y1, x2, y2 = [int(round(v)) for v in box]
    x1c, y1c = max(0, x1), max(0, y1)
    x2c, y2c = min(img.width, x2), min(img.height, y2)
    if x2c <= x1c or y2c <= y1c:
        return img
    rgb = tuple(int(fill[i : i + 2], 16) for i in (1, 3, 5))
    layer = _Image.new('RGBA', (x2c - x1c, y2c - y1c), (*rgb, round(opacity * 255)))
    base = img.convert('RGBA')
    base.alpha_composite(layer, (x1c, y1c))
    return base.convert('RGB')


def _blend_hex(fg, bg, alpha):
    fg_rgb = tuple(int(fg[i : i + 2], 16) for i in (1, 3, 5))
    bg_rgb = tuple(int(bg[i : i + 2], 16) for i in (1, 3, 5))
    mixed = tuple(round(alpha * f + (1 - alpha) * b) for f, b in zip(fg_rgb, bg_rgb))
    return f'#{mixed[0]:02X}{mixed[1]:02X}{mixed[2]:02X}'


def render_pcb_svg(pcb_ir, target, review_report=None, scale=5.0, dpi=PNG_DPI_DEFAULT, fourk=False, factor=1.0):
    """输出工程级 PCB 图纸 SVG 预览（若目标后缀为 .png 则转调 PNG 渲染）。SVG 不受 dpi/--4k/因子影响。"""
    target = Path(target)
    if target.suffix.lower() == '.png':
        return render_pcb_png(
            pcb_ir, target, review_report=review_report, scale=scale, dpi=dpi, fourk=fourk, factor=factor
        )
    scene = _build_scene(pcb_ir, review_report, scale)
    target.parent.mkdir(parents=True, exist_ok=True)
    _render_scene_svg(scene, target)
    return {
        'render': str(target.resolve()),
        'source': 'portable_pcb_svg',
        'native_verified': False,
        'hidden_labels': scene['hidden_labels'],
    }


def render_pcb_png(pcb_ir, target, review_report=None, scale=6.0, dpi=PNG_DPI_DEFAULT, fourk=False, factor=1.0):
    """使用 Pillow 渲染工程级 PCB 图纸 PNG 预览（默认 6 px/mm，PNG 写 dpi 元数据）；无 Pillow 时退回 SVG。

    factor 是相对默认像素尺寸的倍率（场景线性缩放，宽高恰好乘 factor）；fourk=True 时输出宽 3840 像素、
    高按图纸原比例（此时忽略 scale 与 factor）。
    """
    target = Path(target)
    if not HAS_PIL:
        svg_path = target.with_suffix('.svg')
        return render_pcb_svg(pcb_ir, svg_path, review_report=review_report, scale=scale)
    scene = _build_scene(pcb_ir, review_report, scale)
    if fourk:
        width, height = scene['size']
        f4k = FOURK_WIDTH / width
        scene = _rescale_scene(scene, f4k, (FOURK_WIDTH, max(1, round(height * f4k))))
    elif factor != 1.0:
        width, height = scene['size']
        scene = _rescale_scene(scene, factor, (max(1, round(width * factor)), max(1, round(height * factor))))
    target.parent.mkdir(parents=True, exist_ok=True)
    coverage = _render_scene_png(scene, target, dpi=dpi)
    return {
        'render': str(target.resolve()),
        'source': 'portable_pcb_png',
        'native_verified': False,
        'hidden_labels': scene['hidden_labels'],
        'pixel_size': list(scene['size']),
        'dpi': dpi,
        'glyph_coverage': coverage,
    }
