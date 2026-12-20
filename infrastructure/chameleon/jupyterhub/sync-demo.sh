# Brings ~/dftracer-demo up to date with the tutorial repository every time a user's
# JupyterLab starts. Sourced by the image's start script (before-notebook.d), before
# JupyterLab runs, so it must not `exit` or `set -e`.
#
# JupyterHub mounts this file over the image's copy (singleuser.extraFiles in values.yaml), so
# a deployment always runs the latest version, with DFTRACER_DEMO_REPO and DFTRACER_DEMO_REF
# from the hub's settings.
#
# - First start: shallow clone of DFTRACER_DEMO_REF.
# - Later starts: fetch the newest commit of that branch and move to it. Files you edited are
#   put back on top. If your edits clash with the update, the update wins and your edits are
#   kept in `git -C ~/dftracer-demo stash list`.
# - Outputs you created (traces/, run/, ...) are never touched.
# - No network: JupyterLab still starts, with whatever is already there.
# Log: ~/.dftracer-demo-sync.log

_dftracer_demo_sync() {
    local repo=${DFTRACER_DEMO_REPO:-https://github.com/llnl-asr/dftracer-demo.git}
    local ref=${DFTRACER_DEMO_REF:-develop}
    local dir=$HOME/dftracer-demo
    local git="git -c user.name=jovyan -c user.email=jovyan@localhost -c advice.detachedHead=false"
    echo "== $(date -u +%Y-%m-%dT%H:%M:%SZ) $repo @ $ref"

    if [ ! -d "$dir/.git" ]; then
        if [ -e "$dir" ]; then
            # A copy that is not a clone (e.g. from an older image): keep it aside.
            mv "$dir" "$dir.before-$(date +%Y%m%d-%H%M%S)"
        fi
        timeout 300 $git clone --quiet --depth 1 --branch "$ref" "$repo" "$dir" || return 1
        $git -C "$dir" log -1 --format='cloned %h %s'
        return 0
    fi

    $git -C "$dir" remote set-url origin "$repo"
    timeout 120 $git -C "$dir" fetch --quiet --depth 1 origin "$ref" || return 1
    if [ "$($git -C "$dir" rev-parse HEAD)" = "$($git -C "$dir" rev-parse FETCH_HEAD)" ]; then
        echo "already up to date"
        return 0
    fi
    local stashed=no
    if ! $git -C "$dir" diff --quiet HEAD; then
        $git -C "$dir" stash push --quiet -m "your edits before the update of $(date -u +%Y-%m-%dT%H:%MZ)" && stashed=yes
    fi
    $git -C "$dir" reset --quiet --hard FETCH_HEAD || return 1
    if [ "$stashed" = yes ]; then
        if $git -C "$dir" stash pop --quiet; then
            echo "kept your edits on top of the update"
        else
            $git -C "$dir" reset --quiet --hard FETCH_HEAD
            echo "your edits clash with the update: saved in 'git -C ~/dftracer-demo stash list'"
        fi
    fi
    $git -C "$dir" log -1 --format='updated to %h %s'
}

if ! _dftracer_demo_sync >>"$HOME/.dftracer-demo-sync.log" 2>&1; then
    echo "dftracer-demo: could not clone or update ${DFTRACER_DEMO_REPO:-the tutorial repo}; see ~/.dftracer-demo-sync.log" >&2
fi
unset -f _dftracer_demo_sync
