# The demo on one machine with no Slurm. Run a job script with bash.
# Build and start it with docker/run.sh.

FROM python:3.12

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        openmpi-bin libopenmpi-dev autoconf automake \
    && rm -rf /var/lib/apt/lists/*

ENV DEMO_SITE=local \
    USER=root \
    OMPI_ALLOW_RUN_AS_ROOT=1 \
    OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1 \
    DEMO_BIND=0.0.0.0

# Docker reaches a published port only when the server listens on all interfaces.
RUN mkdir -p /root/.jupyter \
    && printf 'c.ServerApp.ip = "0.0.0.0"\nc.ServerApp.allow_root = True\n' \
        > /root/.jupyter/jupyter_server_config.py \
    && echo 'source /repo/env.sh' >> /root/.bashrc

# Build the software into the image, so a new container is ready at once.
# dftracer has no arm64 wheel, and its source build needs these flags with GCC 14.
ARG TARGETARCH
COPY env.sh setup.sh /repo/
COPY sites /repo/sites
RUN if [ "$TARGETARCH" = arm64 ]; then \
        export CFLAGS="-Wno-error=implicit-function-declaration -Wno-error=int-conversion -Wno-error=incompatible-pointer-types"; \
    fi \
    && /repo/setup.sh \
    && rm -rf /root/dftracer-demo-work/build /root/.cache /repo/setup.log

WORKDIR /repo
CMD ["bash"]
