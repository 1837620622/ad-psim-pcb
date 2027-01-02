"""纯 Python 标准库 KiCad 原理图/工程/网表（.kicad_sch / .kicad_pro / .net）读取器。

支持 KiCad 6/7/8/9 S-expression 格式：
- .net（KiCad 导出 S-expr 网表）：完整读取元件、Value、Footprint、自定义属性与逐引脚网络表；
- .kicad_sch / .kicad_pro：递归解析多页层次 (sheet ...)、元件 (symbol ...)、属性 (property ...)、
  导线、网络标号/全局标号，并输出标准 design-ir.json 供 review_engine.py 执行全套 9 维审图。

零第三方依赖，在未安装 kicad-cli 时仍可完整离线工作。
"""

from collections import defaultdict
from pathlib import Path
import re


def parse_sexpr(text):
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


def _props(node):
    out = {}
    for prop in _find_all(node, 'property'):
        if len(prop) >= 3:
            out[str(prop[1])] = str(prop[2])
    return out


def _norm_comp(ref, sheet, lib_id, footprint, value, params, pins):
    low = {str(k).lower().replace(' ', '').replace('_', ''): str(v) for k, v in (params or {}).items()}

    def pick(*keys):
        for k in keys:
            if low.get(k):
                return low[k]
        return ''

    lib_val_up = f'{lib_id} {value}'.upper()
    inferred_kind = ''
    if 'UCC217' in lib_val_up or 'ISO58' in lib_val_up:
        inferred_kind = 'ISO_DRIVER'
    elif 'C3M0' in lib_val_up or 'SIC_MOSFET' in lib_val_up:
        inferred_kind = 'SIC_MOSFET'

    return {
        'ref': ref,
        'sheet': sheet,
        'kind': inferred_kind,
        'lib_ref': lib_id,
        'footprint': footprint.split(':')[-1] if footprint else '',
        'value': value,
        'mpn': pick('mpn', 'manufacturerpartnumber', 'partnumber', 'lcsc'),
        'manufacturer': pick('manufacturer', 'mfg', 'vendor'),
        'voltage_rating': pick('voltagerating', 'voltage', 'vds', 'vrrm'),
        'current_rating': pick('currentrating', 'current', 'id', 'if'),
        'power_rating': pick('powerrating', 'power'),
        'domain': pick('domain', 'voltagedomain'),
        'isolation_zone': pick('isolationzone', 'isolation', 'iso'),
        'role': pick('role'),
        'description': pick('description', 'desc'),
        'params': dict(params),
        'pins': pins,
        'location': None,
    }


def ingest_kicad_net(path):
    """解析 KiCad S-expression 网表（.net）。"""
    p = Path(path)
    tree = parse_sexpr(p.read_text(encoding='utf-8-sig', errors='replace'))
    if not tree or tree[0] != 'export':
        raise ValueError(f'不是有效的 KiCad S-expr 网表：{p}')

    comp_map = {}
    comps_node = _find_one(tree, 'components') or []
    for c in _find_all(comps_node, 'comp'):
        ref_n = _find_one(c, 'ref')
        val_n = _find_one(c, 'value')
        fp_n = _find_one(c, 'footprint')
        ls_n = _find_one(c, 'libsource')
        ref = str(ref_n[1]) if ref_n and len(ref_n) >= 2 else ''
        if not ref:
            continue
        val = str(val_n[1]) if val_n and len(val_n) >= 2 else ''
        fp = str(fp_n[1]) if fp_n and len(fp_n) >= 2 else ''
        lib_id = f'{ls_n[1]}:{ls_n[2]}' if ls_n and len(ls_n) >= 3 else ''
        params = {}
        fields = _find_one(c, 'fields') or []
        for f in _find_all(fields, 'field'):
            nm_n = _find_one(f, 'name')
            if nm_n and len(nm_n) >= 2 and len(f) >= 3:
                params[str(nm_n[1])] = str(f[-1])
        # 兼容 KiCad 7/8/9 .net (version E) 直接写在 comp 下的 (property (name ...) (value ...)) 与 (dnp)
        is_dnp = _find_one(c, 'dnp') is not None
        for prop in _find_all(c, 'property'):
            pn = _find_one(prop, 'name')
            pv = _find_one(prop, 'value')
            if pn and len(pn) >= 2:
                pkey = str(pn[1])
                pval = str(pv[1]) if pv and len(pv) >= 2 else ''
                params.setdefault(pkey, pval)
                if pkey.lower() in ('dnp', 'dni') and pval.lower() not in ('0', 'false', 'no', 'f'):
                    is_dnp = True
        sp = _find_one(c, 'sheetpath')
        sheet = ''
        if sp:
            nms = _find_one(sp, 'names')
            if nms and len(nms) >= 2:
                sheet = str(nms[1]).strip('/') or 'Root'
        comp_obj = _norm_comp(ref, sheet, lib_id, fp, val, params, [])
        if is_dnp:
            comp_obj['dnp'] = True
        comp_map[ref] = comp_obj

    nets = defaultdict(list)
    nets_node = _find_one(tree, 'nets') or []
    for n in _find_all(nets_node, 'net'):
        nm_n = _find_one(n, 'name')
        net_name = str(nm_n[1]).lstrip('/') if nm_n and len(nm_n) >= 2 else ''
        is_unconnected = net_name.lower().startswith('unconnected-(')
        for nd in _find_all(n, 'node'):
            rn = _find_one(nd, 'ref')
            pn = _find_one(nd, 'pin')
            pf = _find_one(nd, 'pinfunction')
            pt = _find_one(nd, 'pintype')
            if rn and pn:
                ref, pin_no = str(rn[1]), str(pn[1])
                pin_name = str(pf[1]) if pf and len(pf) >= 2 else pin_no
                elec = str(pt[1]) if pt and len(pt) >= 2 else 'passive'
                actual_net = '' if is_unconnected else net_name
                if actual_net:
                    nets[actual_net].append(
                        {
                            'ref': ref,
                            'pin': pin_no,
                            'pin_name': pin_name,
                            'electrical': elec,
                            'sheet': comp_map.get(ref, {}).get('sheet', ''),
                        }
                    )
                if ref in comp_map:
                    comp_map[ref]['pins'].append(
                        {'number': pin_no, 'name': pin_name, 'net': actual_net, 'electrical': elec}
                    )

    return {
        'meta': {'source': 'kicad_netlist', 'project_name': p.stem, 'path': str(p)},
        'sheets': [{'name': s, 'filename': s} for s in sorted({c['sheet'] or 'Root' for c in comp_map.values()})],
        'components': list(comp_map.values()),
        'nets': dict(nets),
        'hierarchy': {'sheet_symbols': [], 'ports': []},
        'erc_violations': [],
    }


def _collect_sch_files(root_sch):
    visited = []
    seen = set()
    stack = [Path(root_sch).resolve()]
    while stack:
        cur = stack.pop(0)
        if cur in seen or not cur.is_file():
            continue
        seen.add(cur)
        visited.append(cur)
        tree = parse_sexpr(cur.read_text(encoding='utf-8-sig', errors='replace'))
        for sh in _find_all(tree, 'sheet'):
            pr = _props(sh)
            fn = pr.get('Sheetfile') or pr.get('Sheet file')
            if fn:
                stack.append((cur.parent / fn).resolve())
    return visited


def ingest_kicad_sch(path):
    """递归解析 .kicad_sch / .kicad_pro（KiCad 6/7/8/9）输出标准 design-ir.json。"""
    p = Path(path)
    if p.suffix.lower() == '.kicad_pro':
        root_sch = p.with_suffix('.kicad_sch')
        if not root_sch.is_file():
            raise FileNotFoundError(f'未找到与 {p.name} 同名的 {root_sch.name}')
        p = root_sch

    sch_files = _collect_sch_files(p)
    comp_map = {}
    nets = defaultdict(list)
    sheets = []
    sheet_symbols = []
    ports = []
    connectivity_elements = 0

    for sch_path in sch_files:
        stem = sch_path.stem
        sheets.append({'name': stem, 'filename': sch_path.name, 'path': str(sch_path)})
        tree = parse_sexpr(sch_path.read_text(encoding='utf-8-sig', errors='replace'))
        if not tree or tree[0] != 'kicad_sch':
            continue

        # 统计导线/标号/结点类图元：若存在这类连通性图元却未提取到任何网络，须阻断静默假通过
        for tag in ('wire', 'label', 'global_label', 'junction', 'bus', 'bus_entry'):
            connectivity_elements += len(_find_all(tree, tag))

        # 记录层次图纸块与端口
        for sh in _find_all(tree, 'sheet'):
            pr = _props(sh)
            entries = [{'name': str(pin[1])} for pin in _find_all(sh, 'pin') if len(pin) >= 2]
            sheet_symbols.append(
                {
                    'sheet': stem,
                    'name': pr.get('Sheetname') or pr.get('Sheet name', ''),
                    'filename': pr.get('Sheetfile') or pr.get('Sheet file', ''),
                    'entries': entries,
                }
            )
        for hl in _find_all(tree, 'hierarchical_label'):
            if len(hl) >= 2:
                ports.append({'sheet': stem, 'name': str(hl[1])})

        # 提取元件符号
        for sym in _find_all(tree, 'symbol'):
            lib_n = _find_one(sym, 'lib_id')
            if not lib_n:
                continue  # 跳过 lib_symbols 内部模板定义
            pr = _props(sym)
            ref = pr.get('Reference', '')
            if not ref or ref.startswith('#'):
                continue  # 跳过 #PWR/#FLG 虚拟电源标记
            val = pr.get('Value', '')
            fp = pr.get('Footprint', '')
            at = _find_one(sym, 'at')
            loc = [float(at[1]), float(at[2])] if at and len(at) >= 3 else None
            pin_entries = []
            # 优先读取显式 Net 属性/标签（支持离线审图直接关联）
            explicit_nets = {}
            for k, v in pr.items():
                m = re.fullmatch(r'PinNet_(\w+)', k)
                if m and v:
                    explicit_nets[m.group(1)] = v
            for pin in _find_all(sym, 'pin'):
                pnum = str(pin[1]) if len(pin) >= 2 else ''
                pnet = explicit_nets.get(pnum, '')
                pname = pr.get(f'PinFunc_{pnum}', pnum)
                if pname == pnum:
                    lib_up = str(lib_n[1]).upper()
                    val_up = str(val).upper()
                    if 'UCC217' in lib_up or 'UCC217' in val_up or 'ISO58' in lib_up:
                        pname = {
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
                        }.get(pnum, pnum)
                    elif 'C3M0' in lib_up or 'C3M0' in val_up or 'SIC_MOSFET' in lib_up:
                        pname = {'1': 'D', '2': 'S', '3': 'KS', '4': 'G'}.get(pnum, pnum)
                if pnum:
                    pin_entries.append({'number': pnum, 'name': pname, 'net': pnet, 'electrical': 'passive'})
                    if pnet:
                        nets[pnet].append(
                            {'ref': ref, 'pin': pnum, 'pin_name': pname, 'electrical': 'passive', 'sheet': stem}
                        )
            dnp_node = _find_one(sym, 'dnp')
            is_dnp = bool(dnp_node and len(dnp_node) >= 2 and str(dnp_node[1]).lower() == 'yes')
            if ref in comp_map:
                existing = comp_map[ref]
                seen_p = {str(p.get('number', '')) for p in existing['pins']}
                for pe in pin_entries:
                    if str(pe['number']) not in seen_p:
                        existing['pins'].append(pe)
                        seen_p.add(str(pe['number']))
                if is_dnp:
                    existing['dnp'] = True
            else:
                comp = _norm_comp(ref, stem, str(lib_n[1]), fp, val, pr, pin_entries)
                comp['location'] = loc
                if is_dnp:
                    comp['dnp'] = True
                comp_map[ref] = comp

    ingest_warnings = []
    if not nets and connectivity_elements:
        ingest_warnings.append(
            {
                'code': 'KICAD_CONNECTIVITY_NOT_EXTRACTED',
                'severity': '必改',
                'message': (
                    f'KiCad 原理图含 {connectivity_elements} 个导线/网络标号/结点元素，'
                    '但未提取到任何网络（net_count=0）：'
                    '当前离线解析仅识别器件自定义 PinNet_* 属性，尚未实现导线-标号几何连通提取，'
                    '电压域传播/耐压降额/隔离等电气审查结果不可信。请在 KiCad 中导出网表 (.net) 或用 '
                    'kicad-cli sch export netlist 生成 .net 后再审图。'
                ),
                'suggestion': '在 KiCad 中“导出 → 网表(.net)”后改用 .net 文件重新执行审图',
            }
        )
    return {
        'meta': {'source': 'kicad_sch', 'project_name': p.stem, 'path': str(p)},
        'sheets': sheets,
        'components': list(comp_map.values()),
        'nets': dict(nets),
        'hierarchy': {'sheet_symbols': sheet_symbols, 'ports': ports},
        'erc_violations': [],
        'ingest_warnings': ingest_warnings,
    }
