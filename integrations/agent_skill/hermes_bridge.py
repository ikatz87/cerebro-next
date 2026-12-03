"""Run only with the owner's existing, trusted Hermes interpreter and source."""

from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import sys


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':')).encode()).hexdigest()


def inspect_config(profile):
    import hermes_yaml
    from hermes_constants import get_config_path, get_hermes_home
    if get_hermes_home().resolve() != profile or get_config_path().resolve() != profile / 'config.yaml':
        raise ValueError('Hermes resolved a different profile/config path')
    raw = hermes_yaml.safe_load((profile / 'config.yaml').read_text()) or {}
    if not isinstance(raw, dict):
        raise ValueError('Config must be a mapping')
    skills = raw.get('skills', {})
    if not isinstance(skills, dict):
        raise ValueError('skills must be a mapping')
    auto = skills.get('auto_load')
    if auto is not None and (not isinstance(auto, list) or any(not isinstance(x, str) for x in auto)):
        raise ValueError('skills.auto_load must be a string list or null')
    other = deepcopy(raw)
    other_skills = other.get('skills', {})
    other_skills.pop('auto_load', None)
    if not other_skills:
        other.pop('skills', None)
    from hermes_cli.config import is_managed, load_config_readonly
    from hermes_cli.tools_config import _get_platform_tools
    from model_tools import _select_tool_names
    if is_managed():
        raise ValueError('Managed Hermes configuration is unsupported')
    config = load_config_readonly()
    selected = _get_platform_tools(config, 'cli', include_default_mcp_servers=False)
    tools = _select_tool_names(sorted(selected), (config.get('agent') or {}).get('disabled_toolsets'), True)
    if not {'skill_view', 'skills_list'} <= tools:
        raise ValueError('CLI selection must already expose skills_list and skill_view')
    return {'auto': {'exists': 'auto_load' in skills, 'value': auto},
            'other_sha256': digest(other), 'config_sha256': hashlib.sha256((profile / 'config.yaml').read_bytes()).hexdigest(),
            'selected_skill_tools': sorted({'skills_list', 'skill_view'} & tools)}


def execute(request):
    profile = Path(request['profile'])
    before = inspect_config(profile)
    if request['action'] == 'inspect':
        return before
    if request['action'] == 'set_auto':
        if before['auto'] != request['expected']:
            raise ValueError('skills.auto_load changed concurrently')
        from hermes_cli.config import set_config_value, unset_config_value
        target = request['value']
        if before['auto'] == target:
            return before
        if target['exists']:
            if target['value'] is None:
                # CLI set cannot reliably preserve explicit null for list-typed keys.
                raise ValueError('Explicit null auto_load is unsupported for restoration')
            set_config_value('skills.auto_load', json.dumps(target['value']))
        else:
            unset_config_value('skills.auto_load')
        after = inspect_config(profile)
        if after['auto'] != target or after['other_sha256'] != before['other_sha256']:
            raise ValueError('Hermes config API changed unexpected configuration')
        return after
    if request['action'] != 'verify':
        raise ValueError('Unknown bridge action')
    from tools.skills_tool import _find_all_skills, skill_view
    from agent.skill_commands import build_auto_load_prompt
    matches = [s for s in _find_all_skills() if s.get('name') == 'cerebro-agent']
    if len(matches) != 1:
        raise ValueError('Skill is missing, disabled, duplicated or shadowed')
    loaded = json.loads(skill_view('cerebro-agent', preprocess=False))
    skill = profile / 'skills/cerebro-agent'
    if not loaded.get('success') or Path(loaded.get('skill_dir', '')).resolve() != skill:
        raise ValueError('skill_view did not resolve the managed profile skill')
    if 'cerebro-agent' not in (before['auto']['value'] or []):
        raise ValueError('Managed skill is not configured for automatic loading')
    # Render only our pinned package. Rendering unrelated auto-loaded skills can
    # execute their inline-shell preprocessing; a temporary home is not a sandbox.
    prompt, names, missing = build_auto_load_prompt(
        user_config={'skills': {'auto_load': ['cerebro-agent']}}, home_override=profile)
    if names != ['cerebro-agent'] or missing:
        raise ValueError('Managed auto-load failed')
    content = loaded['content'].strip()
    if not content or content not in prompt:
        raise ValueError('Full main skill was not preloaded before inference')
    for path in (skill / 'references/modules').glob('*.md'):
        if path.read_text().strip() in prompt:
            raise ValueError('Module contents were eagerly injected')
        ref = json.loads(skill_view('cerebro-agent', file_path='references/modules/' + path.name,
                                    preprocess=False))
        if not ref.get('success') or ref.get('content', '').strip() != path.read_text().strip():
            raise ValueError('Progressive nested reference could not be loaded')
    return dict(before, discovery=True, main_preloaded=True, nested_references=12,
                module_contents_preloaded=False, inference='not_tested',
                essential_policy='present_in_ordinary_cli_prompt', mcp_permissions='not_inferred')


def main():
    request = json.load(sys.stdin)
    source = Path(request['source'])
    sys.path.insert(0, str(source))
    os.environ['HERMES_HOME'] = request['profile']
    os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
    try:
        with redirect_stdout(io.StringIO()):
            result = execute(request)
        print(json.dumps({'ok': True, 'data': result}))
    except (Exception, SystemExit):
        # Never echo configuration, secrets or arbitrary upstream exception diagnostics.
        print(json.dumps({'ok': False, 'error': 'Hermes bridge check failed; inspect the selected profile locally.'}))
        sys.exit(1)


if __name__ == '__main__':
    main()
