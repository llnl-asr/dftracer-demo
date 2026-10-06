#!/usr/bin/env python3
"""Show where the time of the run went, as a table and a chart.

Usage: python io_share.py ior|dlio

Reads the compact trace in $DEMO_WORK/<benchmark>/compact and writes
logs/io-share-<benchmark>.png.

The flamegraph of dftracer-utils gives each event its own time, its duration
minus the duration of the events nested inside it on the same thread. The
share of a category is the sum of the own time of its events over all
processes, divided by the time span of the trace times the number of
processes, so it is the average share of its time that one process spent
there. I/O is the POSIX category, and "rest" is the
time with no event in it.
"""

import os
import sys

import matplotlib
from dftracer.utils import F, TraceViewer, col, set_log_level

matplotlib.use("Agg")
import matplotlib.pyplot as plt

IO = "POSIX"
BLUE = "#3B6FB6"
GREY = "#8A8F98"
LIGHT = "#C9CDD3"


def own_times(trace_dir):
    """Own time in seconds by category and by POSIX call, plus the span and the process count."""
    set_log_level("off")
    tv = TraceViewer(trace_dir)

    def table(frame, key, value):
        frame = frame.collect()
        return dict(zip(frame[key].to_list(), frame[value].to_list()))

    # The flamegraph folds the nested events, and "self" is the time an event spent in itself.
    own = table(tv.flamegraph(name="cat").group_by("name").agg(F.self.sum()), "name", "sum_self")
    by_cat = {cat: t / 1e6 for cat, t in own.items()}
    io = tv.filter(col("cat") == IO).group_by("name")
    by_call = {name: t / 1e6 for name, t in table(io.agg("sum:dur"), "name", "sum_dur").items()}
    calls = table(io.agg("count"), "name", "count")
    # The last event of a process is "end" with no duration, so the span ends at the last timestamp.
    ends = tv.agg("min:ts", "max:ts").collect()
    span = (ends["max_ts"].to_list()[0] - ends["min_ts"].to_list()[0]) / 1e6
    nprocs = len(tv.group_by("pid").agg("count").collect())
    return by_cat, by_call, calls, span, nprocs


def largest(rows, n=8):
    """Keep the n largest rows and fold the rest into one."""
    rows = sorted(rows, key=lambda r: -r[1])
    if len(rows) > n:
        rows = rows[:n] + [("other", sum(t for _, t in rows[n:]))]
    return rows


def pct(value):
    return f"{value:.1f}%" if value >= 0.1 else f"{value:.2g}%"


def bars(ax, names, values, colors, title):
    ax.bar(names, values, color=colors, width=0.6)
    for i, value in enumerate(values):
        ax.annotate(pct(value), (i, value), xytext=(0, 3), textcoords="offset points",
                    ha="center", fontsize=8)
    # Shares differ by a factor of a million, so a log axis keeps every bar visible.
    ax.set_yscale("log")
    ax.set_ylim(min(values) / 3, max(values) * 3)
    ax.set_xlim(-0.6, len(names) - 0.4)
    ax.set_ylabel("share of the run time (%), log scale")
    ax.set_title(title, fontsize=10)
    plt.setp(ax.get_xticklabels(), rotation=30, ha="right", rotation_mode="anchor")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.yaxis.grid(True, color="#DDDDDD")
    ax.set_axisbelow(True)


def main():
    bench = sys.argv[1] if len(sys.argv) > 1 else sys.exit(__doc__)
    by_cat, by_call, calls, span, nprocs = own_times(f"{os.environ['DEMO_WORK']}/{bench}/compact")
    total = span * nprocs

    cats = largest((cat, t) for cat, t in by_cat.items() if t > 0)
    cats.append(("rest", total - sum(t for _, t in cats)))
    io_share = 100 * by_cat[IO] / total
    print(f"time span {span:.3f} s, {nprocs} processes, I/O {pct(io_share)} of the run")
    print(f"{'category':<20}{'time (s)':>10}{'share':>9}")
    for cat, t in cats:
        print(f"{cat:<20}{t:>10.3f}{pct(100 * t / total):>9}")
    print(f"{'I/O call':<20}{'count':>8}{'time (s)':>10}{'share':>9}")
    io_calls = largest(by_call.items())
    for name, t in io_calls:
        print(f"{name:<20}{calls.get(name, ''):>8}{t:>10.3f}{pct(100 * t / total):>9}")

    fig, (top, bottom) = plt.subplots(2, 1, figsize=(max(6, 0.6 * len(cats)), 7))
    bars(top, [c for c, _ in cats], [100 * t / total for _, t in cats],
         [BLUE if c == IO else LIGHT if c == "rest" else GREY for c, _ in cats],
         f"{bench}: I/O took {pct(io_share)} of the run")
    bars(bottom, [n for n, _ in io_calls], [100 * t / total for _, t in io_calls],
         BLUE, "the I/O, call by call")
    fig.tight_layout()
    png = f"logs/io-share-{bench}.png"
    fig.savefig(png, dpi=150)
    print(f"chart: {png}")


if __name__ == "__main__":
    main()
