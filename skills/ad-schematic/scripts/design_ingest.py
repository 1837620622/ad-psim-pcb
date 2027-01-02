"""双轨设计数据读取：统一转化为 DesignIR，供 9 维审图、BOM、参数核对和 PCB 联动共用。

支持 4 种来源：
1. AD 原生导出 dump（ExportProject.pas 产出，含完整库器件、全部参数、逐引脚网表、AD ERC）；
2. 离线直接二进制读取 .SchDoc / .PrjPcb（完整保留带库图形/圆弧/多边形/多部件器件及其封装和参数，不再丢器件）；
3. 无 AD 离线读取：Protel 2.0 网表 (.NET) + BOM (.xlsx / .csv) + 关联原理图 PDF 路径；
4. 本工具单页或多页建模计划 JSON。

只依赖 Python 3.10+ 标准库。
"""

from collections import defaultdict
import csv
import json
from pathlib import Path
import re

from office_export import read_xlsx
from schdoc import pin_end, point, read as read_schdoc

# BOM 列名自动识别（中英文模糊匹配）
BOM_ALIASES = {
    'ref': ('designator', 'ref', 'reference', '位号', '编号', 'comment_ref'),
    'mpn': (
        'mpn',
        'manufacturer part',
        'manufacturer part number',
        'part number',
        '料号',
        '型号',
        '器件型号',
        '厂商料号',
    ),
    'manufacturer': ('manufacturer', 'mfg', 'brand', '厂家', '厂商', '制造商', '品牌'),
    'footprint': ('footprint', 'package', 'pcb footprint', '封装', '封装名称'),
    'value': ('value', 'comment', '参数', '参数值', '规格', '标称值'),
    'voltage_rating': ('voltagerating', 'voltage rating', 'voltage', '耐压', '额定电压', '最大电压'),
    'current_rating': ('currentrating', 'current rating', 'current', '电流', '额定电流', '最大电流'),
    'power_rating': ('powerrating', 'power rating', 'power', '功率', '额定功率'),
    'description': ('description', 'desc', '描述', '说明'),
    'domain': ('domain', '电压域'),
    'isolation_zone': ('isolationzone', 'isolation', '隔离域'),
}

ELECTRICAL_NAMES = {
    0: 'input',
    1: 'bidirectional',
    2: 'output',
    3: 'open_collector',
    4: 'passive',
    5: 'hiz',
    6: 'open_emitter',
    7: 'power',
}


class _UnionFind:
    def __init__(self):
        self.parent = {}
        self.rank = {}

    def find(self, x):
        if x not in self.parent:
            self.parent[x] = x
            self.rank[x] = 0
            return x
        parent = self.parent
        root = x
        while parent[root] != root:
            root = parent[root]
        while parent[x] != root:
            nxt = parent[x]
            parent[x] = root
            x = nxt
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return ra
        if self.rank[ra] < self.rank[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1
        return ra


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


def expand_refs(text):
    """展开 BOM 位号列表，如 'R1, R2-R5; C10' -> ['R1', 'R2', 'R3', 'R4', 'R5', 'C10']。"""
    refs = []
    for token in re.split(r'[\s,;；、]+', str(text or '').strip()):
        if not token:
            continue
        m = re.fullmatch(r'([A-Za-z_]+)(\d+)[-~](\1)?(\d+)', token)
        if m:
            prefix, a, b = m.group(1), int(m.group(2)), int(m.group(4))
            if a <= b and b - a <= 500:
                for n in range(a, b + 1):
                    refs.append(f'{prefix}{n}')
                continue
        refs.append(token)
    return refs


def _match_header(headers):
    mapping = {}
    used_cols = set()
    # 第一轮：精确匹配表头
    for col, raw in enumerate(headers):
        norm = re.sub(r'[\s_\-/()（）]+', '', str(raw or '').lower())
        if not norm:
            continue
        for field, aliases in BOM_ALIASES.items():
            if field in mapping:
                continue
            if any(re.sub(r'[\s_\-/()（）]+', '', a.lower()) == norm for a in aliases):
                mapping[field] = col
                used_cols.add(col)
                break
    # 第二轮：剩余列按最长别名子串匹配，每列仅分配给唯一字段
    candidates = []
    for col, raw in enumerate(headers):
        if col in used_cols:
            continue
        norm = re.sub(r'[\s_\-/()（）]+', '', str(raw or '').lower())
        if not norm:
            continue
        for field, aliases in BOM_ALIASES.items():
            if field in mapping:
                continue
            for alias in aliases:
                anorm = re.sub(r'[\s_\-/()（）]+', '', alias.lower())
                if anorm and anorm in norm:
                    candidates.append((-len(anorm), col, field))
                    break
    for _neg_len, col, field in sorted(candidates):
        if col in used_cols or field in mapping:
            continue
        mapping[field] = col
        used_cols.add(col)
    return mapping


def parse_bom(path):
    """读取 BOM（.xlsx 或 .csv），返回 {ref: {field: value}}。"""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == '.xlsx':
        book = read_xlsx(path)
        rows = next(iter(book.values()), []) if book else []
    else:
        text = _decode_text(path)
        rows = list(csv.reader(text.splitlines()))
    if not rows:
        return {}
    header_idx = 0
    mapping = {}
    for i, row in enumerate(rows[:10]):
        cand = _match_header(row)
        if 'ref' in cand and len(cand) >= 2:
            header_idx, mapping = i, cand
            break
    if 'ref' not in mapping:
        raise ValueError(f'BOM 缺少位号列（Designator/Ref/位号）：{path}')
    result = {}
    for row in rows[header_idx + 1 :]:
        ref_col = mapping['ref']
        if ref_col >= len(row):
            continue
        refs = expand_refs(row[ref_col])
        if not refs:
            continue
        meta = {}
        for field, col in mapping.items():
            if field == 'ref' or col >= len(row):
                continue
            val = str(row[col]).strip()
            if val:
                meta[field] = val
        for ref in refs:
            result[ref] = dict(result.get(ref, {}), **meta)
    return result


def parse_protel_netlist(path):
    """解析 AD 导出的 Protel 2.0 网表（.NET），返回 (components, nets)。"""
    text = _decode_text(path)
    components = {}
    nets = defaultdict(list)
    lines = [line.strip() for line in text.splitlines()]
    i = 0
    while i < len(lines):
        if lines[i] == '[':
            i += 1
            block = []
            while i < len(lines) and lines[i] != ']':
                block.append(lines[i])
                i += 1
            if block:
                ref = block[0].strip()
                footprint = block[1].strip() if len(block) > 1 else ''
                value = block[2].strip() if len(block) > 2 else ''
                desc = block[3].strip() if len(block) > 3 else ''
                components[ref] = {
                    'ref': ref,
                    'footprint': footprint,
                    'value': value,
                    'description': desc,
                    'lib_ref': '',
                    'sheet': '',
                    'params': {'Comment': value} if value else {},
                    'pins': [],
                }
        elif lines[i] == '(':
            i += 1
            block = []
            while i < len(lines) and lines[i] != ')':
                block.append(lines[i])
                i += 1
            if block:
                net_name = block[0].strip()
                for entry in block[1:]:
                    if not entry:
                        continue
                    # 典型格式：R1-1 PASSIVE 或 U1-12 IN
                    parts = entry.split()
                    ref_pin = parts[0]
                    if '-' in ref_pin:
                        ref, _, pin_no = ref_pin.rpartition('-')
                        _elec_kw = ('PASSIVE', 'IN', 'OUT', 'INPUT', 'OUTPUT', 'BIDIR', 'IO', 'PWR', 'POWER')
                        pin_name = parts[1] if len(parts) >= 2 and parts[1].upper() not in _elec_kw else ''
                        elec_raw = (
                            parts[2]
                            if len(parts) >= 3
                            else (parts[1] if len(parts) >= 2 and not pin_name else 'passive')
                        )
                        elec = str(elec_raw or 'passive').lower()
                        nets[net_name].append({'ref': ref, 'pin': pin_no, 'pin_name': pin_name, 'electrical': elec})
                        if ref in components:
                            components[ref]['pins'].append(
                                {'number': pin_no, 'name': pin_name, 'net': net_name, 'electrical': elec}
                            )
        i += 1
    return components, dict(nets)


def _norm_comp_params(params):
    """统一常见参数别名到标准字段。"""
    low = {str(k).lower().replace(' ', '').replace('_', ''): str(v) for k, v in (params or {}).items()}

    def pick(*keys):
        for k in keys:
            val = low.get(k)
            if val:
                return val
        return ''

    return {
        'mpn': pick('mpn', 'manufacturerpartnumber', 'partnumber', '料号'),
        'manufacturer': pick('manufacturer', 'mfg', 'brand', '厂家', '厂商'),
        'footprint': pick('footprint', 'package', '封装'),
        'voltage_rating': pick('voltagerating', 'voltage', 'vrated', '耐压', '额定电压'),
        'current_rating': pick('currentrating', 'current', 'irated', '电流', '额定电流'),
        'power_rating': pick('powerrating', 'power', 'prated', '功率', '额定功率'),
        'domain': pick('domain', '电压域'),
        'isolation_zone': pick('isolationzone', 'isolation', '隔离域'),
        'role': pick('role'),
        'description': pick('description', 'desc', '描述'),
    }


def _infer_kind(comp):
    """为缺少显式 kind 的二进制/原生导出的器件补写标准 kind（供 review_engine 复用）。"""
    kind = str(comp.get('kind', '') or '').strip().upper()
    if kind:
        return kind
    lib = str(comp.get('lib_ref', '') or '').strip().upper()
    if lib in (
        'R',
        'C',
        'L',
        'D',
        'Q',
        'Y',
        'FUSE',
        'MOV',
        'RELAY',
        'CONTACTOR',
        'TRANSFORMER',
        'HALL_SENSOR',
        'ISO_DRIVER',
        'OPTOCOUPLER',
        'SIC_MOSFET',
        'DIODE',
    ):
        return lib
    val_mpn = f'{comp.get("value", "")} {comp.get("mpn", "")} {lib}'.upper()
    if any(k in val_mpn for k in ('UCC217', 'ISO58', '1ED3', '1ED0', 'SI82')):
        return 'ISO_DRIVER'
    if 'C3M0' in val_mpn or 'SIC_MOSFET' in val_mpn:
        return 'SIC_MOSFET'
    if 'TRANSFORMER' in val_mpn:
        return 'TRANSFORMER'
    if 'OPTO' in val_mpn or 'TLP' in val_mpn or 'PC817' in val_mpn:
        return 'OPTOCOUPLER'
    if 'TMCS' in val_mpn or 'ACS7' in val_mpn or 'HALL' in val_mpn:
        return 'HALL_SENSOR'
    return ''


def _enrich_component(comp):
    std = _norm_comp_params(comp.get('params'))
    for k, v in std.items():
        if v and not comp.get(k):
            comp[k] = v
    if not comp.get('kind'):
        inferred = _infer_kind(comp)
        if inferred:
            comp['kind'] = inferred
    return comp


def ingest_native_dump(dump_path):
    """解析 ExportProject.pas 导出的 UTF-16 结构化文本为 DesignIR。"""
    text = _decode_text(dump_path)
    meta = {'source': 'ad_native_export', 'dump_path': str(dump_path)}
    sheets = []
    comp_map = {}
    comp_by_ref = {}
    nets = defaultdict(list)
    erc = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or '|' not in line:
            continue
        parts = line.split('|')
        tag = parts[0]
        if tag == 'META' and len(parts) >= 3:
            meta[parts[1].lower()] = '|'.join(parts[2:])
        elif tag == 'DOC' and len(parts) >= 4:
            sheets.append({'index': int(parts[1]), 'path': parts[2], 'name': Path(parts[3]).stem, 'filename': parts[3]})
        elif tag == 'COMP' and len(parts) >= 7:
            _, fname, ref, lib_ref, fp, src_lib, desc = parts[:7]
            comp_obj = {
                'ref': ref,
                'sheet': Path(fname).stem,
                'lib_ref': lib_ref,
                'footprint': fp,
                'source_library': src_lib,
                'description': desc,
                'value': '',
                'params': {},
                'pins': [],
                'location': None,
            }
            comp_map[key := (fname, ref)] = comp_obj
            comp_by_ref.setdefault(ref, []).append(comp_obj)
        elif tag == 'PIN' and len(parts) >= 5:
            _, fname, ref, pin_no, pin_name = parts[:5]
            elec = parts[5] if len(parts) >= 6 else '4'
            elec_name = ELECTRICAL_NAMES.get(int(elec), 'passive') if elec.isdigit() else elec
            key = (fname, ref)
            if key in comp_map:
                existing_pin = next(
                    (p for p in comp_map[key]['pins'] if str(p.get('number', '')) == str(pin_no)),
                    None,
                )
                if existing_pin is None:
                    comp_map[key]['pins'].append(
                        {'number': pin_no, 'name': pin_name, 'net': '', 'electrical': elec_name}
                    )
                else:
                    if pin_name and not existing_pin.get('name'):
                        existing_pin['name'] = pin_name
                    if elec_name and existing_pin.get('electrical') in ('', 'passive'):
                        existing_pin['electrical'] = elec_name
        elif tag == 'PARAM' and len(parts) >= 5:
            _, fname, ref, pname = parts[:4]
            pval = '|'.join(parts[4:])
            key = (fname, ref)
            if key in comp_map:
                comp_map[key]['params'][pname] = pval
                if pname.lower() in ('comment', 'value') and not comp_map[key]['value']:
                    comp_map[key]['value'] = pval
        elif tag == 'NETPIN' and len(parts) >= 6:
            _, fname, net_name, ref, pin_no, pin_name = parts[:6]
            elec = parts[6] if len(parts) >= 7 else '4'
            elec_name = ELECTRICAL_NAMES.get(int(elec), 'passive') if elec.isdigit() else elec
            if fname == 'FLAT':
                targets = comp_by_ref.get(ref, [])
                sheet_lbl = targets[0]['sheet'] if targets else 'FLAT'
                nets[net_name].append(
                    {'ref': ref, 'pin': pin_no, 'pin_name': pin_name, 'electrical': elec_name, 'sheet': sheet_lbl}
                )
                for tgt in targets:
                    existing_pin = next(
                        (p for p in tgt['pins'] if str(p.get('number', '')) == str(pin_no)),
                        None,
                    )
                    if existing_pin is None:
                        tgt['pins'].append(
                            {'number': pin_no, 'name': pin_name, 'net': net_name, 'electrical': elec_name}
                        )
                    else:
                        existing_pin['net'] = net_name
                        if pin_name and not existing_pin.get('name'):
                            existing_pin['name'] = pin_name
                        if elec_name and existing_pin.get('electrical') in ('', 'passive'):
                            existing_pin['electrical'] = elec_name
            else:
                nets[net_name].append(
                    {
                        'ref': ref,
                        'pin': pin_no,
                        'pin_name': pin_name,
                        'electrical': elec_name,
                        'sheet': Path(fname).stem,
                    }
                )
                key = (fname, ref)
                if key in comp_map:
                    existing_pin = next(
                        (p for p in comp_map[key]['pins'] if str(p.get('number', '')) == str(pin_no)),
                        None,
                    )
                    if existing_pin is None:
                        comp_map[key]['pins'].append(
                            {'number': pin_no, 'name': pin_name, 'net': net_name, 'electrical': elec_name}
                        )
                    else:
                        existing_pin['net'] = net_name
                        if pin_name and not existing_pin.get('name'):
                            existing_pin['name'] = pin_name
                        if elec_name and existing_pin.get('electrical') in ('', 'passive'):
                            existing_pin['electrical'] = elec_name
        elif tag == 'ERC' and len(parts) >= 4:
            erc.append({'level': parts[1], 'descriptor': parts[2], 'detail': '|'.join(parts[3:])})

    components = [_enrich_component(c) for c in comp_map.values()]
    return {
        'meta': meta,
        'sheets': sheets,
        'components': components,
        'nets': dict(nets),
        'hierarchy': {'sheet_symbols': [], 'ports': []},
        'erc_violations': erc,
    }


def ingest_protel_and_bom(netlist_path, bom_path=None, pdf_path=None):
    """无 AD 离线读取：Protel 2.0 网表 + BOM (.xlsx/.csv) + 原理图 PDF 路径。"""
    components, nets = parse_protel_netlist(netlist_path)
    bom = parse_bom(bom_path) if bom_path else {}
    for ref, meta in bom.items():
        if ref not in components:
            components[ref] = {
                'ref': ref,
                'sheet': '',
                'lib_ref': '',
                'footprint': '',
                'value': '',
                'description': '',
                'params': {},
                'pins': [],
                'location': None,
            }
        comp = components[ref]
        for k, v in meta.items():
            if v:
                comp[k] = v
                comp['params'][k] = v
    comp_list = [_enrich_component(c) for c in components.values()]
    return {
        'meta': {
            'source': 'protel_netlist_and_bom',
            'netlist_path': str(netlist_path),
            'bom_path': str(bom_path) if bom_path else None,
            'pdf_paths': [str(pdf_path)] if pdf_path else [],
        },
        'sheets': [{'name': Path(netlist_path).stem, 'filename': Path(netlist_path).name}],
        'components': comp_list,
        'nets': nets,
        'hierarchy': {'sheet_symbols': [], 'ports': []},
        'erc_violations': [],
    }


def _parse_int(value, default=0):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


_COORD_SCALE = 100000


def _coord_val(rec, key, default=0.0):
    """读取坐标（整数部分 + key_FRAC/100000，与 schdoc.point 一致）。"""
    try:
        whole = float(rec.get(key, default) or 0.0)
    except (TypeError, ValueError):
        whole = float(default)
    try:
        frac = float(rec.get(f'{key}_FRAC', 0.0) or 0.0)
    except (TypeError, ValueError):
        frac = 0.0
    return whole + frac / _COORD_SCALE


def _qpt(x, y):
    """量化为 1/100000 整数坐标元组，兼顾分数格精度与 O(1) 并查集哈希性能。"""
    return (int(round(float(x) * _COORD_SCALE)), int(round(float(y) * _COORD_SCALE)))


def _is_dnp_flag(value):
    if isinstance(value, bool):
        return value
    return str(value or '').strip().lower() in ('1', 'true', 'yes', 'y', 'dnp', 'dni')


def _params_mark_dnp(params):
    for k, v in (params or {}).items():
        uk = str(k or '').strip().upper()
        if uk in ('DNP', 'DNI', 'DO NOT POPULATE') and _is_dnp_flag(v):
            return True
        if uk in ('FITTED', 'POPULATE', 'MOUNT') and str(v or '').strip().lower() in ('0', 'false', 'no', 'n', 'dnp'):
            return True
    return False


def _entry_anchor(sym_rec, entry_rec):
    """计算 SheetEntry（RECORD=16）或 HarnessEntry（RECORD=216）的外端连接量化坐标。"""
    if 'LOCATION.X' in entry_rec and 'LOCATION.Y' in entry_rec:
        return _qpt(_coord_val(entry_rec, 'LOCATION.X'), _coord_val(entry_rec, 'LOCATION.Y'))
    sx = _coord_val(sym_rec, 'LOCATION.X')
    sy = _coord_val(sym_rec, 'LOCATION.Y')
    sw = float(sym_rec.get('XSIZE', 0) or 0)
    sh = float(sym_rec.get('YSIZE', 0) or 0)
    side = _parse_int(entry_rec.get('SIDE', 0))
    dist = _parse_int(entry_rec.get('DISTANCEFROMTOP', 0)) * 10.0 + (
        float(entry_rec.get('DISTANCEFROMTOP_FRAC1', 0) or 0) / 10000.0
    )
    if side == 0:
        return _qpt(sx, sy - dist)
    if side == 1:
        return _qpt(sx + sw, sy - dist)
    if side == 2:
        return _qpt(sx + dist, sy)
    if side == 3:
        return _qpt(sx + dist, sy - sh)
    return _qpt(sx, sy)


def _point_on_rect_border(pt, rect, tol=2 * _COORD_SCALE):
    px, py = pt
    x1, y1, x2, y2 = rect
    on_lr = (abs(px - x1) <= tol or abs(px - x2) <= tol) and (y1 - tol <= py <= y2 + tol)
    on_tb = (abs(py - y1) <= tol or abs(py - y2) <= tol) and (x1 - tol <= px <= x2 + tol)
    return on_lr or on_tb


def _expand_bus_name(name):
    """展开总线命名语法（例如 PWM[1..4] -> [PWM1, PWM2, PWM3, PWM4], D[3..0] -> [D3..D0]）。"""
    s = str(name or '').strip()
    m = re.fullmatch(r'([A-Za-z_][A-Za-z0-9_]*)\[(\d+)\.\.(\d+)\]', s)
    if not m:
        return []
    prefix, a, b = m.group(1), int(m.group(2)), int(m.group(3))
    if abs(b - a) > 256:
        return []
    step = 1 if b >= a else -1
    return [f'{prefix}{i}' for i in range(a, b + step, step)]


def _extract_schdoc_file(path):
    """二进制完整解析单个 .SchDoc：支持多部件/DeMorgan 过滤、隐藏引脚、总线、线束、离图、Net Tie 与 NoERC。"""
    records = read_schdoc(path)
    sheet_name = Path(path).stem
    part_records = {}
    children = defaultdict(list)
    sheet_symbols = {}
    harness_connectors = {}
    ports = []
    off_sheets = []
    wires = []
    bus_segs = []
    bus_entries = []
    harness_segs = []
    labels = []
    power_ports = []
    junctions = []
    no_erc_pts = []

    for idx, rec in enumerate(records):
        kind = rec.get('RECORD')
        if kind == '1':
            part_records[idx] = rec
        elif kind == '15':
            sheet_symbols[idx] = {'record': rec, 'sheet': sheet_name, 'name': '', 'filename': '', 'entries': []}
        elif kind == '215':
            x = _coord_val(rec, 'LOCATION.X')
            y = _coord_val(rec, 'LOCATION.Y')
            w = float(rec.get('XSIZE', 0) or 0)
            h = float(rec.get('YSIZE', 0) or 0)
            q1, q2 = _qpt(min(x, x + w), min(y, y - h)), _qpt(max(x, x + w), max(y, y - h))
            harness_connectors[idx] = {
                'record': rec,
                'rect': (q1[0], q1[1], q2[0], q2[1]),
                'entries': [],
            }
        if 'OWNERINDEX' in rec:
            try:
                owner = int(rec['OWNERINDEX']) + 1
                children[owner].append((idx, rec))
            except ValueError:
                pass

    # 递归搜集一个器件名下的全部子记录（包含 44->45->46/47/48 封装链表）
    def all_descendants(root_idx):
        stack = list(children.get(root_idx, []))
        seen = set()
        out = []
        while stack:
            cidx, crec = stack.pop()
            if cidx in seen:
                continue
            seen.add(cidx)
            out.append(crec)
            stack.extend(children.get(cidx, []))
        return out

    # 仅合并同库且 CURRENTPARTID 互异的多部件实例；普通重复位号保留独立记录供审图告警
    def _is_multipart_pair(existing, part_count, cur_part, lib_ref):
        if not lib_ref or existing.get('lib_ref', '').upper() != lib_ref.upper():
            return False
        return cur_part not in existing.get('_part_ids', set())

    comp_slots = []
    comp_candidates_by_ref = defaultdict(list)
    pin_hot_map = defaultdict(list)
    hidden_pins = []
    all_pins = []

    for idx, rec in part_records.items():
        desc = all_descendants(idx)
        des_rec = next((r for r in desc if r.get('RECORD') == '34'), None)
        ref = (des_rec or {}).get('TEXT') or f'#{idx}'
        cur_part = _parse_int(rec.get('CURRENTPARTID', 1), 1)
        part_count = _parse_int(rec.get('PARTCOUNT', 1), 1)
        disp_mode = _parse_int(rec.get('DISPLAYMODE', 0), 0)
        comp_type = str(rec.get('COMPONENTTYPE', '0')).strip()
        lib_ref = rec.get('LIBREFERENCE', '')
        params = {}
        footprint = ''
        value = ''
        for r in desc:
            rk = r.get('RECORD')
            if rk == '41':
                pname = r.get('NAME', '')
                pval = r.get('TEXT', '')
                if pname:
                    params[pname] = pval
                if pname.lower() in ('comment', 'value') and not value:
                    value = pval
            elif rk == '45' and r.get('MODELTYPE', '').upper() == 'PCBLIB' and r.get('MODELNAME'):
                footprint = r['MODELNAME']
        is_net_tie = (
            comp_type in ('2', '3', '4')
            or 'NETTIE' in lib_ref.upper()
            or 'NET_TIE' in lib_ref.upper()
            or str(params.get('Role', '')).upper() == 'NET_TIE'
        )
        ref_key = ref.upper()
        target_comp = None
        for cand in comp_candidates_by_ref.get(ref_key, ()):
            if _is_multipart_pair(cand, part_count, cur_part, lib_ref):
                target_comp = cand
                break
        if target_comp is None:
            target_comp = {
                'ref': ref,
                'sheet': sheet_name,
                'lib_ref': lib_ref,
                'footprint': footprint or params.get('Footprint', ''),
                'source_library': rec.get('SOURCELIBRARYNAME', ''),
                'description': rec.get('COMPONENTDESCRIPTION', ''),
                'value': value or lib_ref,
                'params': params,
                'pins': [],
                'location': [round(float(rec.get('LOCATION.X', 0))), round(float(rec.get('LOCATION.Y', 0)))],
                'is_net_tie': is_net_tie,
                'dnp': _params_mark_dnp(params),
                '_part_count': part_count,
                '_part_ids': {cur_part},
            }
            comp_slots.append(target_comp)
            comp_candidates_by_ref[ref_key].append(target_comp)
        else:
            target_comp['params'].update(params)
            if footprint and not target_comp['footprint']:
                target_comp['footprint'] = footprint
            if is_net_tie:
                target_comp['is_net_tie'] = True
            if _params_mark_dnp(params):
                target_comp['dnp'] = True
            target_comp['_part_count'] = max(target_comp['_part_count'], part_count)
            target_comp['_part_ids'].add(cur_part)

        for r in desc:
            if r.get('RECORD') != '2':
                continue
            p_part = _parse_int(r.get('OWNERPARTID', 0), 0)
            p_mode = _parse_int(r.get('OWNERPARTDISPLAYMODE', 0), 0)
            # 1.1: 仅保留属于当前实例部件（或公共 0/-1）且匹配当前显示模式的引脚
            if p_part not in (0, -1, cur_part) or p_mode != disp_mode:
                continue
            flags = _parse_int(r.get('PINCONGLOMERATE', 0), 0)
            is_hidden = bool(flags & 4) or str(r.get('ISHIDDEN', '')).upper() == 'T'
            hot = _qpt(*pin_end(r))
            elec = ELECTRICAL_NAMES.get(_parse_int(r.get('ELECTRICAL', 4), 4), 'passive')
            pnum = r.get('DESIGNATOR', '')
            # 多部件实例会携带 OWNERPARTID=0 公共引脚副本，同页按 (ref, pin_number) 去重
            if any(p.get('number') == pnum and p.get('hidden') == is_hidden for p in target_comp['pins']):
                continue
            pin_info = {
                'number': pnum,
                'name': r.get('NAME', ''),
                'electrical': elec,
                'hot': hot,
                'sheet': sheet_name,
                'ref': ref,
                'net': '',
                'hidden': is_hidden,
                'hidden_net': (
                    (r.get('HIDDENNETNAME') or r.get('CONNECTTO') or r.get('NAME') or '').strip() if is_hidden else ''
                ),
            }
            pin_idx = len(all_pins)
            pin_info['_idx'] = pin_idx
            all_pins.append(pin_info)
            target_comp['pins'].append(pin_info)
            if is_hidden:
                hidden_pins.append(pin_info)
            else:
                pin_hot_map[hot].append(pin_idx)

    # 解析层次图纸块与端口
    for idx, sym in sheet_symbols.items():
        srec = sym['record']
        for _, crec in children.get(idx, []):
            ck = crec.get('RECORD')
            if ck == '32':
                sym['name'] = crec.get('TEXT', '')
            elif ck == '33':
                sym['filename'] = crec.get('TEXT', '')
            elif ck == '16':
                sym['entries'].append(
                    {
                        'name': crec.get('NAME', ''),
                        'side': _parse_int(crec.get('SIDE', 0), 0),
                        'distance': _parse_int(crec.get('DISTANCEFROMTOP', 0), 0) * 10.0
                        + float(crec.get('DISTANCEFROMTOP_FRAC1', 0) or 0) / 10000.0,
                        'io_type': _parse_int(crec.get('IOTYPE', 3), 3),
                        'at': _entry_anchor(srec, crec),
                    }
                )
        sym.pop('record', None)

    # 解析线束连接器入口
    for idx, hc in harness_connectors.items():
        hrec = hc['record']
        for _, crec in children.get(idx, []):
            if crec.get('RECORD') == '216':
                hc['entries'].append({'name': crec.get('NAME', '').strip(), 'at': _entry_anchor(hrec, crec)})
        hc.pop('record', None)

    for rec in records[2:]:
        kind = rec.get('RECORD')
        if kind == '27':
            cnt = _parse_int(rec.get('LOCATIONCOUNT', 0), 0)
            pts = [_qpt(_coord_val(rec, f'X{i}'), _coord_val(rec, f'Y{i}')) for i in range(1, cnt + 1)]
            wires.extend((a, b) for a, b in zip(pts, pts[1:]) if a != b)
        elif kind == '26':
            cnt = _parse_int(rec.get('LOCATIONCOUNT', 0), 0)
            pts = [_qpt(_coord_val(rec, f'X{i}'), _coord_val(rec, f'Y{i}')) for i in range(1, cnt + 1)]
            bus_segs.extend((a, b) for a, b in zip(pts, pts[1:]) if a != b)
        elif kind == '37':
            bus_entries.append(
                (
                    _qpt(_coord_val(rec, 'LOCATION.X'), _coord_val(rec, 'LOCATION.Y')),
                    _qpt(_coord_val(rec, 'CORNER.X'), _coord_val(rec, 'CORNER.Y')),
                )
            )
        elif kind == '217':
            cnt = _parse_int(rec.get('LOCATIONCOUNT', 0), 0)
            pts = [_qpt(_coord_val(rec, f'X{i}'), _coord_val(rec, f'Y{i}')) for i in range(1, cnt + 1)]
            harness_segs.extend((a, b) for a, b in zip(pts, pts[1:]) if a != b)
        elif kind == '25':
            labels.append({'name': rec.get('TEXT', '').strip(), 'at': _qpt(*point(rec))})
        elif kind == '17':
            power_ports.append({'name': rec.get('TEXT', '').strip(), 'at': _qpt(*point(rec))})
        elif kind == '18':
            px, py = point(rec)
            w = float(rec.get('WIDTH', 60)) + float(rec.get('WIDTH_FRAC', 0) or 0) / _COORD_SCALE
            style = _parse_int(rec.get('STYLE', 0), 0)
            if style in (4, 5, 6, 7):
                p_end = _qpt(px, py + w)
            else:
                p_end = _qpt(px + w, py)
            ports.append(
                {
                    'sheet': sheet_name,
                    'name': rec.get('NAME', '').strip(),
                    'at': _qpt(px, py),
                    'end': p_end,
                    'io_type': _parse_int(rec.get('IOTYPE', 3), 3),
                }
            )
        elif kind == '225':
            nm = (rec.get('TEXT') or rec.get('NAME') or '').strip()
            off_sheets.append({'sheet': sheet_name, 'name': nm, 'at': _qpt(*point(rec))})
        elif kind == '22':
            no_erc_pts.append(_qpt(*point(rec)))
        elif kind == '29':
            junctions.append(_qpt(*point(rec)))

    # 1.5: 坐标哈希 + 水平/垂直线段桶索引 + 按秩路径压缩并查集（彻底取代三重循环与 list.index）
    h_segs = defaultdict(list)  # y -> [(x1, x2, wire_id)]
    v_segs = defaultdict(list)  # x -> [(y1, y2, wire_id)]
    endpoint_wires = defaultdict(list)

    for i, ((x1, y1), (x2, y2)) in enumerate(wires):
        endpoint_wires[(x1, y1)].append(i)
        endpoint_wires[(x2, y2)].append(i)
        if y1 == y2:
            h_segs[y1].append((min(x1, x2), max(x1, x2), i))
        elif x1 == x2:
            v_segs[x1].append((min(y1, y2), max(y1, y2), i))

    def wires_at_point(pt):
        px, py = pt
        hits = list(endpoint_wires.get(pt, ()))
        for x1, x2, wid in h_segs.get(py, ()):
            if x1 <= px <= x2:
                hits.append(wid)
        for y1, y2, wid in v_segs.get(px, ()):
            if y1 <= py <= y2:
                hits.append(wid)
        return hits

    uf = _UnionFind()
    for i in range(len(wires)):
        uf.find(('w', i))

    # 端点重合（O(1) 哈希合并）与端点 T 接其他线段中段
    for pt, wids in endpoint_wires.items():
        first = ('w', wids[0])
        for wid in wids[1:]:
            uf.union(first, ('w', wid))
        px, py = pt
        for x1, x2, wid in h_segs.get(py, ()):
            if x1 <= px <= x2:
                uf.union(first, ('w', wid))
        for y1, y2, wid in v_segs.get(px, ()):
            if y1 <= py <= y2:
                uf.union(first, ('w', wid))

    # 显式 Junction 节点合并相交线段
    for pt in junctions:
        hits = wires_at_point(pt)
        for h in hits[1:]:
            uf.union(('w', hits[0]), ('w', h))

    # 非隐藏引脚接入导线及同坐标互连（O(1) 查表，绝不使用 list.index）
    for pin in all_pins:
        pidx = pin['_idx']
        pkey = ('p', pidx)
        uf.find(pkey)
        if pin['hidden']:
            continue
        hot = pin['hot']
        for wid in wires_at_point(hot):
            uf.union(pkey, ('w', wid))
    for pin_indices in pin_hot_map.values():
        if len(pin_indices) > 1:
            base = ('p', pin_indices[0])
            for pidx in pin_indices[1:]:
                uf.union(base, ('p', pidx))

    # 锚点类网络标识符接入页内并查集
    def connect_anchor(node_key, anchors):
        uf.find(node_key)
        for anc in anchors:
            for wid in wires_at_point(anc):
                uf.union(node_key, ('w', wid))
            for pidx in pin_hot_map.get(anc, ()):
                uf.union(node_key, ('p', pidx))

    root_meta = defaultdict(
        lambda: {
            'labels': set(),
            'powers': set(),
            'ports': set(),
            'offsheets': set(),
            'hidden': set(),
            'entries': set(),
        }
    )

    for n, item in enumerate(labels):
        key = ('lbl', n)
        connect_anchor(key, [item['at']])
    for n, item in enumerate(power_ports):
        key = ('pwr', n)
        connect_anchor(key, [item['at']])
    for n, item in enumerate(ports):
        key = ('port', n)
        connect_anchor(key, [item['at'], item['end']])
    for n, item in enumerate(off_sheets):
        key = ('off', n)
        connect_anchor(key, [item['at']])

    # SheetEntry 外端坐标接入父页导线
    entry_nodes = []
    for sym_idx, sym in enumerate(sheet_symbols.values()):
        for e_idx, entry in enumerate(sym['entries']):
            key = ('entry', sym_idx, e_idx)
            connect_anchor(key, [entry['at']])
            entry_nodes.append((sym, entry, key))

    # Signal Harness 连通：把同一束线上的 HarnessConnector 归组，并按同名 Entry 跨接
    h_uf = _UnionFind()
    h_ep = defaultdict(list)
    for i, (a, b) in enumerate(harness_segs):
        h_uf.find(('hs', i))
        h_ep[a].append(i)
        h_ep[b].append(i)
    for _pt, hids in h_ep.items():
        for hid in hids[1:]:
            h_uf.union(('hs', hids[0]), ('hs', hid))
    hc_list = list(harness_connectors.values())
    hc_entry_keys = []
    for hc_i, hc in enumerate(hc_list):
        h_uf.find(('hc', hc_i))
        for hs_i, (a, b) in enumerate(harness_segs):
            if _point_on_rect_border(a, hc['rect']) or _point_on_rect_border(b, hc['rect']):
                h_uf.union(('hc', hc_i), ('hs', hs_i))
        for e_i, entry in enumerate(hc['entries']):
            ekey = ('hce', hc_i, e_i)
            connect_anchor(ekey, [entry['at']])
            hc_entry_keys.append((hc_i, entry['name'], ekey))
    bundle_entries = defaultdict(list)
    for hc_i, ename, ekey in hc_entry_keys:
        if ename:
            bundle_entries[(h_uf.find(('hc', hc_i)), ename)].append(ekey)
    for keys in bundle_entries.values():
        for k in keys[1:]:
            uf.union(keys[0], k)

    # Bus (RECORD=26) + BusEntry (RECORD=37) 拓扑识别（按成员名绑定，绝不短接总线内不同成员）
    b_h = defaultdict(list)
    b_v = defaultdict(list)
    b_ep = defaultdict(list)
    bus_uf = _UnionFind()
    for i, ((x1, y1), (x2, y2)) in enumerate(bus_segs):
        bus_uf.find(('b', i))
        b_ep[(x1, y1)].append(i)
        b_ep[(x2, y2)].append(i)
        if y1 == y2:
            b_h[y1].append((min(x1, x2), max(x1, x2), i))
        elif x1 == x2:
            b_v[x1].append((min(y1, y2), max(y1, y2), i))

    def buses_at_point(pt):
        px, py = pt
        hits = list(b_ep.get(pt, ()))
        for x1, x2, bid in b_h.get(py, ()):
            if x1 <= px <= x2:
                hits.append(bid)
        for y1, y2, bid in b_v.get(px, ()):
            if y1 <= py <= y2:
                hits.append(bid)
        return hits

    for pt, bids in b_ep.items():
        for bid in bids[1:]:
            bus_uf.union(('b', bids[0]), ('b', bid))
        for hit in buses_at_point(pt):
            bus_uf.union(('b', bids[0]), ('b', hit))

    bus_group_members = defaultdict(set)
    for item in labels:
        exp = _expand_bus_name(item['name'])
        if exp:
            for bid in buses_at_point(item['at']):
                bus_group_members[bus_uf.find(('b', bid))].update(exp)
    for item in ports:
        exp = _expand_bus_name(item['name'])
        if exp:
            for anc in (item['at'], item['end']):
                for bid in buses_at_point(anc):
                    bus_group_members[bus_uf.find(('b', bid))].update(exp)
    for _sym, entry, _key in entry_nodes:
        exp = _expand_bus_name(entry.get('name', ''))
        if exp:
            for bid in buses_at_point(entry['at']):
                bus_group_members[bus_uf.find(('b', bid))].update(exp)

    # 通过 BusEntry 把支线上的成员名登记到对应总线（用于核验支线归属与跨页展开）
    bus_branch_members = defaultdict(list)
    for p1, p2 in bus_entries:
        b1, b2 = buses_at_point(p1), buses_at_point(p2)
        if b1 and not b2:
            bus_root, tap_pt = bus_uf.find(('b', b1[0])), p2
        elif b2 and not b1:
            bus_root, tap_pt = bus_uf.find(('b', b2[0])), p1
        else:
            continue
        for wid in wires_at_point(tap_pt):
            bus_branch_members[bus_root].append(('w', wid))
        for pidx in pin_hot_map.get(tap_pt, ()):
            bus_branch_members[bus_root].append(('p', pidx))
        for n, item in enumerate(labels):
            if item['at'] == tap_pt and not _expand_bus_name(item['name']):
                bus_branch_members[bus_root].append(('lbl', n))

    # 页内同名标号 / 电源 / 端口 / 离图连接器 / 隐藏引脚合并（AD 规则大小写不敏感；跳过总线范围标号）
    same_sheet_groups = defaultdict(list)
    for n, item in enumerate(labels):
        if item['name'] and not _expand_bus_name(item['name']):
            same_sheet_groups[('lbl', item['name'].upper())].append(('lbl', n))
    for n, item in enumerate(power_ports):
        if item['name']:
            same_sheet_groups[('pwr', item['name'].upper())].append(('pwr', n))
    for n, item in enumerate(ports):
        if item['name'] and not _expand_bus_name(item['name']):
            same_sheet_groups[('port', item['name'].upper())].append(('port', n))
    for n, item in enumerate(off_sheets):
        if item['name'] and not _expand_bus_name(item['name']):
            same_sheet_groups[('off', item['name'].upper())].append(('off', n))
    for pin in hidden_pins:
        hnet = pin['hidden_net']
        pkey = ('p', pin['_idx'])
        if hnet:
            same_sheet_groups[('hidden', hnet.upper())].append(pkey)
    for members in same_sheet_groups.values():
        for m in members[1:]:
            uf.union(members[0], m)

    # 收集每个页内连通分量的全部标识符来源（跳过总线范围名以免污染普通单网）
    for n, item in enumerate(labels):
        if item['name'] and not _expand_bus_name(item['name']):
            root_meta[uf.find(('lbl', n))]['labels'].add(item['name'])
    for n, item in enumerate(power_ports):
        if item['name']:
            root_meta[uf.find(('pwr', n))]['powers'].add(item['name'])
    for n, item in enumerate(ports):
        if item['name'] and not _expand_bus_name(item['name']):
            root_meta[uf.find(('port', n))]['ports'].add(item['name'])
    for n, item in enumerate(off_sheets):
        if item['name'] and not _expand_bus_name(item['name']):
            root_meta[uf.find(('off', n))]['offsheets'].add(item['name'])
    for pin in hidden_pins:
        if pin['hidden_net']:
            root_meta[uf.find(('p', pin['_idx']))]['hidden'].add(pin['hidden_net'])
    for _sym, entry, key in entry_nodes:
        r = uf.find(key)
        entry['local_root'] = r
        if entry['name']:
            root_meta[r]['entries'].add(entry['name'])

    # 记录 Port 对应的页内连通根，供跨页 Hierarchical 合并使用
    for n, item in enumerate(ports):
        item['local_root'] = uf.find(('port', n))

    # 选定页内显示名称（仅用于单页读取或无跨页冲突时）
    def pick_local_name(root):
        info = root_meta.get(root)
        if info:
            for k in ('powers', 'hidden', 'ports', 'offsheets', 'labels', 'entries'):
                if info[k]:
                    return sorted(info[k])[0]
        return f'NET_{sheet_name}_{root[0]}_{root[1]}'

    sheet_nets = defaultdict(list)
    for pin in all_pins:
        root = uf.find(('p', pin['_idx']))
        pin['local_root'] = root
        net = pick_local_name(root)
        pin['net'] = net
        sheet_nets[net].append(
            {
                'ref': pin['ref'],
                'pin': pin['number'],
                'pin_name': pin['name'],
                'electrical': pin['electrical'],
                'sheet': sheet_name,
            }
        )

    # NoERC 匹配到的引脚与网络
    no_erc = []
    for pt in no_erc_pts:
        matched_pins = [all_pins[pidx] for pidx in pin_hot_map.get(pt, ())]
        if matched_pins:
            for mp in matched_pins:
                no_erc.append(
                    {
                        'sheet': sheet_name,
                        'at': [pt[0] / _COORD_SCALE, pt[1] / _COORD_SCALE],
                        'ref': mp['ref'],
                        'pin': mp['number'],
                        'net': mp['net'],
                    }
                )
        else:
            wids = wires_at_point(pt)
            net_name = pick_local_name(uf.find(('w', wids[0]))) if wids else ''
            no_erc.append(
                {
                    'sheet': sheet_name,
                    'at': [pt[0] / _COORD_SCALE, pt[1] / _COORD_SCALE],
                    'ref': '',
                    'pin': '',
                    'net': net_name,
                }
            )

    # Net Tie 登记（保持两侧网络独立，绝不短接）
    net_ties = []
    for comp in comp_slots:
        if comp.get('is_net_tie'):
            tie_nets = sorted({p['net'] for p in comp['pins'] if p.get('net')})
            net_ties.append({'ref': comp['ref'], 'sheet': sheet_name, 'nets': tie_nets})

    # 记录每个总线组内实际命名的成员支线根，供跨页 Hierarchical 总线按成员配对
    bus_members_by_name = defaultdict(lambda: defaultdict(list))
    for broot, b_members in bus_group_members.items():
        allowed = set(b_members)
        for node_key in bus_branch_members.get(broot, ()):
            lroot = uf.find(node_key)
            for lbl_name in root_meta.get(lroot, {}).get('labels', ()):
                if lbl_name.upper() in {a.upper() for a in allowed}:
                    for bname_src in (lbl_name,):
                        bus_members_by_name[broot][bname_src].append(lroot)
    bus_port_members = defaultdict(dict)
    for item in ports:
        exp = _expand_bus_name(item['name'])
        if exp:
            for anc in (item['at'], item['end']):
                for bid in buses_at_point(anc):
                    broot = bus_uf.find(('b', bid))
                    for mem, roots in bus_members_by_name.get(broot, {}).items():
                        bus_port_members[item['name']].setdefault(mem, []).extend(roots)
    bus_entry_members = defaultdict(dict)
    for _sym, entry, _key in entry_nodes:
        exp = _expand_bus_name(entry.get('name', ''))
        if exp:
            for bid in buses_at_point(entry['at']):
                broot = bus_uf.find(('b', bid))
                for mem, roots in bus_members_by_name.get(broot, {}).items():
                    bus_entry_members[entry['name']].setdefault(mem, []).extend(roots)

    # 清理内部临时字段前保存 _local_meta 给跨页合并使用
    local_roots_info = {r: {k: sorted(v) for k, v in info.items()} for r, info in root_meta.items()}
    return {
        'sheet': {'name': sheet_name, 'filename': Path(path).name, 'path': str(path)},
        'components': [_enrich_component(c) for c in comp_slots],
        'nets': dict(sheet_nets),
        'sheet_symbols': list(sheet_symbols.values()),
        'ports': ports,
        'off_sheets': off_sheets,
        'no_erc': no_erc,
        'net_ties': net_ties,
        'bus_count': len(bus_segs),
        'bus_entry_count': len(bus_entries),
        '_bus_port_members': {k: dict(v) for k, v in bus_port_members.items()},
        '_bus_entry_members': {k: dict(v) for k, v in bus_entry_members.items()},
        '_local_roots': local_roots_info,
    }


# AD26.4.1 真机实证：HierarchyMode 0=Automatic, 1=Flat, 2=Hierarchical, 3=Global
HIERARCHY_MODE_MAP = {0: 'Automatic', 1: 'Flat', 2: 'Hierarchical', 3: 'Global'}
SCOPE_MAP = {0: 'Automatic', 1: 'Flat', 2: 'Global', 3: 'Hierarchical'}


def ingest_schdoc_or_prj(target, bom_path=None):
    """二进制读取单个 .SchDoc 或整个 .PrjPcb，按 HierarchyMode / NetIdentifierScope 合并跨页网络。"""
    target = Path(target).resolve()
    sch_files = []
    configured_scope = 'Global'
    if target.suffix.lower() == '.prjpcb':
        text = _decode_text(target)
        m_scope = re.search(r'(?m)^NetIdentifierScope=(\d+)', text)
        m_hm = re.search(r'(?m)^HierarchyMode=(\d+)', text)
        if m_scope:
            configured_scope = SCOPE_MAP.get(int(m_scope.group(1)), 'Automatic')
        elif m_hm:
            configured_scope = HIERARCHY_MODE_MAP.get(int(m_hm.group(1)), 'Automatic')
        else:
            configured_scope = 'Global'
        for m in re.finditer(r'(?m)^DocumentPath=([^\r\n]+)', text):
            doc = (target.parent / m.group(1).strip()).resolve()
            if doc.suffix.lower() == '.schdoc' and doc.is_file():
                sch_files.append(doc)
    elif target.suffix.lower() == '.schdoc':
        sch_files = [target]
    else:
        raise ValueError(f'不支持的文件类型：{target}')

    parsed_pages = [_extract_schdoc_file(f) for f in sch_files]
    has_sheet_syms = any(p['sheet_symbols'] for p in parsed_pages)
    has_ports = any(p['ports'] or p['off_sheets'] for p in parsed_pages)
    if configured_scope == 'Automatic':
        effective_scope = 'Hierarchical' if has_sheet_syms else ('Flat' if has_ports else 'Global')
    else:
        effective_scope = configured_scope

    # 1.4: 跨页网络并查集
    x_uf = _UnionFind()
    node_meta = {}
    ports_by_sheet_name = defaultdict(list)

    for pg in parsed_pages:
        sname = pg['sheet']['name']
        for lroot, info in pg['_local_roots'].items():
            xkey = (sname, lroot)
            x_uf.find(xkey)
            node_meta[xkey] = info
        for port in pg['ports']:
            if port['name']:
                xkey = (sname, port['local_root'])
                x_uf.find(xkey)
                ports_by_sheet_name[(sname.upper(), port['name'].upper())].append(xkey)
        for comp in pg['components']:
            for pin in comp['pins']:
                x_uf.find((sname, pin['local_root']))

    # 电源端口与隐藏电源脚始终跨页同名合并（大小写不敏感）
    global_power_groups = defaultdict(list)
    global_label_groups = defaultdict(list)
    flat_port_groups = defaultdict(list)
    offsheet_groups = defaultdict(list)

    for xkey, info in node_meta.items():
        for nm in info.get('powers', ()) + info.get('hidden', ()):
            global_power_groups[nm.upper()].append(xkey)
        for nm in info.get('labels', ()):
            global_label_groups[nm.upper()].append(xkey)
        for nm in info.get('ports', ()):
            flat_port_groups[nm.upper()].append(xkey)
        for nm in info.get('offsheets', ()):
            offsheet_groups[nm.upper()].append(xkey)

    # 电源端口与隐藏电源脚始终跨页同名合并；若其他页局部 Label 与已声明的全局电源/隐藏脚同名，按 AD 电源规则并入该电源网
    for nm, members in global_power_groups.items():
        for m in members[1:]:
            x_uf.union(members[0], m)
        for lm in global_label_groups.get(nm, ()):
            x_uf.union(members[0], lm)

    if effective_scope == 'Global':
        global_all = defaultdict(list)
        for grp in (global_label_groups, flat_port_groups, offsheet_groups):
            for nm_up, members in grp.items():
                global_all[nm_up].extend(members)
        for members in global_all.values():
            for m in members[1:]:
                x_uf.union(members[0], m)
    elif effective_scope == 'Flat':
        for grp in (flat_port_groups, offsheet_groups):
            for members in grp.values():
                for m in members[1:]:
                    x_uf.union(members[0], m)
    else:  # Hierarchical
        # 仅通过父页 SheetSymbol -> SheetEntry <-> 子页同名 Port 连通（含总线按成员名配对）
        page_by_upper = {pg['sheet']['name'].upper(): pg for pg in parsed_pages}
        for pg in parsed_pages:
            parent_sname = pg['sheet']['name']
            parent_bus_entries = pg.get('_bus_entry_members') or {}
            for sym in pg['sheet_symbols']:
                child_stem = Path(sym.get('filename', '')).stem.upper()
                if not child_stem:
                    continue
                child_pg = page_by_upper.get(child_stem)
                child_bus_ports = (child_pg or {}).get('_bus_port_members') or {}
                child_sname = child_pg['sheet']['name'] if child_pg else ''
                for entry in sym.get('entries', ()):
                    ename = entry.get('name', '')
                    if not ename:
                        continue
                    if _expand_bus_name(ename):
                        pmap = parent_bus_entries.get(ename, {})
                        cmap = child_bus_ports.get(ename, {})
                        for mem in _expand_bus_name(ename):
                            p_roots = pmap.get(mem, [])
                            c_roots = cmap.get(mem, [])
                            if p_roots and c_roots:
                                anchor = (parent_sname, p_roots[0])
                                for pr in p_roots[1:]:
                                    x_uf.union(anchor, (parent_sname, pr))
                                for cr in c_roots:
                                    x_uf.union(anchor, (child_sname, cr))
                    else:
                        parent_key = (parent_sname, entry['local_root'])
                        for child_key in ports_by_sheet_name.get((child_stem, ename.upper()), ()):
                            x_uf.union(parent_key, child_key)

    # 汇总每个跨页连通组的候选名
    group_info = defaultdict(
        lambda: {'powers': set(), 'hidden': set(), 'ports': set(), 'offsheets': set(), 'labels': set(), 'sheets': set()}
    )
    for xkey, info in node_meta.items():
        groot = x_uf.find(xkey)
        group_info[groot]['sheets'].add(xkey[0])
        for k in ('powers', 'hidden', 'ports', 'offsheets', 'labels'):
            group_info[groot][k].update(info.get(k, ()))

    # 初步选定网名；若多个互不连通的跨页组同名（例如 Flat/Hierarchical 下两页各有局部 LOCAL_SIG），加页前缀防合并
    all_groots = set()
    for pg in parsed_pages:
        sname = pg['sheet']['name']
        for comp in pg['components']:
            for pin in comp['pins']:
                groot = x_uf.find((sname, pin['local_root']))
                all_groots.add(groot)
                group_info[groot]['sheets'].add(sname)

    raw_name_by_groot = {}
    name_to_groots = defaultdict(list)
    for groot in sorted(all_groots, key=lambda g: (g[0], g[1][0], g[1][1])):
        gi = group_info[groot]
        chosen = None
        for k in ('powers', 'hidden', 'ports', 'offsheets', 'labels'):
            if gi[k]:
                chosen = sorted(gi[k])[0]
                break
        if not chosen:
            chosen = f'NET_{groot[0]}_{groot[1][0]}_{groot[1][1]}'
        raw_name_by_groot[groot] = chosen
        name_to_groots[chosen].append(groot)

    final_name_by_groot = {}
    for chosen, groots in name_to_groots.items():
        if len(groots) == 1:
            final_name_by_groot[groots[0]] = chosen
        else:
            for g in groots:
                final_name_by_groot[g] = f'{g[0]}::{chosen}'

    sheets = []
    components = []
    comp_merged = defaultdict(list)
    sheet_symbols = []
    all_ports = []
    all_no_erc = []
    all_net_ties = []
    merged_nets = defaultdict(list)
    net_aliases = defaultdict(set)

    for pg in parsed_pages:
        sname = pg['sheet']['name']
        sheets.append(pg['sheet'])
        sheet_symbols.extend(pg['sheet_symbols'])
        all_ports.extend(pg['ports'])
        all_no_erc.extend(pg['no_erc'])
        all_net_ties.extend(pg['net_ties'])
        for comp in pg['components']:
            for pin in comp['pins']:
                groot = x_uf.find((sname, pin['local_root']))
                net_name = final_name_by_groot[groot]
                pin['net'] = net_name
                pin.pop('local_root', None)
                pin.pop('_idx', None)
                gi = group_info.get(groot)
                if gi:
                    for k in ('powers', 'hidden', 'ports', 'offsheets', 'labels'):
                        net_aliases[net_name].update(gi[k])
                merged_nets[net_name].append(
                    {
                        'ref': pin['ref'],
                        'pin': pin['number'],
                        'pin_name': pin['name'],
                        'electrical': pin['electrical'],
                        'sheet': sname,
                    }
                )
            cref = comp.get('ref', '')
            c_key = cref.upper()
            c_pc = comp.get('_part_count', 1)
            c_pids = set(comp.get('_part_ids') or ())
            c_lib = comp.get('lib_ref', '').upper()
            matched_mp = None
            if cref:
                for existing in comp_merged.get(c_key, ()):
                    if (
                        c_lib
                        and existing.get('lib_ref', '').upper() == c_lib
                        and c_pids
                        and existing.get('_part_ids', set()).isdisjoint(c_pids)
                    ):
                        matched_mp = existing
                        break
            if matched_mp is not None:
                seen_p = {p.get('number') for p in matched_mp['pins']}
                for pin in comp['pins']:
                    if pin.get('number') not in seen_p:
                        matched_mp['pins'].append(pin)
                        seen_p.add(pin.get('number'))
                for k, v in (comp.get('params') or {}).items():
                    matched_mp.setdefault('params', {}).setdefault(k, v)
                matched_mp['_part_count'] = max(matched_mp.get('_part_count', 1), c_pc)
                matched_mp.setdefault('_part_ids', set()).update(c_pids)
            else:
                if cref:
                    comp_merged[c_key].append(comp)
                components.append(comp)

    for comp in components:
        comp.pop('_part_count', None)
        comp.pop('_part_ids', None)

    if bom_path:
        bom = parse_bom(bom_path)
        for comp in components:
            if comp['ref'] in bom:
                for k, v in bom[comp['ref']].items():
                    if v and not comp.get(k):
                        comp[k] = v

    return {
        'meta': {
            'source': 'binary_schdoc',
            'target': str(target),
            'sheet_count': len(sheets),
            'net_identifier_scope': configured_scope,
            'effective_scope': effective_scope,
        },
        'sheets': sheets,
        'components': components,
        'nets': dict(merged_nets),
        'net_aliases': {k: sorted(v) for k, v in net_aliases.items() if len(v) > 1},
        'hierarchy': {'sheet_symbols': sheet_symbols, 'ports': all_ports},
        'no_erc': all_no_erc,
        'net_ties': all_net_ties,
        'erc_violations': [],
    }


def ingest_plan(plan_path):
    """直接读取单页或多页计划 JSON 并生成 DesignIR（保留全部显式 domain/isolation_zone/pin_map）。"""
    plan_path = Path(plan_path)
    plan = json.loads(plan_path.read_text(encoding='utf-8-sig'))
    sheets = []
    components = []
    merged_nets = defaultdict(list)
    sheet_symbols = []
    all_ports = []
    explicit_domains = dict(plan.get('net_domains') or {})
    explicit_iso = dict(plan.get('net_isolation') or {})

    def load_one_sheet(sdict, sname):
        sheets.append({'name': sname, 'filename': f'{sname}.SchDoc'})
        pin_map = sdict.get('pin_map') or {}
        explicit_domains.update(sdict.get('net_domains') or {})
        explicit_iso.update(sdict.get('net_isolation') or {})
        for part in sdict.get('parts', []):
            ref = part['ref']
            pins = []
            if part['kind'] == 'component':
                for p in part.get('pins', []):
                    net = pin_map.get(f'{ref}.{p["number"]}', '')
                    pins.append(
                        {
                            'number': str(p['number']),
                            'name': p.get('name', ''),
                            'electrical': str(p.get('electrical', 'passive')),
                            'net': net,
                            'sheet': sname,
                            'ref': ref,
                        }
                    )
            else:
                # 若 pin_map 中指定了引脚则直接使用，否则按标准符号编号
                pin_defs = part.get('pin_defs') or {}
                found_nos = sorted(
                    {k.split('.', 1)[1] for k in pin_map if k.startswith(f'{ref}.')},
                    key=lambda x: int(x) if x.isdigit() else 999,
                )
                if not found_nos:
                    found_nos = list(pin_defs) or ['1', '2']
                for no in found_nos:
                    info = pin_defs.get(no, {})
                    if isinstance(info, str):
                        info = {'name': info}
                    net = pin_map.get(f'{ref}.{no}', '')
                    pins.append(
                        {
                            'number': str(no),
                            'name': info.get('name', _default_pin_name(part['kind'], no)),
                            'electrical': info.get('electrical', _default_pin_elec(part['kind'], no)),
                            'net': net,
                            'sheet': sname,
                            'ref': ref,
                        }
                    )
            comp = {
                'ref': ref,
                'sheet': sname,
                'kind': part['kind'],
                'lib_ref': part.get('lib_ref', part['kind']),
                'value': str(part.get('value', '')),
                'footprint': str(part.get('footprint', '')),
                'mpn': str(part.get('mpn', '')),
                'manufacturer': str(part.get('manufacturer', '')),
                'voltage_rating': str(part.get('voltage_rating', '')),
                'current_rating': str(part.get('current_rating', '')),
                'power_rating': str(part.get('power_rating', '')),
                'description': str(part.get('description', '')),
                'domain': str(part.get('domain', '')),
                'isolation_zone': str(part.get('isolation_zone', '')),
                'role': str(part.get('role', '')),
                'dnp': _is_dnp_flag(part.get('dnp')) or _params_mark_dnp(part.get('params')),
                'location': part.get('at') or (part.get('body')[:2] if part.get('body') else None),
                'params': dict(part.get('params') or {}),
                'pins': pins,
            }
            for k in ('voltage_rating', 'current_rating', 'power_rating', 'mpn', 'manufacturer', 'footprint'):
                if comp[k]:
                    comp['params'][k] = comp[k]
            components.append(comp)
            for p in pins:
                if p['net']:
                    merged_nets[p['net']].append(
                        {
                            'ref': ref,
                            'pin': p['number'],
                            'pin_name': p['name'],
                            'electrical': p['electrical'],
                            'sheet': sname,
                        }
                    )
        for sym in sdict.get('sheet_symbols', []):
            sheet_symbols.append(
                {
                    'sheet': sname,
                    'name': sym['name'],
                    'filename': sym['filename'],
                    'entries': sym.get('entries', []),
                }
            )
        for port in sdict.get('ports', []):
            all_ports.append(
                {
                    'sheet': sname,
                    'name': port['name'],
                    'io_type': port.get('io_type', 'bidirectional'),
                    'at': port.get('at'),
                }
            )

    if plan.get('sheets'):
        for s in plan['sheets']:
            load_one_sheet(s, s.get('name', 'Sheet'))
    else:
        load_one_sheet(plan, plan.get('name', 'Schematic'))

    # 顶层 pin_map 也允许补充
    for pk, net in (plan.get('pin_map') or {}).items():
        if '.' in pk and not any(
            m['ref'] == pk.split('.')[0] and m['pin'] == pk.split('.')[1] for m in merged_nets.get(net, [])
        ):
            ref, pin = pk.split('.', 1)
            for c in components:
                if c['ref'] == ref:
                    existing = next((p for p in c['pins'] if p['number'] == pin), None)
                    if existing:
                        existing['net'] = net
                    else:
                        c['pins'].append(
                            {
                                'number': pin,
                                'name': _default_pin_name(c['kind'], pin),
                                'electrical': 'passive',
                                'net': net,
                                'sheet': c['sheet'],
                                'ref': ref,
                            }
                        )
            merged_nets[net].append({'ref': ref, 'pin': pin, 'pin_name': '', 'electrical': 'passive', 'sheet': ''})

    return {
        'meta': {
            'source': 'plan_json',
            'plan_path': str(plan_path),
            'project_name': plan.get('name', plan_path.stem),
            'net_domains': explicit_domains,
            'net_isolation': explicit_iso,
        },
        'sheets': sheets,
        'components': components,
        'nets': dict(merged_nets),
        'hierarchy': {'sheet_symbols': sheet_symbols, 'ports': all_ports},
        'erc_violations': [],
    }


def _default_pin_name(kind, no):
    k = str(kind).upper()
    if k in ('SIC_MOSFET', 'MOSFET_4P'):
        return {'1': 'D', '2': 'S', '3': 'KS', '4': 'G'}.get(str(no), str(no))
    if k == 'MOSFET':
        return {'1': 'D', '2': 'S', '3': 'G'}.get(str(no), str(no))
    if k == 'ISO_DRIVER':
        return {
            '1': 'VCC1',
            '2': 'IN+',
            '3': 'IN-',
            '4': 'FLT',
            '5': 'GND1',
            '6': 'VCC2',
            '7': 'OUT',
            '8': 'CLAMP',
            '9': 'DESAT',
            '10': 'VEE2',
            '11': 'GND2',
        }.get(str(no), str(no))
    if k == 'HALL_SENSOR':
        return {'1': 'IP+', '2': 'IP-', '3': 'VCC', '4': 'VREF', '5': 'VOUT', '6': 'GND'}.get(str(no), str(no))
    if k in ('DIODE', 'SCHOTTKY', 'ZENER', 'TVS'):
        return {'1': 'A', '2': 'K'}.get(str(no), str(no))
    if k == 'OPTOCOUPLER':
        return {'1': 'A', '2': 'K', '3': 'C', '4': 'E'}.get(str(no), str(no))
    if k in ('RELAY', 'CONTACTOR'):
        return {'1': 'COIL+', '2': 'COIL-', '3': 'NO1', '4': 'NO2'}.get(str(no), str(no))
    return str(no)


def _default_pin_elec(kind, no):
    k = str(kind).upper()
    if k == 'ISO_DRIVER' and str(no) in ('1', '5', '6', '10', '11'):
        return 'power'
    if k == 'HALL_SENSOR' and str(no) in ('3', '6'):
        return 'power'
    return 'passive'


def ingest_auto(target, *, bom_path=None, pdf_path=None, dump_path=None):
    """按输入文件类型自动选择读取路径（支持 AD 与 KiCad 6/7/8/9）。"""
    if dump_path:
        return ingest_native_dump(dump_path)
    p = Path(target)
    s = p.suffix.lower()
    if s == '.json':
        return ingest_plan(p)
    if s in ('.kicad_sch', '.kicad_pro'):
        from kicad_ingest import ingest_kicad_sch

        return ingest_kicad_sch(p)
    if s in ('.schdoc', '.prjpcb'):
        return ingest_schdoc_or_prj(p, bom_path=bom_path)
    if s == '.net':
        head = _decode_text(p).lstrip()[:64]
        if head.startswith('(export'):
            from kicad_ingest import ingest_kicad_net

            return ingest_kicad_net(p)
        return ingest_protel_and_bom(p, bom_path=bom_path, pdf_path=pdf_path)
    if s == '.txt':
        return ingest_native_dump(p)
    raise ValueError(f'无法识别的审图输入文件：{p}')
