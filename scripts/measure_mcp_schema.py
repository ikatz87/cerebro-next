"""Measure compact SDK MCP tools/list bytes in disposable registered workspaces."""

import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cerebro.core import modules, workspaces  # noqa: E402
from cerebro.integrations import mcp_bindings, mcp_server  # noqa: E402


async def definitions(instance):
    result = await instance.get_request_handler('tools/list').handler(None, None)
    return result.model_dump(mode='json', by_alias=True, exclude_none=True)


def measure():
    with tempfile.TemporaryDirectory(prefix='a6-schema-') as temporary:
        base = Path(temporary)
        for key in ('HOME', 'XDG_CONFIG_HOME', 'XDG_STATE_HOME', 'XDG_DATA_HOME'):
            path = base / key.lower()
            path.mkdir(mode=0o700)
            os.environ[key] = str(path)
        os.environ.pop('HERMES_SKILLS_DIR', None)
        prefix, root = base / 'installation', base / 'workspace'
        prefix.mkdir(mode=0o700)
        receipt = prefix / 'next-installation.json'
        receipt.write_text(json.dumps({'prefix': str(prefix)}))
        receipt.chmod(0o600)
        root.mkdir(mode=0o700)
        workspaces.register('Measurement', root)
        default = ['assets', 'bills', 'calendar', 'companies', 'contacts', 'learning', 'links',
                   'notes', 'projects', 'shopping', 'tasks']
        for module in default:
            modules.install_new_workspace_module(root, module)
        binding = None
        output = {}
        scenarios = [('default_rw', default, True), ('default_ro', default, False),
                     ('timeline_rw', default + ['timeline'], True), ('timeline_ro', default + ['timeline'], False),
                     ('contacts_rw', ['contacts'], True), ('contacts_ro', ['contacts'], False),
                     ('timeline_only_ro', ['timeline'], False), ('notes_ro', ['notes'], False)]
        for name, grant, write in scenarios:
            if name == 'timeline_rw':
                modules.install_new_workspace_module(root, 'timeline')
            binding = mcp_bindings.authorize(prefix, root, 'schema-measurement', grant, allow_write=write,
                                            **({'identity': binding['id']} if binding else {}))
            instance = mcp_server.create_server(root, binding=binding, install_prefix=prefix, allow_write=write)
            data = asyncio.run(definitions(instance))
            payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            output[name] = {'tools': len(data['tools']), 'schema_bytes': len(payload)}
        return output


if __name__ == '__main__':
    print(json.dumps(measure(), indent=2))
