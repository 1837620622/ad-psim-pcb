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

    def find(self, x):
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        self.parent[self.find(a)] = self.find(b)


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
    for col, raw in enumerate(headers):
        norm = re.sub(r'[\s_\-/()（）]+', '', str(raw or '').lower())
        for field, aliases in BOM_ALIASES.items():
            if field in mapping:
                continue
            for alias in aliases:
                anorm = re.sub(r'[\s_\-/()（）]+', '', alias.lower())
                if norm == anorm or anorm in norm:
                    mapping[field] = col
                    break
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
                        nets[net_name].append({'ref': ref, 'pin': pin_no, 'pin_name': '', 'electrical': 'passive'})
                        if ref in components:
                            components[ref]['pins'].append(
                                {'number': pin_no, 'name': '', 'net': net_name, 'electrical': 'passive'}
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


def _enrich_component(comp):
    std = _norm_comp_params(comp.get('params'))
    for k, v in std.items():
        if v and not comp.get(k):
            comp[k] = v
    return comp


def ingest_native_dump(dump_path):
    """解析 ExportProject.pas 导出的 UTF-16 结构化文本为 DesignIR。"""
    text = _decode_text(dump_path)
    meta = {'source': 'ad_native_export', 'dump_path': str(dump_path)}
    sheets = []
    comp_map = {}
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
            key = (fname, ref)
            comp_map[key] = {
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
            nets[net_name].append(
                {'ref': ref, 'pin': pin_no, 'pin_name': pin_name, 'electrical': elec_name, 'sheet': Path(fname).stem}
            )
            key = (fname, ref)
            if key in comp_map:
                comp_map[key]['pins'].append(
                    {'number': pin_no, 'name': pin_name, 'net': net_name, 'electrical': elec_name}
                )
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


def _extract_schdoc_file(path):
    """二进制完整解析单个 .SchDoc：保留所有带库图形、多部件、封装 RECORD=45 与参数 RECORD=41。"""
    records = read_schdoc(path)
    sheet_name = Path(path).stem
    part_records = {}
    children = defaultdict(list)
    sheet_symbols = {}
    ports = []
    wires = []
    labels = []
    power_ports = []
    junctions = []

    for idx, rec in enumerate(records):
        kind = rec.get('RECORD')
        if kind == '1':
            part_records[idx] = rec
        elif kind == '15':
            sheet_symbols[idx] = {'record': rec, 'sheet': sheet_name, 'name': '', 'filename': '', 'entries': []}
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
            cidx, crec = stack.pop(0)
            if cidx in seen:
                continue
            seen.add(cidx)
            out.append(crec)
            stack.extend(children.get(cidx, []))
        return out

    # 合并同位号多部件器件
    comp_by_ref = {}
    pin_hot_map = defaultdict(list)
    for idx, rec in part_records.items():
        desc = all_descendants(idx)
        des_rec = next((r for r in desc if r.get('RECORD') == '34'), None)
        ref = (des_rec or {}).get('TEXT') or f'#{idx}'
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
        if ref not in comp_by_ref:
            comp_by_ref[ref] = {
                'ref': ref,
                'sheet': sheet_name,
                'lib_ref': rec.get('LIBREFERENCE', ''),
                'footprint': footprint or params.get('Footprint', ''),
                'source_library': rec.get('SOURCELIBRARYNAME', ''),
                'description': rec.get('COMPONENTDESCRIPTION', ''),
                'value': value or rec.get('LIBREFERENCE', ''),
                'params': params,
                'pins': [],
                'location': [round(float(rec.get('LOCATION.X', 0))), round(float(rec.get('LOCATION.Y', 0)))],
            }
        else:
            comp_by_ref[ref]['params'].update(params)
            if footprint and not comp_by_ref[ref]['footprint']:
                comp_by_ref[ref]['footprint'] = footprint
        for r in desc:
            if r.get('RECORD') == '2':
                hot = tuple(round(v) for v in pin_end(r))
                elec = ELECTRICAL_NAMES.get(int(float(r.get('ELECTRICAL', 4))), 'passive')
                pin_info = {
                    'number': r.get('DESIGNATOR', ''),
                    'name': r.get('NAME', ''),
                    'electrical': elec,
                    'hot': hot,
                    'sheet': sheet_name,
                    'ref': ref,
                    'net': '',
                }
                comp_by_ref[ref]['pins'].append(pin_info)
                pin_hot_map[hot].append(pin_info)

    # 解析层次图纸块与端口
    for idx, sym in sheet_symbols.items():
        for _, crec in children.get(idx, []):
            if crec.get('RECORD') == '32':
                sym['name'] = crec.get('TEXT', '')
            elif crec.get('RECORD') == '33':
                sym['filename'] = crec.get('TEXT', '')
            elif crec.get('RECORD') == '16':
                sym['entries'].append(
                    {
                        'name': crec.get('NAME', ''),
                        'side': int(float(crec.get('SIDE', 0))),
                        'distance': float(crec.get('DISTANCEFROMTOP', 0)) * 10.0
                        + float(crec.get('DISTANCEFROMTOP_FRAC1', 0)) / 10000.0,
                        'io_type': int(float(crec.get('IOTYPE', 3))),
                    }
                )
        sym.pop('record', None)

    for rec in records[2:]:
        kind = rec.get('RECORD')
        if kind == '27':
            cnt = int(float(rec.get('LOCATIONCOUNT', 0)))
            pts = [(round(float(rec[f'X{i}'])), round(float(rec[f'Y{i}']))) for i in range(1, cnt + 1)]
            wires.extend((a, b) for a, b in zip(pts, pts[1:]) if a != b)
        elif kind == '25':
            labels.append({'name': rec.get('TEXT', ''), 'at': tuple(round(v) for v in point(rec))})
        elif kind == '17':
            power_ports.append({'name': rec.get('TEXT', ''), 'at': tuple(round(v) for v in point(rec))})
        elif kind == '18':
            px, py = point(rec)
            w = float(rec.get('WIDTH', 60))
            ports.append(
                {
                    'sheet': sheet_name,
                    'name': rec.get('NAME', ''),
                    'at': (round(px), round(py)),
                    'end': (round(px + w), round(py)),
                    'io_type': int(float(rec.get('IOTYPE', 3))),
                }
            )
        elif kind == '29':
            junctions.append(tuple(round(v) for v in point(rec)))

    # 单页电气连接重构（端点 + 热端在线段中段 + 同名标号 + 电源端口 + Port）
    def on_seg(p, seg):
        (x1, y1), (x2, y2) = seg
        px, py = p
        if x1 == x2 == px:
            return min(y1, y2) <= py <= max(y1, y2)
        if y1 == y2 == py:
            return min(x1, x2) <= px <= max(x1, x2)
        return False

    uf = _UnionFind()
    for i, seg in enumerate(wires):
        uf.find(('w', i))
        for p in seg:
            for j, other in enumerate(wires):
                if on_seg(p, other):
                    uf.union(('w', i), ('w', j))
    for p in junctions:
        hits = [i for i, seg in enumerate(wires) if on_seg(p, seg)]
        for h in hits[1:]:
            uf.union(('w', hits[0]), ('w', h))

    all_pins = [p for c in comp_by_ref.values() for p in c['pins']]
    for k, pin in enumerate(all_pins):
        key = ('p', k)
        uf.find(key)
        for i, seg in enumerate(wires):
            if on_seg(pin['hot'], seg):
                uf.union(key, ('w', i))
        for other in pin_hot_map.get(pin['hot'], []):
            if other is not pin:
                uf.union(key, ('p', all_pins.index(other)))

    named_groups = defaultdict(list)
    for tag, items in (('lbl', labels), ('pwr', power_ports), ('port', ports)):
        for n, item in enumerate(items):
            key = (tag, n)
            uf.find(key)
            named_groups[item['name']].append(key)
            anchors = [item['at']]
            if tag == 'port':
                anchors.append(item['end'])
            for anc in anchors:
                for i, seg in enumerate(wires):
                    if on_seg(anc, seg):
                        uf.union(key, ('w', i))
                for pin in pin_hot_map.get(anc, []):
                    uf.union(key, ('p', all_pins.index(pin)))
    for members in named_groups.values():
        for m in members[1:]:
            uf.union(members[0], m)

    group_name = {}
    for nm, members in sorted(named_groups.items()):
        group_name.setdefault(uf.find(members[0]), nm)

    sheet_nets = defaultdict(list)
    for k, pin in enumerate(all_pins):
        root = uf.find(('p', k))
        net = group_name.get(root)
        if net is None:
            # 没有命名则按页内自动编号
            net = f'NET_{sheet_name}_{root[0]}_{root[1]}'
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

    return {
        'sheet': {'name': sheet_name, 'filename': Path(path).name, 'path': str(path)},
        'components': [_enrich_component(c) for c in comp_by_ref.values()],
        'nets': dict(sheet_nets),
        'sheet_symbols': list(sheet_symbols.values()),
        'ports': ports,
    }


def ingest_schdoc_or_prj(target, bom_path=None):
    """二进制读取单个 .SchDoc 或整个 .PrjPcb（自动发现多页与合并跨页同名端口网络）。"""
    target = Path(target).resolve()
    sch_files = []
    if target.suffix.lower() == '.prjpcb':
        text = _decode_text(target)
        for m in re.finditer(r'(?m)^DocumentPath=([^\r\n]+)', text):
            doc = (target.parent / m.group(1).strip()).resolve()
            if doc.suffix.lower() == '.schdoc' and doc.is_file():
                sch_files.append(doc)
    elif target.suffix.lower() == '.schdoc':
        sch_files = [target]
    else:
        raise ValueError(f'不支持的文件类型：{target}')

    sheets = []
    components = []
    sheet_symbols = []
    all_ports = []
    merged_nets = defaultdict(list)
    for f in sch_files:
        parsed = _extract_schdoc_file(f)
        sheets.append(parsed['sheet'])
        components.extend(parsed['components'])
        sheet_symbols.extend(parsed['sheet_symbols'])
        all_ports.extend(parsed['ports'])
        for net, members in parsed['nets'].items():
            merged_nets[net].extend(members)

    if bom_path:
        bom = parse_bom(bom_path)
        for comp in components:
            if comp['ref'] in bom:
                for k, v in bom[comp['ref']].items():
                    if v and not comp.get(k):
                        comp[k] = v

    return {
        'meta': {'source': 'binary_schdoc', 'target': str(target), 'sheet_count': len(sheets)},
        'sheets': sheets,
        'components': components,
        'nets': dict(merged_nets),
        'hierarchy': {'sheet_symbols': sheet_symbols, 'ports': all_ports},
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
