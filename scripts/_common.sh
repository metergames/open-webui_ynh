#!/bin/bash

#=================================================
# COMMON VARIABLES AND CUSTOM HELPERS
#=================================================

# Select only a verified CPU wheel on supported fresh installs. Preserve the
# installed backend during upgrades, including existing CUDA installations.
open_webui_torch_requirement() {
    venv/bin/python -I - <<'PY'
import platform
import sys
from importlib.metadata import PackageNotFoundError, version

hashes = {
    "cp311": "b6f70dde4aad8e4f92eddc17631408b6498ae9b0305829fa52fa7a17d0758a4c",
    "cp312": "3fbb45061f100b1ecc181ae0f4cae84f485569b51b59d069dff1127e2afb199e",
}
abi = f"cp{sys.version_info.major}{sys.version_info.minor}"
if (sys.platform != "linux" or platform.machine() != "x86_64"
        or sys.implementation.name != "cpython" or abi not in hashes):
    sys.exit(0)

try:
    installed = version("torch")
except PackageNotFoundError:
    installed = None

if installed is None:
    wheel = f"torch-2.16.0%2Bcpu-{abi}-{abi}-manylinux_2_28_x86_64.whl"
    print(f"torch @ https://download-r2.pytorch.org/whl/cpu/{wheel}#sha256={hashes[abi]}")
elif installed.endswith("+cpu"):
    print(f"torch=={installed}")
PY
}
