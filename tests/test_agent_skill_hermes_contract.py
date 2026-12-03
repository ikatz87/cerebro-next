"""Execute pinned upstream function bodies with isolated dependency seams, no LLM.

This is not a full installed-Hermes runtime test. Set CT02_HERMES_SOURCE to the
read-only audited source snapshot; absent source is explicitly skipped.
"""

import ast
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import sys
from types import ModuleType, SimpleNamespace
from typing import Any, Optional

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = json.loads((ROOT / 'integrations/agent_skill/hermes-contract.json').read_text())


@pytest.fixture
def source():
    path = os.environ.get('CT02_HERMES_SOURCE')
    if not path:
        pytest.skip('Pinned upstream source unavailable; set CT02_HERMES_SOURCE')
    root = Path(path)
    for name, digest in CONTRACT['files'].items():
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest
    return root


def functions(source, name, selected, **globals_):
    tree = ast.parse((source / name).read_text())
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in selected]
    assert {n.name for n in nodes} == set(selected)
    namespace = dict(Any=Any, Optional=Optional, Path=Path, os=os, json=json,
                     logger=logging.getLogger('ct02-test'), **globals_)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source / name), 'exec'), namespace)
    return namespace


def stub(monkeypatch, name, **attributes):
    module = ModuleType(name)
    vars(module).update(attributes)
    monkeypatch.setitem(sys.modules, name, module)
    return module


def test_discovery_index_does_not_inject_skill_body(source, monkeypatch):
    stub(monkeypatch, 'agent.oneshot_footprint', ONESHOT_SKILLS_LOAD_GUIDANCE='',
         is_single_query_session=lambda: False)
    render = functions(source, 'agent/prompt_builder.py', ['_render_skills_index'])['_render_skills_index']
    index = render({'local': [('cerebro-agent', 'Retrieve Cerebro records')]}, {}, None, {'skill_view'})
    assert 'cerebro-agent' in index
    assert 'Require write in `effects`' not in index
    assert 'skills.auto_load' not in index


def test_nested_support_directories_are_not_indexed(source, tmp_path):
    utils = functions(source, 'agent/skill_utils.py', ['iter_skill_index_files'],
                      EXCLUDED_SKILL_DIRS=frozenset({'.git'}),
                      SKILL_SUPPORT_DIRS=frozenset({'references', 'templates', 'assets', 'scripts'}))
    skill = tmp_path / 'skills/cerebro-agent'
    shutil.copytree(ROOT / 'docs/skills/cerebro-agent', skill)
    (skill / 'references/modules/SKILL.md').write_text('Do not index support')
    result = list(utils['iter_skill_index_files'](tmp_path / 'skills', 'SKILL.md'))
    assert result == [skill / 'SKILL.md']


@pytest.fixture
def upstream_prompt(source, monkeypatch, tmp_path):
    profile = tmp_path / 'profile'
    skill = profile / 'skills/cerebro-agent'
    shutil.copytree(ROOT / 'docs/skills/cerebro-agent', skill)
    stub(monkeypatch, 'hermes_constants', set_hermes_home_override=lambda path: path,
         reset_hermes_home_override=lambda token: None)
    stub(monkeypatch, 'tools.skills_tool', _skills_dir=lambda: profile / 'skills')
    config = {'skills': {'auto_load': ['cerebro-agent']}}
    stub(monkeypatch, 'hermes_cli.config', load_config_readonly=lambda: config)
    linked = functions(source, 'tools/skills_tool.py', ['_skill_linked_files'],
                       _LINKED_FILE_SPECS=(('references', ['*.md'], False, False),))['_skill_linked_files']
    opened = []

    def load(name, task_id=None):
        opened.append(name)
        if name != 'cerebro-agent':
            return None
        return (dict(name=name, content=(skill / 'SKILL.md').read_text(),
                     linked_files=linked(skill)), skill, name)

    commands = functions(source, 'agent/skill_commands.py',
                         ['_load_skill_blocks', 'resolve_auto_load_skills', 'build_auto_load_prompt',
                          '_render_skill_block', '_build_skill_message', '_supporting_files', '_setup_note'],
                         _load_skill_payload=load, _disabled_skill_names=lambda: set(),
                         _SKILL_DIR_NOTE='Isolated directory note',
                         preprocess_skill_content=lambda text, *args, **kwargs: text,
                         _load_skills_config=lambda: {}, _inject_skill_config=lambda loaded, parts: None)
    stub(monkeypatch, 'agent.skill_commands', build_auto_load_prompt=commands['build_auto_load_prompt'])
    system = functions(source, 'agent/system_prompt.py', ['_auto_load_parts'],
                       _agent_home=lambda agent: profile, is_truthy_value=lambda x: str(x).lower() in {'1', 'true', 'yes'})
    agent = SimpleNamespace(valid_tool_names={'skills_list', 'skill_view'}, skip_context_files=False,
                            session_id=None)
    return system, commands, config, agent, skill, opened


def test_full_main_preloaded_once_references_are_progressive(upstream_prompt):
    system, _, _, agent, skill, opened = upstream_prompt
    prompt = '\n'.join(system['_auto_load_parts'](agent))
    assert (skill / 'SKILL.md').read_text().strip() in prompt
    assert opened == ['cerebro-agent']
    for reference in (skill / 'references/modules').glob('*.md'):
        assert reference.read_text().strip() not in prompt
    assert system['_auto_load_parts'](agent) == [prompt]
    assert opened == ['cerebro-agent']


@pytest.mark.parametrize('gate', ['ignore_rules', 'no_skills_tools', 'skip_context'])
def test_host_gates_skip_preload_not_guaranteed_by_discovery(upstream_prompt, monkeypatch, gate):
    system, _, _, agent, _, opened = upstream_prompt
    if gate == 'ignore_rules':
        monkeypatch.setenv('HERMES_IGNORE_RULES', 'true')
    elif gate == 'no_skills_tools':
        agent.valid_tool_names = set()
    else:
        agent.skip_context_files = True
    assert system['_auto_load_parts'](agent) == []
    assert opened == []


def test_disabled_skill_is_reported_missing(upstream_prompt):
    _, commands, _, _, _, _ = upstream_prompt
    commands['_disabled_skill_names'] = lambda: {'cerebro-agent'}
    prompt, loaded, missing = commands['build_auto_load_prompt']()
    assert prompt == '' and loaded == [] and missing == ['cerebro-agent']


def test_missing_or_malformed_auto_load_does_not_load(upstream_prompt):
    _, commands, config, _, _, opened = upstream_prompt
    config['skills']['auto_load'] = 'cerebro-agent'
    assert commands['build_auto_load_prompt']() == ('', [], [])
    assert opened == []


def test_actual_bridge_noop_does_not_unset_absent_key(monkeypatch, tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location('ct02_bridge', ROOT / 'integrations/agent_skill/hermes_bridge.py')
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    before = {'auto': {'exists': False, 'value': None}}
    monkeypatch.setattr(bridge, 'inspect_config', lambda profile: before)

    def fail_unset(*args):
        raise AssertionError('Hermes unset of an absent key would fail')

    stub(monkeypatch, 'hermes_cli.config', set_config_value=fail_unset, unset_config_value=fail_unset)
    assert bridge.execute({'profile': str(tmp_path), 'action': 'set_auto',
                           'expected': before['auto'], 'value': before['auto']}) == before


def test_probe_only_renders_managed_skill_not_unrelated_autoload(upstream_prompt):
    _, commands, config, _, _, opened = upstream_prompt
    config['skills']['auto_load'].append('unrelated-inline-shell')
    prompt, loaded, missing = commands['build_auto_load_prompt'](
        user_config={'skills': {'auto_load': ['cerebro-agent']}})
    assert loaded == ['cerebro-agent'] and missing == []
    assert opened == ['cerebro-agent']
    assert 'unrelated-inline-shell' not in prompt
