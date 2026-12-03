"""Real MCP validation, literal search, pagination and compact permission contracts."""

import asyncio
import json

from test_mcp_bindings import environment as environment, grant, server, call, discover
from cerebro.application.operations import Parameter
from cerebro.core import modules
from cerebro.integrations import mcp_bindings
from cerebro.modules import contacts
from cerebro.modules.notes import service as notes
from cerebro.native_tools import NativeToolEngine


def invoke(instance, name, /, **args):
    return asyncio.run(call(instance, name, **args))


def test_capabilities_survive_unavailable_modules_and_are_compact(environment):
    env = environment
    binding = grant(env)
    instance = server(env, binding)
    modules.set_module_enabled(env.first, 'notes', False)
    names = {tool.name for tool in asyncio.run(discover(instance))}
    assert 'cerebro_capabilities' in names
    assert 'cerebro_notes_get' not in names
    result = invoke(instance, 'cerebro_capabilities')
    assert result['data']['access_mode'] == 'read_only'
    assert result['data']['authorized_modules'] == ['notes']
    assert result['data']['available_authorized_modules'] == []
    assert len(json.dumps(result, ensure_ascii=False).encode()) < 2048
    assert len(instance.create_initialization_options().instructions.split()) < 100
    mcp_bindings.revoke(env.prefix, binding['id'])
    assert invoke(instance, 'cerebro_capabilities')['error']['code'] == 'binding_invalid'


def test_effect_denial_precedes_bad_arguments_and_direct_module_denial(environment):
    env = environment
    instance = server(env, grant(env))
    result = invoke(instance, 'cerebro_notes_create', bad='malformed')
    assert result['error']['code'] == 'not_authorized'
    assert result['error']['retryability'] == 'never'
    assert 'Do not retry' in result['error']['message']
    result = invoke(instance, 'cerebro_tasks_create', bad='malformed')
    assert result['error']['code'] == 'module_not_authorized'
    assert result['error']['retryability'] == 'never'


def test_contacts_literal_full_names_and_readonly_listing(environment):
    env = environment
    modules.install_new_workspace_module(env.first, 'contacts')
    a = contacts.create_contact(env.first, name='Ana', surname='Petrović', city='Novi Sad',
                                email='ana@example.org', phone='+381 64 123-456')
    b = contacts.create_contact(env.first, name='Ana', surname='Other')
    instance = server(env, grant(env, modules=['contacts']))
    for filters in ({'query':'ANA PETROVIĆ'}, {'name':'Ana Petrović'},
                    {'query':'Ana Petrović', 'city':'Novi Sad'},
                    {'first_name':'Ana', 'surname':'PETROVIĆ'},
                    {'phone':'38164123456'}, {'email':'ANA@EXAMPLE.ORG'}):
        result = invoke(instance, 'cerebro_contacts_search', **filters)
        assert [item['id'] for item in result['data']] == [a['id']]
        assert [item['id'] for item in contacts.find_contacts(env.first, **filters)] == [a['id']]
    # Listing reads stable pages through the read-only service, without fabricated queries.
    first = invoke(instance, 'cerebro_contacts_overview', detail='list', limit=1)['data']
    second = invoke(instance, 'cerebro_contacts_overview', detail='list', limit=1, offset=first['next_offset'])['data']
    assert first['total'] == 2 and first['items'][0]['id'] == a['id']
    assert second['items'][0]['id'] == b['id'] and second['next_offset'] is None
    assert contacts.find_contacts(env.first, query='Ana Petrovic')[0]['id'] == a['id']


def test_timeline_conditional_errors_and_historical_creation(environment):
    env = environment
    modules.install_new_workspace_module(env.first, 'timeline')
    instance = server(env, grant(env, modules=['timeline'], allow_write=True), allow_write=True)
    missing = invoke(instance, 'cerebro_timeline_create', kind='branch', title='Branch')
    assert missing['error']['field'] == 'timeline_id'
    assert missing['error']['retryability'] == 'after_correction'
    owner = invoke(instance, 'cerebro_timeline_create', kind='timeline', title='History')['data']
    missing = invoke(instance, 'cerebro_timeline_create', kind='event', title='Event', timeline_id=owner['id'])
    assert missing['error']['field'] == 'occurred_at'
    branch = invoke(instance, 'cerebro_timeline_create', kind='branch', title='Branch', timeline_id=owner['id'])['data']
    event = invoke(instance, 'cerebro_timeline_create', kind='event', title='Past', timeline_id=owner['id'],
                   branch_id=branch['id'], occurred_at='1900-01-01')
    assert event['data']['occurred_at'] == '1900-01-01'
    bad = invoke(instance, 'cerebro_timeline_create', kind='branch', title='Bad', timeline_id=owner['id'], occurred_at='1900-01-01')
    assert bad['error']['field'] == 'occurred_at'


def test_notes_listing_atomic_append_lifecycle_native_remains_frozen(environment):
    env = environment
    instance = server(env, grant(env, allow_write=True), allow_write=True)
    note = notes.create_note(env.first, title='Concurrent', content='Original')
    async def append_both():
        return await asyncio.gather(*(call(instance, "cerebro_notes_update", note_id=note["id"], append=text)
                                      for text in ("First addition", "Second addition")))
    results = asyncio.run(append_both())
    assert all(result['status'] == 'ok' for result in results)
    content = invoke(instance, 'cerebro_notes_get', note_id=note['id'])['data']['content']
    assert all(fragment in content for fragment in ('Original', 'First addition', 'Second addition'))
    assert invoke(instance, 'cerebro_notes_search')['data']['matching_count'] == 1
    assert invoke(instance, 'cerebro_notes_lifecycle', note_id=note['id'], action='delete')['status'] == 'ok'
    assert invoke(instance, 'cerebro_notes_search')['data']['matching_count'] == 0
    assert invoke(instance, 'cerebro_notes_lifecycle', note_id=note['id'], action='restore')['status'] == 'ok'
    native = NativeToolEngine(env.first)
    assert len(native.list_tools()) == 95
    assert native.get_tool('cerebro_notes_lifecycle') is None
    assert native.get_tool('cerebro_assets_save') is None
    assert native.get_tool('cerebro_notes_search').input_schema['required'] == ['query']


def test_structured_parameter_validation():
    value = Parameter('object', 'Structured field.', properties={
        'amount': Parameter('number', 'Finite positive amount.', minimum=0),
        'names': Parameter('array', 'Names.', items=Parameter('string', 'Name.', min_length=1))}, required=('amount',))
    assert value.accepts({'amount':1.2, 'names':['A']})
    assert not value.accepts({'amount':float('nan')})
    assert not value.accepts({'amount':True})
    assert not value.accepts({'names':['A']})
    assert not value.accepts({'amount':1, 'unknown':2})
    assert not value.accepts({'amount':1, 'names':[None]})
    assert value.schema()['additionalProperties'] is False


def test_validation_keeps_field_and_exact_correction(environment):
    env = environment
    modules.install_new_workspace_module(env.first, 'bills')
    instance = server(env, grant(env, modules=['bills'], allow_write=True), allow_write=True)
    for arguments, field in (({'amount':'1.234', 'currency':'EUR', 'amount_kind':'confirmed'}, 'amount'),
                             ({'due_date':'2026-99-99'}, 'due_date')):
        result = invoke(instance, 'cerebro_bills_create', name='Invalid input', **arguments)
        assert result['error']['field'] == field
        assert result['error']['retryability'] == 'after_correction'
        assert result['error']['recovery']
