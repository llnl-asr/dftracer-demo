#!/bin/bash
# Load the site values, the modules and the Python venv of the demo.
#
#   source ./env.sh
#
# The site is MOGON NHR. For another file in sites/, set DEMO_SITE first:
#
#   export DEMO_SITE=matrix

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    echo "env.sh must be sourced: source ${BASH_SOURCE[0]}" >&2
    exit 1
fi

DEMO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export DEMO_ROOT
export DEMO_SITE="${DEMO_SITE:-mogon-nhr}"
source "$DEMO_ROOT/sites/$DEMO_SITE.sh" || return 1
export DEMO_WORK DEMO_MPIRUN

# Login nodes are shared, so each user gets their own ports.
export DEMO_JUPYTER_PORT=$((8000 + $(id -u) % 1000))
export DEMO_VIEW_PORT=$((9000 + $(id -u) % 1000))
# One command for your own computer that forwards the two ports.
export DEMO_TUNNEL="ssh -N ${DEMO_SSH_JUMP:+-J $USER@$DEMO_SSH_JUMP }-L $DEMO_JUPYTER_PORT:localhost:$DEMO_JUPYTER_PORT -L $DEMO_VIEW_PORT:localhost:$DEMO_VIEW_PORT $USER@$DEMO_SSH_LOGIN"

if [[ -n "$DEMO_MODULES" ]]; then
    # Lmod is not always initialised in non-interactive shells such as batch jobs.
    if ! type module >/dev/null 2>&1; then
        for _init in /usr/share/lmod/lmod/init/bash /etc/profile.d/modules.sh; do
            [[ -f "$_init" ]] && source "$_init" && break
        done
        unset _init
    fi
    # shellcheck disable=SC2086
    module load $DEMO_MODULES || return 1
fi

if [[ -f "$DEMO_WORK/install/bin/activate" ]]; then
    source "$DEMO_WORK/install/bin/activate"
fi
