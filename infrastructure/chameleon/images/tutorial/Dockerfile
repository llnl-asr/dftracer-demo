# DFTracer tutorial image: the base image plus the start-up settings for the tutorial. It holds
# no tutorial code: every time JupyterLab starts, 10-sync-demo.sh clones or updates
# ~/dftracer-demo from DFTRACER_DEMO_REPO at DFTRACER_DEMO_REF, so new code needs no rebuild.
# Build with ../build.sh tutorial. Run it on its own with:
#   docker run --rm -p 8888:8888 [-e DFTRACER_DEMO_REF=<branch>] <image>
#   then open the http://127.0.0.1:8888/lab?token=... link
# JupyterHub runs the same image once per user, and mounts its own copy of the script.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

ENV DFTRACER_DEMO_REPO=https://github.com/llnl-asr/dftracer-demo.git \
    DFTRACER_DEMO_REF=develop
COPY --chmod=755 sync-demo.sh /usr/local/bin/before-notebook.d/10-sync-demo.sh
# Open the notebook / terminal / DFDashboard layout when JupyterLab starts. Users can still
# toggle it from View > DFTracer Tutorial Layout, or change this in Settings.
COPY --chown=${NB_UID}:${NB_GID} overrides.json /opt/conda/share/jupyter/lab/settings/overrides.json

# Open the tutorial when JupyterLab starts. JupyterHub sets its own start page (values.yaml).
CMD ["start-notebook.py", "--ServerApp.default_url=/lab/tree/dftracer-demo/1-ior-tutorial.ipynb"]
