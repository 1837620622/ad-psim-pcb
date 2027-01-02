"""把三项技能安装到各 Agent 的技能目录。

默认复制到 ~/.agents/skills（Codex、Gemini CLI、GitHub Copilot、Cursor、OpenCode 等共用）和
~/.claude/skills（Claude Code）。只替换本安装器装过的目录；同名的其他目录保留并报告冲突。
"""

import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ('ad-schematic', 'ad-pcb', 'psim-simulation')
MARKER = '.installed-by-ad-psim-pcb'
LEGACY_MARKERS = ('.installed-by-ad-and-psim-skill',)
# 名称: (用户级目录, 项目级目录)
AGENTS = {
    'universal': ('.agents/skills', '.agents/skills'),
    'claude': ('.claude/skills', '.claude/skills'),
    'codex': ('.agents/skills', '.agents/skills'),
    'gemini': ('.gemini/skills', '.gemini/skills'),
    'copilot': ('.copilot/skills', '.github/skills'),
    'cursor': ('.cursor/skills', '.cursor/skills'),
    'opencode': ('.config/opencode/skills', '.opencode/skills'),
    'zcode': ('.zcode/skills', '.zcode/skills'),
}
DEFAULT = ('universal', 'claude')


def excluded(relative):
    return (
        '__pycache__' in relative.parts
        or relative.suffix == '.pyc'
        or relative.name == MARKER
        or relative.name in LEGACY_MARKERS
        or relative.parts[:2] in (('references', 'images'), ('references', 'professional'))
    )


def _sha256_file(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def skill_sizes(directory):
    """列出可分发技能文件相对路径与字节大小（避免一次性把 16.5MB 字体整块读入内存）。"""
    return {
        p.relative_to(directory).as_posix(): p.stat().st_size
        for p in directory.rglob('*')
        if p.is_file() and not excluded(p.relative_to(directory))
    }


def same_skill(source, target):
    expected = skill_sizes(source)
    actual = skill_sizes(target)
    if expected != actual:
        return False
    return all(_sha256_file(source / rel) == _sha256_file(target / rel) for rel in expected)


def skill_files(directory):
    """兼容旧调用：比较整个可分发技能（返回 {相对路径: bytes}）。"""
    return {
        p.relative_to(directory).as_posix(): p.read_bytes()
        for p in directory.rglob('*')
        if p.is_file() and not excluded(p.relative_to(directory))
    }


def _is_link_or_junction(target):
    if target.is_symlink():
        return True
    if hasattr(os.path, 'isjunction'):
        try:
            if os.path.isjunction(target):
                return True
        except OSError:
            pass
    if os.name == 'nt':
        try:
            attrs = getattr(os.lstat(target), 'st_file_attributes', 0)
            return bool(attrs & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x0400))
        except OSError:
            return False
    return False


def ours(target, source):
    if _is_link_or_junction(target):
        try:
            return target.resolve(strict=True) == source.resolve()
        except OSError:
            try:
                raw_link = os.readlink(target).removeprefix('\\\\?\\')
                candidate = (target.parent / raw_link).resolve()
                return os.path.normcase(str(candidate)) == os.path.normcase(str(source.resolve()))
            except OSError:
                return False
    return (target / MARKER).is_file() or any((target / m).is_file() for m in LEGACY_MARKERS)


def link(target, source):
    if os.name == 'nt':

        def quote(path):
            return "'" + str(path).replace("'", "''") + "'"

        command = f'New-Item -ItemType Junction -Path {quote(target)} -Target {quote(source)} | Out-Null'
        subprocess.run(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command], check=True, capture_output=True
        )
    else:
        target.symlink_to(source, target_is_directory=True)


def remove(target):
    if _is_link_or_junction(target):
        # 链接或目录联接只删入口本身，不动仓库里的文件。
        if os.name == 'nt':
            try:
                os.rmdir(target)
            except OSError:
                target.unlink()
        else:
            target.unlink()
    else:
        shutil.rmtree(target)


def install(base, mode, check=False, uninstall=False):
    records = []
    for name in SKILLS:
        source, target = ROOT / 'skills' / name, base / name
        record = {'entry': str(target)}
        try:
            exists = os.path.lexists(target)
            if uninstall:
                if exists and ours(target, source):
                    remove(target)
                    record['status'] = 'removed'
                else:
                    record['status'] = 'not installed by this tool'
            elif check:
                if not exists:
                    raise FileNotFoundError('未安装')
                if not same_skill(source, target):
                    raise RuntimeError('已安装版本与当前仓库不同，重新运行安装即可更新')
                record['status'] = 'ok'
            else:
                if exists and not ours(target, source):
                    raise FileExistsError('同名目录不是本安装器创建的，已保留')
                base.mkdir(parents=True, exist_ok=True)
                if mode == 'link':
                    if exists:
                        remove(target)
                    link(target, source)
                else:
                    staging = base / f'.{name}.tmp-{os.getpid()}'
                    backup = base / f'.{name}.old-{os.getpid()}'
                    if os.path.lexists(staging):
                        remove(staging)
                    if os.path.lexists(backup):
                        remove(backup)
                    moved_old = False
                    try:
                        shutil.copytree(
                            source,
                            staging,
                            ignore=lambda directory, names, source=source: [
                                n for n in names if excluded((Path(directory) / n).relative_to(source))
                            ],
                        )
                        (staging / MARKER).write_text(f'{ROOT}\n', encoding='utf-8')
                        if exists:
                            os.replace(target, backup)
                            moved_old = True
                        os.replace(staging, target)
                    except BaseException:
                        if moved_old and os.path.lexists(backup):
                            with contextlib.suppress(OSError):
                                os.replace(backup, target)
                        if os.path.lexists(staging):
                            shutil.rmtree(staging, ignore_errors=True)
                        raise
                    else:
                        if os.path.lexists(backup):
                            with contextlib.suppress(OSError):
                                remove(backup)
                record['status'] = 'installed'
            record['passed'] = True
        except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
            record.update(passed=False, error=str(error))
        records.append(record)
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        '--agent', action='append', choices=sorted(AGENTS), help='目标 Agent，可重复；默认 universal 与 claude'
    )
    parser.add_argument('--all', action='store_true', help='安装到全部已知 Agent 目录')
    parser.add_argument('--project', type=Path, help='安装到项目目录而不是用户目录')
    parser.add_argument('--home', type=Path, default=Path.home(), help=argparse.SUPPRESS)
    parser.add_argument('--link', action='store_true', help='用链接代替复制，便于跟随仓库更新')
    parser.add_argument('--check', action='store_true', help='只检查是否已安装且为最新')
    parser.add_argument('--uninstall', action='store_true', help='删除本安装器装过的入口')
    args = parser.parse_args()
    if args.all:
        agents = sorted(AGENTS)
    elif args.agent:
        agents = list(args.agent)
    else:
        agents = list(DEFAULT)
        if not args.project and os.path.lexists(args.home / '.zcode'):
            agents.append('zcode')
    root = (args.project or args.home).resolve()
    bases = {}
    for agent in agents:
        bases.setdefault(root / AGENTS[agent][1 if args.project else 0], []).append(agent)
    results = []
    for base, names in bases.items():
        for record in install(base, 'link' if args.link else 'copy', args.check, args.uninstall):
            results.append(dict(record, agents=names))
    output = {
        'passed': all(r['passed'] for r in results),
        'entries': results,
        'next': '重新打开 Agent 会话，或按宿主说明刷新技能列表',
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0 if output['passed'] else 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
