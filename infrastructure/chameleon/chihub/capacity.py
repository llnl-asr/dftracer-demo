"""How many tutorial users fit on one node without slowing each other down.

The numbers come from bench/capacity.json, written by bench/analyze.py from a run of
bench/bench.sh on a real node. Node types that were not benchmarked are scaled by hardware
threads from the most conservative measured type.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from .config import ChameleonError

CAPACITY_FILE = Path(__file__).resolve().parent.parent / "bench" / "capacity.json"
# Each user may burst to this many CPUs (singleuser.cpu.limit); used when nothing is measured.
CPU_LIMIT = 4
# Kept free on every node for k3s, the hub and the proxy.
SYSTEM_CPUS = 2


def measured() -> dict:
    if not CAPACITY_FILE.is_file():
        return {}
    return json.loads(CAPACITY_FILE.read_text()).get("node_types", {})


def users_per_node(node_type: str, threads: int | None) -> tuple[int, str]:
    """(users, how it was found) for one node of this type."""
    table = measured()
    if node_type in table:
        return int(table[node_type]["users_per_node"]), f"measured on {node_type}"
    # Compare in the catalog's units (Chameleon's reference API), not the node's own CPU count.
    per_thread = [(v["users_per_node"] / v["catalog_threads"], name) for name, v in table.items() if v.get("catalog_threads")]
    if per_thread and threads:
        ratio, ref = min(per_thread)
        return max(1, math.floor(ratio * threads)), f"scaled by threads from {ref}"
    if threads:
        return max(1, (threads - SYSTEM_CPUS) // CPU_LIMIT), "no benchmark: one full burst (4 CPUs) per user"
    raise ChameleonError(f"no capacity known for {node_type} and its thread count is unknown: pass --nodes", "input")


def nodes_for(users: int, per_node: int) -> int:
    if users < 1:
        raise ChameleonError("users must be at least 1", "input")
    return math.ceil(users / per_node)


# The CPU guarantee that keeps at most N users on a node depends on the node's CPU count as
# Kubernetes sees it (hardware threads), which the catalog does not give reliably. head.sh
# computes it at boot as max(0.5, (CPUs - SYSTEM_CPUS) / N), and raises the CPU limit to match.
