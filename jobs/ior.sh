#!/bin/bash -e
# Run IOR with DFTracer attached and write one raw trace file for each rank.

#SBATCH --job-name=ior
#SBATCH --nodes=1
#SBATCH --ntasks=2
#SBATCH --time=00:15:00
#SBATCH --output=logs/%x.out

# ---- 1. Settings: change these ----
# 32 MB block, 1 MB transfer, 5 iterations, one file for each rank and iteration, write only.
IOR_ARGS="-b 32m -t 1m -i 5 -F -w -m"

# ---- 2. Environment ----
source ./env.sh
WORK="${DEMO_WORK:?}/ior"

# ---- 3. Record the run ----
echo "Job $SLURM_JOB_ID on $(hostname) at $(date)"

# ---- 4. DFTracer ----
export DFTRACER_ENABLE=1
export DFTRACER_INIT=PRELOAD
export DFTRACER_INC_METADATA=1
export DFTRACER_TRACE_COMPRESSION=1
export DFTRACER_DATA_DIR="$WORK/data"
export DFTRACER_LOG_FILE="$WORK/traces/ior"
PRELOAD="$(find "$DEMO_WORK/install" -name libdftracer_preload.so -print -quit)"

# ---- 5. Run ----
rm -rf "$WORK"
mkdir -p "$WORK/data" "$WORK/traces"
# env puts LD_PRELOAD on the IOR ranks only, not on the launcher.
# shellcheck disable=SC2086
$DEMO_MPIRUN env LD_PRELOAD="$PRELOAD" ior $IOR_ARGS -o "$WORK/data/test.bat"

echo "Raw traces in $WORK/traces"
ls -lh "$WORK/traces"
