"""A6-R2 endpoint grants apply to nested calls before source hydration."""

import asyncio
import json

from test_mcp_bindings import environment, grant, server, call  # noqa: F401, F811
from cerebro.core import modules
from cerebro.module_sdk import Graph
from cerebro.modules import contacts
from cerebro.modules.timeline import service


def test_timeline_only_overview_never_discloses_ungranted_contact(environment):  # noqa: F811
    env = environment
    for module in ('timeline', 'contacts'):
        modules.install_new_workspace_module(env.first, module)
    timeline = service.create(env.first, kind='timeline', title='Allowed history')
    contact = contacts.create_contact(env.first, name='RestrictedContact', surname='NotGranted')
    reference = f"contacts:contact:{contact['id']}"
    Graph(env.first).relate(timeline['entity_ref'], reference, 'RELATED_TO')
    binding = grant(env, modules=['timeline'])
    instance = server(env, binding)
    for name in ('overview', 'context'):
        result = asyncio.run(call(instance, f'cerebro_timeline_{name}', entity_id=timeline['id']))
        assert result['status'] == 'ok'
        encoded = json.dumps(result)
        assert 'RestrictedContact' not in encoded
        assert reference not in encoded
        connections = result['data']['connections'] if name == 'overview' else result['data']
        assert connections['total'] == 0
        assert connections['items'] == []
        assert connections['entities'] == {}
