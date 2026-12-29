"""Altium 原生库解析器：读取 SchLib / IntLib / PcbLib，优先复用用户或厂里的符号与封装。

只依赖 Python 3.10+ 标准库（基于 schdoc.read_compound 与 schdoc.decode_records）。
"""

from pathlib import Path
import struct
import zlib

from schdoc import DIRECTIONS, decode_records, read_compound

_CFB_MAGIC = bytes.fromhex('D0CF11E0A1B11AE1')


def _intlib_stream(data):
    """解出 IntLib 内嵌库流：首字节 0x02 = zlib 压缩的 CFB，0x00 = 未压缩 CFB（也兼容直接 CFB）。"""
    if data[:8] == _CFB_MAGIC:
        return data
    if not data:
        raise ValueError('IntLib 内嵌流为空')
    if data[0] == 0x02:
        return zlib.decompress(data[1:])
    if data[0] == 0x00:
        return data[1:]
    raise ValueError(f'未知的 IntLib 内嵌流标记 0x{data[0]:02X}')


def load_schlib(path):
    """读取 .SchLib（复合文档），返回 {lib_ref_upper: {'name': str, 'records': [dict]}}。"""
    streams = read_compound(path)
    symbols = {}
    for stream_name, data in streams.items():
        if not stream_name.endswith('/Data'):
            continue
        folder = stream_name[: -len('/Data')]
        try:
            records = decode_records(data)
        except (ValueError, struct.error):
            continue
        if not records:
            continue
        header = next((r for r in records if r.get('RECORD') == '1'), None)
        lib_ref = (header or {}).get('LIBREFERENCE', folder)
        symbols[lib_ref.upper()] = {'name': lib_ref, 'source': str(path), 'records': records}
    return symbols


def load_pcblib_footprints(path):
    """读取 .PcbLib 中的封装名称列表（从流目录提取，无需解析二进制焊盘细节）。"""
    streams = read_compound(path)
    names = set()
    for stream_name in streams:
        parts = stream_name.split('/')
        if len(parts) >= 2 and parts[-1] == 'Data' and parts[0] not in ('FileVersionInfo', 'Library', 'SectionKeys'):
            names.add(parts[0])
    return sorted(names)


def load_intlib(path):
    """读取 .IntLib 中的内嵌 SchLib 符号和 PcbLib 封装名列表。"""
    streams = read_compound(path)
    symbols = {}
    footprints = set()
    for stream_name, data in streams.items():
        lower = stream_name.lower()
        if lower.endswith('.schlib'):
            try:
                sub = read_compound(_intlib_stream(data))
                for sname, sdata in sub.items():
                    if not sname.endswith('/Data'):
                        continue
                    folder = sname[: -len('/Data')]
                    records = decode_records(sdata)
                    header = next((r for r in records if r.get('RECORD') == '1'), None)
                    lib_ref = (header or {}).get('LIBREFERENCE', folder)
                    symbols[lib_ref.upper()] = {'name': lib_ref, 'source': str(path), 'records': records}
            except (ValueError, struct.error, zlib.error):
                continue
        elif lower.endswith('.pcblib'):
            try:
                sub = read_compound(_intlib_stream(data))
                for sname in sub:
                    parts = sname.split('/')
                    if (
                        len(parts) >= 2
                        and parts[-1] == 'Data'
                        and parts[0] not in ('FileVersionInfo', 'Library', 'SectionKeys')
                    ):
                        footprints.add(parts[0])
            except (ValueError, struct.error, zlib.error):
                continue
    return symbols, sorted(footprints)


class LibraryResolver:
    """统一管理多个 SchLib / IntLib / PcbLib 路径，优先查找原生库符号与封装。"""

    def __init__(self, library_paths=()):
        self.symbols = {}
        self.footprints = set()
        self.sources = []
        for item in library_paths or ():
            path = Path(item)
            if not path.is_file():
                continue
            self.sources.append(str(path))
            suffix = path.suffix.lower()
            if suffix == '.schlib':
                self.symbols.update(load_schlib(path))
            elif suffix == '.pcblib':
                self.footprints.update(load_pcblib_footprints(path))
            elif suffix == '.intlib':
                syms, fps = load_intlib(path)
                self.symbols.update(syms)
                self.footprints.update(fps)

    def find_symbol(self, lib_ref):
        if not lib_ref:
            return None
        return self.symbols.get(str(lib_ref).upper())

    def has_footprint(self, fp_name):
        if not self.footprints:
            return None
        return str(fp_name) in self.footprints

    def place_from_library(self, sheet, ref, lib_ref, x, y, value=None, part_meta=None, font=1):
        """从原生库实例化符号到 Sheet（平移坐标并保留原始引脚/图形/封装），返回 (owner_idx, pin_hot_map)。"""
        entry = self.find_symbol(lib_ref)
        if not entry:
            return None
        records = entry['records']
        src_part = next((r for r in records if r.get('RECORD') == '1'), None)
        if not src_part:
            return None
        base_x = float(src_part.get('LOCATION.X', 0))
        base_y = float(src_part.get('LOCATION.Y', 0))
        dx, dy = x - base_x, y - base_y
        part_dict = dict(src_part)
        part_dict.pop('RECORD', None)
        part_dict.pop('UNIQUEID', None)
        part_dict['LOCATION.X'] = str(round(x))
        part_dict['LOCATION.Y'] = str(round(y))
        part_dict['SOURCELIBRARYNAME'] = Path(entry['source']).name
        meta = part_meta or {}
        target_part_id = str(meta.get('part_id', src_part.get('CURRENTPARTID', '1')))
        target_mode = str(meta.get('display_mode', src_part.get('DISPLAYMODE', '0')))
        part_dict['CURRENTPARTID'] = target_part_id
        part_dict['DISPLAYMODE'] = target_mode
        idx = sheet.add(1, **part_dict)
        pins = {}
        min_x = max_x = x
        min_y = max_y = y
        lib_params = []
        for rec in records:
            kind = rec.get('RECORD')
            if kind in (None, '1', '31', '34', '44', '45', '46', '47', '48'):
                continue
            owner_part = str(rec.get('OWNERPARTID', '0'))
            owner_mode = str(rec.get('OWNERPARTDISPLAYMODE', '0'))
            if owner_part not in ('0', '-1', target_part_id) or owner_mode != target_mode:
                continue
            if kind == '41':
                if str(rec.get('NAME', '')).lower() not in ('comment', ''):
                    lib_params.append(rec)
                continue
            cloned = dict(rec)
            cloned.pop('RECORD', None)
            cloned['OWNERINDEX'] = str(idx - 1)
            for key in ('LOCATION.X', 'CORNER.X'):
                if key in cloned:
                    vx = round(float(cloned[key]) + dx)
                    cloned[key] = str(vx)
                    min_x, max_x = min(min_x, vx), max(max_x, vx)
            for key in ('LOCATION.Y', 'CORNER.Y'):
                if key in cloned:
                    vy = round(float(cloned[key]) + dy)
                    cloned[key] = str(vy)
                    min_y, max_y = min(min_y, vy), max(max_y, vy)
            if 'LOCATIONCOUNT' in cloned:
                count = int(float(cloned['LOCATIONCOUNT']))
                for i in range(1, count + 1):
                    if f'X{i}' in cloned:
                        cloned[f'X{i}'] = str(round(float(cloned[f'X{i}']) + dx))
                    if f'Y{i}' in cloned:
                        cloned[f'Y{i}'] = str(round(float(cloned[f'Y{i}']) + dy))
            sheet.add(kind, **cloned)
            if kind == '2':
                px = float(cloned.get('LOCATION.X', 0))
                py = float(cloned.get('LOCATION.Y', 0))
                d = int(float(cloned.get('PINCONGLOMERATE', 0))) & 3
                plen = float(cloned.get('PINLENGTH', 0))
                ux, uy = DIRECTIONS[d]
                pins[str(cloned.get('DESIGNATOR', ''))] = (round(px + ux * plen), round(py + uy * plen))
        height = sheet.font_size(font)
        des_pos = meta.get('designator_at') or (round(min_x), round(max_y + 4 + round(1.1 * height)))
        com_pos = meta.get('comment_at') or (round(min_x), round(min_y - 4 - height))
        sheet._part_text(idx, ref, value or lib_ref, des_pos, com_pos, font)
        # 保留库中非 Comment 的参数（若计划元数据已提供同名参数则以后者为准）
        for lp in lib_params:
            lp_name = str(lp.get('NAME', ''))
            if lp_name and lp_name.lower() in {k.lower() for k in meta}:
                continue
            cloned_lp = dict(lp)
            cloned_lp.pop('RECORD', None)
            cloned_lp['OWNERINDEX'] = str(idx - 1)
            sheet.add('41', **cloned_lp)
        # 优先使用计划指定的封装，其次使用库自带 RECORD=45 封装
        fp = meta.get('footprint')
        if not fp:
            lib_fp = next((r.get('MODELNAME') for r in records if r.get('RECORD') == '45' and r.get('MODELNAME')), None)
            fp = lib_fp
        if fp:
            sheet.footprint(idx, fp, meta.get('description', ''), Path(entry['source']).name)
        sheet.bom_params(idx, dict(meta, footprint=fp), font=font)
        sheet.pins[ref] = pins
        return idx, pins
