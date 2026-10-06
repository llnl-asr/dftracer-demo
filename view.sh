#!/bin/bash -e
# Serve the compact traces of one benchmark with dftracer_server on this login node.
# It stops after one hour or when you press Ctrl-C.

BENCH="${1:?usage: ./view.sh ior|dlio}"

source "$(dirname "$0")/env.sh"
TRACES="${DEMO_WORK:?}/$BENCH/compact"
TOKEN="$(python -c 'import secrets; print(secrets.token_hex(16))')"

echo "Open: http://localhost:$DEMO_VIEW_PORT/?token=$TOKEN"

# A login node is shared, so listen on localhost only and use two threads.
# The Docker image sets DEMO_BIND, because a published port needs all interfaces.
exec timeout 1h dftracer_server -b "${DEMO_BIND:-127.0.0.1}" -p "$DEMO_VIEW_PORT" -d "$TRACES" \
    --token "$TOKEN" --index-dir "$TRACES/.dftindex" \
    --executor-threads 2 --io-threads 2
