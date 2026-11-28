"""Add Graph references at explicitly selected native response locations."""

from functools import wraps
from urllib.parse import quote


def entity_references(handler, module, entity_type, *, paths=((),)):
    """Decorate only entity records, lists, or pages selected by the operation."""
    def annotate(value):
        if isinstance(value, list):
            return [annotate(item) for item in value]
        if not isinstance(value, dict):
            return value
        result = dict(value)
        if "id" in result:
            encoded = quote(str(result["id"]), safe="._~@+-")
            result["entity_ref"] = f"{module}:{entity_type}:{encoded}"
        elif "items" in result:
            result["items"] = annotate(result["items"])
        return result

    def at_path(value, path):
        if not path:
            return annotate(value)
        if isinstance(value, dict) and path[0] in value:
            return {**value, path[0]: at_path(value[path[0]], path[1:])}
        return value

    @wraps(handler)
    def call(*args, **kwargs):
        result = handler(*args, **kwargs)
        for path in paths:
            result = at_path(result, path)
        return result
    return call
