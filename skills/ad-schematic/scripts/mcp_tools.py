"""AD 技能的 MCP 工具定义：每个工具对应 native_ad.py 的一个子命令。"""

import json

SCRIPT = 'native_ad.py'


def _schema(properties, required=()):
    return {'type': 'object', 'properties': properties, 'required': list(required)}


PATH = {'type': 'string', 'description': '文件或目录路径（相对路径按 MCP 服务器的工作目录解析）'}
PLAN = {'type': 'string', 'description': '建模计划 JSON 文件路径，或直接写 JSON 文本'}
RENDER_OPTIONS = {
    'renderer': {'type': 'string', 'enum': ['auto', 'gdi', 'resvg', 'pillow']},
    'font_files': {'type': 'array', 'items': {'type': 'string'}},
    'font_dirs': {'type': 'array', 'items': {'type': 'string'}},
    'no_system_fonts': {'type': 'boolean'},
}


def _optional(arguments, flag, key):
    return [flag, str(arguments[key])] if arguments.get(key) not in (None, '') else []


def _repeat(arguments, flag, key):
    """重复参数：接受列表、JSON 数组文本或单个字符串，避免把字符串逐字符展开。"""
    value = arguments.get(key)
    if isinstance(value, str):
        value = json.loads(value) if value.lstrip().startswith('[') else [value]
    return [v for item in value or [] for v in (flag, str(item))]


def _render_options(arguments):
    return [
        *_optional(arguments, '--renderer', 'renderer'),
        *_repeat(arguments, '--font-file', 'font_files'),
        *_repeat(arguments, '--font-dir', 'font_dirs'),
        *(['--no-system-fonts'] if arguments.get('no_system_fonts') else []),
    ]


TOOLS = [
    {
        'name': 'ad_handoff',
        'description': 'Prepare an offline Windows execution job from a plan on Mac/Linux/Windows. '
        'Contains tools, editable AD files and a portable draft. Windows run.bat compiles and exports natively.',
        'script': 'native_job.py',
        'schema': _schema(
            {
                'plan': PLAN,
                'folder': PATH,
                'name': {'type': 'string'},
                'include': {'type': 'array', 'items': {'type': 'string'}},
            },
            ['plan', 'folder'],
        ),
        'args': lambda a, m: [
            'prepare',
            'ad',
            m(a['plan']),
            a['folder'],
            *_optional(a, '--name', 'name'),
            *_repeat(a, '--include', 'include'),
        ],
    },
    {
        'name': 'ad_receive',
        'description': 'Verify and receive returned Windows results against the original job. '
        'Copies the native PNG unchanged, plus the project and results. Refuses failed or modified results.',
        'script': 'native_job.py',
        'schema': _schema({'job': PATH, 'returned': PATH, 'output': PATH}, ['job', 'returned', 'output']),
        'args': lambda a, m: ['receive', a['job'], a['returned'], a['output']],
    },
    {
        'name': 'ad_compare',
        'description': 'Compare file SHA-256 hashes, or CSV signals on the original time grids. '
        'Reports byte identity, numerical equality or tolerance agreement separately. Does not run a solver.',
        'script': 'compare_results.py',
        'schema': _schema(
            {
                'reference': PATH,
                'candidate': PATH,
                'waveforms': {'type': 'boolean'},
                'signals': {'type': 'array', 'items': {'type': 'string'}, 'description': 'CSV 列名；默认比较全部列'},
                'time': {'type': 'string', 'description': '时间列名，默认 Time'},
                'atol': {'type': 'number'},
                'rtol': {'type': 'number'},
                'time_atol': {'type': 'number'},
            },
            ['reference', 'candidate'],
        ),
        'args': lambda a, m: [
            a['reference'],
            a['candidate'],
            *(['--waveforms'] if a.get('waveforms') else []),
            *_repeat(a, '--signal', 'signals'),
            *_optional(a, '--time', 'time'),
            *_optional(a, '--atol', 'atol'),
            *_optional(a, '--rtol', 'rtol'),
            *_optional(a, '--time-atol', 'time_atol'),
        ],
    },
    {
        'name': 'ad_env',
        'description': 'Report OS, Python, Pillow and whether Altium Designer is available on this machine.',
        'schema': _schema({}),
        'args': lambda a, m: ['env'],
    },
    {
        'name': 'ad_check',
        'description': 'Deterministic layout check of an AD plan before any native step: grid, dangling wires, '
        'floating labels, implicit shorts, predicted netlist vs pin_map, text overlap/text over lines, '
        'wires through parts, sheet density, value notation. Optional draft PNG preview.',
        'schema': _schema({'plan': PLAN, 'preview': PATH, 'strict': {'type': 'boolean'}}, ['plan']),
        'args': lambda a, m: [
            'check',
            m(a['plan']),
            *_optional(a, '--preview', 'preview'),
            *(['--strict'] if a.get('strict') else []),
        ],
    },
    {
        'name': 'ad_preflight',
        'description': 'Any OS, no Altium needed: predict the native result before going to Windows. Runs the layout '
        'check, predicts the netlist and the compile warnings AD will report (for example missing footprints), and '
        'renders a Windows-look preview. ready_for_windows=true means no known blocker remains.',
        'schema': _schema(
            {
                'plan': PLAN,
                'folder': PATH,
                'require_bom': {'type': 'boolean'},
                'scale': {'type': 'number'},
                'fourk': {'type': 'boolean'},
                'dpi': {'type': 'integer'},
            },
            ['plan', 'folder'],
        ),
        'args': lambda a, m: [
            'preflight',
            m(a['plan']),
            a['folder'],
            *(['--require-bom'] if a.get('require_bom') else []),
            *_optional(a, '--scale', 'scale'),
            *(['--4k'] if a.get('fourk') else []),
            *_optional(a, '--dpi', 'dpi'),
        ],
    },
    {
        'name': 'ad_export_project',
        'description': 'Windows + AD: export an entire PrjPcb project (all sheets, library parts, all component '
        'parameters, pin-level netlist and AD ERC violations) to design-ir.json.',
        'schema': _schema({'project': PATH, 'folder': PATH}, ['project', 'folder']),
        'args': lambda a, m: ['export-project', a['project'], a['folder']],
    },
    {
        'name': 'ad_review',
        'description': 'Two-layer 9-dimension electrical schematic review for PrjPcb/SchDoc, Protel netlist+BOM, '
        'native dump, or plan JSON. Exports JSON, XLSX, DOCX, PCB HV Net Class guide and optional annotated SchDoc '
        'copies. Reports scope limits clearly; never certifies fabrication readiness.',
        'schema': _schema(
            {
                'target': PATH,
                'folder': PATH,
                'bom': PATH,
                'pdf': PATH,
                'dump': PATH,
                'config': PATH,
                'params': PATH,
                'annotate_dir': PATH,
            },
            ['target', 'folder'],
        ),
        'args': lambda a, m: [
            'review',
            a['target'],
            a['folder'],
            *_optional(a, '--bom', 'bom'),
            *_optional(a, '--pdf', 'pdf'),
            *_optional(a, '--dump', 'dump'),
            *_optional(a, '--config', 'config'),
            *_optional(a, '--params', 'params'),
            *_optional(a, '--annotate-dir', 'annotate_dir'),
        ],
    },
    {
        'name': 'ad_bom',
        'description': 'Check required BOM fields (Footprint, MPN, Manufacturer, VoltageRating, Current/PowerRating) '
        'and export a consolidated customer BOM .xlsx.',
        'schema': _schema({'plan': PLAN, 'output': PATH}, ['plan', 'output']),
        'args': lambda a, m: ['bom', m(a['plan']), a['output']],
    },
    {
        'name': 'ad_calc',
        'description': 'Generate a 7kW DC charger design calculation sheet (JSON, Markdown, XLSX, DOCX) with explicit '
        'formulas and assumptions: PFC inductor, bus cap, CLLC Lr/Cr/Lm/turns, gate drive power and HV dividers.',
        'schema': _schema({'output': PATH, 'spec': PATH}, ['output']),
        'args': lambda a, m: ['calc', a['output'], *_optional(a, '--spec', 'spec')],
    },
    {
        'name': 'ad_sync_params',
        'description': 'Sync a single params.json source to AD plan component values, PSIM params.txt and Simulink .m.',
        'schema': _schema(
            {'params': PATH, 'ad_in': PATH, 'ad_out': PATH, 'psim_out': PATH, 'simulink_out': PATH}, ['params']
        ),
        'args': lambda a, m: [
            'sync-params',
            m(a['params']),
            *_optional(a, '--ad-in', 'ad_in'),
            *_optional(a, '--ad-out', 'ad_out'),
            *_optional(a, '--psim-out', 'psim_out'),
            *_optional(a, '--simulink-out', 'simulink_out'),
        ],
    },
    {
        'name': 'ad_create',
        'description': 'Write an editable SchDoc and PrjPcb from a plan (any OS, byte-identical output). '
        'Refuses to write when the layout check has errors.',
        'schema': _schema({'plan': PLAN, 'folder': PATH}, ['plan', 'folder']),
        'args': lambda a, m: ['create', m(a['plan']), a['folder']],
    },
    {
        'name': 'ad_import',
        'description': 'Import an existing SchDoc (the current drawing) into an editable plan JSON. Parts with '
        'library graphics are listed as unsupported; set allow_partial to write the plan anyway.',
        'schema': _schema(
            {'schematic': PATH, 'plan': PATH, 'allow_partial': {'type': 'boolean'}}, ['schematic', 'plan']
        ),
        'args': lambda a, m: [
            'import',
            a['schematic'],
            a['plan'],
            *(['--allow-partial'] if a.get('allow_partial') else []),
        ],
    },
    {
        'name': 'ad_edit',
        'description': 'Apply edit operations to a plan and re-check it. Operations: move {ref,dx,dy|to}, '
        'set_value {ref,value}, move_text {ref,field:designator|comment,at}, rename {ref,to}, add_part, '
        'remove_part, add_wire {points}, remove_wire {index|touching}, add_label, remove_label, '
        'add_power_port, remove_power_port, set_canvas, shift_all, fit_canvas {margin}, place_text {refs?, all?} '
        '(moves designators/comments that overlap or touch text or graphics to the first collision-free spot; '
        'all: true first restores the standard positions). Wire points anchored to pins by name (e.g. "R1.1") '
        'follow the moved pin; free coordinate wire points are left unchanged.',
        'schema': _schema(
            {
                'plan': PLAN,
                'operations': {'type': 'string', 'description': '操作数组的 JSON 文本或 JSON 文件路径'},
                'output': PATH,
            },
            ['plan', 'operations', 'output'],
        ),
        'args': lambda a, m: ['edit', m(a['plan']), m(a['operations']), a['output']],
    },
    {
        'name': 'ad_render',
        'description': 'Render a SchDoc or plan without Altium. PNG defaults to the Windows-look renderer (gdi): '
        'same pixel scale, aliased lines and ClearType-style text as the native export. Still a preview, '
        'not a native export.',
        'schema': _schema(
            {'source': PATH, 'target': PATH, 'scale': {'type': 'number'}, **RENDER_OPTIONS}, ['source', 'target']
        ),
        'args': lambda a, m: [
            'render',
            m(a['source']),
            a['target'],
            *_optional(a, '--scale', 'scale'),
            *_render_options(a),
        ],
    },
    {
        'name': 'ad_screenshot',
        'description': 'Screenshot the drawing: on Windows with AD, open AD and capture its window; otherwise '
        'fall back to the portable render.',
        'schema': _schema({'schematic': PATH, 'target': PATH}, ['schematic', 'target']),
        'args': lambda a, m: ['screenshot', a['schematic'], a['target']],
    },
    {
        'name': 'ad_verify',
        'description': 'Windows + AD: compile a copy of the project natively and export the pin-level netlist; '
        'compare with expected.json when given.',
        'schema': _schema({'project': PATH, 'folder': PATH, 'expected': PATH}, ['project', 'folder']),
        'args': lambda a, m: ['verify', a['project'], a['folder'], *_optional(a, '--expected', 'expected')],
    },
    {
        'name': 'ad_export',
        'description': 'Windows + AD: native EMF/PNG export for a single .SchDoc or batch export for an entire '
        '.PrjPcb project in one AD session, with per-sheet text overlap/clipping/text-over-line review.',
        'schema': _schema(
            {'schematic': PATH, 'folder': PATH, 'dpi': {'type': 'integer'}},
            ['schematic', 'folder'],
        ),
        'args': lambda a, m: ['export', a['schematic'], a['folder'], *_optional(a, '--dpi', 'dpi')],
    },
    {
        'name': 'ad_deliver',
        'description': 'Build the customer folder: AD project, schematics, libraries and drawings only, no zip. '
        'JSON, scripts, batch files and logs are never delivered, even with include. archive=true also writes a '
        'separate <name>-archive folder with a SHA-256 manifest; clean=true then deletes caches from the work folder.',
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
            *_optional(a, '--name', 'name'),
            *_repeat(a, '--include', 'include'),
            *(['--archive'] if a.get('archive') else []),
            *(['--clean'] if a.get('clean') else []),
            *(['--dry-run'] if a.get('dry_run') else []),
        ],
    },
]
