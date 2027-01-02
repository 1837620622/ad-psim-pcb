"""AD PCB 命令行：环境检查、IPC-2152 载流/间距计算、规则包生成、审板与原理图一致性检查、预览与交付。"""

import argparse
import contextlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
NATIVE = HERE.parent / 'references' / 'native'


def find_ad(explicit=None):
    if explicit is not None and str(explicit).strip():
        p = Path(str(explicit).strip().strip('"'))
        return p if p.is_file() else None
    env_val = os.environ.get('AD_EXE', '').strip().strip('"')
    if env_val:
        p = Path(env_val)
        return p if p.is_file() else None
    if os.name != 'nt':
        return None
    found = []
    for root in (os.environ.get('PROGRAMFILES', r'C:\Program Files'), os.environ.get('PROGRAMFILES(X86)', '')):
        if root:
            found += Path(root, 'Altium').glob('*/X2.EXE')
    from native_discovery import installed_locations

    for path in installed_locations(r'Altium Designer'):
        candidate = path / 'X2.EXE' if path.is_dir() else path
        if candidate.name.lower() == 'x2.exe' and candidate.is_file():
            found.append(candidate)
    return max(found, key=lambda p: [int(n) for n in re.findall(r'\d+', p.parent.name)] or [0]) if found else None


def environment(ad_exe=None):
    try:
        import PIL

        pillow = PIL.__version__
    except ImportError:
        pillow = None
    exe = find_ad(ad_exe)
    kicad_cli = shutil.which('kicad-cli')
    return {
        'os': platform.system(),
        'python': platform.python_version(),
        'pillow': pillow,
        'ad_exe': str(exe) if exe else None,
        'native_available': os.name == 'nt' and exe is not None,
        'kicad_cli': kicad_cli,
        'kicad_offline_supported': True,
        'portable_commands': ['env', 'calc', 'rules', 'ingest', 'review', 'render', 'deliver'],
        'native_commands': ['export-pcb'],
    }


def _pascal_literal(text):
    """Pascal 单引号字符串字面量：单引号写成两个单引号。"""
    return str(text).replace("'", "''")


def export_pcb_script(job):
    """用任务目录内的实际路径替换 ExportPcb.pas 占位符（路径按 Pascal 字面量转义）。"""
    script = (NATIVE / 'ExportPcb.pas').read_text('ascii')
    for k, name in (('__INPUTS__', 'inputs.txt'), ('__STATUS__', 'status.txt'), ('__DUMP__', 'dump.txt')):
        script = script.replace(k, _pascal_literal(Path(job) / name))
    return script


def export_pcb_native(ad_exe, pcb_path, folder, timeout=180.0):
    from pcb_ingest import ingest_pcb_dump

    pcb_path, folder = Path(pcb_path).resolve(), Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    job = Path(tempfile.mkdtemp(prefix='ad_pcb_'))
    if not str(job).isascii():
        shutil.rmtree(job, ignore_errors=True)
        raise ValueError('原生脚本需要 ASCII 临时目录，请把 TMP/TEMP 设为英文路径')
    try:
        staged = job / 'board.PcbDoc'
        shutil.copy2(pcb_path, staged)
        (job / 'inputs.txt').write_text(str(staged), encoding='utf-16')
        pas = job / 'ExportPcb.pas'
        pas.write_text(export_pcb_script(job), encoding='ascii')
        proj = job / 'Job.PrjScr'
        proj.write_text('[Design]\nVersion=1.0\n[Document1]\nDocumentPath=ExportPcb.pas\n', encoding='ascii')
        arg = f'-RScriptingSystem:RunScript(ProjectName="{proj}"|ProcName="ExportPcb.pas>ExportPcb")'
        proc = subprocess.Popen(
            f'"{ad_exe}" {arg}',
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline, status = time.monotonic() + timeout, job / 'status.txt'
        while time.monotonic() < deadline:
            if status.exists():
                txt = status.read_text(encoding='utf-8-sig', errors='replace')
                if re.search(r'(?m)^Failed=', txt):
                    raise RuntimeError('AD PCB 原生脚本失败：' + txt.strip())
                if re.search(r'(?m)^Complete\r?$', txt):
                    break
            if proc.poll() is not None and proc.returncode != 0 and not status.exists():
                time.sleep(0.5)
                if not status.exists():
                    raise RuntimeError(f'AD 进程已提前退出（exit={proc.returncode}），未写出 status.txt')
            time.sleep(0.25)
        else:
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=3.0)
                except Exception:
                    with contextlib.suppress(Exception):
                        proc.kill()
            raise TimeoutError('等待 AD PCB 导出超时')
        dump = folder / 'pcb-dump.txt'
        shutil.copy2(job / 'dump.txt', dump)
        ir = ingest_pcb_dump(dump)
        ir_path = folder / 'pcb-ir.json'
        ir_path.write_text(json.dumps(ir, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        return {
            'dump': str(dump),
            'pcb_ir': str(ir_path),
            'components': len(ir['components']),
            'tracks': len(ir['tracks']),
            'vias': len(ir['vias']),
        }
    finally:
        shutil.rmtree(job, ignore_errors=True)


def version_info():
    """命令行版本 JSON：读同目录 mcp_server.py 的 SERVER，三份脚本与 package.json 保持一致。"""
    from mcp_server import SERVER

    return {'name': SERVER['name'], 'version': SERVER['version']}


_SCH_DOMAIN_TO_PCB_ZONE = {
    'AC_IN': 'AC_IN',
    'PFC_BUS': 'PRI_HV',
    'SEC_OUT': 'SEC_HV',
    'LV_CTRL': 'LV_CTRL',
    'PE': 'PE',
}
_PCB_ZONES = ('AC_IN', 'PRI_HV', 'SEC_HV', 'LV_CTRL', 'PE')
# 只有功率开关位号（MOSFET/IGBT/开关）的 DRV_<位号>_* 驱动网络才允许按受控管引脚回填；
# U*/IC 等隔离驱动或控制 IC 的副边网络也常以 DRV_<位号>_* 命名，不能回填到原边域。
_POWER_SWITCH_REF_RE = re.compile(r'^(?:Q|M|SW|IGBT|FET|MOS|MOSFET)\d+[A-Z]?$', re.IGNORECASE)


def merge_sch_net_zones(pcb_ir, sch_data):
    """从原理图计划 JSON 的 net_domains/net_isolation（含 meta 与 sheets[]）回填 PCB net_zones。

    域映射 AC_IN→AC_IN / PFC_BUS→PRI_HV / SEC_OUT→SEC_HV / LV_CTRL→LV_CTRL / PE→PE；
    net_isolation 覆盖优先；PCB 已有 net_zones 键优先，不覆盖。

    `DRV_<ref>_*` 驱动网络的回填是保守启发式，只在前置条件全部满足时生效，否则保持未分类：
    1. `<ref>` 必须是功率开关位号（`Q*`/`M*`/`SW*`/`IGBT*`/`FET*`/`MOS*`/`MOSFET*` 加数字序号），
       不对 `U*` 等驱动 IC / 控制 IC 生效（这类器件的副边 DRV 网络不能归到原边域）；
    2. 该位号在 `pin_map` 中除 `DRV_<ref>_*` 本身外的其余引脚网络必须全部已列入域表，
       且同属唯一一个 PCB 域；有任何未入表（或未连线）的引脚就视为可能跨域，跳过不猜。
    """
    if not isinstance(sch_data, dict):
        return pcb_ir
    tables = [sch_data]
    if isinstance(sch_data.get('meta'), dict):
        tables.append(sch_data['meta'])
    tables.extend(s for s in (sch_data.get('sheets') or []) if isinstance(s, dict))
    derived = {}
    for table in tables:
        for net, dom in (table.get('net_domains') or {}).items():
            if isinstance(dom, str) and dom in _SCH_DOMAIN_TO_PCB_ZONE:
                derived[str(net)] = _SCH_DOMAIN_TO_PCB_ZONE[dom]
    for table in tables:
        for net, iso in (table.get('net_isolation') or {}).items():
            if isinstance(iso, str) and iso in _PCB_ZONES:
                derived[str(net)] = iso
    explicit = dict(derived)
    explicit_ci = {k.upper(): v for k, v in explicit.items()}
    ref_pins = {}
    for table in tables:
        pin_map = table.get('pin_map')
        if not isinstance(pin_map, dict):
            continue
        for pin_key, net in pin_map.items():
            if isinstance(pin_key, str) and '.' in pin_key:
                ref = pin_key.split('.', 1)[0]
                ref_pins.setdefault(ref, []).append(net if isinstance(net, str) and net else None)
    all_nets = {n for pin_nets in ref_pins.values() for n in pin_nets if n}
    derived_ci = {k.upper() for k in derived}
    for ref, pin_nets in ref_pins.items():
        if not _POWER_SWITCH_REF_RE.match(ref):
            continue
        prefix = f'DRV_{ref.upper()}_'
        if any(n is None for n in pin_nets):
            continue
        other = [n for n in pin_nets if not n.upper().startswith(prefix)]
        if not other or any(n.upper() not in explicit_ci for n in other):
            continue
        zones = {explicit_ci[n.upper()] for n in other}
        if len(zones) != 1:
            continue
        zone = next(iter(zones))
        for net in all_nets:
            if net.upper().startswith(prefix) and net.upper() not in derived_ci:
                derived[net] = zone
                derived_ci.add(net.upper())
    if not derived:
        return pcb_ir
    zones = pcb_ir.get('net_zones')
    if not isinstance(zones, dict):
        zones = {}
        pcb_ir['net_zones'] = zones
    existing_ci = {str(k).upper() for k in zones}
    for net, zone in derived.items():
        key_up = str(net).upper()
        if key_up in existing_ci:
            continue
        zones[net] = zone
        existing_ci.add(key_up)
    return pcb_ir


def _png_options(args):
    """校验 --scale/--4k/--dpi，返回 (倍率, dpi)；--4k 的目标宽度由 pcb_render 自行求解。"""
    from canvas import png_output_options

    return png_output_options(None if args.fourk else args.scale, False, args.dpi)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--version', action='version', version=json.dumps(version_info(), ensure_ascii=False, separators=(',', ':'))
    )
    parser.add_argument('--ad-exe', type=Path)
    parser.add_argument('--timeout', type=float, default=180.0)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('env', help='检查运行环境')
    p = sub.add_parser('calc', help='IPC-2152 载流、过孔与安规间距参考计算书')
    p.add_argument('output', type=Path)
    p.add_argument('--copper-oz', type=float, default=2.0)
    p.add_argument('--delta-t', type=float, default=20.0)
    p = sub.add_parser('rules', help='导出 7kW 高压 PCB Net Class 规则 JSON 与可选 KiCad 9+ .kicad_dru')
    p.add_argument('output', type=Path)
    p.add_argument('--copper-oz', type=float, default=2.0)
    p.add_argument('--kicad-dru', type=Path, help='可选：导出 KiCad 9+ 自定义高压规则文件 .kicad_dru')
    p = sub.add_parser('ingest', help='离线读取 PCB JSON / .kicad_pcb / dump / Pick&Place CSV 为 pcb-ir.json')
    p.add_argument('target', type=Path)
    p.add_argument('output', type=Path)
    p = sub.add_parser('review', help='12 维 PCB 审板与原理图-PCB 一致性审查，输出 JSON/XLSX/DOCX/SVG/PNG')
    p.add_argument('target', type=Path)
    p.add_argument('folder', type=Path)
    p.add_argument(
        '--sch-ir', type=Path, help='原理图 design-ir.json / plan.json / .kicad_sch / .net，用于双向一致性核对'
    )
    p.add_argument('--config', type=Path, help='自定义 PCB 审板规则配置 JSON')
    p.add_argument(
        '--fab',
        default='hv-industrial-2oz',
        choices=['hv-industrial-2oz', 'jlcpcb-4l-2oz', 'jlcpcb-2l', 'pcbway-2oz'],
        help='板厂工艺预设',
    )
    from canvas import add_png_arguments

    add_png_arguments(p, '审板预览 PNG 的像素倍率（相对默认 6 px/mm，默认 1）')
    p = sub.add_parser('render', help='生成 PCB 布局与问题点 SVG/PNG 预览')
    p.add_argument('target', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--review-json', type=Path)
    add_png_arguments(p, 'PNG 预览的像素倍率（相对默认 5 px/mm，默认 1）')
    p = sub.add_parser('export-pcb', help='Windows + AD：导出原生 .PcbDoc 数据为 pcb-ir.json')
    p.add_argument('pcbdoc', type=Path)
    p.add_argument('folder', type=Path)
    p = sub.add_parser('deliver', help='整理 PCB 交付目录')
    p.add_argument('work', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--name')
    p.add_argument('--include', action='append', default=[])
    p.add_argument('--archive', action='store_true', help='过程文件另存 <名称>-archive/')
    p.add_argument('--dry-run', action='store_true', help='仅演练列出将交付的文件，不实际复制')
    p.add_argument('--clean', action='store_true')

    args = parser.parse_args()
    try:
        cmd, failed = args.command, False
        if cmd == 'env':
            res = environment(args.ad_exe)
        elif cmd == 'calc':
            from pcb_calc import export_pcb_calc, generate_7kw_pcb_plan_and_rules

            calc = generate_7kw_pcb_plan_and_rules(copper_oz=args.copper_oz, delta_t_c=args.delta_t)
            files = export_pcb_calc(calc, args.output)
            res = {'written': files, 'disclaimer': calc['disclaimer']}
        elif cmd == 'rules':
            from pcb_calc import export_kicad_dru, generate_7kw_pcb_plan_and_rules

            calc = generate_7kw_pcb_plan_and_rules(copper_oz=args.copper_oz)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(calc['net_classes'], ensure_ascii=False, indent=2) + '\n', encoding='utf-8'
            )
            res = {'rules_json': str(args.output), 'net_classes': len(calc['net_classes'])}
            if args.kicad_dru:
                res['kicad_dru'] = export_kicad_dru(args.kicad_dru)
        elif cmd == 'ingest':
            from pcb_ingest import ingest_pcb_auto

            ir = ingest_pcb_auto(args.target)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(ir, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            res = {'pcb_ir': str(args.output), 'components': len(ir['components']), 'tracks': len(ir['tracks'])}
            if ir.get('warnings'):
                res['warnings'] = ir['warnings']
        elif cmd == 'review':
            from pcb_ingest import ingest_pcb_auto
            from pcb_render import HAS_PIL, render_pcb_png, render_pcb_svg
            from pcb_review import export_pcb_review_reports, review_pcb

            ir = ingest_pcb_auto(args.target)
            sch_comps = None
            if args.sch_ir:
                sfx = args.sch_ir.suffix.lower()
                if sfx in ('.kicad_sch', '.kicad_pro', '.net'):
                    if sfx == '.net' or sfx in ('.kicad_sch', '.kicad_pro'):
                        # 优先使用本技能目录内的 kicad_ingest（支持独立部署），再回退 ad-schematic
                        try:
                            from kicad_ingest import ingest_kicad_net, ingest_kicad_sch

                            sch_data = ingest_kicad_net(args.sch_ir) if sfx == '.net' else ingest_kicad_sch(args.sch_ir)
                        except ImportError:
                            sch_scripts = HERE.parents[1] / 'ad-schematic' / 'scripts'
                            if str(sch_scripts) not in sys.path:
                                sys.path.insert(0, str(sch_scripts))
                            from design_ingest import ingest_auto

                            sch_data = ingest_auto(args.sch_ir)
                else:
                    sch_data = json.loads(args.sch_ir.read_text(encoding='utf-8-sig'))
                if isinstance(sch_data, dict):
                    merge_sch_net_zones(ir, sch_data)
                if 'components' in sch_data:
                    sch_comps = sch_data['components']
                elif 'sheets' in sch_data:
                    sch_comps = [p for s in sch_data['sheets'] for p in s.get('parts', [])]
                else:
                    sch_comps = sch_data.get('parts', [])
            report = review_pcb(ir, sch_components=sch_comps, config_path=args.config, fab_preset=args.fab)
            files = export_pcb_review_reports(report, args.folder)
            factor, dpi = _png_options(args)
            svg = render_pcb_svg(ir, args.folder / 'pcb_review_preview.svg', review_report=report)
            files['svg'] = svg['render']
            glyph_coverage = None
            if HAS_PIL:
                png = render_pcb_png(
                    ir,
                    args.folder / 'pcb_review_preview.png',
                    review_report=report,
                    dpi=dpi,
                    fourk=args.fourk,
                    factor=1.0 if args.fourk else factor,
                )
                files['png'] = png['render']
                glyph_coverage = png.get('glyph_coverage')
            else:
                files['png'] = None
            res = {
                'summary': report['summary'],
                'reports': files,
                'scope_statement': report['meta']['scope_statement'],
                'glyph_coverage': glyph_coverage,
            }
            failed = not report['summary']['passed']
        elif cmd == 'render':
            from pcb_ingest import ingest_pcb_auto
            from pcb_render import render_pcb_svg

            ir = ingest_pcb_auto(args.target)
            rev = json.loads(args.review_json.read_text(encoding='utf-8-sig')) if args.review_json else None
            factor, dpi = _png_options(args)
            out_sfx = args.output.suffix.lower()
            if out_sfx not in ('.svg', '.png'):
                raise ValueError(f'PCB 预览输出仅支持 .svg 或 .png（收到 {args.output.suffix or "无扩展名"}）')
            if out_sfx == '.svg':
                res = render_pcb_svg(ir, args.output, review_report=rev)
            else:
                # PNG 默认 5 px/mm（与改动前一致），可按倍率或 --4k 放大
                res = render_pcb_svg(
                    ir, args.output, review_report=rev, dpi=dpi, fourk=args.fourk, factor=1.0 if args.fourk else factor
                )
        elif cmd == 'export-pcb':
            exe = find_ad(args.ad_exe)
            if os.name != 'nt' or exe is None:
                raise RuntimeError('此操作需要 Windows 与 Altium Designer')
            res = export_pcb_native(exe, args.pcbdoc, args.folder, args.timeout)
        elif cmd == 'deliver':
            from deliver import deliver

            res = deliver(
                args.work,
                args.output,
                args.name,
                args.include,
                dry_run=args.dry_run,
                archive=args.archive,
                clean_cache=args.clean,
            )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1 if failed else 0
    except Exception as error:
        print(json.dumps({'error': str(error), 'type': type(error).__name__}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    raise SystemExit(main())
