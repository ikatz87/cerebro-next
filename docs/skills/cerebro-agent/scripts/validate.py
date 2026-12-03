"""Audit CT-01 docs and run synthetic MCP traces without touching user state."""

import asyncio
from collections import Counter
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[4]
SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from cerebro.integrations.mcp_registry import production_registry  # noqa: E402


def field(value, path):
    for key in path.split('.'):
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def resolve(value, saved):
    if isinstance(value, str) and value.startswith('$'):
        return field(saved, value[1:])
    if isinstance(value, dict):
        return {key: resolve(item, saved) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve(item, saved) for item in value]
    return value


def audit():
    registry = production_registry()
    operations = registry.list()
    contract = json.loads((SKILL / 'references/contract.json').read_text())
    payload = [dict(name=o.name, group=o.group, effect=str(o.effect),
                    required_effects=sorted(map(str, o.required_effects)),
                    description=o.description, schema=o.schema()) for o in operations]
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                      separators=(',', ':')).encode()).hexdigest()
    assert len(operations) == contract['registry_count'] == 128
    default = [o for o in operations if o.group != 'timeline']
    assert len(default) == 119
    assert sum(o.effect == 'read' for o in default) == 53
    assert digest == contract['registry_sha256'], 'MCP contract drift: re-audit skill'
    subprocess.run(['git', 'cat-file', '-e', contract['application_source_commit'] + '^{commit}'],
                   cwd=REPO, check=True)
    names = {o.name for o in operations}
    inventory = (SKILL / 'references/tool-inventory.md').read_text()
    assert set(re.findall(r'cerebro_[a-z_]+', inventory)) == names
    measurements = []
    for path in sorted(SKILL.rglob('*.md')):
        content = path.read_text()
        unknown = set(re.findall(r'\bcerebro_[a-z_]+\b', content)) - names
        assert not unknown, (path, unknown)
        for target in re.findall(r'\]\(([^)]+)\)', content):
            if '://' not in target and not target.startswith('#'):
                assert (path.parent / target.split('#')[0]).exists(), (path, target)
        size = len(content.encode())
        measurements.append({'file': str(path.relative_to(SKILL)), 'words': len(content.split()),
                             'bytes': size, 'approx_tokens_utf8_div_4': (size + 3) // 4})
    return registry, measurements


async def run_traces(registry, root, prefix):
    from mcp.types import CallToolRequestParams
    from cerebro.integrations import mcp_bindings, mcp_server
    from cerebro.module_sdk import Graph

    names = sorted({o.group for o in registry.list()} - {'retrieval', 'capabilities'})
    binding = mcp_bindings.authorize(prefix, root, 'ct01-full', names, allow_write=True)
    full = mcp_server.create_server(root, binding=binding, install_prefix=prefix, allow_write=True)
    readonly = mcp_server.create_server(root, binding=binding, install_prefix=prefix)
    # A transport selection narrows the same binding, without changing persistent grants.
    notes_only = mcp_server.create_server(root, binding=binding, install_prefix=prefix, modules=['notes'])
    servers = dict(full=full, readonly=readonly, notes_only=notes_only)
    for key, count in [('full', 128), ('readonly', 59), ('notes_only', 6)]:
        result = await servers[key].get_request_handler('tools/list').handler(None, None)
        assert len(result.tools) == count, (key, len(result.tools))
        for tool in result.tools:
            assert tool.input_schema == registry.get(tool.name).schema()
    saved = {}
    results = Counter()
    traces = json.loads((SKILL / 'examples/traces.json').read_text())
    for index, step in enumerate(traces, 1):
        args = resolve(step['arguments'], saved)
        operation = registry.get(step['tool'])
        assert operation is not None, step['tool']
        problem = operation.validate(args)
        assert bool(problem) == bool(step.get('invalid_schema')), (index, step['case'], problem)
        fault = step.get('fault')
        assert fault in (None, 'graph_link_failure')
        scope = (patch.object(Graph, 'relate', side_effect=RuntimeError('Synthetic link interruption'))
                 if fault else nullcontext())
        with scope:
            response = await servers[step.get('server', 'full')].get_request_handler('tools/call').handler(
                None, CallToolRequestParams(name=step['tool'], arguments=args))
        result = response.structured_content
        assert json.loads(response.content[0].text) == result
        if 'error' in step:
            assert result['status'] != 'ok', (index, step['case'], result)
            assert result['error']['code'] == step['error'], (index, step['case'], result)
            if 'field' in step:
                assert result['error']['field'] == step['field']
            expected_retry = ('inspect_state' if fault else 'never' if step['error'] in
                              {'not_authorized', 'module_not_authorized'} else 'after_correction')
            assert result['error']['retryability'] == expected_retry
            results['expected_non_success'] += 1
            results['expected_rejections' if result['status'] == 'rejected'
                    else 'expected_partial_writes'] += 1
        else:
            assert result['status'] == 'ok', (index, step['case'], result)
            results['successful_calls'] += 1
        for key, expected in step.get('expect', {}).items():
            assert field(result, key) == resolve(expected, saved), (index, step['case'], key, result)
        if 'save' in step:
            saved[step['save']] = result['data']
        if 'save_error' in step:
            saved[step['save_error']] = result['data']
    # Verify recovery reused the committed identity; denied writes had no effect.
    contact = registry.get('cerebro_contacts_search').handler(root, name='Recovery Example')
    assert len(contact) == 1
    assert contact[0]['entity_ref'] == saved['partial']['entity_ref']
    note = registry.get('cerebro_notes_get').handler(root, note_id=saved['note']['id'])
    assert 'Must not appear.' not in note['content']
    return dict(results, total_calls=len(traces), discovered_full=128, discovered_readonly=59,
                discovered_notes_only=6)


def main():
    registry, measurements = audit()
    from cerebro.core import modules, workspaces

    with tempfile.TemporaryDirectory(prefix='ct01-synthetic-') as temp:
        base = Path(temp)
        isolated = {}
        for key in ('HOME', 'XDG_CONFIG_HOME', 'XDG_STATE_HOME', 'XDG_DATA_HOME'):
            path = base / key.lower()
            path.mkdir(mode=0o700)
            isolated[key] = str(path)
        with patch.dict(os.environ, isolated):
            os.environ.pop('HERMES_SKILLS_DIR', None)
            root, prefix = base / 'workspace', base / 'installation'
            root.mkdir(mode=0o700)
            prefix.mkdir(mode=0o700)
            receipt = prefix / 'next-installation.json'
            receipt.write_text(json.dumps({'prefix': str(prefix)}))
            receipt.chmod(0o600)
            workspaces.register('CT01 Synthetic', root)
            for name in sorted({o.group for o in registry.list()} - {'capabilities', 'retrieval'}):
                modules.install_new_workspace_module(root, name)
            result = asyncio.run(run_traces(registry, root, prefix))
    print(json.dumps({'contract': 'matched', 'traces': result, 'sizes': measurements}, indent=2))


if __name__ == '__main__':
    main()
