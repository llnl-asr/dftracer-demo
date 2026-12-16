"""Nova and Neutron: images, security groups, bare metal servers and floating IPs."""

from __future__ import annotations

import base64
import time

from . import client as http
from .config import ChameleonError, Site

BUILDING = {"BUILD", "REBUILD"}

# Ingress the hub needs from outside: SSH for debugging, HTTP/HTTPS for JupyterHub.
PUBLIC_TCP_PORTS = (22, 80, 443)


def _one(items: list[dict], kind: str, name: str, site: Site) -> dict:
    if len(items) != 1:
        raise ChameleonError(f"{site.name}: expected one {kind} named {name!r}, found {len(items)}", "input")
    return items[0]


def image_id(site: Site, name: str) -> str:
    images = http.client(site).get("image", "/images", params={"name": name, "status": "active"})["images"]
    return _one(images, "active image", name, site)["id"]


def flavor_id(site: Site, name: str = "baremetal") -> str:
    flavors = http.client(site).get("compute", "/flavors")["flavors"]
    return _one([f for f in flavors if f.get("name") == name], "flavor", name, site)["id"]


def network_id(site: Site, name: str = "sharednet1") -> str:
    return _one(http.client(site).get("network", "/networks", params={"name": name})["networks"], "network", name, site)["id"]


# --- security group -------------------------------------------------------------

def ensure_security_group(site: Site, name: str) -> str:
    """A group open to the hub's public ports and to all traffic between cluster members.

    Kubernetes needs the API (6443), kubelet (10250), flannel VXLAN (8472/udp) and the
    image registry (5000) between nodes; allowing the group itself covers them all.
    """
    session = http.client(site)
    existing = session.get("network", "/security-groups", params={"name": name, "project_id": session.project_id})["security_groups"]
    if existing:
        return existing[0]["id"]
    group = session.request("POST", "network", "/security-groups", json={"security_group": {"name": name, "description": "DFTracer JupyterHub cluster"}})["security_group"]
    rules = [{"protocol": "tcp", "port_range_min": p, "port_range_max": p, "remote_ip_prefix": "0.0.0.0/0"} for p in PUBLIC_TCP_PORTS]
    rules.append({"protocol": "icmp", "remote_ip_prefix": "0.0.0.0/0"})
    rules.append({"remote_group_id": group["id"]})  # every protocol between members
    for rule in rules:
        session.request("POST", "network", "/security-group-rules", json={"security_group_rule": {"security_group_id": group["id"], "direction": "ingress", "ethertype": "IPv4", **rule}})
    return group["id"]


def delete_security_group(site: Site, group_id: str) -> None:
    http.client(site).request("DELETE", "network", f"/security-groups/{group_id}")


# --- servers --------------------------------------------------------------------

def server_body(name: str, image: str, flavor: str, network: str, reservation_id: str, user_data: str, key_name: str | None, security_group: str | None, count: int = 1) -> dict:
    server = {
        "name": name,
        "imageRef": image,
        "flavorRef": flavor,
        "networks": [{"uuid": network}],
        "min_count": count,
        "max_count": count,
        "user_data": base64.b64encode(user_data.encode()).decode(),
    }
    if key_name:
        server["key_name"] = key_name
    if security_group:
        server["security_groups"] = [{"name": security_group}]
    return {"server": server, "os:scheduler_hints": {"reservation": reservation_id}}


def ensure_keypair(site: Site, name: str, public_key: str) -> str:
    """Register a public key under this name at the site, unless it is already there.
    Returns "exists" or "created"; a different key under the same name is an error."""
    existing = {k["keypair"]["name"]: k["keypair"] for k in http.client(site).get("compute", "/os-keypairs").get("keypairs", [])}
    if name in existing:
        if existing[name].get("public_key", "").split()[:2] != public_key.split()[:2]:
            raise ChameleonError(f"{site.name} already has a different key pair named {name!r}", "input")
        return "exists"
    http.client(site).request("POST", "compute", "/os-keypairs", json={"keypair": {"name": name, "public_key": public_key.strip()}})
    return "created"


def launch(site: Site, body: dict) -> str:
    """Create servers. With count > 1 Nova returns only the first ID: list by name to find the rest."""
    created = http.client(site).request("POST", "compute", "/servers", json=body)
    return created["server"]["id"]


def get_server(site: Site, server_id: str) -> dict:
    return http.client(site).get("compute", f"/servers/{server_id}")["server"]


def servers_named(site: Site, prefix: str) -> list[dict]:
    servers = http.client(site).get("compute", "/servers/detail", params={"name": f"^{prefix}"})["servers"]
    return [s for s in servers if s.get("name", "").startswith(prefix)]


def fixed_ip(server: dict) -> str | None:
    for entries in (server.get("addresses") or {}).values():
        for a in entries:
            if a.get("OS-EXT-IPS:type", "fixed") == "fixed" and a.get("version", 4) == 4:
                return a.get("addr")
    return None


def wait_for(site: Site, server_id: str, want: str, timeout_s: int, log=print) -> dict:
    """Poll a server until it has an address ('address') or is ACTIVE ('active')."""
    deadline = time.monotonic() + timeout_s
    last = None
    while True:
        server = get_server(site, server_id)
        status = server.get("status")
        if status != last:
            log(f"  {server.get('name')}: {status}")
            last = status
        if status == "ERROR":
            raise ChameleonError(f"{server.get('name')} failed: {(server.get('fault') or {}).get('message')}", "http")
        if want == "address" and fixed_ip(server):
            return server
        if want == "active" and status == "ACTIVE":
            return server
        if time.monotonic() > deadline:
            raise ChameleonError(f"{server.get('name')} still {status} after {timeout_s}s", "http")
        time.sleep(20)


def delete_server(site: Site, server_id: str) -> None:
    http.client(site).request("DELETE", "compute", f"/servers/{server_id}")


# --- floating IPs ---------------------------------------------------------------

def reserved_floating_ip(site: Site, reservation_id: str) -> dict:
    """The floating IP Blazar created for a virtual:floatingip reservation (tagged with its ID)."""
    session = http.client(site)
    ips = session.get("network", "/floatingips", params={"tags": f"reservation:{reservation_id}"})["floatingips"]
    if not ips:
        raise ChameleonError(f"{site.name}: no floating IP tagged reservation:{reservation_id} yet", "http")
    return ips[0]


def attach_floating_ip(site: Site, floating_ip_id: str, server_id: str) -> None:
    session = http.client(site)
    ports = session.get("network", "/ports", params={"device_id": server_id})["ports"]
    port = _one(ports, "port on server", server_id, site)
    session.request("PUT", "network", f"/floatingips/{floating_ip_id}", json={"floatingip": {"port_id": port["id"]}})
