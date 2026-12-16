# DFTracer tutorial image: the base image plus the demo files and the tutorial notebook.
# Starts JupyterLab, with the notebook, terminals and the DFDashboard tile in one window.
# Build with ../build.sh tutorial, which assembles the context. Run it on its own with:
#   docker run --rm -p 8888:8888 <image>      then open the http://127.0.0.1:8888/lab?token=... link
# JupyterHub runs the same image once per user.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

COPY --chown=${NB_UID}:${NB_GID} demo /opt/dftracer-demo
COPY --chmod=755 10-copy-demo.sh /usr/local/bin/before-notebook.d/10-copy-demo.sh
# Open the notebook / terminal / DFDashboard layout when JupyterLab starts. Users can still
# toggle it from View > DFTracer Tutorial Layout, or change this in Settings.
COPY --chown=${NB_UID}:${NB_GID} overrides.json /opt/conda/share/jupyter/lab/settings/overrides.json

# Open the tutorial when JupyterLab starts. JupyterHub sets its own start page (values.yaml).
CMD ["start-notebook.py", "--ServerApp.default_url=/lab/tree/dftracer-demo/dftracer-tutorial.ipynb"]
