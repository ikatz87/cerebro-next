"""Resolve an existing Hermes runtime without executing its CLI or installing packages."""

import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess


class RuntimeRefusal(ValueError):
    pass


def _expand(value, variables):
    def replace(match):
        key = match[1] or match[2]
        if key not in variables:
            raise RuntimeRefusal('Unresolved variable in Hermes launcher; use --hermes-python')
        return variables[key]
    value = re.sub(r'\$\{(\w+)\}|\$(\w+)', replace, value)
    if any(c in value for c in ('$','`', '\n')):
        raise RuntimeRefusal('Unsupported Hermes launcher expression; use --hermes-python')
    return value


def launcher_python(launcher):
    """Read Python shebangs or simple literal/variable shell exec wrappers, never eval."""
    launcher = launcher.resolve(strict=True)
    if not os.access(launcher, os.X_OK) or launcher.stat().st_size > 128_000:
        raise RuntimeRefusal('Hermes launcher is not a supported executable')
    text = launcher.read_text()
    lines = text.splitlines()
    if not lines or not lines[0].startswith('#!'):
        raise RuntimeRefusal('Hermes launcher has no supported shebang')
    shebang = shlex.split(lines[0][2:])
    if shebang and Path(shebang[0]).name == 'env':
        shebang = shebang[1:]
        if shebang[:1] == ['-S']:
            shebang = shebang[1:]
        if len(shebang) != 1:
            raise RuntimeRefusal('Ambiguous Hermes env shebang')
        resolved = shutil.which(shebang[0])
        shebang = [resolved] if resolved else []
    if len(shebang) == 1 and re.fullmatch(r'python(?:\d+(?:\.\d+)*)?', Path(shebang[0]).name):
        return Path(shebang[0])
    if len(shebang) != 1 or Path(shebang[0]).name not in {'sh', 'bash', 'zsh'}:
        raise RuntimeRefusal('Unsupported Hermes launcher; use --hermes-python')
    variables = {'HOME': str(Path.home()), 'HERMES_HOME': os.environ.get('HERMES_HOME', str(Path.home() / '.hermes'))}
    candidates = set()
    for line in lines[1:]:
        tokens = shlex.split(line, comments=True)
        if not tokens:
            continue
        if re.search(r"'[^']*\$[^']*'", line) or any(token in {';', '&&', '||', '|', '&'} for token in tokens):
            raise RuntimeRefusal('Unsupported shell wrapper expression; use --hermes-python')
        assignment = re.fullmatch(r'(?:export )?([A-Za-z_]\w*)=(.*)', line.strip())
        if assignment:
            parts = shlex.split(assignment[2])
            if len(parts) == 1:
                try:
                    variables[assignment[1]] = _expand(parts[0], variables)
                except RuntimeRefusal:
                    variables.pop(assignment[1], None)
            continue
        if tokens[0] != 'exec':
            raise RuntimeRefusal('Unsupported shell wrapper control flow; use --hermes-python')
        if len(tokens) < 2:
            raise RuntimeRefusal('Empty Hermes launcher exec')
        executable = Path(_expand(tokens[1], variables))
        if not executable.is_absolute():
            raise RuntimeRefusal('Hermes shell exec must use an absolute interpreter path')
        if not re.fullmatch(r'python(?:\d+(?:\.\d+)*)?', executable.name):
            raise RuntimeRefusal('Unsupported Hermes launcher delegate; use --hermes-python')
        candidates.add(executable)
    if len(candidates) != 1:
        raise RuntimeRefusal('Hermes launcher interpreter is unresolved or ambiguous; use --hermes-python')
    return candidates.pop()


def resolve_python(source, *, python=None, launcher=None):
    """Keep the venv executable spelling: resolving its symlink loses sys.prefix."""
    if python is None:
        selected = str(launcher) if launcher else shutil.which('hermes')
        if not selected:
            raise RuntimeRefusal('Hermes launcher not found; specify --hermes-launcher or --hermes-python')
        python = launcher_python(Path(selected))
    if not python.is_absolute() or not python.is_file() or not os.access(python, os.X_OK):
        raise RuntimeRefusal('Existing Hermes interpreter is unavailable')
    # find_spec does not import Hermes, initialize profiles, or invoke its CLI.
    probe = '''import importlib.util,json,sys
s=importlib.util.find_spec("hermes_cli")
print(json.dumps({"executable":sys.executable,"prefix":sys.prefix,"origin":s.origin if s else None}))
'''
    try:
        result = subprocess.run([str(python), '-I', '-B', '-c', probe], cwd='/',
                                capture_output=True, text=True, check=True, timeout=15)
        record = json.loads(result.stdout)
        origin = record['origin']
        if not origin or Path(origin).resolve().parent != source / 'hermes_cli':
            raise RuntimeRefusal('Interpreter does not resolve the selected existing Hermes installation')
        if Path(record['executable']).absolute() != python.absolute():
            raise RuntimeRefusal('Hermes interpreter identity differs from launcher selection')
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        raise RuntimeRefusal('Cannot verify existing Hermes interpreter; no dependencies were installed') from error
    return python
