"""Offline HTTP and HTTPS URL validation for workspace records."""

import re
import unicodedata
from urllib.parse import urlsplit

from cerebro.module_sdk import ModuleError

_HOST = re.compile(r"[a-zA-Z0-9_](?:[a-zA-Z0-9_-]*[a-zA-Z0-9_])?", re.ASCII)
_BAD_ESCAPE = re.compile(r"%(?![0-9a-fA-F]{2})")


def validate_web_url(value):
    try:
        if (not value or any(char.isspace() or unicodedata.category(char) in {"Cc", "Cs"}
                             or char in '<>"{}|\\^\x60' for char in value)
                or _BAD_ESCAPE.search(value)):
            raise ValueError
        parsed = urlsplit(value)
        authority = parsed.netloc.rsplit("@", 1)[-1]
        host = parsed.hostname
        if (parsed.scheme not in {"http", "https"} or not host or parsed.netloc.count("@") > 1
                or (parsed.port is None and authority.endswith(":"))):
            raise ValueError
        if authority.startswith("["):
            if not re.fullmatch(r"\[[^\[\]]+\](?::[0-9]+)?", authority):
                raise ValueError
        else:
            labels = host.removesuffix(".").split(".")
            if any(not _HOST.fullmatch(label.encode("idna").decode("ascii")) for label in labels):
                raise ValueError
    except ValueError as exc:
        raise ModuleError("Use a valid HTTP or HTTPS URL with a host, such as https://example.org/docs.",
                          "invalid_url") from exc
    return value
