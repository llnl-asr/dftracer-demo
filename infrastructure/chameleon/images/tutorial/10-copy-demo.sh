#!/bin/bash
# Sourced by the image's start script before JupyterLab starts, for docker run and for
# JupyterHub alike. A user's home is empty (or a fresh volume) the first time: give them
# their own copy of the demo. Later starts keep whatever they changed.
if [ ! -d "${HOME}/dftracer-demo" ]; then
    cp -r /opt/dftracer-demo "${HOME}/dftracer-demo"
fi
