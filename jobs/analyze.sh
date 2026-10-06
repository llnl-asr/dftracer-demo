#!/bin/bash -e
# Summarize the compact traces of one benchmark with DFAnalyzer.

#SBATCH --job-name=analyze
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --time=00:15:00
#SBATCH --output=logs/%x.out

# ---- 1. Settings ----
BENCH="${1:?usage: sbatch jobs/analyze.sh ior|dlio [posix|dlio]}"
PRESET="${2:-posix}"
# The window in seconds that the dlio preset uses.
TIME_GRANULARITY=10

# ---- 2. Environment ----
source ./env.sh
WORK="${DEMO_WORK:?}/$BENCH"
OUT="$WORK/analysis-$PRESET"

# ---- 3. Record the run ----
echo "Job $SLURM_JOB_ID on $(hostname) at $(date)"

# ---- 4. Run ----
ARGS=(trace_path="$WORK/compact" analyzer/preset="$PRESET" hydra.run.dir="$OUT")
if [[ "$PRESET" == dlio ]]; then
    ARGS+=(analyzer.time_granularity="$TIME_GRANULARITY")
fi
# A notebook sets FORCE_COLOR and sbatch copies it into the job.
# Then the log gets the control codes of the progress display.
unset FORCE_COLOR CLICOLOR_FORCE
export TERM=dumb
rm -rf "$OUT"
mkdir -p "$OUT"
cd "$OUT"
dfanalyzer "${ARGS[@]}"
