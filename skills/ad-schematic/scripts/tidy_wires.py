"""整理导线：合并共线重叠的线段，在分支点和引脚热端处分段，只在 T 形分支放连接点。

坐标按 SchDoc 的「整数 + *_FRAC/100000」约定读写（与 schdoc.point 一致），
避免 .5/.75 格坐标的导线被截断后与标号/电源端口脱开；零长度导线会记入 warnings（传入时）而非静默丢弃。
"""

from collections import defaultdict
from copy import deepcopy

# 引脚从热端指向器件本体的方向（按 PINCONGLOMERATE 低两位）。
PIN_SIDE = ('L', 'D', 'R', 'U')
SCALE = 100000


def _coord(record, name):
    """读取坐标（整数部分 + name_FRAC/100000，与 schdoc.point 一致），返回 1/100000 整数刻度。"""
    whole = float(record.get(name, 0) or 0)
    frac = float(record.get(f'{name}_FRAC', 0) or 0)
    return int(round(whole * SCALE)) + int(round(frac))


def _scaled(value):
    return int(round(float(value or 0) * SCALE))


def _coord_fields(prefix, ticks):
    """把整数刻度拆回整数部分和 *_FRAC（朝零截断以对齐 AD 负坐标；FRAC 为 0 时不写，保持整数记录不变）。"""
    whole = int(ticks / SCALE)
    frac = ticks - whole * SCALE
    fields = {prefix: str(whole)}
    if frac:
        fields[f'{prefix}_FRAC'] = str(frac)
    return fields


def _pin_hot_ends(records, port_points=None):
    pins = defaultdict(set)
    sym_map = {
        i: (
            _coord(r, 'LOCATION.X'),
            _coord(r, 'LOCATION.Y'),
            _scaled(r.get('XSIZE', 120)),
            _scaled(r.get('YSIZE', 80)),
        )
        for i, r in enumerate(records)
        if r.get('RECORD') == '15'
    }
    for row in records:
        rk = row.get('RECORD')
        if rk == '2':
            direction = int(row['PINCONGLOMERATE']) & 3
            dx, dy = ((1, 0), (0, 1), (-1, 0), (0, -1))[direction]
            length = _coord(row, 'PINLENGTH')
            hot = (_coord(row, 'LOCATION.X') + dx * length, _coord(row, 'LOCATION.Y') + dy * length)
            pins[hot].add(PIN_SIDE[direction])
        elif rk == '18':
            px, py = _coord(row, 'LOCATION.X'), _coord(row, 'LOCATION.Y')
            w = _coord(row, 'WIDTH') if row.get('WIDTH') not in (None, '') else _scaled(60)
            style = int(float(row.get('STYLE', 0) or 0))
            # STYLE 4–7 为纵向端口：底端向上连出 ('U')、顶端向下连出 ('D')；横向端口为左 'R'、右 'L'。
            if style in (4, 5, 6, 7):
                pins[(px, py)].add('U')
                pins[(px, py + w)].add('D')
                if port_points is not None:
                    port_points.update(((px, py), (px, py + w)))
            else:
                pins[(px, py)].add('R')
                pins[(px + w, py)].add('L')
                if port_points is not None:
                    port_points.update(((px, py), (px + w, py)))
        elif rk == '16' and 'OWNERINDEX' in row:
            oi = int(row['OWNERINDEX']) + 1
            if oi in sym_map:
                ox, oy, ow, oh = sym_map[oi]
                side = int(float(row.get('SIDE', 0)))
                dist = _scaled(
                    float(row.get('DISTANCEFROMTOP', 2)) * 10.0 + float(row.get('DISTANCEFROMTOP_FRAC1', 0)) / 10000.0
                )
                if side == 0:
                    pins[(ox, oy - dist)].add('R')
                elif side == 1:
                    pins[(ox + ow, oy - dist)].add('L')
                elif side == 2:
                    pins[(ox + dist, oy)].add('D')
                else:
                    pins[(ox + dist, oy - oh)].add('U')
    return pins


def _directions(point, segments):
    px, py = point
    found = set()
    for a, b in segments:
        if a[1] == b[1] == py and min(a[0], b[0]) <= px <= max(a[0], b[0]):
            if min(a[0], b[0]) < px:
                found.add('L')
            if max(a[0], b[0]) > px:
                found.add('R')
        elif a[0] == b[0] == px and min(a[1], b[1]) <= py <= max(a[1], b[1]):
            if min(a[1], b[1]) < py:
                found.add('D')
            if max(a[1], b[1]) > py:
                found.add('U')
    return found


def tidy(records, warnings=None):
    """整理导线并返回新记录列表；零长度导线段会被安全删除，并在 warnings 列表（若提供）中逐条报告。"""
    groups = defaultdict(list)
    segments, vertices, diagonal_rows = [], set(), []
    junctions = set()
    port_points = set()
    pins = _pin_hot_ends(records, port_points)
    zero_length = []
    for row in records:
        if row.get('RECORD') == '29':
            junctions.add((_coord(row, 'LOCATION.X'), _coord(row, 'LOCATION.Y')))
        if row.get('RECORD') != '27':
            continue
        points = [(_coord(row, f'X{i}'), _coord(row, f'Y{i}')) for i in range(1, int(row['LOCATIONCOUNT']) + 1)]
        style = (row.get('LINEWIDTH', '1'), row.get('COLOR', '8388608'))
        has_diag = any(a != b and a[0] != b[0] and a[1] != b[1] for a, b in zip(points, points[1:]))
        if has_diag:
            # 含斜线段的导线整条原样保留，不参与正交合并，避免重复输出或崩溃。
            diagonal_rows.append(deepcopy(row))
            continue
        vertices.update(points)
        for a, b in zip(points, points[1:]):
            if a == b:
                zero_length.append(a)
                continue
            segments.append((a, b))
            if a[1] == b[1]:
                groups[('H', a[1], *style)].append(sorted((a[0], b[0])))
            else:
                groups[('V', a[0], *style)].append(sorted((a[1], b[1])))
    if zero_length and warnings is not None:
        for spot in zero_length:
            warnings.append(f'已移除零长度导线段：起点与终点重合 ({spot[0] / SCALE:g}, {spot[1] / SCALE:g})')

    # 按原始端点/现有 Junction/引脚热端判定分支：纯贯穿十字交叉的交叉点不在 vertices 中，绝不误打 Junction；
    # 原始就有端点落在干线上的合法 T/四向支线则保留切分与 Junction。
    branch_points, pin_cuts = set(), set()
    for point in vertices | junctions | set(pins):
        found = _directions(point, segments)
        if point in pins and found:
            # 导线在热端处保持端点，AD 直接按端点连接。
            pin_cuts.add(point)
            found |= pins[point]
        if len(found) >= 3 or (point in port_points and len(found) >= 2):
            branch_points.add(point)

    kept = [i for i, row in enumerate(records) if row.get('RECORD') not in ('27', '29')]
    mapping = {old: new for new, old in enumerate(kept)}
    result = []
    for i in kept:
        row = deepcopy(records[i])
        oi_raw = str(row.get('OWNERINDEX', '')).strip()
        if oi_raw.isdigit():
            owner = int(oi_raw) + 1
            if owner in mapping:
                row['OWNERINDEX'] = str(mapping[owner] - 1)
        result.append(row)

    cut_points = branch_points | pin_cuts
    for (axis, position, width, color), intervals in sorted(groups.items()):
        merged = []
        for start, end in sorted(intervals):
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        for start, end in merged:
            along = {
                (x if axis == 'H' else y)
                for x, y in cut_points
                if (y if axis == 'H' else x) == position and start < (x if axis == 'H' else y) < end
            }
            cuts = sorted({start, end} | along)
            for lo, hi in zip(cuts, cuts[1:]):
                a, b = ((lo, position), (hi, position)) if axis == 'H' else ((position, lo), (position, hi))
                row = {
                    'RECORD': '27',
                    'LINEWIDTH': width,
                    'COLOR': color,
                    'LOCATIONCOUNT': '2',
                }
                row.update(_coord_fields('X1', a[0]))
                row.update(_coord_fields('Y1', a[1]))
                row.update(_coord_fields('X2', b[0]))
                row.update(_coord_fields('Y2', b[1]))
                result.append(row)
    result.extend(diagonal_rows)
    for x, y in sorted(branch_points):
        row = {
            'RECORD': '29',
            'INDEXINSHEET': '-1',
            'OWNERPARTID': '-1',
        }
        row.update(_coord_fields('LOCATION.X', x))
        row.update(_coord_fields('LOCATION.Y', y))
        row['COLOR'] = '8388608'
        result.append(row)
    if result and 'WEIGHT' in result[0]:
        result[0]['WEIGHT'] = str(len(result) - 1)
    return result
