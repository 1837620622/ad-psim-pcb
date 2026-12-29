"""AD PCB 技能的 MCP 工具定义：对应 native_pcb.py 的各子命令。"""

SCRIPT = 'native_pcb.py'


def _schema(properties, required=()):
    return {'type': 'object', 'properties': properties, 'required': list(required)}


PATH = {'type': 'string', 'description': '文件或目录路径'}


def _opt(arguments, flag, key):
    return [flag, str(arguments[key])] if arguments.get(key) not in (None, '') else []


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
        'description': 'Export 7kW high-voltage Net Class rules JSON for Altium Designer PCB layout.',
        'schema': _schema({'output': PATH, 'copper_oz': {'type': 'number'}}, ['output']),
        'args': lambda a, m: ['rules', a['output'], *_opt(a, '--copper-oz', 'copper_oz')],
    },
    {
        'name': 'pcb_review',
        'description': 'Review PCB layout for schematic-PCB consistency, isolation clearances/slots, current-carrying '
        'widths/vias, SiC driver loop distance, part collisions and DFM checks. Outputs JSON/XLSX/DOCX/SVG/PNG.',
        'schema': _schema(
            {'target': PATH, 'folder': PATH, 'sch_ir': PATH, 'config': PATH},
            ['target', 'folder'],
        ),
        'args': lambda a, m: [
            'review',
            a['target'],
            a['folder'],
            *_opt(a, '--sch-ir', 'sch_ir'),
            *_opt(a, '--config', 'config'),
        ],
    },
    {
        'name': 'pcb_render',
        'description': 'Render a portable SVG or PNG preview of a PCB plan/dump with optional highlighted '
        'review findings.',
        'schema': _schema({'target': PATH, 'output': PATH, 'review_json': PATH}, ['target', 'output']),
        'args': lambda a, m: ['render', a['target'], a['output'], *_opt(a, '--review-json', 'review_json')],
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
            {'work': PATH, 'output': PATH, 'name': {'type': 'string'}, 'clean': {'type': 'boolean'}}, ['work', 'output']
        ),
        'args': lambda a, m: [
            'deliver',
            a['work'],
            a['output'],
            *_opt(a, '--name', 'name'),
            *(['--clean'] if a.get('clean') else []),
        ],
    },
]
