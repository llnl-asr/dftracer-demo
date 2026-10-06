#!/bin/bash -e
# Generate a small UNet3D dataset with DLIO, then train on it with DFTracer on.

#SBATCH --job-name=dlio
#SBATCH --nodes=1
#SBATCH --ntasks=2
#SBATCH --time=00:15:00
#SBATCH --output=logs/%x.out

# ---- 1. Settings: change these ----
NUM_FILES=32
RECORD_BYTES=1048576
EPOCHS=1

# ---- 2. Environment ----
source ./env.sh
WORK="${DEMO_WORK:?}/dlio"

# ---- 3. Record the run ----
echo "Job $SLURM_JOB_ID on $(hostname) at $(date)"

# ---- 4. Generate the data, with DFTracer off ----
WORKLOAD=(
    workload=unet3d_a100
    ++workload.dataset.num_files_train="$NUM_FILES"
    ++workload.dataset.record_length_bytes="$RECORD_BYTES"
    ++workload.dataset.record_length_bytes_stdev=0
    ++workload.dataset.data_folder="$WORK/data"
    ++workload.checkpoint.checkpoint_folder="$WORK/checkpoint"
    ++workload.reader.batch_size=1
    ++workload.train.epochs="$EPOCHS"
)
rm -rf "$WORK"
mkdir -p "$WORK/traces"

export DFTRACER_ENABLE=0
$DEMO_MPIRUN dlio_benchmark "${WORKLOAD[@]}" \
    ++workload.workflow.generate_data=True \
    ++workload.workflow.train=False \
    hydra.run.dir="$WORK/output/generate" \
    ++workload.output.folder="$WORK/output/generate"

# ---- 5. Train, with DFTracer on ----
export DFTRACER_ENABLE=1
export DFTRACER_INC_METADATA=1
export DFTRACER_TRACE_COMPRESSION=1
$DEMO_MPIRUN dlio_benchmark "${WORKLOAD[@]}" \
    ++workload.workflow.generate_data=False \
    ++workload.workflow.train=True \
    hydra.run.dir="$WORK/output/train" \
    ++workload.output.folder="$WORK/output/train"

# DLIO writes its traces next to its results.
mv "$WORK"/output/train/*.pfw* "$WORK/traces/"
echo "Raw traces in $WORK/traces"
ls -lh "$WORK/traces"
