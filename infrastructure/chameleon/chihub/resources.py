"""What hardware exists, what is free when, and which node type is most available."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import client as http
from . import config
from .config import ChameleonError, Site

DATE_FORMAT = "%Y-%m-%d %H:%M"
MAX_LEASE_HOURS = 7 * 24  # bare metal
FLOATING_IP_SU_PER_HOUR = 1.0


def now() -> datetime:
    return datetime.now(timezone.utc)


def parse_time(value: str) -> datetime:
    """Parse 'now', 'YYYY-MM-DD HH:MM' or a Blazar timestamp. Naive values are UTC."""
    if value == "now":
        return now()
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ChameleonError(f"bad time {value!r}: expected 'now' or 'YYYY-MM-DD HH:MM' (UTC)", "input")
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed


def format_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime(DATE_FORMAT)


def overlaps(start_a: datetime, end_a: datetime, start_b: datetime, end_b: datetime) -> bool:
    return start_a < end_b and start_b < end_a


def su_per_node_hour(node_type: str) -> float:
    """Upper-bound hourly rate, from the Chameleon FAQ."""
    if node_type.startswith("gpu_a100"):
        return 16.0
    if node_type.startswith("compute_"):
        return 1.0
    return 2.0


def estimate_su(node_type: str, count: int, hours: float, floating_ips: int = 1) -> float:
    return round((su_per_node_hour(node_type) * count + floating_ips * FLOATING_IP_SU_PER_HOUR) * hours, 2)


def node_types(site: Site) -> dict[str, dict]:
    """Node type -> {architecture, processor, threads, memory, gpu}, from the public reference API."""
    nodes = http.reference_get(f"/sites/{site.uid}/clusters/chameleon/nodes")["items"]
    types: dict[str, dict] = {}
    for n in nodes:
        gpu = n.get("gpu") or {}
        types.setdefault(
            n.get("node_type"),
            {
                "architecture": (n.get("architecture") or {}).get("platform_type"),
                "processor": (n.get("processor") or {}).get("model"),
                "threads": (n.get("architecture") or {}).get("smt_size"),
                "memory": (n.get("main_memory") or {}).get("humanized_ram_size"),
                "gpu": bool(gpu.get("gpu") or gpu.get("gpu_model")),
            },
        )
    return types


def is_reservable(host: dict) -> bool:
    # Blazar returns these booleans as strings.
    return str(host.get("reservable", True)).lower() == "true" and str(host.get("disabled", False)).lower() != "true"


def blazar_state(site: Site) -> tuple[list[dict], list[dict]]:
    session = http.client(site)
    return session.get("reservation", "/os-hosts")["hosts"], session.get("reservation", "/os-hosts/allocations")["allocations"]


def free_hosts(hosts: list[dict], allocations: list[dict], start: datetime, end: datetime, node_type: str | None) -> list[dict]:
    """Reservable hosts of node_type with no allocation overlapping start..end."""
    busy = set()
    for allocation in allocations:
        for r in allocation.get("reservations", []):
            if overlaps(start, end, parse_time(r["start_date"]), parse_time(r["end_date"])):
                busy.add(str(allocation.get("resource_id")))
    return [h for h in hosts if (not node_type or h.get("node_type") == node_type) and is_reservable(h) and str(h.get("id")) not in busy]


def earliest_start(hosts: list[dict], allocations: list[dict], count: int, hours: float, start: datetime, node_type: str) -> datetime | None:
    """First time count hosts stay free for the whole duration, or None if never.

    Free capacity only grows when an allocation ends, so start and those end times are
    the only candidates worth testing.
    """
    usable = [h for h in hosts if is_reservable(h) and h.get("node_type") == node_type]
    if len(usable) < count:
        return None
    ends = {parse_time(r["end_date"]) for a in allocations for r in a.get("reservations", [])}
    span = timedelta(hours=hours)
    for candidate in sorted({start} | {e for e in ends if e > start}):
        if len(free_hosts(usable, allocations, candidate, candidate + span, node_type)) >= count:
            return candidate
    return None


def candidates(sites: list[Site], count: int, hours: float, node_type: str | None = None, include_gpu: bool = False) -> tuple[list[dict], list[dict]]:
    """Every x86_64 node type at the given sites, with free-now counts and earliest start.

    Sorted most available first: types that can start now, by most free hosts, then by
    site preference order. Returns (candidates, site errors).
    """
    if count < 1 or hours <= 0:
        raise ChameleonError("nodes must be at least 1 and hours positive", "input")
    start = now()
    found, errors = [], []
    for rank, site in enumerate(sites):
        try:
            meta = node_types(site)
            hosts, allocations = blazar_state(site)
        except ChameleonError as e:
            errors.append({"site": site.name, "kind": e.kind, "error": str(e)})
            continue
        present = {h.get("node_type") for h in hosts}
        for name in sorted(t for t in present if t):
            info = meta.get(name, {})
            if node_type and name != node_type:
                continue
            if not node_type:
                # The hub image is x86_64, and GPU/FPGA/storage nodes cost more for no benefit here.
                if info.get("architecture") != "x86_64" or not name.startswith("compute_"):
                    continue
                if info.get("gpu") and not include_gpu:
                    continue
            free_now = len(free_hosts(hosts, allocations, start, start + timedelta(hours=hours), name))
            first = earliest_start(hosts, allocations, count, hours, start, name)
            found.append({
                "site": site.uid,
                "site_name": site.name,
                "site_rank": rank,
                "node_type": name,
                "architecture": info.get("architecture"),
                "processor": info.get("processor"),
                "threads": info.get("threads"),
                "memory": info.get("memory"),
                "reservable": sum(1 for h in hosts if h.get("node_type") == name and is_reservable(h)),
                "free_now": free_now,
                "available_now": free_now >= count,
                "earliest_start": format_time(first) if first else None,
            })
    found.sort(key=lambda c: (not c["available_now"], -c["free_now"], c["site_rank"], c["earliest_start"] or "~", c["node_type"]))
    return found, errors


def most_available(sites: list[Site], count: int, hours: float, node_type: str | None = None) -> dict:
    """The node type with the most hosts free right now for count nodes, or an error naming the soonest option."""
    found, errors = candidates(sites, count, hours, node_type)
    ready = [c for c in found if c["available_now"]]
    if ready:
        return ready[0]
    later = sorted((c for c in found if c["earliest_start"]), key=lambda c: c["earliest_start"])
    hint = f"; soonest is {later[0]['node_type']} at {later[0]['site_name']} from {later[0]['earliest_start']} UTC" if later else ""
    detail = f"; site errors: {errors}" if errors else ""
    raise ChameleonError(f"no node type has {count} hosts free now for {hours}h{hint}{detail}", "input")
