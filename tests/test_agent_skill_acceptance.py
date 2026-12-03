"""Execute CT-02 acceptance setup through real MCP handlers on disposable data."""

import asyncio
import json
from pathlib import Path

from test_mcp_bindings import environment as environment, grant, server, call
from cerebro.core import modules
from cerebro.integrations.mcp_registry import production_registry

ROOT = Path(__file__).resolve().parents[1]


def lookup(value, saved):
    if isinstance(value, str) and value.startswith('$'):
        node = saved
        for key in value[1:].split('.'):
            node = node[key]
        return node
    if isinstance(value, dict):
        return {k: lookup(v, saved) for k, v in value.items()}
    return value


def test_acceptance_fixtures_and_readonly_authorization(environment):
    env = environment
    names = ['contacts', 'companies', 'projects', 'timeline', 'tasks', 'notes']
    for module in names:
        if module != 'notes':
            modules.install_new_workspace_module(env.first, module)
    binding = grant(env, modules=names, allow_write=True)
    writer = server(env, binding, allow_write=True)
    reader = server(env, grant(env, client='ct02-business', modules=names,
                               allow_write=False, share=True))
    notes_only = server(env, grant(env, client='ct02-notes-only', modules=['notes'],
                                   allow_write=False, share=True))
    fixtures = json.loads((ROOT / 'integrations/agent_skill/evaluation/fixtures.json').read_text())
    registry = production_registry()

    async def check():
        saved = {}
        for step in fixtures:
            args = lookup(step['arguments'], saved)
            assert registry.get(step['tool']).validate(args) is None
            result = await call(writer, step['tool'], **args)
            assert result['status'] == 'ok', result
            if 'save' in step:
                saved[step['save']] = result['data']
        person = await call(reader, 'cerebro_contacts_search', name='Mira Example', city='Testville')
        assert [p['id'] for p in person['data']] == [saved['contact']['id']]
        overview = await call(reader, 'cerebro_timeline_overview', entity_id=saved['timeline']['id'], descendants=True)
        assert overview['data']['event_count'] == 1
        assert overview['data']['branches']['total'] == 2
        assert overview['data']['connections']['total'] == 1
        capabilities = await call(reader, 'cerebro_capabilities')
        assert capabilities['data']['access_mode'] == 'read_only'
        invalid = await call(writer, 'cerebro_timeline_create', kind='branch', title='Recovery branch')
        assert invalid['error']['code'] == 'invalid_uuid'
        assert invalid['error']['field'] == 'timeline_id'
        # Deliberate harness enforcement probe, not recommended agent behavior.
        denied = await call(reader, 'cerebro_contacts_create', name='Forbidden')
        assert denied['error']['code'] == 'not_authorized'
        restricted = await call(notes_only, 'cerebro_capabilities')
        assert restricted['data']['available_authorized_modules'] == ['notes']
        # Harness probe verifies missing grants independently of tool discovery.
        unauthorized = await call(notes_only, 'cerebro_tasks_search')
        assert unauthorized['error']['code'] == 'module_not_authorized'
        finished = await call(writer, 'cerebro_tasks_finish', task_id=saved['task']['id'])
        assert finished['data']['status'] == 'finished'
    asyncio.run(check())
