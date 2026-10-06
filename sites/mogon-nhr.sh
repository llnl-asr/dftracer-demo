# Site values for MOGON NHR (JGU Mainz). Sourced by env.sh.

DEMO_MODULES="mpi/OpenMPI/5.0.3-GCC-13.3.0 lang/Python/3.12.3-GCCcore-13.3.0"

# HOME is small, so everything the demo writes goes to Lustre.
DEMO_WORK="/lustre/project/ki-mawahpc/$USER/dftracer-demo"

# OpenMPI 5 needs PMIx and srun here offers only pmi2, so the ranks start with mpirun.
DEMO_MPIRUN="mpirun"

# How your own computer reaches this login node.
DEMO_SSH_LOGIN="$(hostname -s)"
DEMO_SSH_JUMP="hpcgate.zdv.uni-mainz.de"

export SBATCH_PARTITION="ki-quick"
export SBATCH_ACCOUNT="ki-mawahpc"
