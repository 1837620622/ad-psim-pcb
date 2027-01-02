"""PCB 数据读取：支持 pcb-plan.json、AD 原生 ExportPcb.pas dump、Pick&Place CSV、IPC-D-356A 网表。"""

import csv
import json
from pathlib import Path
import re


def _decode_text(path):
    raw = Path(path).read_bytes()
    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        return raw.decode('utf-16')
    for enc in ('utf-8-sig', 'gb18030'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('latin-1', errors='replace')


def ingest_pcb_plan(path):
    data = json.loads(_decode_text(path))
    return {
        'meta': {'source': 'pcb_plan_json', 'name': data.get('name', Path(path).stem), 'path': str(path)},
        'board': data.get('board') or {'width_mm': 240.0, 'height_mm': 140.0, 'layers': 4, 'copper_oz': 2.0},
        'zones': data.get('zones') or [],
        'slots': data.get('slots') or [],
        'components': data.get('components') or [],
        'tracks': data.get('tracks') or [],
        'vias': data.get('vias') or [],
        'net_zones': data.get('net_zones') or {},
        'drc_violations': data.get('drc_violations') or [],
    }


def _norm_pcb_layer(raw):
    s = str(raw or '').strip()
    low = s.lower()
    if low in ('b', 'bot', 'bottom', 'b.cu', 'bottomlayer', 'bottom layer', '底层'):
        return 'Bottom'
    if low in ('t', 'top', 'f.cu', 'toplayer', 'top layer', '顶层') or not low:
        return 'Top'
    if 'bottom' in low or low.startswith('b.'):
        return 'Bottom'
    if 'top' in low or low.startswith('f.'):
        return 'Top'
    return s


def ingest_pcb_dump(path):
    """解析 ExportPcb.pas 导出的 UTF-16 结构化 PCB 数据（含 COPPER 铜厚与 ORIGIN 板框原点行）。"""
    text = _decode_text(path)
    meta = {'source': 'ad_native_pcb_export', 'dump_path': str(path)}
    board = {'width_mm': 200.0, 'height_mm': 120.0, 'layers': 4}
    components, tracks, vias, slots, drc, warnings = [], [], [], [], [], []
    copper_um, inner_copper_um, origin_um = None, None, None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or '|' not in line:
            continue
        p = line.split('|')
        tag = p[0]
        if tag == 'META' and len(p) >= 3:
            meta[p[1].lower()] = '|'.join(p[2:])
        elif tag == 'BOARD' and len(p) >= 4:
            board['width_mm'] = float(p[1])
            board['height_mm'] = float(p[2])
            board['layers'] = int(float(p[3]))
            if len(p) >= 5 and p[4].strip():
                board['copper_oz'] = float(p[4])
        elif tag == 'COPPER' and len(p) >= 2 and p[1].strip():
            copper_um = float(p[1])
        elif tag == 'INNER_COPPER' and len(p) >= 2 and p[1].strip():
            inner_copper_um = float(p[1])
        elif tag == 'ORIGIN' and len(p) >= 3:
            origin_um = (float(p[1]), float(p[2]))
        elif tag == 'COMP' and len(p) >= 7:
            cw = float(p[7]) if len(p) > 7 and p[7].strip() else 5.0
            ch = float(p[8]) if len(p) > 8 and p[8].strip() else 5.0
            rot = float(p[6])
            val = '|'.join(p[9:]) if len(p) > 9 else ''
            from kicad_pcb_ingest import _fp_role

            components.append(
                {
                    'ref': p[1],
                    'footprint': p[2],
                    'value': val,
                    'layer': _norm_pcb_layer(p[3]),
                    'x_mm': float(p[4]),
                    'y_mm': float(p[5]),
                    'rotation': rot,
                    'width_mm': cw if cw > 0 else 5.0,
                    'height_mm': ch if ch > 0 else 5.0,
                    'role': _fp_role(p[1], p[2], val),
                }
            )
        elif tag == 'TRACK' and len(p) >= 8:
            tracks.append(
                {
                    'net': p[1],
                    'layer': _norm_pcb_layer(p[2]),
                    'x1_mm': float(p[3]),
                    'y1_mm': float(p[4]),
                    'x2_mm': float(p[5]),
                    'y2_mm': float(p[6]),
                    'width_mm': float(p[7]),
                }
            )
        elif tag == 'VIA' and len(p) >= 6:
            vias.append(
                {
                    'net': p[1],
                    'x_mm': float(p[2]),
                    'y_mm': float(p[3]),
                    'drill_mm': float(p[4]),
                    'dia_mm': float(p[5]),
                }
            )
        elif tag == 'SLOT' and len(p) >= 5:
            slot_obj = {
                'x1_mm': float(p[1]),
                'y1_mm': float(p[2]),
                'x2_mm': float(p[3]),
                'y2_mm': float(p[4]),
            }
            if len(p) >= 6 and p[5].strip():
                slot_obj['width_mm'] = float(p[5])
            slots.append(slot_obj)
        elif tag == 'DRC' and len(p) >= 4:
            drc.append({'rule': p[1], 'level': p[2], 'detail': '|'.join(p[3:])})
    if meta.get('bbox_rotated') == '1':
        # ExportPcb.pas 的 BoundingRectangleNoNameComment 已含旋转；90°/270° 换回本体宽高防下游二次旋转
        for comp in components:
            rot_mod = abs(comp.get('rotation', 0.0) % 180.0)
            if abs(rot_mod - 90.0) < 1.0:
                comp['width_mm'], comp['height_mm'] = comp['height_mm'], comp['width_mm']
    if copper_um is not None and copper_um > 0:
        board['copper_oz'] = round(copper_um / 35.0, 2)
    elif 'copper_oz' not in board:
        board['copper_oz'] = 2.0
        board['copper_oz_assumed'] = True
        warnings.append('dump 未提供铜厚（缺少 COPPER 行）：载流按默认 2oz 估算，1oz 等薄铜板可能低估所需线宽')
    if inner_copper_um is not None and inner_copper_um > 0:
        board['inner_copper_oz'] = round(inner_copper_um / 35.0, 2)
    if origin_um is not None:
        ox, oy = origin_um[0] / 1000.0, origin_um[1] / 1000.0
        if ox or oy:
            # 归一化到板框局部坐标 [0,width]×[0,height]，避免偏移坐标板出现负的板边距。
            for comp in components:
                comp['x_mm'] = round(comp['x_mm'] - ox, 4)
                comp['y_mm'] = round(comp['y_mm'] - oy, 4)
            for tr in tracks:
                tr['x1_mm'], tr['x2_mm'] = round(tr['x1_mm'] - ox, 4), round(tr['x2_mm'] - ox, 4)
                tr['y1_mm'], tr['y2_mm'] = round(tr['y1_mm'] - oy, 4), round(tr['y2_mm'] - oy, 4)
            for via in vias:
                via['x_mm'] = round(via['x_mm'] - ox, 4)
                via['y_mm'] = round(via['y_mm'] - oy, 4)
            for slot in slots:
                slot['x1_mm'], slot['x2_mm'] = round(slot['x1_mm'] - ox, 4), round(slot['x2_mm'] - ox, 4)
                slot['y1_mm'], slot['y2_mm'] = round(slot['y1_mm'] - oy, 4), round(slot['y2_mm'] - oy, 4)
            meta['source_origin_mm'] = [round(ox, 4), round(oy, 4)]
            board['origin_x_mm'], board['origin_y_mm'] = 0.0, 0.0
    if warnings:
        meta['warnings'] = warnings
    return {
        'meta': meta,
        'board': board,
        'zones': [],
        'slots': slots,
        'components': components,
        'tracks': tracks,
        'vias': vias,
        'net_zones': {},
        'drc_violations': drc,
        'warnings': warnings,
    }


def ingest_pnp_csv(path):
    """读取贴片坐标 Pick & Place CSV 作为离线器件位置来源。

    兼容常见表头（Designator/Ref/RefDes/位号，Mid X/Center-X/LocX/中心X，Package/Footprint/封装，
    Rotation/Rot/旋转）、`,` / `;` / Tab 分隔、UTF-16/UTF-8-SIG/GBK 编码、分号 CSV 的小数逗号以及
    mm/mil/in 单位换算。表头无法识别或坐标无法解析时显式报错/告警，绝不静默归零为 (0,0)。
    """
    text = _decode_text(path)
    raw_lines = [ln for ln in text.splitlines() if ln.strip()]
    empty = {
        'meta': {'source': 'pnp_csv'},
        'board': {},
        'zones': [],
        'slots': [],
        'components': [],
        'tracks': [],
        'vias': [],
        'net_zones': {},
        'drc_violations': [],
    }
    if not raw_lines:
        return empty

    # 从 AD 多行头元数据中提取默认单位（如 "Units used: mil"）并定位真正表头行
    default_unit = ''
    header_line_idx = 0
    delimiter = ','
    cols = {}
    units = {}
    raw_header = []
    for li, ln in enumerate(raw_lines[:30]):
        mu = re.search(r'units?\s*(?:used)?\s*[:=]\s*(mm|mil|mils|inch|in|um|[µμ]m?)', ln, re.I)
        if mu:
            default_unit = mu.group(1).lower().replace('μ', 'u').replace('µ', 'u')
        d_cand = _detect_delimiter(ln)
        r_cand = next(csv.reader([ln], delimiter=d_cand), [])
        c_try = {}
        u_try = {}
        for idx, cell in enumerate(r_cand):
            name, unit = _normalize_header(cell)
            key = _match_pnp_column(name)
            if key and key not in c_try:
                c_try[key] = idx
                u_try[key] = unit or default_unit
        if {'ref', 'x', 'y'} <= set(c_try):
            header_line_idx = li
            delimiter = d_cand
            raw_header = [h.strip() for h in r_cand]
            cols, units = c_try, u_try
            break

    decimal_comma = delimiter != ','
    if not cols:
        delimiter = _detect_delimiter(raw_lines[0])
        decimal_comma = delimiter != ','
        raw_header = [h.strip() for h in next(csv.reader([raw_lines[0]], delimiter=delimiter), [])]
        for idx, cell in enumerate(raw_header):
            name, unit = _normalize_header(cell)
            key = _match_pnp_column(name)
            if key and key not in cols:
                cols[key] = idx
                units[key] = unit or default_unit
    rows = list(csv.reader(raw_lines[header_line_idx:], delimiter=delimiter))
    if not rows:
        return empty
    missing = [
        label
        for key, label in (
            ('ref', '位号(Designator/Ref/RefDes)'),
            ('x', 'X 坐标(Mid X/Center-X/LocX)'),
            ('y', 'Y 坐标(Mid Y/Center-Y/LocY)'),
        )
        if key not in cols
    ]
    if missing:
        raise ValueError(f'PnP CSV 表头无法识别，缺少列：{"、".join(missing)}；读到的表头：{raw_header}')

    def cell(row, key):
        idx = cols.get(key)
        if idx is None or idx >= len(row):
            return ''
        return (row[idx] or '').strip()

    comps = []
    warnings = []
    for line_no, row in enumerate(rows[1:], start=2):
        if not row or not any(str(c).strip() for c in row):
            continue
        ref = cell(row, 'ref')
        if not ref:
            continue
        x_raw, y_raw = cell(row, 'x'), cell(row, 'y')
        x_val = _parse_length_mm(x_raw, units.get('x', ''), decimal_comma)
        y_val = _parse_length_mm(y_raw, units.get('y', ''), decimal_comma)
        if x_val is None or y_val is None:
            warnings.append(f'第 {line_no} 行 {ref}: 坐标无法解析（X={x_raw!r}, Y={y_raw!r}），已跳过而非归零')
            continue
        if 'rotation' in cols:
            rot_raw = cell(row, 'rotation')
            rotation = _parse_angle(rot_raw, decimal_comma)
            if rotation is None:
                warnings.append(f'第 {line_no} 行 {ref}: 旋转角 {rot_raw!r} 无法解析，按 0° 处理')
                rotation = 0.0
        else:
            rotation = 0.0
        layer_raw = cell(row, 'layer') if 'layer' in cols else ''
        layer = _norm_pcb_layer(layer_raw)
        comps.append(
            {
                'ref': ref,
                'footprint': cell(row, 'footprint'),
                'layer': layer,
                'x_mm': round(x_val, 4),
                'y_mm': round(y_val, 4),
                'rotation': rotation,
                'width_mm': 5.0,
                'height_mm': 5.0,
            }
        )
    if not comps:
        detail = ('；' + '；'.join(warnings[:4])) if warnings else ''
        raise ValueError(f'PnP CSV 未解析出任何有效器件（{len(rows) - 1} 行数据均无可用坐标或位号）{detail}')
    meta = {'source': 'pnp_csv', 'path': str(path), 'delimiter': {'\t': 'tab'}.get(delimiter, delimiter)}
    if warnings:
        meta['warnings'] = warnings
    return {
        'meta': meta,
        'board': {'width_mm': 240.0, 'height_mm': 140.0, 'layers': 4, 'copper_oz': 2.0, 'copper_oz_assumed': True},
        'zones': [],
        'slots': [],
        'components': comps,
        'tracks': [],
        'vias': [],
        'net_zones': {},
        'drc_violations': [],
        'warnings': warnings,
    }


_PNP_ALIASES = {
    'ref': {
        'designator',
        'ref',
        'refdes',
        'reference',
        'reference designator',
        'part',
        'component',
        '位号',
        '标号',
        '元件位号',
    },
    'x': {'centerx', 'midx', 'x', 'locx', 'posx', 'placementx', 'originx', 'x坐标', '中心x'},
    'y': {'centery', 'midy', 'y', 'locy', 'posy', 'placementy', 'originy', 'y坐标', '中心y'},
    'footprint': {'footprint', 'package', 'pattern', 'footprintname', '封装'},
    'layer': {'layer', 'side', '层', 'layername'},
    'rotation': {'rotation', 'rot', 'angle', 'orient', 'orientation', '旋转', '角度'},
}
_UNIT_TO_MM = {'mm': 1.0, 'mil': 0.0254, 'mils': 0.0254, 'in': 25.4, 'inch': 25.4, 'um': 0.001}
_BAD_TOKENS = {'', 'n/a', 'na', 'nan', '-', '--', 'none', 'null', 'x'}


def _detect_delimiter(line):
    best, best_n = ',', 0
    for delim in ('\t', ';', ','):
        n = line.count(delim)
        if n > best_n:
            best, best_n = delim, n
    return best


def _normalize_header(cell):
    s = str(cell or '').strip().lower()
    unit = ''
    m = re.search(r'[\(\[]\s*(mm|mil|mils|inch|in|um|[µμ]m?)\s*[\)\]]', s)
    if m:
        unit = m.group(1).replace('μ', 'u').replace('µ', 'u')
        if unit == 'u':
            unit = 'um'
        s = (s[: m.start()] + s[m.end() :]).strip()
    s = re.sub(r'[\s_\-]+', '', s)
    return s, unit


def _match_pnp_column(name):
    for key, aliases in _PNP_ALIASES.items():
        if name in {re.sub(r'[\s_\-]+', '', a.lower()) for a in aliases}:
            return key
    return None


def _parse_length_mm(raw, header_unit='', decimal_comma=False):
    s = str(raw or '').strip()
    if s.lower() in _BAD_TOKENS:
        return None
    if decimal_comma and ',' in s and '.' not in s:
        s = s.replace(',', '.')
    s = s.replace('μ', 'u').replace('µ', 'u')
    m = re.fullmatch(r'([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Z]*)\s*', s)
    if not m:
        return None
    unit = m.group(2).lower()
    if not unit:
        unit = (header_unit or 'mm').lower()
    if unit not in _UNIT_TO_MM:
        return None
    return float(m.group(1)) * _UNIT_TO_MM[unit]


def _parse_angle(raw, decimal_comma=False):
    s = str(raw or '').strip()
    if not s:
        return 0.0
    if s.lower() in _BAD_TOKENS:
        return None
    if decimal_comma and ',' in s and '.' not in s:
        s = s.replace(',', '.')
    m = re.fullmatch(r'([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*(?:°|deg)?', s, re.I)
    return float(m.group(1)) if m else None


def ingest_pcb_auto(target):
    p = Path(target)
    s = p.suffix.lower()
    if s == '.json':
        return ingest_pcb_plan(p)
    if s == '.kicad_pcb':
        from kicad_pcb_ingest import ingest_kicad_pcb

        return ingest_kicad_pcb(p)
    if s == '.txt':
        return ingest_pcb_dump(p)
    if s == '.csv':
        return ingest_pnp_csv(p)
    raise ValueError(
        f'暂不支持离线直接解析 {s}；请提供 .kicad_pcb / pcb-plan.json / Pick&Place CSV，'
        '或先用 export-pcb（Windows+AD）导出 dump'
    )
