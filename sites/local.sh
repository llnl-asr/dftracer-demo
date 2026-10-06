# Site values for one Linux machine or the Docker images in docker/, with no modules.
# With no Slurm, run a job script with bash, such as: bash jobs/ior.sh

DEMO_MODULES=""

DEMO_WORK="$HOME/dftracer-demo-work"

DEMO_MPIRUN="mpirun -np 2"

# The viewer and Jupyter are already on this machine, so there is nothing to forward.
DEMO_SSH_LOGIN="localhost"
DEMO_SSH_JUMP=""
