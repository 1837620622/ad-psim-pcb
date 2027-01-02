"""纯 Python 标准库 KiCad PCB（.kicad_pcb，KiCad 6/7/8/9）S-expression 读取器。

解析范围：
- 板框（Edge.Cuts 上的 gr_rect / gr_line）与内部机械隔离铣槽（Edge.Cuts 内闭合矩形/直线）
- 网络列表 (net id "name")
- 封装器件 (footprint ...)：位号、封装名、坐标、层、近似包络尺寸
- 铜箔走线 (segment ...)：起终点、线宽、层、网络名
- 过孔 (via ...)：坐标、焊盘直径、钻孔直径、网络名

本模块零第三方依赖，在未安装 kicad-cli 时仍可完整驱动审板与预览。
"""

from pathlib import Path


def parse_sexpr(text):
    """简易高效的纯标准库 S-expression 解析器。"""
    tokens = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c in ('(', ')'):
            tokens.append(c)
            i += 1
        elif c == '"':
            j = i + 1
            buf = []
            while j < n:
                ch = text[j]
                if ch == '\\' and j + 1 < n:
                    buf.append(text[j + 1])
                    j += 2
                elif ch == '"':
                    j += 1
                    break
                else:
                    buf.append(ch)
                    j += 1
            tokens.append(('STR', ''.join(buf)))
            i = j
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in ('(', ')'):
                j += 1
            tokens.append(text[i:j])
            i = j

    stack = [[]]
    for tok in tokens:
        if tok == '(':
            node = []
            stack[-1].append(node)
            stack.append(node)
        elif tok == ')':
            if len(stack) > 1:
                stack.pop()
        elif isinstance(tok, tuple) and tok[0] == 'STR':
            stack[-1].append(tok[1])
        else:
            stack[-1].append(tok)
    return stack[0][0] if stack[0] else []


def _find_all(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def _find_one(node, key):
    for c in node:
        if isinstance(c, list) and c and c[0] == key:
            return c
    return None


def _norm_layer(kicad_layer):
    s = str(kicad_layer or '')
    if s.startswith('F.'):
        return 'Top'
    if s.startswith('B.'):
        return 'Bottom'
    return s


def _clean_net_name(name):
    s = str(name or '').strip()
    return s.lstrip('/') if s.startswith('/') else s


def _fp_role(ref, fp_name, val=''):
    u_ref = str(ref or '').upper()
    u_fp = str(fp_name or '').upper()
    u_val = str(val or '').upper()
    if u_ref.startswith('T') and not u_ref.startswith(('TP', 'TVS')):
        return 'transformer'
    if u_ref.startswith('Q'):
        return 'mosfet'
    drv_keys = ('UCC21', '1ED', 'ISO58', 'SI82')
    if u_ref.startswith('DRV') or any(k in u_fp or k in u_val for k in drv_keys):
        return 'driver'
    small_diode_pkgs = ('SOD-123', 'SOD-323', 'SOD-523', 'SOT-23', 'SC-70', '0402', '0603', '0805')
    if u_ref.startswith('D') and not u_ref.startswith('DRV'):
        if any(k in u_fp for k in small_diode_pkgs):
            return ''
        return 'diode'
    iso_keys = (
        'DW-16',
        'SOIC-8W',
        'SOIC-16W',
        'SO-4',
        'SIP-7-ISO',
        'ISO7',
        'AMC13',
        'ADUM',
        'TLP',
        'PC817',
    )
    if any(k in u_fp or k in u_val for k in iso_keys):
        return 'isolator'
    return ''


def _circle_from_3pts(p1, p2, p3):
    """由三点（KiCad arc 的 start/mid/end）求圆心，共线时返回 None。"""
    (ax, ay), (bx, by), (cx, cy) = p1, p2, p3
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return None
    a2, b2, c2 = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    return ux, uy


def _arc_extreme_points(center, radius, p_start, p_mid, p_end):
    """返回圆弧（从 start 经 mid 扫到 end）实际覆盖的四向极值点，不只是三点本身。"""
    import math

    cx, cy = center
    tau = 2.0 * math.pi
    a0 = math.atan2(p_start[1] - cy, p_start[0] - cx)
    am = math.atan2(p_mid[1] - cy, p_mid[0] - cx)
    a1 = math.atan2(p_end[1] - cy, p_end[0] - cx)
    ccw_span = (a1 - a0) % tau
    ccw_mid = (am - a0) % tau
    if ccw_mid <= ccw_span:
        lo, hi = a0, a0 + ccw_span
    else:
        lo, hi = a0 - (tau - ccw_span), a0
    pts = [p_start, p_end]
    step = math.pi / 2.0
    for k in range(math.floor(lo / step), math.ceil(hi / step) + 1):
        a = k * step
        if lo - 1e-9 <= a <= hi + 1e-9:
            pts.append((cx + radius * math.cos(a), cy + radius * math.sin(a)))
    return pts


def _discretize_arc(p_start, p_mid, p_end, min_segs=4, max_segs=32):
    """按三点圆弧离散为折线段列表 [(x1, y1), ...]；共线时回退 [p_start, p_mid, p_end]。"""
    import math

    center = _circle_from_3pts(p_start, p_mid, p_end)
    if center is None:
        return [p_start, p_mid, p_end]
    cx, cy = center
    r = math.hypot(p_start[0] - cx, p_start[1] - cy)
    if r < 1e-6:
        return [p_start, p_end]
    tau = 2.0 * math.pi
    a0 = math.atan2(p_start[1] - cy, p_start[0] - cx)
    am = math.atan2(p_mid[1] - cy, p_mid[0] - cx)
    a1 = math.atan2(p_end[1] - cy, p_end[0] - cx)
    ccw_span = (a1 - a0) % tau
    ccw_mid = (am - a0) % tau
    if ccw_mid <= ccw_span:
        span = ccw_span
        step_sign = 1.0
    else:
        span = tau - ccw_span
        step_sign = -1.0
    n_segs = max(min_segs, min(max_segs, int(math.ceil(span / (math.pi / 16.0)))))
    pts = [p_start]
    for i in range(1, n_segs):
        ang = a0 + step_sign * span * (i / n_segs)
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    pts.append(p_end)
    return pts


def _closed_line_loops(lines, tol=0.05):
    """将 Edge.Cuts 线段拼合为闭合环路，返回顶点列表集合 [chain, ...]。"""
    unused = list(lines)
    loops = []

    def close(p, q):
        return abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol

    while unused:
        x1, y1, x2, y2 = unused.pop(0)
        chain = [(x1, y1), (x2, y2)]
        progressed = True
        while progressed and not close(chain[0], chain[-1]):
            progressed = False
            for idx, (ax, ay, bx, by) in enumerate(unused):
                if close(chain[-1], (ax, ay)):
                    chain.append((bx, by))
                    unused.pop(idx)
                    progressed = True
                    break
                if close(chain[-1], (bx, by)):
                    chain.append((ax, ay))
                    unused.pop(idx)
                    progressed = True
                    break
        if len(chain) >= 4 and close(chain[0], chain[-1]):
            loops.append(chain)
    return loops


def _loop_slot_geometry(pts, tx, ty):
    """由闭合环路顶点估算槽中心线起终点与垂向宽度，支持水平、垂直、斜槽与跑道槽。"""
    import math

    if len(pts) < 3:
        return None
    wpts = [(tx(px), ty(py)) for px, py in pts]
    # 去掉闭合尾点重复
    if len(wpts) >= 2 and math.hypot(wpts[0][0] - wpts[-1][0], wpts[0][1] - wpts[-1][1]) < 1e-6:
        wpts = wpts[:-1]
    if len(wpts) < 3:
        return None
    # 主方向优先取闭合环路的最长边向量（矩形/跑道槽的长边平行于槽轴，绝不用对角线！）
    best_edge = (0.0, 0.0, 0.0)
    for i in range(len(wpts)):
        p1, p2 = wpts[i], wpts[(i + 1) % len(wpts)]
        el = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        if el > best_edge[0]:
            best_edge = (el, p2[0] - p1[0], p2[1] - p1[1])
    if best_edge[0] >= 1e-6:
        ux, uy = best_edge[1] / best_edge[0], best_edge[2] / best_edge[0]
    else:
        return None
    nx, ny = -uy, ux
    projs_t = [p[0] * ux + p[1] * uy for p in wpts]
    projs_n = [p[0] * nx + p[1] * ny for p in wpts]
    t_lo, t_hi = min(projs_t), max(projs_t)
    n_lo, n_hi = min(projs_n), max(projs_n)
    width = n_hi - n_lo
    length = t_hi - t_lo
    if width <= 0.05 or width > 8.0 or length < 4.0:
        return None
    n_mid = 0.5 * (n_lo + n_hi)
    sx1, sy1 = ux * t_lo + nx * n_mid, uy * t_lo + ny * n_mid
    sx2, sy2 = ux * t_hi + nx * n_mid, uy * t_hi + ny * n_mid
    return {
        'x1_mm': round(sx1, 3),
        'y1_mm': round(sy1, 3),
        'x2_mm': round(sx2, 3),
        'y2_mm': round(sy2, 3),
        'width_mm': round(width, 2),
    }


def ingest_kicad_pcb(path):
    """读取 .kicad_pcb 文件为标准 pcb-ir.json 字典。"""
    import math

    p = Path(path)
    tree = parse_sexpr(p.read_text(encoding='utf-8-sig', errors='replace'))
    if not tree or tree[0] != 'kicad_pcb':
        raise ValueError(f'不是有效的 KiCad PCB 文件：{p}')

    net_map = {}
    for n in _find_all(tree, 'net'):
        if len(n) >= 3:
            net_map[str(n[1])] = _clean_net_name(n[2])

    # 解析板框与内部隔离槽（兼容顶层及封装内 Edge.Cuts 图元、gr_rect/poly/line/arc/circle 与 NPTH oval 槽孔）
    edge_xs, edge_ys = [], []
    edge_rects = []  # [(bbox, pts)]
    edge_lines = []
    npth_oval_slots = []  # [(x1, y1, x2, y2, width)]

    def _add_edge_rect(x1, y1, x2, y2):
        lo_x, hi_x = min(x1, x2), max(x1, x2)
        lo_y, hi_y = min(y1, y2), max(y1, y2)
        pts = [(lo_x, lo_y), (hi_x, lo_y), (hi_x, hi_y), (lo_x, hi_y)]
        edge_rects.append(((lo_x, lo_y, hi_x, hi_y), pts))
        edge_xs.extend([lo_x, hi_x])
        edge_ys.extend([lo_y, hi_y])

    def _add_edge_arc(p_start, p_mid, p_end):
        for px, py in (p_start, p_mid, p_end):
            edge_xs.append(px)
            edge_ys.append(py)
        center = _circle_from_3pts(p_start, p_mid, p_end)
        if center is not None:
            r = math.hypot(p_start[0] - center[0], p_start[1] - center[1])
            for px, py in _arc_extreme_points(center, r, p_start, p_mid, p_end):
                edge_xs.append(px)
                edge_ys.append(py)
        disc = _discretize_arc(p_start, p_mid, p_end, min_segs=4, max_segs=16)
        for pa, pb in zip(disc, disc[1:]):
            edge_lines.append((pa[0], pa[1], pb[0], pb[1]))

    for gr in _find_all(tree, 'gr_rect'):
        lay = _find_one(gr, 'layer')
        if lay and len(lay) >= 2 and lay[1] == 'Edge.Cuts':
            st = _find_one(gr, 'start')
            ed = _find_one(gr, 'end')
            if st and ed:
                _add_edge_rect(float(st[1]), float(st[2]), float(ed[1]), float(ed[2]))
    for gp in _find_all(tree, 'gr_poly'):
        lay = _find_one(gp, 'layer')
        if lay and len(lay) >= 2 and lay[1] == 'Edge.Cuts':
            pts_node = _find_one(gp, 'pts')
            pts = [(float(pt[1]), float(pt[2])) for pt in _find_all(pts_node or [], 'xy') if len(pt) >= 3]
            if pts:
                xs = [pt[0] for pt in pts]
                ys = [pt[1] for pt in pts]
                edge_rects.append(((min(xs), min(ys), max(xs), max(ys)), pts))
                edge_xs.extend(xs)
                edge_ys.extend(ys)
    for gl in _find_all(tree, 'gr_line'):
        lay = _find_one(gl, 'layer')
        if lay and len(lay) >= 2 and lay[1] == 'Edge.Cuts':
            st = _find_one(gl, 'start')
            ed = _find_one(gl, 'end')
            if st and ed:
                x1, y1 = float(st[1]), float(st[2])
                x2, y2 = float(ed[1]), float(ed[2])
                edge_lines.append((x1, y1, x2, y2))
                edge_xs.extend([x1, x2])
                edge_ys.extend([y1, y2])
    for ga in _find_all(tree, 'gr_arc'):
        lay = _find_one(ga, 'layer')
        if lay and len(lay) >= 2 and lay[1] == 'Edge.Cuts':
            pts = {}
            for tag in ('start', 'mid', 'end'):
                pt = _find_one(ga, tag)
                if pt and len(pt) >= 3:
                    pts[tag] = (float(pt[1]), float(pt[2]))
            if len(pts) == 3:
                _add_edge_arc(pts['start'], pts['mid'], pts['end'])
            else:
                for px, py in pts.values():
                    edge_xs.append(px)
                    edge_ys.append(py)
    for gc in _find_all(tree, 'gr_circle'):
        lay = _find_one(gc, 'layer')
        if lay and len(lay) >= 2 and lay[1] == 'Edge.Cuts':
            ct = _find_one(gc, 'center')
            ed = _find_one(gc, 'end')
            if ct and ed and len(ct) >= 3 and len(ed) >= 3:
                cx, cy = float(ct[1]), float(ct[2])
                r = math.hypot(float(ed[1]) - cx, float(ed[2]) - cy)
                edge_xs.extend([cx - r, cx + r])
                edge_ys.extend([cy - r, cy + r])

    # 封装内 Edge.Cuts 图元与 NPTH oval 机械槽孔
    for fp in _find_all(tree, 'footprint'):
        fat = _find_one(fp, 'at')
        fx = float(fat[1]) if fat and len(fat) >= 3 else 0.0
        fy = float(fat[2]) if fat and len(fat) >= 3 else 0.0
        frot = float(fat[3]) if fat and len(fat) >= 4 else 0.0
        frad = math.radians(-frot)
        fca, fsa = math.cos(frad), math.sin(frad)

        def _fp_to_world(lx, ly, fx=fx, fy=fy, fca=fca, fsa=fsa):
            return (fx + lx * fca - ly * fsa, fy + lx * fsa + ly * fca)

        for tag in ('fp_line', 'fp_rect'):
            for item in _find_all(fp, tag):
                il = _find_one(item, 'layer')
                if il and len(il) >= 2 and il[1] == 'Edge.Cuts':
                    st, ed = _find_one(item, 'start'), _find_one(item, 'end')
                    if st and ed and len(st) >= 3 and len(ed) >= 3:
                        if tag == 'fp_line':
                            p1 = _fp_to_world(float(st[1]), float(st[2]))
                            p2 = _fp_to_world(float(ed[1]), float(ed[2]))
                            edge_lines.append((p1[0], p1[1], p2[0], p2[1]))
                            edge_xs.extend([p1[0], p2[0]])
                            edge_ys.extend([p1[1], p2[1]])
                        else:
                            lx1, ly1 = float(st[1]), float(st[2])
                            lx2, ly2 = float(ed[1]), float(ed[2])
                            wpts = [
                                _fp_to_world(lx1, ly1),
                                _fp_to_world(lx2, ly1),
                                _fp_to_world(lx2, ly2),
                                _fp_to_world(lx1, ly2),
                            ]
                            xs_r = [pt[0] for pt in wpts]
                            ys_r = [pt[1] for pt in wpts]
                            edge_rects.append(((min(xs_r), min(ys_r), max(xs_r), max(ys_r)), wpts))
                            edge_xs.extend(xs_r)
                            edge_ys.extend(ys_r)
        for item in _find_all(fp, 'fp_poly'):
            il = _find_one(item, 'layer')
            if il and len(il) >= 2 and il[1] == 'Edge.Cuts':
                pts_node = _find_one(item, 'pts')
                wpts = [
                    _fp_to_world(float(pt[1]), float(pt[2])) for pt in _find_all(pts_node or [], 'xy') if len(pt) >= 3
                ]
                if wpts:
                    xs_p = [pt[0] for pt in wpts]
                    ys_p = [pt[1] for pt in wpts]
                    edge_rects.append(((min(xs_p), min(ys_p), max(xs_p), max(ys_p)), wpts))
                    edge_xs.extend(xs_p)
                    edge_ys.extend(ys_p)
        for item in _find_all(fp, 'fp_arc'):
            il = _find_one(item, 'layer')
            if il and len(il) >= 2 and il[1] == 'Edge.Cuts':
                pts = {}
                for end_tag in ('start', 'mid', 'end'):
                    pt = _find_one(item, end_tag)
                    if pt and len(pt) >= 3:
                        pts[end_tag] = _fp_to_world(float(pt[1]), float(pt[2]))
                if len(pts) == 3:
                    _add_edge_arc(pts['start'], pts['mid'], pts['end'])
        for pad in _find_all(fp, 'pad'):
            if len(pad) >= 4 and pad[2] == 'np_thru_hole' and pad[3] == 'oval':
                dr = _find_one(pad, 'drill')
                pat = _find_one(pad, 'at')
                if dr and len(dr) >= 4 and dr[1] == 'oval' and pat and len(pat) >= 3:
                    dw, dh = float(dr[2]), float(dr[3])
                    long_d, short_d = max(dw, dh), min(dw, dh)
                    if long_d >= 4.0 and short_d <= 8.0:
                        prot = float(pat[3]) if len(pat) >= 4 else 0.0
                        w_center = _fp_to_world(float(pat[1]), float(pat[2]))
                        # KiCad 6+ 的 pad `at` 角度是板坐标绝对角（已含封装旋转），只取 -prot；
                        # 位置仍由 _fp_to_world 按封装 frot 换算。
                        ang = math.radians(-prot + (0.0 if dw >= dh else 90.0))
                        half = long_d * 0.5
                        dx, dy = math.cos(ang) * half, math.sin(ang) * half
                        npth_oval_slots.append(
                            (w_center[0] - dx, w_center[1] - dy, w_center[0] + dx, w_center[1] + dy, short_d)
                        )

    line_loops = _closed_line_loops(edge_lines)
    all_shapes = list(edge_rects)
    for chain in line_loops:
        xs_c = [pt[0] for pt in chain]
        ys_c = [pt[1] for pt in chain]
        all_shapes.append(((min(xs_c), min(ys_c), max(xs_c), max(ys_c)), chain))

    # 全部 Edge.Cuts 图元（含圆弧/圆极值点）的整体外包络
    env_box = (min(edge_xs), min(edge_ys), max(edge_xs), max(edge_ys)) if edge_xs and edge_ys else None
    # 最大包围矩形作为外板框；只要整体外包络确实越出最大闭合环路（如圆角板框/弧边），就取整体外包络
    outer_box = max((b for b, _ in all_shapes), key=lambda b: (b[2] - b[0]) * (b[3] - b[1])) if all_shapes else None
    if env_box is not None:
        if outer_box is None:
            outer_box = env_box
        else:
            extends = (
                env_box[0] < outer_box[0] - 0.01
                or env_box[1] < outer_box[1] - 0.01
                or env_box[2] > outer_box[2] + 0.01
                or env_box[3] > outer_box[3] + 0.01
            )
            if extends:
                outer_box = env_box
    min_x = outer_box[0] if outer_box else (min(edge_xs) if edge_xs else 0.0)
    min_y = outer_box[1] if outer_box else (min(edge_ys) if edge_ys else 0.0)
    max_x = outer_box[2] if outer_box else (max(edge_xs) if edge_xs else 240.0)
    max_y = outer_box[3] if outer_box else (max(edge_ys) if edge_ys else 140.0)
    bw = round(max_x - min_x, 2) if max_x > min_x else 240.0
    bh = round(max_y - min_y, 2) if max_y > min_y else 140.0

    # 将 KiCad y 向下坐标转换为本技能 y 向上坐标系
    def tx(x):
        return round(float(x) - min_x, 3)

    def ty(y):
        return round(bh - (float(y) - min_y), 3)

    slots = []
    for bbox, pts in all_shapes:
        if outer_box is not None and bbox == outer_box:
            continue
        rx1, ry1, rx2, ry2 = bbox
        if (rx2 - rx1) >= bw - 0.05 and (ry2 - ry1) >= bh - 0.05:
            continue
        s_geom = _loop_slot_geometry(pts, tx, ty)
        if s_geom is not None:
            slots.append(s_geom)
    for ox1, oy1, ox2, oy2, ow in npth_oval_slots:
        slots.append(
            {
                'x1_mm': tx(ox1),
                'y1_mm': ty(oy1),
                'x2_mm': tx(ox2),
                'y2_mm': ty(oy2),
                'width_mm': round(ow, 2),
            }
        )

    # 封装器件（含 Pin-1 原点偏移修正与 CrtYd 优先）
    components = []
    for fp in _find_all(tree, 'footprint'):
        fp_name = str(fp[1]) if len(fp) > 1 else ''
        lay = _find_one(fp, 'layer')
        layer = _norm_layer(lay[1] if lay and len(lay) >= 2 else 'F.Cu')
        at = _find_one(fp, 'at')
        x = tx(float(at[1])) if at and len(at) >= 3 else 0.0
        y = ty(float(at[2])) if at and len(at) >= 3 else 0.0
        rot = float(at[3]) if at and len(at) >= 4 else 0.0
        ref = ''
        val = ''
        for prop in _find_all(fp, 'property'):
            if len(prop) >= 3:
                if prop[1] == 'Reference':
                    ref = str(prop[2])
                elif prop[1] == 'Value':
                    val = str(prop[2])
        if not ref:
            for ft in _find_all(fp, 'fp_text'):
                if len(ft) >= 3:
                    if ft[1] == 'reference':
                        ref = str(ft[2])
                    elif ft[1] == 'value' and not val:
                        val = str(ft[2])
        # 优先读取 CrtYd（含 fp_rect/fp_line/fp_poly/fp_circle/fp_arc），否则从焊盘包围盒估算并叠加旋转中心偏移
        cxs, cys = [], []
        for tag in ('fp_rect', 'fp_line'):
            for item in _find_all(fp, tag):
                il = _find_one(item, 'layer')
                if il and len(il) >= 2 and str(il[1]).endswith('.CrtYd'):
                    for end_tag in ('start', 'end'):
                        pt = _find_one(item, end_tag)
                        if pt and len(pt) >= 3:
                            cxs.append(float(pt[1]))
                            cys.append(float(pt[2]))
        for item in _find_all(fp, 'fp_poly'):
            il = _find_one(item, 'layer')
            if il and len(il) >= 2 and str(il[1]).endswith('.CrtYd'):
                pts_node = _find_one(item, 'pts')
                for pt in _find_all(pts_node or [], 'xy'):
                    if len(pt) >= 3:
                        cxs.append(float(pt[1]))
                        cys.append(float(pt[2]))
        for item in _find_all(fp, 'fp_circle'):
            il = _find_one(item, 'layer')
            if il and len(il) >= 2 and str(il[1]).endswith('.CrtYd'):
                ct, ed = _find_one(item, 'center'), _find_one(item, 'end')
                if ct and ed and len(ct) >= 3 and len(ed) >= 3:
                    ccx, ccy = float(ct[1]), float(ct[2])
                    cr = math.hypot(float(ed[1]) - ccx, float(ed[2]) - ccy)
                    cxs.extend([ccx - cr, ccx + cr])
                    cys.extend([ccy - cr, ccy + cr])
        for item in _find_all(fp, 'fp_arc'):
            il = _find_one(item, 'layer')
            if il and len(il) >= 2 and str(il[1]).endswith('.CrtYd'):
                pts_a = {}
                for end_tag in ('start', 'mid', 'end'):
                    pt = _find_one(item, end_tag)
                    if pt and len(pt) >= 3:
                        pts_a[end_tag] = (float(pt[1]), float(pt[2]))
                if len(pts_a) == 3:
                    center = _circle_from_3pts(pts_a['start'], pts_a['mid'], pts_a['end'])
                    if center is not None:
                        cr = math.hypot(pts_a['start'][0] - center[0], pts_a['start'][1] - center[1])
                        for px, py in _arc_extreme_points(center, cr, pts_a['start'], pts_a['mid'], pts_a['end']):
                            cxs.append(px)
                            cys.append(py)
                    else:
                        for px, py in pts_a.values():
                            cxs.append(px)
                            cys.append(py)
        if not cxs:
            for pad in _find_all(fp, 'pad'):
                pat = _find_one(pad, 'at')
                psz = _find_one(pad, 'size')
                if pat and len(pat) >= 3:
                    px_l, py_l = float(pat[1]), float(pat[2])
                    pad_rot = float(pat[3]) if len(pat) >= 4 else 0.0
                    pw = float(psz[1]) if psz and len(psz) >= 3 else 1.5
                    ph = float(psz[2]) if psz and len(psz) >= 3 else pw
                    rel_rad = math.radians(pad_rot - rot)
                    eff_w = abs(pw * math.cos(rel_rad)) + abs(ph * math.sin(rel_rad))
                    eff_h = abs(pw * math.sin(rel_rad)) + abs(ph * math.cos(rel_rad))
                    cxs.extend([px_l - eff_w / 2, px_l + eff_w / 2])
                    cys.extend([py_l - eff_h / 2, py_l + eff_h / 2])
        w_mm = round(max(0.4, max(cxs) - min(cxs)), 2) if cxs else 2.0
        h_mm = round(max(0.4, max(cys) - min(cys)), 2) if cys else 2.0
        # Pin-1 原点偏移修正：把局部包围盒中心按封装旋转角叠加到世界坐标（KiCad 逆时针为正、Y 向下）
        if cxs and cys:
            cx_loc = (min(cxs) + max(cxs)) / 2.0
            cy_loc = (min(cys) + max(cys)) / 2.0
            if abs(cx_loc) > 0.05 or abs(cy_loc) > 0.05:
                rad = math.radians(-rot)
                wx_off = cx_loc * math.cos(rad) - cy_loc * math.sin(rad)
                wy_off = cx_loc * math.sin(rad) + cy_loc * math.cos(rad)
                x = round(x + wx_off, 3)
                y = round(y - wy_off, 3)
        if ref:
            components.append(
                {
                    'ref': ref,
                    'footprint': fp_name.split(':')[-1],
                    'value': val,
                    'layer': layer,
                    'x_mm': x,
                    'y_mm': y,
                    'rotation': rot,
                    'width_mm': w_mm,
                    'height_mm': h_mm,
                    'role': _fp_role(ref, fp_name, val),
                }
            )

    # 走线（含 segment 与 arc 离散段）
    tracks = []
    for seg in _find_all(tree, 'segment'):
        st = _find_one(seg, 'start')
        ed = _find_one(seg, 'end')
        wd = _find_one(seg, 'width')
        lay = _find_one(seg, 'layer')
        nt = _find_one(seg, 'net')
        if st and ed and wd:
            net_id = str(nt[1]) if nt and len(nt) >= 2 else '0'
            tracks.append(
                {
                    'net': net_map.get(net_id, net_id),
                    'layer': _norm_layer(lay[1] if lay and len(lay) >= 2 else 'F.Cu'),
                    'x1_mm': tx(st[1]),
                    'y1_mm': ty(st[2]),
                    'x2_mm': tx(ed[1]),
                    'y2_mm': ty(ed[2]),
                    'width_mm': float(wd[1]),
                }
            )
    for arc in _find_all(tree, 'arc'):
        st = _find_one(arc, 'start')
        md = _find_one(arc, 'mid')
        ed = _find_one(arc, 'end')
        wd = _find_one(arc, 'width')
        lay = _find_one(arc, 'layer')
        nt = _find_one(arc, 'net')
        if st and md and ed and wd:
            net_id = str(nt[1]) if nt and len(nt) >= 2 else '0'
            raw_pts = _discretize_arc(
                (float(st[1]), float(st[2])),
                (float(md[1]), float(md[2])),
                (float(ed[1]), float(ed[2])),
                min_segs=4,
                max_segs=32,
            )
            pts_a = [(tx(px), ty(py)) for px, py in raw_pts]
            for a_pt, b_pt in zip(pts_a, pts_a[1:]):
                tracks.append(
                    {
                        'net': net_map.get(net_id, net_id),
                        'layer': _norm_layer(lay[1] if lay and len(lay) >= 2 else 'F.Cu'),
                        'x1_mm': a_pt[0],
                        'y1_mm': a_pt[1],
                        'x2_mm': b_pt[0],
                        'y2_mm': b_pt[1],
                        'width_mm': float(wd[1]),
                        'from_arc': True,
                    }
                )

    # 覆铜 Zone 写入独立的 copper_zones（zones 保留给功能分区 rect_mm）；跳过 keepout 禁布区并遍历全部填充多边形
    copper_zones = []
    for z in _find_all(tree, 'zone'):
        if _find_one(z, 'keepout') is not None:
            continue
        zn_name = _find_one(z, 'net_name')
        z_net = _clean_net_name(zn_name[1]) if zn_name and len(zn_name) >= 2 else ''
        zlay = _find_one(z, 'layer')
        default_layer = _norm_layer(zlay[1] if zlay and len(zlay) >= 2 else 'F.Cu')
        polys = _find_all(z, 'filled_polygon') or _find_all(z, 'polygon')
        by_layer = {}
        for poly_node in polys:
            play = _find_one(poly_node, 'layer')
            lay_name = _norm_layer(play[1] if play and len(play) >= 2 else default_layer)
            pts_node = _find_one(poly_node, 'pts')
            pts = [(tx(pt[1]), ty(pt[2])) for pt in _find_all(pts_node or [], 'xy') if len(pt) >= 3]
            if len(pts) >= 3:
                by_layer.setdefault(lay_name, []).append(pts)
        for lay_name, poly_list in by_layer.items():
            all_pts = [pt for pl in poly_list for pt in pl]
            xs = [pt[0] for pt in all_pts]
            ys = [pt[1] for pt in all_pts]
            copper_zones.append(
                {
                    'net': z_net,
                    'layer': lay_name,
                    'bbox_mm': [min(xs), min(ys), max(xs), max(ys)],
                    'polygons': poly_list,
                }
            )

    # 过孔
    vias = []
    for v in _find_all(tree, 'via'):
        at = _find_one(v, 'at')
        sz = _find_one(v, 'size')
        dr = _find_one(v, 'drill')
        nt = _find_one(v, 'net')
        if at and len(at) >= 3:
            net_id = str(nt[1]) if nt and len(nt) >= 2 else '0'
            vias.append(
                {
                    'net': net_map.get(net_id, net_id),
                    'x_mm': tx(at[1]),
                    'y_mm': ty(at[2]),
                    'dia_mm': float(sz[1]) if sz and len(sz) >= 2 else 0.8,
                    'drill_mm': float(dr[1]) if dr and len(dr) >= 2 else 0.4,
                }
            )

    # 铜层数与 stackup 铜厚读取
    layers_node = _find_one(tree, 'layers')
    cu_layers = 0
    if layers_node:
        for item in layers_node[1:]:
            if isinstance(item, list) and len(item) >= 2 and str(item[1]).endswith('.Cu'):
                cu_layers += 1

    copper_oz = None
    inner_copper_oz = None
    setup_node = _find_one(tree, 'setup')
    stackup = _find_one(setup_node or [], 'stackup')
    for sl in _find_all(stackup or [], 'layer'):
        if len(sl) < 2:
            continue
        lname = str(sl[1])
        th = _find_one(sl, 'thickness')
        if th and len(th) >= 2 and lname.endswith('.Cu'):
            try:
                th_mm = float(th[1])
                oz = round(th_mm / 0.035, 2)
                if lname in ('F.Cu', 'B.Cu') and copper_oz is None:
                    copper_oz = oz
                elif lname not in ('F.Cu', 'B.Cu') and inner_copper_oz is None:
                    inner_copper_oz = oz
            except ValueError:
                pass

    board_info = {
        'name': f'{p.stem} (KiCad PCB)',
        'width_mm': bw,
        'height_mm': bh,
        'layers': cu_layers or 4,
        'copper_oz': copper_oz if copper_oz is not None else 2.0,
    }
    if copper_oz is None:
        board_info['copper_oz_assumed'] = True
    if inner_copper_oz is not None:
        board_info['inner_copper_oz'] = inner_copper_oz

    return {
        'meta': {'source': 'kicad_pcb', 'name': p.stem, 'path': str(p)},
        'board': board_info,
        'zones': [],
        'copper_zones': copper_zones,
        'slots': slots,
        'components': components,
        'tracks': tracks,
        'vias': vias,
        'net_zones': {},
        'drc_violations': [],
    }
