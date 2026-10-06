# The demo image plus a one-node Slurm, so sbatch and the notebooks work.
# Build and start it with docker/run.sh slurm.

FROM dftracer-demo

RUN apt-get update \
    && apt-get install -y --no-install-recommends slurm-wlm munge \
    && rm -rf /var/lib/apt/lists/*

COPY docker/entrypoint.sh /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]
CMD ["bash"]
