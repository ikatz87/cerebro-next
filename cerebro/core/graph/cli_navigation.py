"""Enrich public CLI nodes using the owner's declared retrieval operation."""

from functools import cache
from urllib.parse import quote

from cerebro.core.modules import module_cli_metadata
from cerebro.modules.names import public_name
from cerebro.core.profiles import ProfileError


def node_navigation():
    @cache
    def metadata(module_key):
        try:
            return module_cli_metadata(module_key).get("retrieval", {})
        except ProfileError as exc:
            if exc.code != "unknown_module":
                raise
            return {}

    def enrich(node, local_id, *, status=None):
        module, kind = node["module_key"], node["entity_type"]
        node["local_id"] = local_id
        node["reference"] = f"{module}:{kind}:{quote(str(local_id), safe='')}"
        retrieval = metadata(module).get(kind)
        if retrieval is None:
            return node
        arguments = [{"name": retrieval["argument"], "type": retrieval["type"], "value": local_id}]
        operation = {"command": [public_name(module), *retrieval["command"].split()], "arguments": arguments}
        if (status or node["status"]) == "soft_deleted" and retrieval.get("deleted_flag"):
            operation["flags"] = [retrieval["deleted_flag"]]
        node["retrieval"] = operation
        return node

    return enrich
