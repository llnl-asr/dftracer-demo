"""Blazar leases: N bare metal hosts plus a floating IP for the hub."""

from __future__ import annotations

import json
import time
from datetime import timedelta

from . import client as http
from .config import ChameleonError, Site
from .resources import MAX_LEASE_HOURS, format_time, now, parse_time

ENDED_STATUSES = {"TERMINATED", "ERROR", "DELETED"}


def host_reservation(node_type: str, count: int) -> dict:
    return {
        "resource_type": "physical:host",
        "min": count,
        "max": count,
        "hypervisor_properties": "",
        # Blazar expects a JSON-encoded string, and "==" here returns a 500.
        "resource_properties": json.dumps(["=", "$node_type", node_type]),
    }


def public_network_id(site: Site) -> str:
    networks = http.client(site).get("network", "/networks", params={"name": "public"})["networks"]
    if not networks:
        raise ChameleonError(f"{site.name}: no network named 'public'", "http")
    return networks[0]["id"]


def lease_body(site: Site, name: str, node_type: str, count: int, hours: float) -> dict:
    if hours > MAX_LEASE_HOURS:
        raise ChameleonError(f"{hours}h exceeds the {MAX_LEASE_HOURS}h bare metal limit", "policy")
    return {
        "name": name,
        "start_date": "now",
        "end_date": format_time(now() + timedelta(hours=hours)),
        "reservations": [
            host_reservation(node_type, count),
            {"resource_type": "virtual:floatingip", "network_id": public_network_id(site), "amount": 1},
        ],
        "events": [],
    }


def list_leases(site: Site) -> list[dict]:
    return http.client(site).get("reservation", "/leases")["leases"]


def get_lease(site: Site, lease_id: str) -> dict:
    return http.client(site).get("reservation", f"/leases/{lease_id}")["lease"]


def create(site: Site, body: dict) -> dict:
    if any(l.get("name") == body["name"] and l.get("status") not in ENDED_STATUSES for l in list_leases(site)):
        raise ChameleonError(f"a live lease named {body['name']!r} already exists at {site.name}", "input")
    return http.client(site).request("POST", "reservation", "/leases", json=body)["lease"]


def wait_active(site: Site, lease_id: str, timeout_s: int = 900, log=print) -> dict:
    """Poll until ACTIVE. A lease starting now stays PENDING or STARTING briefly."""
    deadline = time.monotonic() + timeout_s
    last = None
    while True:
        lease = get_lease(site, lease_id)
        status = lease.get("status")
        if status != last:
            log(f"  lease {lease.get('name')}: {status}")
            last = status
        if status == "ACTIVE":
            return lease
        if status in ENDED_STATUSES:
            raise ChameleonError(f"lease {lease_id} is {status}", "http")
        if time.monotonic() > deadline:
            raise ChameleonError(f"lease {lease_id} still {status} after {timeout_s}s", "http")
        time.sleep(15)


def reservation_ids(lease: dict) -> dict[str, str]:
    return {r.get("resource_type"): r.get("id") for r in lease.get("reservations", [])}


def extend(site: Site, lease_id: str, hours: float) -> dict:
    """Move the end date later. Chameleon refuses if any reserved host or floating IP is booked
    by someone else in the added time ("Not enough ... available"): try fewer hours."""
    lease = get_lease(site, lease_id)
    new_end = parse_time(lease["end_date"]) + timedelta(hours=hours)
    if (new_end - now()) > timedelta(hours=MAX_LEASE_HOURS):
        raise ChameleonError(f"new end {format_time(new_end)} is over {MAX_LEASE_HOURS}h from now", "policy")
    try:
        return http.client(site).request("PUT", "reservation", f"/leases/{lease_id}",
                                         json={"end_date": format_time(new_end)})["lease"]
    except ChameleonError as e:
        if "available" in str(e):
            raise ChameleonError(f"{e} -- the added time is already booked by others; try fewer hours", "policy") from e
        raise


def delete(site: Site, lease_id: str) -> None:
    http.client(site).request("DELETE", "reservation", f"/leases/{lease_id}")
