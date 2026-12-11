#!/usr/bin/env bash
set -euo pipefail

echo "=== Installing MIT Meep + MPB into WSL2 (/opt/meep-env) ==="

apt-get update -qq
apt-get install -y -qq bzip2 ca-certificates curl > /dev/null

if [ ! -x /usr/local/bin/micromamba ]; then
    echo "Downloading micromamba..."
    curl -Ls https://micro.mamba.pm/api/micromamba/linux-64/latest \
        | tar -xvj -C /usr/local/bin --strip-components=1 bin/micromamba
fi

export MAMBA_ROOT_PREFIX=/opt/micromamba

if [ ! -x /opt/meep-env/bin/python ]; then
    echo "Creating conda-forge environment /opt/meep-env (pymeep + MPB + matplotlib)..."
    micromamba create -y -p /opt/meep-env -c conda-forge \
        python=3.11 \
        "pymeep=*=nompi_*" \
        matplotlib \
        numpy \
        scipy \
        h5py
else
    echo "Environment /opt/meep-env already exists; verifying packages..."
fi

/opt/meep-env/bin/python - <<'PY'
import meep as mp
from meep import mpb
import matplotlib
import numpy

print("MEEP_VERSION:", mp.__version__)
print("MPB_AVAILABLE:", hasattr(mpb, "ModeSolver"))
print("MATPLOTLIB:", matplotlib.__version__)
print("NUMPY:", numpy.__version__)
PY

echo "=== MIT Meep + MPB installation complete ==="
