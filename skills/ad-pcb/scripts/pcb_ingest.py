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
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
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


def ingest_pcb_dump(path):
    """解析 ExportPcb.pas 导出的 UTF-16 结构化 PCB 数据。"""
    text = _decode_text(path)
    meta = {'source': 'ad_native_pcb_export', 'dump_path': str(path)}
    board = {'width_mm': 200.0, 'height_mm': 120.0, 'layers': 4, 'copper_oz': 2.0}
    components, tracks, vias, slots, drc = [], [], [], [], []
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
        elif tag == 'COMP' and len(p) >= 7:
            components.append(
                {
                    'ref': p[1],
                    'footprint': p[2],
                    'layer': p[3],
                    'x_mm': float(p[4]),
                    'y_mm': float(p[5]),
                    'rotation': float(p[6]),
                    'width_mm': float(p[7]) if len(p) > 7 else 5.0,
                    'height_mm': float(p[8]) if len(p) > 8 else 5.0,
                }
            )
        elif tag == 'TRACK' and len(p) >= 8:
            tracks.append(
                {
                    'net': p[1],
                    'layer': p[2],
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
            slots.append({'x1_mm': float(p[1]), 'y1_mm': float(p[2]), 'x2_mm': float(p[3]), 'y2_mm': float(p[4])})
        elif tag == 'DRC' and len(p) >= 4:
            drc.append({'rule': p[1], 'level': p[2], 'detail': '|'.join(p[3:])})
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
    }


def ingest_pnp_csv(path):
    """读取贴片坐标 Pick & Place CSV 作为离线器件位置来源。"""
    text = _decode_text(path)
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith('Altium')]
    if not lines:
        return {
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
    reader = csv.DictReader(lines)
    comps = []
    for row in reader:
        low = {k.strip().lower(): (v or '').strip() for k, v in row.items() if k}
        ref = low.get('designator') or low.get('ref') or ''
        if not ref:
            continue
        x_raw = low.get('center-x(mm)') or low.get('mid x') or low.get('x') or '0'
        y_raw = low.get('center-y(mm)') or low.get('mid y') or low.get('y') or '0'
        x_val = float(re.sub(r'[^0-9.\-]', '', x_raw) or 0)
        y_val = float(re.sub(r'[^0-9.\-]', '', y_raw) or 0)
        comps.append(
            {
                'ref': ref,
                'footprint': low.get('footprint', ''),
                'layer': low.get('layer', 'Top'),
                'x_mm': x_val,
                'y_mm': y_val,
                'rotation': float(re.sub(r'[^0-9.\-]', '', low.get('rotation', '0')) or 0),
                'width_mm': 5.0,
                'height_mm': 5.0,
            }
        )
    return {
        'meta': {'source': 'pnp_csv', 'path': str(path)},
        'board': {'width_mm': 240.0, 'height_mm': 140.0, 'layers': 4, 'copper_oz': 2.0},
        'zones': [],
        'slots': [],
        'components': comps,
        'tracks': [],
        'vias': [],
        'net_zones': {},
        'drc_violations': [],
    }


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
