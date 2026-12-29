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


def _fp_role(ref, fp_name):
    u_ref = str(ref or '').upper()
    u_fp = str(fp_name or '').upper()
    if u_ref.startswith('T') and not u_ref.startswith('TP'):
        return 'transformer'
    if u_ref.startswith('Q'):
        return 'mosfet'
    if u_ref.startswith('D'):
        return 'diode'
    if any(k in u_fp for k in ('DW-16', 'SOIC-8W', 'SO-4')) or u_ref in ('U1', 'U2', 'U3', 'U5', 'U6', 'U7'):
        return 'isolator'
    return ''


def ingest_kicad_pcb(path):
    """读取 .kicad_pcb 文件为标准 pcb-ir.json 字典。"""
    p = Path(path)
    tree = parse_sexpr(p.read_text(encoding='utf-8-sig', errors='replace'))
    if not tree or tree[0] != 'kicad_pcb':
        raise ValueError(f'不是有效的 KiCad PCB 文件：{p}')

    net_map = {}
    for n in _find_all(tree, 'net'):
        if len(n) >= 3:
            net_map[str(n[1])] = str(n[2])

    # 解析板框与内部隔离槽
    edge_xs, edge_ys = [], []
    edge_rects = []
    edge_lines = []
    for gr in _find_all(tree, 'gr_rect'):
        lay = _find_one(gr, 'layer')
        if lay and len(lay) >= 2 and lay[1] == 'Edge.Cuts':
            st = _find_one(gr, 'start')
            ed = _find_one(gr, 'end')
            if st and ed:
                x1, y1 = float(st[1]), float(st[2])
                x2, y2 = float(ed[1]), float(ed[2])
                edge_rects.append((min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)))
                edge_xs.extend([x1, x2])
                edge_ys.extend([y1, y2])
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

    min_x = min(edge_xs) if edge_xs else 0.0
    min_y = min(edge_ys) if edge_ys else 0.0
    max_x = max(edge_xs) if edge_xs else 240.0
    max_y = max(edge_ys) if edge_ys else 140.0
    bw = round(max_x - min_x, 2) if max_x > min_x else 240.0
    bh = round(max_y - min_y, 2) if max_y > min_y else 140.0

    # 将 KiCad y 向下坐标转换为本技能 y 向上坐标系
    def tx(x):
        return round(float(x) - min_x, 3)

    def ty(y):
        return round(bh - (float(y) - min_y), 3)

    slots = []
    # 识别 Edge.Cuts 内明显小于板框的细长矩形作为机械隔离槽
    for rx1, ry1, rx2, ry2 in edge_rects:
        w, h = rx2 - rx1, ry2 - ry1
        if w < bw * 0.9 or h < bh * 0.9:
            if w <= 8.0 and h >= 10.0:
                cx = tx((rx1 + rx2) / 2)
                slots.append({'x1_mm': cx, 'y1_mm': ty(ry2), 'x2_mm': cx, 'y2_mm': ty(ry1), 'width_mm': round(w, 2)})
            elif h <= 8.0 and w >= 10.0:
                cy = ty((ry1 + ry2) / 2)
                slots.append({'x1_mm': tx(rx1), 'y1_mm': cy, 'x2_mm': tx(rx2), 'y2_mm': cy, 'width_mm': round(h, 2)})

    # 封装器件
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
        # 兼容 KiCad 6/7 (fp_text reference ...) 与 KiCad 8/9 (property "Reference" ...)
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
        # 通过 courtyard 或 pad 估算外形尺寸
        pxs, pys = [], []
        for pad in _find_all(fp, 'pad'):
            pat = _find_one(pad, 'at')
            psz = _find_one(pad, 'size')
            if pat and len(pat) >= 3:
                pw = float(psz[1]) if psz and len(psz) >= 3 else 1.5
                ph = float(psz[2]) if psz and len(psz) >= 3 else pw
                pxs.extend([float(pat[1]) - pw / 2, float(pat[1]) + pw / 2])
                pys.extend([float(pat[2]) - ph / 2, float(pat[2]) + ph / 2])
        w_mm = round(max(4.0, max(pxs) - min(pxs)), 2) if pxs else 6.0
        h_mm = round(max(4.0, max(pys) - min(pys)), 2) if pys else 6.0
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
                    'role': _fp_role(ref, fp_name),
                }
            )

    # 走线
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

    # 铜层数统计
    layers_node = _find_one(tree, 'layers')
    cu_layers = 0
    if layers_node:
        for item in layers_node[1:]:
            if isinstance(item, list) and len(item) >= 2 and str(item[1]).endswith('.Cu'):
                cu_layers += 1

    return {
        'meta': {'source': 'kicad_pcb', 'name': p.stem, 'path': str(p)},
        'board': {
            'name': f'{p.stem} (KiCad PCB)',
            'width_mm': bw,
            'height_mm': bh,
            'layers': cu_layers or 4,
            'copper_oz': 2.0,
        },
        'zones': [],
        'slots': slots,
        'components': components,
        'tracks': tracks,
        'vias': vias,
        'net_zones': {},
        'drc_violations': [],
    }
