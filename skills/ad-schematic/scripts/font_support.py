"""内置中文字体（Source Han Sans SC Regular，SIL OFL 1.1）与逐字符缺字检查。

三个技能目录共用一份字体文件，位于某个技能的 assets/fonts/ 下；本模块从当前技能目录开始，再依次查找
ad-schematic / ad-pcb / psim-simulation 的同名路径。Pillow 与 resvg 路径在渲染含 CJK 字符的文本时优先使用
内置字体，找不到或加载失败再走 canvas.py 原有的系统字体回退链。渲染前按 Pillow 字形掩码与 .notdef 的
差异逐字符检查缺字，缺字写 stderr 并进入渲染结果的 glyph_coverage 字段；SVG 文本由查看器加载字体，不在此检查。
"""

from __future__ import annotations

import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = SKILL_DIR.parent
BUNDLED_RELATIVE = 'assets/fonts/SourceHanSansSC-Regular.otf'
BUNDLED_LICENSE_RELATIVE = 'assets/fonts/LICENSE.txt'
BUNDLED_FAMILY = 'Source Han Sans SC'
BUNDLED_SHA256 = 'f1d8611151880c6c336aabeac4640ef434fa13cbfbf1ffe82d0a71b2a5637256'
BUNDLED_SEARCH_SKILLS = ('ad-schematic', 'ad-pcb', 'psim-simulation')
# 非字符码位，正常字体都不会给它分配字形；拿它的掩码当作 .notdef 基准。
NOTDEF_PROBE = '\U0010ffff'
_WARNED: set[tuple[str, ...]] = set()


def bundled_font_path():
    """返回内置字体文件的 Path；包内和安装目录都没有时返回 None。"""
    for base in (SKILL_DIR, *(SKILLS_DIR / name for name in BUNDLED_SEARCH_SKILLS)):
        path = base / BUNDLED_RELATIVE
        if path.is_file():
            return path
    return None


def bundled_license_path():
    bundled = bundled_font_path()
    if bundled is None:
        return None
    path = bundled.parent / 'LICENSE.txt'
    return path if path.is_file() else None


def _mask_bytes(font, char):
    mask = font.getmask(char)
    return mask.size, bytes(mask)


def glyph_missing(font, char):
    """Pillow 字体对象是否缺少某字符的字形（掩码与 .notdef 完全相同）。"""
    cache = getattr(font, '_adpsim_glyph_cache', None)
    if cache is None:
        cache = {}
        try:
            font._adpsim_glyph_cache = cache
        except (AttributeError, TypeError):
            cache = None
    if cache is not None and char in cache:
        return cache[char]
    try:
        missing = _mask_bytes(font, char) == _mask_bytes(font, NOTDEF_PROBE)
    except (OSError, ValueError, UnicodeError):
        missing = False
    if cache is not None:
        cache[char] = missing
    return missing


def _unique_chars(text):
    seen = set()
    chars = []
    for char in str(text):
        if char.isspace() or ord(char) < 0x20 or ord(char) == 0x7F or char in seen:
            continue
        seen.add(char)
        chars.append(char)
    return chars


def missing_chars(font, text):
    """逐字符检查字体字形，返回缺失字符（去重、按码位排序）。"""
    if not text or not hasattr(font, 'getmask'):
        return []
    return sorted(char for char in _unique_chars(text) if glyph_missing(font, char))


_FILES_FONT_CACHE = {}


def _file_font(path):
    key = str(path)
    if key not in _FILES_FONT_CACHE:
        try:
            from PIL import ImageFont
        except ImportError:
            return None
        try:
            _FILES_FONT_CACHE[key] = ImageFont.truetype(key, 24)
        except OSError:
            _FILES_FONT_CACHE[key] = None
    return _FILES_FONT_CACHE[key]


def missing_chars_in_files(files, text):
    """一组字体文件合起来是否覆盖文本；任一文件有该字形即视为覆盖。"""
    fonts = [font for font in (_file_font(path) for path in files) if font is not None]
    if not fonts:
        return []
    return sorted(char for char in _unique_chars(text) if all(glyph_missing(font, char) for font in fonts))


def missing_glyph_message(missing, where: str = '') -> str:
    shown = ''.join(missing[:30])
    tail = f'…（共 {len(missing)} 个）' if len(missing) > 30 else ''
    prefix = f'{where}: ' if where else ''
    return (
        f'{prefix}字体缺少以下字形，这些字符无法渲染: {shown}{tail}；'
        '请检查文本，或安装覆盖这些字符的中文字体；内置 Source Han Sans SC Regular 覆盖 GB2312 全部 6763 个汉字'
    )


def warn_missing_glyphs(missing, where: str = ''):
    """缺字报警：同一组缺字每个进程只在 stderr 报一次，返回消息文本。"""
    if not missing:
        return None
    key = tuple(sorted(missing))
    if key in _WARNED:
        return None
    _WARNED.add(key)
    message = missing_glyph_message(sorted(missing), where)
    print(message, file=sys.stderr)
    return message


def reset_warning_cache():
    """清空「已报警」记录，供测试在同一进程里重复验证缺字报警。"""
    _WARNED.clear()


class GlyphAudit:
    """收集一次渲染里实际用到的字体来源与缺失字形，生成 glyph_coverage 诊断。"""

    def __init__(self, where: str = ''):
        self.where = where
        self.missing = set()
        self.sources = set()

    def note(self, source: str):
        if source:
            self.sources.add(source)

    def _record(self, missing, where: str = ''):
        if missing:
            self.missing.update(missing)
            warn_missing_glyphs(missing, where or self.where)
        return missing

    def check(self, font, text, where: str = ''):
        path = str(getattr(font, 'path', '') or '')
        bundled = bundled_font_path()
        if path:
            try:
                is_bundled = bundled is not None and Path(path).resolve() == bundled.resolve()
            except OSError:
                is_bundled = False
            self.note('bundled' if is_bundled else 'system')
        return self._record(missing_chars(font, text), where)

    def check_files(self, files, text, where: str = ''):
        return self._record(missing_chars_in_files(files, text), where)

    def report(self, where: str = ''):
        bundled = bundled_font_path()
        sources = sorted(self.sources)
        info = {
            'bundled_font': BUNDLED_RELATIVE if bundled is not None else None,
            'font_source': '+'.join(sources) if sources else None,
            'missing_chars': sorted(self.missing),
            'missing_count': len(self.missing),
        }
        if self.missing:
            info['warning'] = missing_glyph_message(sorted(self.missing), where or self.where)
        return info


def merge_reports(reports):
    """合并多页预览的 glyph_coverage；没有报告时返回 None。"""
    reports = [report for report in reports if report]
    if not reports:
        return None
    missing = sorted({char for report in reports for char in report.get('missing_chars', [])})
    sources = sorted({part for report in reports for part in str(report.get('font_source') or '').split('+') if part})
    bundled = next((report.get('bundled_font') for report in reports if report.get('bundled_font')), None)
    info = {
        'bundled_font': bundled,
        'font_source': '+'.join(sources) if sources else None,
        'missing_chars': missing,
        'missing_count': len(missing),
    }
    if missing:
        info['warning'] = missing_glyph_message(missing)
    return info
