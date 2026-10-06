#!/bin/bash -e
# Open a shell in a container with the demo, and build the image first if it is not there.
#
#   docker/run.sh          no Slurm, run a job script with bash
#   docker/run.sh slurm    a one-node Slurm, so sbatch and the notebooks work
#
# The repository is mounted at /repo, so your edits and logs/ are shared.
# Jupyter is on port 8000 and the trace viewer is on port 9000 of your computer.

cd "$(dirname "$0")/.."
IMAGE=dftracer-demo
if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    docker build -t "$IMAGE" -f docker/Dockerfile .
fi
if [[ "${1:-}" == slurm ]]; then
    IMAGE=dftracer-demo-slurm
    if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
        docker build -t "$IMAGE" -f docker/Dockerfile.slurm .
    fi
fi
exec docker run --rm -it --hostname dftracer-demo \
    -p 127.0.0.1:8000:8000 -p 127.0.0.1:9000:9000 \
    -v "$PWD":/repo "$IMAGE"
