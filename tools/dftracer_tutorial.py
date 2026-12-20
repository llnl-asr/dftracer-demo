"""Helpers for the DFTracer tutorial notebooks.

    from dftracer_tutorial import io_report, dashboard, top_findings, bottleneck_view

io_report(trace_dir)           a Darshan-style report built from a DFTracer trace: job summary,
                               operation counts, access sizes and per-file / per-process
                               statistics, extended with timelines of transfer size, bandwidth,
                               I/O time, overlapped vs unoverlapped I/O and IOPS.
dashboard(run, view)           DFDashboard embedded in a notebook cell, opened on one run and view.
top_findings(diagnosis, facts) the diagnoser's findings, most severe first, with when they happened.
bottleneck_view(run, findings) the timeline to look at the bottlenecks on (annotations: coming).

The report reads the trace files directly: every line is one JSON event. ph 1 is one call with
its start ts and duration dur (microseconds); ph 3 is calls DFTracer aggregated into a time bin;
ph 4 is metadata, such as FH, which maps a file hash to its path.
"""

from __future__ import annotations

import base64
import gzip
import html
import io as _io
import json
import math
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlencode

import numpy as np
import pandas as pd

try:  # orjson is several times faster on large traces; json works too
    import orjson

    _loads = orjson.loads
except ImportError:  # pragma: no cover
    _loads = json.loads

# ------------------------------------------------------------------------------------------
# Classifying calls
# ------------------------------------------------------------------------------------------

READ_CALLS = {"read", "pread", "pread64", "readv", "preadv", "preadv2", "fread", "__read_chk"}
WRITE_CALLS = {"write", "pwrite", "pwrite64", "writev", "pwritev", "pwritev2", "fwrite"}
SYNC_CALLS = {"fsync", "fdatasync", "sync", "syncfs", "msync", "fflush"}
OPEN_CALLS = {"open", "open64", "__open_2", "__open64_2", "openat", "openat64", "creat", "creat64",
              "fopen", "fopen64", "opendir", "fdopen"}
CLOSE_CALLS = {"close", "fclose", "closedir"}
SEEK_CALLS = {"lseek", "lseek64", "fseek", "fseeko", "ftell", "ftello", "rewind"}
STAT_CALLS = {"stat", "stat64", "lstat", "lstat64", "fstat", "fstat64", "fstatat", "fstatat64",
              "__xstat", "__xstat64", "__lxstat", "__lxstat64", "__fxstat", "__fxstat64",
              "__fxstatat", "__fxstatat64", "statx", "access", "faccessat", "statfs", "statvfs",
              "fstatfs", "fstatvfs"}
OTHER_META_CALLS = {"unlink", "unlinkat", "remove", "rename", "renameat", "mkdir", "mkdirat", "rmdir",
                    "ftruncate", "truncate", "ftruncate64", "readdir", "readdir64", "link", "symlink",
                    "chmod", "fchmod", "chown", "fchown", "utime", "utimes", "fcntl", "dup", "dup2",
                    "mknod", "readlink"}

# Darshan's access-size buckets.
SIZE_BUCKETS = [(0, 100, "0-100"), (100, 1 << 10, "100-1K"), (1 << 10, 10 << 10, "1K-10K"),
                (10 << 10, 100 << 10, "10K-100K"), (100 << 10, 1 << 20, "100K-1M"),
                (1 << 20, 4 << 20, "1M-4M"), (4 << 20, 10 << 20, "4M-10M"),
                (10 << 20, 100 << 20, "10M-100M"), (100 << 20, 1 << 30, "100M-1G"),
                (1 << 30, float("inf"), "1G+")]

# One color per kind of I/O, in the validated categorical order; the same kind keeps its color
# in every chart. Overlap charts use their own three slots.
COLORS = {"read": "#257de0", "write": "#f47230", "metadata": "#00b894", "sync": "#f2a600"}
OVERLAP_COLORS = {"unoverlapped I/O": "#257de0", "I/O overlapped with compute": "#f47230",
                  "compute only": "#00b894"}
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"


def _kind(cat: str, name: str) -> str:
    c = cat.lower()
    if c == "compute" or (c not in ("posix", "stdio") and "compute" in name.lower()):
        return "compute"
    if c not in ("posix", "stdio"):
        return "app"
    if name in READ_CALLS:
        return "read"
    if name in WRITE_CALLS:
        return "write"
    if name in SYNC_CALLS:
        return "sync"
    if name in OPEN_CALLS:
        return "open"
    if name in CLOSE_CALLS:
        return "close"
    if name in SEEK_CALLS:
        return "seek"
    if name in STAT_CALLS:
        return "stat"
    if name in OTHER_META_CALLS:
        return "meta"
    return "other"  # mmap, mprotect, getcwd, sysconf...: not file I/O


IO_KINDS = ("read", "write", "open", "close", "seek", "stat", "meta", "sync")
META_KINDS = ("open", "close", "seek", "stat", "meta")


# ------------------------------------------------------------------------------------------
# Reading a trace
# ------------------------------------------------------------------------------------------

def trace_files(path: str | Path) -> list[Path]:
    p = Path(path).expanduser()
    if p.is_file():
        return [p]
    files = sorted(f for f in p.rglob("*") if f.is_file() and f.name.endswith((".pfw", ".pfw.gz")))
    # A compact set and the raw set it was split from hold the same events: read one of them.
    compact = [f for f in files if "_chunk" in f.name]
    if compact and len(compact) != len(files):
        files = compact
    if not files:
        raise FileNotFoundError(f"no .pfw or .pfw.gz files under {p}")
    return files


def load_events(path: str | Path) -> tuple[pd.DataFrame, dict[str, str]]:
    """All calls in a trace as one table, and the file-hash -> path map.

    Columns: pid, tid, host, cat, name, kind, start, end (seconds from the first event), dur
    (seconds), calls (1, or the count of an aggregated record) and bytes (reads and writes).
    """
    rows: list[tuple] = []
    files: dict[str, str] = {}
    hosts: dict[str, str] = {}
    for f in trace_files(path):
        opener = gzip.open if f.name.endswith(".gz") else open
        with opener(f, "rb") as fh:
            for line in fh:
                line = line.strip().rstrip(b",")
                if not line.startswith(b"{"):
                    continue
                try:
                    e = _loads(line)
                except ValueError:
                    continue
                ph = e.get("ph")
                args = e.get("args") or {}
                if ph == 4:
                    if e.get("name") == "FH":
                        files[args.get("value")] = args.get("name")
                    elif e.get("name") == "HH":
                        hosts[args.get("value")] = args.get("name")
                    continue
                name, cat = e.get("name", ""), e.get("cat", "")
                if cat == "dftracer":
                    continue
                if ph == 1:
                    calls, dur = 1, e.get("dur", 0) or 0
                    moved = args.get("ret", 0)
                elif ph == 3:
                    calls = args.get("dft_cnt", 1)
                    dur = args.get("dur_sum", args.get("dur", 0)) or 0
                    moved = args.get("ret_sum", args.get("ret", 0))
                else:
                    continue
                kind = _kind(cat, name)
                if kind not in ("read", "write") or not isinstance(moved, (int, float)) or moved < 0:
                    moved = 0
                rows.append((e.get("pid", 0), e.get("tid", 0), args.get("hhash", ""), cat, name, kind,
                             e.get("ts", 0), dur, calls, moved, args.get("fhash")))
    df = pd.DataFrame(rows, columns=["pid", "tid", "hhash", "cat", "name", "kind", "ts", "dur_us",
                                     "calls", "bytes", "fhash"])
    if df.empty:
        raise ValueError(f"no events in {path}")
    t0 = df["ts"].min()
    df["start"] = (df["ts"] - t0) / 1e6
    df["dur"] = df["dur_us"] / 1e6
    df["end"] = df["start"] + df["dur"]
    df["host"] = df["hhash"].map(hosts).fillna(df["hhash"])
    df["file"] = df["fhash"].map(files).fillna(df["fhash"])
    return df.drop(columns=["ts", "dur_us"]), files


# ------------------------------------------------------------------------------------------
# Interval arithmetic for the timelines
# ------------------------------------------------------------------------------------------

def _union(s: np.ndarray, e: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Merge intervals into sorted, disjoint ones."""
    if len(s) == 0:
        return s, e
    o = np.argsort(s, kind="stable")
    s, e = s[o], e[o]
    reach = np.maximum.accumulate(e)
    new = np.empty(len(s), dtype=bool)
    new[0] = True
    new[1:] = s[1:] > reach[:-1]
    idx = np.flatnonzero(new)
    return s[idx], np.maximum.reduceat(e, idx)


def _intersect(a_s, a_e, b_s, b_e) -> tuple[np.ndarray, np.ndarray]:
    """Intersection of two sorted disjoint interval lists."""
    out_s, out_e = [], []
    i = j = 0
    while i < len(a_s) and j < len(b_s):
        lo, hi = max(a_s[i], b_s[j]), min(a_e[i], b_e[j])
        if lo < hi:
            out_s.append(lo)
            out_e.append(hi)
        if a_e[i] < b_e[j]:
            i += 1
        else:
            j += 1
    return np.array(out_s, dtype=float), np.array(out_e, dtype=float)


def _covered(s: np.ndarray, e: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """Seconds of each bin covered by sorted disjoint intervals."""
    if len(s) == 0:
        return np.zeros(len(edges) - 1)
    lengths = e - s
    cum = np.concatenate([[0.0], np.cumsum(lengths)])
    k = np.searchsorted(s, edges, side="right")  # intervals starting at or before each edge
    last = np.clip(k - 1, 0, len(s) - 1)
    partial = np.where(k > 0, np.clip(edges - s[last], 0, lengths[last]), 0.0)
    cover = cum[np.maximum(k - 1, 0)] * (k > 0) + partial
    return np.diff(cover)


def _spread(start, end, values, edges) -> np.ndarray:
    """Add each event's value to the bins it spans, split in proportion to the overlap."""
    nb = len(edges) - 1
    width = edges[1] - edges[0]
    b0 = np.clip(((start - edges[0]) / width).astype(int), 0, nb - 1)
    b1 = np.clip(((np.maximum(end, start) - edges[0]) / width).astype(int), 0, nb - 1)
    out = np.zeros(nb)
    same = b0 == b1
    np.add.at(out, b0[same], values[same])
    for s, e, v, i, j in zip(start[~same], end[~same], values[~same], b0[~same], b1[~same]):
        span = e - s
        for b in range(i, j + 1):
            lo, hi = max(s, edges[b]), min(e, edges[b + 1])
            if hi > lo:
                out[b] += v * (hi - lo) / span
    return out


def _nice_bin(runtime: float, target: int = 100) -> float:
    raw = max(runtime / target, 1e-3)
    exp = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        if raw <= m * exp:
            return m * exp
    return 10 * exp


# ------------------------------------------------------------------------------------------
# Formatting
# ------------------------------------------------------------------------------------------

def fmt_bytes(n: float) -> str:
    n = float(n or 0)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(n) < 1024 or unit == "TiB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TiB"


def fmt_secs(s: float) -> str:
    s = float(s or 0)
    if s >= 1:
        return f"{s:.2f} s"
    if s >= 1e-3:
        return f"{s * 1e3:.1f} ms"
    return f"{s * 1e6:.0f} µs"


def _short(path: str, keep: int = 48) -> str:
    path = str(path)
    return path if len(path) <= keep else "…" + path[-(keep - 1):]


# ------------------------------------------------------------------------------------------
# The report
# ------------------------------------------------------------------------------------------

@dataclass
class IOReport:
    """What io_report() computed. Display it in a notebook, or save() it as an HTML page."""

    title: str
    summary: pd.DataFrame
    op_counts: pd.DataFrame
    access_sizes: pd.DataFrame
    common_sizes: pd.DataFrame
    files: pd.DataFrame
    procs: pd.DataFrame
    timeline: pd.DataFrame
    figures: dict[str, str] = field(default_factory=dict)  # section -> PNG as base64
    notes: list[str] = field(default_factory=list)

    def to_html(self) -> str:
        def table(df: pd.DataFrame, index: bool = False) -> str:
            return df.to_html(index=index, border=0, classes="dft-table", escape=True)

        def fig(key: str, alt: str) -> str:
            if key not in self.figures:
                return ""
            return f'<img class="dft-fig" alt="{html.escape(alt)}" src="data:image/png;base64,{self.figures[key]}"/>'

        notes = "".join(f"<li>{html.escape(n)}</li>" for n in self.notes)
        files_shown = self.files.head(20)
        return f"""
<div class="dft-report">
<style>
.dft-report {{ font-family: system-ui, -apple-system, Segoe UI, sans-serif; color: {TEXT};
  background: #ffffff; padding: 12px 16px; max-width: 1100px; }}
.dft-report h2 {{ font-size: 20px; margin: 4px 0 2px; }}
.dft-report h3 {{ font-size: 15px; margin: 22px 0 4px; border-bottom: 1px solid {GRID}; padding-bottom: 3px; }}
.dft-report p.dft-sub {{ color: {MUTED}; margin: 0 0 8px; font-size: 13px; }}
.dft-report .dft-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px 24px; align-items: start; }}
.dft-report table.dft-table {{ border-collapse: collapse; font-size: 12px; margin: 4px 0; }}
.dft-report table.dft-table th {{ text-align: left; color: {MUTED}; font-weight: 600; padding: 3px 10px 3px 0;
  border-bottom: 1px solid {GRID}; }}
.dft-report table.dft-table td {{ padding: 3px 10px 3px 0; border-bottom: 1px solid #f3f3f3;
  font-variant-numeric: tabular-nums; }}
.dft-report img.dft-fig {{ max-width: 100%; }}
.dft-report ul {{ color: {MUTED}; font-size: 12px; }}
</style>
<h2>{html.escape(self.title)}</h2>
<p class="dft-sub">A Darshan-style I/O report from a DFTracer trace, with timelines Darshan does not have.</p>

<h3>Job summary</h3>
{table(self.summary)}

<h3>I/O operation counts and access sizes</h3>
<div class="dft-grid">
  <div>{fig("ops", "Number of calls of each kind of I/O operation")}</div>
  <div>{fig("sizes", "Histogram of read and write sizes")}</div>
</div>
<div class="dft-grid">
  <div><b>Operation counts</b>{table(self.op_counts)}</div>
  <div><b>Most common access sizes</b>{table(self.common_sizes)}</div>
</div>

<h3>Files (file-centric statistics, by I/O time, top 20 of {len(self.files)})</h3>
{table(files_shown)}

<h3>Processes</h3>
{table(self.procs)}

<h3>Over time</h3>
<p class="dft-sub">Each point is one time bin. Values are summed over all processes in the bin.</p>
{fig("transfer", "Mean transfer size over time")}
{fig("bandwidth", "Read and write bandwidth over time")}
{fig("iotime", "I/O time over time, by kind of call")}
{fig("overlap", "Overlapped and unoverlapped I/O over time")}
{fig("iops", "I/O operations per second over time")}
{fig("heatmap", "I/O activity of each process over time")}

<h3>Notes</h3>
<ul>{notes}</ul>
</div>"""

    def _repr_html_(self) -> str:
        return self.to_html()

    def save(self, path: str | Path) -> Path:
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(self.title)}"
                        f"</title></head><body>{self.to_html()}</body></html>")
        return path


def io_report(trace_dir: str | Path, title: str | None = None, bin_seconds: float | None = None,
              save_to: str | Path | None = None) -> IOReport:
    """Build the report for one trace folder (or file).

    bin_seconds sets the timeline resolution; by default the run is cut into about 100 bins.
    save_to writes the report as a standalone HTML page too.
    """
    ev, _ = load_events(trace_dir)
    title = title or f"I/O report: {Path(trace_dir).expanduser().name}"
    io = ev[ev["kind"].isin(IO_KINDS)]
    runtime = float(ev["end"].max())
    nprocs = ev["pid"].nunique()
    rd, wr = io[io["kind"] == "read"], io[io["kind"] == "write"]
    meta = io[io["kind"].isin(META_KINDS)]
    sync = io[io["kind"] == "sync"]

    # --- I/O wall time, overlap with compute, per host ---------------------------------------
    bin_s = bin_seconds or _nice_bin(runtime)
    nb = max(1, int(math.ceil(runtime / bin_s)))
    edges = np.arange(nb + 1) * bin_s
    io_wall = ov_total = comp_total = 0.0
    tl_unov, tl_ov, tl_comp = np.zeros(nb), np.zeros(nb), np.zeros(nb)
    for _host, grp in ev.groupby("hhash"):
        g_io = grp[grp["kind"].isin(IO_KINDS)]
        g_cp = grp[grp["kind"] == "compute"]
        i_s, i_e = _union(g_io["start"].to_numpy(float), g_io["end"].to_numpy(float))
        c_s, c_e = _union(g_cp["start"].to_numpy(float), g_cp["end"].to_numpy(float))
        x_s, x_e = _intersect(i_s, i_e, c_s, c_e)
        io_cov, cp_cov, x_cov = _covered(i_s, i_e, edges), _covered(c_s, c_e, edges), _covered(x_s, x_e, edges)
        tl_ov += x_cov
        tl_unov += io_cov - x_cov
        tl_comp += cp_cov - x_cov
        io_wall += float((i_e - i_s).sum())
        ov_total += float((x_e - x_s).sum())
        comp_total += float((c_e - c_s).sum())

    io_time = float(io["dur"].sum())
    has_compute = comp_total > 0
    summary_rows = [
        ("Run time", fmt_secs(runtime)),
        ("Processes / hosts", f"{nprocs} / {ev['hhash'].nunique()}"),
        ("Files accessed", f"{io['fhash'].dropna().nunique()}"),
        ("Bytes read / written", f"{fmt_bytes(rd['bytes'].sum())} / {fmt_bytes(wr['bytes'].sum())}"),
        ("Reads / writes", f"{int(rd['calls'].sum()):,} / {int(wr['calls'].sum()):,}"),
        ("Metadata / sync calls", f"{int(meta['calls'].sum()):,} / {int(sync['calls'].sum()):,}"),
        ("I/O time, summed over processes", fmt_secs(io_time)),
        ("Average share of a process's time in I/O", f"{100 * io_time / max(runtime * nprocs, 1e-12):.1f} %"),
        ("Wall time with any I/O in flight", f"{fmt_secs(io_wall)} ({100 * io_wall / max(runtime, 1e-12):.0f} % of the run)"),
        ("Read / write bandwidth (bytes ÷ time in those calls)",
         f"{fmt_bytes(rd['bytes'].sum() / max(rd['dur'].sum(), 1e-12))}/s / "
         f"{fmt_bytes(wr['bytes'].sum() / max(wr['dur'].sum(), 1e-12))}/s"),
    ]
    if has_compute:
        summary_rows += [
            ("Compute time (wall)", fmt_secs(comp_total)),
            ("I/O hidden behind compute (overlapped)", f"{fmt_secs(ov_total)} ({100 * ov_total / max(io_wall, 1e-12):.0f} % of I/O wall time)"),
            ("I/O the application waited for (unoverlapped)", f"{fmt_secs(io_wall - ov_total)} ({100 * (io_wall - ov_total) / max(io_wall, 1e-12):.0f} % of I/O wall time)"),
        ]
    else:
        summary_rows.append(("Compute in the trace", "none: all I/O is unoverlapped"))
    summary = pd.DataFrame(summary_rows, columns=["Metric", "Value"])

    # --- Operation counts and access sizes -----------------------------------------------------
    op_counts = (io.groupby("kind")["calls"].sum().reindex(list(IO_KINDS)).fillna(0).astype(int)
                 .rename("calls").reset_index().rename(columns={"kind": "operation"}))
    op_counts = op_counts[op_counts["calls"] > 0]

    def histogram(df):
        size = df["bytes"] / df["calls"].clip(lower=1)
        counts = []
        for lo, hi, label in SIZE_BUCKETS:
            counts.append(int(df.loc[(size >= lo) & (size < hi), "calls"].sum()))
        return counts

    access_sizes = pd.DataFrame({"size": [b[2] for b in SIZE_BUCKETS], "reads": histogram(rd), "writes": histogram(wr)})
    rw = pd.concat([rd.assign(op="read"), wr.assign(op="write")])
    rw = rw.assign(size=(rw["bytes"] / rw["calls"].clip(lower=1)).round().astype(int))
    common = rw.groupby("size")["calls"].sum().sort_values(ascending=False).head(4)
    common_sizes = pd.DataFrame({"access size": [fmt_bytes(s) for s in common.index], "calls": common.values.astype(int)})

    # --- Per file --------------------------------------------------------------------------------
    fio = io.dropna(subset=["fhash"])
    rows = []
    for fh, g in fio.groupby("fhash"):
        r, w = g[g["kind"] == "read"], g[g["kind"] == "write"]
        m = g[g["kind"].isin(META_KINDS + ("sync",))]
        moved_t = r["dur"].sum() + w["dur"].sum()
        rows.append({
            "file": _short(g["file"].iloc[0]),
            "procs": g["pid"].nunique(),
            "reads": int(r["calls"].sum()), "writes": int(w["calls"].sum()),
            "read": fmt_bytes(r["bytes"].sum()), "written": fmt_bytes(w["bytes"].sum()),
            "avg read": fmt_bytes(r["bytes"].sum() / max(r["calls"].sum(), 1)) if len(r) else "-",
            "avg write": fmt_bytes(w["bytes"].sum() / max(w["calls"].sum(), 1)) if len(w) else "-",
            "read time": fmt_secs(r["dur"].sum()), "write time": fmt_secs(w["dur"].sum()),
            "meta+sync time": fmt_secs(m["dur"].sum()),
            "bandwidth": f"{fmt_bytes((r['bytes'].sum() + w['bytes'].sum()) / moved_t)}/s" if moved_t > 0 else "-",
            "first → last (s)": f"{g['start'].min():.2f} → {g['end'].max():.2f}",
            "_io_time": g["dur"].sum(),
        })
    files = (pd.DataFrame(rows).sort_values("_io_time", ascending=False).drop(columns="_io_time")
             if rows else pd.DataFrame(columns=["file"]))

    # --- Per process -----------------------------------------------------------------------------
    prow = []
    for pid, g in io.groupby("pid"):
        r, w = g[g["kind"] == "read"], g[g["kind"] == "write"]
        prow.append({"pid": pid, "host": g["host"].iloc[0], "I/O time": g["dur"].sum(),
                     "read": fmt_bytes(r["bytes"].sum()), "written": fmt_bytes(w["bytes"].sum()),
                     "calls": int(g["calls"].sum()),
                     "metadata+sync time": fmt_secs(g[g["kind"].isin(META_KINDS + ("sync",))]["dur"].sum())})
    procs = pd.DataFrame(prow).sort_values("I/O time", ascending=False) if prow else pd.DataFrame()
    if len(procs):
        slowest = procs["I/O time"].max()
        procs["vs slowest"] = (procs["I/O time"] / max(slowest, 1e-12) * 100).round(0).astype(int).astype(str) + " %"
        procs["I/O time"] = procs["I/O time"].map(fmt_secs)

    # --- Timelines ---------------------------------------------------------------------------------
    def spread(df, col):
        return _spread(df["start"].to_numpy(float), df["end"].to_numpy(float), df[col].to_numpy(float), edges)

    tl = pd.DataFrame({"t": edges[:-1] + bin_s / 2})
    tl["read_bytes"], tl["write_bytes"] = spread(rd, "bytes"), spread(wr, "bytes")
    tl["read_ops"], tl["write_ops"] = spread(rd, "calls"), spread(wr, "calls")
    tl["meta_ops"], tl["sync_ops"] = spread(meta, "calls"), spread(sync, "calls")
    tl["read_time"], tl["write_time"] = spread(rd, "dur"), spread(wr, "dur")
    tl["meta_time"], tl["sync_time"] = spread(meta, "dur"), spread(sync, "dur")
    tl["unoverlapped_io"], tl["overlapped_io"], tl["compute_only"] = tl_unov, tl_ov, tl_comp
    with np.errstate(divide="ignore", invalid="ignore"):
        tl["read_size"] = np.where(tl["read_ops"] > 0, tl["read_bytes"] / tl["read_ops"], np.nan)
        tl["write_size"] = np.where(tl["write_ops"] > 0, tl["write_bytes"] / tl["write_ops"], np.nan)

    # Per-process heat map: share of each bin each process spent in I/O.
    pids = sorted(io["pid"].unique())
    heat = np.zeros((len(pids), nb))
    for i, pid in enumerate(pids):
        g = io[io["pid"] == pid]
        heat[i] = spread(g, "dur") / bin_s

    notes = [
        f"Timeline bins are {fmt_secs(bin_s)} wide. Bandwidth and IOPS are the bytes and calls in a bin divided by its width.",
        "I/O time per bin is summed over processes, so 2 s of I/O in a 1 s bin means two processes were busy on average.",
        "Overlapped I/O ran while some process on the same host was computing; unoverlapped I/O ran while none was, "
        "so the application waited for it.",
        "Calls that are not file I/O (mmap, mprotect, getcwd...) are left out.",
    ]
    if (ev["calls"] > 1).any():
        notes.append("Part of the trace is aggregated (DFTracer's default): those calls are counted, but their sizes "
                     "and timings are bin averages. Set DFTRACER_ENABLE_AGGREGATION=0 for exact numbers.")

    report = IOReport(title, summary, op_counts, access_sizes, common_sizes, files, procs, tl, notes=notes)
    report.figures = _figures(report, heat, pids, bin_s, has_compute)
    if save_to:
        report.save(save_to)
    return report


# ------------------------------------------------------------------------------------------
# Figures (static PNG, light surface)
# ------------------------------------------------------------------------------------------

def _figures(rep: IOReport, heat: np.ndarray, pids: list, bin_s: float, has_compute: bool) -> dict[str, str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter

    plt.rcParams.update({
        "font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": MUTED, "xtick.color": MUTED,
        "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True,
        "legend.frameon": False, "axes.titlesize": 10, "axes.titleweight": "bold",
        "axes.titlecolor": TEXT, "axes.titlelocation": "left",
    })
    out: dict[str, str] = {}
    tl = rep.timeline
    t = tl["t"].to_numpy()

    def png(fig) -> str:
        buf = _io.BytesIO()
        fig.savefig(buf, format="png", dpi=110, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        return base64.b64encode(buf.getvalue()).decode()

    def si(v: float, unit: str = "") -> str:
        for div, prefix in ((1e12, "T"), (1e9, "G"), (1e6, "M"), (1e3, "k")):
            if abs(v) >= div:
                return f"{v / div:g} {prefix}{unit}"
        return f"{v:g} {unit}".strip()

    bytes_fmt = FuncFormatter(lambda v, _: si(v, "B"))

    # Operation counts.
    if len(rep.op_counts):
        fig, ax = plt.subplots(figsize=(5, 2.6))
        kinds = rep.op_counts["operation"].tolist()
        colors = [COLORS["read"] if k == "read" else COLORS["write"] if k == "write"
                  else COLORS["sync"] if k == "sync" else COLORS["metadata"] for k in kinds]
        ax.barh(kinds, rep.op_counts["calls"], color=colors, height=0.6)
        ax.invert_yaxis()
        ax.set_xscale("log")
        ax.set_xlabel("calls (log scale)")
        ax.set_title("I/O operation counts")
        ax.grid(axis="y", visible=False)
        for y, v in enumerate(rep.op_counts["calls"]):
            ax.text(v, y, f" {v:,}", va="center", fontsize=8, color=TEXT)
        out["ops"] = png(fig)

    # Access-size histogram.
    sizes = rep.access_sizes
    fig, ax = plt.subplots(figsize=(5, 2.6))
    x = np.arange(len(sizes))
    ax.bar(x - 0.2, sizes["reads"], 0.38, color=COLORS["read"], label="read")
    ax.bar(x + 0.2, sizes["writes"], 0.38, color=COLORS["write"], label="write")
    ax.set_xticks(x, sizes["size"], rotation=35, ha="right")
    ax.set_ylabel("calls")
    ax.set_title("Access sizes")
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper right")
    out["sizes"] = png(fig)

    def timeline(key, title, ylabel, series, fmt=None, log=False, stacked=False):
        fig, ax = plt.subplots(figsize=(10.5, 2.5))
        if stacked:
            ys = [s[1] for s in series]
            ax.stackplot(t, *ys, colors=[s[2] for s in series], labels=[s[0] for s in series],
                         linewidth=0, edgecolor="white")
        else:
            for label, y, color in series:
                ax.plot(t, y, color=color, linewidth=2, label=label, marker="o", markersize=3.5)
        if log:
            from matplotlib.ticker import NullFormatter

            ax.set_yscale("log")
            ax.yaxis.set_minor_formatter(NullFormatter())
        if fmt:
            ax.yaxis.set_major_formatter(fmt)
        ax.set_xlim(0, t[-1] + bin_s / 2 if len(t) else 1)
        ax.set_xlabel("time since the start of the run (s)")
        ax.set_ylabel(ylabel)
        ax.set_title(title)
        if len(series) > 1:
            ax.legend(loc="upper left", bbox_to_anchor=(1.0, 1.0))
        out[key] = png(fig)

    timeline("transfer", "Transfer size: mean bytes per call", "bytes per call",
             [("read", tl["read_size"], COLORS["read"]), ("write", tl["write_size"], COLORS["write"])],
             fmt=bytes_fmt, log=True)
    timeline("bandwidth", "Bandwidth", "per second",
             [("read", tl["read_bytes"] / bin_s, COLORS["read"]), ("write", tl["write_bytes"] / bin_s, COLORS["write"])],
             fmt=FuncFormatter(lambda v, _: si(v, "B/s")))
    timeline("iotime", "I/O time, by kind of call (summed over processes)", "seconds per bin",
             [("read", tl["read_time"], COLORS["read"]), ("write", tl["write_time"], COLORS["write"]),
              ("metadata", tl["meta_time"], COLORS["metadata"]), ("sync", tl["sync_time"], COLORS["sync"])],
             stacked=True)
    ov_series = [("unoverlapped I/O", tl["unoverlapped_io"] / bin_s, OVERLAP_COLORS["unoverlapped I/O"])]
    if has_compute:
        ov_series += [("I/O overlapped with compute", tl["overlapped_io"] / bin_s, OVERLAP_COLORS["I/O overlapped with compute"]),
                      ("compute only", tl["compute_only"] / bin_s, OVERLAP_COLORS["compute only"])]
    timeline("overlap", "Overlapped vs unoverlapped I/O (share of wall time)", "share of the bin",
             ov_series, fmt=FuncFormatter(lambda v, _: f"{v:.0%}"), stacked=True)
    timeline("iops", "IOPS", "calls per second",
             [("read", tl["read_ops"] / bin_s, COLORS["read"]), ("write", tl["write_ops"] / bin_s, COLORS["write"]),
              ("metadata", tl["meta_ops"] / bin_s, COLORS["metadata"]), ("sync", tl["sync_ops"] / bin_s, COLORS["sync"])],
             fmt=FuncFormatter(lambda v, _: si(v)))

    # Heat map: one row per process (one hue, light to dark).
    if len(pids):
        from matplotlib.colors import LinearSegmentedColormap

        cmap = LinearSegmentedColormap.from_list("io", ["#ffffff", "#cfe2f8", "#257de0", "#0b3d7a"])
        fig, ax = plt.subplots(figsize=(10.5, 0.4 + 0.28 * len(pids)))
        im = ax.imshow(np.clip(heat, 0, 1), aspect="auto", cmap=cmap, vmin=0, vmax=1, interpolation="nearest",
                       extent=[0, len(t) * bin_s, len(pids) - 0.5, -0.5])
        ax.set_yticks(range(len(pids)), [f"pid {p}" for p in pids])
        ax.grid(False)
        ax.set_xlabel("time since the start of the run (s)")
        ax.set_title("I/O activity per process: share of each bin spent in I/O")
        cb = fig.colorbar(im, ax=ax, pad=0.01, fraction=0.03)
        cb.ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0%}"))
        cb.outline.set_visible(False)
        out["heatmap"] = png(fig)
    return out


# ------------------------------------------------------------------------------------------
# DFDashboard in a notebook cell
# ------------------------------------------------------------------------------------------

def dashboard_url(run: str | None = None, view: str = "timeline") -> str:
    """URL of DFDashboard under this JupyterLab, opened on a run and a view.

    view: overview, timeline, flamegraph or sandwich. The run id is the folder name under
    ~/dftracer-demo/traces, e.g. "ior" for traces/ior/raw.
    """
    prefix = os.environ.get("JUPYTERHUB_SERVICE_PREFIX", "/")
    query = urlencode({k: v for k, v in (("run", run), ("view", view)) if v})
    return f"{prefix.rstrip('/')}/dfdashboard/?{query}"


# Each DFDashboard page holds two streaming connections open. Browsers allow six HTTP/1.1
# connections per server, so three dashboards on one page take them all and stall (their
# data requests wait forever). The script below keeps only the dashboards on screen
# connected: a frame loads when it scrolls into view and is emptied when it leaves.
_DASH_SCRIPT = """<script>(function () {
  if (!window.__dftDash) {
    window.__dftDash = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        var f = e.target, url = f.getAttribute('data-src');
        if (e.isIntersecting) {
          clearTimeout(f.__dftOff);
          if (f.getAttribute('src') !== url) { f.removeAttribute('srcdoc'); f.setAttribute('src', url); }
        } else if (f.getAttribute('src') === url) {
          f.__dftOff = setTimeout(function () { f.setAttribute('src', 'about:blank'); }, 2000);
        }
      });
    }, { threshold: 0.05 });
  }
  document.querySelectorAll('iframe[data-dft-dash]:not([data-dft-seen])').forEach(function (f) {
    f.setAttribute('data-dft-seen', '1'); window.__dftDash.observe(f);
  });
})();</script>"""


def dashboard(run: str | None = None, view: str = "timeline", height: int = 600):
    """DFDashboard embedded in the notebook, with a link to open it in its own tab.

    The frame connects only while it is on screen (see _DASH_SCRIPT).
    """
    from IPython.display import HTML

    url = html.escape(dashboard_url(run, view))
    waiting = html.escape(
        '<p style="font:13px system-ui;color:#666;padding:12px">DFDashboard loads when this '
        "cell is on screen. If it stays empty, run the cell again or use “open in a new tab”.</p>"
    )
    return HTML(
        f'<div style="font:12px system-ui;margin-bottom:4px">DFDashboard · run <b>{html.escape(run or "all")}</b> · '
        f'{html.escape(view)} · <a href="{url}" target="_blank" rel="noopener">open in a new tab</a></div>'
        f'<iframe data-dft-dash data-src="{url}" srcdoc="{waiting}" '
        f'style="width:100%;height:{int(height)}px;border:1px solid #e6e6e6;border-radius:4px"></iframe>'
        + _DASH_SCRIPT
    )


# ------------------------------------------------------------------------------------------
# Diagnoser findings
# ------------------------------------------------------------------------------------------

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def fact_windows(facts_dir: str | Path) -> dict[str, list[tuple[float, float, float]]]:
    """For each fact type, the (start s, end s, severity) of every window it fired in."""
    out: dict[str, list[tuple[float, float, float]]] = {}
    for env in _read_jsonl(Path(facts_dir).expanduser() / "facts.jsonl"):
        for f in env.get("facts", []):
            w = f.get("window") or {}
            if w.get("t0_ns") is None:
                continue
            out.setdefault(f["fact_type"], []).append(
                (w["t0_ns"] / 1e9, w["t1_ns"] / 1e9, (f.get("severity") or {}).get("score", 0.0)))
    return out


def top_findings(diagnosis_dir: str | Path, facts_dir: str | Path | None = None, n: int = 5) -> pd.DataFrame:
    """The diagnoser's findings, most severe first, as a table.

    diagnosis_dir holds the diagnoser's findings.jsonl; facts_dir, the analyzer's facts.jsonl, adds
    when each problem happened.
    """
    findings = _read_jsonl(Path(diagnosis_dir).expanduser() / "findings.jsonl")
    windows = fact_windows(facts_dir) if facts_dir else {}
    rows = []
    for f in findings:
        w = sorted(windows.get(f["finding_type"], []))
        when = "-"
        if w:
            when = f"{len(w)} window(s), {w[0][0]:.1f}–{w[-1][1]:.1f} s"
        rows.append({
            "problem": f["finding_type"].replace("_", " "),
            "severity": f.get("severity", ""),
            "score": round(float(f.get("severity_score") or 0), 2),
            "where": f.get("layer") or f.get("view_type") or "",
            "when": when,
            "seen in": f"{float(f.get('prevalence') or 0):.0%} of windows",
            "trend": f.get("trend_direction", ""),
            "what to try": ", ".join(t.replace("_", " ") for t in f.get("opportunity_tags") or []) or f.get("recommendation_bundle", ""),
        })
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=["problem", "severity", "score", "where", "when", "seen in", "trend", "what to try"])
    df["_rank"] = df["severity"].map(SEVERITY_ORDER).fillna(9)
    df = df.sort_values(["_rank", "score"], ascending=[True, False]).drop(columns="_rank").head(n)
    df.index = range(1, len(df) + 1)
    return df


def bottleneck_view(run: str, findings: pd.DataFrame | None = None, height: int = 600):
    """The timeline to inspect the bottlenecks on.

    For now this shows the DFDashboard timeline of the run with the findings listed above it.
    The next version draws each finding on the timeline as an annotation over the time windows
    it fired in (the 'when' column of top_findings).
    """
    from IPython.display import HTML, display

    if findings is not None and len(findings):
        items = "".join(
            f"<li><b>{html.escape(str(r['problem']))}</b> ({html.escape(str(r['severity']))}): "
            f"{html.escape(str(r['when']))}</li>" for _, r in findings.iterrows())
        display(HTML(f'<div style="font:12px system-ui"><b>Look for these on the timeline:</b><ul>{items}</ul>'
                     f'<i>Bottleneck annotations on the timeline are coming in a later version.</i></div>'))
    return dashboard(run, "timeline", height)
