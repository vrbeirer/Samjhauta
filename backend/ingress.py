import os
from ipaddress import (
    IPv4Address,
    IPv4Network,
    IPv6Address,
    IPv6Network,
    ip_address,
    ip_network,
)
from urllib.parse import urlsplit

from starlette.requests import Request


def frontend_origins() -> list[str]:
    value = os.getenv("FRONTEND_ORIGIN", "").strip()
    if not value:
        return []
    origin = urlsplit(value)
    if (
        origin.scheme != "https"
        or not origin.hostname
        or origin.username is not None
        or origin.path not in ("", "/")
        or origin.query
        or origin.fragment
        or any(character.isspace() for character in value)
    ):
        raise RuntimeError("FRONTEND_ORIGIN must be one HTTPS origin.")
    return [f"https://{origin.netloc}"]


def trusted_ingress_networks() -> tuple[IPv4Network | IPv6Network, ...]:
    configured = os.getenv("TRUSTED_INGRESS_NETWORKS", "")
    networks = tuple(
        ip_network(value.strip()) for value in configured.split(",") if value.strip()
    )
    if any(network.prefixlen == 0 for network in networks):
        raise RuntimeError("Trusted ingress cannot include every address.")
    return networks


def client_ip(request: Request) -> IPv4Address | IPv6Address:
    address = ip_address(request.client.host if request.client else "")
    if isinstance(address, IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    if any(
        address in network
        for network in getattr(request.app.state, "trusted_ingress", ())
    ):
        values = request.headers.getlist("cf-connecting-ip")
        if len(values) != 1:
            raise ValueError("Trusted ingress must provide one client address.")
        address = ip_address(values[0])
        if isinstance(address, IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
    return address
