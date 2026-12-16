#!/usr/bin/env python3
"""Turn bench.sh results into users per node, and record it in bench/capacity.json.

    python bench/analyze.py bench/results/compute_cascadelake            # print the table
    python bench/analyze.py bench/results/compute_cascadelake --write    # also update capacity.json

A level K passes when every one of the K users finished the notebook without errors and the
90th-percentile user took at most --tolerance times as long as one user alone. Users per node
is the largest K where that level and every smaller one passed.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Cells that do real work; the others take well under a second.
NAMES = {6: "dfanalyzer npb", 8: "dlio generate", 9: "dlio train (traced)", 11: "dfanalyzer dlio"}


def p90(xs: list[float]) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(0.9 * (len(xs) - 1))))]


def read_level(d: Path) -> dict:
    users = []
    for log in sorted(d.glob("u*.log")):
        text = log.read_text(errors="replace")
        total = re.search(r"@@TOTAL ([\d.]+) (\d+)", text)
        cells = {int(n): float(e) - float(s) for n, s, e, _ in re.findall(r"@@CELL (\d+) ([\d.]+) ([\d.]+) (-?\d+)", text)}
        status = (log.with_suffix(".status").read_text().strip() if log.with_suffix(".status").is_file() else "")
        users.append({"total": float(total.group(1)) if total else None,
                      "failed_cells": int(total.group(2)) if total else None,
                      "ok": bool(total) and total.group(2) == "0" and status.startswith("Succeeded"),
                      "status": status, "cells": cells})
    usage = []
    f = d / "node-usage.txt"
    if f.is_file():
        for line in f.read_text().splitlines():
            parts = line.split()
            if len(parts) == 5:
                usage.append((int(parts[2].rstrip("%")), int(parts[4].rstrip("%"))))
    return {"users": users, "cpu_peak": max((u[0] for u in usage), default=None),
            "mem_peak": max((u[1] for u in usage), default=None)}


def analyse(results: Path, tolerance: float) -> dict:
    levels = {int(p.name[1:]): read_level(p) for p in results.glob("k*") if p.name[1:].isdigit()}
    if 1 not in levels or not levels[1]["users"] or levels[1]["users"][0]["total"] is None:
        raise SystemExit(f"{results}: no single-user baseline (k1)")
    base = levels[1]["users"][0]
    rows, capacity, still_ok = [], 0, True
    for k in sorted(levels):
        lv = levels[k]
        totals = [u["total"] for u in lv["users"] if u["total"] is not None]
        failed = sum(1 for u in lv["users"] if not u["ok"]) + (k - len(lv["users"]))
        slow90 = p90(totals) / base["total"] if totals else float("inf")
        cell_slow = {}
        for n in NAMES:
            vals = [u["cells"][n] for u in lv["users"] if n in u["cells"]]
            if vals and base["cells"].get(n):
                cell_slow[NAMES[n]] = round(p90(vals) / base["cells"][n], 2)
        passed = failed == 0 and slow90 <= tolerance
        still_ok = still_ok and passed
        if still_ok:
            capacity = k
        rows.append({"users": k, "median_s": round(statistics.median(totals), 1) if totals else None,
                     "p90_s": round(p90(totals), 1) if totals else None, "p90_slowdown": round(slow90, 2),
                     "failed": failed, "cpu_peak_pct": lv["cpu_peak"], "mem_peak_pct": lv["mem_peak"],
                     "cell_p90_slowdown": cell_slow, "pass": passed})
    node = (results / "node.txt").read_text() if (results / "node.txt").is_file() else ""
    threads = re.search(r"threads=(\d+)", node)
    mem = re.search(r"mem_gb=(\d+)", node)
    return {"users_per_node": capacity, "tolerance": tolerance, "baseline_s": round(base["total"], 1),
            "threads": int(threads.group(1)) if threads else None, "memory_gb": int(mem.group(1)) if mem else None,
            "highest_level_tested": max(levels), "cpu": (re.search(r"Model name:\s*(.+)", node) or [None, None])[1],
            "measured_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "levels": rows}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("results", type=Path, help="bench/results/<node type>")
    ap.add_argument("--tolerance", type=float, default=1.2, help="allowed p90 slowdown vs one user (default 1.2)")
    ap.add_argument("--write", action="store_true", help="record users per node in bench/capacity.json")
    ap.add_argument("--catalog-threads", type=int, help="the node type's thread count in Chameleon's catalog "
                    "(what `chihub find` shows), used to scale to other types; kept from capacity.json if omitted")
    args = ap.parse_args()
    r = analyse(args.results, args.tolerance)
    print(f"{args.results.name}: {r['cpu']}, {r['threads']} threads, {r['memory_gb']} GB")
    print(f"one user alone: {r['baseline_s']} s for the whole notebook\n")
    print("| users | median s | p90 s | p90 slowdown | failed | node CPU peak | node mem peak | slowest step (p90) | pass |")
    print("| ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | :---: |")
    for row in r["levels"]:
        worst = max(row["cell_p90_slowdown"].items(), key=lambda kv: kv[1], default=("", ""))
        print(f"| {row['users']} | {row['median_s']} | {row['p90_s']} | {row['p90_slowdown']}x | {row['failed']} | "
              f"{row['cpu_peak_pct']}% | {row['mem_peak_pct']}% | {worst[0]} {worst[1]}x | {'yes' if row['pass'] else 'no'} |")
    capped = " (the highest level tested: more may fit)" if r["users_per_node"] == r["highest_level_tested"] else ""
    print(f"\nusers per node at <= {args.tolerance}x slowdown: {r['users_per_node']}{capped}")
    if args.write:
        path = HERE / "capacity.json"
        data = json.loads(path.read_text()) if path.is_file() else {}
        old = data.setdefault("node_types", {}).get(args.results.name, {})
        r["catalog_threads"] = args.catalog_threads or old.get("catalog_threads")
        data["node_types"][args.results.name] = r
        path.write_text(json.dumps(data, indent=2) + "\n")
        print(f"recorded in {path}")


if __name__ == "__main__":
    main()
