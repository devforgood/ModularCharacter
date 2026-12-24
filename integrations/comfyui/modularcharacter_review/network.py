"""Which address is this computer's own. Standard library only."""
from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit


def is_loopback(address: str | None) -> bool:
    """Whether an address is this computer's own. A name is not looked up."""
    if not address:
        return False
    try:
        found = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(found, "ipv4_mapped", None)
    return (mapped or found).is_loopback


def host_name(value: str) -> str | None:
    """The host of a `Host` header or of an origin, without port and brackets."""
    try:
        return urlsplit("//" + value).hostname
    except ValueError:
        return None
