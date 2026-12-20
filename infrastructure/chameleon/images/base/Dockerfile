# syntax=docker/dockerfile:1
# DFTracer base image: JupyterLab plus the tools, with no tutorial content.
#   DFTracer + DFAnalyzer (develop pre-releases), DFDiagnoser, DLIO, IOR, Open MPI, and
#   DFDashboard as a JupyterLab launcher tile (jupyter-server-proxy).
# Build and push with ../build.sh base --push. The tutorial image builds FROM this one.

ARG BASE_IMAGE=quay.io/jupyter/minimal-notebook:python-3.12
ARG DFDASHBOARD_REPO=https://github.com/llnl-asr/dfdashboard.git
ARG DFDASHBOARD_REF=develop
ARG DFDIAGNOSER_REPO=https://github.com/llnl-asr/dfdiagnoser.git
ARG DFDIAGNOSER_REF=develop
ARG IOR_REPO=https://github.com/hpc-io/ior.git
ARG IOR_REF=master

# --- Stage 1: DFDashboard's browser app ------------------------------------------
FROM node:22-slim AS dashboard-web
ARG DFDASHBOARD_REPO
ARG DFDASHBOARD_REF
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 --branch "${DFDASHBOARD_REF}" "${DFDASHBOARD_REPO}" /src
WORKDIR /src/web
# Relative asset URLs plus proxy-base.js let the app run under Jupyter's proxy prefix.
COPY proxy-base.js /tmp/proxy-base.js
RUN npm ci \
 && npx vite build --base=./ \
 && node -e ' \
      const fs = require("fs"); \
      const page = "dist/index.html"; \
      const shim = fs.readFileSync("/tmp/proxy-base.js", "utf8"); \
      const html = fs.readFileSync(page, "utf8"); \
      if (!html.includes("<head>")) throw new Error("no <head> in " + page); \
      fs.writeFileSync(page, html.replace("<head>", "<head><script>" + shim + "</script>")); \
    ' \
 && rm -rf /src/python/dftracer/dashboard/web_dist \
 && cp -r dist /src/python/dftracer/dashboard/web_dist \
 && rm -rf /src/web /src/.git

# --- Stage 2: the dftracer-layout JupyterLab extension --------------------------------
# Built against the same JupyterLab as the final image, then copied in prebuilt.
FROM ${BASE_IMAGE} AS layout-extension
RUN mamba install -y -c conda-forge "nodejs=22" && mamba clean -afy
COPY --chown=${NB_UID}:${NB_GID} dftracer-layout /tmp/dftracer-layout
WORKDIR /tmp/dftracer-layout
RUN jlpm install && jlpm run build && test -f labextension/package.json

# --- Stage 3: the image -------------------------------------------------------------
FROM ${BASE_IMAGE}
ARG DFDIAGNOSER_REPO
ARG DFDIAGNOSER_REF
ARG IOR_REPO
ARG IOR_REF

USER root
# Retried: Ubuntu mirrors briefly 404 while they sync.
RUN for attempt in 1 2 3; do \
      apt-get update && apt-get install -y --no-install-recommends build-essential cmake pkg-config git libatomic1 autoconf automake libtool && break; \
      [ "$attempt" = 3 ] && exit 1; \
      echo "apt attempt $attempt failed; retrying"; sleep 30; \
    done \
 && rm -rf /var/lib/apt/lists/*

USER ${NB_UID}

# MPI from conda-forge, so mpi4py and mpirun come from the same Open MPI.
RUN mamba install -y -c conda-forge "openmpi=4.1" mpi4py h5py \
 && mamba clean -afy

# IOR, built against that Open MPI. conda's mpicc names a conda compiler the image does not
# have, so OMPI_CC points it at the system gcc. IOR publishes no release tarballs: build the
# git source with autotools. Installed into /opt/conda, which is on PATH.
RUN git clone --depth 1 --branch "${IOR_REF}" "${IOR_REPO}" /tmp/ior \
 && cd /tmp/ior && ./bootstrap \
 && OMPI_CC=gcc ./configure --prefix=/opt/conda CC=mpicc \
 && OMPI_CC=gcc make -j"$(nproc)" && make install \
 && cd / && rm -rf /tmp/ior

# DLIO with CPU PyTorch, then DFTracer and DFAnalyzer from develop, as on MOGON.
# DLIO is installed without its declared dependencies: they include TensorFlow, torchvision
# and torchaudio (about 2.5 GB), which the tutorial's PyTorch workloads never import. The rest
# of its list is installed here; h5py and mpi4py came from mamba above.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir "Pillow>=9.3.0" "PyYAML>=6.0.0" "numpy>=1.23.5" "omegaconf>=2.2.0" \
      "pandas>=1.5.1" "psutil>=5.9.8" "hydra-core>=1.3.2" matplotlib orjson \
 && pip install --no-cache-dir --no-deps "git+https://github.com/argonne-lcf/dlio_benchmark.git" \
 && pip install --no-cache-dir --pre "dftracer[dfanalyzer]" \
 && pip install --no-cache-dir "git+${DFDIAGNOSER_REPO}@${DFDIAGNOSER_REF}" \
 && pip install --no-cache-dir jupyter-server-proxy

# DFDashboard with the browser app from stage 1. No --pre here: its dftracer-utils floor is
# already met, and pip must not swap in a newer utils pre-release that DFAnalyzer cannot use.
COPY --from=dashboard-web --chown=${NB_UID}:${NB_GID} /src /tmp/dfdashboard
RUN pip install --no-cache-dir /tmp/dfdashboard && rm -rf /tmp/dfdashboard

# DFDashboard as a JupyterLab launcher tile that opens in a Lab tab.
USER root
COPY --chmod=755 dfdashboard-lab /usr/local/bin/dfdashboard-lab
COPY dfdashboard.svg /opt/dfdashboard/dfdashboard.svg
# A plain config file: Jupyter reads jupyter_server_config.d/ only for enabling extensions.
COPY dfdashboard.json /usr/local/etc/jupyter/jupyter_server_config.json
USER ${NB_UID}

# The layout toggle: View > DFTracer Tutorial Layout, the command palette, or the Launcher.
COPY --from=layout-extension --chown=${NB_UID}:${NB_GID} /tmp/dftracer-layout/labextension \
     /opt/conda/share/jupyter/labextensions/dftracer-layout

# Fail the build here, not in front of the class, if a tool is missing.
RUN which dlio_benchmark dftracer_split dfanalyzer dfdiagnoser dfdashboard-serve mpirun ior \
 && python -c "import dftracer.analyzer.dftracer, dftracer.dashboard, dfdiagnoser, matplotlib, orjson, jupyter_server_proxy, mpi4py, torch, hydra, dlio_benchmark.main" \
 && ! python -c "import tensorflow" 2>/dev/null \
 && jupyter labextension list 2>&1 | grep -E "dftracer-layout .*enabled.*OK" \
 && jupyter server extension list 2>&1 | grep -E "jupyter_server_proxy .*enabled"

# Open MPI inside a container: allow more ranks than cores, skip CMA (it needs ptrace), and
# skip InfiniBand, which containers do not have and which otherwise warns once per rank.
ENV OMPI_MCA_rmaps_base_oversubscribe=1 \
    OMPI_MCA_btl=^openib \
    OMPI_MCA_btl_vader_single_copy_mechanism=none \
    OMPI_MCA_btl_base_warn_component_unused=0
