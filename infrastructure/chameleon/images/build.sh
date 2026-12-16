#!/usr/bin/env bash
# Build, and optionally push, the DFTracer images.
#
#   images/build.sh base [--push]              the tools image -> $BASE_IMAGE
#   images/build.sh tutorial [TAG] [--push]    demo + notebook FROM $BASE_IMAGE
#                                              (TAG defaults to dftracer-tutorial:latest)
#
# BASE_IMAGE defaults to docker.io/$DOCKERHUB_NAMESPACE/dftracer-base:latest.
# PLATFORM defaults to linux/amd64, the architecture of Chameleon's compute nodes.
# Pushing needs `docker login` first.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO=$(cd "$HERE/../../.." && pwd)
PLATFORM=${PLATFORM:-linux/amd64}

usage() { sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 2; }

if [ -z "${BASE_IMAGE:-}" ]; then
    if [ -z "${DOCKERHUB_NAMESPACE:-}" ]; then
        echo "set DOCKERHUB_NAMESPACE (your Docker Hub user or organisation) or BASE_IMAGE" >&2
        exit 2
    fi
    BASE_IMAGE="docker.io/${DOCKERHUB_NAMESPACE}/dftracer-base:latest"
fi

PUSH=no
ARGS=()
for arg in "$@"; do
    if [ "$arg" = "--push" ]; then PUSH=yes; else ARGS+=("$arg"); fi
done
set -- "${ARGS[@]+"${ARGS[@]}"}"

case "${1:-}" in
    base)
        docker build --platform "$PLATFORM" -t "$BASE_IMAGE" "$HERE/base"
        IMAGE=$BASE_IMAGE
        ;;
    tutorial)
        IMAGE=${2:-dftracer-tutorial:latest}
        CONTEXT=$(mktemp -d)
        trap 'rm -rf "$CONTEXT"' EXIT
        # The repository's demo files (not .git or infrastructure/), the notebook and its tools.
        mkdir -p "$CONTEXT/demo"
        rsync -a --exclude .git --exclude infrastructure "$REPO/" "$CONTEXT/demo/"
        cp "$HERE"/tutorial/notebooks/*.ipynb "$CONTEXT/demo/"
        cp -r "$HERE/tutorial/tools" "$CONTEXT/demo/tools"
        cp "$HERE/tutorial/Dockerfile" "$HERE/tutorial/10-copy-demo.sh" "$HERE/tutorial/overrides.json" "$CONTEXT/"
        docker build --platform "$PLATFORM" --build-arg BASE_IMAGE="$BASE_IMAGE" -t "$IMAGE" "$CONTEXT"
        ;;
    *)
        usage
        ;;
esac

if [ "$PUSH" = yes ]; then
    docker push "$IMAGE"
fi
echo "built $IMAGE (${PLATFORM})"
