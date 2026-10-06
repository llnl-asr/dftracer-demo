# Site values for Matrix (LLNL). Sourced by env.sh.

DEMO_MODULES="gcc/12.1.1 openmpi/4.1.2 python/3.11.5"

DEMO_WORK="/p/lustre5/$USER/dftracer-demo"

# srun gives a task one core unless asked, and the DLIO data loader workers need more.
DEMO_MPIRUN="srun --mpi=pmix_v3 --cpus-per-task=4"

# How your own computer reaches this login node.
DEMO_SSH_LOGIN="$(hostname -f)"
DEMO_SSH_JUMP=""

export SBATCH_PARTITION="pdebug"

# Silence the Open MPI openib and UCX VM_UNMAP warnings.
export OMPI_MCA_btl="^openib"
export OMPI_MCA_opal_common_ucx_opal_mem_hooks=1
