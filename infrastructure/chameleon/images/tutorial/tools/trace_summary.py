#!/usr/bin/env python3
"""Summarise DFTracer traces: which calls ran, how often, for how long, moving how many bytes.

    python tools/trace_summary.py TRACE_OR_FOLDER [...] [--top 15]

Reads .pfw and .pfw.gz files. In a trace, ph 1 is one call with its duration in dur;
ph 3 is calls DFTracer aggregated, with the count in args.dft_cnt and the total time in
args.dur (or dur_sum); ph 4 is metadata. For read and write calls, ret (or ret_sum) is the
bytes moved. Times are in microseconds.
"""

from __future__ import annotations

import argparse
import gzip
import json
from collections import defaultdict
from pathlib import Path


def trace_files(paths: list[str]) -> list[Path]:
    found: list[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            found += sorted(f for f in p.rglob("*") if f.is_file() and f.name.endswith((".pfw", ".pfw.gz")))
        elif p.is_file():
            found.append(p)
        else:
            raise SystemExit(f"no such file or folder: {p}")
    if not found:
        raise SystemExit(f"no .pfw or .pfw.gz files in {', '.join(paths)}")
    return found


def summarise(files: list[Path]) -> tuple[dict, int, set]:
    table: dict = defaultdict(lambda: [0, 0.0, 0])  # (cat, name) -> calls, seconds, bytes
    events, pids = 0, set()
    for path in files:
        opener = gzip.open if path.name.endswith(".gz") else open
        with opener(path, "rt", errors="replace") as f:
            for line in f:
                line = line.strip().rstrip(",")
                if not line.startswith("{"):
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                ph, args = event.get("ph"), event.get("args") or {}
                if ph == 1:
                    calls, dur = 1, event.get("dur", 0)
                elif ph == 3:
                    calls, dur = args.get("dft_cnt", 1), args.get("dur", args.get("dur_sum", 0))
                else:
                    continue  # metadata
                name = event.get("name", "")
                moved = args.get("ret", args.get("ret_sum")) if ("read" in name or "write" in name) else 0
                row = table[(event.get("cat", ""), name)]
                row[0] += calls
                row[1] += dur / 1e6
                row[2] += moved if isinstance(moved, (int, float)) and moved > 0 else 0
                events += 1
                pids.add(event.get("pid"))
    return table, events, pids


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="+", help="trace files or folders of them")
    parser.add_argument("--top", type=int, default=15, help="rows to show, by time")
    args = parser.parse_args()

    files = trace_files(args.paths)
    table, events, pids = summarise(files)
    print(f"{events:,} events from {len(pids)} processes in {len(files)} file(s)\n")
    rows = sorted(table.items(), key=lambda kv: kv[1][1], reverse=True)[: args.top]
    print(f"{'category':<12} {'call':<28} {'calls':>10} {'time (s)':>10} {'bytes':>10}")
    for (cat, name), (calls, seconds, moved) in rows:
        print(f"{cat[:12]:<12} {name[:28]:<28} {calls:>10,} {seconds:>10.3f} {human(moved) if moved else '-':>10}")


if __name__ == "__main__":
    main()
