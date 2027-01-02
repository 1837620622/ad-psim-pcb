"""AD PCB 技能的 MCP 工具定义：对应 native_pcb.py 的各子命令。"""

import json

SCRIPT = 'native_pcb.py'


def _schema(properties, required=()):
    return {'type': 'object', 'properties': properties, 'required': list(required)}


PATH = {'type': 'string', 'description': '文件或目录路径'}


def _opt(arguments, flag, key):
    return [flag, str(arguments[key])] if arguments.get(key) not in (None, '') else []


def _repeat(arguments, flag, key):
    """重复参数：接受列表、JSON 数组文本或单个字符串，避免把字符串逐字符展开。"""
    value = arguments.get(key)
    if isinstance(value, str):
        value = json.loads(value) if value.lstrip().startswith('[') else [value]
    return [v for item in value or [] for v in (flag, str(item))]


TOOLS = [
    {
        'name': 'pcb_env',
        'description': 'Report OS, Python and whether Altium Designer is available for native PcbDoc export.',
        'schema': _schema({}),
        'args': lambda a, m: ['env'],
    },
    {
        'name': 'pcb_calc',
        'description': (
            'Generate PCB IPC-2152 trace width, via current and safety spacing reference reports (JSON/XLSX/DOCX).'
        ),
        'schema': _schema({'output': PATH, 'copper_oz': {'type': 'number'}, 'delta_t': {'type': 'number'}}, ['output']),
        'args': lambda a, m: [
            'calc',
            a['output'],
            *_opt(a, '--copper-oz', 'copper_oz'),
            *_opt(a, '--delta-t', 'delta_t'),
        ],
    },
    {
        'name': 'pcb_rules',
        'description': 'Export 7kW high-voltage Net Class rules JSON and optional KiCad 9+ .kicad_dru.',
        'schema': _schema(
            {'output': PATH, 'copper_oz': {'type': 'number'}, 'kicad_dru': PATH},
            ['output'],
        ),
        'args': lambda a, m: [
            'rules',
            a['output'],
            *_opt(a, '--copper-oz', 'copper_oz'),
            *_opt(a, '--kicad-dru', 'kicad_dru'),
        ],
    },
    {
        'name': 'pcb_review',
        'description': 'Review PCB layout for schematic-PCB consistency, isolation clearances/slots, current-carrying '
        'widths/vias, SiC driver loop distance, part collisions and DFM checks. Outputs JSON/XLSX/DOCX/SVG/PNG.',
        'schema': _schema(
            {
                'target': PATH,
                'folder': PATH,
                'sch_ir': PATH,
                'config': PATH,
                'fab': {
                    'type': 'string',
                    'enum': ['hv-industrial-2oz', 'jlcpcb-4l-2oz', 'jlcpcb-2l', 'pcbway-2oz'],
                },
                'scale': {'type': 'number'},
                'fourk': {'type': 'boolean'},
                'dpi': {'type': 'integer'},
            },
            ['target', 'folder'],
        ),
        'args': lambda a, m: [
            'review',
            a['target'],
            a['folder'],
            *_opt(a, '--sch-ir', 'sch_ir'),
            *_opt(a, '--config', 'config'),
            *_opt(a, '--fab', 'fab'),
            *_opt(a, '--scale', 'scale'),
            *(['--4k'] if a.get('fourk') else []),
            *_opt(a, '--dpi', 'dpi'),
        ],
    },
    {
        'name': 'pcb_render',
        'description': 'Render a portable SVG or PNG preview of a PCB plan/dump with optional highlighted '
        'review findings.',
        'schema': _schema(
            {
                'target': PATH,
                'output': PATH,
                'review_json': PATH,
                'scale': {'type': 'number'},
                'fourk': {'type': 'boolean'},
                'dpi': {'type': 'integer'},
            },
            ['target', 'output'],
        ),
        'args': lambda a, m: [
            'render',
            a['target'],
            a['output'],
            *_opt(a, '--review-json', 'review_json'),
            *_opt(a, '--scale', 'scale'),
            *(['--4k'] if a.get('fourk') else []),
            *_opt(a, '--dpi', 'dpi'),
        ],
    },
    {
        'name': 'pcb_export',
        'description': 'Windows + AD: export native .PcbDoc board outline, parts, tracks and vias to pcb-ir.json.',
        'schema': _schema({'pcbdoc': PATH, 'folder': PATH}, ['pcbdoc', 'folder']),
        'args': lambda a, m: ['export-pcb', a['pcbdoc'], a['folder']],
    },
    {
        'name': 'pcb_deliver',
        'description': 'Build a clean customer PCB delivery folder without process JSON/scripts/logs.',
        'schema': _schema(
            {
                'work': PATH,
                'output': PATH,
                'name': {'type': 'string'},
                'include': {'type': 'array', 'items': {'type': 'string'}},
                'archive': {'type': 'boolean'},
                'clean': {'type': 'boolean'},
                'dry_run': {'type': 'boolean'},
            },
            ['work', 'output'],
        ),
        'args': lambda a, m: [
            'deliver',
            a['work'],
            a['output'],
            *_opt(a, '--name', 'name'),
            *_repeat(a, '--include', 'include'),
            *(['--archive'] if a.get('archive') else []),
            *(['--clean'] if a.get('clean') else []),
            *(['--dry-run'] if a.get('dry_run') else []),
        ],
    },
]
