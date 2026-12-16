#!/bin/bash
# Runs inside one benchmark pod: a participant working through the whole tutorial notebook.
# Prints "@@CELL <n> <start> <end> <exit>" per code cell and "@@TOTAL <seconds> <failed cells>".
set -u
cp -r /opt/dftracer-demo "$HOME/dftracer-demo"
cd "$HOME/dftracer-demo"
python - <<'EOF'
import json, subprocess, sys, time

nb = json.load(open("dftracer-tutorial.ipynb"))
cells = ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]
failed = 0
t0 = time.time()
for n, src in enumerate(cells, 1):
    if src.startswith("%%bash"):
        cmd = ["bash", "-c", src.split("\n", 1)[1] if "\n" in src else ""]
    else:
        cmd = ["python", "-c", src]
    start = time.time()
    rc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    end = time.time()
    if rc.returncode:
        failed += 1
        sys.stderr.write(f"cell {n} exit {rc.returncode}: {rc.stderr[-400:]}\n")
    print(f"@@CELL {n} {start:.2f} {end:.2f} {rc.returncode}", flush=True)
print(f"@@TOTAL {time.time() - t0:.2f} {failed}", flush=True)
EOF
