# How many participants fit on one node

`chihub up --users N` sizes the cluster from `capacity.json` in this folder: the number of
participants one node of each type holds without them slowing each other down. This folder
holds the benchmark that measures it.

## What is measured

For each user count K, `bench.sh` starts K pods at the same moment on one node. Each pod:

- uses the real tutorial image, with the participants' limits: 1 CPU and 2 GB guaranteed,
  bursts to 4 CPUs and 8 GB, 2 GB `/dev/shm`;
- runs every code cell of `dftracer-tutorial.ipynb` in order, including DLIO with 4 MPI
  ranks, both DFAnalyzer runs and the `dd` preload;
- records each cell's time.

A level **passes** when all K users finish without errors and the 90th-percentile user is at
most 1.2× slower than one user alone. **Users per node** is the largest K where that level and
every smaller one pass.

This is the worst case: everyone pressing Run on the same cell in the same second. In a real
session people spread out, so it leaves headroom.

## Run it

On a deployed hub (any size), from this folder on your laptop:

```bash
HEAD=129.114.109.73                         # the hub's floating IP
ssh cc@$HEAD mkdir -p bench
scp bench.sh user.sh cc@$HEAD:bench/
ssh cc@$HEAD 'cd bench && sudo NODE_TYPE=compute_cascadelake nohup bash bench.sh "" "" \
    1 2 4 8 12 16 24 32 40 48 56 > sweep.log 2>&1 < /dev/null &'
ssh cc@$HEAD tail -f bench/sweep.log        # a minute or two per level
```

- The arguments are the image (default: the tutorial image), the node (default: the first),
  and the user counts.
- Set `NODE_TYPE` to the Chameleon node type, which names the results folder.
- `CPU_REQ`, `CPU_LIM`, `MEM_REQ` and `MEM_LIM` override the per-user limits.
- The pods run in their own `dftracer-bench` namespace, and participants' servers keep running.
  Run it when nobody is using the hub, though, or both the benchmark and the participants slow
  down.

Then fetch and analyse the results:

```bash
# one archive: copying hundreds of small files into a synced folder (OneDrive) can time out
ssh cc@$HEAD 'tar czf - -C bench/results compute_cascadelake' > results/compute_cascadelake.tar.gz
tar xzf results/compute_cascadelake.tar.gz -C /tmp
python analyze.py /tmp/compute_cascadelake            # table only
python analyze.py /tmp/compute_cascadelake --write --catalog-threads 32   # also record it
```

`--tolerance 1.5` accepts more slowdown, for more users per node. `--catalog-threads` is the
thread count `chihub find` shows for the type. Chameleon's catalog counts cores where the node
itself reports hardware threads (32 versus 64 on compute_cascadelake), and scaling to other
types uses the catalog's numbers.

## How `up --users` uses it

```bash
python -m chihub up --users 60 --hours 8     # dry run: shows node type, nodes, users per node
```

1. For each node type, in order of how many are free now, it looks up users per node:
   - **measured** in `capacity.json`;
   - **scaled by threads** from the most conservative measured type, if this type was not
     benchmarked;
   - **one 4-CPU burst per user** if nothing was measured.
2. It takes the first type with `ceil(N / users per node)` hosts free.
3. At boot the head node sets each user's CPU guarantee to `(CPUs - 2) / users per node`, from
   the node's own CPU count, and raises the CPU limit to match if that exceeds 4. Kubernetes
   then never places more than that many users on one node, and later logins go to the
   other nodes.

Add a few to N for instructors and people who log in under a second name.

## Results

`capacity.json` holds the numbers `up` uses. `results/<type>.md` is the table, and
`results/<type>.tar.gz` the raw logs.

**compute_cascadelake** (2 × Xeon Gold 6242: 32 cores, 64 threads, 187 GB), 2026-12-16.
One user alone takes 39 s for the whole notebook.

| users at once | slowest 10% took | vs. alone | node CPU peak | node memory peak |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 39 s | 1.00× | 3% | 2% |
| 4 | 41 s | 1.05× | 16% | 4% |
| **8** | **44 s** | **1.11×** | 29% | 7% |
| 12 | 50 s | 1.26× | 67% | 10% |
| 16 | 55 s | 1.40× | 85% | 13% |
| 24 | 65 s | 1.64× | 99% | 19% |
| 32 | 87 s | 2.21× | 98% | 20% |
| 56 | 165 s | 4.19× | 100% | 42% |

All 243 runs finished without errors. **8 users per node** at 1.2×. CPU is the limit: 8 users ×
4 MPI ranks fill the 32 physical cores, and beyond that the hyperthreads are shared. DLIO's data
generation and DFAnalyzer slow down first. Memory is never the limit. Users who are not running
the same cell at the same moment interfere much less, so 1.5× (16 per node) is also a
reasonable choice if nodes are scarce.
