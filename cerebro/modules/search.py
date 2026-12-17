"""Adapt owner queries to bounded search summaries without reading domain storage."""

from collections.abc import Callable
from functools import partial


SEARCH_PREVIEW_LENGTH = 160


def search_provider(
    read: Callable, *, title="title", preview, query_parameter="query", **options,
):
    """Adapt the owner's bounded and ordered query to title and preview fields."""
    title_fields = (title,) if isinstance(title, str) else title
    preview_fields = (preview,) if isinstance(preview, str) else preview

    def search(root, query, limit):
        result = read(root, limit=limit, **{query_parameter: query}, **options)
        rows = result["items"] if isinstance(result, dict) else result
        return [
            {
                "id": row["id"],
                "title": " ".join(str(row[field]) for field in title_fields if row.get(field)),
                "preview": next((row[field] for field in preview_fields if row.get(field)), ""),
            }
            for row in rows
        ]

    return search


name_search = partial(search_provider, title="name", query_parameter="name")
