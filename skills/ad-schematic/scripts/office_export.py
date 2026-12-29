"""纯标准库 Office 文件读写：多工作表 XLSX 写出与解析、带警示横幅与表格的 DOCX 写出。

三项技能各带一份相同的副本。只依赖 Python 3.10+ 标准库，固定 ZIP 时间戳确保可重复生成。
"""

import math
from html import escape
import re
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

ZIP_DATE = (1980, 1, 1, 0, 0, 0)
CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]')
XL_NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL_NS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PKG_NS = 'http://schemas.openxmlformats.org/package/2006/relationships'
W_NS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

# 样式索引（对应 STYLES 中的 cellXfs）：
# 0=常规，1=表头，2=必改(浅红)，3=建议(浅黄)，4=提示(浅蓝)，5=通过(浅绿)
STYLE_MAP = {
    'default': 0,
    'header': 1,
    'must_fix': 2,
    '必改': 2,
    'error': 2,
    'suggest': 3,
    '建议': 3,
    'warning': 3,
    'info': 4,
    '提示': 4,
    'ok': 5,
    'pass': 5,
    '通过': 5,
}

XLSX_STYLES = (
    f'{XML_HEAD}<styleSheet xmlns="{XL_NS}">'
    '<fonts count="6">'
    '<font><sz val="10"/><name val="Microsoft YaHei"/></font>'
    '<font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font>'
    '<font><sz val="10"/><color rgb="FF9C0006"/><name val="Microsoft YaHei"/></font>'
    '<font><sz val="10"/><color rgb="FF7F6000"/><name val="Microsoft YaHei"/></font>'
    '<font><sz val="10"/><color rgb="FF1F4E78"/><name val="Microsoft YaHei"/></font>'
    '<font><sz val="10"/><color rgb="FF274E13"/><name val="Microsoft YaHei"/></font>'
    '</fonts>'
    '<fills count="7">'
    '<fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill>'
    '<fill><patternFill patternType="solid"><fgColor rgb="FF1F4E78"/></patternFill></fill>'
    '<fill><patternFill patternType="solid"><fgColor rgb="FFFFC7CE"/></patternFill></fill>'
    '<fill><patternFill patternType="solid"><fgColor rgb="FFFFEB9C"/></patternFill></fill>'
    '<fill><patternFill patternType="solid"><fgColor rgb="FFD9E1F2"/></patternFill></fill>'
    '<fill><patternFill patternType="solid"><fgColor rgb="FFE2EFDA"/></patternFill></fill>'
    '</fills>'
    '<borders count="2">'
    '<border><left/><right/><top/><bottom/><diagonal/></border>'
    '<border>'
    '<left style="thin"><color rgb="FFBFBFBF"/></left>'
    '<right style="thin"><color rgb="FFBFBFBF"/></right>'
    '<top style="thin"><color rgb="FFBFBFBF"/></top>'
    '<bottom style="thin"><color rgb="FFBFBFBF"/></bottom>'
    '<diagonal/>'
    '</border>'
    '</borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="6">'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1">'
    '<alignment vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" '
    'applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="2" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" '
    'applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="3" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" '
    'applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="4" fillId="5" borderId="1" xfId="0" applyFont="1" applyFill="1" '
    'applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="5" fillId="6" borderId="1" xfId="0" applyFont="1" applyFill="1" '
    'applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
    '</cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    '</styleSheet>'
)


def _clean_text(value):
    text = '' if value is None else str(value)
    return CONTROL.sub('', text)[:32767]


def _col_letter(index):
    name = ''
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def _col_index(ref):
    number = 0
    for ch in ref:
        if not ch.isalpha():
            break
        number = number * 26 + ord(ch.upper()) - 64
    return max(0, number - 1)


def _sheet_title(title, used):
    cleaned = _clean_text(title)
    base = re.sub(r'[\[\]:*?/\\]', '_', cleaned).strip("'") or 'Sheet'
    if base.casefold() == 'history':
        base += '_'
    candidate = base[:31].strip("'") or 'Sheet'
    idx = 2
    while candidate.casefold() in used:
        suffix = f' ({idx})'
        candidate = (base[: 31 - len(suffix)].strip("'") or 'Sheet') + suffix
        idx += 1
    used.add(candidate.casefold())
    return candidate


def _display_width(value):
    text = _clean_text(value)
    if not text:
        return 8.0
    width = 0.0
    for line in text.splitlines() or [text]:
        w = sum(1.9 if ord(ch) > 127 else 1.05 for ch in line)
        width = max(width, w)
    return min(58.0, max(10.0, width + 3.0))


def _cell_xml(ref, value, style_id=0):
    if value is None or value == '':
        return f'<c r="{ref}" s="{style_id}"/>'
    if isinstance(value, bool):
        text = 'TRUE' if value else 'FALSE'
        return f'<c r="{ref}" s="{style_id}" t="inlineStr"><is><t>{text}</t></is></c>'
    if isinstance(value, (int, float)) and math.isfinite(value):
        return f'<c r="{ref}" s="{style_id}"><v>{value}</v></c>'
    text = escape(_clean_text(value), quote=False).replace('\r', '&#13;')
    return f'<c r="{ref}" s="{style_id}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def _zip_write(archive, name, content):
    info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    archive.writestr(info, content.encode('utf-8'))


def write_xlsx(path, sheets):
    """写出规范多 Sheet XLSX。

    sheets 每项：
    - title: 工作表名
    - headers: 表头列表
    - rows: 二维数据列表
    - col_widths: 可选列宽列表
    - row_styles: 可选每行样式名（'必改'/'建议'/'提示'/'通过'/'default'）
    - freeze_header: 默认 True
    """
    sheets = list(sheets or [])
    if not sheets:
        raise ValueError('XLSX 至少需要包含一个工作表')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    used_names = set()
    titles = [_sheet_title(s.get('title', f'Sheet{i}'), used_names) for i, s in enumerate(sheets, 1)]
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for i, spec in enumerate(sheets, 1):
            headers = list(spec.get('headers') or [])
            rows = list(spec.get('rows') or [])
            col_count = max([len(headers)] + [len(r) for r in rows] + [1])
            widths = spec.get('col_widths')
            if not widths:
                widths = []
                for col in range(col_count):
                    samples = [headers[col]] if col < len(headers) else []
                    for row in rows[:200]:
                        if col < len(row):
                            samples.append(row[col])
                    widths.append(max((_display_width(v) for v in samples), default=12.0))
            cols_xml = ''.join(
                f'<col min="{c + 1}" max="{c + 1}" width="{widths[c]:.1f}" customWidth="1"/>'
                for c in range(len(widths))
            )
            freeze = ''
            if headers and spec.get('freeze_header', True):
                freeze = (
                    '<sheetViews><sheetView workbookViewId="0">'
                    '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                    '</sheetView></sheetViews>'
                )
            body = []
            row_num = 1
            if headers:
                cells = ''.join(_cell_xml(f'{_col_letter(c)}{row_num}', h, 1) for c, h in enumerate(headers))
                body.append(f'<row r="{row_num}" ht="24" customHeight="1">{cells}</row>')
                row_num += 1
            row_styles = spec.get('row_styles') or []
            for idx, row in enumerate(rows):
                style_name = row_styles[idx] if idx < len(row_styles) else 'default'
                style_id = STYLE_MAP.get(str(style_name), 0)
                cells = ''.join(_cell_xml(f'{_col_letter(c)}{row_num}', v, style_id) for c, v in enumerate(row))
                body.append(f'<row r="{row_num}">{cells}</row>')
                row_num += 1
            auto_filter = ''
            if headers and rows:
                last_col = _col_letter(len(headers) - 1)
                auto_filter = f'<autoFilter ref="A1:{last_col}{row_num - 1}"/>'
            xml = (
                f'{XML_HEAD}<worksheet xmlns="{XL_NS}">{freeze}'
                f'<cols>{cols_xml}</cols>'
                f'<sheetData>{"".join(body)}</sheetData>'
                f'{auto_filter}'
                '</worksheet>'
            )
            _zip_write(archive, f'xl/worksheets/sheet{i}.xml', xml)

        n = len(titles)
        sheet_tags = ''.join(
            f'<sheet name="{escape(t)}" sheetId="{i}" r:id="rId{i}"/>' for i, t in enumerate(titles, 1)
        )
        _zip_write(
            archive,
            'xl/workbook.xml',
            f'{XML_HEAD}<workbook xmlns="{XL_NS}" xmlns:r="{REL_NS}"><sheets>{sheet_tags}</sheets></workbook>',
        )
        links = ''.join(
            f'<Relationship Id="rId{i}" Type="{REL_NS}/worksheet" Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, n + 1)
        )
        _zip_write(
            archive,
            'xl/_rels/workbook.xml.rels',
            f'{XML_HEAD}<Relationships xmlns="{PKG_NS}">{links}'
            f'<Relationship Id="rId{n + 1}" Type="{REL_NS}/styles" Target="styles.xml"/></Relationships>',
        )
        _zip_write(archive, 'xl/styles.xml', XLSX_STYLES)
        _zip_write(
            archive,
            '_rels/.rels',
            f'{XML_HEAD}<Relationships xmlns="{PKG_NS}">'
            f'<Relationship Id="rId1" Type="{REL_NS}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        )
        overrides = ''.join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, n + 1)
        )
        _zip_write(
            archive,
            '[Content_Types].xml',
            f'{XML_HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            f'{overrides}<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        )
    return path


def read_xlsx(path):
    """纯标准库读取 XLSX 文件，返回 {sheet_name: [[cell_str, ...], ...]}。"""
    path = Path(path)
    result = {}
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        shared = []
        if 'xl/sharedStrings.xml' in names:
            ss_root = ET.fromstring(archive.read('xl/sharedStrings.xml'))
            for si in ss_root.findall(f'{{{XL_NS}}}si'):
                # 跳过注音节点 <rPh>，仅提取直接子 <t> 与富文本 <r>/<t>
                chunks = []
                for child in si:
                    if child.tag == f'{{{XL_NS}}}t':
                        chunks.append(child.text or '')
                    elif child.tag == f'{{{XL_NS}}}r':
                        t_el = child.find(f'{{{XL_NS}}}t')
                        if t_el is not None and t_el.text:
                            chunks.append(t_el.text)
                shared.append(''.join(chunks))
        book = ET.fromstring(archive.read('xl/workbook.xml'))
        rels = ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
        targets = {}
        import posixpath

        for rel in rels:
            rid = rel.get('Id')
            target = (rel.get('Target') or '').replace('\\', '/')
            if target.startswith('/'):
                targets[rid] = posixpath.normpath(target.lstrip('/'))
            else:
                targets[rid] = posixpath.normpath(posixpath.join('xl', target))
        sheets_node = book.find(f'{{{XL_NS}}}sheets')
        if sheets_node is None:
            return result
        for sheet_el in sheets_node.findall(f'{{{XL_NS}}}sheet'):
            title = sheet_el.get('name', 'Sheet')
            rid = sheet_el.get(f'{{{REL_NS}}}id')
            xml_path = targets.get(rid, '')
            if xml_path not in names:
                continue
            ws_root = ET.fromstring(archive.read(xml_path))
            data_node = ws_root.find(f'{{{XL_NS}}}sheetData')
            rows = []
            if data_node is not None:
                for row_el in data_node.findall(f'{{{XL_NS}}}row'):
                    row_vals = []
                    prev_col = -1
                    for cell in row_el.findall(f'{{{XL_NS}}}c'):
                        cell_ref = cell.get('r')
                        col = _col_index(cell_ref) if cell_ref else prev_col + 1
                        prev_col = col
                        while len(row_vals) <= col:
                            row_vals.append('')
                        ctype = cell.get('t', 'n')
                        if ctype == 's':
                            v_el = cell.find(f'{{{XL_NS}}}v')
                            idx = int(v_el.text) if v_el is not None and v_el.text is not None else -1
                            row_vals[col] = shared[idx] if 0 <= idx < len(shared) else ''
                        elif ctype == 'inlineStr':
                            row_vals[col] = ''.join(t.text or '' for t in cell.iter(f'{{{XL_NS}}}t'))
                        elif ctype == 'b':
                            v_el = cell.find(f'{{{XL_NS}}}v')
                            row_vals[col] = 'TRUE' if v_el is not None and v_el.text == '1' else 'FALSE'
                        else:
                            v_el = cell.find(f'{{{XL_NS}}}v')
                            row_vals[col] = v_el.text if v_el is not None and v_el.text is not None else ''
                    while row_vals and row_vals[-1] == '':
                        row_vals.pop()
                    rows.append(row_vals)
            result[title] = rows
    return result


# ---------------------------------------------------------------- DOCX 写出 ----


def _w_run(text, bold=False, color='222222', size_half_pt=20):
    t = escape(_clean_text(text))
    b = '<w:b/>' if bold else ''
    return (
        f'<w:r><w:rPr><w:rFonts w:ascii="Microsoft YaHei" w:hAnsi="Microsoft YaHei" '
        f'w:eastAsia="Microsoft YaHei"/>{b}<w:color w:val="{color}"/>'
        f'<w:sz w:val="{size_half_pt}"/><w:szCs w:val="{size_half_pt}"/></w:rPr>'
        f'<w:t xml:space="preserve">{t}</w:t></w:r>'
    )


def _w_para(
    text, *, bold=False, color='222222', size_half_pt=20, space_after=100, space_before=0, fill=None, border=None
):
    shd = f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>' if fill else ''
    p_bdr = ''
    if border:
        p_bdr = (
            f'<w:pBdr><w:left w:val="single" w:sz="18" w:space="8" w:color="{border}"/>'
            f'<w:top w:val="single" w:sz="4" w:space="4" w:color="{border}"/>'
            f'<w:bottom w:val="single" w:sz="4" w:space="4" w:color="{border}"/>'
            f'<w:right w:val="single" w:sz="4" w:space="8" w:color="{border}"/></w:pBdr>'
        )
    parts = _clean_text(text).splitlines() or ['']
    runs = '<w:r><w:br/></w:r>'.join(_w_run(line, bold=bold, color=color, size_half_pt=size_half_pt) for line in parts)
    return f'<w:p><w:pPr>{p_bdr}{shd}<w:spacing w:before="{space_before}" w:after="{space_after}"/></w:pPr>{runs}</w:p>'


def _w_table(headers, rows, row_styles=None):
    if not headers and not rows:
        return ''
    tbl_pr = (
        '<w:tblPr><w:tblW w:w="5000" w:type="pct"/>'
        '<w:tblBorders>'
        '<w:top w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="D9D9D9"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="D9D9D9"/>'
        '</w:tblBorders></w:tblPr>'
    )
    out = [f'<w:tbl>{tbl_pr}']
    if headers:
        cells = ''.join(
            '<w:tc><w:tcPr><w:shd w:val="clear" w:color="auto" w:fill="1F4E78"/>'
            '<w:tcMar><w:top w:w="60" w:type="dxa"/><w:bottom w:w="60" w:type="dxa"/>'
            '<w:left w:w="80" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tcMar></w:tcPr>'
            f'<w:p><w:pPr><w:spacing w:after="0"/></w:pPr>{_w_run(h, bold=True, color="FFFFFF", size_half_pt=17)}</w:p>'
            '</w:tc>'
            for h in headers
        )
        out.append(f'<w:tr><w:trPr><w:tblHeader/></w:trPr>{cells}</w:tr>')
    palette = {
        '必改': ('FFF0F0', '9C0006'),
        'must_fix': ('FFF0F0', '9C0006'),
        'error': ('FFF0F0', '9C0006'),
        '建议': ('FFF9E6', '7F6000'),
        'suggest': ('FFF9E6', '7F6000'),
        'warning': ('FFF9E6', '7F6000'),
        '提示': ('EEF4FB', '1F4E78'),
        'info': ('EEF4FB', '1F4E78'),
        '通过': ('EDF7E8', '274E13'),
        'pass': ('EDF7E8', '274E13'),
        'ok': ('EDF7E8', '274E13'),
    }
    row_styles = row_styles or []
    for idx, row in enumerate(rows):
        style_key = str(row_styles[idx]) if idx < len(row_styles) else ''
        bg, fg = palette.get(style_key, ('FFFFFF', '222222'))
        cells = ''.join(
            f'<w:tc><w:tcPr><w:shd w:val="clear" w:color="auto" w:fill="{bg}"/>'
            '<w:tcMar><w:top w:w="50" w:type="dxa"/><w:bottom w:w="50" w:type="dxa"/>'
            '<w:left w:w="80" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tcMar></w:tcPr>'
            f'<w:p><w:pPr><w:spacing w:after="0"/></w:pPr>{_w_run(v, color=fg, size_half_pt=16)}</w:p>'
            '</w:tc>'
            for v in row
        )
        out.append(f'<w:tr>{cells}</w:tr>')
    out.append('</w:tbl>')
    return ''.join(out)


def write_docx(path, title, subtitle='', banners=(), sections=()):
    """写出规范 DOCX 文档（横向 A4 纸张，适合多列工程审查表格）。

    banners: [{'level': 'danger'|'warning'|'info', 'title': '...', 'text': '...'}]
    sections: [{'heading': '...', 'paragraphs': [...], 'tables': [{'headers': [...], 'rows': [...]}]}]
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = [_w_para(title, bold=True, color='1F4E78', size_half_pt=36, space_after=80)]
    if subtitle:
        body.append(_w_para(subtitle, color='595959', size_half_pt=20, space_after=140))
    banner_colors = {
        'danger': ('FFF2F0', 'CF1322'),
        'warning': ('FFFBE6', 'D48806'),
        'info': ('F0F5FF', '1D39C4'),
    }
    for banner in banners or ():
        fill, border = banner_colors.get(banner.get('level', 'warning'), ('FFFBE6', 'D48806'))
        text = f'{banner.get("title", "")}\n{banner.get("text", "")}'.strip()
        body.append(
            _w_para(text, color='222222', size_half_pt=18, space_before=60, space_after=120, fill=fill, border=border)
        )
    for section in sections or ():
        if section.get('heading'):
            body.append(
                _w_para(
                    section['heading'], bold=True, color='1F4E78', size_half_pt=26, space_before=180, space_after=80
                )
            )
        for para in section.get('paragraphs') or ():
            body.append(_w_para(para, color='222222', size_half_pt=19, space_after=80))
        for table in section.get('tables') or ():
            if table.get('caption'):
                body.append(
                    _w_para(
                        table['caption'], bold=True, color='404040', size_half_pt=18, space_before=60, space_after=40
                    )
                )
            body.append(_w_table(table.get('headers') or [], table.get('rows') or [], table.get('row_styles')))
            body.append(_w_para('', space_after=80))
    # 横向 A4（16838 x 11906 twips），页边距 720 twips（约 1.27 cm）
    sect = (
        '<w:sectPr><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/>'
        '<w:pgMar w:top="720" w:right="720" w:bottom="720" w:left="720" '
        'w:header="360" w:footer="360" w:gutter="0"/></w:sectPr>'
    )
    document = f'{XML_HEAD}<w:document xmlns:w="{W_NS}"><w:body>{"".join(body)}{sect}</w:body></w:document>'
    styles = (
        f'{XML_HEAD}<w:styles xmlns:w="{W_NS}">'
        '<w:docDefaults><w:rPrDefault><w:rPr>'
        '<w:rFonts w:ascii="Microsoft YaHei" w:hAnsi="Microsoft YaHei" w:eastAsia="Microsoft YaHei"/>'
        '<w:sz w:val="20"/><w:szCs w:val="20"/>'
        '</w:rPr></w:rPrDefault></w:docDefaults>'
        '</w:styles>'
    )
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        _zip_write(
            archive,
            '[Content_Types].xml',
            f'{XML_HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>',
        )
        _zip_write(
            archive,
            '_rels/.rels',
            f'{XML_HEAD}<Relationships xmlns="{PKG_NS}">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>',
        )
        _zip_write(
            archive,
            'word/_rels/document.xml.rels',
            f'{XML_HEAD}<Relationships xmlns="{PKG_NS}">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/></Relationships>',
        )
        _zip_write(archive, 'word/document.xml', document)
        _zip_write(archive, 'word/styles.xml', styles)
    return path
