"""Find this computer's address inside the user's private Tailscale network."""

from __future__ import annotations

import ipaddress
import socket

import psutil


NETWORK = ipaddress.ip_network("100.64.0.0/10")


def is_tailscale(address: str) -> bool:
    try:
        return ipaddress.ip_address(address) in NETWORK
    except ValueError:
        return False


def tailscale_address(interfaces=psutil.net_if_addrs) -> str | None:
    """Some internet providers use the same range, so the adapter's name must also match."""
    for name, addresses in interfaces().items():
        if "tailscale" not in name.casefold():
            continue
        for item in addresses:
            if item.family == socket.AF_INET and is_tailscale(item.address):
                return item.address
    return None
