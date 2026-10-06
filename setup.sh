#!/bin/bash
# Build the demo software into $DEMO_WORK/install and write setup.log.
# Run it one time on a login node, because it downloads from GitHub and PyPI.

set -eo pipefail

IOR_VERSION=4.0.0
# A floor with .dev0 permits the prerelease wheels of these three packages only.
# DFAnalyzer comes from git, because its 0.0.9 release does not import with dftracer-utils 0.0.13.
PACKAGES=(
    "dftracer>=2.2.0.dev0"
    "dftracer-utils>=0.0.13.dev0"
    "pydftracer>=2.0.5.dev0"
    "git+https://github.com/llnl-asr/dfanalyzer.git@fix/null-client-missing-decl"
    "git+https://github.com/argonne-lcf/dlio_benchmark.git@main"
)

cd "$(dirname "$0")"
exec > >(tee setup.log) 2>&1

source ./env.sh
if [[ -n "${VIRTUAL_ENV:-}" ]]; then
    deactivate
fi
INSTALL="${DEMO_WORK:?}/install"
BUILD="$DEMO_WORK/build"

echo "==> Fresh venv in $INSTALL"
rm -rf "$INSTALL" "$BUILD"
mkdir -p "$BUILD"
python -m venv "$INSTALL"
source "$INSTALL/bin/activate"

# A personal pip.conf can name an extra index that the cluster cannot reach.
export PIP_EXTRA_INDEX_URL=https://pypi.org/simple
python -m pip install --upgrade pip setuptools wheel jupyterlab matplotlib
python -m pip install "${PACKAGES[@]}"

echo "==> mpi4py"
# Build from source with the MPI compiler wrappers. LDSHARED is needed too,
# because LLNL's Python modules are Anaconda builds whose default link line
# resolves -lmpi to the bundled MPICH and not to the loaded MPI module.
CC="$(command -v mpicc)" CXX="$(command -v mpic++)" \
LDSHARED="$(command -v mpicc) -shared -pthread" \
    python -m pip install --force-reinstall --no-cache-dir --no-deps --no-binary mpi4py mpi4py
python -c "from mpi4py import MPI; print('mpi4py uses:', MPI.Get_library_version().splitlines()[0])"

echo "==> IOR $IOR_VERSION"
git clone --depth 1 --branch "$IOR_VERSION" https://github.com/hpc/ior.git "$BUILD/ior"
(
    cd "$BUILD/ior"
    ./bootstrap
    ./configure --prefix="$INSTALL" CC=mpicc
    make -j "$(nproc)"
    make install
)

echo "==> Installed tools"
for tool in ior dlio_benchmark dftracer_split dfanalyzer dftracer_server jupyter; do
    printf '%-16s %s\n' "$tool" "$(command -v "$tool" || echo MISSING)"
done
