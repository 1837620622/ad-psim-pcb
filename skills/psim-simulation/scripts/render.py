"""PSIM 便携渲染：不依赖 PSIM，把建模计划画成与原生导出相近的 SVG/PNG，供排查和预览。

已标定元件按原生导出的形状绘制，其他元件画成带类型名的方框。渲染结果不是原生导出；
交付和对外说明须使用 PSIM 原生出图或真实窗口截图。
"""

from collections import Counter
import json
import math
from pathlib import Path

from canvas import open_canvas, pick_renderer
from psim_plan import (
    CLOCK_RADIUS,
    display_text,
    kind,
    origin,
    ports,
    rotate,
    symbol_box,
    text_origin,
    wire_points,
)

ELEMENT, WIRE, TEXT, DOT = '#0000ff', '#ff0000', '#000000', '#000000'
STROKE = 0.5
NATIVE_MARGIN_PX = 30
# 仿原生（gdi）默认比例与像素对齐：与 PSIM 2026 参考导出（dpi 120）逐像素比对标定，见 docs/VALIDATION.md。
NATIVE_LOOK = {'scale': 1.555, 'offset': (0.5, 0.125)}
# 原生导出不做字距调整，文字起点比按步进排出的位置偏左约 0.75 像素（同上标定；取可行区间的中点）。
NATIVE_TEXT_DX_PX = -0.75


def _bounds(plan):
    boxes = []
    for element in plan['elements']:
        if kind(element) == 'WIRE':
            (x1, y1), (x2, y2) = wire_points(element)
            boxes.append((min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)))
            continue
        box = symbol_box(element)
        start = origin(element)
        if kind(element) == 'LABEL' and start is not None:
            lname = str(element.get('name', ''))
            lw = sum(6.0 * (1.0 if ord(ch) > 0x2E80 else 0.6) for ch in lname)
            box = (start[0] - 4, start[1] - 6, start[0] + 6 + lw, start[1] + 6)
        elif box is None and start is not None:
            box = (start[0] - 10, start[1] - 10, start[0] + 10, start[1] + 10)
        if box:
            boxes.append(box)
        boxes += [tuple(label['AREA']) for label in element.get('textlinks', [])]
    if not boxes:
        raise ValueError('计划里没有可绘制的元件')
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _symbol(canvas, element, shift):
    t, attrs = kind(element), element.get('attributes', {})
    start = origin(element)
    direction = attrs.get('DIRECTION', 0)
    xflip = attrs.get('XFLIP', 0)

    def at(u, v):
        du, dv = rotate((u, v), direction, xflip)
        return start[0] + du - shift[0], start[1] + dv - shift[1]

    def line(*points):
        canvas.lines([at(*p) for p in points], ELEMENT, STROKE)

    def circle(u, v, r, fill=None):
        x, y = at(u, v)
        canvas.ellipse(x, y, r, r, ELEMENT, STROKE, fill)

    if t == 'R':
        # 锯齿：周期 10、振幅约 5.75，从 10.75 到 40.75（与原生导出逐像素比对标定）。
        line((0, 0), (10.75, 0))
        line(*[(10.75, 0)] + [(13.25 + 5 * k, -5.75 if k % 2 == 0 else 5.75) for k in range(6)] + [(40.75, 0)])
        line((40.75, 0), (50, 0))
    elif t == 'L':
        line((0, 0), (10, 0))
        for k in range(4):
            cx = 13.75 + 7.5 * k
            line(*[(cx - 3.75 * math.cos(math.pi * i / 12), -3.75 * math.sin(math.pi * i / 12)) for i in range(13)])
        line((40, 0), (50, 0))
    elif t == 'C':
        line((0, 0), (23.5, 0))
        line((23.5, -7), (23.5, 7))
        line((26.5, -7), (26.5, 7))
        line((26.5, 0), (50, 0))
    elif t in ('VDC', 'VSIN'):
        line((0, 0), (0, 15))
        line((0, 35), (0, 50))
        circle(0, 25, 10)
        if t == 'VDC':
            line((-3, 20.5), (3, 20.5))
            line((0, 17.5), (0, 23.5))
            line((-3, 29.5), (3, 29.5))
        else:
            line(*[(-6 + 12 * i / 16, 25 - 4 * math.sin(2 * math.pi * i / 16)) for i in range(17)])
    elif t == 'VP':
        line((0, 0), (0, -10))
        circle(0, -20, 10)
        x, y = at(0, -20)
        canvas.text(x, y + 3.5, 'V', 9, ELEMENT, 'serif', anchor='middle')
    elif t in ('VP2', 'IP'):
        line((0, 0), (10, 0))
        line((30, 0), (40, 0))
        circle(20, 0, 10)
        x, y = at(20, 0)
        canvas.text(x, y + 3.2, 'V' if t == 'VP2' else 'A', 8, ELEMENT, 'serif', anchor='middle')
    elif t in {'MOSFET', 'DEVICE_MOSFET1'}:
        # N-MOSFET + 体二极管（PORTS: D=(0,0), S=(0,50), G=(-20,30)）
        line((0, 0), (0, 15), (-5, 15))
        line((0, 50), (0, 35), (-5, 35))
        line((-5, 12), (-5, 38))
        line((-9, 14), (-9, 36))
        line((-20, 30), (-9, 30))
        # 体二极管
        line((0, 15), (10, 15), (10, 22))
        line((6, 22), (14, 22))
        line((6, 28), (14, 28), (10, 22), (6, 28))
        line((10, 28), (10, 35), (0, 35))
        if t == 'DEVICE_MOSFET1':
            circle(0, 25, 17)
    elif t == 'DIODE':
        line((0, 0), (18, 0))
        line((32, 0), (50, 0))
        line((18, -8), (18, 8), (32, 0), (18, -8))
        line((32, -8), (32, 8))
    elif t in ('TF_IDEAL', 'TF_1F_1'):
        # 原边 (0,0)-(0,50)，副边 (50,0)-(50,50)，中间双磁芯线 + 同名端实心点
        for k in range(4):
            cy = 10 + 10 * k
            line(
                *[
                    (12 + 6 * math.cos(math.pi * (i / 10 - 0.5)), cy + 5 * math.sin(math.pi * (i / 10 - 0.5)))
                    for i in range(11)
                ]
            )
            line(
                *[
                    (38 - 6 * math.cos(math.pi * (i / 10 - 0.5)), cy + 5 * math.sin(math.pi * (i / 10 - 0.5)))
                    for i in range(11)
                ]
            )
        line((0, 0), (12, 0), (12, 5))
        line((0, 50), (12, 50), (12, 45))
        line((50, 0), (38, 0), (38, 5))
        line((50, 50), (38, 50), (38, 45))
        line((23, 2), (23, 48))
        line((27, 2), (27, 48))
        circle(8, 8, 1.8, ELEMENT)
        circle(42, 8, 1.8, ELEMENT)
    elif t == 'GATING':
        canvas.rect(*at(-38, -8), *at(-6, 8), ELEMENT, STROKE)
        line((-6, 0), (0, 0))
        line((-32, 4), (-26, 4), (-26, -4), (-18, -4), (-18, 4), (-12, 4))
    elif t == 'VTRI':
        line((0, 0), (0, 15))
        line((0, 35), (0, 50))
        circle(0, 25, 10)
        line((-6, 29), (-2, 21), (2, 29), (6, 21))
    elif t in ('COMP', 'COMP2'):
        line((0, 0), (10, 0))
        line((0, 20), (10, 20))
        line((10, -8), (10, 28), (42, 10), (10, -8))
        line((42, 10), (50, 10))
        if t == 'COMP2':
            line((32, 20), (50, 20))
    elif t in ('PI', 'ZOH', 'P'):
        line((0, 0), (10, 0))
        line((40, 0), (50, 0))
        canvas.rect(*at(10, -9), *at(40, 9), ELEMENT, STROKE)
        x, y = at(25, 0)
        canvas.text(x, y + 2.5, t, 6.5, ELEMENT, 'sans', anchor='middle')
    elif t == 'SUM2':
        line((0, 0), (12, 0))
        line((28, 0), (40, 0))
        line((20, 20), (20, 8))
        circle(20, 0, 8)
        line((16, 0), (24, 0))
        line((20, -4), (20, 4))
    elif t == 'LABEL':
        x, y = at(0, 0)
        circle(0, 0, 2.0, ELEMENT)
        canvas.text(x + 4, y + 2, str(element.get('name', '')), 6, TEXT, 'sans')
    elif t == 'VSEN':
        line((0, 0), (10, 0))
        line((0, 20), (10, 20))
        canvas.rect(*at(10, -6), *at(40, 26), ELEMENT, STROKE)
        line((40, 10), (50, 10))
        x, y = at(25, 10)
        canvas.text(x, y + 2.5, 'VS', 6, ELEMENT, 'sans', anchor='middle')
    elif t == 'ISEN':
        line((0, 0), (40, 0))
        line((20, 0), (20, 10))
        circle(20, 0, 5)
    elif t == 'GROUND':
        line((0, 0), (0, 10))
        for offset, half in ((10, 6.5), (13.5, 4), (16.5, 1.8)):
            line((-half, offset), (half, offset))
    elif t == 'SIMCONTROL':
        x, y = start[0] - shift[0], start[1] - shift[1]
        r = CLOCK_RADIUS
        canvas.ellipse(x, y, r, r, ELEMENT, STROKE)
        canvas.lines([(x, y - r), (x, y), (x + r, y)], ELEMENT, STROKE)
        canvas.lines([(x - r, y), (x - r + 4, y)], ELEMENT, STROKE)
        canvas.lines([(x, y + r), (x, y + r - 4)], ELEMENT, STROKE)
        return
    else:
        canvas.rect(*at(-10, -10), *at(10, 10), ELEMENT, STROKE)
        x, y = at(0, 0)
        canvas.text(x, y + 2, t, 5, ELEMENT, 'sans', anchor='middle')
    if str(attrs.get('CurrentFlag', 0)) == '1':
        circle(5, -6, 0.8)


def _fit_em(value, base, max_w):
    size = base
    while size > 3.0:
        total = 0.0
        for ch in str(value):
            total += 1.0 if ord(ch) > 0x2E80 else (0.62 if ch.isupper() or ch.isdigit() else 0.5)
        if total * size <= max_w:
            break
        size -= 0.25
    return size


def _title_block(canvas, width, height, margin, info, band):
    """底部预留带内的右下角紧凑图签（y_up=False，y 向下递增），完全不与电路内容重叠。"""
    ink = '#000000'
    tb_w = min(180.0, max(90.0, min(round(width * 0.28), width - 2 * margin)))
    tb_h = 22.0
    x2 = width - margin
    y2 = height - margin - 3.0
    y1 = y2 - tb_h
    x1 = x2 - tb_w
    split = y1 + tb_h * 0.5
    page_w = min(34.0, tb_w * 0.3)
    canvas.rect(x1, y1, x2, y2, ink, 0.6, '#ffffff')
    canvas.lines([(x1, split), (x2, split)], ink, 0.35)
    canvas.lines([(x2 - page_w, y1), (x2 - page_w, y2)], ink, 0.35)
    title = str(info.get('title') or 'Schematic')
    design = str(info.get('design') or title)
    page = str(info.get('page') or '1 / 1')
    rev = str(info.get('rev') or 'A')
    pad = 3.0
    title_em = _fit_em(title, 6.4, tb_w - page_w - 2 * pad)
    canvas.text(x1 + pad, y1 + 8.5, title, title_em, ink, 'sans', bold=True)
    canvas.text(x2 - page_w / 2, y1 + 8.5, page, _fit_em(page, 6.0, page_w - 2 * pad), ink, 'sans', anchor='middle')
    canvas.text(x1 + pad, split + 8.5, design, _fit_em(design, 5.4, tb_w - page_w - 2 * pad), ink, 'sans')
    canvas.text(
        x2 - page_w / 2,
        split + 8.5,
        f'REV {rev}',
        _fit_em(f'REV {rev}', 5.6, page_w - 2 * pad),
        ink,
        'sans',
        anchor='middle',
    )


def render_plan(plan, target, scale=None, margin=20, title_block=False, title_info=None, **canvas_options):
    """渲染为 .svg 或 .png；PNG 默认仿原生（gdi，需要 Pillow），否则用 resvg-py 或 Pillow。"""
    if scale is not None:
        scale = float(scale)
        if not math.isfinite(scale) or scale <= 0:
            raise ValueError(f'scale 须为有限正数：{scale}')
    scale, canvas_options = pick_renderer(target, scale, canvas_options, NATIVE_LOOK)
    x1, y1, x2, y2 = _bounds(plan)
    # 平移量取整到像素：计划坐标到像素的小数部分与取景无关，栅格对齐只取决于坐标本身（和原生一致）。
    shift = tuple(math.floor((v - margin) * scale) / scale for v in (x1, y1))
    band = 30 if title_block else 0
    width, height = x2 + margin - shift[0], y2 + margin + band - shift[1]
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    canvas = open_canvas(target, width, height, scale, '#ffffff', y_up=False, **canvas_options)
    connections = Counter()
    wires = []
    for element in plan['elements']:
        if kind(element) == 'WIRE':
            a, b = wire_points(element)
            wires.append((a, b))
            connections.update([a, b])
            canvas.lines([(a[0] - shift[0], a[1] - shift[1]), (b[0] - shift[0], b[1] - shift[1])], WIRE, STROKE)
        elif kind(element) not in ('TEXT', 'TEXTLINK') and origin(element) is not None:
            _symbol(canvas, element, shift)
            connections.update(ports(element))

    def inside(p, segment):
        (ax, ay), (bx, by) = segment
        return (ax == bx == p[0] and min(ay, by) < p[1] < max(ay, by)) or (
            ay == by == p[1] and min(ax, bx) < p[0] < max(ax, bx)
        )

    # PSIM 在三个及以上连接汇合处画实心连接点。
    for p, count in connections.items():
        if count >= 3 or (count >= 1 and any(inside(p, s) for s in wires)):
            canvas.ellipse(p[0] - shift[0], p[1] - shift[1], 1.5, 1.5, DOT, 0.3, DOT)
    nudge = NATIVE_TEXT_DX_PX / canvas.sx if canvas.renderer == 'gdi' else 0
    for element in plan['elements']:
        for label in element.get('textlinks', []):
            x, baseline, em = text_origin(label)
            value = display_text(element, label['FieldName'])
            canvas.text(x - shift[0] + nudge, baseline - shift[1], value, em, TEXT, 'sans')
    if title_block:
        _title_block(canvas, width, height, margin, title_info or {}, band)
    if canvas.renderer == 'gdi':
        # PSIM 原生导出以墨迹范围为准，四周各留 30 像素。
        canvas.crop_to_ink(NATIVE_MARGIN_PX)
    canvas.save(target, '#ffffff')
    return {
        'render': str(target.resolve()),
        'source': 'portable_render',
        'renderer': canvas.renderer,
        'native_verified': False,
        'font_profile': canvas.font_profile,
        'glyph_coverage': canvas.glyph_coverage(),
        'pixel_size': list(getattr(canvas, 'final', canvas.size)),
        'note': '便携渲染，不是 PSIM 原生导出',
    }


def render_file(source, target, scale=None, **canvas_options):
    source = Path(source)
    if source.suffix.lower() != '.json':
        raise ValueError('便携渲染读取建模计划 JSON；psimsch 是 PSIM 私有二进制格式，需在 Windows 上原生导出')
    plan = json.loads(source.read_text(encoding='utf-8-sig'))
    title = str(plan.get('name') or source.stem)
    info = {'title': title, 'design': str(plan.get('name') or source.stem), 'page': '1 / 1', 'rev': 'A'}
    return render_plan(plan, target, scale, title_block=True, title_info=info, **canvas_options)
