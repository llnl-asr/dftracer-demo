#!/bin/bash -e
# Merge the raw traces of one benchmark into compact, indexed files.

#SBATCH --job-name=compact
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --time=00:15:00
#SBATCH --output=logs/%x.out

# ---- 1. Settings ----
BENCH="${1:?usage: sbatch jobs/compact.sh ior|dlio}"

# ---- 2. Environment ----
source ./env.sh
WORK="${DEMO_WORK:?}/$BENCH"

# ---- 3. Record the run ----
echo "Job $SLURM_JOB_ID on $(hostname) at $(date)"

# ---- 4. Run ----
rm -rf "$WORK/compact"
dftracer_split -f -n "$BENCH" -d "$WORK/traces" -o "$WORK/compact" \
    --index-dir "$WORK/compact/.index"

echo "Compact traces in $WORK/compact"
ls -lh "$WORK/compact"
