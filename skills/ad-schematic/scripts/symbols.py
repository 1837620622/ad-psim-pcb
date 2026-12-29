"""电力电子专用 AD 原理图符号生成器：全部引脚热端严格落在 10mil 栅格上，图形美观且无压字压线。

当用户原生库（SchLib/IntLib）中未找到匹配符号时，由本模块生成规范图形并写入封装与 BOM 参数。
支持：
- SIC_MOSFET / MOSFET_4P（4 脚：1=D, 2=S 功率源, 3=KS 开尔文源, 4=G，含体二极管）
- MOSFET（3 脚：1=D, 2=S, 3=G，含体二极管）
- DIODE（普通、肖特基、齐纳、TVS）
- TRANSFORMER（多绕组变压器，含磁芯双竖线与实心同名端圆点）
- RELAY / CONTACTOR（线圈 + 常开触点 + 联动虚线）
- FUSE（保险丝）
- MOV / VARISTOR（压敏电阻）
- HALL_SENSOR（隔离霍尔电流传感器）
- ISO_DRIVER（隔离栅极驱动器）
- OPTOCOUPLER（光耦）
"""

from schdoc import DIRECTIONS

POWER_KINDS = {
    'SIC_MOSFET',
    'MOSFET_4P',
    'MOSFET',
    'DIODE',
    'SCHOTTKY',
    'ZENER',
    'TVS',
    'TRANSFORMER',
    'RELAY',
    'CONTACTOR',
    'FUSE',
    'MOV',
    'VARISTOR',
    'HALL_SENSOR',
    'ISO_DRIVER',
    'OPTOCOUPLER',
}


def _add_pin(sheet, owner, number, name, x, y, direction, length=10, electrical=4, show_name=False, show_num=True):
    flags = 32 | (8 if show_name else 0) | (16 if show_num else 0) | direction
    sheet.add(
        2,
        OWNERINDEX=owner - 1,
        OWNERPARTID=1,
        FORMALTYPE=1,
        ELECTRICAL=electrical,
        PINCONGLOMERATE=flags,
        PINLENGTH=length,
        **{
            'LOCATION.X': x,
            'LOCATION.Y': y,
            'NAME': name,
            'DESIGNATOR': str(number),
            'SWAPIDPART': 1,
            'COLOR': 0,
        },
    )
    dx, dy = DIRECTIONS[direction]
    return (x + dx * length, y + dy * length)


def _diode_body(sheet, owner, x, y, vertical=False, subtype='DIODE'):
    """画二极管三角+阴极条（阳极在左/下，阴极在右/上）。"""
    if vertical:
        sheet.polygon([(x - 7, y - 6), (x + 7, y - 6), (x, y + 6)], owner=owner, fill=False, width=1, color=128)
        if subtype == 'SCHOTTKY':
            sheet.polyline(
                [(x - 7, y + 3), (x - 7, y + 6), (x + 7, y + 6), (x + 7, y + 9)], owner=owner, width=1, color=128
            )
        elif subtype in ('ZENER', 'TVS'):
            sheet.polyline(
                [(x - 8, y + 3), (x - 7, y + 6), (x + 7, y + 6), (x + 8, y + 9)], owner=owner, width=1, color=128
            )
        else:
            sheet.line((x - 7, y + 6), (x + 7, y + 6), owner=owner, color=128)
        sheet.line((x, y - 10), (x, y - 6), owner=owner, color=128)
        sheet.line((x, y + 6), (x, y + 10), owner=owner, color=128)
    else:
        sheet.polygon([(x - 6, y - 7), (x - 6, y + 7), (x + 6, y)], owner=owner, fill=False, width=1, color=128)
        if subtype == 'SCHOTTKY':
            sheet.polyline(
                [(x + 3, y - 7), (x + 6, y - 7), (x + 6, y + 7), (x + 9, y + 7)], owner=owner, width=1, color=128
            )
        elif subtype in ('ZENER', 'TVS'):
            sheet.polyline(
                [(x + 3, y - 8), (x + 6, y - 7), (x + 6, y + 7), (x + 9, y + 8)], owner=owner, width=1, color=128
            )
        else:
            sheet.line((x + 6, y - 7), (x + 6, y + 7), owner=owner, color=128)
        sheet.line((x - 10, y), (x - 6, y), owner=owner, color=128)
        sheet.line((x + 6, y), (x + 10, y), owner=owner, color=128)


def add_power_symbol(sheet, part, font=1):
    """按 part['kind'] 在 Sheet 上绘制电力电子器件符号，返回 (owner_index, pin_hot_map)。"""
    kind = str(part['kind']).upper()
    ref = part['ref']
    value = part.get('value', kind)
    x, y = part['at']
    height = sheet.font_size(font)
    idx = sheet._part(ref, kind, x, y, COLOR=128, DESIGNITEMID=kind)
    pins = {}
    des_pos = part.get('designator_at')
    com_pos = part.get('comment_at')

    if kind in ('SIC_MOSFET', 'MOSFET_4P', 'MOSFET'):
        # 专业 N-MOSFET + 体二极管图形：外圆 R=20，栅极 G 与开尔文源 KS 完全分离
        four_pin = kind in ('SIC_MOSFET', 'MOSFET_4P') or part.get('four_pin', False)
        sheet.ellipse(x, y, 20, 20, owner=idx, fill=False, width=1, color=128)
        # 栅极绝缘板（x-10，仅位于 y-6..y+12，绝不连到 KS）
        sheet.line((x - 10, y - 6), (x - 10, y + 12), owner=idx, color=128)
        # 沟道三段（x-6）
        for seg_y in ((y + 7, y + 13), (y - 3, y + 3), (y - 13, y - 7)):
            sheet.line((x - 6, seg_y[0]), (x - 6, seg_y[1]), owner=idx, color=128)
        # 漏极连接（Pin 1: (x, y+20) -> 热端 (x, y+30)）
        sheet.line((x - 6, y + 10), (x, y + 10), owner=idx, color=128)
        sheet.line((x, y + 10), (x, y + 20), owner=idx, color=128)
        # 功率源极连接（Pin 2: (x, y-20) -> 热端 (x, y-30)）
        sheet.line((x - 6, y), (x, y), owner=idx, color=128)
        sheet.line((x, y), (x, y - 20), owner=idx, color=128)
        sheet.line((x - 6, y - 10), (x, y - 10), owner=idx, color=128)
        # 体二极管箭头（源极内部 -> 漏极，位于 x+10）
        sheet.line((x, y - 10), (x + 10, y - 10), owner=idx, color=128)
        sheet.line((x + 10, y - 10), (x + 10, y - 4), owner=idx, color=128)
        sheet.polygon([(x + 6, y - 4), (x + 14, y - 4), (x + 10, y + 4)], owner=idx, fill=False, width=1, color=128)
        sheet.line((x + 6, y + 4), (x + 14, y + 4), owner=idx, color=128)
        sheet.line((x + 10, y + 4), (x + 10, y + 10), owner=idx, color=128)
        sheet.line((x + 10, y + 10), (x, y + 10), owner=idx, color=128)
        # 引脚：D=1(上), S=2(下), G(左上方), KS(左下方，四脚专用，与 G 分离且不重叠)
        pins['1'] = _add_pin(sheet, idx, '1', 'D', x, y + 20, 1, length=10, show_name=False)
        pins['2'] = _add_pin(sheet, idx, '2', 'S', x, y - 20, 3, length=10, show_name=False)
        if four_pin:
            # 栅极引线 (x-20, y+10) -> (x-10, y+10)
            sheet.line((x - 20, y + 10), (x - 10, y + 10), owner=idx, color=128)
            pins['4'] = _add_pin(sheet, idx, '4', 'G', x - 20, y + 10, 2, length=10, show_name=False)
            # 开尔文源引线从内部源节点 (x, y-10) 向左水平引出到 (x-20, y-10)，与栅极板 x-10 绝缘断开
            sheet.line((x, y - 10), (x - 20, y - 10), owner=idx, color=128)
            pins['3'] = _add_pin(sheet, idx, '3', 'KS', x - 20, y - 10, 2, length=10, show_name=False)
        else:
            sheet.line((x - 20, y + 10), (x - 10, y + 10), owner=idx, color=128)
            pins['3'] = _add_pin(sheet, idx, '3', 'G', x - 20, y + 10, 2, length=10, show_name=False)
        des_pos = des_pos or (x + 24, y + 4)
        com_pos = com_pos or (x + 24, y - 4 - height)

    elif kind in ('DIODE', 'SCHOTTKY', 'ZENER', 'TVS'):
        vertical = part.get('vertical', False)
        _diode_body(sheet, idx, x, y, vertical=vertical, subtype=kind)
        if vertical:
            pins['1'] = _add_pin(sheet, idx, '1', 'A', x, y - 10, 3, length=10)
            pins['2'] = _add_pin(sheet, idx, '2', 'K', x, y + 10, 1, length=10)
            des_pos = des_pos or (x + 12, y + 2)
            com_pos = com_pos or (x + 12, y - 2 - height)
        else:
            pins['1'] = _add_pin(sheet, idx, '1', 'A', x - 10, y, 2, length=10)
            pins['2'] = _add_pin(sheet, idx, '2', 'K', x + 10, y, 0, length=10)
            des_pos = des_pos or (x - 10, y + 11 + round(1.1 * height))
            com_pos = com_pos or (x - 10, y + 11)

    elif kind == 'FUSE':
        vertical = part.get('vertical', False)
        if vertical:
            sheet.rect(x - 5, y - 10, x + 5, y + 10, owner=idx, fill=False)
            sheet.line((x, y - 10), (x, y + 10), owner=idx, color=128)
            pins['1'] = _add_pin(sheet, idx, '1', '1', x, y + 10, 1, length=10)
            pins['2'] = _add_pin(sheet, idx, '2', '2', x, y - 10, 3, length=10)
            des_pos = des_pos or (x + 9, y + 2)
            com_pos = com_pos or (x + 9, y - 2 - height)
        else:
            sheet.rect(x - 10, y - 5, x + 10, y + 5, owner=idx, fill=False)
            sheet.line((x - 10, y), (x + 10, y), owner=idx, color=128)
            pins['1'] = _add_pin(sheet, idx, '1', '1', x - 10, y, 2, length=10)
            pins['2'] = _add_pin(sheet, idx, '2', '2', x + 10, y, 0, length=10)
            des_pos = des_pos or (x - 10, y + 9 + round(1.1 * height))
            com_pos = com_pos or (x - 10, y + 9)

    elif kind in ('MOV', 'VARISTOR'):
        vertical = part.get('vertical', False)
        if vertical:
            sheet.rect(x - 5, y - 10, x + 5, y + 10, owner=idx, fill=False)
            sheet.polyline([(x - 8, y - 8), (x + 8, y + 4), (x + 8, y + 10)], owner=idx, color=128)
            pins['1'] = _add_pin(sheet, idx, '1', '1', x, y + 10, 1, length=10)
            pins['2'] = _add_pin(sheet, idx, '2', '2', x, y - 10, 3, length=10)
            des_pos = des_pos or (x + 12, y + 2)
            com_pos = com_pos or (x + 12, y - 2 - height)
        else:
            sheet.rect(x - 10, y - 5, x + 10, y + 5, owner=idx, fill=False)
            sheet.polyline([(x - 8, y - 8), (x + 4, y + 8), (x + 10, y + 8)], owner=idx, color=128)
            pins['1'] = _add_pin(sheet, idx, '1', '1', x - 10, y, 2, length=10)
            pins['2'] = _add_pin(sheet, idx, '2', '2', x + 10, y, 0, length=10)
            des_pos = des_pos or (x - 10, y + 12 + round(1.1 * height))
            com_pos = com_pos or (x - 10, y + 12)

    elif kind == 'TRANSFORMER':
        # 多绕组变压器：原边在左、副边在右，中间双竖线磁芯，每绕组含实心同名端圆点，所有热端 10mil 对齐
        pri_windings = part.get('primary_windings', 1)
        sec_windings = part.get('secondary_windings', 1)
        max_w = max(pri_windings, sec_windings, 1)
        half_h = max(30, max_w * 30)
        sheet.line((x - 3, y - half_h), (x - 3, y + half_h), owner=idx, width=1, color=128)
        sheet.line((x + 3, y - half_h), (x + 3, y + half_h), owner=idx, width=1, color=128)
        pin_no = 1
        for w_idx in range(pri_windings):
            wy = y + half_h - 30 - w_idx * 60
            for k in range(3):
                cy = wy - 10 * k + 10
                sheet.arc(x - 10, cy, 5, -90, 90, owner=idx, color=128)
            sheet.line((x - 20, wy + 20), (x - 10, wy + 20), owner=idx, color=128)
            sheet.line((x - 10, wy + 20), (x - 10, wy + 15), owner=idx, color=128)
            sheet.line((x - 20, wy - 20), (x - 10, wy - 20), owner=idx, color=128)
            sheet.line((x - 10, wy - 20), (x - 10, wy - 15), owner=idx, color=128)
            sheet.ellipse(x - 15, wy + 12, 2, 2, owner=idx, fill=True, color=128, fill_color=128)
            pins[str(pin_no)] = _add_pin(sheet, idx, pin_no, f'P{w_idx + 1}+', x - 20, wy + 20, 2, length=10)
            pin_no += 1
            pins[str(pin_no)] = _add_pin(sheet, idx, pin_no, f'P{w_idx + 1}-', x - 20, wy - 20, 2, length=10)
            pin_no += 1
        for w_idx in range(sec_windings):
            wy = y + half_h - 30 - w_idx * 60
            for k in range(3):
                cy = wy - 10 * k + 10
                sheet.arc(x + 10, cy, 5, 90, 270, owner=idx, color=128)
            sheet.line((x + 10, wy + 20), (x + 20, wy + 20), owner=idx, color=128)
            sheet.line((x + 10, wy + 20), (x + 10, wy + 15), owner=idx, color=128)
            sheet.line((x + 10, wy - 20), (x + 20, wy - 20), owner=idx, color=128)
            sheet.line((x + 10, wy - 20), (x + 10, wy - 15), owner=idx, color=128)
            sheet.ellipse(x + 15, wy + 12, 2, 2, owner=idx, fill=True, color=128, fill_color=128)
            pins[str(pin_no)] = _add_pin(sheet, idx, pin_no, f'S{w_idx + 1}+', x + 20, wy + 20, 0, length=10)
            pin_no += 1
            pins[str(pin_no)] = _add_pin(sheet, idx, pin_no, f'S{w_idx + 1}-', x + 20, wy - 20, 0, length=10)
            pin_no += 1
        des_pos = des_pos or (x - 20, y + half_h + 6)
        com_pos = com_pos or (x - 20, y - half_h - 4 - height)

    elif kind in ('RELAY', 'CONTACTOR'):
        # 左侧线圈（1,2 间距 20），右侧常开触点（3,4 间距 20），中间虚线联动
        sheet.rect(x - 30, y - 20, x + 30, y + 20, owner=idx, fill=True)
        sheet.rect(x - 20, y - 10, x - 8, y + 10, owner=idx, fill=False)
        sheet.line((x - 20, y - 10), (x - 8, y + 10), owner=idx, color=128)
        sheet.polyline([(x - 8, y), (x + 12, y)], owner=idx, color=128, line_style=1)
        sheet.line((x + 12, y - 10), (x + 22, y + 10), owner=idx, color=128)
        pins['1'] = _add_pin(sheet, idx, '1', 'COIL+', x - 30, y + 10, 2, length=10, show_name=False)
        pins['2'] = _add_pin(sheet, idx, '2', 'COIL-', x - 30, y - 10, 2, length=10, show_name=False)
        pins['3'] = _add_pin(sheet, idx, '3', 'NO1', x + 30, y + 10, 0, length=10, show_name=False)
        pins['4'] = _add_pin(sheet, idx, '4', 'NO2', x + 30, y - 10, 0, length=10, show_name=False)
        des_pos = des_pos or (x - 30, y + 24)
        com_pos = com_pos or (x - 30, y - 24 - height)

    elif kind == 'HALL_SENSOR':
        # 宽体隔离霍尔传感器（80x80）：左侧引脚间距 40，右侧引脚间距 20，隔离线居中不压文字
        sheet.rect(x - 40, y - 40, x + 40, y + 40, owner=idx, fill=True)
        sheet.polyline([(x - 6, y - 36), (x - 6, y + 36)], owner=idx, color=128, line_style=1)
        sheet.polyline([(x - 16, y + 10), (x - 10, y + 10), (x - 10, y - 10), (x - 16, y - 10)], owner=idx, color=128)
        pins['1'] = _add_pin(sheet, idx, '1', 'IP+', x - 40, y + 20, 2, length=10, show_name=True)
        pins['2'] = _add_pin(sheet, idx, '2', 'IP-', x - 40, y - 20, 2, length=10, show_name=True)
        pins['3'] = _add_pin(sheet, idx, '3', 'VCC', x + 40, y + 30, 0, length=10, electrical=7, show_name=True)
        pins['4'] = _add_pin(sheet, idx, '4', 'VREF', x + 40, y + 10, 0, length=10, electrical=2, show_name=True)
        pins['5'] = _add_pin(sheet, idx, '5', 'VOUT', x + 40, y - 10, 0, length=10, electrical=2, show_name=True)
        pins['6'] = _add_pin(sheet, idx, '6', 'GND', x + 40, y - 30, 0, length=10, electrical=7, show_name=True)
        des_pos = des_pos or (x - 40, y + 44)
        com_pos = com_pos or (x - 40, y - 44 - height)

    elif kind == 'ISO_DRIVER':
        # 宽体 SiC 隔离栅极驱动器（100x140）：引脚垂直间距统一 20，隔离虚线居中不压引脚名
        sheet.rect(x - 50, y - 70, x + 50, y + 70, owner=idx, fill=True)
        sheet.polyline([(x, y - 66), (x, y + 66)], owner=idx, color=128, line_style=1)
        left_pins = [
            ('1', 'VCC1', 50, 7),
            ('2', 'IN+', 30, 0),
            ('3', 'IN-', 10, 0),
            ('4', 'FLT', -10, 2),
            ('5', 'GND1', -50, 7),
        ]
        right_pins = [
            ('6', 'VCC2', 50, 7),
            ('7', 'OUT', 30, 2),
            ('8', 'CLAMP', 10, 1),
            ('9', 'DESAT', -10, 4),
            ('10', 'VEE2', -30, 7),
            ('11', 'GND2', -50, 7),
        ]
        for num, nm, dy, elec in left_pins:
            pins[num] = _add_pin(sheet, idx, num, nm, x - 50, y + dy, 2, length=10, electrical=elec, show_name=True)
        for num, nm, dy, elec in right_pins:
            pins[num] = _add_pin(sheet, idx, num, nm, x + 50, y + dy, 0, length=10, electrical=elec, show_name=True)
        des_pos = des_pos or (x - 50, y + 74)
        com_pos = com_pos or (x - 50, y - 74 - height)

    elif kind == 'OPTOCOUPLER':
        sheet.rect(x - 20, y - 20, x + 20, y + 20, owner=idx, fill=True)
        sheet.polygon([(x - 14, y + 6), (x - 6, y + 6), (x - 10, y - 4)], owner=idx, fill=False, color=128)
        sheet.line((x - 14, y - 4), (x - 6, y - 4), owner=idx, color=128)
        sheet.polyline([(x, y - 18), (x, y + 18)], owner=idx, color=128, line_style=1)
        sheet.line((x + 8, y - 8), (x + 8, y + 8), owner=idx, color=128)
        sheet.line((x + 8, y + 3), (x + 16, y + 10), owner=idx, color=128)
        sheet.line((x + 8, y - 3), (x + 16, y - 10), owner=idx, color=128)
        pins['1'] = _add_pin(sheet, idx, '1', 'A', x - 20, y + 10, 2, length=10)
        pins['2'] = _add_pin(sheet, idx, '2', 'K', x - 20, y - 10, 2, length=10)
        pins['3'] = _add_pin(sheet, idx, '3', 'C', x + 20, y + 10, 0, length=10)
        pins['4'] = _add_pin(sheet, idx, '4', 'E', x + 20, y - 10, 0, length=10)
        des_pos = des_pos or (x - 20, y + 24)
        com_pos = com_pos or (x - 20, y - 24 - height)

    else:
        raise ValueError(f'未知的电力电子符号类型：{kind}')

    sheet._part_text(idx, ref, value, des_pos, com_pos, font)
    if part.get('footprint'):
        sheet.footprint(idx, part['footprint'], part.get('description', ''), part.get('library', '*'))
    sheet.bom_params(idx, part, font=font)
    sheet.pins[ref] = pins
    return idx, pins
